"""CP-SAT scheduling of a partial-order plan (OR-Tools).

Model:

- one interval per plan step with its scheduled (median) duration;
- precedence edges ``start_j >= end_i + lag``;
- release times and hard deadlines on step starts;
- **unit spans**: a unit's occupation of one aircraft, from its positioning step to its
  release step. Each span picks exactly one unit among compatible candidates (optional
  assignment). Two spans on the same unit never overlap, and the later one starts at
  least the road travel time after the earlier one ends (pairwise disjunctions; with
  shortest-path travel times this satisfies the triangle inequality, so pairwise is
  exact). A unit's first span also allows travel from the unit's current location;
- **exclusions**: two windows (first step start to last step end) that may not overlap,
  in either order; used for guard-coupled actions the plan edges cannot express
  (C1: no barred equipment at the aircraft while fuel flows);
- objective: weighted lateness against target starts, then the sum of starts (as early
  as possible).

Solving is deterministic for a given model: one worker, a fixed seed and a
deterministic time limit.
"""

from __future__ import annotations

import dataclasses
import heapq
import itertools
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from nshtn.core.actions import GroundAction


@dataclass(frozen=True)
class SpanSpec:
    id: str
    group: str  # e.g. the visit the unit serves
    location: str  # where the unit works, for travel
    first: int  # step that takes the unit (positioning)
    last: int  # step that gives it back (release)
    steps: tuple[int, ...]  # every step whose arguments name the unit
    unit: str  # unit chosen by the planner
    candidates: tuple[str, ...]
    from_arg: int | None = None  # argument of ``first`` holding the unit's previous location


@dataclass(frozen=True)
class Window:
    first: int
    last: int


@dataclass(frozen=True)
class ScheduleSpec:
    steps: tuple[int, ...]
    durations: Mapping[int, int]
    edges: tuple[tuple[int, int, int], ...]  # (i, j, lag): start_j >= end_i + lag
    releases: Mapping[int, int] = field(default_factory=dict)
    deadlines: Mapping[int, int] = field(default_factory=dict)
    targets: Mapping[int, tuple[int, int]] = field(default_factory=dict)  # step -> (target start, weight)
    spans: tuple[SpanSpec, ...] = ()
    exclusions: tuple[tuple[Window, Window], ...] = ()
    unit_origin: Mapping[str, str] = field(default_factory=dict)
    fixed_start: Mapping[int, int] = field(default_factory=dict)
    fixed_end: Mapping[int, int] = field(default_factory=dict)
    fixed_unit: Mapping[str, str] = field(default_factory=dict)  # span id -> unit
    now: int = 0
    horizon: int = 86_400 * 2


@dataclass(frozen=True)
class SolverParams:
    seed: int = 0
    deterministic_time: float = 10.0
    max_wall_s: float | None = None  # wall-clock cap; None: only the deterministic limit, so runs repeat exactly


@dataclass(frozen=True)
class Schedule:
    status: str  # OPTIMAL | FEASIBLE | INFEASIBLE | UNKNOWN
    start: Mapping[int, int] = field(default_factory=dict)
    end: Mapping[int, int] = field(default_factory=dict)
    unit_of: Mapping[str, str] = field(default_factory=dict)  # span id -> unit
    objective: float = 0.0
    wall_ms: float = 0.0  # volatile
    deadline_misses: Mapping[int, int] = field(default_factory=dict)  # step -> seconds past its deadline
    hit_wall_limit: bool = False  # the wall-clock limit, not the deterministic one, ended the search

    @property
    def ok(self) -> bool:
        return self.status in ("OPTIMAL", "FEASIBLE")

    def lateness(self, spec: ScheduleSpec) -> dict[int, int]:
        return {i: max(0, self.start[i] - target) for i, (target, _) in spec.targets.items()}


TravelFn = Callable[[str, str], int]


DEFAULT_PARAMS = SolverParams()


def solve(
    spec: ScheduleSpec, travel: TravelFn, params: SolverParams = DEFAULT_PARAMS, warm: Schedule | None = None
) -> Schedule:
    """``warm``: a complete schedule to start the search from (a greedy dispatch). It only
    guides the search: the result is never worse than what the limit allows from it."""
    m = cp_model.CpModel()
    lo_all = spec.now
    start: dict[int, cp_model.IntVar] = {}
    end: dict[int, cp_model.IntVar] = {}
    for i in spec.steps:
        if i in spec.fixed_start:
            s = m.new_constant(spec.fixed_start[i])
        else:
            s = m.new_int_var(max(lo_all, spec.releases.get(i, lo_all)), spec.horizon, f"s{i}")
        if i in spec.fixed_end:
            e = m.new_constant(spec.fixed_end[i])
        else:
            e = m.new_int_var(0, spec.horizon + max(spec.durations.values(), default=0), f"e{i}")
            if i in spec.fixed_start:  # running: expected to end at its median, or now if overdue
                m.add(e == max(spec.now, spec.fixed_start[i] + spec.durations[i]))
            else:
                m.add(e == s + spec.durations[i])
        start[i], end[i] = s, e
    for i, j, lag in spec.edges:
        if j not in spec.fixed_start:
            m.add(start[j] >= end[i] + lag)
    # Deadlines are a lexicographic penalty, not hard constraints: proving that a large
    # bank cannot meet one ran past every time limit (UNKNOWN), while a soft deadline
    # always yields a schedule, and its misses are reported for the repair loop.
    over: dict[int, cp_model.IntVar] = {}
    for i, deadline in spec.deadlines.items():
        if i not in spec.fixed_start:
            over[i] = m.new_int_var(0, spec.horizon, f"over{i}")
            m.add(over[i] >= start[i] - deadline)

    # unit spans
    unit_by_span = {sp.id: spec.fixed_unit.get(sp.id, sp.unit) for sp in spec.spans}
    assign: dict[tuple[str, str], cp_model.IntVar] = {}
    orders: list[tuple[cp_model.IntVar, int, int]] = []  # (variable, first step if true, first step if false)
    by_unit: dict[str, list[SpanSpec]] = {}
    for sp in spec.spans:
        options = (spec.fixed_unit[sp.id],) if sp.id in spec.fixed_unit else sp.candidates
        lits = []
        for u in options:
            x = m.new_bool_var(f"x[{sp.id},{u}]")
            assign[(sp.id, u)] = x
            lits.append(x)
            by_unit.setdefault(u, []).append(sp)
            if sp.first not in spec.fixed_start and u in spec.unit_origin:
                m.add(start[sp.first] >= spec.now + travel(spec.unit_origin[u], sp.location)).only_enforce_if(x)
        m.add_exactly_one(lits)
    for u, spans in by_unit.items():
        for a_i, a in enumerate(spans):
            for b in spans[a_i + 1 :]:
                xa, xb = assign[(a.id, u)], assign[(b.id, u)]
                if a.group == b.group and (a.first < b.first < a.last or b.first < a.first < b.last):
                    # spans are rebuilt from (unit, group) names in step order: two spans of
                    # one group whose step ranges interleave never share a unit
                    m.add_bool_or([xa.negated(), xb.negated()])
                    continue
                order = m.new_bool_var(f"o[{a.id},{b.id},{u}]")
                orders.append((order, a.first, b.first))
                m.add(start[b.first] >= end[a.last] + travel(a.location, b.location)).only_enforce_if([xa, xb, order])
                m.add(start[a.first] >= end[b.last] + travel(b.location, a.location)).only_enforce_if(
                    [xa, xb, order.negated()]
                )

    for k, (w1, w2) in enumerate(spec.exclusions):
        order = m.new_bool_var(f"ex{k}")
        orders.append((order, w1.first, w2.first))
        m.add(start[w2.first] >= end[w1.last]).only_enforce_if(order)
        m.add(start[w1.first] >= end[w2.last]).only_enforce_if(order.negated())

    late_terms = []
    late_of: dict[int, cp_model.IntVar] = {}
    for i, (target, weight) in spec.targets.items():
        late = m.new_int_var(0, spec.horizon, f"late{i}")
        m.add(late >= start[i] - target)
        late_terms.append(weight * late)
        late_of[i] = late
    # lateness first; the target steps' starts break ties. Summing every start instead
    # made optimality very hard to prove (95 s on one v0 bank) for no benefit: the
    # engine dispatches as early as the chosen orders allow anyway.
    scale = len(spec.targets) + 1
    tie_break = sum(start[i] for i in spec.targets if i not in spec.fixed_start)
    lateness = scale * sum(late_terms) + tie_break
    # every second past a deadline outweighs any amount of lateness
    big = scale * (1 + sum(w for _, w in spec.targets.values())) * (spec.horizon + 1) + 1
    m.minimize(big * sum(over.values()) + lateness)

    if warm is not None and warm.ok:  # hints: a complete schedule
        for i in spec.steps:
            if i not in spec.fixed_start:
                m.add_hint(start[i], warm.start[i])
        for (sp_id, u), x in assign.items():
            m.add_hint(x, 1 if u == warm.unit_of.get(sp_id) else 0)
        for var, i, j in orders:
            m.add_hint(var, 1 if (warm.start[i], i) <= (warm.start[j], j) else 0)
        for i, var in over.items():
            m.add_hint(var, max(0, warm.start[i] - spec.deadlines[i]))
        for i, var in late_of.items():
            m.add_hint(var, max(0, warm.start[i] - spec.targets[i][0]))
    else:  # hints: earliest starts ignoring units, and the planner's units
        for i, t in earliest_starts(spec).items():
            if i not in spec.fixed_start:
                m.add_hint(start[i], t)
        for (sp_id, u), x in assign.items():
            m.add_hint(x, 1 if u == unit_by_span[sp_id] else 0)

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = params.seed
    solver.parameters.max_deterministic_time = params.deterministic_time
    if params.max_wall_s is not None:
        solver.parameters.max_time_in_seconds = params.max_wall_s
    t0 = time.perf_counter()
    status = solver.solve(m)
    wall = (time.perf_counter() - t0) * 1000
    name = solver.status_name(status)
    hit_wall = (
        params.max_wall_s is not None and solver.wall_time >= 0.99 * params.max_wall_s and status != cp_model.OPTIMAL
    )
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Schedule(status=name, wall_ms=wall, hit_wall_limit=hit_wall)
    unit_of = {sp_id: u for (sp_id, u), x in assign.items() if solver.value(x)}
    raw = Schedule(
        status=name,
        start={i: solver.value(start[i]) for i in spec.steps},
        end={i: solver.value(end[i]) for i in spec.steps},
        unit_of=unit_of,
        objective=solver.objective_value,
        wall_ms=wall,
        hit_wall_limit=hit_wall,
    )
    shifted = left_shift(spec, raw, travel)
    misses = {i: shifted.start[i] - d for i, d in spec.deadlines.items() if shifted.start[i] > d}
    return dataclasses.replace(shifted, deadline_misses=misses)


def left_shift(spec: ScheduleSpec, schedule: Schedule, travel: TravelFn) -> Schedule:
    """Move every step to the earliest time the schedule's own orders allow (what an
    as-early-as-possible dispatcher will do). The solver leaves steps off the critical
    paths at arbitrary times; without this, comparing execution against them reports
    deviations that are not there. Shifting left keeps every order, so deadlines and
    lateness can only improve."""
    preds: dict[int, list[tuple[int, int]]] = {i: [] for i in spec.steps}
    for i, j, lag in dispatch_edges(spec, schedule, travel):
        preds[j].append((i, lag))
    first_use: dict[int, int] = {}
    by_unit: dict[str, list[SpanSpec]] = {}
    for sp in spec.spans:
        by_unit.setdefault(schedule.unit_of[sp.id], []).append(sp)
    for u, spans in by_unit.items():
        pending = [sp for sp in spans if sp.first not in spec.fixed_start]
        if pending and u in spec.unit_origin:
            first = min(pending, key=lambda sp: (schedule.start[sp.first], sp.id))
            first_use[first.first] = spec.now + travel(spec.unit_origin[u], first.location)
    start: dict[int, int] = {}
    end: dict[int, int] = {}
    for j in _by_start(spec.steps, preds, schedule.start):
        if j in spec.fixed_start:
            start[j] = spec.fixed_start[j]
        else:
            t = max(spec.now, spec.releases.get(j, spec.now), first_use.get(j, spec.now))
            for i, lag in preds[j]:
                if i in end:  # always, unless the orders form a zero-length cycle
                    t = max(t, end[i] + lag)
            start[j] = t
        if j in spec.fixed_end:
            end[j] = spec.fixed_end[j]
        elif j in spec.fixed_start:
            end[j] = max(spec.now, start[j] + spec.durations[j])
        else:
            end[j] = start[j] + spec.durations[j]
    return dataclasses.replace(schedule, start=start, end=end)


def _by_start(steps: Iterable[int], preds: dict[int, list[tuple[int, int]]], at: Mapping[int, int]) -> list[int]:
    """Steps in precedence order, earliest scheduled start first among the ready ones.
    Equal to sorting by (start, index) whenever that order respects every edge; it differs
    only where a step of zero length starts with a successor of lower index. Steps left on
    a cycle follow in start order."""
    succ: dict[int, list[int]] = {}
    indegree = {j: 0 for j in steps}
    for j, ps in preds.items():
        for i, _ in ps:
            if i in indegree and j in indegree:
                indegree[j] += 1
                succ.setdefault(i, []).append(j)
    ready = [(at[j], j) for j, d in indegree.items() if d == 0]
    heapq.heapify(ready)
    order: list[int] = []
    while ready:
        _, i = heapq.heappop(ready)
        order.append(i)
        for j in succ.get(i, []):
            indegree[j] -= 1
            if indegree[j] == 0:
                heapq.heappush(ready, (at[j], j))
    if len(order) < len(indegree):
        seen = set(order)
        order += sorted((j for j in indegree if j not in seen), key=lambda j: (at[j], j))
    return order


def _topological(steps: Iterable[int], preds: dict[int, list[tuple[int, int]]]) -> list[int]:
    """Steps in precedence order, lowest index first among the ready ones (step order when
    every edge goes forward, as in a plan the system built). A cycle is a plan the
    scheduler cannot model (an unchecked repair can make one): ValueError, never a crash."""
    succ: dict[int, list[int]] = {}
    indegree = {j: 0 for j in steps}
    for j, ps in preds.items():
        for i, _ in ps:
            if i in indegree and j in indegree:
                indegree[j] += 1
                succ.setdefault(i, []).append(j)
    ready = [j for j, d in indegree.items() if d == 0]
    heapq.heapify(ready)
    order: list[int] = []
    while ready:
        i = heapq.heappop(ready)
        order.append(i)
        for j in succ.get(i, []):
            indegree[j] -= 1
            if indegree[j] == 0:
                heapq.heappush(ready, j)
    if len(order) < len(indegree):
        raise ValueError("the precedence constraints of the plan form a cycle")
    return order


def orderable(spec: ScheduleSpec) -> bool:
    """Whether the precedence constraints leave an order at all (no cycle)."""
    preds: dict[int, list[tuple[int, int]]] = {i: [] for i in spec.steps}
    for i, j, lag in spec.edges:
        preds[j].append((i, lag))
    try:
        _topological(spec.steps, preds)
    except ValueError:
        return False
    return True


def earliest_starts(spec: ScheduleSpec) -> dict[int, int]:
    """Earliest start of every step from edges, releases and fixed times, ignoring units."""
    preds: dict[int, list[tuple[int, int]]] = {i: [] for i in spec.steps}
    for i, j, lag in spec.edges:
        preds[j].append((i, lag))
    est: dict[int, int] = {}
    end: dict[int, int] = {}
    for j in _topological(spec.steps, preds):
        if j in spec.fixed_start:
            est[j] = spec.fixed_start[j]
        else:
            t = max(spec.now, spec.releases.get(j, spec.now))
            for i, lag in preds[j]:
                t = max(t, end[i] + lag)
            est[j] = t
        end[j] = spec.fixed_end.get(j, max(est[j] + spec.durations[j], spec.now if j in spec.fixed_start else 0))
    return est


def dispatch_edges(spec: ScheduleSpec, schedule: Schedule, travel: TravelFn) -> list[tuple[int, int, int]]:
    """Plan edges plus the orders the schedule chose: consecutive spans on each unit
    (lag = travel) and the order of every exclusion pair."""
    edges = list(spec.edges)
    by_unit: dict[str, list[SpanSpec]] = {}
    for sp in spec.spans:
        by_unit.setdefault(schedule.unit_of[sp.id], []).append(sp)
    for spans in by_unit.values():
        spans.sort(key=lambda sp: (schedule.start[sp.first], sp.id))
        for a, b in itertools.pairwise(spans):
            edges.append((a.last, b.first, travel(a.location, b.location)))
    for w1, w2 in spec.exclusions:
        first, second = (w1, w2) if schedule.start[w1.first] <= schedule.start[w2.first] else (w2, w1)
        edges.append((first.last, second.first, 0))
    return edges


def assign_units(
    actions: Mapping[int, GroundAction], spec: ScheduleSpec, schedule: Schedule
) -> dict[int, GroundAction]:
    """The plan's actions with each span's unit replaced by the scheduled one and each
    span's 'from' location set to where that unit was before."""
    out = dict(actions)
    # one simultaneous renaming per step: a step shared by two spans (two belt loaders
    # on one hold) must not be renamed twice when the solver swaps their units
    rename: dict[int, dict[str, str]] = {}
    for sp in spec.spans:
        new = schedule.unit_of[sp.id]
        if new != sp.unit:
            for i in sp.steps:
                rename.setdefault(i, {})[sp.unit] = new
    for i, mapping in rename.items():
        a = out[i]
        out[i] = GroundAction(a.name, tuple(mapping.get(x, x) for x in a.args))
    by_unit: dict[str, list[SpanSpec]] = {}
    for sp in spec.spans:
        by_unit.setdefault(schedule.unit_of[sp.id], []).append(sp)
    for u, spans in by_unit.items():
        spans.sort(key=lambda sp: (schedule.start[sp.first], sp.id))
        where = spec.unit_origin.get(u)
        for sp in spans:
            if sp.from_arg is not None and where is not None:
                a = out[sp.first]
                args = list(a.args)
                args[sp.from_arg] = where
                out[sp.first] = GroundAction(a.name, tuple(args))
            where = sp.location
    return out
