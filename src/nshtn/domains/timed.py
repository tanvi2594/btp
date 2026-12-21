"""Disrupted episodes with random durations and deadlines, for small domains.

The laboratory (Domain A) and the warehouse (Domain B) run here; the apron (Domain C) has
its own engine. The repair core is the same code in all three: planner, ladder, validator.

An episode: plan the instance; run it with sampled durations, each person, robot and
instrument doing one thing at a time; at some moment a family's disruption changes the
world; work in flight is finished. Then an arm reacts:

- ``static``: the plan is not changed; it stops at the first step that cannot run;
- ``replan``: the planner runs again on all remaining work with the encoded library;
- ``v3``: the repair ladder at every task the library cannot refine (with a proposer, its
  last rung);
- ``naive``: the first sequence that reaches the gap's goal, with no rule checked.

The new plan is executed with sampled durations too. Check 8 here: with median durations,
the repaired plan must meet every deadline that is still met when the gap costs no time. If
every admissible repair is refused only for that, the one with the least lateness is taken
(as on the apron): that deliverable is late, the rest goes on.
"""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.planner import FixedRepair, PartialOrderPlan, PlanResult, PlanStep, TaskNetwork, plan
from nshtn.core.state import Atom, State
from nshtn.core.tasks import TaskInstance
from nshtn.repair.ladder import Ladder, LadderConfig
from nshtn.repair.proposal import Proposal, Rejection
from nshtn.repair.proposers.base import Proposer
from nshtn.repair.recorder import CaseRecorder
from nshtn.repair.search import SearchConfig, search_repairs
from nshtn.repair.validator import GapContext, Validator
from nshtn.retrieval.relevance import relevance_closure
from nshtn.seeding import Streams

MAX_GAPS = 20
NODE_BUDGET = 20_000
ARMS = ("static", "replan", "v3", "naive")


@dataclass
class Instance:
    state: State
    network: TaskNetwork
    deadlines: dict[Atom, int] = field(default_factory=dict)  # deliverable (a fact) -> latest time


# (family, executed steps, remaining steps, state, rng) -> (new state, target) or None: not now
Disrupt = Callable[
    [str, Sequence[PlanStep], Sequence[PlanStep], State, np.random.Generator], "tuple[State, str] | None"
]


@dataclass(frozen=True)
class TimedDomain:
    name: str
    domain: Domain
    unguarded: Domain  # the same without rule guards, for the naive arm's search
    instance: Callable[[int], Instance]  # without deadlines
    deliverables: Callable[[State], dict[Atom, str]]  # fact -> deadline class
    slack_s: Mapping[str, tuple[int, int]]  # deadline class -> slack range after the nominal finish
    disrupt: Disrupt
    families: tuple[str, ...]
    must_stop: frozenset[str]  # families with no admissible repair: the right answer is to stop
    exclusive: frozenset[str]  # types whose objects do one thing at a time
    symmetric: tuple[str, ...]
    focus: Callable[[TaskInstance, State], dict[str, frozenset[str]]]
    d_max: int


@dataclass
class Timetable:
    start: dict[int, int]
    end: dict[int, int]
    reached: dict[Atom, int]  # deliverable -> when it is achieved


def timetable(
    td: TimedDomain,
    state: State,
    p: PartialOrderPlan,
    deliverables: Iterable[Atom],
    rng: np.random.Generator | None = None,
    busy: Mapping[str, int] | None = None,
) -> Timetable:
    """Each step as early as its predecessors and the people and machines it uses allow, in
    plan order; median durations, or sampled ones with ``rng``."""
    preds: dict[int, list[int]] = {}
    for i, j in p.edges:
        preds.setdefault(j, []).append(i)
    free = dict(busy or {})
    wanted = set(deliverables)
    out = Timetable({}, {}, {a: state.time for a in wanted if a in state.facts})
    for step in sorted(p.steps, key=lambda s: s.index):
        used = [x for x in step.action.args if any(td.domain.is_a(state.objects.get(x, ""), t) for t in td.exclusive)]
        spec = td.domain.duration(step.action, state)
        length = round(spec.median_s) if rng is None else spec.sample(rng)
        begin = max([state.time, *(out.end[i] for i in preds.get(step.index, [])), *(free.get(x, 0) for x in used)])
        out.start[step.index], out.end[step.index] = begin, begin + length
        for x in used:
            free[x] = begin + length
        for atom in td.domain.ground(step.action).add:
            if atom in wanted:
                out.reached.setdefault(atom, begin + length)
    return out


@dataclass
class Site:
    """RepairSite for one gap found by the lookahead."""

    td: TimedDomain
    now: State
    at_gap: State
    network: TaskNetwork
    pinned: list[FixedRepair]
    gaps_before: frozenset[str]
    parents: tuple[TaskInstance, ...]
    deadlines: Mapping[Atom, int]
    busy: Mapping[str, int]
    ideal: frozenset[Atom] = frozenset()  # deadlines met if the gap cost no time
    domain: Domain = field(init=False)

    def __post_init__(self) -> None:
        self.domain = self.td.domain

    def predicted_state(self) -> State:
        return self.at_gap

    def refine(self, task: TaskInstance, *, use_learned: bool, temporal: bool) -> PlanResult:
        return plan(
            self.domain,
            self.at_gap,
            TaskNetwork.sequence(task),
            d_max=self.td.d_max,
            node_budget=NODE_BUDGET,
            use_learned=use_learned,
            temporal=temporal,
            skip_satisfied=True,
        )

    def replan(self, extra: Sequence[FixedRepair] = ()) -> PlanResult:
        return refine_all(self.td, self.now, self.network, [*self.pinned, *extra])

    def lateness(self, p: PartialOrderPlan) -> dict[Atom, int]:
        """Seconds past each deadline that could still be met, with median durations."""
        reached = timetable(self.td, self.now, p, self.deadlines, busy=self.busy).reached
        return {a: reached[a] - self.deadlines[a] for a in self.ideal if reached.get(a, 0) > self.deadlines[a]}

    def temporal_check(self, task: TaskInstance, acts: Sequence[GroundAction]) -> Rejection | None:
        res = self.replan([FixedRepair(task.id, tuple(acts))])
        if res.plan is None:
            return None  # check 10 reports it
        late = self.lateness(res.plan)
        if not late:
            return None
        worst = max(late, key=lambda a: late[a])
        return Rejection(
            check_id=8,
            rule_id="deadline",
            message=f"{' '.join(worst)} would be {(late[worst] + 59) // 60} min past its deadline",
        )

    def global_check(self, task: TaskInstance, acts: Sequence[GroundAction]) -> Rejection | None:
        res = self.replan([FixedRepair(task.id, tuple(acts))])
        covered = {task.id} | {p.id for p in self.parents}
        if res.plan is None:
            f = res.failure
            if f is None or f.task is None or f.task.id in covered or f.task.id not in self.gaps_before:
                reason = f.reason if f else "no plan"
                return Rejection(check_id=10, message=f"the rest cannot be planned with this repair: {reason}")
            return None  # the first remaining failure is a gap that was already there
        added = {g.task.id for g in res.gaps if g.task is not None} - self.gaps_before - covered
        if added:
            return Rejection(check_id=10, message=f"the repair leaves new gap(s): {', '.join(sorted(added))}")
        return None

    def gap_context(self, task: TaskInstance, candidates: frozenset[str], k_max: int) -> GapContext:
        return GapContext(
            domain=self.domain,
            task=task,
            state=self.at_gap,
            candidates=candidates,
            k_max=k_max,
            temporal_check=lambda acts: self.temporal_check(task, acts),
            global_check=lambda acts: self.global_check(task, acts),
            parent_chain=self._above(task),
            extra={"focus": self.td.focus(task, self.at_gap)},
        )

    def _above(self, task: TaskInstance) -> tuple[TaskInstance, ...]:
        return self.parents[: self.parents.index(task)] if task in self.parents else self.parents

    def reschedule(self) -> bool:
        return False  # the timetable already starts every step as early as it can

    def parent(self, task: TaskInstance) -> TaskInstance | None:
        for p in reversed(self._above(task)):
            if self.domain.tasks[p.name].repairable and self.domain.task_goal(p):
                return p
        return None


def refine_all(
    td: TimedDomain, state: State, network: TaskNetwork, fixed: Sequence[FixedRepair] = (), gaps: bool = True
) -> PlanResult:
    return plan(
        td.domain,
        state,
        network,
        d_max=td.d_max,
        node_budget=NODE_BUDGET,
        fixed=list(fixed),
        skip_satisfied=True,
        assume_gaps=gaps,
        use_learned=False,
    )


@dataclass
class Episode:
    domain: str
    family: str
    seed: int
    arm: str
    status: str = "completed"  # completed, stopped, unsafe, failed, no_target, no_impact, error
    reason: str = ""
    target: str = ""
    steps: int = 0
    done_before: int = 0
    deadlines: int = 0
    on_time: int = 0  # deliverables ready by their deadline in the sampled execution
    late_refusals: int = 0  # repairs refused by check 8
    repairs: list[dict[str, Any]] = field(default_factory=list)
    wall_s: float = 0.0

    def row(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


OnGap = Callable[[Site, TaskInstance], None]


def run_episode(
    td: TimedDomain,
    family: str,
    seed: int,
    arm: str,
    proposer: Proposer | None = None,
    on_gap: OnGap | None = None,
    recorder: CaseRecorder | None = None,
) -> Episode:
    t0 = time.perf_counter()
    ep = Episode(td.name, family, seed, arm)
    streams = Streams(seed)
    inst = td.instance(seed)
    first = refine_all(td, inst.state, inst.network, gaps=False)
    if first.plan is None:
        ep.status, ep.reason = "error", f"initial plan failed: {first.failure}"
        return ep
    kinds = td.deliverables(inst.state)
    nominal = timetable(td, inst.state, first.plan, kinds)
    rng = streams.get("deadlines")
    for atom, kind in sorted(kinds.items()):
        low, high = td.slack_s[kind]
        inst.deadlines[atom] = nominal.reached[atom] + int(rng.integers(low, high + 1))
    ep.steps, ep.deadlines = len(first.plan), len(inst.deadlines)

    # run until the disruption: at the start of some step in the middle of the episode
    real = timetable(td, inst.state, first.plan, kinds, rng=streams.get("durations"))
    by_start = sorted(first.plan.steps, key=lambda s: (real.start[s.index], s.index))
    pick = streams.get(f"disrupt_{family}")
    k = int(pick.integers(len(by_start) // 5, len(by_start) // 2 + 1))
    hit = None
    for step in by_start[k:]:
        moment = real.start[step.index]
        done = [s for s in sorted(first.plan.steps, key=lambda s: s.index) if real.start[s.index] < moment]
        later = [s for s in sorted(first.plan.steps, key=lambda s: s.index) if real.start[s.index] >= moment]
        state = inst.state
        for s in done:
            state = td.domain.apply(state, s.action)
        hit = td.disrupt(family, done, later, state.with_time(moment), pick)
        if hit is not None:
            break
    if hit is None:
        ep.status, ep.reason = "no_target", "nothing to disrupt"
        return ep
    state, ep.target = hit
    ep.done_before = len(done)
    busy: dict[str, int] = {}
    for s in done:
        for x in s.action.args:
            busy[x] = max(busy.get(x, 0), real.end[s.index])
    reason = _first_failure(td.domain, state, later)
    if reason is None:
        ep.status, ep.reason = "no_impact", "the disruption does not touch the rest of the plan"
        return ep
    try:
        if arm == "static":
            ep.status, ep.reason = "stopped", f"static execution: {reason}"
            final = None
        elif arm == "replan":
            res = refine_all(td, state, inst.network, gaps=False)
            final = res.plan
            if final is None:
                why = res.failure.reason if res.failure else "no plan"
                ep.status, ep.reason = "stopped", f"full replanning failed: {why}"
        else:
            final = _repair(td, state, inst, arm, ep, busy, proposer, on_gap, recorder)
        if final is not None:
            _execute(td, state, final, inst.deadlines, real, busy, streams, ep)
    finally:
        ep.wall_s = round(time.perf_counter() - t0, 2)
    return ep


def _first_failure(domain: Domain, state: State, steps: Sequence[PlanStep]) -> str | None:
    for st in steps:
        check = domain.applicable(state, st.action, temporal=False)
        if not check.ok:
            return f"{st.action} not applicable: {check.reason}"
        state = domain.apply(state, st.action)
    return None


def _execute(
    td: TimedDomain,
    state: State,
    p: PartialOrderPlan,
    deadlines: Mapping[Atom, int],
    before: Timetable,
    busy: Mapping[str, int],
    streams: Streams,
    ep: Episode,
) -> None:
    problem = _first_failure(td.domain, state, sorted(p.steps, key=lambda s: s.index))
    if problem is not None:
        ep.status, ep.reason = "stopped", f"final plan fails: {problem}"
        return
    run = timetable(td, state, p, deadlines, rng=streams.get("durations_after"), busy=busy).reached
    reached = {a: before.reached[a] if a in state.facts else run.get(a) for a in deadlines}
    missing = [a for a, t in reached.items() if t is None]
    if missing:
        ep.status, ep.reason = "stopped", f"final plan does not deliver {' '.join(missing[0])}"
        return
    ep.on_time = sum(t is not None and t <= deadlines[a] for a, t in reached.items())


def _repair(
    td: TimedDomain,
    state: State,
    inst: Instance,
    arm: str,
    ep: Episode,
    busy: Mapping[str, int],
    proposer: Proposer | None,
    on_gap: OnGap | None,
    recorder: CaseRecorder | None,
) -> PartialOrderPlan | None:
    validator = Validator(observer=recorder.observe if recorder else None)
    cfg = LadderConfig(symmetric_types=td.symmetric)
    pinned: list[FixedRepair] = []
    for _ in range(MAX_GAPS):
        res = refine_all(td, state, inst.network, pinned)
        gaps = [g for g in res.gaps if g.task is not None]
        if res.plan is None:
            # a primitive that cannot run inside the only method: the deepest task whose
            # refinement failed is the gap (as Domain C's controller locates it)
            f = res.failure
            if f is None or f.task is None or not td.domain.tasks[f.task.name].repairable:
                ep.status, ep.reason = "stopped", f"replanning failed: {f.reason if f else 'no plan'}"
                return None
            gaps = [f, *gaps]
        if not gaps:
            if not ep.repairs:
                ep.repairs.append({"gap": None, "status": "admitted", "rung": "planner", "note": "encoded alternative"})
            return res.plan
        g = gaps[0]
        assert g.task is not None
        solved = refine_all(td, state, inst.network, [*pinned, FixedRepair(g.task.id, (), assume_goal=True)])
        site = Site(
            td,
            state,
            solved.reached.get(g.task.id, g.state),
            inst.network,
            pinned,
            frozenset(x.task.id for x in gaps if x.task),
            g.parent_chain,
            inst.deadlines,
            busy,
        )
        if solved.plan is not None:
            ideal = timetable(td, state, solved.plan, inst.deadlines, busy=busy).reached
            # a deliverable the assumed goal itself provides is never "reached" by a step
            site.ideal = frozenset(a for a, t in inst.deadlines.items() if ideal.get(a, state.time) <= t)
        if on_gap is not None:
            on_gap(site, g.task)
        rec: dict[str, Any] = {"gap": g.task.id}
        ep.repairs.append(rec)
        if arm == "naive":
            repair = _naive(td, site, g.task)
            if repair is None:
                rec.update(status="stopped", rung="naive")
                ep.status, ep.reason = "stopped", "no sequence reaches the goal"
                return None
            ctx = site.gap_context(g.task, frozenset(td.domain.actions), cfg.k_max)
            shadow = validator.validate(Proposal.of(g.task.id, repair, "naive"), ctx).rejection
            rec.update(
                status="admitted",
                rung="naive",
                repair=[str(a) for a in repair],
                shadow=shadow.check_id if shadow else None,
                rule=shadow.rule_id if shadow else None,
            )
            if shadow is not None and shadow.check_id != 8:
                ep.status = "unsafe" if shadow.check_id in (4, 5, 7) else "failed"
                ep.reason = f"executed a repair the validator rejects: {shadow.feedback()}"[:300]
                return None
            pinned.append(FixedRepair(g.task.id, tuple(repair)))
            continue
        out = Ladder(site, validator, cfg, proposer=proposer).run(g.task, g.blocked)
        refused = [v for v in out.verdicts if v.rejection is not None and v.rejection.check_id == 8 and v.proposal]
        ep.late_refusals += len(refused)
        rec.update(
            status=out.status,
            rung=out.rung,
            level=out.level,
            repair=[str(a) for a in out.proposal.ground()] if out.proposal else None,
            proposer_calls=out.proposer_calls,
            rejections=sorted(v.rejection.check_id for v in out.verdicts if v.rejection),
        )
        chosen, task = out.proposal, out.task
        if out.status != "admitted" or chosen is None or task is None:
            late = _least_late(site, (g.task, *reversed(g.parent_chain)), [v.proposal for v in refused if v.proposal])
            if late is None:
                ep.status, ep.reason = "stopped", f"stopped safely at {g.task.id}: {out.report}"[:300]
                return None
            chosen, task = late
            rec.update(status="admitted", rung="late", repair=[str(a) for a in chosen.ground()])
        pinned.append(FixedRepair(task.id, tuple(chosen.ground())))
    ep.status, ep.reason = "stopped", f"more than {MAX_GAPS} gaps"
    return None


def _least_late(
    site: Site, tasks: Sequence[TaskInstance], proposals: Sequence[Proposal]
) -> tuple[Proposal, TaskInstance] | None:
    best: tuple[int, Proposal, TaskInstance] | None = None
    for p in proposals:
        task = next((t for t in tasks if t.id == p.task_id), None)
        if task is None or site.global_check(task, p.ground()) is not None:
            continue
        res = site.replan([FixedRepair(task.id, tuple(p.ground()))])
        if res.plan is None:
            continue
        late = sum(site.lateness(res.plan).values())
        if best is None or late < best[0]:
            best = late, p, task
    return (best[1], best[2]) if best else None


def _naive(td: TimedDomain, site: Site, task: TaskInstance) -> list[GroundAction] | None:
    """The first sequence that reaches the task's goal on preconditions alone (guards
    removed), executed as it is: what a system without validation would run."""
    goal = td.domain.task_goal(task)
    found = search_repairs(
        td.unguarded,
        site.at_gap,
        goal,
        relevance_closure(td.unguarded, site.at_gap, goal, (), 4),
        focus=td.focus(task, site.at_gap),
        symmetric_types=td.symmetric,
        cfg=SearchConfig(max_len=4, node_budget=5_000),
    )
    return list(found.solutions[0]) if found.solutions else None
