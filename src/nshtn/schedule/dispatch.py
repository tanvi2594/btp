"""Greedy dispatch: baseline schedulers to compare with CP-SAT (throughput, Section 4.10).

They read the same :class:`ScheduleSpec` and return the same :class:`Schedule` as
:func:`nshtn.schedule.cpsat.solve`, so the engine, the repair loop and the validator run
unchanged on top of them. They build the schedule in time order, as a ramp desk without a
planning tool dispatches: the step that can start earliest is placed next, as early as its
predecessors, its release time, its units and the exclusions allow. None of them optimises;
``fcfs`` and ``planner`` ignore targets and deadlines, ``jit`` orders by them (a missed
deadline is reported as by CP-SAT).

- ``fcfs`` (first come, first served): a unit request (the positioning step of a span)
  takes, among the compatible units no other aircraft holds, the one that can reach the
  aircraft first; requests competing for a unit are served in the order they were made.
- ``planner``: every span keeps the unit the HTN planner (or the last repair) chose; each
  unit serves its aircraft in the order of their requests.
- ``jit`` (deadline-aware): TOBT-ordered, just-in-time dispatch. Every step has a latest
  start, computed backwards from the TOBTs through the plan's edges; a unit is requested
  only ``jit_margin_s`` before its latest start, and requests competing for a unit are
  served in order of latest start (least slack first). Units are chosen as by ``fcfs``.
  The order this gives is then executed as early as it allows, as for every method.

The model is the CP-SAT model's: a unit is held from its positioning step to its release
step and travels between aircraft at road speed; two spans of one aircraft whose step
ranges interleave never share a unit (spans are rebuilt from unit names in step order);
two windows of an exclusion pair (C1) never overlap. A dispatcher also needs the look-ahead
any ramp desk has, without which it deadlocks at once:

- an exclusion window whose end depends on the other window (boarding after fuelling) is
  dispatched after it;
- two units of one kind that an aircraft must hold at the same time (two catering trucks,
  one per door: neither can be released before the other is positioned) are granted
  together or not at all.

If every remaining step still waits for a unit or a window that only a waiting step would
free (a circular wait), the result is INFEASIBLE.
"""

from __future__ import annotations

import dataclasses
import heapq
import itertools
import time
from collections.abc import Sequence

from nshtn.schedule.cpsat import Schedule, ScheduleSpec, SpanSpec, TravelFn, Window, _topological, left_shift

METHODS = ("fcfs", "planner", "jit")


def _interleave(a: SpanSpec, b: SpanSpec) -> bool:
    return a.first < b.first < a.last or b.first < a.first < b.last


def latest_starts(spec: ScheduleSpec) -> dict[int, int]:
    """Latest start of every step that still meets every target it leads to (backwards
    through the edges, ignoring units); steps that lead to no target are left out."""
    steps = set(spec.steps)
    succ: dict[int, list[tuple[int, int]]] = {}
    preds: dict[int, list[tuple[int, int]]] = {j: [] for j in steps}
    for i, j, lag in spec.edges:
        if i in steps and j in steps:
            succ.setdefault(i, []).append((j, lag))
            preds[j].append((i, lag))
    latest: dict[int, int] = {}
    for i in reversed(_topological(steps, preds)):
        options = [latest[j] - lag - spec.durations[i] for j, lag in succ.get(i, []) if j in latest]
        if i in spec.targets:
            options.append(spec.targets[i][0])
        if options:
            latest[i] = min(options)
    return latest


def dispatch(spec: ScheduleSpec, travel: TravelFn, method: str = "fcfs", jit_margin_s: int = 600) -> Schedule:
    if method not in METHODS:
        raise ValueError(f"unknown dispatch method {method!r}; expected one of {METHODS}")
    t0 = time.perf_counter()
    steps = set(spec.steps)
    preds: dict[int, list[tuple[int, int]]] = {j: [] for j in steps}
    succ: dict[int, list[int]] = {j: [] for j in steps}
    for i, j, lag in spec.edges:
        if i in steps and j in steps:
            preds[j].append((i, lag))
            succ[i].append(j)
    indegree = {j: len(preds[j]) for j in steps}
    # ancestors of every step as a bit set (a cycle raises ValueError, as in CP-SAT's hints)
    anc: dict[int, int] = {}
    for j in _topological(steps, preds):
        bits = 0
        for i, _ in preds[j]:
            bits |= anc[i] | (1 << i)
        anc[j] = bits

    def before(i: int, j: int) -> bool:
        """Step i precedes step j through the plan's edges."""
        return bool((anc[j] >> i) & 1)

    first_of: dict[int, list[SpanSpec]] = {}
    last_of: dict[int, list[SpanSpec]] = {}
    for sp in spec.spans:
        first_of.setdefault(sp.first, []).append(sp)
        last_of.setdefault(sp.last, []).append(sp)
    options: dict[str, tuple[str, ...]] = {}
    for sp in spec.spans:
        if sp.id in spec.fixed_unit:
            options[sp.id] = (spec.fixed_unit[sp.id],)
        elif method == "planner" or not sp.candidates:
            options[sp.id] = (sp.unit,)
        else:
            options[sp.id] = sp.candidates
    clash: dict[str, list[str]] = {sp.id: [] for sp in spec.spans}
    together: dict[str, list[SpanSpec]] = {sp.id: [] for sp in spec.spans}
    for a_i, a in enumerate(spec.spans):
        for b in spec.spans[a_i + 1 :]:
            if a.group != b.group:
                continue
            if _interleave(a, b):
                clash[a.id].append(b.id)
                clash[b.id].append(a.id)
            # two units of one kind that the aircraft must hold at the same time
            same_kind = set(a.candidates or (a.unit,)) & set(b.candidates or (b.unit,))
            if same_kind and before(b.first, a.last) and before(a.first, b.last):
                together[a.id].append(b)
                together[b.id].append(a)
    windows_at: dict[int, list[tuple[Window, Window]]] = {}
    after: set[tuple[int, int]] = set()  # (window first, first of the window that must precede it)
    for w1, w2 in spec.exclusions:
        windows_at.setdefault(w1.first, []).append((w1, w2))
        windows_at.setdefault(w2.first, []).append((w2, w1))
        for mine, other in ((w1, w2), (w2, w1)):
            ends_on_other = before(other.first, mine.last) or before(other.last, mine.last)
            if mine.last in (other.first, other.last) or ends_on_other:
                after.add((mine.first, other.first))
    window_lasts = {w.last for w1, w2 in spec.exclusions for w in (w1, w2)}

    free_at: dict[str, int] = {}
    where: dict[str, str | None] = {}
    holder: dict[str, str] = {}  # unit -> span holding or reserving it
    start: dict[int, int] = {}
    end: dict[int, int] = {}
    unit_of: dict[str, str] = {}

    latest = latest_starts(spec) if method == "jit" else {}

    def arrival(u: str, location: str) -> int:
        """When unit u can be at ``location``: from where it is now (as CP-SAT bounds every
        span of the unit) and, if it served an aircraft in this schedule, from there."""
        origin = spec.unit_origin.get(u)
        t = spec.now + (travel(origin, location) if origin is not None else 0)
        if u in free_at:
            prev = where.get(u)
            t = max(t, free_at[u] + (travel(prev, location) if prev is not None else 0))
        return t

    def request_time(j: int) -> int:
        t = max(spec.now, spec.releases.get(j, spec.now))
        for i, lag in preds[j]:
            t = max(t, end[i] + lag)
        if j in latest and j in first_of:  # just in time: ask for the unit close to its latest start
            t = max(t, latest[j] - jit_margin_s)
        return t

    def choose(sp: SpanSpec, t: int, taken: dict[str, str]) -> tuple[int, str] | None:
        best: tuple[int, bool, str] | None = None
        for u in options[sp.id]:
            if u in holder or u in taken.values():
                continue
            if any(unit_of.get(o) == u or taken.get(o) == u for o in clash[sp.id]):
                continue
            key = (max(t, arrival(u, sp.location)), u != sp.unit, u)
            if best is None or key < best:
                best = key
        return None if best is None else (best[0], best[2])

    def feasible(j: int) -> tuple[int, dict[str, str]] | None:
        """Earliest start of j now and the units it takes (with those reserved for spans it
        needs at the same time); None while it must wait for units or a window."""
        if j in spec.fixed_start:
            return spec.fixed_start[j], {sp.id: unit_of.get(sp.id, options[sp.id][0]) for sp in first_of.get(j, [])}
        t = request_time(j)
        taken: dict[str, str] = {}
        for sp in first_of.get(j, []):
            if sp.id in unit_of:  # reserved with an earlier request
                t = max(t, arrival(unit_of[sp.id], sp.location))
                continue
            got = choose(sp, t, taken)
            if got is None:
                return None
            t = max(t, got[0])
            taken[sp.id] = got[1]
            for b in together[sp.id]:
                if b.id in unit_of or b.id in taken or b.first in start:
                    continue
                other = choose(b, t, taken)
                if other is None:
                    return None
                taken[b.id] = other[1]
        for mine, rival in windows_at.get(j, []):
            if rival.first in start or (mine.first, rival.first) in after:  # the rival goes first
                if rival.last not in end:
                    return None
                t = max(t, end[rival.last])
        return t, taken

    heap: list[tuple[int, int, int, int]] = []
    blocked: set[int] = set()

    def rank(j: int, at: int) -> tuple[int, int, int, int]:
        """Started steps first; then by start time; among equal starts, the earlier request."""
        fixed = j in spec.fixed_start
        order = spec.fixed_start[j] if fixed else latest.get(j, spec.horizon) if latest else request_time(j)
        return (at, 0 if fixed else 1, order, j)

    def push(j: int) -> None:
        f = feasible(j)
        if f is None:
            blocked.add(j)
        else:
            heapq.heappush(heap, rank(j, f[0]))

    for j in sorted(steps):
        if indegree[j] == 0:
            push(j)
    while heap or blocked:
        if not heap:
            waiting = sorted(blocked)
            blocked.clear()
            for j in waiting:
                push(j)
            if not heap:  # a circular wait
                return Schedule(status="INFEASIBLE", wall_ms=(time.perf_counter() - t0) * 1000)
            continue
        at, _, _, j = heapq.heappop(heap)
        if j in start:
            continue
        f = feasible(j)
        if f is None:
            blocked.add(j)
            continue
        t, taken = f
        if t > at:  # stale: the units it wanted were taken meanwhile
            heapq.heappush(heap, rank(j, t))
            continue
        start[j] = t
        if j in spec.fixed_end:
            end[j] = spec.fixed_end[j]
        elif j in spec.fixed_start:
            end[j] = max(spec.now, t + spec.durations[j])
        else:
            end[j] = t + spec.durations[j]
        for sid, u in taken.items():
            unit_of[sid] = u
            holder[u] = sid
        freed = j in window_lasts
        for sp in last_of.get(j, []):
            held = unit_of.get(sp.id)
            if held is not None and holder.get(held) == sp.id:
                del holder[held]
                free_at[held] = end[j]
                where[held] = sp.location
                freed = True
        for k in succ[j]:
            indegree[k] -= 1
            if indegree[k] == 0:
                push(k)
        if freed and blocked:
            waiting = sorted(blocked)
            blocked.clear()
            for k in waiting:
                push(k)
    for sp in spec.spans:  # a span whose positioning step never ran here keeps its unit
        unit_of.setdefault(sp.id, options[sp.id][0])
    late = sum(w * max(0, start[i] - target) for i, (target, w) in spec.targets.items())
    raw = Schedule(
        status="FEASIBLE",
        start=start,
        end=end,
        unit_of=unit_of,
        objective=float(late),
        wall_ms=(time.perf_counter() - t0) * 1000,
    )
    shifted = left_shift(spec, raw, travel)
    misses = {i: shifted.start[i] - d for i, d in spec.deadlines.items() if shifted.start[i] > d}
    return dataclasses.replace(shifted, deadline_misses=misses)


def check(spec: ScheduleSpec, schedule: Schedule, travel: TravelFn) -> list[str]:
    """Constraint violations of a schedule (for tests): edges, releases, unit overlap and
    travel, interleaving spans of one aircraft on one unit, exclusions."""
    out: list[str] = []
    s, e = schedule.start, schedule.end
    for i, j, lag in spec.edges:
        if j not in spec.fixed_start and s[j] < e[i] + lag:
            out.append(f"edge {i}->{j}: {s[j]} < {e[i]} + {lag}")
    for j, r in spec.releases.items():
        if j not in spec.fixed_start and s[j] < r:
            out.append(f"release {j}: {s[j]} < {r}")
    for a_i, a in enumerate(spec.spans):
        for b in spec.spans[a_i + 1 :]:
            shared = a.group == b.group and _interleave(a, b) and schedule.unit_of[a.id] == schedule.unit_of[b.id]
            if shared and not (a.first in spec.fixed_start and b.first in spec.fixed_start):
                out.append(f"spans {a.id} and {b.id} interleave on {schedule.unit_of[a.id]}")
    by_unit: dict[str, list[SpanSpec]] = {}
    for sp in spec.spans:
        by_unit.setdefault(schedule.unit_of[sp.id], []).append(sp)
    for u, spans in by_unit.items():
        ordered: Sequence[SpanSpec] = sorted(spans, key=lambda sp: (s[sp.first], sp.id))
        for a, b in itertools.pairwise(ordered):
            if b.first in spec.fixed_start:
                continue
            if s[b.first] < e[a.last] + travel(a.location, b.location):
                out.append(f"unit {u}: {b.id} starts before {a.id} ends plus travel")
    for w1, w2 in spec.exclusions:
        if not (s[w2.first] >= e[w1.last] or s[w1.first] >= e[w2.last]):
            out.append(f"exclusion {w1} / {w2} overlaps")
    return out
