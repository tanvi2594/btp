"""Apron v0 under the SimPy engine: T0 completes with zero LLM calls, runs are
reproducible, a late inbound takes the timing-deviation path (CP-SAT reschedule, no
LLM), a scripted equipment failure stops the episode at the right moment, and hidden
values are revealed only by their events."""

from __future__ import annotations

import pytest

from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.simulation import ApronEpisode, ApronHidden, run_episode
from nshtn.families import FamilySpec
from nshtn.repair.monitor import Outcome

CFG = load_apron().cfg
DOMAIN = build_domain(CFG)
FAST_SEEDS = (3, 6)  # small banks keep the suite quick


def episode(seed: int, **kw) -> ApronEpisode:  # type: ignore[no-untyped-def]
    return run_episode(CFG, seed, domain=DOMAIN, **kw)


@pytest.mark.parametrize("seed", FAST_SEEDS)
def test_t0_completes_without_llm(seed: int) -> None:
    ep = episode(seed)
    res = ep.result
    assert res.status == "completed", res.reason
    assert res.llm_calls == 0 and ep.trace.events[-1].data["llm_calls"] == 0
    departed = {a[1] for a in res.truth.facts_of("departed")}
    assert departed == {v.id for v in ep.instance.visits if v.outbound}
    assert not any(e.kind == "action_failed" for e in ep.trace.events)
    # every start-up falls inside the window of the TSAT in force at that moment
    tsat = {v.id: v.tsat for v in ep.instance.visits if v.outbound}
    c9 = CFG.rules.c9
    for e in ep.trace.events:
        if e.kind == "publish" and e.data["key"][0] == "tsat":
            tsat[e.data["key"][1]] = e.data["value"]
        elif e.kind == "action" and e.data["action"].startswith("request_startup"):
            visit = e.data["action"].split("(")[1].split(",")[0]
            assert tsat[visit] - c9.tsat_before_s <= e.t <= tsat[visit] + c9.tsat_after_s, (visit, e.t, tsat[visit])


def test_same_seed_same_trace_hash() -> None:
    a, b = episode(3), episode(3)
    assert a.trace.trace_hash() == b.trace.trace_hash()
    assert episode(6).trace.trace_hash() != a.trace.trace_hash()


def test_late_inbound_is_rescheduled_not_repaired() -> None:
    def delay_first_arrival(hidden: ApronHidden) -> None:
        visit = min(hidden.inblock, key=lambda v: (hidden.inblock[v], v))
        hidden.inblock[visit] += 40 * 60  # T16-like: 40 minutes late

    ep = episode(3, adjust_hidden=delay_first_arrival)
    kinds = [e.kind for e in ep.trace.events]
    assert ep.result.status == "completed", ep.result.reason
    deviations = [e for e in ep.trace.events if e.kind == "monitor"]
    assert deviations and all(e.data["outcome"] == Outcome.TIMING_DEVIATION.value for e in deviations)
    landing = next(i for i, e in enumerate(ep.trace.events) if e.kind == "landing")
    assert "schedule" in kinds[landing:]
    assert ep.result.llm_calls == 0


def test_scripted_unit_failure_pauses_at_the_right_moment() -> None:
    family = FamilySpec(
        id="X-fuel",
        domain="apron",
        description="test: the first fuelling unit fails at 60% of the fuel flow",
        handled_by="llm",
        faults=[
            {"kind": "scripted", "action": "finish_fuelling", "args": ["?any", "?any"], "unit_arg": 1, "progress": 0.6}
        ],
    )
    ep = episode(3, family=family)
    res = ep.result
    stop = next(e for e in ep.trace.events if e.kind == "stop")
    assert stop.data["stop_kind"] == "unit_failed" and "failed during finish_fuelling" in stop.data["reason"]
    failure = next(e for e in ep.trace.events if e.kind == "unit_failed")
    unit = failure.data["unit"]
    assert ("unit_ok", unit) not in res.truth.facts and ("unit_ok", unit) not in res.belief.facts
    began = failure.data["started"]
    assert began < failure.t < began + 2 * CFG.durations.actions["finish_fuelling"].median_s
    # the monitor sends it to the fuel task (not to catering, which fuel in flow also blocks)
    repair = next(e for e in ep.trace.events if e.kind == "repair")
    assert repair.data["outcome"] in ("method_gap", "encoded_alternative")
    assert repair.data.get("gap_task", "fuel(").startswith("fuel(")
    assert res.llm_calls == 0


def test_hidden_values_are_revealed_by_their_events() -> None:
    ep = episode(6)
    reveals = {e.data["action"].split("(")[0]: e for e in ep.trace.events if e.kind == "action" and e.data["revealed"]}
    assert {"gate_close", "finish_fuelling"} <= reveals.keys()
    gate = next(e for e in ep.trace.events if e.kind == "action" and e.data["action"].startswith("gate_close"))
    visit = gate.data["action"].split("(")[1].split(")")[0]
    booked = next(v.pax for v in ep.instance.visits if v.id == visit)
    revealed = dict((tuple(k), v) for k, v in gate.data["revealed"])
    assert revealed[("pax_final", visit)] <= booked
    landings = [e for e in ep.trace.events if e.kind == "landing"]
    assert len(landings) == sum(v.inbound for v in ep.instance.visits)
