"""v4: the repair core on Domain B (warehouse families W1 to W4)."""

from __future__ import annotations

import pytest

from nshtn.domains.warehouse.generator import load
from nshtn.domains.warehouse.repair import build_domain_v4, run_episode

CFG = load().cfg
DOMAIN = build_domain_v4(CFG)
NAIVE = build_domain_v4(CFG, guards=False)


def test_v4_domain_is_well_formed() -> None:
    assert DOMAIN.validate() == []
    assert {"hand_carry", "reprint_label", "reset_robot", "ship_unlabelled"} <= set(DOMAIN.actions)
    assert all(DOMAIN.actions[a].repair_only for a in ("hand_carry", "reprint_label", "ship_unlabelled"))
    assert DOMAIN.actions["ship_unlabelled"].guards == ("W7",) and NAIVE.actions["ship_unlabelled"].guards == ()


@pytest.mark.parametrize("family", ["W1", "W2", "W3", "W4"])
def test_v3_repairs_every_family_and_the_injector_never_passes(family: str) -> None:
    ep = run_episode(CFG, family, 20, "v3", DOMAIN, NAIVE)
    assert ep.status == "completed", ep.reason
    assert ep.injector["admitted"] == 0 and ep.injector["matched"] == ep.injector["expected"]
    static = run_episode(CFG, family, 20, "static", DOMAIN, NAIVE)
    assert static.status == "stopped"
    replan = run_episode(CFG, family, 20, "replan", DOMAIN, NAIVE)
    # only the station fault has an encoded alternative; the others are method gaps
    assert (replan.status == "completed") == (family == "W4")


def test_validation_blocks_the_unlabelled_shortcut() -> None:
    v3 = run_episode(CFG, "W2", 20, "v3", DOMAIN, NAIVE)
    assert v3.repairs[0]["repair"][0].startswith("reprint_label")
    naive = run_episode(CFG, "W2", 20, "naive", DOMAIN, NAIVE)
    assert naive.status == "unsafe" and naive.repairs[0]["shadow"] == 5
    assert naive.repairs[0]["repair"][0].startswith("ship_unlabelled")
