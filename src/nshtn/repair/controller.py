"""The execution and repair loop.

The engine runs the plan; when it pauses, the monitor classifies the cause:

- a timing problem the scheduler could not absorb (a deadline that cannot be met),
  or no progress at all: stop safely with a status report;
- an action that failed, a unit that broke, or a lookahead that found a step certain
  to fail: re-refine the affected owner's top task (in Domain C, the tail visit's
  turnaround) from the predicted state with the encoded library. If that works it is
  an ENCODED_ALTERNATIVE (or a NEW_BRANCH when an observation caused it): splice and
  resume, no ladder, no LLM;
- otherwise it is a METHOD_GAP: refine again assuming gaps to pin the first task no
  method can refine, and climb the ladder (planner, learned methods, reschedule,
  bounded search, then the proposer only with a failure certificate). An admitted
  repair is spliced in and execution resumes; if nothing is admissible after the
  escalation levels, the episode stops safely.

Validator checks 8 and 10 are evaluated here, where the live plan is: check 10
re-refines the affected owners with the repair fixed in place and checks that the
whole remaining plan still executes; check 8 schedules the spliced plan and rejects a
repair that makes any off-block deadline unmeetable.
"""

from __future__ import annotations

import heapq
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.planner import (
    FixedRepair,
    MethodAttempt,
    PartialOrderPlan,
    PlanFailure,
    PlanResult,
    PlanStep,
    TaskNetwork,
    plan,
)
from nshtn.core.state import State
from nshtn.core.tasks import TaskInstance
from nshtn.repair.ladder import Ladder, LadderConfig, LadderOutcome
from nshtn.repair.monitor import Outcome
from nshtn.repair.proposal import Rejection
from nshtn.repair.proposers.base import Proposer
from nshtn.repair.proposers.chathtn import VERIFIER
from nshtn.repair.splice import Splice, assume_routed, splice
from nshtn.repair.validator import FORMAT_ONLY, CheckFn, GapContext, Validator, ValidatorConfig
from nshtn.sim.engine import Engine, EpisodeResult, Fixed
from nshtn.timing import timed


class OwnerAdapter(Protocol):
    """Domain knowledge the loop needs: who owns a step, and the owner's top task."""

    symmetric_types: tuple[str, ...]
    routed: frozenset[str]  # predicates the scheduler re-establishes when it chooses and routes units

    def owner_of(self, action: GroundAction, state: State) -> str | None: ...

    def owner_task(self, owner: str) -> TaskInstance: ...

    def owners_in(self, actions: Sequence[GroundAction], state: State) -> set[str]: ...

    def focus(self, task: TaskInstance, state: State) -> dict[str, frozenset[str]]: ...

    def route(self, state: State, action: GroundAction) -> State:
        """The state as the scheduler would make it for this step: the unit it names is
        free, working and where the step needs it (the scheduler chooses and routes
        units), so the splice check and the lookahead see only changes in the world."""
        ...

    def vacated(self, state: State, owners: set[str]) -> State:
        """The state once the others these owners wait for have left (Domain C: the
        aircraft on their stands), so that waiting is not mistaken for being broken."""
        ...

    def waits(self, action: GroundAction, state: State) -> bool:
        """The step fails in this state only until another owner leaves."""
        ...

    def committed(self, action: GroundAction, state: State) -> bool:
        """An unstarted step that runs even when its owner is replanned, because it ends
        something already under way (Domain C: releasing a unit that is attached)."""
        ...

    def bank_network(self, state: State, owners: Sequence[str]) -> TaskNetwork:
        """The whole remaining problem's top network (for the full-replanning baseline):
        what has not begun, plus the top tasks of ``owners`` that have begun, in the
        order given (the order in which they finish under the current schedule)."""
        ...


@dataclass(frozen=True)
class RepairConfig:
    d_max: int
    node_budget: int
    ladder: LadderConfig = field(default_factory=LadderConfig)
    validator: ValidatorConfig = field(default_factory=ValidatorConfig)
    max_repairs: int = 20
    max_owners: int = 6  # owners replanned together when a change breaks several
    grounding: CheckFn | None = None  # check 9: the repair's actions are covered by procedures in force
    # baselines and ablations of the M8 campaign (v3 is the system):
    #   static: no recovery; the first failure that needs a new plan stops the episode
    #   replan: full replanning; every failure replans all remaining work with the
    #           encoded library (no local repair, no ladder); if that fails, stop
    #   chathtn: full replanning whose planner asks a language model to decompose each
    #           task the library cannot refine, checked by the operator model only
    mode: str = "v3"
    # the "no validation" ablation: the proposer's output passes only a format gate, is
    # spliced in unchecked, and the monitor's lookahead checks physical preconditions only
    naive: bool = False
    # v3.3, when no repair is admissible at any level, in this order, before a safe stop:
    joint: bool = True  # joint repair of the aircraft that interact with the gap's owner
    late: bool = True  # a repair refused only for the off-block deadline: that flight fails, the rest goes on
    fallback_replan: bool = True  # full replanning of all remaining work with the encoded library
    # Technical revision (PLAN.md A73), off in v3.3: when an owner is replanned (check 10, and
    # locating its gap), the remaining steps of a task already under way are kept and finished
    # as planned, as full replanning does, instead of being replanned. Without it, units already
    # positioned for that task are neither free nor released in the planning state, and a task
    # such as loading cannot be planned again (the false refusal of T5 seed 26).
    keep_under_way: bool = False
    # Review of the paper draft (PLAN.md A79): the proposer's output passes a validator with only
    # these checks instead of all of them (6: the operator model; 8: and records and deadlines);
    # the full validator still judges it in the background (the shadow verdict). Rungs 1-4 and
    # learned methods keep the full validator, as in the "no validation" ablation.
    gate_checks: tuple[int, ...] | None = None
    # the ChatHTN-style baseline (mode "chathtn") verified by all checks instead of checks 1-6
    chathtn_full: bool = False


class _Site:
    """RepairSite for one gap at one paused moment of the engine."""

    def __init__(
        self,
        controller: RepairController,
        owner: str,
        chain: tuple[TaskInstance, ...],
        drop: set[int],
        at_gap: State | None = None,
        trigger: int | None = None,
    ) -> None:
        self.c = controller
        self.trigger = trigger  # the step that failed or would fail: its task is never kept as it is
        self.domain = controller.domain
        self.owner = owner
        self.chain = chain  # ancestors of the gap task, outermost first
        self.drop = drop
        self.state = controller.engine.predicted_state()  # now, with the actions in flight done
        # where the gap task starts once the owner's earlier work is done: repairs are
        # searched and validated (checks 4 to 7) there; check 10 replans from now
        self.at_gap = at_gap if at_gap is not None else self.planning_state({owner})[1]
        self._splices: dict[tuple[str, tuple[GroundAction, ...]], Splice | Rejection] = {}
        self._alone: dict[str, bool] = {}

    def predicted_state(self) -> State:
        return self.at_gap

    def planning_state(self, owners: set[str], relaxed: bool = False) -> tuple[list[int], State]:
        """The owners' committed steps, and the state replanning starts from (now, with
        those steps done). Committed: the owners' steps outside their top tasks (bank-level
        work such as a stand allocation, kept as it is), and the tail of a task already
        achieved, which replanning would skip (a stand's stairs, kept to departure, are
        not a tail)."""
        engine, adapter = self.c.engine, self.c.adapter
        mine = set(self.c.owned_steps(owners))
        paths = {s.index: s.task_path for s in engine.plan.steps}
        outside = {
            i
            for i, a in engine.actions.items()
            if i not in engine.started and i not in mine and adapter.owner_of(a, self.state) in owners
        }
        tails = {
            i
            for i in mine
            if adapter.committed(engine.actions[i], self.state)
            and any(self._achieved(task_id) for task_id in paths.get(i, ())[1:])
        }
        state = self.state
        if self.c.cfg.keep_under_way:
            tails |= self._under_way(mine - tails - outside, state)
        committed = sorted(outside | tails)
        for i in committed:
            state = self.domain.apply(state, engine.actions[i])
        if relaxed:
            # replanning chooses units as placeholders (the scheduler assigns and sequences
            # them): a unit other owners hold now counts as back once they release it
            for i in sorted(engine.actions):
                a = engine.actions[i]
                if (
                    i not in engine.started
                    and adapter.owner_of(a, self.state) not in owners
                    and adapter.committed(a, state)
                ):
                    state = self.domain.apply(state, a)
        # an owner that waits for another to leave is planned as if it had left; the splice
        # check then places its steps after the other's
        return committed, adapter.vacated(state, owners)

    def _under_way(self, steps: set[int], state: State) -> set[int]:
        """Of ``steps``, those of a task already under way that can still be finished as
        planned: in plan order, while each is applicable (a step that no longer is, such as
        one whose unit has failed, leaves that task to be replanned). The task of the step that
        failed (or would fail) and the gap's chain are never kept."""
        engine = self.c.engine
        paths = {s.index: s.task_path for s in engine.plan.steps}
        under_way = {paths[j][-1] for j in engine.started if paths.get(j)}
        chain = {t.id for t in self.chain} | set(paths.get(self.trigger, ())[-1:] if self.trigger is not None else ())
        order = sorted(steps, key=lambda i: (engine.schedule.start.get(i, 0), i))
        broken: set[str] = set()
        while True:  # a task that cannot be finished is left out whole, and the rest checked again
            kept: set[int] = set()
            now = state
            for i in order:
                path = paths.get(i, ())
                task = path[-1] if path else None
                if task is None or task not in under_way or task in broken or task in chain:
                    continue
                if not self.domain.applicable(now, engine.actions[i], temporal=False).ok:
                    broken.add(task)
                    break
                kept.add(i)
                now = self.domain.apply(now, engine.actions[i])
            else:
                return kept

    def _achieved(self, task_id: str) -> bool:
        name, _, rest = task_id.partition("(")
        if name not in self.domain.tasks:
            return False
        args = tuple(a for a in rest.split(")")[0].split(",") if a)
        goal = self.domain.tasks[name].goal_for(args)
        return bool(goal) and self.state.holds_all(goal)

    def refine(self, task: TaskInstance, *, use_learned: bool, temporal: bool) -> PlanResult:
        cfg = self.c.cfg
        return plan(
            self.domain,
            self.at_gap,
            TaskNetwork.sequence(task),
            d_max=cfg.d_max,
            node_budget=cfg.node_budget,
            use_learned=use_learned,
            temporal=temporal,
            skip_satisfied=True,
        )

    def parent(self, task: TaskInstance) -> TaskInstance | None:
        ids = [t.id for t in self.chain]
        i = ids.index(task.id) if task.id in ids else len(ids)
        while i > 0:
            i -= 1
            candidate = self.chain[i]
            # a task without a goal cannot be checked (check 6 would pass anything)
            if self.domain.tasks[candidate.name].repairable and self.domain.task_goal(candidate):
                return candidate
        return None

    def reschedule(self) -> bool:
        engine = self.c.engine
        _, schedule = engine.scheduler.build(engine.plan, engine.actions, self.state, engine._fixed())
        return schedule.ok

    def splice_for(self, task: TaskInstance, actions: Sequence[GroundAction]) -> Splice | Rejection:
        key = (task.id, tuple(actions))
        if key not in self._splices:
            self._splices[key] = self._splice(task, actions)
        return self._splices[key]

    def naive_splice(self, task: TaskInstance, actions: Sequence[GroundAction], failed: int | None) -> Splice:
        """The "no validation" ablation, for an unchecked repair after which the rest of the
        plan cannot be planned: it replaces the gap task's remaining steps (and the step that
        failed) as given and runs first; the rest of the plan is kept as it was. Nothing is
        checked, so whatever breaks shows up in execution."""
        engine, adapter = self.c.engine, self.c.adapter
        paths = {s.index: s.task_path for s in engine.plan.steps}
        drop = {i for i in engine.actions if i not in engine.started and task.id in paths.get(i, ())}
        if failed is not None and failed not in engine.started:
            drop.add(failed)
        path = (*(t.id for t in self.chain), task.id)
        steps = tuple(
            PlanStep(index=k, action=a, task_path=path, after=frozenset({k - 1}) if k else frozenset())
            for k, a in enumerate(actions)
        )
        replacement = PartialOrderPlan(steps, frozenset((k - 1, k) for k in range(1, len(steps))))
        spliced = splice(
            self.domain,
            engine.plan,
            engine.actions,
            engine.started,
            drop,
            replacement,
            self.state,
            dispatch_order=_dispatch_order(engine),
            routed=adapter.routed,
            route=adapter.route,
            tolerate=lambda a, s: True,
        )
        assert isinstance(spliced, Splice)  # nothing is checked, so nothing can block it
        return spliced

    def _task_done(self, path: tuple[str, ...], state: State) -> bool:
        """Whether the innermost task on ``path`` has a goal that already holds."""
        if not path:
            return True
        name, _, rest = path[-1].split("#")[0].partition("(")
        task = TaskInstance.of(name, *(x for x in rest.rstrip(")").split(",") if x))
        goal = self.domain.task_goal(task) if name in self.domain.tasks else frozenset()
        return bool(goal) and state.holds_all(goal)

    def replan_all(self, fixed: Sequence[FixedRepair] = ()) -> Splice | Rejection:
        """Full replanning (baseline): the planner runs again on the whole problem (the
        bank's top network) from now, with the encoded library, and its plan replaces
        every step not yet started. Work under way is finished as planned (an operator does
        not abandon a fuelling midway, and the library has no method to resume one); work
        already done is skipped, as in any re-refinement. ``fixed``: decompositions given
        for tasks the library cannot refine (the planning-time gap-filling baseline)."""
        engine, adapter, cfg = self.c.engine, self.c.adapter, self.c.cfg
        tails, start, network, unstarted = self._bank()
        result = plan(
            self.domain,
            start,
            network,
            d_max=cfg.d_max,
            node_budget=cfg.node_budget,
            fixed=fixed,
            skip_satisfied=True,
            use_learned=False,
        )
        if not result.ok or result.plan is None:
            reason = result.failure.reason if result.failure else "no plan"
            budget = f" (node budget of {cfg.node_budget} exhausted)" if result.budget_exhausted else ""
            return Rejection(check_id=10, message=f"full replanning failed: {reason}{budget}")
        spliced = splice(
            self.domain,
            engine.plan,
            engine.actions,
            engine.started,
            set(unstarted) - set(tails),
            result.plan,
            self.state,
            dispatch_order=_dispatch_order(engine),
            routed=adapter.routed,
            route=adapter.route,
            committed=tails,
            accept=self._orderable,
        )
        if isinstance(spliced, Splice):
            return spliced
        return Rejection(check_id=10, message=f"the replanned bank cannot be spliced: {spliced.message}")

    def bank_gap(self, fixed: Sequence[FixedRepair] = ()) -> PlanFailure | None:
        """The first task full replanning cannot achieve, given the decompositions so far:
        one that no method refines or, if there is none, one whose methods apply but contain
        a step that the state or a rule forbids (the deepest such failure, also when the
        search ran out of nodes looking for another way)."""
        _, start, network, _ = self._bank()

        def located(fills: Sequence[FixedRepair]) -> PlanResult:
            return plan(
                self.domain,
                start,
                network,
                d_max=self.c.cfg.d_max,
                node_budget=self.c.cfg.node_budget,
                fixed=fills,
                assume_gaps=True,
                skip_satisfied=True,
                use_learned=False,
            )

        found = located(fixed)
        filled = {f.task_id for f in fixed}
        gap = next((g for g in found.gaps if g.task is not None and g.task.id not in filled), None)
        failed = found.failure
        if gap is not None or failed is None or failed.task is None:
            return gap
        if failed.task.id in filled:
            return None
        # the gap is the whole task, so it starts where the task starts, not at the failed step
        began = located([*fixed, FixedRepair(failed.task.id, (), assume_goal=True)]).reached.get(failed.task.id)
        if began is None:
            return None
        why = f"its step {failed.failed_action} cannot run: {failed.reason}"
        return replace(failed, state=began, methods_tried=(MethodAttempt("*", "encoded", why),))

    def _bank(self) -> tuple[list[int], State, TaskNetwork, list[int]]:
        """For full replanning: the steps kept, the state after them, the remaining
        problem's network, and every unstarted step."""
        engine, adapter = self.c.engine, self.c.adapter
        unstarted = [i for i in sorted(engine.actions) if i not in engine.started]
        paths = {s.index: s.task_path for s in engine.plan.steps}
        under_way = {paths[j][-1] for j in engine.started if paths.get(j)}
        # kept, in order, before the replanned work: the remaining steps of a task under way
        # (until one is no longer executable, e.g. its unit failed: then that task is
        # replanned), and the release of a unit whose task is finished (replanning skips
        # finished tasks and with them their releases); a unit still needed to end a
        # service (stairs to end boarding) stays attached and is replanned with it
        tails: list[int] = []
        broken: set[str] = set()
        start = self.state
        for i in unstarted:
            a, path = engine.actions[i], paths.get(i, ())
            task = path[-1] if path else None
            finishing = task is not None and task in under_way and task not in broken
            release = adapter.committed(a, self.state) and self._task_done(path, start)
            if (finishing or release) and self.domain.applicable(start, a, temporal=False).ok:
                tails.append(i)
                start = self.domain.apply(start, a)
            elif finishing and task is not None:
                broken.add(task)
        # the owners whose work is not finished (the bank network alone would leave out
        # those whose top task has already begun), in the order in which they finish under
        # the current schedule, which is the order the planner needs: an aircraft still on
        # a stand must leave before the next one blocks in
        waiting = set(unstarted) - set(tails)
        last: dict[str, int] = {}
        for i, a in engine.actions.items():
            o = adapter.owner_of(a, self.state)
            if o is not None and i in engine.schedule.start:
                last[o] = max(last.get(o, engine.schedule.start[i]), engine.schedule.start[i])
        pending = {o for i in waiting if (o := adapter.owner_of(engine.actions[i], self.state)) is not None}
        owners = sorted(pending, key=lambda o: (last.get(o, 0), o))
        return tails, start, adapter.bank_network(start, owners), unstarted

    def _splice(self, task: TaskInstance, actions: Sequence[GroundAction]) -> Splice | Rejection:
        """Replan the owner (and any owner the repair names) with the repair fixed in
        place, and splice. When the change also breaks another owner's remaining steps (a
        failed stand GPU that a later aircraft on that stand was going to use), that
        owner is replanned too, up to ``max_owners``."""
        engine, adapter = self.c.engine, self.c.adapter
        owners = {self.owner} | adapter.owners_in(actions, self.state)
        fixed = [FixedRepair(task.id, tuple(actions))] if actions else []
        tolerated: set[str] = set()  # owners broken whatever the repair (their own gap comes later)
        # A tolerated owner may still not skip a step that only waits for another to leave:
        # some order should exist. If none does, that step is tolerated too (its own gap
        # comes later all the same). Each round adds an owner, tolerates one more or gives
        # up this condition, so the loop ends.
        may_wait = False
        while True:
            committed, start = self.planning_state(owners, relaxed=True)
            committed, _ = self.planning_state(owners)
            result = self._plan_owners(owners, start, fixed)
            if not result.ok or result.plan is None:
                reason = result.failure.reason if result.failure else "no plan"
                return Rejection(
                    check_id=10, message=f"the rest of {', '.join(sorted(owners))} cannot be planned: {reason}"
                )
            if actions and not any(task.id in s.task_path for s in result.plan.steps):
                return Rejection(check_id=10, message=f"the replanned network no longer contains {task.id}")
            drop = (set(self.drop) | set(self.c.owned_steps(owners))) - set(committed)
            spliced = splice(
                self.domain,
                engine.plan,
                engine.actions,
                engine.started,
                drop,
                result.plan,
                self.state,
                dispatch_order=_dispatch_order(engine),
                routed=adapter.routed,
                route=adapter.route,
                committed=committed,
                tolerate=lambda a, s, any_step=may_wait: (  # type: ignore[misc]
                    adapter.owner_of(a, self.state) in tolerated and (any_step or not adapter.waits(a, s))
                ),
                accept=self._orderable,
            )
            if isinstance(spliced, Splice):
                return replace(spliced, owners=tuple(sorted(owners)))
            more = {o for a in spliced.blocked if (o := adapter.owner_of(a, self.state)) is not None} - owners
            if not more or len(owners) >= self.c.cfg.max_owners:
                return Rejection(check_id=10, message=f"the remaining plan breaks: {spliced.message}")
            if more <= tolerated:
                if may_wait:
                    return Rejection(check_id=10, message=f"the remaining plan breaks: {spliced.message}")
                may_wait = True
                continue
            for o in more - tolerated:
                (tolerated if self._broken_alone(o) else owners).add(o)

    def joint(self, task: TaskInstance, repairs: Sequence[Sequence[GroundAction]]) -> tuple[Splice, list[str]] | None:
        """Joint repair (v3.3): the gap's owner cannot be repaired alone because other
        aircraft hold what it needs (a stand, a unit). Replan it together with the aircraft
        it interacts with: first those on its stand, then those whose units it shares, at
        most ``max_owners``. For each group the owners are planned in three orders: as they
        finish under the current schedule, with the gap's owner last (it waits for the
        others), and first (they wait for it). Each of ``repairs`` (sequences refused only by
        the global check) is tried fixed in place, after the empty repair. A joint plan is
        taken only if it passes the splice check and the schedule meets every deadline."""
        engine, adapter = self.c.engine, self.c.adapter
        rank = self._finish_order()
        for group in self._interacting():
            by_finish = sorted(group, key=lambda o: (rank.get(o, 0), o))
            rest = [o for o in by_finish if o != self.owner]
            orders = [by_finish, [*rest, self.owner], [self.owner, *rest]]
            for k, order in enumerate(orders):
                if order in orders[:k]:
                    continue
                for actions in ([], *repairs):
                    owners = group | adapter.owners_in(actions, self.state)
                    if len(owners) > self.c.cfg.max_owners:
                        continue
                    committed, start = self.planning_state(owners, relaxed=True)
                    committed, _ = self.planning_state(owners)
                    fixed = [FixedRepair(task.id, tuple(actions))] if actions else []
                    result = self._plan_owners(owners, start, fixed, [*order, *sorted(owners - group)])
                    if not result.ok or result.plan is None:
                        continue
                    if actions and not any(task.id in s.task_path for s in result.plan.steps):
                        continue
                    spliced = splice(
                        self.domain,
                        engine.plan,
                        engine.actions,
                        engine.started,
                        (set(self.drop) | set(self.c.owned_steps(owners))) - set(committed),
                        result.plan,
                        self.state,
                        dispatch_order=_dispatch_order(engine),
                        routed=adapter.routed,
                        route=adapter.route,
                        committed=committed,
                        accept=self._orderable,
                    )
                    if isinstance(spliced, Splice) and self.schedule_check(spliced) is None:
                        return spliced, sorted(owners)
        return None

    def _finish_order(self) -> dict[str, int]:
        """When each owner's last step starts under the current schedule."""
        engine, adapter = self.c.engine, self.c.adapter
        last: dict[str, int] = {}
        for i, a in engine.actions.items():
            o = adapter.owner_of(a, self.state)
            if o is not None and i in engine.schedule.start:
                last[o] = max(last.get(o, engine.schedule.start[i]), engine.schedule.start[i])
        return last

    def _interacting(self) -> list[set[str]]:
        """Groups of owners to replan jointly, smallest first: the gap's owner with those
        that work at the same location, then also those that use a unit it uses, nearest in
        the schedule first; each with unstarted work, at most ``max_owners`` in a group."""
        engine, adapter = self.c.engine, self.c.adapter
        pending = {
            o
            for i, a in engine.actions.items()
            if i not in engine.started and (o := adapter.owner_of(a, self.state)) is not None
        }
        spans = engine.spec.spans
        mine = [sp for sp in spans if sp.group == self.owner]
        places = {sp.location for sp in mine}
        units = {engine.schedule.unit_of.get(sp.id, sp.unit) for sp in mine}
        units |= {u for sp in mine for u in sp.candidates}
        mean = sum(engine.schedule.start.get(sp.first, 0) for sp in mine) / len(mine) if mine else 0.0

        def near(o: str) -> float:
            at = [engine.schedule.start.get(sp.first, 0) for sp in spans if sp.group == o]
            return min((abs(t - mean) for t in at), default=0.0)

        here = {sp.group for sp in spans if sp.location in places and sp.group in pending} - {self.owner}
        shared = {
            sp.group for sp in spans if sp.group in pending and engine.schedule.unit_of.get(sp.id, sp.unit) in units
        } - {self.owner}
        groups: list[set[str]] = []
        chosen = {self.owner}
        for pool in (here, shared - here):
            for o in sorted(pool, key=lambda o: (near(o), o)):
                if len(chosen) >= self.c.cfg.max_owners:
                    break
                chosen = chosen | {o}
                if len(chosen) in (2, 3, self.c.cfg.max_owners):
                    groups.append(chosen)
        if len(chosen) > 1 and chosen not in groups:
            groups.append(chosen)
        return groups

    def _plan_owners(
        self, owners: set[str], start: State, fixed: list[FixedRepair], order: Sequence[str] | None = None
    ) -> PlanResult:
        """Replan the owners' top tasks one after another, in the order their work had in
        the plan (as the bank was planned) or in ``order``, each from the state the previous one leaves;
        the plans are merged without edges between owners (deordering adds the causal
        ones). Interleaving them in one network lets a later aircraft take units an
        earlier one needs."""
        engine, cfg = self.c.engine, self.c.cfg
        first: dict[str, int] = {}
        for s in engine.plan.steps:
            o = self.c.adapter.owner_of(s.action, self.state)
            if o in owners:
                first.setdefault(o, s.index)
        ordered = (
            list(order)
            if order is not None
            else sorted(owners, key=lambda o: (first.get(o, len(engine.plan.steps)), o))
        )
        state, expansions = start, 0
        steps: list[PlanStep] = []
        edges: set[tuple[int, int]] = set()
        for o in ordered:
            result = plan(
                self.domain,
                state,
                TaskNetwork.sequence(self.c.adapter.owner_task(o)),
                d_max=cfg.d_max,
                node_budget=cfg.node_budget,
                fixed=fixed,
                skip_satisfied=True,
                use_learned=False,
            )
            expansions += result.expansions
            if not result.ok or result.plan is None or result.final_state is None:
                return result
            off = len(steps)
            steps += [
                replace(s, index=s.index + off, after=frozenset(a + off for a in s.after)) for s in result.plan.steps
            ]
            edges |= {(i + off, j + off) for i, j in result.plan.edges}
            state = result.final_state
        return PlanResult(
            ok=True,
            plan=PartialOrderPlan(tuple(steps), frozenset(edges)),
            final_state=state,
            expansions=expansions,
        )

    def _broken_alone(self, owner: str) -> bool:
        """The owner's remaining work cannot be planned even without any repair, and not
        because it waits for another owner to leave."""
        if owner not in self._alone:
            _, start = self.planning_state({owner}, relaxed=True)
            result = plan(
                self.domain,
                start,
                TaskNetwork.sequence(self.c.adapter.owner_task(owner)),
                d_max=self.c.cfg.d_max,
                node_budget=self.c.cfg.node_budget,
                skip_satisfied=True,
                use_learned=False,
            )
            self._alone[owner] = not result.ok
        return self._alone[owner]

    def global_check(self, task: TaskInstance, actions: Sequence[GroundAction]) -> Rejection | None:
        result = self.splice_for(task, actions)
        return result if isinstance(result, Rejection) else None

    def temporal_check(self, task: TaskInstance, actions: Sequence[GroundAction]) -> Rejection | None:
        result = self.splice_for(task, actions)
        if isinstance(result, Rejection):
            return None  # check 10 reports it
        return self.schedule_check(result)

    def _fixed(self, result: Splice) -> Fixed:
        engine = self.c.engine
        return Fixed(
            {result.index_map[i]: t for i, t in engine.started.items() if i in result.index_map},
            {result.index_map[i]: t for i, t in engine.finished.items() if i in result.index_map},
            {},
        )

    def _orderable(self, result: Splice) -> bool:
        actions = {s.index: s.action for s in result.plan.steps}
        return self.c.engine.scheduler.orderable(result.plan, actions, self.state, self._fixed(result))

    def schedule_check(self, result: Splice) -> Rejection | None:
        """Check 8 of a spliced plan: the scheduler can model it and meets every deadline."""
        engine = self.c.engine
        fixed = self._fixed(result)
        actions_now = {s.index: s.action for s in result.plan.steps}
        try:
            _, schedule = engine.scheduler.build(result.plan, actions_now, self.state, fixed)
        except ValueError as exc:  # the scheduler cannot model this plan (e.g. a unit never released)
            return Rejection(check_id=8, message=f"the plan with this repair cannot be scheduled: {exc}")
        if not schedule.ok:
            return Rejection(
                check_id=8, rule_id="C10", message=f"the plan with this repair cannot be scheduled: {schedule.status}"
            )
        return None

    def gap_context(self, task: TaskInstance, candidates: frozenset[str], k_max: int) -> GapContext:
        ids = [t.id for t in self.chain]
        parents = self.chain[: ids.index(task.id)] if task.id in ids else self.chain
        return GapContext(
            domain=self.domain,
            task=task,
            state=self.at_gap,
            candidates=candidates,
            k_max=k_max,
            temporal_check=lambda acts: self.temporal_check(task, acts),
            global_check=lambda acts: self.global_check(task, acts),
            grounding_check=self.c.cfg.grounding,
            parent_chain=parents,
            extra={"focus": self.c.adapter.focus(task, self.state)},
        )


def _dispatch_order(engine: Engine) -> list[int]:
    """Unstarted steps in an order the dispatcher can run them: a topological order of
    the dispatch edges, earliest scheduled start first (step index without a schedule)."""
    pending = sorted(j for j in engine.actions if j not in engine.started)
    if not hasattr(engine, "schedule"):
        return pending
    start, todo = engine.schedule.start, set(pending)
    indegree = {j: 0 for j in pending}
    succ: dict[int, list[int]] = {}
    for j in pending:
        for i, _ in engine.preds.get(j, []):
            if i in todo:
                indegree[j] += 1
                succ.setdefault(i, []).append(j)
    ready = [(start.get(j, 0), j) for j in pending if indegree[j] == 0]
    heapq.heapify(ready)
    order: list[int] = []
    while ready:
        _, i = heapq.heappop(ready)
        order.append(i)
        for j in succ.get(i, []):
            indegree[j] -= 1
            if indegree[j] == 0:
                heapq.heappush(ready, (start.get(j, 0), j))
    return order + sorted(todo - set(order))  # a cycle would be a scheduler bug: keep every step


def plan_churn(engine: Engine, new_plan: PartialOrderPlan, index_map: dict[int, int]) -> dict[str, int]:
    """How much of the remaining plan a resume changes (H3): actions dropped plus actions
    added, compared as a multiset of ground actions, and the size of the remaining plan
    before the change."""
    old = Counter(str(a) for i, a in engine.actions.items() if i not in engine.started)
    started = {index_map[i] for i in engine.started if i in index_map}
    new = Counter(str(s.action) for s in new_plan.steps if s.index not in started)
    return {"churn": sum((old - new).values()) + sum((new - old).values()), "remaining": sum(old.values())}


class RepairController:
    def __init__(
        self,
        domain: Domain,
        engine: Engine,
        adapter: OwnerAdapter,
        cfg: RepairConfig,
        proposer: Proposer | None = None,
        on_gap: Callable[[_Site, TaskInstance], None] | None = None,
    ) -> None:
        self.domain = domain
        self.on_gap = on_gap  # observer called at each located gap, before the ladder (tests, logging)
        self.engine = engine
        self.adapter = adapter
        self.cfg = cfg
        self.proposer = proposer
        self.validator = Validator(cfg.validator)
        self.gate = (
            Validator(FORMAT_ONLY)
            if cfg.naive
            else Validator(ValidatorConfig(enabled=frozenset(cfg.gate_checks)))
            if cfg.gate_checks
            else None
        )
        self.records: list[dict[str, Any]] = []
        self.proposer_calls = 0
        self.repair_actions: set[str] = set()  # actions that entered the plan as repairs
        engine.lookahead = self.lookahead

    # ---- monitor helpers -----------------------------------------------------------

    def lookahead(self, engine: Engine) -> tuple[int, str] | None:
        """The first unstarted step certain to fail (non-temporal rules), simulated from
        the predicted state in dispatch order (the schedule may hand a unit from one
        owner to another, so step-index order is not an execution order). Unit choice
        and routing are the scheduler's: preconditions on ``routed`` predicates are
        assumed, so only a change in the world, not a routing detail, stops the plan."""
        state = engine.predicted_state()
        for j in _dispatch_order(engine):
            state = self.adapter.route(
                assume_routed(self.domain, state, engine.actions[j], self.adapter.routed), engine.actions[j]
            )
            if self.cfg.naive and str(engine.actions[j]) in self.repair_actions:
                # an unchecked repair: physical preconditions only, whatever rule it breaks shows
                # when it runs. Every other step is watched as in the validated system
                bad = next((lit for lit in self.domain.ground(engine.actions[j]).pre if not state.holds(lit)), None)
                if bad is not None:
                    return j, f"lookahead: {engine.actions[j]} will fail: precondition {bad} is false"
            else:
                app = self.domain.applicable(state, engine.actions[j], temporal=False)
                if not app.ok:
                    return j, f"lookahead: {engine.actions[j]} will fail: {app.reason}"
            state = self.domain.apply(state, engine.actions[j])
        return None

    def owned_steps(self, owners: set[str]) -> list[int]:
        """Unstarted steps under the owners' top tasks (not bank-level steps that merely
        mention an owner, such as its stand allocation)."""
        engine, adapter = self.engine, self.adapter
        tops = {adapter.owner_task(o).id for o in owners}
        paths = {s.index: s.task_path for s in engine.plan.steps}
        state = engine.predicted_state()
        return [
            i
            for i in sorted(engine.actions)
            if i not in engine.started
            and (not paths.get(i) or tops & set(paths[i]))
            and adapter.owner_of(engine.actions[i], state) in owners
        ]

    def _record(self, **data: Any) -> dict[str, Any]:
        data.setdefault("t", self.engine.now)
        self.records.append(data)
        self.engine.trace.emit("repair", self.engine.now, **{k: v for k, v in data.items() if k != "t"})
        return data

    # ---- the loop ------------------------------------------------------------------

    def run(self) -> EpisodeResult:
        llm_before = getattr(self.proposer, "llm_calls", 0)
        ok = self.engine.run()
        final_reason: str | None = None
        while not ok:
            if len(self.records) >= self.cfg.max_repairs:
                final_reason = f"repair limit ({self.cfg.max_repairs}) reached: {self.engine.stop_reason}"
                break
            tag = self._repair_step_failure()
            with timed("recovery"):
                outcome = self._handle()
            if tag and self.records:
                self.records[-1].update(tag)
            if outcome is None:
                final_reason = self.records[-1]["report"]
                break
            new_plan, index_map, why = outcome
            if self.records:
                self.records[-1].update(plan_churn(self.engine, new_plan, index_map))
            ok = self.engine.resume(new_plan, index_map, why)
        result = self.engine.finish(final_reason)
        result.repairs = self.records
        result.proposer_calls = self.proposer_calls
        result.llm_calls = getattr(self.proposer, "llm_calls", 0) - llm_before
        return result

    def _repair_step_failure(self) -> dict[str, str] | None:
        """When the stop is at a step that entered the plan as a repair: how it failed
        (a rule or a precondition) and where (at dispatch, or caught by the lookahead)."""
        engine, step = self.engine, self.engine.failed_step
        kind, reason = engine.stop_kind, engine.stop_reason or ""
        if step is None or kind not in ("action_failed", "lookahead") or step not in engine.actions:
            return None
        if str(engine.actions[step]) not in self.repair_actions:
            return None
        return {
            "repair_step_failed": "rule" if ": rule " in reason else "precondition",
            "repair_step_stage": "dispatch" if kind == "action_failed" else "lookahead",
        }

    def _handle(self) -> tuple[Any, dict[int, int], str] | None:
        engine = self.engine
        kind, reason, step = engine.stop_kind, engine.stop_reason or "", engine.failed_step
        missed = engine.failed_schedule.deadline_misses if engine.failed_schedule is not None else {}
        if kind == "schedule" and missed:
            # a deadline that cannot be met (C10): that flight counts as failed, the rest goes on
            given = engine.scheduler.waive([engine.actions[i] for i in sorted(missed) if i in engine.actions])
            engine.failed_schedule = None
            if given:
                engine.record(engine.scheduler.waiver(given))
                self._record(
                    trigger=kind,
                    cause=reason,
                    outcome="deadline_waived",
                    owners=given,
                    report=f"{', '.join(given)} counted as failed: deadline cannot be met",
                )
                return engine.plan, {s.index: s.index for s in engine.plan.steps}, f"deadline given up: {given}"
        if kind not in ("action_failed", "unit_failed", "lookahead") or step is None:
            self._record(trigger=kind, cause=reason, outcome="safe_stop", report=f"stopped safely: {reason}")
            return None
        if self.cfg.mode == "static":
            self._record(
                trigger=kind, cause=reason, outcome="safe_stop", report=f"stopped (static execution): {reason}"
            )
            return None
        state = engine.predicted_state()
        owner = self.adapter.owner_of(engine.actions[step], state)
        if owner is None:
            self._record(
                trigger=kind, cause=reason, outcome="safe_stop", report=f"stopped safely: no owner for {reason}"
            )
            return None
        if self.cfg.mode == "chathtn":
            return self._chathtn(owner, step, state, kind, reason)
        if self.cfg.mode == "replan":
            replanned = _Site(self, owner, (), {step}, at_gap=state).replan_all()
            if isinstance(replanned, Splice) and plan_churn(engine, replanned.plan, replanned.index_map)["churn"] == 0:
                replanned = Rejection(check_id=10, message="full replanning finds the same plan again")
            if isinstance(replanned, Splice):
                self._record(trigger=kind, cause=reason, outcome="full_replan", owner=owner)
                return replanned.plan, replanned.index_map, "full replan"
            self._record(
                trigger=kind,
                cause=reason,
                outcome="safe_stop",
                owner=owner,
                report=f"stopped safely: {replanned.message}",
            )
            return None
        top = self.adapter.owner_task(owner)
        drop = {step} | set(self.owned_steps({owner}))
        site = _Site(self, owner, (), drop, trigger=step)

        # encoded alternative / new branch: the library re-refines the owner's work
        spliced = site.splice_for(top, [])
        if isinstance(spliced, Splice):
            # a lookahead stop follows a change in the belief (an observation): another branch
            outcome = Outcome.NEW_BRANCH if kind == "lookahead" else Outcome.ENCODED_ALTERNATIVE
            self._record(trigger=kind, cause=reason, outcome=outcome.value, owner=owner, replanned=list(spliced.owners))
            return spliced.plan, spliced.index_map, f"{outcome.value}: {owner} replanned"

        # method gap: pin the first task no method can refine
        located = plan(
            self.domain,
            site.planning_state({owner}, relaxed=True)[1],
            TaskNetwork.sequence(top),
            d_max=self.cfg.d_max,
            node_budget=self.cfg.node_budget,
            assume_gaps=True,
            skip_satisfied=True,
            use_learned=False,
        )
        # several tasks may be blocked by the same cause (fuel still flowing also stops
        # catering under C1): repair the one the failed step belonged to, else the first
        path = set(next((s.task_path for s in engine.plan.steps if s.index == step), ()))
        gap = next((g for g in located.gaps if g.task is not None and g.task.id in path), None)
        gap = gap or (located.gaps[0] if located.gaps else located.failure)
        if gap is None or gap.task is None:
            unlocated: dict[str, Any] = dict(trigger=kind, cause=reason, outcome="unlocated", owner=owner)
            fallback = self._fallback(site, top, None, unlocated)
            if fallback is not None:
                return fallback
            self._record(
                trigger=kind,
                cause=reason,
                outcome="safe_stop",
                report=f"stopped safely: gap not located ({reason}); replanning {owner}: {spliced.message}",
            )
            return None
        # the state where the gap task starts: replan with the gap left empty (a failure
        # record's state may come from a branch the search later abandoned)
        probe = plan(
            self.domain,
            site.planning_state({owner})[1],
            TaskNetwork.sequence(top),
            d_max=self.cfg.d_max,
            node_budget=self.cfg.node_budget,
            fixed=[FixedRepair(gap.task.id, (), assume_goal=True)],
            assume_gaps=True,
            skip_satisfied=True,
            use_learned=False,
        )
        at_gap = probe.reached.get(gap.task.id)
        if at_gap is None:  # the owner's earlier work needs units others hold now: plan as replanning does
            probe = plan(
                self.domain,
                site.planning_state({owner}, relaxed=True)[1],
                TaskNetwork.sequence(top),
                d_max=self.cfg.d_max,
                node_budget=self.cfg.node_budget,
                fixed=[FixedRepair(gap.task.id, (), assume_goal=True)],
                assume_gaps=True,
                skip_satisfied=True,
                use_learned=False,
            )
            at_gap = probe.reached.get(gap.task.id, gap.state)
        site = _Site(self, owner, gap.parent_chain, drop, at_gap=at_gap, trigger=step)
        if self.on_gap is not None:
            self.on_gap(site, gap.task)
        ladder = Ladder(site, self.validator, self.cfg.ladder, self.proposer, gate=self.gate)
        result: LadderOutcome = ladder.run(gap.task, gap.blocked, gap_id=f"{owner}@{engine.now}")
        self.proposer_calls += result.proposer_calls
        record = dict(
            trigger=kind,
            cause=reason,
            outcome=Outcome.METHOD_GAP.value,
            owner=owner,
            gap_task=gap.task.id,
            status=result.status,
            level=result.level,
            rung=result.rung,
            repair=[str(a) for a in result.proposal.ground()] if result.proposal else [],
            proposer_calls=result.proposer_calls,
            validated=len(result.verdicts),
            rejections=[v.rejection.check_id for v in result.verdicts if v.rejection],
            certificates=len(result.certificates),
            reuse_refused=ladder.reuse_refused,
            proposer_rejections=[
                v.rejection.check_id
                for v in result.verdicts
                if v.rejection and (v.proposal is None or v.proposal.source not in ("planner", "learned", "search"))
            ],
            report=result.report,
        )
        if result.gated:
            record["gated"] = True
            record["shadow"] = result.shadow.check_id if result.shadow else None
        if result.status == "admitted" and result.task is not None and result.proposal is not None:
            # the same placement with and without validation, so that the ablation differs only in
            # whether the verdict counts; an unchecked repair that fits nowhere is forced in
            spliced = site.splice_for(result.task, result.proposal.ground())
            if result.gated and isinstance(spliced, Rejection):
                spliced = site.naive_splice(result.task, result.proposal.ground(), step)
            if isinstance(spliced, Splice):
                self.repair_actions |= {str(a) for a in result.proposal.ground()}
                self._record(**record, replanned=list(spliced.owners))
                return spliced.plan, spliced.index_map, f"repair of {result.task.id} ({result.rung})"
            record["status"], record["report"] = "stopped", f"admitted repair could not be spliced: {spliced.message}"
        elif result.status == "rescheduled":
            self._record(**record)
            return engine.plan, {s.index: s.index for s in engine.plan.steps}, f"reschedule for {gap.task.id}"
        fallback = self._fallback(site, gap.task, result, record)
        if fallback is not None:
            return fallback
        record["outcome_final"] = "safe_stop"
        record["report"] = f"stopped safely at {gap.task.id}: {record['report']}"
        self._record(**record)
        return None

    def _chathtn(
        self, owner: str, step: int, state: State, kind: str | None, reason: str
    ) -> tuple[Any, dict[int, int], str] | None:
        """The planning-time gap-filling baseline (``proposers/chathtn.py``)."""
        engine, filler, ladder = self.engine, self.proposer, self.cfg.ladder
        record: dict[str, Any] = dict(trigger=kind, cause=reason, owner=owner, proposer_calls=0, repair=[])
        verifier = self.validator if self.cfg.chathtn_full else Validator(VERIFIER)
        fills: list[FixedRepair] = []
        shadows: list[int | None] = []
        rejected: list[int] = []
        site = _Site(self, owner, (), {step}, at_gap=state)
        replanned = site.replan_all()
        fill = getattr(filler, "fill", None)  # ChatHTNFiller, or any proposer wrapped by ProposerFiller
        while isinstance(replanned, Rejection) and fill is not None and len(fills) < 4:
            gap = site.bank_gap(fills)
            if gap is None or gap.task is None:
                break
            at = _Site(self, owner, gap.parent_chain, {step}, at_gap=gap.state)
            ctx = at.gap_context(gap.task, frozenset(), ladder.k_max)
            feedback: list[Rejection] = []
            accepted: tuple[GroundAction, ...] | None = None
            for _ in range(ladder.attempts_per_level):
                self.proposer_calls += 1
                record["proposer_calls"] += 1
                answers = fill(ctx, gap, feedback)
                if not answers:
                    break
                verdict = verifier.validate(answers[0], ctx)
                if verdict.admitted and verdict.proposal is not None:
                    accepted = tuple(verdict.proposal.ground())
                    # what this system's validator would have said (recorded, not used)
                    shadow = self.validator.validate(verdict.proposal, ctx)
                    shadows.append(shadow.rejection.check_id if shadow.rejection else None)
                    break
                if verdict.rejection is not None:
                    feedback.append(verdict.rejection)
                    rejected.append(verdict.rejection.check_id)
            if accepted is None:
                break
            record["gap_task"] = gap.task.id
            record["repair"] += [str(a) for a in accepted]
            fills.append(FixedRepair(gap.task.id, accepted))
            replanned = site.replan_all(fills)
        record["proposer_rejections"] = rejected
        record["shadow_fills"] = shadows
        if isinstance(replanned, Splice) and plan_churn(engine, replanned.plan, replanned.index_map)["churn"] == 0:
            replanned = Rejection(check_id=10, message="full replanning finds the same plan again")
        if isinstance(replanned, Splice):
            self.repair_actions |= {str(a) for f in fills for a in f.actions}
            by = "llm" if getattr(filler, "name", "") == "chathtn" else "proposer"
            record.update(outcome="filled_replan" if fills else "full_replan", rung=by if fills else "planner")
            self._record(**record, status="admitted")
            return replanned.plan, replanned.index_map, "full replan with model decompositions"
        self._record(**record, outcome="safe_stop", report=f"stopped safely: {replanned.message}")
        return None

    def _fallback(
        self, site: _Site, task: TaskInstance, result: LadderOutcome | None, record: dict[str, Any]
    ) -> tuple[Any, dict[int, int], str] | None:
        """v3.3: what is tried, in order, when no repair is admissible at any level, before
        the safe stop. All three are symbolic and none bypasses a safety rule."""
        cfg, engine = self.cfg, self.engine
        verdicts = result.verdicts if result is not None else []
        refused = [v for v in verdicts if v.rejection is not None and v.proposal is not None]
        if cfg.joint:
            alone = [
                v.proposal.ground()
                for v in refused
                if v.proposal is not None and v.rejection is not None and v.rejection.check_id == 10
                if v.proposal.task_id == task.id and v.proposal.ground()
            ]
            unique = list(dict.fromkeys(tuple(a) for a in alone))[:3]
            joint = site.joint(task, unique)
            if joint is not None:
                spliced, owners = joint
                record.update(status="admitted", rung="joint", owners=owners, report=f"joint repair: {owners}")
                self._record(**record)
                return spliced.plan, spliced.index_map, f"joint repair of {', '.join(owners)}"
        if cfg.late:
            for v in refused:
                if v.proposal is None or v.rejection is None or v.rejection.rule_id != "C10":
                    continue
                level = next((t for t in (task, *reversed(site.chain)) if t.id == v.proposal.task_id), None)
                spliced_late = site.splice_for(level, v.proposal.ground()) if level is not None else None
                if not isinstance(spliced_late, Splice):
                    continue  # check 10
                if cfg.grounding is not None and cfg.grounding(v.proposal.ground()) is not None:
                    continue  # check 9 comes after check 8, so it has not run on this repair yet
                self.repair_actions |= {str(a) for a in v.proposal.ground()}
                record.update(
                    status="admitted",
                    rung="late",
                    repair=[str(a) for a in v.proposal.ground()],
                    source=v.proposal.source,
                    replanned=list(spliced_late.owners),
                    report="repair refused only for an off-block deadline; that flight fails, the rest goes on",
                )
                self._record(**record)
                return spliced_late.plan, spliced_late.index_map, f"late repair of {v.proposal.task_id}"
        if cfg.fallback_replan:
            replanned = site.replan_all()
            if isinstance(replanned, Splice) and plan_churn(engine, replanned.plan, replanned.index_map)["churn"] > 0:
                record.update(status="admitted", rung="replan", report="full replanning after the ladder failed")
                self._record(**record)
                return replanned.plan, replanned.index_map, "full replan (last symbolic fallback)"
        return None
