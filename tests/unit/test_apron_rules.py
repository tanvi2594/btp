"""Rules C1 to C10 (and the H* helper guards): each has at least one passing and one
failing case, enforced by a meta-test over the registry."""

from __future__ import annotations

from typing import Any

import pytest

from nshtn.core.actions import GroundAction as GA
from nshtn.core.rules import RuleContext
from nshtn.core.state import State
from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.rules import RULES, SPECIAL

CFG = load_apron().cfg
P = CFG.rules

OBJECTS = {
    "V1": "visit",
    "V2": "visit",
    "C1": "crew",
    "HYD": "hydrant_dispenser",
    "CAT1": "catering_highlift",
    "TUGW": "tug",
    "TUGN": "tug",
    "BLD": "belt_loader",
    "DEP_H1": "depot",
    "A1": "stand",
    "A2": "stand",
    "B2": "stand",
    "B3L": "stand",
    "B3R": "stand",
    "B3W": "stand",
}


def st(*facts: tuple[str, ...], time: int = 21600, **fluents: Any) -> State:
    """Fluent kwargs use '__' between key parts: tsat__V1=..."""
    return State.build(OBJECTS, facts, {tuple(k.split("__")): v for k, v in fluents.items()}, time=time)


def ctx(**conditions: Any) -> RuleContext:
    return RuleContext(params={"config": CFG}, conditions=conditions)


B788 = ("visit_type", "V1", "B788")
A320 = ("visit_type", "V1", "A320N")
FUEL = GA("start_fuelling", ("V1", "HYD"))
READY = (("chocks_in", "V1"), ("engines_off", "V1"))
PAX_OK = (("fuel_comm", "V1"), ("cabin_crew_at_doors", "V1"), ("exits_clear", "V1"))

# rule id -> [(state, subject, conditions, expect_ok)]
CASES: dict[str, list[tuple[State, GA | None, dict[str, Any], bool]]] = {
    "C1": [
        (st(*READY, ("deboarded", "V1")), FUEL, {}, True),
        (st(("engines_off", "V1"), ("deboarded", "V1")), FUEL, {}, False),  # no chocks
        (st(*READY, ("deboarded", "V1"), ("unit_attached", "CAT1", "V1")), FUEL, {}, False),  # hazard zone
        (st(*READY), FUEL, {}, False),  # passengers on board, no precautions
        (st(*READY, *PAX_OK), FUEL, {}, True),
        (st(*READY, *PAX_OK, ("door_obstructed", "V1")), FUEL, {}, False),
        (st(("fuel_in_progress", "V1"), ("door_obstructed", "V1")), GA("board_bridge", ("V1",)), {}, False),
        (st(("deboarded", "V1")), GA("board_bridge", ("V1",)), {}, True),
    ],
    "C2": [
        (st(B788, (SPECIAL, "TUGW")), GA("position_unit", ("TUGW", "V1", "DEP_H1", "B2")), {}, True),
        (st(B788), GA("position_unit", ("TUGN", "V1", "DEP_H1", "B2")), {}, False),  # not wide-body rated
        (st(A320, ("unit_attached", "TUGN", "V2")), GA("position_unit", ("TUGN", "V1", "DEP_H1", "A1")), {}, False),
        (st(A320), GA("position_unit", ("HYD", "V1", "DEP_H1", "B3R")), {}, False),  # no hydrant pit
        (st(B788), GA("position_unit", ("BLD", "V1", "DEP_H1", "B2")), {}, False),  # belt loader, ULD hold
    ],
    "C3": [
        (st(("gate_closed", "V1"), ("fuelled", "V1")), GA("issue_loadsheet", ("V1",)), {}, False),
        (st(("gate_closed", "V1"), ("fuelled", "V1"), ("bags_loaded", "V1")), GA("issue_loadsheet", ("V1",)), {}, True),
        (st(("loadsheet_issued", "V1")), GA("close_doors", ("V1",)), {}, False),  # not signed
        (
            st(("loadsheet_issued", "V1"), ("loadsheet_signed", "V1"), pax_final__V1=150, ls_pax__V1=150),
            GA("close_doors", ("V1",)),
            {},
            True,
        ),
        (
            st(
                ("loadsheet_issued", "V1"),
                ("loadsheet_signed", "V1"),
                pax_final__V1=150 + P.c3.lmc_limit_pax + 1,
                ls_pax__V1=150,
            ),
            GA("close_doors", ("V1",)),
            {},
            False,
        ),
    ],
    "C4": [
        (st(("international", "V1"), noshow_bags__V1=2), GA("close_doors", ("V1",)), {}, False),
        (st(("international", "V1"), noshow_bags__V1=0), GA("close_doors", ("V1",)), {}, True),
        (st(noshow_bags__V1=2), GA("close_doors", ("V1",)), {}, True),  # domestic
    ],
    "C5": [
        (st(tsat__V1=25000, max_offblock__C1=26000), GA("confirm_crew", ("V1", "C1")), {}, True),
        (st(tsat__V1=27000, max_offblock__C1=26000), GA("confirm_crew", ("V1", "C1")), {}, False),
        (st(tsat__V1=25000, max_offblock__C1=26000), GA("request_startup", ("V1", "C1")), {"lvp": True}, False),
        (
            st(("crew_cat3b", "C1"), tsat__V1=25000, max_offblock__C1=26000),
            GA("taxi_out", ("V1", "C1")),
            {"lvp": True},
            True,
        ),
    ],
    "C6": [
        (st(("mel_open", "V1", "apu")), GA("technical_release", ("V1",)), {}, False),
        (st(("mel_open", "V1", "apu"), ("mel_deferred", "V1", "apu")), GA("technical_release", ("V1",)), {}, True),
        (st(("mel_open", "V1", "apu"), ("mel_deferred", "V1", "apu")), GA("start_apu", ("V1", "B788")), {}, False),
        (
            st(("mel_open", "V1", "autoland"), ("mel_deferred", "V1", "autoland")),
            GA("request_startup", ("V1", "C1")),
            {"lvp": True},
            False,
        ),
        (
            st(("mel_open", "V1", "autoland"), ("mel_deferred", "V1", "autoland")),
            GA("request_startup", ("V1", "C1")),
            {"lvp": False},
            True,
        ),
        (st(("mel_open", "V1", "apu"), ("mel_deferred", "V1", "apu")), GA("request_startup", ("V1", "C1")), {}, False),
    ],
    "C7": [
        # block-in: the stand (and its MARS neighbours) must be physically clear
        (st(A320, ("ac_on_stand", "V2", "A2")), GA("on_block", ("V1", "A1")), {}, True),
        (st(A320, ("ac_on_stand", "V2", "A1")), GA("on_block", ("V1", "A1")), {}, False),
        (st(A320, ("ac_on_stand", "V2", "B3W")), GA("on_block", ("V1", "B3L")), {}, False),
        (st(A320, sibt__V1=22000, sobt__V1=26000), GA("allocate_stand", ("V1", "A1")), {}, True),
        (st(B788, sibt__V1=22000, sobt__V1=26000), GA("allocate_stand", ("V1", "A1")), {}, False),  # code
        (
            st(("visit_type", "V1", "AT76"), sibt__V1=22000, sobt__V1=26000),
            GA("allocate_stand", ("V1", "A1")),
            {},
            False,
        ),  # remote only
        (
            st(
                B788,
                ("visit_type", "V2", "A320N"),
                ("assigned_stand", "V2", "B3L"),
                sibt__V1=22000,
                sobt__V1=26000,
                sibt__V2=24000,
                sobt__V2=28000,
            ),
            GA("allocate_stand", ("V1", "B3W")),
            {},
            False,
        ),  # MARS
        (
            st(
                B788,
                ("visit_type", "V2", "A320N"),
                ("assigned_stand", "V2", "B3L"),
                sibt__V1=22000,
                sobt__V1=26000,
                sibt__V2=30000,
                sobt__V2=33000,
            ),
            GA("allocate_stand", ("V1", "B3W")),
            {},
            True,
        ),  # no overlap
        (
            st(
                A320,
                ("visit_type", "V2", "A320N"),
                ("assigned_stand", "V2", "B3R"),
                sibt__V1=22000,
                sobt__V1=26000,
                sibt__V2=22000,
                sobt__V2=26000,
            ),
            GA("allocate_stand", ("V1", "B3L")),
            {},
            True,
        ),  # L and R together
    ],
    "C8": [
        (st(), GA("place_chocks", ("V1",)), {"alert_level": P.c8.top_alert_level}, False),
        (st(), GA("place_chocks", ("V1",)), {"alert_level": P.c8.top_alert_level - 1}, True),
    ],
    "C9": [
        (st(tsat__V1=25000), GA("request_startup", ("V1", "C1")), {}, False),  # not published
        (st(("tsat_published", "V1"), tsat__V1=25000), GA("request_startup", ("V1", "C1")), {}, True),
        (
            st(("tsat_published", "V1"), tsat__V1=25000, time=25000 + P.c9.tsat_after_s + 1),
            GA("request_startup", ("V1", "C1")),
            {},
            False,
        ),  # window closed
        (
            st(("tsat_published", "V1"), tsat__V1=25000, time=25000 - P.c9.tsat_before_s - 1),
            GA("request_startup", ("V1", "C1")),
            {"executing": True},
            False,
        ),  # too early
        (
            st(("tsat_published", "V1"), tsat__V1=25000, ctot__V1=25000 + CFG.traffic.taxi_out_s),
            GA("request_startup", ("V1", "C1")),
            {},
            True,
        ),
        (
            st(("tsat_published", "V1"), tsat__V1=25000, ctot__V1=27000),
            GA("request_startup", ("V1", "C1")),
            {},
            False,
        ),  # misses the slot
        (st(), GA("pushback", ("V1", "TUGN", "A1")), {}, False),  # no start-up approval
    ],
    "C10": [
        (st(offblock_deadline__V1=30000), GA("pushback", ("V1", "TUGN", "A1")), {}, True),
        (st(offblock_deadline__V1=30000, time=30001), GA("pushback", ("V1", "TUGN", "A1")), {}, False),
    ],
    "H-stands": [(st(("pending_stand", "V1")), None, {}, False), (st(), None, {}, True)],
    "H-crews": [(st(("pending_crew", "V1")), None, {}, False), (st(), None, {}, True)],
    "H-tsats": [(st(("pending_tsat", "V1")), None, {}, False), (st(), None, {}, True)],
    "H-turns": [(st(("pending_turn", "V1")), None, {}, False), (st(), None, {}, True)],
    "H-clear": [
        (st(("unit_attached", "TUGW", "V1"), ("unit_attached", "BLD", "V2")), GA("clear_stand", ("V1",)), {}, True),
        (st(("unit_attached", "TUGW", "V1"), ("unit_attached", "BLD", "V1")), GA("clear_stand", ("V1",)), {}, False),
    ],
}


@pytest.mark.parametrize(
    ("rule_id", "case"), [(r, c) for r, cs in CASES.items() for c in cs], ids=lambda x: x if isinstance(x, str) else ""
)
def test_rule(rule_id: str, case: tuple[State, GA | None, dict[str, Any], bool]) -> None:
    state, subject, conditions, expect_ok = case
    result = RULES[rule_id](state, subject, ctx(**conditions))
    assert result.ok is expect_ok, result.message
    assert result.rule_id == rule_id
    assert bool(result.message) is not expect_ok


def test_every_rule_has_a_pass_and_a_fail_case() -> None:
    for rule in RULES:
        outcomes = {ok for *_, ok in CASES.get(rule.id, [])}
        assert outcomes == {True, False}, f"{rule.id} needs a passing and a failing test"


def test_rules_C1_to_C10_are_registered_with_their_checks() -> None:
    spec = [r for r in RULES.ids() if r.startswith("C")]
    assert spec == [f"C{i}" for i in range(1, 11)]
    assert {r.id for r in RULES.shield_rules()} == {"C1", "C2", "C7", "C8"}  # C11, C13, C14, C17 come in M7
    # C8 depends on the alert in force when the step runs: the schedule enforces it (M4)
    assert {r.id for r in RULES if r.temporal} == {"C8", "C9", "C10"}
