"""STNU of a schedule, for the temporal admission check (validator check 8, M4).

Each step has a start and an end timepoint. A step whose duration is uncertain is a
contingent link bounded by the quantiles of its distribution; a step with a fixed
duration is a requirement. Dispatch edges (plan edges plus the unit and exclusion
orders the schedule chose, with travel lags) become ``start_j - end_i >= lag``.
Releases, deadlines and steps already started are tied to a reference timepoint ``Z``
at the schedule's "now". Steps already finished are left out (their effects are facts
by then), except as fixed origins of edges into later steps.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from nshtn.core.actions import DurationSpec
from nshtn.schedule.cpsat import Schedule, ScheduleSpec, TravelFn, dispatch_edges
from nshtn.schedule.stnu import STNU, DCResult, dynamically_controllable

Z = "Z"


def stnu_of(spec: ScheduleSpec, schedule: Schedule, travel: TravelFn, duration: Callable[[int], DurationSpec]) -> STNU:
    net = STNU()
    net.add_node(Z)
    now = spec.now
    done = set(spec.fixed_end)

    def s(i: int) -> str:
        return f"s{i}"

    def e(i: int) -> str:
        return f"e{i}"

    for i in spec.steps:
        if i in done:
            continue
        if i in spec.fixed_start:
            net.add_requirement(Z, s(i), spec.fixed_start[i] - now, spec.fixed_start[i] - now)
        lo, hi = duration(i).bounds()
        if hi > lo:
            net.add_contingent(s(i), e(i), lo, hi)
        else:
            net.add_requirement(s(i), e(i), lo, lo)
        net.add_requirement(Z, s(i), max(0, spec.releases.get(i, now) - now))
        if i in spec.deadlines:
            net.add_requirement(Z, s(i), hi=spec.deadlines[i] - now)
    for i, j, lag in dispatch_edges(spec, schedule, travel):
        if j in done:
            continue
        if i in done:
            net.add_requirement(Z, s(j), spec.fixed_end[i] + lag - now)
        else:
            net.add_requirement(e(i), s(j), lag)
    return net


def check_controllable(
    spec: ScheduleSpec, schedule: Schedule, travel: TravelFn, durations: Mapping[int, DurationSpec]
) -> DCResult:
    return dynamically_controllable(stnu_of(spec, schedule, travel, durations.__getitem__))
