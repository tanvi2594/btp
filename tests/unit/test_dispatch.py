"""Greedy dispatch baselines (nshtn.schedule.dispatch): valid schedules, unit choice, and the
forced order of exclusion windows."""

from __future__ import annotations

import pytest

from nshtn.schedule.cpsat import ScheduleSpec, SpanSpec, Window, solve
from nshtn.schedule.dispatch import check, dispatch, latest_starts


def travel(a: str, b: str) -> int:
    return 0 if a == b else 10


def two_aircraft(**kw: object) -> ScheduleSpec:
    # aircraft A: position (0), serve (1), release (2); aircraft B: 3, 4, 5. One tug U1
    # waits at A's stand; U2 is far away (60 s). B is released at 0, A at 50.
    spans = (
        SpanSpec("A", "A", "SA", 0, 2, (0, 1, 2), "U1", ("U1", "U2")),
        SpanSpec("B", "B", "SB", 3, 5, (3, 4, 5), "U1", ("U1", "U2")),
    )
    base = dict(
        steps=tuple(range(6)),
        durations={0: 5, 1: 30, 2: 5, 3: 5, 4: 30, 5: 5},
        edges=((0, 1, 0), (1, 2, 0), (3, 4, 0), (4, 5, 0)),
        releases={0: 50, 3: 0},
        spans=spans,
        unit_origin={"U1": "SA", "U2": "FAR"},
    )
    base.update(kw)
    return ScheduleSpec(**base)  # type: ignore[arg-type]


def far(a: str, b: str) -> int:
    return 60 if "FAR" in (a, b) else travel(a, b)


def test_fcfs_serves_the_first_request_with_the_unit_that_arrives_first() -> None:
    spec = two_aircraft()
    out = dispatch(spec, far, "fcfs")
    assert out.ok and check(spec, out, far) == []
    # B asks first (t=0): U1 reaches B's stand at 10, U2 at 60, so B takes U1
    assert out.unit_of["B"] == "U1" and out.start[3] == 10
    # A asks at 50: U1 is busy until 50 at B's stand (+10 travel = 60), U2 arrives at 60
    assert out.start[0] == 60


def test_planner_keeps_the_planned_units() -> None:
    spec = two_aircraft()
    out = dispatch(spec, far, "planner")
    assert out.ok and check(spec, out, far) == []
    assert out.unit_of == {"A": "U1", "B": "U1"}
    # one tug serves both, in the order of their requests: B (t=0, arrives 10), then A
    assert out.start[3] == 10 and out.start[0] >= out.end[5] + 10


def test_exclusion_window_whose_end_depends_on_the_other_waits_for_it() -> None:
    # fuel window (0..1); a bus window (2..4) whose release (4) follows boarding (3),
    # which follows the end of fuelling (1). The bus can be positioned at once, but if it
    # went first, fuelling could never start: the order must be fuel, then bus.
    spec = ScheduleSpec(
        steps=(0, 1, 2, 3, 4),
        durations={0: 10, 1: 10, 2: 5, 3: 5, 4: 5},
        edges=((0, 1, 0), (1, 3, 0), (2, 3, 0), (3, 4, 0)),
        releases={0: 20},
        spans=(SpanSpec("BUS", "A", "S", 2, 4, (2, 3, 4), "B1", ("B1",)),),
        exclusions=((Window(2, 4), Window(0, 1)),),
        unit_origin={"B1": "S"},
    )
    out = dispatch(spec, travel, "fcfs")
    assert out.ok and check(spec, out, travel) == []
    assert out.start[2] >= out.end[1]


def test_dispatch_and_cpsat_agree_on_validity() -> None:
    spec = two_aircraft()
    for out in (solve(spec, far), dispatch(spec, far, "fcfs")):
        assert out.ok and check(spec, out, far) == []


def test_unknown_method_is_rejected() -> None:
    with pytest.raises(ValueError):
        dispatch(two_aircraft(), travel, "random")


def test_interleaving_spans_of_one_aircraft_never_share_a_unit() -> None:
    # aircraft A has two loader spans whose step ranges interleave (0..3 and 1..2); one
    # loader would serve both in time (1..2 ends before 3), but spans are rebuilt from
    # (unit, aircraft) names in step order, so sharing a name would mis-pair them
    spec = ScheduleSpec(
        steps=(0, 1, 2, 3),
        durations={0: 5, 1: 5, 2: 5, 3: 5},
        edges=((1, 2, 0), (2, 0, 0), (0, 3, 0)),
        spans=(
            SpanSpec("A@0", "A", "S", 0, 3, (0, 3), "L1", ("L1", "L2")),
            SpanSpec("A@1", "A", "S", 1, 2, (1, 2), "L2", ("L1", "L2")),
        ),
        unit_origin={"L1": "S", "L2": "S"},
    )
    out = dispatch(spec, travel, "fcfs")
    assert out.ok and check(spec, out, travel) == []
    assert out.unit_of["A@0"] != out.unit_of["A@1"]


def test_units_needed_at_the_same_time_are_granted_together() -> None:
    # aircraft A and B each need two trucks at once (the first truck's release follows the
    # second's positioning); there are two trucks. Granting one to each would deadlock.
    def aircraft(g: str, o: int) -> tuple[SpanSpec, SpanSpec]:
        return (
            SpanSpec(f"{g}1", g, g, o, o + 3, (o, o + 3), "T1", ("T1", "T2")),
            SpanSpec(f"{g}2", g, g, o + 1, o + 2, (o + 1, o + 2), "T2", ("T1", "T2")),
        )

    spec = ScheduleSpec(
        steps=tuple(range(8)),
        durations=dict.fromkeys(range(8), 5),
        edges=((0, 1, 0), (1, 2, 0), (2, 3, 0), (4, 5, 0), (5, 6, 0), (6, 7, 0)),
        releases={0: 0, 4: 0},
        spans=(*aircraft("A", 0), *aircraft("B", 4)),
        unit_origin={"T1": "A", "T2": "B"},
    )
    for method in ("fcfs", "planner"):
        out = dispatch(spec, travel, method)
        assert out.ok and check(spec, out, travel) == [], method
        assert {out.unit_of["A1"], out.unit_of["A2"]} == {"T1", "T2"}


def test_jit_gives_the_scarce_unit_to_the_aircraft_with_least_slack() -> None:
    """One tug, two requests at once: fcfs breaks the tie by order, jit by latest start."""
    spans = (
        SpanSpec("A", "A", "S", 0, 2, (0, 1, 2), "U1", ("U1",)),
        SpanSpec("B", "B", "S", 3, 5, (3, 4, 5), "U1", ("U1",)),
    )
    spec = two_aircraft(releases={0: 0, 3: 0}, spans=spans, unit_origin={"U1": "S"}, targets={2: (1000, 1), 5: (60, 1)})
    assert latest_starts(spec) == {2: 1000, 1: 970, 0: 965, 5: 60, 4: 30, 3: 25}
    early, jit = dispatch(spec, travel, "fcfs"), dispatch(spec, travel, "jit")
    assert early.ok and jit.ok and check(spec, jit, travel) == []
    assert early.start[0] < early.start[3] and jit.start[3] < jit.start[0]
    assert jit.lateness(spec).get(5, 0) == 0 and early.lateness(spec)[5] > 0


def test_jit_reports_a_missed_deadline() -> None:
    out = dispatch(two_aircraft(targets={2: (10, 1)}, deadlines={2: 10}), far, "jit")
    assert out.ok and out.deadline_misses.get(2, 0) > 0
