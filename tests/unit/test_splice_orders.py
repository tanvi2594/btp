"""Where replanned steps go in the remaining plan: before it, after it or in between, and the
end of the loop that widens a repair to other aircraft."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from nshtn.core.actions import ActionSchema, GroundAction
from nshtn.core.domain import Domain
from nshtn.core.planner import PartialOrderPlan, PlanStep
from nshtn.core.rules import RuleRegistry
from nshtn.core.state import Predicate, State, TypeDef, neg, pos
from nshtn.core.tasks import TaskInstance
from nshtn.repair import controller
from nshtn.repair.proposal import Rejection
from nshtn.repair.splice import Splice, SpliceFailure, splice


def stand_domain() -> Domain:
    """One stand: ``arrive`` needs it free, ``leave`` frees it."""
    v = (("?v", "visit"),)
    arrive = ActionSchema("arrive", v, pre=(pos("free"),), add=(("on", "?v"),), delete=(("free",),))
    leave = ActionSchema("leave", v, pre=(pos("on", "?v"),), add=(("free",), ("gone", "?v")), delete=(("on", "?v"),))
    wash = ActionSchema("wash", v, pre=(pos("on", "?v"), neg("dirty_tools")), add=(("clean", "?v"),))
    plain = [Predicate(n, ()) for n in ("free", "dirty_tools")]
    of_visit = [Predicate(n, ("visit",)) for n in ("on", "gone", "clean")]
    return Domain(
        "stand", [TypeDef("visit")], [*plain, *of_visit], [arrive, leave, wash], [], [], RuleRegistry("stand")
    )


def steps(*names: tuple[str, str]) -> PartialOrderPlan:
    """A plan whose steps follow one another per aircraft."""
    out: list[PlanStep] = []
    for i, (name, v) in enumerate(names):
        before = [s.index for s in out if s.action.args == (v,)]
        out.append(PlanStep(i, GroundAction(name, (v,)), (), frozenset(before[-1:])))
    return PartialOrderPlan(tuple(out), frozenset())


DOMAIN = stand_domain()
START = State.build({v: "visit" for v in "ABC"}, [("on", "A")], {})
OLD = steps(("leave", "A"), ("arrive", "B"), ("leave", "B"), ("arrive", "C"))  # C stays on the stand


def run(new: PartialOrderPlan, drop: set[int], **kw: Any) -> Splice | SpliceFailure:
    actions = {s.index: s.action for s in OLD.steps}
    return splice(DOMAIN, OLD, actions, (), drop, new, START, dispatch_order=sorted(actions), **kw)


def names(result: Splice) -> list[str]:
    return [f"{s.action.name} {s.action.args[0]}" for s in result.plan.steps]


def test_a_repair_between_two_other_aircraft() -> None:
    # B is replanned: before the rest A still stands there, after it C already does
    got = run(steps(("arrive", "B"), ("wash", "B"), ("leave", "B")), {1, 2})
    assert isinstance(got, Splice) and got.order == "interleaved_new"
    assert names(got) == ["leave A", "arrive B", "wash B", "leave B", "arrive C"]
    assert got.new_steps == {1, 2, 3} and got.index_map == {0: 0, 3: 4}
    # B waits for A to leave, C for B: the scheduler gets these as causal edges
    assert {(0, 1), (3, 4)} <= got.plan.edges


def test_the_simple_orders_still_come_first() -> None:
    assert run(steps(("leave", "A")), {0}).order == "new_first"  # type: ignore[union-attr]
    last = run(steps(("arrive", "C"), ("wash", "C")), {3})
    assert isinstance(last, Splice) and last.order == "others_first"


def test_no_order_at_all_is_a_failure_that_names_both_reasons() -> None:
    got = run(steps(("wash", "B"), ("arrive", "B")), {1, 2})  # washed before it arrives
    assert isinstance(got, SpliceFailure)
    assert "new_first" in got.message and "others_first" in got.message and len(got.blocked) == 2


@pytest.mark.parametrize("skippable", [True, False])
def test_widening_a_repair_ends_when_a_tolerated_aircraft_only_waits(
    monkeypatch: pytest.MonkeyPatch, skippable: bool
) -> None:
    """V2 is broken whatever is done for V1, and its next step waits for a stand. The loop
    once asked for V2 to be tolerated for ever."""
    waiting = GroundAction("arrive", ("V2",))
    rounds = []

    def fake_splice(*args: Any, tolerate: Any, **kw: Any) -> Splice | SpliceFailure:
        rounds.append(1)
        assert len(rounds) < 10, "the loop does not end"
        if skippable and tolerate(waiting, None):
            return Splice(PartialOrderPlan((), frozenset()), {}, frozenset(), "new_first")
        return SpliceFailure("V2 waits", (waiting,))

    monkeypatch.setattr(controller, "splice", fake_splice)
    adapter = SimpleNamespace(
        owners_in=lambda actions, state: set(),
        owner_of=lambda action, state: action.args[0],
        waits=lambda action, state: True,
        routed=frozenset(),
        route=None,
    )
    engine = SimpleNamespace(plan=None, actions={}, started=set())
    site = SimpleNamespace(
        c=SimpleNamespace(engine=engine, adapter=adapter, cfg=SimpleNamespace(max_owners=6), owned_steps=lambda o: []),
        owner="V1",
        state=None,
        domain=None,
        drop=set(),
        planning_state=lambda owners, relaxed=False: ([], None),
        _plan_owners=lambda owners, start, fixed: SimpleNamespace(ok=True, plan=PartialOrderPlan((), frozenset())),
        _orderable=None,
        _broken_alone=lambda owner: True,
    )
    got = controller._Site._splice(site, TaskInstance.of("turnaround", "V1"), [])  # type: ignore[arg-type]
    if skippable:
        assert isinstance(got, Splice) and got.owners == ("V1",) and len(rounds) == 3
    else:
        assert isinstance(got, Rejection) and got.check_id == 10
