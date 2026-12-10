"""Classical state-space planners over the ground actions of a domain: A* and greedy
best-first search (GBFS), the standard alternatives to HTN planning.

Both search forward from a state to a goal (a set of literals) over every action schema of
the domain, with no methods, no task network and none of the repair search's reductions
(no relevance pruning, no focus on the gap's aircraft, no symmetry between units). Each
action costs 1, so A* minimises plan length. A* orders by (g + h, h), GBFS by (h, g).

Two heuristics:

- ``goal_count``: the number of unmet goal literals; cheap, not admissible (one action can
  meet several goal literals), the usual textbook choice;
- ``hadd``: the additive heuristic of HSP (Bonet and Geffner), computed on the delete
  relaxation layer by layer: an atom costs 1 plus the summed costs of the preconditions of
  the cheapest action that first reaches it; negative preconditions, rule guards and
  numeric conditions are ignored in the relaxation; a negative goal literal costs what the
  cheapest action deleting the atom costs. Much better informed, much dearer per state, so
  GBFS with h_add evaluates a state when it is expanded, not when it is generated (lazy
  evaluation, as in Fast Downward), with successors queued at their parent's value.

Successors come from the repair search's grounder: each schema's positive preconditions
are joined against the current facts, and an action is kept only if it is applicable with
the non-temporal rule guards (validator check 5). Temporal rules (start-up windows,
deadlines) are left to the scheduler, as in the HTN planner's partial-order plans. A
state is identified by its facts, as in the repair search.
"""

from __future__ import annotations

import heapq
import itertools
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Literal as Lit

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.state import Atom, Literal, State
from nshtn.repair.search import SearchConfig, _Grounder

Algorithm = Lit["astar", "gbfs"]
ALGORITHMS: tuple[Algorithm, ...] = ("astar", "gbfs")


Heuristic = Lit["goal_count", "hadd"]


@dataclass(frozen=True)
class StateSpaceConfig:
    algorithm: Algorithm = "astar"
    heuristic: Heuristic = "goal_count"
    node_budget: int = 20_000  # expansions
    wall_s: float = 10.0
    max_len: int | None = None  # None: no bound on plan length
    max_solutions: int = 1  # with ``accept``: solutions offered before giving up
    max_free_enum: int = 64


@dataclass
class StateSpaceResult:
    solutions: list[list[GroundAction]] = field(default_factory=list)
    accepted: list[GroundAction] | None = None
    nodes: int = 0  # expansions
    generated: int = 0
    wall_ms: float = 0.0
    budget_hit: bool = False
    best_h: float | None = None  # lowest heuristic value reached (progress when unsolved)
    unmet_left: int | None = None  # fewest unmet goal literals in any expanded state
    grounding_timeout: bool = False  # h_add: the relaxed task could not be grounded in time

    @property
    def plan(self) -> list[GroundAction] | None:
        return self.accepted if self.accepted is not None else (self.solutions[0] if self.solutions else None)


class HAdd:
    """The additive heuristic on the delete relaxation (see the module docstring).

    The relaxed task is grounded once, from the start state: every action reachable when
    facts are only ever added (negative preconditions, guards and numeric conditions
    ignored), which covers every state the real search can reach. Each evaluation is then a
    generalised Dijkstra over those actions (Knuth's algorithm): an action fires when its
    last precondition is settled, at 1 plus the summed costs of its preconditions."""

    INF = 10**9

    def __init__(
        self,
        domain: Domain,
        grounder: _Grounder,
        goal: frozenset[Literal],
        start: State,
        deadline: float | None = None,
    ) -> None:
        """``deadline`` (a ``time.perf_counter`` value): raise TimeoutError if grounding the
        relaxed task is not done by then."""
        ids: dict[Atom, int] = {}

        def aid(atom: Atom) -> int:
            if atom not in ids:
                ids[atom] = len(ids)
            return ids[atom]

        positives = {name: [lit for lit in domain.actions[name].pre if lit.positive] for name in grounder.schemas}
        reached: set[Atom] = set(start.facts)
        seen: set[GroundAction] = set()
        pre: list[list[int]] = []
        add: list[list[int]] = []
        dele: list[list[int]] = []
        while True:
            by_pred: dict[str, list[Atom]] = {}
            for atom in reached:
                by_pred.setdefault(atom[0], []).append(atom)
            new_atoms: set[Atom] = set()
            for name in grounder.schemas:
                if deadline is not None and time.perf_counter() > deadline:
                    raise TimeoutError("grounding the relaxed task")
                schema = domain.actions[name]
                types = dict(schema.params)
                for binding in grounder._join(start, positives[name], types, {}, by_pred):
                    for full in grounder._complete(start, schema.param_vars, types, binding):
                        ga = GroundAction(name, tuple(full[v] for v in schema.param_vars))
                        if ga in seen:
                            continue
                        seen.add(ga)
                        g = domain.ground(ga)
                        pre.append(sorted({aid(lit.atom) for lit in g.pre if lit.positive}))
                        add.append([aid(a) for a in g.add])
                        dele.append([aid(a) for a in g.delete])
                        new_atoms |= set(g.add) - reached
            if not new_atoms:
                break
            reached |= new_atoms
        self.ids = ids
        self.pre, self.add, self.dele = pre, add, dele
        self.by_pre: list[list[int]] = [[] for _ in ids]
        for a, ps in enumerate(pre):
            for x in ps:
                self.by_pre[x].append(a)
        self.free = [a for a, ps in enumerate(pre) if not ps]  # no positive precondition
        self.pos_goal = [lit.atom for lit in goal if lit.positive]
        self.neg_goal = [lit.atom for lit in goal if not lit.positive]
        self.actions = len(pre)

    def __call__(self, s: State) -> int:
        inf, ids = self.INF, self.ids
        cost = [inf] * len(ids)
        gone = [inf] * len(ids)
        left = [len(ps) for ps in self.pre]
        acc = [0] * len(self.pre)
        queue: list[tuple[int, int]] = []
        for atom in s.facts:
            x = ids.get(atom)
            if x is not None:
                cost[x] = 0
                queue.append((0, x))

        def fire(a: int) -> None:
            c = 1 + acc[a]
            for x in self.add[a]:
                if c < cost[x]:
                    cost[x] = c
                    heapq.heappush(queue, (c, x))
            for x in self.dele[a]:
                if c < gone[x]:
                    gone[x] = c

        for a in self.free:
            fire(a)
        heapq.heapify(queue)
        while queue:
            c, x = heapq.heappop(queue)
            if c > cost[x]:
                continue
            for a in self.by_pre[x]:
                left[a] -= 1
                acc[a] += c
                if left[a] == 0:
                    fire(a)
        h = 0
        for atom in self.pos_goal:
            x = ids.get(atom)
            h += inf if x is None else cost[x]
        for atom in self.neg_goal:
            if atom in s.facts:
                x = ids.get(atom)
                h += inf if x is None else gone[x]
        return min(h, inf)


def statespace_search(
    domain: Domain,
    state: State,
    goal: Iterable[Literal],
    *,
    schemas: Iterable[str] | None = None,
    cfg: StateSpaceConfig | None = None,
    accept: Callable[[list[GroundAction]], bool] | None = None,
) -> StateSpaceResult:
    """Search from ``state`` for an action sequence after which every ``goal`` literal
    holds. Without ``accept`` the first solution is returned; with it, solutions are offered
    to ``accept`` (e.g. the validator) until one is taken or ``max_solutions`` are refused."""
    cfg = cfg or StateSpaceConfig()
    goal = frozenset(goal)
    names = sorted(schemas) if schemas is not None else sorted(domain.actions)
    grounder = _Grounder(domain, names, {}, frozenset(), SearchConfig(max_free_enum=cfg.max_free_enum))
    result = StateSpaceResult()
    t0 = time.perf_counter()
    counter = itertools.count()

    def unmet(s: State) -> int:
        return sum(not s.holds(lit) for lit in goal)

    def key(g: int, h: int) -> tuple[int, int]:
        return (g + h, h) if cfg.algorithm == "astar" else (h, g)

    hadd = None
    if cfg.heuristic == "hadd":
        try:
            hadd = HAdd(domain, grounder, goal, state, deadline=t0 + cfg.wall_s)
        except TimeoutError:
            result.budget_hit = True
            result.grounding_timeout = True
            result.wall_ms = (time.perf_counter() - t0) * 1000
            return result
    lazy = hadd is not None

    def h_of(s: State) -> int:
        return hadd(s) if hadd is not None else unmet(s)

    h0 = h_of(state)
    queue: list[tuple[tuple[int, int], int, int, State, tuple[GroundAction, ...]]] = [
        (key(0, h0), next(counter), 0, state, ())
    ]
    best_g = {state.facts: 0}
    expanded: set[frozenset[Atom]] = set()
    while queue:
        if result.nodes >= cfg.node_budget or time.perf_counter() - t0 > cfg.wall_s:
            result.budget_hit = True
            break
        _, _, g, s, seq = heapq.heappop(queue)
        if best_g.get(s.facts, g) < g or (lazy and s.facts in expanded):
            continue  # reached again more cheaply since it was queued
        expanded.add(s.facts)
        result.nodes += 1
        left = unmet(s)
        result.unmet_left = left if result.unmet_left is None else min(result.unmet_left, left)
        if left == 0:
            plan = list(seq)
            result.solutions.append(plan)
            if accept is None or accept(plan):
                result.accepted = plan if accept is not None else None
                break
            if len(result.solutions) >= cfg.max_solutions:
                break
            continue
        if cfg.max_len is not None and g >= cfg.max_len:
            continue
        h_here = h_of(s) if lazy else None  # lazy: evaluated on expansion, inherited by successors
        if h_here is not None:
            result.best_h = h_here if result.best_h is None else min(result.best_h, h_here)
            if h_here >= HAdd.INF:
                continue  # a dead end even in the relaxation
        for ga in grounder.successors(s):
            nxt = domain.apply(s, ga)
            if best_g.get(nxt.facts, g + 2) <= g + 1:
                continue
            best_g[nxt.facts] = g + 1
            result.generated += 1
            h = h_here if h_here is not None else unmet(nxt)
            if h_here is None:
                result.best_h = h if result.best_h is None else min(result.best_h, h)
            heapq.heappush(queue, (key(g + 1, h), next(counter), g + 1, nxt, (*seq, ga)))
    result.wall_ms = (time.perf_counter() - t0) * 1000
    return result
