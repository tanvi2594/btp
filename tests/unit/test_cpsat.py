"""CP-SAT scheduler on small hand-built specs."""

from __future__ import annotations

import dataclasses

from nshtn.core.actions import DurationSpec
from nshtn.core.actions import GroundAction as GA
from nshtn.schedule.cpsat import ScheduleSpec, SpanSpec, Window, assign_units, dispatch_edges, earliest_starts, solve
from nshtn.schedule.temporal import check_controllable

TRAVEL = {("A", "B"): 100, ("B", "A"): 100}


def travel(a: str, b: str) -> int:
    return 0 if a == b else TRAVEL.get((a, b), 50)


def two_jobs(candidates: tuple[str, ...]) -> ScheduleSpec:
    """Two aircraft (steps 0-2 at A, 3-5 at B), each needing a unit from position to release."""
    return ScheduleSpec(
        steps=tuple(range(6)),
        durations={0: 10, 1: 100, 2: 10, 3: 10, 4: 100, 5: 10},
        edges=((0, 1, 0), (1, 2, 0), (3, 4, 0), (4, 5, 0)),
        spans=(
            SpanSpec("p", "P", "A", 0, 2, (0, 1, 2), "U1", candidates, from_arg=2),
            SpanSpec("q", "Q", "B", 3, 5, (3, 4, 5), "U1", candidates, from_arg=2),
        ),
        unit_origin={u: "DEPOT" for u in candidates},
        targets={2: (0, 1), 5: (0, 1)},
    )


def test_one_unit_serialises_with_travel() -> None:
    spec = two_jobs(("U1",))
    s = solve(spec, travel)
    assert s.ok
    first, _ = sorted([(s.start[0], "p"), (s.start[3], "q")])
    gap = (s.start[3] - s.end[2]) if first[1] == "p" else (s.start[0] - s.end[5])
    assert gap >= 100  # A <-> B travel
    assert s.start[min(0, 3, key=lambda i: s.start[i])] >= 50  # from the depot


def test_two_units_run_in_parallel() -> None:
    s = solve(two_jobs(("U1", "U2")), travel)
    assert s.ok and s.unit_of["p"] != s.unit_of["q"]
    assert s.start[0] == s.start[3] == 50


def test_release_deadline_and_infeasibility() -> None:
    spec = dataclasses.replace(two_jobs(("U1", "U2")), releases={0: 500}, deadlines={5: 400})
    s = solve(spec, travel)
    assert s.ok and s.start[0] >= 500 and s.start[5] <= 400
    assert s.deadline_misses == {}
    # step 2 cannot start before 500 + 10 + 100: the schedule still exists and names the miss
    impossible = dataclasses.replace(spec, deadlines={2: 500, 5: 400})
    late = solve(impossible, travel)
    assert late.ok and late.deadline_misses == {2: 110}
    assert late.start[5] <= 400  # the other deadline is still met


def test_exclusion_windows_do_not_overlap() -> None:
    spec = dataclasses.replace(two_jobs(("U1", "U2")), exclusions=((Window(0, 2), Window(3, 5)),))
    s = solve(spec, travel)
    assert s.end[2] <= s.start[3] or s.end[5] <= s.start[0]


def test_fixed_steps_and_units_are_kept() -> None:
    spec = dataclasses.replace(
        two_jobs(("U1", "U2")), fixed_start={0: 70}, fixed_end={0: 80}, fixed_unit={"p": "U2"}, now=80
    )
    s = solve(spec, travel)
    assert s.start[0] == 70 and s.end[0] == 80 and s.unit_of["p"] == "U2"
    assert all(s.start[i] >= 80 for i in (1, 2, 3, 4, 5))


def test_assign_units_rewrites_unit_and_previous_location() -> None:
    spec = two_jobs(("U1", "U2"))
    s = solve(spec, travel)
    actions = {
        0: GA("position", ("U1", "P", "DEPOT", "A")),
        1: GA("work", ("P", "U1")),
        2: GA("release", ("U1", "P")),
        3: GA("position", ("U1", "Q", "DEPOT", "B")),
        4: GA("work", ("Q", "U1")),
        5: GA("release", ("U1", "Q")),
    }
    out = assign_units(actions, spec, s)
    for first, span in ((0, "p"), (3, "q")):
        unit = s.unit_of[span]
        assert out[first].args[0] == unit and unit in out[first + 1].args and out[first + 2].args[0] == unit
        assert out[first].args[2] == "DEPOT"


def test_one_unit_second_span_starts_from_first_location() -> None:
    spec = two_jobs(("U1",))
    s = solve(spec, travel)
    actions = {i: GA("position" if i in (0, 3) else "x", ("U1", "V", "DEPOT", "A" if i < 3 else "B")) for i in range(6)}
    out = assign_units(actions, spec, s)
    later = 3 if s.start[3] > s.start[0] else 0
    assert out[later].args[2] == ("A" if later == 3 else "B")


def test_schedule_is_left_shifted_and_deterministic() -> None:
    spec = two_jobs(("U1", "U2"))
    a, b = solve(spec, travel), solve(spec, travel)
    assert (a.start, a.unit_of) == (b.start, b.unit_of)
    est = earliest_starts(spec)
    assert all(a.start[i] >= est[i] for i in spec.steps)
    preds = {j: [(i, lag) for i, jj, lag in dispatch_edges(spec, a, travel) if jj == j] for j in spec.steps}
    for j in spec.steps:  # every step starts exactly when its last constraint allows
        bounds = [a.end[i] + lag for i, lag in preds[j]] + [spec.now + 50]
        assert a.start[j] == max(bounds)


def test_controllability_of_a_schedule() -> None:
    spec = dataclasses.replace(two_jobs(("U1", "U2")), deadlines={2: 200})
    s = solve(spec, travel)
    tight = {
        i: DurationSpec(dist="lognormal", median_s=spec.durations[i], sigma=0.5, contingent=True) for i in spec.steps
    }
    fixed = {i: DurationSpec(median_s=spec.durations[i]) for i in spec.steps}
    assert check_controllable(spec, s, travel, fixed).controllable
    assert not check_controllable(spec, s, travel, tight).controllable  # deadline 200 vs 95th percentiles


def test_duration_bounds() -> None:
    d = DurationSpec(dist="lognormal", median_s=600, sigma=0.25, contingent=True)
    lo, hi = d.bounds()
    assert lo < 600 < hi and 380 < lo < 420 and 880 < hi < 920
    assert DurationSpec(median_s=60).bounds() == (60, 60)


def test_assign_units_swaps_units_of_a_shared_step_simultaneously() -> None:
    """Two loaders on one hold: when the solver swaps them, the shared step names both
    (regression: renaming span by span made it name the same loader twice)."""
    from nshtn.core.actions import GroundAction as GA
    from nshtn.schedule.cpsat import Schedule, ScheduleSpec, SpanSpec, assign_units

    actions = {
        0: GA("position_unit", ("L1", "V", "D", "S")),
        1: GA("position_unit", ("L2", "V", "D", "S")),
        2: GA("load2", ("V", "L1", "L2")),
        3: GA("release_unit", ("L1", "V")),
        4: GA("release_unit", ("L2", "V")),
    }
    spans = (
        SpanSpec(id="a", group="V", location="S", first=0, last=3, steps=(0, 2, 3), unit="L1", candidates=("L1", "L2")),
        SpanSpec(id="b", group="V", location="S", first=1, last=4, steps=(1, 2, 4), unit="L2", candidates=("L1", "L2")),
    )
    spec = ScheduleSpec(steps=tuple(actions), durations=dict.fromkeys(actions, 1), edges=(), spans=spans)
    schedule = Schedule(
        status="OPTIMAL", start=dict.fromkeys(actions, 0), end=dict.fromkeys(actions, 1), unit_of={"a": "L2", "b": "L1"}
    )
    out = assign_units(actions, spec, schedule)
    assert out[2] == GA("load2", ("V", "L2", "L1"))
    assert out[0].args[0] == "L2" and out[4].args[0] == "L1"
