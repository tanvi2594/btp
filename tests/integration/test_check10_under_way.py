"""The false refusal found in the v3.3 test results (PLAN.md A68, A73), kept as a regression
case. In T5 on seed 26 the MEL item is found while V10a's loaders and tractor already stand
at the aircraft. The correct repair (the (M) procedure, the deferral, the release) was refused
by check 10, because replanning the rest of V10a found those units neither free nor released
("no method can refine load_bags"). Keeping work already under way, as full replanning does,
admits the repair and the bank completes. This case was found on a test seed: the fix is
evaluated on fresh seeds 40-59, and this test only pins the case."""

from __future__ import annotations

from typing import Any

import pytest

from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.simulation import run_episode
from nshtn.families import load_families
from nshtn.paths import domain_config_dir
from nshtn.repair.proposers.stub import StubProposer
from nshtn.repair.settings import load_repair_settings

CFG = load_apron().cfg
DOMAIN = build_domain(CFG)
T5 = load_families(domain_config_dir("apron") / "v0" / "families")["T5"]
MEL_REPAIR = [
    ("mel_maintenance", ["?task.0", "pack", "ENG1"]),
    ("defer_mel_item", ["?task.0", "pack", "ENG1"]),
    ("technical_release", ["?task.0", "ENG1"]),
]


def run(**overrides: Any) -> Any:
    proposer = StubProposer({"transit": [MEL_REPAIR] * 8})
    return run_episode(
        CFG,
        26,
        family=T5,
        domain=DOMAIN,
        proposer=proposer,
        settings=load_repair_settings(),
        repair_overrides=overrides,
    )


@pytest.mark.timeout(900)
def test_v33_refuses_the_correct_repair_at_check_10() -> None:
    ep = run()
    assert ep.result.status == "stopped"
    first = ep.result.repairs[0]
    assert first["gap_task"] == "transit(V10a)" and 10 in first["proposer_rejections"]


@pytest.mark.timeout(900)
def test_keeping_work_under_way_admits_it_and_the_bank_completes() -> None:
    ep = run(keep_under_way=True)
    res = ep.result
    assert res.status == "completed", res.reason
    first = res.repairs[0]
    assert first["gap_task"] == "transit(V10a)" and first["status"] == "admitted"
    assert ("mel_deferred", "V10a", "pack") in res.truth.facts and ("departed", "V10a") in res.truth.facts
    m = ep.metrics()
    assert m["departed"] == m["departures"]
