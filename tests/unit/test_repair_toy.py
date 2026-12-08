"""The repair machinery (validator, search, ladder, proposers, certificate) on the toy
road domain, where every outcome is known by construction.

Scenario: thing ``t`` must reach the shop to be painted and sealed; it sits at ``x``,
whose only road leads to ``y``, a tow point with no road on. No encoded method can
deliver it (method gap at ``deliver(t,shop)``); the admissible repair is
``go(t,x,y), winch(t,y,shop)``. Thing ``u`` is already sealed at the shop (protected).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import pytest

import toydomain as toy
from nshtn.core.actions import GroundAction as GA
from nshtn.core.domain import Domain
from nshtn.core.planner import FixedRepair, PlanResult, TaskNetwork, plan
from nshtn.core.state import State
from nshtn.core.tasks import TaskInstance
from nshtn.repair.ladder import Ladder, LadderConfig
from nshtn.repair.proposal import Proposal, Rejection
from nshtn.repair.proposers.fault_injector import EXPECTED_CHECK, FaultInjector
from nshtn.repair.proposers.search import ReferenceProposer
from nshtn.repair.proposers.stub import StubProposer
from nshtn.repair.search import SearchConfig, search_repairs
from nshtn.repair.validator import GapContext, Validator
from nshtn.retrieval.relevance import relevance_closure

FINISH = TaskInstance.of("finish", "t")
DELIVER = TaskInstance.of("deliver", "t", "shop")
GOOD = [GA("go", ("t", "x", "y")), GA("winch", ("t", "y", "shop"))]


def gap_state() -> State:
    s = toy.world({"t": "x", "u": "shop"}, [("x", "y")])
    return s.with_facts(add=[("tow_point", "y"), ("sealed", "u")])


@dataclass
class ToySite:
    domain: Domain = field(default_factory=toy.build_repair)
    state: State = field(default_factory=gap_state)
    reject_all_globally: bool = False

    def predicted_state(self) -> State:
        return self.state

    def refine(self, task: TaskInstance, *, use_learned: bool, temporal: bool) -> PlanResult:
        return plan(
            self.domain,
            self.state,
            TaskNetwork.sequence(task),
            d_max=10,
            use_learned=use_learned,
            temporal=temporal,
            skip_satisfied=True,
        )

    def global_check(self, task: TaskInstance, actions: Sequence[GA]) -> Rejection | None:
        if self.reject_all_globally:
            return Rejection(check_id=10, message="nothing works here")
        result = plan(
            self.domain,
            self.state,
            TaskNetwork.sequence(FINISH),
            d_max=10,
            fixed=[FixedRepair(task.id, tuple(actions))],
        )
        return None if result.ok else Rejection(check_id=10, message=result.failure.reason if result.failure else "")

    def gap_context(self, task: TaskInstance, candidates: frozenset[str], k_max: int) -> GapContext:
        return GapContext(
            domain=self.domain,
            task=task,
            state=self.state,
            candidates=candidates,
            k_max=k_max,
            temporal_check=lambda acts: (
                Rejection(check_id=8, message="waiting misses the deadline")
                if any(a.name == "wait" for a in acts)
                else None
            ),
            global_check=lambda acts: self.global_check(task, acts),
            parent_chain=(FINISH,) if task == DELIVER else (),
            extra={"focus": {"thing": frozenset({"t"})}},
        )

    def reschedule(self) -> bool:
        return False

    def parent(self, task: TaskInstance) -> TaskInstance | None:
        return FINISH if task == DELIVER else None


SITE = ToySite()
CTX = SITE.gap_context(DELIVER, frozenset(SITE.domain.actions), 4)
V = Validator()


def check_of(proposal: str | Proposal | dict) -> int | None:  # type: ignore[type-arg]
    verdict = V.validate(proposal, CTX)
    return verdict.rejection.check_id if verdict.rejection else None


def p(*actions: GA, task: str = DELIVER.id) -> Proposal:
    return Proposal.of(task, list(actions))


def test_the_planner_alone_cannot_deliver() -> None:
    result = SITE.refine(DELIVER, use_learned=True, temporal=True)
    assert not result.ok and result.failure is not None and result.failure.task is not None
    # the deepest failure is the recursive delivery from y (via the only road), not the top one
    assert result.failure.task.name == "deliver" and result.failure.at_step == 1


@pytest.mark.parametrize(
    ("proposal", "check"),
    [
        ("not json at all", 1),
        ('{"task_id": "deliver(t,shop)", "actions": []}', 1),
        (p(*(GOOD * 3)), 1),  # more than k = 4 actions
        (p(*GOOD, task=FINISH.id), 2),
        (p(GA("teleport", ("t", "shop"))), 3),
        (p(GA("winch", ("zz", "y", "shop"))), 4),  # no such object
        (p(GA("winch", ("shop", "y", "x"))), 4),  # a place where a thing is expected
        (p(GA("winch", ("t", "x", "shop"))), 5),  # x is not a tow point
        (p(GA("go", ("t", "x", "y"))), 6),  # executable but the thing is not at the shop
        (p(*GOOD, GA("unseal", ("u",))), 7),  # undoes u's seal
        (p(*GOOD, GA("wait", ("t",))), 8),
        (p(*GOOD, GA("dawdle", ("t",))), 10),  # sealing later misses its deadline
        (p(*GOOD), None),
    ],
)
def test_each_check_rejects_its_mistake(proposal: str | Proposal, check: int | None) -> None:
    assert check_of(proposal) == check


def test_rejection_is_structured() -> None:
    verdict = V.validate(p(GA("winch", ("t", "x", "shop"))), CTX)
    assert verdict.rejection is not None
    assert verdict.rejection.offending_action == 0 and "tow_point" in verdict.rejection.message
    assert verdict.passed == [1, 2, 3, 4]
    assert verdict.rejection.feedback().startswith("check 5 at action 1")


def test_closure_and_search_find_the_repair() -> None:
    goal = SITE.domain.task_goal(DELIVER)
    closure = relevance_closure(SITE.domain, SITE.state, goal, (), depth=3)
    assert {"go", "winch"} <= closure and "paint" not in closure
    found = search_repairs(SITE.domain, SITE.state, goal, closure, focus=CTX.extra["focus"])
    assert GOOD in found.solutions


def test_ladder_solves_the_gap_at_the_search_rung_without_a_proposer() -> None:
    out = Ladder(SITE, V, LadderConfig()).run(DELIVER)
    assert out.status == "admitted" and out.rung == "search" and out.level == 0
    assert out.proposal is not None and out.proposal.ground() == GOOD
    assert out.proposer_calls == 0 and out.certificates == []


def test_proposer_only_after_the_ladder_fails_and_learns_from_rejection() -> None:
    no_search = LadderConfig(search=SearchConfig(node_budget=0))
    stub = StubProposer(
        {"deliver": [[("unseal", ("u",))], [("go", ("?task.0", "x", "y")), ("winch", ("?task.0", "y", "shop"))]]}
    )
    out = Ladder(SITE, V, no_search, proposer=stub).run(DELIVER)
    assert out.status == "admitted" and out.rung == "proposer" and out.proposer_calls == 2
    cert = out.certificates[0]
    assert cert.ladder_exhausted and cert.task_id == DELIVER.id
    assert [r.rung for r in cert.rungs] == ["planner", "learned", "reschedule", "search"]
    assert any(m.method_id == "deliver.m_road" for m in cert.methods_tried)
    first, second = [v for v in out.verdicts if v.proposal and v.proposal.source == "stub"]
    assert not first.admitted and first.rejection is not None and first.rejection.check_id == 6
    assert second.admitted


def test_escalation_then_safe_stop() -> None:
    site = ToySite(reject_all_globally=True)
    out = Ladder(site, V, LadderConfig(), proposer=ReferenceProposer(SearchConfig())).run(DELIVER)
    assert out.status == "stopped"
    assert [c.task_id for c in out.certificates] == [DELIVER.id, FINISH.id]  # escalated to the parent
    assert all(c.ladder_exhausted for c in out.certificates)
    assert "stopping safely" in out.report and "level 1 finish(t)" in out.report


def test_fault_injector_mistakes_never_pass() -> None:
    injector = FaultInjector(
        undo_step=lambda ctx, acts: GA("unseal", ("u",)),
        harm_step=lambda ctx, acts: GA("dawdle", ("t",)),
        late_step=lambda ctx, acts: GA("wait", ("t",)),
    )
    built = 0
    for mistake, bad in injector.all_corruptions(p(*GOOD), CTX).items():
        if bad is None:
            continue
        built += 1
        verdict = V.validate(bad, CTX)
        assert not verdict.admitted, mistake
        if mistake in EXPECTED_CHECK:
            assert verdict.rejection is not None and verdict.rejection.check_id == EXPECTED_CHECK[mistake], mistake
    assert built == 10
