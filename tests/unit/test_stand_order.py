"""C7 in the schedule: aircraft on one stand, or on two that overlap (MARS), come in turn."""

from __future__ import annotations

from nshtn.core.actions import GroundAction
from nshtn.core.state import State
from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.simulation import ApronScheduler

CFG = load_apron().cfg
SCHEDULER = ApronScheduler(build_domain(CFG), CFG, 0)
BUFFER = CFG.rules.c7.stand_buffer_s


def belief(**sibt: int) -> State:
    return State.build({v: "visit" for v in sibt}, [], {("sibt", v): t for v, t in sibt.items()})


def actions(*pairs: tuple[str, str]) -> dict[int, GroundAction]:
    """on_block and pushback of each (visit, stand), numbered 2k and 2k + 1."""
    out: dict[int, GroundAction] = {}
    for k, (visit, stand) in enumerate(pairs):
        out[2 * k] = GroundAction("on_block", (visit, stand))
        out[2 * k + 1] = GroundAction("pushback", (visit, "TUG", stand))
    return out


def test_one_stand_is_used_in_turn() -> None:
    edges = SCHEDULER._stand_edges(actions(("V1", "A1"), ("V2", "A1")), belief(V1=100, V2=200), {})
    assert edges == [(1, 2, BUFFER)]


def test_overlapping_stands_are_used_in_turn() -> None:
    plan = actions(("V1", "B3W"), ("V2", "B3L"), ("V3", "B3R"), ("V4", "B3W"))
    edges = set(SCHEDULER._stand_edges(plan, belief(V1=100, V2=200, V3=210, V4=900), {}))
    # the wide stand before both halves, both halves before its next use; the halves are independent
    assert {(1, 2, BUFFER), (1, 4, BUFFER), (3, 6, BUFFER), (5, 6, BUFFER)} <= edges
    assert (3, 4, BUFFER) not in edges and (5, 2, BUFFER) not in edges


def test_an_aircraft_already_on_the_overlapping_stand_leaves_first() -> None:
    plan = {0: GroundAction("pushback", ("V7", "TUG", "B3W")), 1: GroundAction("on_block", ("V8", "B3L"))}
    assert SCHEDULER._stand_edges(plan, belief(V7=900, V8=100), {}) == [(0, 1, BUFFER)]


def test_a_block_in_under_way_is_not_constrained() -> None:
    plan = actions(("V1", "B3W"), ("V2", "B3L"))
    assert SCHEDULER._stand_edges(plan, belief(V1=100, V2=200), {2: 150, 0: 90}) == []
