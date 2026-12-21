"""Partial-order HTN refinement in the GTPyhop style.

The planner refines a partially ordered task network depth-first: at each step it
takes the ready node (no open predecessor) that comes first in depth-first,
left-to-right order, applies it if it is an action, or tries the task's methods in
declared order (encoded first, then learned) with backtracking. Decomposition depth
is bounded by ``d_max``.

The output is a partial-order plan: the progression order is one valid
linearisation, and the edges are the network's ordering constraints plus the causal
and threat edges recovered by deordering, so any linearisation consistent with the
edges reaches the same facts.

On failure the planner reports where refinement broke: the task instance, the state
in which it had to be refined, its parent chain and every method tried with the
literal or rule that failed. With ``assume_gaps`` a task no method can refine is
recorded as a gap, assumed to achieve its declared goal, and planning continues, so
that a later gap does not hide the first one.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal as Lit

from nshtn.core.actions import GroundAction, substitute_literal
from nshtn.core.domain import Domain
from nshtn.core.methods import Binding, Method, SubtaskTemplate
from nshtn.core.rules import RuleResult
from nshtn.core.state import Atom, Literal, State
from nshtn.core.tasks import TaskInstance, task_key
from nshtn.timing import timed

NetItem = TaskInstance | GroundAction


@dataclass(frozen=True)
class TaskNetwork:
    items: tuple[NetItem, ...]
    order: tuple[tuple[int, int], ...] = ()

    @staticmethod
    def sequence(*items: NetItem) -> TaskNetwork:
        return TaskNetwork(tuple(items), tuple((i, i + 1) for i in range(len(items) - 1)))

    @staticmethod
    def parallel(*items: NetItem) -> TaskNetwork:
        return TaskNetwork(tuple(items))


@dataclass(frozen=True)
class FixedRepair:
    """Pins ``task_id`` to refine into exactly ``actions`` (validator check 10). With
    ``assume_goal`` the task is left out and its goal assumed, as for a gap: the plan
    then shows the state in which the task would start (``PlanResult.reached``)."""

    task_id: str
    actions: tuple[GroundAction, ...]
    assume_goal: bool = False


@dataclass(frozen=True)
class MethodAttempt:
    method_id: str
    source: str
    reason: str
    failed_literal: Literal | None = None
    failed_rule: str | None = None


@dataclass(frozen=True)
class PlanFailure:
    task: TaskInstance | None  # None only for a failing top-level action
    state: State
    parent_chain: tuple[TaskInstance, ...]  # ancestors, outermost first
    methods_tried: tuple[MethodAttempt, ...] = ()
    failed_action: GroundAction | None = None
    reason: str = ""
    blocked: tuple[Literal, ...] = ()  # literals that blocked refinement (B_f for RAG-1)
    at_step: int = 0  # number of plan steps before the failure
    kind: Lit["no_method", "action_inapplicable", "depth_bound"] = "no_method"

    @property
    def state_digest(self) -> str:
        return self.state.digest()


@dataclass(frozen=True)
class PlanStep:
    index: int
    action: GroundAction
    task_path: tuple[str, ...]  # ancestor task ids, outermost first
    after: frozenset[int] = frozenset()  # steps that must precede it by network order

    @property
    def parent(self) -> str | None:
        return self.task_path[-1] if self.task_path else None


@dataclass(frozen=True)
class PartialOrderPlan:
    steps: tuple[PlanStep, ...]
    edges: frozenset[tuple[int, int]]  # (i, j): step i before step j

    def actions(self) -> list[GroundAction]:
        return [s.action for s in self.steps]

    def predecessors(self, index: int) -> list[int]:
        return sorted(i for i, j in self.edges if j == index)

    def __len__(self) -> int:
        return len(self.steps)


@dataclass(frozen=True)
class PlanResult:
    ok: bool
    plan: PartialOrderPlan | None
    final_state: State | None
    failure: PlanFailure | None = None
    gaps: tuple[PlanFailure, ...] = ()
    expansions: int = 0
    budget_exhausted: bool = False
    reached: dict[str, State] = field(default_factory=dict)  # state where each fixed task began


# ---- search internals ---------------------------------------------------------------


@dataclass(frozen=True)
class _Node:
    uid: int
    name: str
    args: tuple[str, ...]
    task: TaskInstance | None  # set for compound tasks
    depth: int
    key: tuple[int, ...]  # depth-first, left-to-right priority
    path: tuple[TaskInstance, ...]  # ancestors, outermost first
    after: frozenset[int]  # plan steps that must precede this node (direct only)


_Steps = tuple[PlanStep, "_Steps"] | None  # persistent cons list, newest first


@dataclass(frozen=True)
class _SearchState:
    state: State
    open: dict[int, _Node]
    preds: dict[int, frozenset[int]]
    succs: dict[int, frozenset[int]]
    steps: _Steps
    n_steps: int
    next_uid: int
    task_counts: dict[str, int]
    gaps: tuple[PlanFailure, ...] = ()

    def ready(self) -> _Node | None:
        best: _Node | None = None
        for uid, node in self.open.items():
            if not self.preds[uid] and (best is None or node.key < best.key):
                best = node
        return best


@dataclass
class _Alternative:
    method: Method
    binding: Binding


@dataclass
class _Stats:
    expansions: int = 0
    best_failure: PlanFailure | None = None
    reached: dict[str, State] = field(default_factory=dict)  # first state each fixed task began in
    no_method: dict[str, PlanFailure] = field(default_factory=dict)  # first such failure per task, in search order

    def fail(self, failure: PlanFailure) -> None:
        if self.best_failure is None or failure.at_step > self.best_failure.at_step:
            self.best_failure = failure


@dataclass
class _Frame:
    search: _SearchState
    node: _Node
    alternatives: Iterator[_Alternative]
    pending: _Alternative | None = field(default=None)


def _remove(
    ss: _SearchState, uid: int
) -> tuple[dict[int, _Node], dict[int, frozenset[int]], dict[int, frozenset[int]]]:
    open_ = dict(ss.open)
    preds = dict(ss.preds)
    succs = dict(ss.succs)
    del open_[uid]
    for s in succs.pop(uid):
        preds[s] = preds[s] - {uid}
    for p in preds.pop(uid):
        succs[p] = succs[p] - {uid}
    return open_, preds, succs


def _execute(ss: _SearchState, node: _Node, new_state: State) -> _SearchState:
    open_, preds, succs = _remove(ss, node.uid)
    index = ss.n_steps
    for s in ss.succs[node.uid]:
        open_[s] = replace(open_[s], after=open_[s].after | {index})
    step = PlanStep(index, GroundAction(node.name, node.args), tuple(t.id for t in node.path), node.after)
    return replace(ss, state=new_state, open=open_, preds=preds, succs=succs, steps=(step, ss.steps), n_steps=index + 1)


def _skip(
    ss: _SearchState, node: _Node, new_state: State | None = None, gap: PlanFailure | None = None
) -> _SearchState:
    """Remove a compound node without subtasks (empty method or assumed gap)."""
    open_, preds, succs = _remove(ss, node.uid)
    for s in ss.succs[node.uid]:
        open_[s] = replace(open_[s], after=open_[s].after | node.after)
    return replace(
        ss,
        state=new_state if new_state is not None else ss.state,
        open=open_,
        preds=preds,
        succs=succs,
        gaps=ss.gaps + ((gap,) if gap else ()),
    )


def _make_task(name: str, args: tuple[str, ...], counts: dict[str, int]) -> TaskInstance:
    key = task_key(name, args)
    n = counts.get(key, 0)
    counts[key] = n + 1
    return TaskInstance.of(name, *args, occurrence=n)


def _decompose(domain: Domain, ss: _SearchState, node: _Node, alt: _Alternative) -> _SearchState:
    open_, preds, succs = _remove(ss, node.uid)
    counts = dict(ss.task_counts)
    assert node.task is not None
    path = (*node.path, node.task)
    uids = [ss.next_uid + i for i in range(len(alt.method.subtasks))]
    for i, (uid, st) in enumerate(zip(uids, alt.method.subtasks, strict=True)):
        name, args = st.ground(alt.binding)
        task = _make_task(name, args, counts) if domain.is_task(name) else None
        open_[uid] = _Node(uid, name, args, task, node.depth + 1, (*node.key, i), path, node.after)
        preds[uid] = frozenset(ss.preds[node.uid])
        succs[uid] = frozenset(ss.succs[node.uid])
    for p in ss.preds[node.uid]:
        succs[p] = succs[p] | frozenset(uids)
    for s in ss.succs[node.uid]:
        preds[s] = preds[s] | frozenset(uids)
    for i, j in alt.method.order:
        succs[uids[i]] = succs[uids[i]] | {uids[j]}
        preds[uids[j]] = preds[uids[j]] | {uids[i]}
    return replace(
        ss,
        open=open_,
        preds=preds,
        succs=succs,
        next_uid=ss.next_uid + len(uids),
        task_counts=counts,
    )


def _bindings(domain: Domain, state: State, method: Method, task_args: tuple[str, ...]) -> Iterator[Binding]:
    n = len(task_args)
    base = dict(zip(method.param_vars[:n], task_args, strict=True))
    if method.binder is not None:
        for b in method.binder(state, base):
            merged = {**b, **base}
            if all(v in merged for v in method.param_vars):
                yield merged
        return
    free = method.params[n:]
    if not free:
        yield base
        return
    domains = [domain.objects_of_type(state, t) for _, t in free]
    for combo in itertools.product(*domains):
        yield {**base, **dict(zip((v for v, _ in free), combo, strict=True))}


def _no_effect(domain: Domain, state: State, action: GroundAction) -> bool:
    """True if applying ``action`` would change no fact and no ledger entry."""
    ga = domain.ground(action)
    return (
        all(a in state.facts for a in ga.add)
        and not any(a in state.facts for a in ga.effective_delete)
        and all(e in state.ledger for e in ga.ledger_add)
    )


def _check_method(
    domain: Domain, state: State, method: Method, binding: Binding, temporal: bool
) -> tuple[Literal | None, RuleResult | None]:
    for lit in method.pre:
        ground = substitute_literal(lit, binding)
        if not state.holds(ground):
            return ground, None
    if not method.guards:
        return None, None
    subject = GroundAction(method.task, tuple(binding[v] for v in method.param_vars))
    return None, domain.check_guards(state, method.guards, subject, temporal=temporal)


class _Planner:
    def __init__(
        self,
        domain: Domain,
        d_max: int,
        fixed: Sequence[FixedRepair],
        assume_gaps: bool,
        temporal: bool,
        use_learned: bool,
        node_budget: int | None,
        skip_satisfied: bool = False,
    ) -> None:
        self.domain = domain
        self.skip_satisfied = skip_satisfied
        self.d_max = d_max
        self.fixed = {f.task_id: f for f in fixed}
        self.assume_gaps = assume_gaps
        self.temporal = temporal
        self.use_learned = use_learned
        self.node_budget = node_budget
        self.stats = _Stats()

    def _methods(self, task: TaskInstance) -> list[Method]:
        pinned = self.fixed.get(task.id)
        if pinned is not None:
            schema = self.domain.tasks[task.name]
            subtasks = tuple(SubtaskTemplate(a.name, a.args) for a in pinned.actions)
            return [
                Method(
                    id=f"fixed:{task.id}",
                    task=task.name,
                    params=schema.params,
                    subtasks=subtasks,
                    order=Method.sequential(len(subtasks)),
                    source="fixed",
                )
            ]
        if self.use_learned:
            return self.domain.methods_for(task.name)
        return self.domain.encoded_methods(task.name)

    def _alternatives(self, state: State, node: _Node, attempts: list[MethodAttempt]) -> Iterator[_Alternative]:
        assert node.task is not None
        for method in self._methods(node.task):
            first_fail: tuple[Literal | None, RuleResult | None] | None = None
            found = False
            for binding in _bindings(self.domain, state, method, node.args):
                lit, rule = _check_method(self.domain, state, method, binding, self.temporal)
                if lit is None and rule is None:
                    found = True
                    yield _Alternative(method, binding)
                elif first_fail is None:
                    first_fail = (lit, rule)
            if not found:
                if first_fail is None:
                    attempts.append(MethodAttempt(method.id, method.source, "no binding"))
                else:
                    lit, rule = first_fail
                    if rule is not None:
                        reason, rule_id = f"rule {rule.rule_id}: {rule.message}", rule.rule_id
                    else:
                        reason, rule_id = f"precondition {lit} is false", None
                    attempts.append(MethodAttempt(method.id, method.source, reason, lit, rule_id))

    def run(self, initial: _SearchState) -> PlanResult:
        stack: list[_Frame] = []
        current: _SearchState | None = initial
        while True:
            if current is None:
                current = self._backtrack(stack)
                if current is None:
                    return self._result(None)
            if self.node_budget is not None and self.stats.expansions >= self.node_budget:
                return self._result(None, budget_exhausted=True)
            node = current.ready()
            if node is None:
                if current.open:
                    raise RuntimeError("task network has a cycle")
                return self._result(current)
            self.stats.expansions += 1
            current = self._expand(current, node, stack)

    def _expand(self, ss: _SearchState, node: _Node, stack: list[_Frame]) -> _SearchState | None:
        domain = self.domain
        if node.task is None:  # primitive action
            if self.skip_satisfied and _no_effect(domain, ss.state, GroundAction(node.name, node.args)):
                return _skip(ss, node)  # already done: re-refining a partly executed task
            app = domain.applicable(ss.state, GroundAction(node.name, node.args), temporal=self.temporal)
            if app.ok:
                return _execute(ss, node, domain.apply(ss.state, GroundAction(node.name, node.args)))
            self.stats.fail(
                PlanFailure(
                    task=node.path[-1] if node.path else None,
                    state=ss.state,
                    parent_chain=node.path[:-1],
                    failed_action=GroundAction(node.name, node.args),
                    reason=app.reason,
                    blocked=(app.failed_literal,) if app.failed_literal else (),
                    at_step=ss.n_steps,
                    kind="action_inapplicable",
                )
            )
            return None

        pinned = self.fixed.get(node.task.id)
        if pinned is not None:
            self.stats.reached.setdefault(node.task.id, ss.state)
            if pinned.assume_goal:
                goal = domain.task_goal(node.task)
                add = [lit.atom for lit in goal if lit.positive]
                assumed = ss.state.with_facts(add=add, delete=[lit.atom for lit in goal if not lit.positive])
                return _skip(ss, node, assumed)
        if self.skip_satisfied and node.task.id not in self.fixed:
            goal = domain.task_goal(node.task)
            if goal and ss.state.holds_all(goal):
                return _skip(ss, node)  # achieved already: re-refining it would redo finished work

        attempts: list[MethodAttempt] = []
        if node.depth >= self.d_max:
            alternatives: Iterator[_Alternative] = iter(())
            attempts.append(MethodAttempt("*", "-", f"depth bound d_max={self.d_max}"))
        else:
            alternatives = self._alternatives(ss.state, node, attempts)
        first = next(alternatives, None)
        if first is None:
            failure = PlanFailure(
                task=node.task,
                state=ss.state,
                parent_chain=node.path,
                methods_tried=tuple(attempts),
                reason=f"no method can refine {node.task.id}",
                blocked=tuple(a.failed_literal for a in attempts if a.failed_literal is not None),
                at_step=ss.n_steps,
                kind="depth_bound" if node.depth >= self.d_max else "no_method",
            )
            self.stats.no_method.setdefault(node.task.id, failure)
            if self.assume_gaps:
                goal = self.domain.task_goal(node.task)
                assumed = ss.state.with_facts(
                    add=[lit.atom for lit in goal if lit.positive],
                    delete=[lit.atom for lit in goal if not lit.positive],
                )
                return _skip(ss, node, assumed, failure)
            self.stats.fail(failure)
            return None
        stack.append(_Frame(ss, node, alternatives, first))
        return self._backtrack(stack)

    def _backtrack(self, stack: list[_Frame]) -> _SearchState | None:
        while stack:
            frame = stack[-1]
            alt = frame.pending
            if alt is None:
                stack.pop()
                continue
            frame.pending = next(frame.alternatives, None)
            if frame.pending is None:
                stack.pop()  # last alternative: no need to keep the choice point
            if alt.method.subtasks:
                return _decompose(self.domain, frame.search, frame.node, alt)
            return _skip(frame.search, frame.node)
        return None

    def _result(self, final: _SearchState | None, budget_exhausted: bool = False) -> PlanResult:
        if final is None:
            return PlanResult(
                ok=False,
                plan=None,
                final_state=None,
                failure=self.stats.best_failure,
                # with assume_gaps, the tasks no method could refine on the way (a later
                # action may still fail when an assumed goal leaves out a side effect)
                gaps=tuple(self.stats.no_method.values()) if self.assume_gaps else (),
                expansions=self.stats.expansions,
                budget_exhausted=budget_exhausted,
                reached=dict(self.stats.reached),
            )
        steps: list[PlanStep] = []
        cell = final.steps
        while cell is not None:
            steps.append(cell[0])
            cell = cell[1]
        steps.reverse()
        plan = PartialOrderPlan(tuple(steps), self._edges(final, steps))
        return PlanResult(
            ok=not final.gaps,
            plan=plan,
            final_state=final.state,
            failure=final.gaps[0] if final.gaps else None,
            gaps=final.gaps,
            expansions=self.stats.expansions,
            reached=dict(self.stats.reached),
        )

    def _edges(self, final: _SearchState, steps: list[PlanStep]) -> frozenset[tuple[int, int]]:
        network = frozenset((i, s.index) for s in steps for i in s.after)
        return transitive_reduction(len(steps), network | deorder(self.domain, [s.action for s in steps]))


def transitive_reduction(n: int, edges: Iterable[tuple[int, int]]) -> frozenset[tuple[int, int]]:
    """Drop every edge implied by a longer path. Edges must go forward (i < j), which
    holds for plan steps because they are numbered in progression order."""
    preds: list[list[int]] = [[] for _ in range(n)]
    for i, j in edges:
        if not i < j:
            raise ValueError(f"edge ({i}, {j}) does not go forward")
        preds[j].append(i)
    reach = [0] * n  # bit i set in reach[j]: step i precedes step j
    kept: set[tuple[int, int]] = set()
    for j in range(n):
        ps = sorted(set(preds[j]), reverse=True)
        for i in ps:
            reach[j] |= reach[i] | (1 << i)
        for i in ps:
            if not any(p != i and (reach[p] >> i) & 1 for p in ps):
                kept.add((i, j))
    return frozenset(kept)


def deorder(
    domain: Domain, actions: Sequence[GroundAction], ignore: frozenset[str] = frozenset()
) -> frozenset[tuple[int, int]]:
    """Causal, threat and write-order edges of a totally ordered plan.

    Step j is ordered after step i when i last wrote (added or deleted) an atom that j
    reads in its preconditions, when j writes an atom that i read since its last write,
    or when both write the same atom. Numeric effects count as writes of their fluent.
    Rule guards read fluents opaquely and are re-checked by the scheduler and the
    simulator, not here.

    ``ignore`` lists predicate (and fluent) names whose atoms create no edges; the
    scheduler uses it to drop unit bookkeeping, which it re-derives from unit spans.
    """
    edges: set[tuple[int, int]] = set()
    last_writer: dict[Atom, int] = {}
    readers: dict[Atom, list[int]] = {}
    for j, ga in enumerate(actions):
        grounded = domain.ground(ga)
        for lit in grounded.pre:
            if lit.atom[0] in ignore:
                continue
            w = last_writer.get(lit.atom)
            if w is not None:
                edges.add((w, j))
            readers.setdefault(lit.atom, []).append(j)
        writes: Iterable[Atom] = itertools.chain(
            grounded.add,
            grounded.delete,
            (("@fluent", *e.key) for e in grounded.num_effects if e.key[0] not in ignore),
        )
        for atom in set(writes):
            if atom[0] in ignore:
                continue
            w = last_writer.get(atom)
            if w is not None and w != j:
                edges.add((w, j))
            edges.update((r, j) for r in readers.get(atom, []) if r != j)
            last_writer[atom] = j
            readers[atom] = []
    return frozenset(edges)


def _initial(network: TaskNetwork, state: State, domain: Domain) -> _SearchState:
    open_: dict[int, _Node] = {}
    counts: dict[str, int] = {}
    for uid, item in enumerate(network.items):
        if isinstance(item, TaskInstance):
            counts[task_key(item.name, item.args)] = counts.get(task_key(item.name, item.args), 0) + 1
            open_[uid] = _Node(uid, item.name, item.args, item, 0, (uid,), (), frozenset())
        else:
            if not domain.is_action(item.name):
                raise ValueError(f"unknown action {item.name!r} in task network")
            open_[uid] = _Node(uid, item.name, item.args, None, 0, (uid,), (), frozenset())
    preds: dict[int, frozenset[int]] = {u: frozenset() for u in open_}
    succs: dict[int, frozenset[int]] = {u: frozenset() for u in open_}
    for i, j in network.order:
        succs[i] = succs[i] | {j}
        preds[j] = preds[j] | {i}
    return _SearchState(state, open_, preds, succs, None, 0, len(open_), counts)


def plan(
    domain: Domain,
    state: State,
    network: TaskNetwork,
    *,
    d_max: int,
    fixed: Sequence[FixedRepair] = (),
    assume_gaps: bool = False,
    temporal: bool = True,
    use_learned: bool = True,
    node_budget: int | None = None,
    skip_satisfied: bool = False,
) -> PlanResult:
    """Refine ``network`` from ``state``. See the module docstring.

    ``skip_satisfied`` treats an action whose effects all already hold, and a compound
    task whose declared goal holds, as done (no steps, preconditions not checked). It is
    for re-refining a partly executed task from the state execution reached; normal
    planning leaves it off."""
    if d_max < 1:
        raise ValueError("d_max must be at least 1")
    planner = _Planner(domain, d_max, fixed, assume_gaps, temporal, use_learned, node_budget, skip_satisfied)
    with timed("htn_plan"):
        return planner.run(_initial(network, state, domain))
