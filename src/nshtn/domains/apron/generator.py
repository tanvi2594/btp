"""Seeded instance generator for the apron domain.

One instance is one morning bank: tails with 1 to 3 movements in the window, each tail
visit a turnaround (inbound and/or outbound), the units of every fleet at their owners'
depots, a crew pairing per departure, and TSATs from the sequencer. Overnight tails start
parked on their stand. A visit that cannot get any stand under C7 is dropped together
with the rest of its tail's rotation, and recorded in ``dropped``.

A random bank may be one that no one could fly on time even if nothing went wrong, and such
a bank says nothing about recovery. A seed therefore names a sequence of draws, and the bank
used is the first feasible one (``feasibility.py``, recorded in ``banks.json``).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import numpy as np
from pydantic import BaseModel, Field

from nshtn.core.actions import GroundAction
from nshtn.core.planner import TaskNetwork
from nshtn.core.rules import RuleContext
from nshtn.core.state import Atom, FluentKey, FluentValue, State
from nshtn.core.tasks import TaskInstance
from nshtn.domains.apron.acdm import Departure, sequence
from nshtn.domains.apron.config import ApronConfig, Percentiles
from nshtn.domains.apron.model import UNIT_FLEETS, ApronModel, depot_id
from nshtn.domains.apron.rules import SPECIAL, c7_stand
from nshtn.paths import domain_config_dir
from nshtn.seeding import Streams

if TYPE_CHECKING:
    from nshtn.domains.apron.turn_time import GroundTimes

BANK = "BANK"
Z90 = 1.2815515655446004  # standard normal 90th percentile
MEL_ITEMS = ("autoland", "apu", "pack")
UNIT_PREFIX = {
    "tug": "TUG",
    "belt_loader": "BLD",
    "high_loader": "HLD",
    "baggage_tractor": "TRC",
    "hydrant_dispenser": "HYD",
    "bowser": "BWS",
    "catering_highlift": "CAT",
    "apron_bus": "BUS",
    "passenger_stairs": "STR",
    "ambulift": "AMB",
}


class VisitInfo(BaseModel):
    id: str
    tail: str
    airline: str
    ac_type: str
    handler: str
    overnight: bool
    inbound: bool
    outbound: bool
    sibt: int
    sobt: int
    tobt: int | None = None
    tsat: int | None = None
    ctot: int | None = None
    international: bool = False
    crew: str | None = None
    pax: int = 0
    bags: int = 0
    stand: str | None = None  # set for overnight visits (already parked)


class ApronInstance(BaseModel):
    seed: int
    profile: str
    objects: dict[str, str]
    facts: list[tuple[str, ...]]
    fluents: list[tuple[tuple[str, ...], Any]]
    visits: list[VisitInfo]
    dropped: list[str] = Field(default_factory=list)  # visits dropped for lack of a stand
    min_turn_s: dict[str, int] = Field(default_factory=dict)  # per type: max(config, critical path)

    def state(self) -> State:
        return State.build(self.objects, self.facts, dict(self.fluents), time=self.start_s)

    start_s: int = 0

    @property
    def arrivals(self) -> int:
        return sum(v.inbound for v in self.visits)

    @property
    def departures(self) -> int:
        return sum(v.outbound for v in self.visits)


def network() -> TaskNetwork:
    return TaskNetwork.sequence(TaskInstance.of("operate_bank", BANK))


def _uniform_int(rng: np.random.Generator, lo: int, hi: int) -> int:
    return int(rng.integers(lo, hi + 1)) if hi > lo else lo


def _choice(rng: np.random.Generator, weights: dict[Any, float]) -> Any:
    keys = list(weights)
    p = np.array([weights[k] for k in keys], dtype=float)
    return keys[int(rng.choice(len(keys), p=p / p.sum()))]


def _static(cfg: ApronConfig) -> tuple[dict[str, str], list[Atom], dict[FluentKey, FluentValue]]:
    objects: dict[str, str] = {BANK: "bank"}
    facts: list[Atom] = []
    fluents: dict[FluentKey, FluentValue] = {}
    for org in cfg.traffic.organisations:
        objects[org] = "org"
    for org in cfg.infrastructure.depots:
        objects[depot_id(org)] = "depot"
    for s in cfg.infrastructure.stands:
        objects[s.id] = "stand"
        facts.append(("stand_free", s.id))
        for flag, fact in (
            (s.bridge != "none", "bridge_ok"),
            (s.gpu, "gpu_ok"),
            (s.bridge != "none", "stand_bridge"),
            (s.hydrant, "stand_hydrant"),
            (s.gpu, "stand_gpu"),
            (s.pca, "stand_pca"),
        ):
            if flag:
                facts.append((fact, s.id))
    for t in cfg.aircraft_types.types:
        objects[t.id] = "actype"
        for flag, fact in (
            (t.own_airstair, "own_airstair"),
            (t.hotel_mode, "hotel_capable"),
            (t.apu, "has_apu"),
            (t.hold == "bulk", "hold_bulk"),
            (t.hold == "uld", "hold_uld"),
            (t.catering_trucks >= 2, "two_caterers"),
            (t.belt_loaders >= 2, "two_belt_loaders"),
        ):
            if flag:
                facts.append((fact, t.id))
    for item in MEL_ITEMS:
        objects[item] = "mel_item"
        if item in cfg.rules.c6.deferrable_items:
            facts.append(("mel_deferrable", item))
    for i in range(cfg.traffic.licensed_engineers):
        objects[f"ENG{i + 1}"] = "engineer"
        facts.append(("licensed", f"ENG{i + 1}"))
    for fleet in cfg.fleets.fleets:
        if fleet.id not in UNIT_FLEETS:
            raise ValueError(f"fleet {fleet.id} has no unit type in this profile")
        special_left = sum(fleet.special.values())
        for org, count in fleet.owners.items():
            for i in range(count):
                unit = f"{UNIT_PREFIX[fleet.id]}_{org}_{i + 1:02d}"
                objects[unit] = fleet.id
                facts += [
                    ("unit_ok", unit),
                    ("unit_free", unit),
                    ("owned_by", unit, org),
                    ("unit_at", unit, depot_id(org)),
                ]
                fluents[("unit_uses", unit)] = 0
                if special_left > 0:
                    facts.append((SPECIAL, unit))
                    special_left -= 1
    weather = cfg.environment.weather
    fluents |= {
        ("lvp",): weather.lvp,
        ("rvr_m",): weather.lvp_rvr_m if weather.lvp else weather.rvr_m,
        ("alert_level",): weather.alert_level,
        ("wind_kt",): weather.wind_kt,
    }
    return objects, facts, fluents


def _scheduled_turn(rng: np.random.Generator, pct: Percentiles, floor_s: int) -> int:
    """Scheduled ground time: lognormal through the 10th and 90th percentiles around the
    median (EUROCONTROL), never shorter than the minimum turn."""
    sigma = math.log(pct.p90 / pct.p10) / (2 * Z90)
    minutes = pct.p50 * math.exp(sigma * float(rng.standard_normal()))
    return max(floor_s, round(minutes * 60))


def _rotation(
    cfg: ApronConfig, rng: np.random.Generator, tail: str, ground: Mapping[str, GroundTimes]
) -> list[VisitInfo]:
    tr = cfg.traffic
    airline = _choice(rng, {a.id: a.share for a in tr.airlines})
    line = next(a for a in tr.airlines if a.id == airline)
    ac_type = _choice(rng, line.type_mix)
    min_turn = max(cfg.type(ac_type).min_turn_s, ground[ac_type].turn_s)
    first_dep_min = max(tr.first_departure_s.min, ground[ac_type].originate_s)
    n_moves = int(_choice(rng, {int(k): v for k, v in tr.movements_per_tail.items()}))
    overnight = bool(rng.random() < tr.overnight_share)

    events: list[tuple[str, int]] = []
    if overnight:
        events.append(
            ("dep", tr.start_s + _uniform_int(rng, first_dep_min, max(first_dep_min, tr.first_departure_s.max)))
        )
    else:
        events.append(("arr", tr.start_s + _uniform_int(rng, tr.first_arrival_s.min, tr.first_arrival_s.max)))
    while len(events) < n_moves:
        kind, t = events[-1]
        if kind == "dep":
            nxt = ("arr", t + _uniform_int(rng, tr.away_s.min, tr.away_s.max))
        else:
            nxt = ("dep", t + _scheduled_turn(rng, tr.scheduled_turnaround_min[cfg.type(ac_type).wake], min_turn))
        if nxt[1] > tr.end_s:
            break
        events.append(nxt)

    visits: list[VisitInfo] = []
    i = 0
    while i < len(events):
        kind, t = events[i]
        vid = f"V{tail[1:]}{chr(ord('a') + len(visits))}"
        base: dict[str, Any] = {
            "id": vid,
            "tail": tail,
            "airline": airline,
            "ac_type": ac_type,
            "handler": line.handler,
        }
        if kind == "dep":  # overnight first departure
            visits.append(
                VisitInfo(**base, overnight=True, inbound=False, outbound=True, sibt=tr.start_s - 3600, sobt=t)
            )
            i += 1
        elif i + 1 < len(events):  # arrival then departure
            visits.append(
                VisitInfo(**base, overnight=False, inbound=True, outbound=True, sibt=t, sobt=events[i + 1][1])
            )
            i += 2
        else:  # arrival that stays beyond the window
            visits.append(
                VisitInfo(**base, overnight=False, inbound=True, outbound=False, sibt=t, sobt=tr.end_s + 3600)
            )
            i += 1
    for v in visits:
        if v.outbound:
            v.international = bool(rng.random() < line.international_share)
        seats = cfg.type(ac_type).seats
        v.pax = round(seats * float(rng.uniform(tr.load_factor.min, tr.load_factor.max)))
        v.bags = round(v.pax * tr.bags_per_pax)
        if v.outbound:
            v.tobt = v.sobt
            if rng.random() < tr.ctot_share:
                v.ctot = v.sobt + tr.taxi_out_s + _uniform_int(rng, tr.ctot_offset_s.min, tr.ctot_offset_s.max)
    return visits


def _start(cfg: ApronConfig, v: VisitInfo) -> int:
    return cfg.traffic.start_s if v.overnight else v.sibt


def draw_table() -> dict[str, int]:
    """Which draw of each seed is the bank used (``scripts/feasible_banks.py``): the first
    one that can be flown when nothing goes wrong. Seeds not listed use draw 0."""
    if "draws" not in _DRAWS:
        path = domain_config_dir("apron") / "v0" / "banks.json"
        _DRAWS["draws"] = json.loads(path.read_text(encoding="utf-8"))["draws"] if path.exists() else {}
    return _DRAWS["draws"]


_DRAWS: dict[str, dict[str, int]] = {}


def generate(cfg: ApronConfig, seed: int, draw: int | None = None) -> ApronInstance:
    """The bank of a seed. A seed names a sequence of random draws; ``draw`` selects one
    (default: the first feasible draw on record)."""
    if draw is None:
        draw = draw_table().get(str(seed), 0)
    streams = Streams(seed) if draw == 0 else Streams(seed, f"draw{draw}")
    rng = streams.get("generator")
    prm_rng = streams.get("prm")
    tr = cfg.traffic
    objects, facts, fluents = _static(cfg)
    from nshtn.domains.apron.turn_time import ground_times  # imports the domain; lazy to avoid a cycle

    ground = ground_times(cfg)
    visits = [v for i in range(tr.tails) for v in _rotation(cfg, rng, f"T{i + 1:02d}", ground)]
    visits.sort(key=lambda v: (_start(cfg, v), v.id))

    # stand feasibility, greedily in start order with the planner's own preference and C7
    model = ApronModel(cfg)
    ctx = RuleContext(params={"config": cfg})
    probe = State.build(
        objects,
        [("visit_type", v.id, v.ac_type) for v in visits],
        {**{("sibt", v.id): v.sibt for v in visits}, **{("sobt", v.id): v.sobt for v in visits}},
    )
    kept: list[VisitInfo] = []
    dropped_tails: set[str] = set()
    dropped: list[str] = []
    for v in visits:
        if v.tail in dropped_tails:
            dropped.append(v.id)
            continue
        stand = next(
            (
                s
                for s in model.stand_preference(v.ac_type)
                if c7_stand(probe, GroundAction("allocate_stand", (v.id, s)), ctx).ok
            ),
            None,
        )
        if stand is None:
            dropped_tails.add(v.tail)
            dropped.append(v.id)
            continue
        probe = probe.with_facts(add=[("assigned_stand", v.id, stand)])
        if v.overnight:
            v.stand = stand
        kept.append(v)

    tsat = sequence(
        [Departure(v.id, v.tobt, v.ctot) for v in kept if v.outbound and v.tobt is not None],
        per_hour=(
            cfg.environment.acdm.runway_departures_per_hour_lvp
            if cfg.environment.weather.lvp
            else cfg.environment.acdm.runway_departures_per_hour
        ),
        taxi_out_s=tr.taxi_out_s,
    )
    for n, v in enumerate(kept):
        objects[v.id] = "visit"
        facts += [("visit_type", v.id, v.ac_type), ("handled_by", v.id, v.handler), ("pending_turn", v.id)]
        facts.append(("hold_door_clear", v.id))
        # a separate stream, so PRM draws do not shift the rest of the instance
        if prm_rng.random() < tr.prm_wchc_share:
            facts.append(("prm_wchc", v.id))
        else:
            facts.append(("prm_ok", v.id))
        fluents |= {
            ("sibt", v.id): v.sibt,
            ("sobt", v.id): v.sobt,
            ("start", v.id): _start(cfg, v),
            ("pax", v.id): v.pax,
            ("pax_final", v.id): v.pax,
            ("bags", v.id): v.bags,
            ("noshow_bags", v.id): 0,
        }
        if v.overnight:
            assert v.stand is not None
            facts += [
                ("assigned_stand", v.id, v.stand),
                ("ac_on_stand", v.id, v.stand),
                ("on_blocks", v.id),
                ("engines_off", v.id),
                ("beacon_off", v.id),
                ("chocks_in", v.id),
                ("cones_placed", v.id),
                ("deboarded", v.id),
                ("unloaded", v.id),
            ]
            facts.remove(("stand_free", v.stand))
        else:
            facts.append(("pending_stand", v.id))
        if v.outbound:
            assert v.tobt is not None
            v.tsat = tsat[v.id]
            crew = f"C{n + 1:02d}"
            v.crew = crew
            objects[crew] = "crew"
            margin = _uniform_int(rng, tr.crew.offblock_margin_s.min, tr.crew.offblock_margin_s.max)
            fluents |= {
                ("tobt", v.id): v.tobt,
                ("tsat", v.id): v.tsat,
                ("offblock_deadline", v.id): v.tobt + cfg.rules.c10.max_offblock_delay_s,
                ("max_offblock", crew): max(v.sobt, v.tsat) + margin,
            }
            if v.ctot is not None:
                fluents[("ctot", v.id)] = v.ctot
            facts += [("has_outbound", v.id), ("pending_crew", v.id), ("pending_tsat", v.id), ("paired", v.id, crew)]
            if v.international:
                facts.append(("international", v.id))
            if rng.random() < tr.crew.cat3b_share:
                facts.append(("crew_cat3b", crew))
    for kind, count in (("standby_airport", tr.crew.standby_airport), ("standby_home", tr.crew.standby_home)):
        for i in range(count):
            crew = f"S{kind[8].upper()}{i + 1}"  # SA1.., SH1..
            objects[crew] = "crew"
            facts += [(kind, crew), ("crew_cat3b", crew)]
            fluents[("max_offblock", crew)] = tr.end_s + 6 * 3600
    return ApronInstance(
        seed=seed,
        profile=cfg.profile,
        objects=objects,
        facts=facts,
        fluents=list(fluents.items()),
        visits=kept,
        dropped=dropped,
        min_turn_s={t: max(cfg.type(t).min_turn_s, g.turn_s) for t, g in ground.items()},
        start_s=tr.start_s,
    )
