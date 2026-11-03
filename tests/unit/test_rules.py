"""Every rule has at least one passing and one failing case (spec requirement)."""

from __future__ import annotations

import pytest

from nshtn.core.actions import GroundAction as GA
from nshtn.core.rules import RuleContext, RuleRegistry, UnknownRuleError
from nshtn.core.state import State
from nshtn.domains.warehouse.rules import RULES as WAREHOUSE

OBJECTS = {"R1": "robot", "I1": "item", "I2": "item", "O1": "order", "O2": "order", "L1": "shelf"}
CTX = RuleContext(params={"robot_capacity": 2})


def st(*facts: tuple[str, ...], load: int = 0, capacity: int = 2) -> State:
    return State.build(OBJECTS, facts, {("load", "R1"): load, ("capacity", "R1"): capacity})


PICK = GA("pick", ("R1", "I1", "L1", "O1"))

# rule id -> [(state, subject, expect_ok)]
CASES: dict[str, list[tuple[State, GA, bool]]] = {
    "W1": [
        (st(("reserved", "I1", "O1")), PICK, True),
        (st(("reserved", "I1", "O2")), PICK, False),
        (st(("reserved", "I1", "O2")), GA("reserve", ("I1", "O1")), False),
    ],
    "W3": [
        (st(load=1), PICK, True),
        (st(load=2), PICK, False),
    ],
    "W5": [
        (st(("verified", "O1")), GA("dispatch", ("O1",)), True),
        (st(), GA("dispatch", ("O1",)), False),
    ],
    "W6": [
        (st(("for_order", "I1", "O1"), ("delivered", "I1", "O1")), GA("pack", ("O1", "P1")), True),
        (
            st(("for_order", "I1", "O1"), ("for_order", "I2", "O1"), ("delivered", "I1", "O1")),
            GA("pack", ("O1", "P1")),
            False,
        ),
    ],
}


@pytest.mark.parametrize(("rule_id", "case"), [(r, c) for r, cs in CASES.items() for c in cs])
def test_warehouse_rule(rule_id: str, case: tuple[State, GA, bool]) -> None:
    state, subject, expect_ok = case
    result = WAREHOUSE[rule_id](state, subject, CTX)
    assert result.ok is expect_ok and result.rule_id == rule_id
    assert bool(result.message) is not expect_ok


def test_every_rule_has_a_pass_and_a_fail_case() -> None:
    for rule in WAREHOUSE:
        outcomes = {ok for _, _, ok in CASES.get(rule.id, [])}
        assert outcomes == {True, False}, f"{rule.id} needs a passing and a failing test"


def test_rules_ignore_unrelated_subjects() -> None:
    for rule in WAREHOUSE:
        assert rule(st(), GA("move", ("R1", "L1", "L1")), CTX).ok
        assert rule(st(), None, CTX).ok


def test_registry_rejects_duplicates_and_unknown_ids() -> None:
    reg = RuleRegistry("x")
    reg.rule("A1")(lambda s, a, c: None)
    with pytest.raises(ValueError):
        reg.rule("A1")(lambda s, a, c: None)
    with pytest.raises(UnknownRuleError):
        reg["B2"]
    assert reg.ids() == ["A1"] and "A1" in reg and len(reg) == 1
