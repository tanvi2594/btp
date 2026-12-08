"""T0 (nominal morning bank) on apron v0: planner only, zero LLM calls."""

from __future__ import annotations

from collections import defaultdict

import pytest

from nshtn.core.planner import PlanResult, plan
from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.generator import ApronInstance, generate, network
from nshtn.domains.apron.rules import mars_conflict
from nshtn.families import load_families
from nshtn.paths import domain_config_dir
from nshtn.seeding import Streams
from nshtn.sim.linear import execute_linear
from nshtn.trace import EpisodeTrace

CFG = load_apron().cfg
DOMAIN = build_domain(CFG)
PLANNER = CFG.environment.planner


def plan_t0(inst: ApronInstance) -> PlanResult:
    return plan(DOMAIN, inst.state(), network(), d_max=PLANNER.d_max, node_budget=PLANNER.node_budget)


def run_t0(seed: int) -> tuple[ApronInstance, PlanResult, EpisodeTrace, bool]:
    inst = generate(CFG, seed)
    trace = EpisodeTrace(episode_id=f"T0-{seed}", meta={"family": "T0", "seed": seed, "profile": CFG.profile})
    result = plan_t0(inst)
    assert result.ok and result.plan is not None, result.failure
    trace.emit("plan", inst.start_s, steps=len(result.plan), edges=len(result.plan.edges))
    executed = execute_linear(DOMAIN, inst.state(), result.plan, Streams(seed), trace)
    trace.emit("end", executed.final_state.time, ok=executed.ok, llm_calls=0)
    return inst, result, trace, executed.ok


def test_family_file() -> None:
    t0 = load_families(domain_config_dir("apron") / "v0" / "families")["T0"]
    assert t0.handled_by == "planner" and t0.analogue == ["L0", "W0"]


@pytest.mark.parametrize("seed", range(20))
def test_t0_every_departure_leaves_and_every_arrival_is_served(seed: int) -> None:
    inst, result, trace, ok = run_t0(seed)
    assert ok
    final = result.final_state
    assert final is not None
    departed = {a[1] for a in final.facts_of("departed")}
    assert departed == {v.id for v in inst.visits if v.outbound}
    for v in inst.visits:
        assert ("unloaded", v.id) in final.facts and ("deboarded", v.id) in final.facts
        if not v.outbound:  # arrivals that stay past the window remain on their stand
            assert any(a[1] == v.id for a in final.facts_of("ac_on_stand"))
    assert not final.facts_of("unit_attached"), "every unit is released"
    assert trace.events[-1].data["llm_calls"] == 0


@pytest.mark.parametrize("seed", range(10))
def test_t0_stand_plan_has_no_conflicts_and_units_are_the_suppliers(seed: int) -> None:
    inst, result, _, _ = run_t0(seed)
    final = result.final_state
    assert final is not None and result.plan is not None
    stand = {a[1]: a[2] for a in final.facts_of("assigned_stand")}
    window = {v.id: (v.sibt, v.sobt) for v in inst.visits}
    ids = sorted(stand)
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            if mars_conflict(CFG, stand[a], stand[b]):
                (s1, e1), (s2, e2) = window[a], window[b]
                assert e1 + CFG.rules.c7.stand_buffer_s <= s2 or e2 + CFG.rules.c7.stand_buffer_s <= s1, (a, b)
    handler = {v.id: v.handler for v in inst.visits}
    owner = {a[1]: a[2] for a in final.facts_of("owned_by")}
    for step in result.plan.steps:
        if step.action.name == "position_unit":
            unit, visit = step.action.args[0], step.action.args[1]
            fleet = final.objects[unit]
            expected = {
                "hydrant_dispenser": "FUEL",
                "bowser": "FUEL",
                "catering_highlift": "CAT",
                "apron_bus": "APT",
                "ambulift": "APT",
            }.get(fleet, handler[visit])
            assert owner[unit] == expected, (unit, visit)


def test_t0_turnaround_order_inside_the_plan() -> None:
    _, result, _, _ = run_t0(3)
    assert result.plan is not None
    first: dict[tuple[str, str], int] = {}
    for s in result.plan.steps:
        if s.action.args:
            first.setdefault((s.action.name, s.action.args[0]), s.index)
    by_visit: dict[str, dict[str, int]] = defaultdict(dict)
    for (name, visit), i in first.items():
        by_visit[visit][name] = i
    for steps in by_visit.values():
        if "pushback" in steps:
            for before in ("close_doors", "sign_loadsheet", "request_startup", "technical_release"):
                assert steps[before] < steps["pushback"]
            assert steps["issue_loadsheet"] < steps["sign_loadsheet"] < steps["close_doors"]


def test_same_seed_same_trace_hash() -> None:
    _, _, first, _ = run_t0(7)
    _, _, again, _ = run_t0(7)
    _, _, other, _ = run_t0(8)
    assert first.trace_hash() == again.trace_hash() != other.trace_hash()
