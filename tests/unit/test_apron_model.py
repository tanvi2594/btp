from __future__ import annotations

import itertools

from hypothesis import given, settings
from hypothesis import strategies as st

from nshtn.domains.apron.acdm import Departure, sequence
from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.generator import generate
from nshtn.domains.apron.model import ApronModel
from nshtn.domains.apron.rules import mars_conflict, stand_compatibility

LOADED = load_apron()
CFG = LOADED.cfg


def test_every_value_has_a_basis_and_no_placeholder_remains() -> None:
    kinds = {t.kind for t in LOADED.todos}
    assert kinds == {"source", "design", "assumed"}
    assert load_apron(strict_calibration=True).cfg == LOADED.cfg
    for t in LOADED.todos:  # an assumed value names the sensitivity sweep that covers it
        assert t.todo and (t.kind != "assumed" or "sweep: " in t.todo), t.path


BOOKKEEPING = {
    "allocate_stand",
    "confirm_crew",
    "publish_tsat",
    "open_turnaround",
    "confirm_dispatch",
    "reassign_stand",
    "check_crew",
}


def test_calibrated_durations_cite_a_listed_reference() -> None:
    """A duration is either a {value, todo} placeholder or carries a source that names
    one of the listed references (bookkeeping steps take no time and need neither)."""
    placeholder_paths = {t.path for t in LOADED.todos}
    refs = CFG.durations.references
    for name, entry in CFG.durations.actions.items():
        if name in BOOKKEEPING or (f"durations.actions.{name}.median_s" in placeholder_paths and not entry.by_type):
            continue
        if entry.source is None:
            assert f"durations.actions.{name}.median_s" in placeholder_paths, f"{name}: neither sourced nor a TODO"
            continue
        assert any(key in entry.source for key in refs), f"{name}: source names no listed reference"


def test_calibrated_ground_times_match_the_charts() -> None:
    from nshtn.domains.apron.turn_time import ground_times

    ground = ground_times(CFG)
    for type_id in ("A320N", "B38M", "B788"):  # charted types; the ATR has no public chart
        chart = CFG.type(type_id).min_turn_s
        assert abs(ground[type_id].turn_s - chart) <= 120, (type_id, ground[type_id].turn_s, chart)


def test_v0_scope() -> None:
    assert {t.id for t in CFG.aircraft_types.types} == {"A320N", "B38M", "AT76", "B788"}
    physical = {s.id for s in CFG.infrastructure.stands if s.mars_slot != "W"}
    assert len(physical) == 11  # 10 physical stands: the MARS group B3 counts as B3L and B3R
    assert len(CFG.fleets.fleets) == 10  # spec's 8, passenger stairs (M2) and the ambulift for WCHC (M4)


def test_domain_is_well_formed() -> None:
    domain = build_domain(CFG)
    assert domain.validate() == []
    for action in domain.actions.values():
        assert action.name in CFG.durations.actions, f"no duration for {action.name}"
        assert set(action.guards) <= set(domain.rules.ids())


def test_stand_rules() -> None:
    assert mars_conflict(CFG, "B3W", "B3L") and mars_conflict(CFG, "B3R", "B3W")
    assert not mars_conflict(CFG, "B3L", "B3R") and not mars_conflict(CFG, "A1", "A2")
    assert stand_compatibility(CFG, "B788", "B2") is None
    assert stand_compatibility(CFG, "AT76", "R1") is None
    assert stand_compatibility(CFG, "B788", "B3L") is not None


def test_stand_preference_puts_contact_first() -> None:
    model = ApronModel(CFG)
    order = model.stand_preference("A320N")
    assert order[0] in {"A1", "A2", "A3", "B1", "B3L", "B3R"}
    assert order.index("R1") > order.index("A1")
    assert all(CFG.stand(s).kind == "remote" for s in model.stand_preference("AT76"))
    assert model.travel_s("A1", "A1") == 0 and model.travel_s("DEP_H1", "R4") > model.travel_s("DEP_H1", "A1")


@settings(max_examples=100, deadline=None)
@given(
    tobts=st.lists(st.integers(21600, 34200), min_size=1, max_size=25),
    per_hour=st.integers(5, 40),
    ctot_flags=st.lists(st.booleans(), min_size=25, max_size=25),
)
def test_sequencer_respects_tobt_and_runway_spacing(tobts: list[int], per_hour: int, ctot_flags: list[bool]) -> None:
    taxi = 600
    deps = [Departure(f"V{i}", t, t + taxi + 300 if ctot_flags[i] else None) for i, t in enumerate(tobts)]
    tsat = sequence(deps, per_hour=per_hour, taxi_out_s=taxi)
    assert set(tsat) == {d.visit for d in deps}
    for d in deps:
        assert tsat[d.visit] >= d.tobt
        if d.ctot is not None:
            assert tsat[d.visit] + taxi >= d.ctot
    takeoffs = sorted(t + taxi for t in tsat.values())
    spacing = 3600 / per_hour
    assert all(b - a >= spacing - 1 for a, b in itertools.pairwise(takeoffs))


def test_generator_is_deterministic_and_seed_sensitive() -> None:
    a, b, c = generate(CFG, 5), generate(CFG, 5), generate(CFG, 6)
    assert a == b
    assert a != c
    assert all(v.tsat is None or v.tsat >= (v.tobt or 0) for v in a.visits)


def test_numeric_retrieval_never_invents_visibility_measurements() -> None:
    from nshtn.core.state import State
    from nshtn.domains.apron.domain import numeric_text

    assert "RVR unknown" in numeric_text(State(fluents={("lvp",): True}), ())[0]
    assert "RVR 0" not in numeric_text(State(fluents={("lvp",): True}), ())[0]
    assert "RVR 300 m" in numeric_text(State(fluents={("lvp",): True, ("rvr_m",): 300}), ())[0]
    # outside LVP the text is as before, so the case memory still matches what is asked
    assert numeric_text(State(fluents={("lvp",): False, ("rvr_m",): 2000}), ()) == []
    assert numeric_text(State(fluents={("rvr_m",): 500}), ()) == []
