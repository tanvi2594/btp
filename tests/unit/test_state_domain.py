from __future__ import annotations

import pytest

import toydomain as toy
from nshtn.core.actions import ActionSchema, NumEffect
from nshtn.core.actions import GroundAction as GA
from nshtn.core.domain import Domain, DomainError
from nshtn.core.methods import Method
from nshtn.core.methods import SubtaskTemplate as S
from nshtn.core.rules import RuleRegistry
from nshtn.core.state import Predicate, State, TypeDef, neg, pos
from nshtn.core.tasks import TaskSchema


def test_apply_is_delete_then_add_and_immutable() -> None:
    schema = ActionSchema(
        "flip",
        (("?x", "thing"),),
        add=(("on", "?x"),),
        delete=(("on", "?x"), ("off", "?x")),
        num_effects=(NumEffect(("count", "?x"), "inc", 2), NumEffect(("mode", "?x"), "set", "?x")),
        ledger_add=(("signed", "?x"),),
    )
    s = State.build({"a": "thing"}, [("off", "a")], {("count", "a"): 1})
    after = s.apply(schema.ground(("a",)))
    assert after.facts == {("on", "a")}
    assert after.fluent("count", "a") == 3 and after.fluent("mode", "a") == "a"
    assert ("signed", "a") in after.ledger
    assert s.facts == {("off", "a")} and s.digest() != after.digest()
    assert schema.ground(("a",)).effective_delete == {("off", "a")}


def test_holds_and_digest_are_order_independent() -> None:
    s1 = State.build({"a": "t"}, [("p", "a"), ("q", "a")])
    s2 = State.build({"a": "t"}, [("q", "a"), ("p", "a")])
    assert s1.digest() == s2.digest()
    assert s1.holds(pos("p", "a")) and s1.holds(neg("r", "a")) and not s1.holds(neg("p", "a"))


def test_type_checks_on_arguments() -> None:
    d = toy.build()
    assert d.validate() == []
    s = toy.world({"t": "a"}, [("a", "shop")])
    assert d.check_args(s, "go", ("t", "a", "shop")) is None
    assert "has type place" in (d.check_args(s, "go", ("a", "a", "shop")) or "")
    assert "not a known object" in (d.check_args(s, "go", ("zz", "a", "shop")) or "")
    assert "expects 3" in (d.check_args(s, "go", ("t",)) or "")
    assert "unknown" in (d.check_args(s, "fly", ()) or "")


def test_applicable_reports_literal_or_rule() -> None:
    d = toy.build()
    s = toy.world({"t": "a"}, [("a", "shop")], ink=0)
    app = d.applicable(s, GA("go", ("t", "b", "shop")))
    assert not app.ok and app.failed_literal == pos("at", "t", "b")
    sealed = s.with_facts(add=[("sealed", "t")])
    app = d.applicable(sealed, GA("stamp", ("t",)))
    assert not app.ok and app.failed_rule is not None and app.failed_rule.rule_id == "G1"
    assert d.applicable(sealed.with_fluents({("ink",): 3}), GA("stamp", ("t",))).ok


def test_validate_catches_malformed_domains() -> None:
    bad = Domain(
        "bad",
        [TypeDef("thing")],
        [Predicate("p", ("thing",))],
        [
            ActionSchema("a1", (("?x", "thing"),), pre=(pos("q", "?x"),)),  # unknown predicate
            ActionSchema("a2", (("?x", "thing"),), add=(("p", "?x", "?x"),)),  # wrong arity
            ActionSchema("a3", (("?x", "thing"),), add=(("p", "?y"),), guards=("NOPE",)),  # unbound, guard
        ],
        [TaskSchema("t", (("?x", "thing"),))],
        [
            Method(
                "m1", "t", (("?x", "thing"),), subtasks=(S("a1", ("?x",)), S("a1", ("?x",))), order=((0, 1), (1, 0))
            ),
            Method("m2", "t", (("?x", "widget"),), subtasks=(S("zap", ()),)),
        ],
        RuleRegistry("bad"),
    )
    text = "\n".join(bad.validate())
    expected = [
        "unknown predicate 'q'",
        "expects 1",
        "unbound variable ?y",
        "unknown guard NOPE",
        "cycle",
        "unknown type 'widget'",
        "unknown subtask 'zap'",
    ]
    for fragment in expected:
        assert fragment in text, fragment


def test_learned_methods_must_be_learned_and_valid() -> None:
    d = toy.build().fork()
    with pytest.raises(DomainError):
        d.add_learned_method(Method("x", "deliver", (("?t", "thing"), ("?p", "place"))))
    with pytest.raises(DomainError):
        d.add_learned_method(Method("y", "nosuch", (), source="learned"))


def test_action_task_name_clash_rejected() -> None:
    with pytest.raises(DomainError):
        Domain("x", [TypeDef("t")], [], [ActionSchema("same", ())], [TaskSchema("same", ())], [], RuleRegistry("x"))
