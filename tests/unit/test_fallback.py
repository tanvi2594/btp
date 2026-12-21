"""The v3.3 rungs after the ladder: joint repair, a late repair, full replanning, in that
order, and none when switched off."""

from __future__ import annotations

from collections import Counter
from types import SimpleNamespace
from typing import Any

import pytest

from nshtn.core.planner import PartialOrderPlan
from nshtn.core.tasks import TaskInstance
from nshtn.repair import controller as ctl
from nshtn.repair.proposal import Proposal, Rejection, Verdict
from nshtn.repair.splice import Splice, SpliceFailure

TASK = TaskInstance.of("fuel", "V1")
SPLICE = Splice(PartialOrderPlan((), frozenset()), {}, frozenset(), "new_first")


def refused(check: int, rule: str | None = None) -> Verdict:
    from nshtn.core.actions import GroundAction

    p = Proposal.of(TASK.id, [GroundAction("hand_load", ("V1",))], "search")
    return Verdict(admitted=False, proposal=p, rejection=Rejection(check_id=check, rule_id=rule, message="no"))


class Site:
    chain: tuple[TaskInstance, ...] = ()

    def __init__(self, joint: bool = False, replan: bool = False) -> None:
        self.asked: list[str] = []
        self._joint, self._replan = joint, replan

    def joint(self, task: TaskInstance, repairs: list[Any]) -> tuple[Splice, list[str]] | None:
        self.asked.append("joint")
        return (SPLICE, ["V1", "V2"]) if self._joint and repairs else None

    def splice_for(self, task: TaskInstance, actions: Any) -> Splice:
        self.asked.append("late")
        return SPLICE

    def replan_all(self) -> Splice | SpliceFailure:
        self.asked.append("replan")
        return SPLICE if self._replan else SpliceFailure("no plan", ())


def run(site: Site, verdicts: list[Verdict], monkeypatch: pytest.MonkeyPatch, **off: bool) -> dict[str, Any]:
    monkeypatch.setattr(ctl, "plan_churn", lambda *a: Counter(churn=3, remaining=9))
    cfg = SimpleNamespace(**({"joint": True, "late": True, "fallback_replan": True, "grounding": None} | off))
    records: list[dict[str, Any]] = []
    fake = SimpleNamespace(cfg=cfg, engine=None, repair_actions=set(), _record=lambda **k: records.append(k))
    record: dict[str, Any] = {"outcome": "method_gap"}
    out = ctl.RepairController._fallback(fake, site, TASK, SimpleNamespace(verdicts=verdicts), record)  # type: ignore[arg-type]
    return records[0] if out is not None else {}


def test_joint_repair_comes_first(monkeypatch: pytest.MonkeyPatch) -> None:
    site = Site(joint=True, replan=True)
    rec = run(site, [refused(10), refused(8, "C10")], monkeypatch)
    assert rec["rung"] == "joint" and rec["owners"] == ["V1", "V2"] and site.asked == ["joint"]


def test_a_repair_refused_only_for_the_deadline_is_taken_late(monkeypatch: pytest.MonkeyPatch) -> None:
    site = Site(replan=True)
    assert run(site, [refused(8, "C10")], monkeypatch)["rung"] == "late"
    assert "replan" not in site.asked


def test_a_repair_refused_by_a_safety_rule_is_never_taken(monkeypatch: pytest.MonkeyPatch) -> None:
    assert run(Site(), [refused(5, "C1"), refused(7, "C4"), refused(8, "C9")], monkeypatch) == {}


def test_full_replanning_is_the_last_rung(monkeypatch: pytest.MonkeyPatch) -> None:
    site = Site(replan=True)
    assert run(site, [refused(5, "C1")], monkeypatch)["rung"] == "replan"
    assert site.asked == ["joint", "replan"]


def test_the_rungs_can_be_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    site = Site(joint=True, replan=True)
    off = {"joint": False, "late": False, "fallback_replan": False}
    assert run(site, [refused(10), refused(8, "C10")], monkeypatch, **off) == {} and site.asked == []
