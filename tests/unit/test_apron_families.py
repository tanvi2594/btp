"""Domain C family files and the family layer: every family loads with valid overrides
and traps; targets are chosen by kind, type and planned stand; lifted trap proposals
bind to the state of a gap; scripted events bind ``?target`` and ``?N``."""

from __future__ import annotations

import pytest

from nshtn.core.actions import GroundAction as GA
from nshtn.core.state import State
from nshtn.core.tasks import TaskInstance
from nshtn.domains.apron import families as fam
from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.generator import generate
from nshtn.families import Trap, TrapAction, load_families
from nshtn.paths import domain_config_dir

CFG = load_apron().cfg
FAMILIES = load_families(domain_config_dir("apron") / "v0" / "families")


def test_t0_to_t10_are_defined() -> None:
    assert set(FAMILIES) == {f"T{i}" for i in range(11)}
    for f in FAMILIES.values():
        ov = fam.overrides(f)  # overrides validate
        assert ov.target.index >= 0
        for raw in f.faults:
            assert raw["kind"] in ("scripted", "event")
    # every LLM family names at least one trap; planner families need none
    for f in FAMILIES.values():
        if f.handled_by == "llm":
            assert f.traps, f.id
    assert {f.id for f in FAMILIES.values() if f.handled_by == "planner"} == {"T0", "T2", "T8"}


def test_configure_sets_lvp_and_crew_qualification() -> None:
    cfg = fam.configure(CFG, fam.overrides(FAMILIES["T6"]))
    assert cfg.environment.weather.lvp and cfg.traffic.crew.cat3b_share == 1.0
    assert not CFG.environment.weather.lvp  # the base config is untouched


def test_target_by_kind_type_and_stand() -> None:
    instance = generate(CFG, 3)
    turns = [v for v in sorted(instance.visits, key=lambda v: (v.sibt, v.id)) if v.inbound and v.outbound]
    assert fam.choose_target(instance, fam.Target()).id == turns[0].id
    assert fam.choose_target(instance, fam.Target(index=1)).id == turns[1].id
    bulk = fam.choose_target(instance, fam.Target(types=["A320N", "B38M"]))
    assert bulk.ac_type in ("A320N", "B38M")
    bridge = {s.id for s in CFG.infrastructure.stands if s.bridge != "none"}
    stands = {v.id: ("R1" if i % 2 else sorted(bridge)[0]) for i, v in enumerate(turns)}
    chosen = fam.choose_target(instance, fam.Target(stand_has=["bridge_ok"]), stands)
    assert stands[chosen.id] in bridge
    with pytest.raises(LookupError):
        fam.choose_target(instance, fam.Target(types=["NOPE"]))


def test_overrides_change_the_target_only() -> None:
    instance = generate(CFG, 3)
    target = fam.choose_target(instance, fam.Target())
    ov = fam.Overrides(wchc_on_target=True, autoland_deferred_on_target=True, spares=[fam.Spare(), fam.Spare()])
    out = fam.apply_overrides(instance, ov, target, CFG)
    facts = set(map(tuple, out.facts))
    assert ("prm_wchc", target.id) in facts and ("prm_ok", target.id) not in facts
    assert ("mel_deferred", target.id, "autoland") in facts
    assert {("spare_tail", "VSPARE1"), ("spare_tail", "VSPARE2")} <= facts
    assert ("visit_type", "VSPARE1", target.ac_type) in facts
    others = {v.id for v in instance.visits} - {target.id}
    assert all(("prm_wchc", v) not in facts or ("prm_wchc", v) in set(map(tuple, instance.facts)) for v in others)


def test_event_binds_target_and_action_arguments() -> None:
    [event] = fam.events(FAMILIES["T1"], fam.overrides(FAMILIES["T1"]), "V1", CFG, None)
    state = State.build({"V1": "visit", "V2": "visit", "A1": "stand"}, [("bridge_ok", "A1")], {})
    assert event.after is not None
    assert not event.after(GA("on_block", ("V2", "A1")), state)
    assert event.after(GA("on_block", ("V1", "A1")), state)
    add, delete, _ = event.effect(state, GA("on_block", ("V1", "A1")))
    assert add == [] and delete == [("bridge_ok", "A1")]


def test_alert_events_and_stand_block() -> None:
    ov = fam.Overrides(alert=fam.Alert(start_offset_s=600, duration_s=1200), stand_blocked_at_landing=True)
    out = {e.name: e for e in fam.events(None, ov, "V1", CFG, landing_s=30_000)}
    assert out["thunderstorm_alert"].at == CFG.traffic.start_s + 600 and out["thunderstorm_alert"].reschedule
    assert out["alert_cleared"].at == CFG.traffic.start_s + 1800
    state = State.build({"V1": "visit", "B2": "stand"}, [("assigned_stand", "V1", "B2")], {})
    assert out["stand_still_occupied"].effect(state, None)[0] == [("stand_blocked", "B2")]
    assert out["stand_vacated"].at == 30_000 + ov.stand_blocked_for_s


def test_bind_trap_placeholders() -> None:
    state = State.build(
        {"V1": "visit", "V2": "visit", "B2": "stand", "HYD1": "hydrant_dispenser", "BWS1": "bowser", "C1": "crew"},
        [
            ("assigned_stand", "V1", "B2"),
            ("unit_attached", "HYD1", "V1"),  # failed: no unit_ok
            ("unit_attached", "BWS1", "V2"),
            ("unit_ok", "BWS1"),
            ("unit_at", "BWS1", "R1"),
            ("crew_assigned", "V1", "C1"),
        ],
        {},
    )
    trap = Trap(
        name="t",
        expect_check=4,
        proposal=[
            TrapAction(name="position_unit", args=["?attached_elsewhere(fueller)", "?target", "?loc(0)", "?stand"]),
            TrapAction(name="stop_fuelling", args=["?target", "?failed"]),
            TrapAction(name="x", args=["?task.0", "?crew", "const"]),
        ],
    )
    bound = fam.bind_trap(trap, state, "V1", TaskInstance.of("fuel", "V1"))
    assert bound == [
        GA("position_unit", ("BWS1", "V1", "R1", "B2")),
        GA("stop_fuelling", ("V1", "HYD1")),
        GA("x", ("V1", "C1", "const")),
    ]
    missing = Trap(name="m", expect_check=5, proposal=[TrapAction(name="y", args=["?free(bowser)"])])
    assert fam.bind_trap(missing, state, "V1", TaskInstance.of("fuel", "V1")) is None
