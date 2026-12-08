"""A-CDM republishing after a reschedule: TSAT when start-up falls past its window, and
a new slot (CTOT) whenever the implied take-off misses the slot window, even when the
TSAT itself does not move (regression: seed 13 stopped on C9 after a reschedule)."""

from __future__ import annotations

from nshtn.core.actions import GroundAction as GA
from nshtn.core.state import State
from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.simulation import ApronScheduler
from nshtn.schedule.cpsat import Schedule, ScheduleSpec

CFG = load_apron().cfg
SCHED = ApronScheduler(build_domain(CFG), CFG, seed=0)
C9 = CFG.rules.c9
TAXI = CFG.traffic.taxi_out_s
REQ = {0: GA("request_startup", ("V1", "C1"))}
SPEC = ScheduleSpec(steps=(0,), durations={0: 60}, edges=())


def republish(start: int, **fluents: int) -> dict:  # type: ignore[type-arg]
    belief = State.build({"V1": "visit", "C1": "crew"}, [], {(k, "V1"): v for k, v in fluents.items()})
    return SCHED.republish(SPEC, Schedule(status="OPTIMAL", start={0: start}, end={0: start + 60}), REQ, belief, set())


def test_nothing_to_publish_inside_both_windows() -> None:
    assert republish(10_000, tsat=10_000, ctot=10_000 + TAXI) == {}


def test_tsat_and_slot_follow_a_late_startup() -> None:
    late = 10_000 + C9.tsat_after_s + 600
    updates = republish(late, tsat=10_000, ctot=10_000 + TAXI)
    assert updates[("tsat", "V1")] == late
    assert updates[("ctot", "V1")] == late + TAXI


def test_slot_moves_even_when_tsat_does_not() -> None:
    # start-up inside the TSAT window, but take-off past the slot window
    start = 10_000 + C9.tsat_after_s
    ctot = 10_000 + TAXI - C9.ctot_after_s  # slot window ends before start + taxi
    updates = republish(start, tsat=10_000, ctot=ctot)
    assert ("tsat", "V1") not in updates
    assert updates[("ctot", "V1")] == start + TAXI


def test_started_requests_are_left_alone() -> None:
    belief = State.build({"V1": "visit", "C1": "crew"}, [], {("tsat", "V1"): 10_000})
    sched = Schedule(status="OPTIMAL", start={0: 99_999}, end={0: 99_999})
    assert SCHED.republish(SPEC, sched, REQ, belief, {0}) == {}
