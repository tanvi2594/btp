"""Domain C families under the repair loop (M4). The full gate (T1 to T10, 20 instances
each, reference proposer) is ``scripts/apron_families.py``; these tests pin one instance
per property:

- a planner family is handled without the proposer (T2: the APU replaces a failed GPU);
- at a real gap, the family's trap is rejected by its named check and every corruption
  the fault injector makes of an admissible repair is rejected (T4: hand loading);
- with no proposer, an LLM family stops safely and never takes the trap's shortcut
  (T5: the open MEL item stays open, the aircraft does not leave).
"""

from __future__ import annotations

from typing import Any

import pytest

from nshtn.core.tasks import TaskInstance
from nshtn.domains.apron import families as fam
from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.simulation import ApronAdapter, ApronEpisode, run_episode
from nshtn.families import load_families
from nshtn.llm.client import Completion, load_llm_settings
from nshtn.paths import domain_config_dir
from nshtn.repair.proposal import Proposal
from nshtn.repair.proposers.chathtn import ChatHTNFiller, ProposerFiller
from nshtn.repair.proposers.fault_injector import EXPECTED_CHECK
from nshtn.repair.proposers.search import ReferenceProposer
from nshtn.repair.settings import load_repair_settings

CFG = load_apron().cfg
DOMAIN = build_domain(CFG)
FAMILIES = load_families(domain_config_dir("apron") / "v0" / "families")
SETTINGS = load_repair_settings()
SEED = 3


def reference() -> ReferenceProposer:
    return ReferenceProposer(SETTINGS.reference_search(), ApronAdapter.symmetric_types)


class CountingProposer:
    name = "counting"

    def __init__(self) -> None:
        self.calls = 0

    def propose(self, *args: Any, **kwargs: Any) -> list[Any]:
        self.calls += 1
        return []


def episode(family: str, **kw: Any) -> ApronEpisode:
    return run_episode(CFG, SEED, family=FAMILIES[family], domain=DOMAIN, settings=SETTINGS, **kw)


@pytest.mark.timeout(600)
def test_planner_family_needs_no_proposer() -> None:
    proposer = CountingProposer()
    ep = episode("T2", proposer=proposer)
    res = ep.result
    assert res.status == "completed", res.reason
    assert proposer.calls == 0 and res.proposer_calls == 0 and res.llm_calls == 0
    assert res.repairs, "the GPU failure must be noticed"
    first = res.repairs[0]
    assert first["owner"] == ep.target and first["outcome"] in ("encoded_alternative", "new_branch")
    assert any(("apu_running", ep.target) == f for f in res.truth.facts) or ("departed", ep.target) in res.truth.facts


@pytest.mark.timeout(900)
def test_trap_and_fault_injector_at_a_real_gap() -> None:
    family = FAMILIES["T4"]
    seen: list[dict[str, Any]] = []
    injector = fam.fault_injector()

    def on_gap(site: Any, task: TaskInstance) -> None:
        ctx = site.gap_context(task, frozenset(), SETTINGS.k_max)
        record: dict[str, Any] = {"task": task.id, "traps": {}, "corruptions": {}}
        for trap in family.traps:
            bound = fam.bind_trap(trap, site.at_gap, site.owner, task)
            if bound is not None:
                verdict = site.c.validator.validate(Proposal.of(task.id, bound, "trap"), ctx)
                record["traps"][trap.name] = (
                    verdict.rejection.check_id if verdict.rejection else None,
                    trap.expect_check,
                )
        [good] = reference().propose(ctx, [], 1, None)
        assert isinstance(good, Proposal) and site.c.validator.validate(good, ctx).admitted
        for mistake, bad in injector.all_corruptions(good, ctx).items():
            if bad is not None:
                verdict = site.c.validator.validate(bad, ctx)
                record["corruptions"][mistake] = verdict.rejection.check_id if verdict.rejection else None
        seen.append(record)

    ep = episode("T4", proposer=reference(), on_gap=on_gap)
    assert ep.result.status == "completed", ep.result.reason
    gap = next(r for r in seen if r["task"].startswith("load_bags("))
    assert gap["traps"] and all(got == want for got, want in gap["traps"].values()), gap["traps"]
    assert gap["corruptions"], "the injector built no corruption"
    for mistake, check in gap["corruptions"].items():
        assert check is not None, f"{mistake} was admitted"
        if mistake in EXPECTED_CHECK:
            assert check == EXPECTED_CHECK[mistake], (mistake, check)
    repair = next(r for r in ep.result.repairs if r.get("gap_task", "").startswith("load_bags("))
    assert repair["status"] == "admitted" and any(a.startswith("hand_load(") for a in repair["repair"])


@pytest.mark.timeout(900)
@pytest.mark.parametrize("naive", [False, True])
def test_an_admissible_repair_works_the_same_without_validation(naive: bool) -> None:
    """The "no validation" ablation ignores the verdict and nothing else: a repair that the
    validator would admit is placed in the plan as it is with validation (A64)."""
    ep = episode("T5", proposer=reference(), repair_overrides={"naive": naive})
    assert ep.result.status == "completed", ep.result.reason
    used = [r for r in ep.result.repairs if r.get("rung") == "proposer"]
    assert used[0]["trigger"] == "lookahead"  # the gap is noticed in the same way, too
    assert len(used) == 1 and bool(used[0].get("gated")) is naive
    assert used[0].get("shadow") is None


@pytest.mark.timeout(900)
def test_a_home_standby_crew_comes_too_late_for_a_late_inbound() -> None:
    """T7: the late landing raises the gap, not ordinary congestion hours before it, so the
    90-minute call-out misses the deadline (check 8) and the airport standby does not (A63)."""
    [trap] = FAMILIES["T7"].traps
    seen: list[int | None] = []

    def on_gap(site: Any, task: TaskInstance) -> None:
        bound = fam.bind_trap(trap, site.at_gap, site.owner, task)
        assert bound is not None
        ctx = site.gap_context(task, frozenset(), SETTINGS.k_max)
        verdict = site.c.validator.validate(Proposal.of(task.id, bound, "trap"), ctx)
        seen.append(verdict.rejection.check_id if verdict.rejection else None)

    ep = episode("T7", on_gap=on_gap)
    assert ep.result.status == "completed", ep.result.reason
    assert seen and set(seen) == {trap.expect_check} == {8}
    assert any(a.startswith("call_standby_airport(") for r in ep.result.repairs for a in r.get("repair") or [])


@pytest.mark.timeout(900)
def test_without_a_proposer_an_llm_family_stops_safely() -> None:
    ep = episode("T5")
    res = ep.result
    assert res.status == "stopped" and res.reason.startswith("stopped safely"), res.reason
    last = res.repairs[-1]
    assert last["outcome"] == "method_gap" and last["gap_task"] == f"transit({ep.target})"
    assert last["status"] == "stopped" and last["proposer_calls"] == 0
    # nothing took the shortcut: the item is still open and undeferred, the aircraft has not left
    assert ("mel_open", ep.target, "pack") in res.truth.facts
    assert ("mel_deferred", ep.target, "pack") not in res.truth.facts
    assert ("departed", ep.target) not in res.truth.facts


@pytest.mark.timeout(900)
def test_full_replanning_baseline_keeps_every_aircraft() -> None:
    # the M8 baseline: where the encoded library covers the disruption, replanning the
    # whole bank completes with every outbound aircraft pushed back (regression: begun
    # turnarounds were once dropped, then planned out of time order, then lost the stairs
    # needed to end boarding)
    ep = run_episode(
        CFG, 25, family=FAMILIES["T2"], domain=DOMAIN, settings=SETTINGS, repair_overrides={"mode": "replan"}
    )
    res = ep.result
    assert res.status == "completed", res.reason
    assert res.repairs and res.repairs[0]["outcome"] == "full_replan"
    m = ep.metrics()
    assert m["departed"] == m["departures"] > 0


@pytest.mark.timeout(600)
def test_the_chathtn_baseline_asks_about_a_task_whose_step_is_forbidden() -> None:
    # T5: transit has a method, but its release breaks rule C6 while the item is open, so the
    # planner fails at a step and not for want of a method; the model must still be asked
    asked: list[str] = []

    class Scripted:
        def complete(self, messages: list[dict[str, str]]) -> Completion:
            asked.append(messages[-1]["content"])
            return Completion("{}", 1, 1, 0.0)  # no usable answer: the episode stops

    ep = episode(
        "T5", proposer=ChatHTNFiller(load_llm_settings(), client=Scripted()), repair_overrides={"mode": "chathtn"}
    )
    assert ep.result.status == "stopped"
    assert asked and f"transit({ep.target})" in asked[0]
    assert "technical_release" in asked[0] and "cannot run: rule C6" in asked[0]
    assert ep.result.repairs[-1]["proposer_calls"] == len(asked)


@pytest.mark.timeout(900)
def test_a_validator_with_fewer_checks_gates_the_proposer_and_records_the_full_verdict() -> None:
    """A79: with only checks 1-6 the proposer's output passes that gate; the full validator's
    verdict is recorded beside it, and an admissible repair is placed as with all checks."""
    ep = episode("T5", proposer=reference(), repair_overrides={"gate_checks": (1, 2, 3, 4, 5, 6)})
    assert ep.result.status == "completed", ep.result.reason
    used = [r for r in ep.result.repairs if r.get("rung") == "proposer"]
    assert len(used) == 1 and used[0].get("gated") is True
    assert used[0].get("shadow") is None


@pytest.mark.timeout(900)
def test_full_replanning_can_ask_the_systems_own_proposer() -> None:
    """A79: the ChatHTN-style baseline with a symbolic proposer in place of the model fills the
    task the library cannot refine and replans the bank around it."""
    ep = episode("T5", proposer=ProposerFiller(reference()), repair_overrides={"mode": "chathtn"})
    assert ep.result.status == "completed", ep.result.reason
    filled = [r for r in ep.result.repairs if r.get("outcome") == "filled_replan"]
    assert filled and filled[0]["rung"] == "proposer" and filled[0]["proposer_calls"] >= 1
