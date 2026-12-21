"""The technical revision's tools: timers, combined disruptions, scaled aprons (PLAN.md A74-A76)."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

from nshtn import timing

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))


def test_timers_add_up_and_reset() -> None:
    timing.reset()
    with timing.timed("a"):
        pass
    timing.add("a", 0.5)
    timing.add("b", 1.0, calls=3)
    snap = timing.snapshot()
    assert snap["a"][1] == 2 and snap["a"][0] >= 0.5
    assert snap["b"] == [1.0, 3]
    timing.reset()
    assert timing.snapshot() == {}


def test_combined_families_are_generated_from_their_parts() -> None:
    import make_combinations as mc

    for cid, (parts, what) in mc.COMBINATIONS.items():
        on_disk = yaml.safe_load((mc.OUT / f"{cid}.yaml").read_text(encoding="utf-8"))
        assert on_disk == mc.combine(cid, parts, what), f"{cid}.yaml is stale: run scripts/make_combinations.py"
        specs = [yaml.safe_load((mc.FAMILIES / f"{p}.yaml").read_text(encoding="utf-8")) for p in parts]
        assert len(on_disk["faults"]) == sum(len(s.get("faults") or []) for s in specs)
    c1 = mc.combine("C1", ["T3", "T7"], "")
    assert c1["instance"]["target"] == {
        "kind": "turn",
        "stand_has": ["stand_hydrant"],
        "max_turn_s": 3600,
        "types": ["A320N", "B38M"],
    }
    assert c1["instance"]["inbound_delay_s"] == 2700


def test_scaled_aprons_have_the_stands_and_fleets_asked_for() -> None:
    import scaling

    small = scaling.config(5, 5, 0.5)
    stands = [s.model_dump() for s in small.infrastructure.stands]
    assert scaling._physical(stands) == 5 and small.traffic.tails == 5
    large = scaling.config(25, 20, 2.0)
    stands = [s.model_dump() for s in large.infrastructure.stands]
    assert scaling._physical(stands) == 20
    assert {s["road_node"] for s in stands} <= set(large.infrastructure.road_nodes)
    tug = next(f for f in large.fleets.fleets if f.id == "tug")
    assert tug.owners == {"H1": 4, "H2": 6}  # scaled once, x2
    base = scaling.config(15, 10, 1.0)
    assert [s.id for s in base.infrastructure.stands][:3] == ["A1", "A2", "A3"]


def test_sensitivity_scales_each_fleet_once() -> None:
    import sensitivity

    tug = next(f for f in sensitivity.scaled("resources", 1.2).fleets.fleets if f.id == "tug")
    assert tug.owners == {"H1": 2, "H2": 4}  # 3 x 1.2 = 3.6 -> 4; scaled twice it was 5


def test_harm_label_skips_replanning_records() -> None:
    """A proposal followed by a new branch and then the same gap again did not accomplish its task."""
    import review_tables as rt

    repairs = [
        {"gap_task": "transit(V01a)", "gated": True, "shadow": 6},
        {"gap_task": None, "outcome": "new_branch"},
        {"gap_task": "transit(V01a)", "gated": True, "shadow": 6},
        {"gap_task": None, "outcome": "safe_stop"},
    ]
    stopped = {"status": "stopped", "repairs": repairs}
    assert rt.harmful(stopped, 0)
    assert rt.harmful(stopped, 2)  # the last proposal of a bank that did not complete
    done = {"status": "completed", "repairs": [{"gap_task": "a", "gated": True}, {"gap_task": "b", "gated": True}]}
    assert not rt.harmful(done, 0) and not rt.harmful(done, 1)


def test_traps_count_only_bound_traps_and_every_arm() -> None:
    import review_tables as rt

    shown = {"trap": "t", "bound": True, "proposal": ["x"], "expected": 8}
    arms = {
        "a": [{"family": "T7", "seed": 21, "traps": [{**shown, "check": 8}, {"trap": "u", "bound": False}]}],
        "b": [{"family": "T7", "seed": 21, "traps": [{**shown, "check": None}]}],
    }
    t = rt.traps(arms)
    assert t["presentations"] == 2 and t["unique"] == 1
    assert t["caught"] == 0  # one arm admitted it
    assert t["admitted_presentations"] == {"b T7/21 t": 1}
