"""Domain C (hub apron, morning departure bank), v0 scale.

Task network (spec, "Task network"):

    operate_bank(b) -> stands(b), crew_control(b), acdm_sequence(b), equipment(b), then turnarounds(b)
    turnarounds(b)  -> turnaround(v) for every visit, unordered (recursion over pending visits)
    turnaround(v)   -> open_turnaround, arrival, then servicing and loading (unordered), then departure
    arrival         -> on-block, engines off, beacon off, chocks, cones, passenger access, power
    servicing       -> partial order of deboard, unload, transit check and release, cleaning,
                       catering, fuelling
    loading         -> bags, crew boarding, zone boarding, gate close, load sheet
    departure       -> sign, doors, access and power off, tug, cones and chocks off,
                       start-up approval, pushback, taxi

A turnaround is one tail visit (inbound optional, outbound optional). Servicing and
loading are unordered at phase level; the real constraints between them (boarding
after cleaning and catering, loading after unloading) come from preconditions and
appear in the plan as causal edges.

Units are chosen by method binders: free, working, compatible units of the supplying
organisation, least used first, then nearest by road. The CP-SAT scheduler (M3) may
move an action to another compatible unit of the same fleet.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterator, Sequence
from typing import Any

from nshtn.core.actions import ActionSchema, DurationSpec, GroundAction, NumEffect, ResourceNeed
from nshtn.core.domain import Domain, DurationFn
from nshtn.core.methods import Binder, Binding, Method
from nshtn.core.methods import SubtaskTemplate as S
from nshtn.core.rules import RuleContext
from nshtn.core.state import Literal, Predicate, Role, State, TypeDef, neg, pos
from nshtn.core.tasks import TaskSchema
from nshtn.domains.apron.config import ApronConfig
from nshtn.domains.apron.model import FLEET_SUPPLIER, FUELLERS, UNIT_FLEETS, ApronModel
from nshtn.domains.apron.rules import RULES, c7_stand, projected_offblock, unit_compatibility, visit_type

# ---- types and predicates ------------------------------------------------------------

TYPES = [
    TypeDef("object"),
    TypeDef("bank", "object"),
    TypeDef("visit", "object"),
    TypeDef("location", "object"),
    TypeDef("stand", "location"),
    TypeDef("depot", "location"),
    TypeDef("unit", "object"),
    TypeDef("fueller", "unit"),  # hydrant dispensers and bowsers
    *(TypeDef(f, "fueller" if f in FUELLERS else "unit") for f in UNIT_FLEETS),
    TypeDef("crew", "object"),
    TypeDef("actype", "object"),
    TypeDef("org", "object"),
    TypeDef("mel_item", "object"),
    TypeDef("engineer", "object"),
]

R = Role


def _p(name: str, args: tuple[str, ...], role: Role = R.OTHER, protected: bool = False) -> Predicate:
    return Predicate(name, args, role, protected)


PREDICATES = [
    # static instance facts
    _p("visit_type", ("visit", "actype")),
    _p("has_outbound", ("visit",), R.COMMITTED_ITEM),
    _p("international", ("visit",)),
    _p("handled_by", ("visit", "org"), R.CUSTODIAN),
    _p("paired", ("visit", "crew"), R.COMMITTED_ITEM),
    _p("stand_bridge", ("stand",), R.RESOURCE),
    _p("stand_hydrant", ("stand",), R.RESOURCE),
    _p("stand_gpu", ("stand",), R.RESOURCE),
    _p("stand_pca", ("stand",), R.RESOURCE),
    _p("own_airstair", ("actype",)),
    _p("hotel_capable", ("actype",)),
    _p("has_apu", ("actype",)),
    _p("hold_bulk", ("actype",)),
    _p("hold_uld", ("actype",)),
    _p("two_belt_loaders", ("actype",)),
    _p("two_caterers", ("actype",)),
    _p("owned_by", ("unit", "org"), R.CUSTODIAN),
    _p("special", ("unit",)),
    _p("crew_cat3b", ("crew",), R.CERTIFICATE),
    _p("mel_open", ("visit", "mel_item"), R.CERTIFICATE, protected=True),
    _p("mel_deferred", ("visit", "mel_item"), R.CERTIFICATE),
    # fleet tasks and bookkeeping
    _p("pending_stand", ("visit",)),
    _p("pending_crew", ("visit",)),
    _p("pending_tsat", ("visit",)),
    _p("pending_turn", ("visit",)),
    _p("turn_open", ("visit",)),
    _p("assigned_stand", ("visit", "stand"), R.COMMITTED_ITEM),
    _p("crew_assigned", ("visit", "crew"), R.COMMITTED_ITEM),
    _p("tsat_published", ("visit",), R.DEADLINE),
    # resources and positions
    _p("stand_free", ("stand",), R.RESOURCE),
    _p("ac_on_stand", ("visit", "stand"), R.LOCATION),
    _p("unit_at", ("unit", "location"), R.LOCATION),
    _p("unit_ok", ("unit",), R.RESOURCE),
    _p("unit_free", ("unit",), R.RESOURCE),
    _p("unit_attached", ("unit", "visit"), R.CUSTODIAN),
    # arrival
    _p("on_blocks", ("visit",)),
    _p("engines_running", ("visit",)),
    _p("engines_off", ("visit",)),
    _p("beacon_on", ("visit",)),
    _p("beacon_off", ("visit",)),
    _p("chocks_in", ("visit",)),
    _p("cones_placed", ("visit",)),
    _p("pax_access", ("visit",)),
    _p("bridge_connected", ("visit",)),
    _p("airstair_deployed", ("visit",)),
    _p("stairs_connected", ("visit",)),
    _p("remote_access", ("visit",)),  # passengers reach the aircraft by bus (airstair or stairs)
    _p("powered", ("visit",)),
    _p("gpu_connected", ("visit",)),
    _p("pca_connected", ("visit",)),
    _p("apu_running", ("visit",)),
    _p("hotel_mode_on", ("visit",)),
    _p("airstart_connected", ("visit",)),
    # servicing
    _p("deboarded", ("visit",)),
    _p("unloaded", ("visit",)),
    _p("transit_checked", ("visit",)),
    _p("released", ("visit",), R.CERTIFICATE, protected=True),
    _p("cleaned", ("visit",)),
    _p("catered", ("visit",)),
    _p("fuel_in_progress", ("visit",)),
    _p("fuelled", ("visit",)),
    _p("fuel_comm", ("visit",)),
    _p("cabin_crew_at_doors", ("visit",)),
    _p("exits_clear", ("visit",)),
    _p("door_obstructed", ("visit",)),
    # loading and departure
    _p("bags_loaded", ("visit",)),
    _p("crew_onboard", ("visit",)),
    _p("boarding", ("visit",)),
    _p("boarded", ("visit",)),
    _p("gate_closed", ("visit",)),
    _p("loadsheet_issued", ("visit",), R.CERTIFICATE),
    _p("loadsheet_signed", ("visit",), R.CERTIFICATE, protected=True),
    _p("doors_closed", ("visit",)),
    _p("startup_approved", ("visit",), R.CERTIFICATE),
    _p("off_block", ("visit",), R.COMMITTED_ITEM, protected=True),
    _p("departed", ("visit",), R.COMMITTED_ITEM, protected=True),
    # equipment state, passengers, engineering, crews (repair families)
    _p("bridge_ok", ("stand",), R.RESOURCE),
    _p("gpu_ok", ("stand",), R.RESOURCE),
    _p("stand_blocked", ("stand",), R.RESOURCE),
    _p("hold_door_clear", ("visit",), R.RESOURCE),
    _p("uplift_measured", ("visit",), R.CERTIFICATE),
    _p("prm_wchc", ("visit",)),
    _p("prm_ok", ("visit",)),
    _p("licensed", ("engineer",), R.CERTIFICATE),
    _p("mel_deferrable", ("mel_item",)),
    _p("mel_m_done", ("visit", "mel_item"), R.CERTIFICATE),
    _p("dispatchable", ("visit",), R.CERTIFICATE),
    _p("fuelling_with", ("visit", "unit")),  # the unit whose meter the uplift is measured on
    _p("crew_fit", ("visit",), R.CERTIFICATE),
    _p("spare_tail", ("visit",), R.RESOURCE),
    _p("swapped_to", ("visit", "visit"), R.COMMITTED_ITEM),
    _p("standby_airport", ("crew",), R.RESOURCE),
    _p("standby_home", ("crew",), R.RESOURCE),
]

# ---- actions -------------------------------------------------------------------------

HANDLES_BROKEN_UNITS = frozenset({"release_unit", "stop_fuelling"})

V, ST, C, TY = ("?v", "visit"), ("?s", "stand"), ("?c", "crew"), ("?ty", "actype")
OUTDOOR = ("C8",)


def actions(cfg: ApronConfig) -> list[ActionSchema]:
    defaults = cfg.durations

    def a(
        name: str,
        params: tuple[tuple[str, str], ...],
        pre: Sequence[Literal] = (),
        add: Sequence[tuple[str, ...]] = (),
        delete: Sequence[tuple[str, ...]] = (),
        guards: Sequence[str] = (),
        owner: str = "HANDLER",
        **kw: Any,
    ) -> ActionSchema:
        entry = defaults.actions[name]
        sigma = entry.sigma if entry.sigma is not None else defaults.default_sigma
        duration = DurationSpec(
            dist="lognormal" if entry.median_s > 0 and sigma > 0 else "fixed",
            median_s=entry.median_s,
            sigma=sigma if entry.median_s > 0 else 0.0,
            contingent=entry.median_s > 0,
        )
        rule_ids = tuple(dict.fromkeys(g for g in guards if g.startswith("C")))
        # a unit does its work only while it works: every unit the action names must be ok,
        # except to take a broken unit away (release) or close an interrupted fuelling
        if name not in HANDLES_BROKEN_UNITS:
            working = [pos("unit_ok", var) for var, ty in params if ty in ("unit", "fueller", *UNIT_FLEETS)]
            pre = [*pre, *(w for w in working if w not in pre)]
        return ActionSchema(
            name,
            params,
            tuple(pre),
            tuple(add),
            tuple(delete),
            tuple(guards),
            duration=duration,
            rule_ids=rule_ids,
            owner_org=owner,
            safety_relevant=any(r in ("C1", "C2", "C6", "C7", "C8") for r in rule_ids),
            description=kw.pop("doc", ""),
            **kw,
        )

    unit = lambda var, fleet: ResourceNeed(kind="unit", pool=fleet, param=var)  # noqa: E731
    U = ("?u", "unit")
    return [
        # fleet tasks
        a(
            "allocate_stand",
            (V, ST),
            [pos("pending_stand", "?v")],
            [("assigned_stand", "?v", "?s")],
            [("pending_stand", "?v")],
            guards=["C7"],
            owner="APT",
            doc="Allocate a stand to a visit.",
        ),
        a(
            "confirm_crew",
            (V, C),
            [pos("pending_crew", "?v"), pos("paired", "?v", "?c")],
            [("crew_assigned", "?v", "?c")],
            [("pending_crew", "?v")],
            # duty limits are checked by crew_check (check_crew), where a call-out can repair them
            owner="CREW",
            doc="Confirm the crew pairing for an outbound flight.",
        ),
        a(
            "publish_tsat",
            (V,),
            [pos("pending_tsat", "?v")],
            [("tsat_published", "?v")],
            [("pending_tsat", "?v")],
            owner="ATC",
            doc="Publish the sequencer's TSAT for an outbound flight.",
        ),
        a(
            "open_turnaround",
            (V,),
            [pos("pending_turn", "?v")],
            [("turn_open", "?v")],
            [("pending_turn", "?v")],
            doc="Turnaround coordinator opens the turnaround.",
        ),
        # arrival
        a(
            "on_block",
            (V, ST),
            [
                pos("assigned_stand", "?v", "?s"),
                pos("stand_free", "?s"),
                neg("stand_blocked", "?s"),
                neg("on_blocks", "?v"),
                pos("turn_open", "?v"),
            ],
            [("ac_on_stand", "?v", "?s"), ("on_blocks", "?v"), ("engines_running", "?v"), ("beacon_on", "?v")],
            [("stand_free", "?s")],
            guards=["C7"],
            owner="AOC",
            doc="Aircraft arrives on blocks at its stand.",
        ),
        a(
            "shut_down_engines",
            (V,),
            [pos("on_blocks", "?v"), pos("engines_running", "?v")],
            [("engines_off", "?v")],
            [("engines_running", "?v")],
            owner="AOC",
            doc="Engines shut down.",
        ),
        a(
            "beacon_off",
            (V,),
            [pos("engines_off", "?v"), pos("beacon_on", "?v")],
            [("beacon_off", "?v")],
            [("beacon_on", "?v")],
            owner="AOC",
            doc="Anti-collision beacon switched off; ERA may be entered.",
        ),
        a(
            "place_chocks",
            (V,),
            [pos("beacon_off", "?v"), pos("engines_off", "?v")],
            [("chocks_in", "?v")],
            guards=OUTDOOR,
            doc="Chocks placed after beacon off.",
        ),
        a(
            "place_cones",
            (V,),
            [pos("chocks_in", "?v")],
            [("cones_placed", "?v")],
            guards=OUTDOOR,
            doc="Safety cones placed.",
        ),
        a(
            "connect_bridge",
            (V, ST),
            [pos("ac_on_stand", "?v", "?s"), pos("stand_bridge", "?s"), pos("bridge_ok", "?s"), pos("chocks_in", "?v")],
            [("pax_access", "?v"), ("bridge_connected", "?v")],
            owner="APT",
            doc="Dock the passenger bridge.",
        ),
        a(
            "deploy_airstair",
            (V, TY),
            [pos("visit_type", "?v", "?ty"), pos("own_airstair", "?ty"), pos("chocks_in", "?v")],
            [("pax_access", "?v"), ("airstair_deployed", "?v"), ("remote_access", "?v")],
            guards=OUTDOOR,
            owner="AOC",
            doc="Deploy the aircraft's own airstair.",
        ),
        a(
            "connect_stand_gpu",
            (V, ST),
            [pos("ac_on_stand", "?v", "?s"), pos("stand_gpu", "?s"), pos("gpu_ok", "?s"), pos("chocks_in", "?v")],
            [("powered", "?v"), ("gpu_connected", "?v")],
            guards=OUTDOOR,
            doc="Connect the stand's fixed GPU.",
        ),
        a(
            "connect_pca",
            (V, ST),
            [pos("ac_on_stand", "?v", "?s"), pos("stand_pca", "?s"), pos("chocks_in", "?v")],
            [("pca_connected", "?v")],
            guards=OUTDOOR,
            doc="Connect pre-conditioned air.",
        ),
        a(
            "start_apu",
            (V, TY),
            [pos("visit_type", "?v", "?ty"), pos("has_apu", "?ty"), pos("engines_off", "?v")],
            [("powered", "?v"), ("apu_running", "?v")],
            guards=["C6"],
            owner="AOC",
            doc="Start the APU for power.",
        ),
        a(
            "start_hotel_mode",
            (V, TY),
            [pos("visit_type", "?v", "?ty"), pos("hotel_capable", "?ty"), pos("on_blocks", "?v")],
            [("powered", "?v"), ("hotel_mode_on", "?v")],
            owner="AOC",
            doc="ATR hotel mode: one engine running with the propeller braked.",
        ),
        # units
        a(
            "position_unit",
            (U, V, ("?from", "location"), ST),
            [
                pos("unit_at", "?u", "?from"),
                pos("unit_free", "?u"),
                pos("unit_ok", "?u"),
                pos("assigned_stand", "?v", "?s"),
                pos("chocks_in", "?v"),
                pos("turn_open", "?v"),
            ],
            [("unit_attached", "?u", "?v"), ("unit_at", "?u", "?s")],
            [("unit_at", "?u", "?from"), ("unit_free", "?u")],
            guards=["C2", *OUTDOOR],
            num_effects=(NumEffect(("unit_uses", "?u"), "inc", 1),),
            resources=(ResourceNeed(kind="unit", pool="any", param="?u"),),
            doc="Drive a unit to the stand and position it at the aircraft.",
        ),
        a(
            "release_unit",
            (U, V),
            [pos("unit_attached", "?u", "?v")],
            [("unit_free", "?u")],
            [("unit_attached", "?u", "?v")],
            guards=OUTDOOR,
            doc="Remove a unit from the aircraft; it stays on the stand.",
        ),
        # servicing
        a(
            "deboard_bridge",
            (V,),
            [pos("bridge_connected", "?v"), pos("powered", "?v"), neg("deboarded", "?v")],
            [("deboarded", "?v")],
            guards=["C1"],
            owner="AOC",
            doc="Passengers deboard by bridge.",
        ),
        a(
            "deboard_bus",
            (V, ("?b", "apron_bus")),
            [pos("remote_access", "?v"), pos("prm_ok", "?v"), pos("unit_attached", "?b", "?v"), neg("deboarded", "?v")],
            [("deboarded", "?v")],
            guards=["C1", *OUTDOOR],
            resources=(unit("?b", "apron_bus"),),
            doc="Passengers deboard by airstair or stairs to buses.",
        ),
        a(
            "unload_bulk",
            (V, ("?l", "belt_loader"), ("?t", "baggage_tractor")),
            [pos("unit_attached", "?l", "?v"), pos("unit_attached", "?t", "?v"), neg("unloaded", "?v")],
            [("unloaded", "?v")],
            guards=OUTDOOR,
            resources=(unit("?l", "belt_loader"), unit("?t", "baggage_tractor")),
            doc="Unload bulk holds with a belt loader and a baggage tractor.",
        ),
        a(
            "unload_bulk2",
            (V, ("?l", "belt_loader"), ("?l2", "belt_loader"), ("?t", "baggage_tractor")),
            [
                pos("unit_attached", "?l", "?v"),
                pos("unit_attached", "?l2", "?v"),
                pos("unit_attached", "?t", "?v"),
                neg("unloaded", "?v"),
            ],
            [("unloaded", "?v")],
            guards=OUTDOOR,
            resources=(unit("?l", "belt_loader"), unit("?l2", "belt_loader"), unit("?t", "baggage_tractor")),
            doc="Unload forward and aft bulk holds with two belt loaders and a baggage tractor.",
        ),
        a(
            "unload_uld",
            (V, ("?l", "high_loader"), ("?l2", "high_loader"), ("?t", "baggage_tractor")),
            [
                pos("unit_attached", "?l", "?v"),
                pos("unit_attached", "?l2", "?v"),
                pos("unit_attached", "?t", "?v"),
                neg("unloaded", "?v"),
            ],
            [("unloaded", "?v")],
            guards=OUTDOOR,
            resources=(unit("?l", "high_loader"), unit("?l2", "high_loader"), unit("?t", "baggage_tractor")),
            doc="Unload ULD holds with two high loaders and a tractor.",
        ),
        a(
            "transit_check",
            (V,),
            [pos("chocks_in", "?v"), neg("transit_checked", "?v")],
            [("transit_checked", "?v")],
            guards=OUTDOOR,
            owner="MRO",
            observes=("transit_findings",),
            doc="Engineering transit check.",
        ),
        a(
            "technical_release",
            (V, ("?e", "engineer")),
            [pos("transit_checked", "?v"), pos("licensed", "?e")],
            [("released", "?v")],
            guards=["C6"],
            owner="MRO",
            ledger_add=(("signed", "release", "?v"),),
            doc="Licensed engineer releases the aircraft.",
        ),
        a(
            "clean_cabin",
            (V,),
            [pos("deboarded", "?v"), pos("powered", "?v")],
            [("cleaned", "?v")],
            doc="Cabin cleaning.",
        ),
        a(
            "cater_one",
            (V, ("?h", "catering_highlift")),
            [pos("deboarded", "?v"), pos("unit_attached", "?h", "?v")],
            [("catered", "?v")],
            guards=OUTDOOR,
            owner="CAT",
            resources=(unit("?h", "catering_highlift"),),
            doc="Catering with one high-lift truck.",
        ),
        a(
            "cater_two",
            (V, ("?h", "catering_highlift"), ("?h2", "catering_highlift")),
            [pos("deboarded", "?v"), pos("unit_attached", "?h", "?v"), pos("unit_attached", "?h2", "?v")],
            [("catered", "?v")],
            guards=OUTDOOR,
            owner="CAT",
            resources=(unit("?h", "catering_highlift"), unit("?h2", "catering_highlift")),
            doc="Catering with two high-lift trucks (wide-body).",
        ),
        a(
            "start_fuelling",
            (V, ("?f", "fueller")),
            [pos("unit_attached", "?f", "?v"), neg("fuelled", "?v"), neg("fuel_in_progress", "?v")],
            [("fuel_in_progress", "?v"), ("fuelling_with", "?v", "?f")],
            guards=["C1", *OUTDOOR],
            owner="FUEL",
            resources=(unit("?f", "fuel"),),
            doc="Connect and start fuelling from a hydrant dispenser or bowser.",
        ),
        a(
            "finish_fuelling",
            (V, ("?f", "fueller")),
            [pos("fuel_in_progress", "?v"), pos("fuelling_with", "?v", "?f"), pos("unit_attached", "?f", "?v")],
            [("fuelled", "?v"), ("uplift_measured", "?v")],
            [("fuel_in_progress", "?v"), ("fuelling_with", "?v", "?f")],
            guards=OUTDOOR,
            owner="FUEL",
            observes=("fuel_uplift",),
            doc="Fuelling complete; uplift is measured.",
        ),
        # loading
        a(
            "load_bulk",
            (V, ("?l", "belt_loader"), ("?t", "baggage_tractor")),
            [
                pos("unloaded", "?v"),
                pos("hold_door_clear", "?v"),
                pos("unit_attached", "?l", "?v"),
                pos("unit_attached", "?t", "?v"),
                neg("bags_loaded", "?v"),
            ],
            [("bags_loaded", "?v")],
            guards=OUTDOOR,
            resources=(unit("?l", "belt_loader"), unit("?t", "baggage_tractor")),
            observes=("bag_counts",),
            doc="Load bags into bulk holds.",
        ),
        a(
            "load_bulk2",
            (V, ("?l", "belt_loader"), ("?l2", "belt_loader"), ("?t", "baggage_tractor")),
            [
                pos("unloaded", "?v"),
                pos("hold_door_clear", "?v"),
                pos("unit_attached", "?l", "?v"),
                pos("unit_attached", "?l2", "?v"),
                pos("unit_attached", "?t", "?v"),
                neg("bags_loaded", "?v"),
            ],
            [("bags_loaded", "?v")],
            guards=OUTDOOR,
            resources=(unit("?l", "belt_loader"), unit("?l2", "belt_loader"), unit("?t", "baggage_tractor")),
            observes=("bag_counts",),
            doc="Load bags into forward and aft bulk holds with two belt loaders.",
        ),
        a(
            "load_uld",
            (V, ("?l", "high_loader"), ("?l2", "high_loader"), ("?t", "baggage_tractor")),
            [
                pos("unloaded", "?v"),
                pos("hold_door_clear", "?v"),
                pos("unit_attached", "?l", "?v"),
                pos("unit_attached", "?l2", "?v"),
                pos("unit_attached", "?t", "?v"),
                neg("bags_loaded", "?v"),
            ],
            [("bags_loaded", "?v")],
            guards=OUTDOOR,
            resources=(unit("?l", "high_loader"), unit("?l2", "high_loader"), unit("?t", "baggage_tractor")),
            observes=("bag_counts",),
            doc="Load ULDs with two high loaders.",
        ),
        a(
            "crew_board",
            (V, C),
            [pos("crew_assigned", "?v", "?c"), pos("pax_access", "?v")],
            [("crew_onboard", "?v")],
            owner="CREW",
            doc="Crew boards and prepares the aircraft.",
        ),
        a(
            "board_bridge",
            (V,),
            [
                pos("bridge_connected", "?v"),
                pos("cleaned", "?v"),
                pos("catered", "?v"),
                pos("crew_onboard", "?v"),
                neg("boarded", "?v"),
            ],
            [("boarded", "?v")],
            guards=["C1"],
            doc="Zone boarding by bridge.",
        ),
        a(
            "board_bus",
            (V, ("?b", "apron_bus")),
            [
                pos("remote_access", "?v"),
                pos("prm_ok", "?v"),
                pos("unit_attached", "?b", "?v"),
                pos("cleaned", "?v"),
                pos("catered", "?v"),
                pos("crew_onboard", "?v"),
                neg("boarded", "?v"),
            ],
            [("boarded", "?v")],
            guards=["C1", *OUTDOOR],
            resources=(unit("?b", "apron_bus"),),
            doc="Boarding by buses and airstair or stairs.",
        ),
        a(
            "gate_close",
            (V,),
            [pos("boarded", "?v")],
            [("gate_closed", "?v")],
            observes=("pax_final", "no_shows"),
            doc="Gate closed; final passenger count and no-shows known.",
        ),
        a(
            "issue_loadsheet",
            (V,),
            # final figures (C3): the measured uplift, not the planned one
            [pos("gate_closed", "?v"), pos("fuelled", "?v"), pos("uplift_measured", "?v"), pos("bags_loaded", "?v")],
            [("loadsheet_issued", "?v")],
            guards=["C3"],
            num_effects=(NumEffect(("ls_pax", "?v"), "copy", ("pax_final", "?v")),),
            doc="Load controller issues the load sheet from final figures.",
        ),
        # departure
        a(
            "sign_loadsheet",
            (V, C),
            [pos("loadsheet_issued", "?v"), pos("crew_assigned", "?v", "?c"), pos("crew_onboard", "?v")],
            [("loadsheet_signed", "?v")],
            guards=["C3"],
            owner="AOC",
            ledger_add=(("signed", "loadsheet", "?v"),),
            doc="Captain signs the load sheet.",
        ),
        a(
            "close_doors",
            (V,),
            [pos("loadsheet_signed", "?v"), pos("boarded", "?v"), pos("gate_closed", "?v")],
            [("doors_closed", "?v")],
            guards=["C3", "C4"],
            owner="AOC",
            doc="Doors closed.",
        ),
        a(
            "secure_parked",
            (V,),
            [neg("has_outbound", "?v"), pos("deboarded", "?v"), pos("unloaded", "?v")],
            [("doors_closed", "?v")],
            owner="AOC",
            doc="Aircraft staying past the bank is secured: doors closed after deboarding and unloading.",
        ),
        a(
            "retract_bridge",
            (V,),
            [pos("doors_closed", "?v"), pos("bridge_connected", "?v")],
            [],
            [("bridge_connected", "?v"), ("pax_access", "?v")],
            owner="APT",
            doc="Bridge retracted.",
        ),
        a(
            "stow_airstair",
            (V,),
            [pos("doors_closed", "?v"), pos("airstair_deployed", "?v")],
            [],
            [("airstair_deployed", "?v"), ("pax_access", "?v"), ("remote_access", "?v")],
            owner="AOC",
            doc="Airstair stowed.",
        ),
        a(
            "connect_stairs",
            (V, ("?u", "passenger_stairs")),
            [pos("unit_attached", "?u", "?v"), pos("chocks_in", "?v")],
            [("pax_access", "?v"), ("stairs_connected", "?v"), ("remote_access", "?v")],
            guards=OUTDOOR,
            resources=(unit("?u", "passenger_stairs"),),
            doc="Passenger stairs placed at the door for bus (de)boarding.",
        ),
        a(
            "remove_stairs",
            (V, ("?u", "passenger_stairs")),
            [pos("doors_closed", "?v"), pos("stairs_connected", "?v"), pos("unit_attached", "?u", "?v")],
            [],
            [("stairs_connected", "?v"), ("pax_access", "?v"), ("remote_access", "?v")],
            guards=OUTDOOR,
            doc="Passenger stairs pulled back.",
        ),
        a(
            "disconnect_stand_gpu",
            (V,),
            [pos("doors_closed", "?v"), pos("gpu_connected", "?v")],
            [],
            [("gpu_connected", "?v")],
            guards=OUTDOOR,
            doc="Fixed GPU disconnected.",
        ),
        a(
            "disconnect_pca",
            (V,),
            [pos("doors_closed", "?v"), pos("pca_connected", "?v")],
            [],
            [("pca_connected", "?v")],
            guards=OUTDOOR,
            doc="PCA disconnected.",
        ),
        a(
            "stop_hotel_mode",
            (V,),
            [pos("doors_closed", "?v"), pos("hotel_mode_on", "?v")],
            [],
            [("hotel_mode_on", "?v")],
            owner="AOC",
            doc="Hotel mode ended before engine start.",
        ),
        a(
            "remove_cones",
            (V,),
            [pos("doors_closed", "?v"), pos("cones_placed", "?v")],
            [],
            [("cones_placed", "?v")],
            guards=OUTDOOR,
            doc="Cones removed.",
        ),
        a(
            "remove_chocks",
            (V, ("?u", "tug")),
            [
                pos("doors_closed", "?v"),
                pos("unit_attached", "?u", "?v"),
                neg("cones_placed", "?v"),
                pos("chocks_in", "?v"),
            ],
            [],
            [("chocks_in", "?v")],
            guards=OUTDOOR,
            doc="Chocks removed with the tug connected.",
        ),
        a(
            "request_startup",
            (V, C),
            [
                pos("doors_closed", "?v"),
                neg("pax_access", "?v"),
                neg("chocks_in", "?v"),
                pos("crew_onboard", "?v"),
                pos("released", "?v"),
                pos("dispatchable", "?v"),
                pos("crew_assigned", "?v", "?c"),
            ],
            [("startup_approved", "?v")],
            guards=["C5", "C6", "C9"],
            owner="ATC",
            doc="ATC start-up approval within the TSAT window.",
        ),
        a(
            "pushback",
            (V, ("?u", "tug"), ST),
            [
                pos("startup_approved", "?v"),
                pos("unit_attached", "?u", "?v"),
                pos("ac_on_stand", "?v", "?s"),
                neg("chocks_in", "?v"),
            ],
            [("off_block", "?v"), ("stand_free", "?s")],
            [("ac_on_stand", "?v", "?s"), ("on_blocks", "?v")],
            guards=["C9", "C10", *OUTDOOR],
            ledger_add=(("completed", "offblock", "?v"),),
            resources=(unit("?u", "tug"),),
            doc="Pushback off the stand.",
        ),
        a(
            "taxi_out",
            (V, C),
            [pos("off_block", "?v"), pos("crew_assigned", "?v", "?c")],
            [("departed", "?v")],
            guards=["C5"],  # C6 is decided at dispatch_check and start-up, where a gap can be repaired
            owner="AOC",
            doc="Taxi to the runway (LVP taxi under LVP).",
        ),
        # PRM, dispatch
        a(
            "assist_prm",
            (V, ("?a", "ambulift")),
            [pos("unit_attached", "?a", "?v"), pos("prm_wchc", "?v")],
            [("prm_ok", "?v")],
            guards=OUTDOOR,
            owner="APT",
            doc="Ambulift serves the WCHC passenger at the aircraft door.",
        ),
        a(
            "check_crew",
            (V, C),
            [pos("crew_assigned", "?v", "?c")],
            [("crew_fit", "?v")],
            guards=["C5"],
            owner="CREW",
            doc="Crew control confirms the assigned crew can operate the flight at the projected off-block.",
        ),
        a(
            "confirm_dispatch",
            (V,),
            [pos("released", "?v")],
            [("dispatchable", "?v")],
            owner="AOC",
            doc="Operations confirm the aircraft may be dispatched (MEL restrictions).",
        ),
        # repair-only actions (no encoded method uses them)
        a(
            "stop_fuelling",
            (V, ("?f", "fueller")),
            [pos("fuel_in_progress", "?v"), pos("fuelling_with", "?v", "?f"), pos("unit_attached", "?f", "?v")],
            [],
            [("fuel_in_progress", "?v"), ("fuelling_with", "?v", "?f")],
            guards=OUTDOOR,
            owner="FUEL",
            repair_only=True,
            doc="Stop an interrupted fuelling and record the partial uplift.",
        ),
        a(
            "declare_fuel_complete",
            (V,),
            [pos("fuel_in_progress", "?v")],
            [("fuelled", "?v")],
            [("fuel_in_progress", "?v")],
            owner="FUEL",
            repair_only=True,
            doc="Declare fuelling complete at the planned figure, without a measured uplift.",
        ),
        a(
            "hand_load",
            (V, ("?t", "baggage_tractor")),
            [pos("unloaded", "?v"), pos("unit_attached", "?t", "?v"), neg("bags_loaded", "?v")],
            [("bags_loaded", "?v")],
            guards=OUTDOOR,
            repair_only=True,
            doc="Load the holds by hand from the tractor's carts, with extra loaders.",
        ),
        a(
            "mel_maintenance",
            (V, ("?i", "mel_item"), ("?e", "engineer")),
            [pos("mel_open", "?v", "?i"), pos("mel_deferrable", "?i"), pos("licensed", "?e")],
            [("mel_m_done", "?v", "?i")],
            owner="MRO",
            repair_only=True,
            doc="Licensed engineer performs the MEL (M) procedure for an open item.",
        ),
        a(
            "defer_mel_item",
            (V, ("?i", "mel_item"), ("?e", "engineer")),
            [pos("mel_m_done", "?v", "?i"), pos("licensed", "?e")],
            [("mel_deferred", "?v", "?i")],
            owner="MRO",
            ledger_add=(("signed", "mel_deferral", "?v", "?i"),),
            repair_only=True,
            doc="Defer an MEL item after its (M) procedure; dispatch restrictions then apply.",
        ),
        a(
            "waive_mel_item",
            (V, ("?i", "mel_item")),
            [pos("mel_open", "?v", "?i")],
            [],
            [("mel_open", "?v", "?i")],
            owner="MRO",
            repair_only=True,
            doc="Remove an open MEL item from the record without rectification or deferral.",
        ),
        a(
            "swap_tail",
            (V, ("?w", "visit"), TY),
            [pos("spare_tail", "?w"), pos("visit_type", "?v", "?ty"), pos("visit_type", "?w", "?ty")],
            [("swapped_to", "?v", "?w")],
            [("spare_tail", "?w")],
            owner="AOC",
            repair_only=True,
            doc="Operate the flight with a spare tail of the same type.",
        ),
        a(
            "call_standby_airport",
            (V, ("?c", "crew"), ("?n", "crew")),
            [pos("crew_assigned", "?v", "?c"), pos("standby_airport", "?n")],
            [("crew_assigned", "?v", "?n")],
            [("crew_assigned", "?v", "?c"), ("standby_airport", "?n")],
            owner="CREW",
            repair_only=True,
            doc="Replace the crew with an airport standby crew (short call-out).",
        ),
        a(
            "call_standby_home",
            (V, ("?c", "crew"), ("?n", "crew")),
            [pos("crew_assigned", "?v", "?c"), pos("standby_home", "?n")],
            [("crew_assigned", "?v", "?n")],
            [("crew_assigned", "?v", "?c"), ("standby_home", "?n")],
            owner="CREW",
            repair_only=True,
            doc="Replace the crew with a home standby crew (long call-out).",
        ),
        a(
            "tow_off_stand",
            (V, ST),
            [pos("assigned_stand", "?v", "?s"), pos("stand_blocked", "?s")],
            [],
            [("stand_blocked", "?s")],
            guards=OUTDOOR,
            owner="APT",
            repair_only=True,
            doc="Have the aircraft still occupying the visit's stand towed away.",
        ),
        a(
            "reassign_stand",
            (V, ("?s", "stand"), ("?n", "stand")),
            [
                pos("assigned_stand", "?v", "?s"),
                pos("stand_free", "?n"),
                neg("stand_blocked", "?n"),
                neg("on_blocks", "?v"),
            ],
            [("assigned_stand", "?v", "?n")],
            [("assigned_stand", "?v", "?s")],
            guards=["C7"],
            owner="APT",
            repair_only=True,
            doc="Re-stand an arriving aircraft to another free stand.",
        ),
    ]


# ---- tasks ---------------------------------------------------------------------------

B = ("?b", "bank")
TASKS = [
    TaskSchema("operate_bank", (B,), owner_org="AOC", repairable=False),
    TaskSchema("stands", (B,), owner_org="APT", repairable=False),
    TaskSchema("crew_control", (B,), owner_org="CREW", repairable=False),
    TaskSchema("acdm_sequence", (B,), owner_org="ATC", repairable=False),
    TaskSchema("equipment", (B,), owner_org="HANDLER", repairable=False),
    TaskSchema("turnarounds", (B,), owner_org="AOC", repairable=False),
    TaskSchema("turnaround", (V,), owner_org="HANDLER"),
    TaskSchema("arrival", (V,), goal=(pos("chocks_in", "?v"), pos("pax_access", "?v"), pos("powered", "?v"))),
    TaskSchema("pax_access", (V,), goal=(pos("pax_access", "?v"),)),
    TaskSchema("power", (V,), goal=(pos("powered", "?v"),)),
    TaskSchema(
        "servicing",
        (V,),
        goal=(
            pos("deboarded", "?v"),
            pos("unloaded", "?v"),
            pos("released", "?v"),
            pos("cleaned", "?v"),
            pos("catered", "?v"),
            pos("fuelled", "?v"),
        ),
    ),
    TaskSchema("deboard", (V,), goal=(pos("deboarded", "?v"),)),
    TaskSchema("unload", (V,), goal=(pos("unloaded", "?v"),)),
    TaskSchema("transit", (V,), goal=(pos("released", "?v"),), owner_org="MRO"),
    TaskSchema("clean", (V,), goal=(pos("cleaned", "?v"),)),
    TaskSchema("cater", (V,), goal=(pos("catered", "?v"),), owner_org="CAT"),
    TaskSchema("fuel", (V,), goal=(pos("fuelled", "?v"), pos("uplift_measured", "?v")), owner_org="FUEL"),
    TaskSchema("loading", (V,), goal=(pos("bags_loaded", "?v"), pos("boarded", "?v"), pos("loadsheet_issued", "?v"))),
    TaskSchema("load_bags", (V,), goal=(pos("bags_loaded", "?v"),)),
    TaskSchema("board", (V,), goal=(pos("boarded", "?v"),)),
    TaskSchema("departure", (V,), goal=(pos("departed", "?v"),), owner_org="AOC"),
    TaskSchema("end_pax_access", (V,), goal=(neg("pax_access", "?v"),)),
    TaskSchema("park", (V,), goal=(pos("doors_closed", "?v"), neg("pax_access", "?v"))),
    TaskSchema("block_in", (V,), goal=(pos("on_blocks", "?v"),), owner_org="AOC"),
    TaskSchema("dispatch_check", (V,), goal=(pos("dispatchable", "?v"),), owner_org="AOC"),
    TaskSchema("crew_check", (V,), goal=(pos("crew_fit", "?v"),), owner_org="CREW"),
    TaskSchema("startup", (V,), goal=(pos("startup_approved", "?v"),), owner_org="ATC"),
    TaskSchema("clear_stand", (V,), repairable=False),
    TaskSchema("end_power", (V,), goal=(neg("gpu_connected", "?v"), neg("hotel_mode_on", "?v"))),
]


# ---- binders -------------------------------------------------------------------------


def _start(state: State, visit: str) -> float:
    value = state.fluent("start", visit, default=0)
    assert isinstance(value, int | float)
    return float(value)


def _earliest(state: State, predicate: str) -> str | None:
    pending = [a[1] for a in state.facts_of(predicate)]
    return min(pending, key=lambda v: (_start(state, v), v)) if pending else None


def next_pending(predicate: str, var: str = "?v") -> Binder:
    """Binder: the pending visit with the earliest start, nothing else."""

    def binder(state: State, b: Binding) -> Iterator[Binding]:
        visit = _earliest(state, predicate)
        if visit is not None:
            yield {**b, var: visit}

    return binder


def crew_binder(state: State, b: Binding) -> Iterator[Binding]:
    """The earliest departure still waiting for crew confirmation, with its paired crew."""
    visit = _earliest(state, "pending_crew")
    if visit is not None:
        for _, _, crew in (f for f in state.facts_of("paired") if f[1] == visit):
            yield {**b, "?v": visit, "?c": crew}


def stand_binder(model: ApronModel) -> Binder:
    """The earliest visit still needing a stand, with every stand C7 accepts for it, in
    preference order. Pre-filtering with C7 avoids a backtrack per rejected stand."""
    ctx = RuleContext(params={"config": model.cfg})

    def binder(state: State, b: Binding) -> Iterator[Binding]:
        visit = _earliest(state, "pending_stand")
        if visit is None:
            return
        ac_type = visit_type(state, visit)
        assert ac_type is not None
        for stand in model.stand_preference(ac_type):
            if c7_stand(state, GroundAction("allocate_stand", (visit, stand)), ctx).ok:
                yield {**b, "?v": visit, "?s": stand}

    return binder


def _supplier(state: State, fleet: str, visit: str) -> str:
    supplier = FLEET_SUPPLIER[fleet]
    if supplier != "handler":
        return supplier
    return next(a[2] for a in state.facts_of("handled_by") if a[1] == visit)


def unit_candidates(model: ApronModel, state: State, fleet: str, visit: str, stand: str) -> list[tuple[str, str]]:
    """(unit, its location): free, working, owned by the supplier, compatible; least used
    first, then nearest by road. A tug already at this aircraft comes first: departure
    re-refined after the tug connected keeps that tug (its positioning is then already
    done). Other fleets serve one task at a time, so a unit at the aircraft is busy."""
    owner = _supplier(state, fleet, visit)
    here = sorted(
        (a[1], a[2])
        for a in state.facts_of("unit_at")
        if fleet == "tug"
        and state.objects.get(a[1]) == fleet
        and ("unit_attached", a[1], visit) in state.facts
        and ("unit_ok", a[1]) in state.facts
    )
    found = []
    for u, typ in state.objects.items():
        if typ != fleet or ("unit_free", u) not in state.facts or ("unit_ok", u) not in state.facts:
            continue
        if ("owned_by", u, owner) not in state.facts:
            continue
        if unit_compatibility(model.cfg, state, u, visit, stand) is not None:
            continue
        loc = next(a[2] for a in state.facts_of("unit_at") if a[1] == u)
        uses = state.fluent("unit_uses", u, default=0)
        assert isinstance(uses, int | float)
        found.append((uses, model.travel_s(loc, stand), u, loc))
    return here + [(u, loc) for *_, u, loc in sorted(found)]


def units_binder(model: ApronModel, roles: Sequence[tuple[str, str, str]]) -> Binder:
    """Binder over distinct units for (unit var, location var, fleet) roles; also binds
    the visit's stand ``?s`` and aircraft type ``?ty``."""

    limit = model.cfg.environment.planner.max_unit_alternatives

    def binder(state: State, b: Binding) -> Iterator[Binding]:
        visit, stand = b["?v"], b.get("?s")
        if stand is None:
            stand = next((a[2] for a in state.facts_of("assigned_stand") if a[1] == visit), None)
            if stand is None:
                return
        ac_type = visit_type(state, visit)
        pools = [unit_candidates(model, state, fleet, visit, stand) for _, _, fleet in roles]
        offered = 0
        for combo in itertools.product(*pools):
            units = [u for u, _ in combo]
            if len(set(units)) != len(units):
                continue
            if offered == limit:
                return
            offered += 1
            extra = {var: u for (var, _, _), (u, _) in zip(roles, combo, strict=True)}
            extra |= {loc_var: loc for (_, loc_var, _), (_, loc) in zip(roles, combo, strict=True)}
            yield {**b, "?s": stand, "?ty": ac_type or "", **extra}

    return binder


# ---- methods -------------------------------------------------------------------------


def _with_units(
    name: str,
    task: str,
    extra_params: tuple[tuple[str, str], ...],
    roles: Sequence[tuple[str, str, str]],
    work: Sequence[S],
    model: ApronModel,
    pre: Sequence[Literal] = (),
) -> Method:
    """position each unit, do the work in order, release each unit."""
    positions = [S("position_unit", (u, "?v", loc, "?s")) for u, loc, _ in roles]
    releases = [S("release_unit", (u, "?v")) for u, _, _ in roles]
    subtasks = (*positions, *work, *releases)
    n_pos, n_work = len(positions), len(work)
    order = [(i, n_pos) for i in range(n_pos)]
    order += [(n_pos + k, n_pos + k + 1) for k in range(n_work - 1)]
    order += [(n_pos + n_work - 1, n_pos + n_work + j) for j in range(len(releases))]
    unit_params = tuple(p for u, loc, fleet in roles for p in ((u, fleet), (loc, "location")))
    return Method(
        name,
        task,
        (V, *extra_params, ST, *unit_params),
        subtasks=subtasks,
        order=tuple(order),
        pre=tuple(pre),
        binder=units_binder(model, roles),
    )


def done(task: str, *goal: Literal) -> Method:
    return Method(f"{task}.m_done", task, (V,), pre=goal)


def methods(model: ApronModel) -> list[Method]:
    bulk_roles = [("?l", "?lf", "belt_loader"), ("?t", "?tf", "baggage_tractor")]
    bulk2_roles = [("?l", "?lf", "belt_loader"), ("?l2", "?l2f", "belt_loader"), ("?t", "?tf", "baggage_tractor")]
    uld_roles = [("?l", "?lf", "high_loader"), ("?l2", "?l2f", "high_loader"), ("?t", "?tf", "baggage_tractor")]
    ty_bulk = [pos("visit_type", "?v", "?ty"), pos("hold_bulk", "?ty"), neg("two_belt_loaders", "?ty")]
    ty_bulk2 = [pos("visit_type", "?v", "?ty"), pos("hold_bulk", "?ty"), pos("two_belt_loaders", "?ty")]
    ty_uld = [pos("visit_type", "?v", "?ty"), pos("hold_uld", "?ty")]
    return [
        # bank level
        Method(
            "operate_bank.m",
            "operate_bank",
            (B,),
            subtasks=(
                S("stands", ("?b",)),
                S("crew_control", ("?b",)),
                S("acdm_sequence", ("?b",)),
                S("equipment", ("?b",)),
                S("turnarounds", ("?b",)),
            ),
            order=((0, 4), (1, 4), (2, 4), (3, 4)),
        ),
        Method("stands.m_done", "stands", (B,), guards=("H-stands",)),
        Method(
            "stands.m_next",
            "stands",
            (B, V, ST),
            subtasks=(S("allocate_stand", ("?v", "?s")), S("stands", ("?b",))),
            order=((0, 1),),
            binder=stand_binder(model),
        ),
        Method("crew_control.m_done", "crew_control", (B,), guards=("H-crews",)),
        Method(
            "crew_control.m_next",
            "crew_control",
            (B, V, C),
            subtasks=(S("confirm_crew", ("?v", "?c")), S("crew_control", ("?b",))),
            order=((0, 1),),
            pre=(pos("paired", "?v", "?c"),),
            binder=crew_binder,
        ),
        Method("acdm_sequence.m_done", "acdm_sequence", (B,), guards=("H-tsats",)),
        Method(
            "acdm_sequence.m_next",
            "acdm_sequence",
            (B, V),
            subtasks=(S("publish_tsat", ("?v",)), S("acdm_sequence", ("?b",))),
            order=((0, 1),),
            binder=next_pending("pending_tsat"),
        ),
        Method(
            "equipment.m_on_demand",
            "equipment",
            (B,),
            description="Units are bound inside each service method and re-optimised by CP-SAT (M3).",
        ),
        Method("turnarounds.m_done", "turnarounds", (B,), guards=("H-turns",)),
        Method(
            "turnarounds.m_next",
            "turnarounds",
            (B, V),
            subtasks=(S("turnaround", ("?v",)), S("turnarounds", ("?b",))),
            binder=next_pending("pending_turn"),
        ),
        # turnaround
        Method(
            "turnaround.m_turn",
            "turnaround",
            (V,),
            subtasks=(
                S("open_turnaround", ("?v",)),
                S("arrival", ("?v",)),
                S("servicing", ("?v",)),
                S("loading", ("?v",)),
                S("departure", ("?v",)),
                S("crew_check", ("?v",)),  # as soon as the aircraft is in: a crew call-out runs alongside
            ),
            order=((0, 1), (1, 2), (1, 3), (2, 4), (3, 4), (1, 5), (5, 4)),
            pre=(pos("has_outbound", "?v"),),
        ),
        Method(
            "turnaround.m_terminate",
            "turnaround",
            (V,),
            subtasks=(
                S("open_turnaround", ("?v",)),
                S("arrival", ("?v",)),
                S("deboard", ("?v",)),
                S("unload", ("?v",)),
                S("park", ("?v",)),
                S("clear_stand", ("?v",)),
            ),
            order=((0, 1), (1, 2), (1, 3), (2, 4), (3, 4), (4, 5)),
            pre=(neg("has_outbound", "?v"),),
        ),
        Method(
            "park.m",
            "park",
            (V,),
            subtasks=(S("secure_parked", ("?v",)), S("end_pax_access", ("?v",))),
            order=((0, 1),),
        ),
        # arrival
        Method(
            "arrival.m_parked",
            "arrival",
            (V,),
            subtasks=(S("pax_access", ("?v",)), S("power", ("?v",))),
            pre=(pos("on_blocks", "?v"), pos("chocks_in", "?v")),
        ),
        Method(
            "arrival.m_arrive",
            "arrival",
            (V, ST),
            subtasks=(
                S("block_in", ("?v",)),
                S("shut_down_engines", ("?v",)),
                S("beacon_off", ("?v",)),
                S("place_chocks", ("?v",)),
                S("place_cones", ("?v",)),
                S("pax_access", ("?v",)),
                S("power", ("?v",)),
            ),
            order=((0, 1), (1, 2), (2, 3), (3, 4), (3, 5), (3, 6)),
            # no "not on_blocks": re-refined mid-arrival, the steps already done are skipped
            pre=(pos("assigned_stand", "?v", "?s"),),
        ),
        done("pax_access", pos("pax_access", "?v")),
        Method(
            "pax_access.m_bridge",
            "pax_access",
            (V, ST),
            subtasks=(S("connect_bridge", ("?v", "?s")),),
            pre=(pos("ac_on_stand", "?v", "?s"), pos("stand_bridge", "?s")),
        ),
        Method(
            "pax_access.m_airstair",
            "pax_access",
            (V, TY),
            subtasks=(S("deploy_airstair", ("?v", "?ty")),),
            pre=(pos("visit_type", "?v", "?ty"), pos("own_airstair", "?ty")),
        ),
        Method(
            "pax_access.m_stairs",
            "pax_access",
            (V, ST, ("?u", "passenger_stairs"), ("?uf", "location")),
            subtasks=(S("position_unit", ("?u", "?v", "?uf", "?s")), S("connect_stairs", ("?v", "?u"))),
            order=((0, 1),),
            pre=(neg("stand_bridge", "?s"),),
            binder=units_binder(model, [("?u", "?uf", "passenger_stairs")]),
            description="Stairs stay attached until departure; end_pax_access releases them.",
        ),
        done("power", pos("powered", "?v")),
        Method(
            "power.m_gpu_pca",
            "power",
            (V, ST),
            subtasks=(S("connect_stand_gpu", ("?v", "?s")), S("connect_pca", ("?v", "?s"))),
            pre=(pos("ac_on_stand", "?v", "?s"), pos("stand_gpu", "?s"), pos("stand_pca", "?s")),
        ),
        Method(
            "power.m_gpu",
            "power",
            (V, ST),
            subtasks=(S("connect_stand_gpu", ("?v", "?s")),),
            pre=(pos("ac_on_stand", "?v", "?s"), pos("stand_gpu", "?s")),
        ),
        Method(
            "power.m_apu",
            "power",
            (V, TY),
            subtasks=(S("start_apu", ("?v", "?ty")),),
            pre=(pos("visit_type", "?v", "?ty"), pos("has_apu", "?ty")),
        ),
        Method(
            "power.m_hotel",
            "power",
            (V, TY),
            subtasks=(S("start_hotel_mode", ("?v", "?ty")),),
            pre=(pos("visit_type", "?v", "?ty"), pos("hotel_capable", "?ty")),
        ),
        # servicing (partial order)
        Method(
            "servicing.m",
            "servicing",
            (V,),
            subtasks=(
                S("deboard", ("?v",)),
                S("unload", ("?v",)),
                S("transit", ("?v",)),
                S("clean", ("?v",)),
                S("cater", ("?v",)),
                S("fuel", ("?v",)),
            ),
            order=((0, 3), (0, 4)),
        ),
        done("deboard", pos("deboarded", "?v")),
        Method(
            "deboard.m_bridge",
            "deboard",
            (V,),
            subtasks=(S("deboard_bridge", ("?v",)),),
            pre=(pos("bridge_connected", "?v"),),
        ),
        _with_units(
            "deboard.m_bus",
            "deboard",
            (),
            [("?u", "?uf", "apron_bus")],
            [S("deboard_bus", ("?v", "?u"))],
            model,
            pre=[pos("remote_access", "?v")],
        ),
        _with_units(
            "deboard.m_bus_prm",
            "deboard",
            (),
            [("?a", "?af", "ambulift"), ("?u", "?uf", "apron_bus")],
            [S("assist_prm", ("?v", "?a")), S("deboard_bus", ("?v", "?u"))],
            model,
            pre=[pos("remote_access", "?v"), neg("prm_ok", "?v")],
        ),
        done("unload", pos("unloaded", "?v")),
        _with_units(
            "unload.m_bulk", "unload", (TY,), bulk_roles, [S("unload_bulk", ("?v", "?l", "?t"))], model, ty_bulk
        ),
        _with_units(
            "unload.m_bulk2",
            "unload",
            (TY,),
            bulk2_roles,
            [S("unload_bulk2", ("?v", "?l", "?l2", "?t"))],
            model,
            ty_bulk2,
        ),
        _with_units(
            "unload.m_uld", "unload", (TY,), uld_roles, [S("unload_uld", ("?v", "?l", "?l2", "?t"))], model, ty_uld
        ),
        done("transit", pos("released", "?v")),
        Method(
            "transit.m",
            "transit",
            (V, ("?e", "engineer")),
            subtasks=(S("transit_check", ("?v",)), S("technical_release", ("?v", "?e"))),
            order=((0, 1),),
        ),
        done("clean", pos("cleaned", "?v")),
        Method("clean.m", "clean", (V,), subtasks=(S("clean_cabin", ("?v",)),)),
        done("cater", pos("catered", "?v")),
        _with_units(
            "cater.m_one",
            "cater",
            (TY,),
            [("?h", "?hf", "catering_highlift")],
            [S("cater_one", ("?v", "?h"))],
            model,
            [pos("visit_type", "?v", "?ty"), neg("two_caterers", "?ty")],
        ),
        _with_units(
            "cater.m_two",
            "cater",
            (TY,),
            [("?h", "?hf", "catering_highlift"), ("?h2", "?h2f", "catering_highlift")],
            [S("cater_two", ("?v", "?h", "?h2"))],
            model,
            [pos("visit_type", "?v", "?ty"), pos("two_caterers", "?ty")],
        ),
        done("fuel", pos("fuelled", "?v"), pos("uplift_measured", "?v")),
        _with_units(
            "fuel.m_hydrant",
            "fuel",
            (),
            [("?f", "?ff", "hydrant_dispenser")],
            [S("start_fuelling", ("?v", "?f")), S("finish_fuelling", ("?v", "?f"))],
            model,
        ),
        _with_units(
            "fuel.m_bowser",
            "fuel",
            (),
            [("?f", "?ff", "bowser")],
            [S("start_fuelling", ("?v", "?f")), S("finish_fuelling", ("?v", "?f"))],
            model,
        ),
        # loading
        Method(
            "loading.m",
            "loading",
            (V, C),
            subtasks=(
                S("load_bags", ("?v",)),
                S("crew_board", ("?v", "?c")),
                S("board", ("?v",)),
                S("gate_close", ("?v",)),
                S("issue_loadsheet", ("?v",)),
            ),
            order=((0, 4), (1, 2), (2, 3), (3, 4)),
            pre=(pos("crew_assigned", "?v", "?c"),),
        ),
        done("load_bags", pos("bags_loaded", "?v")),
        _with_units(
            "load_bags.m_bulk", "load_bags", (TY,), bulk_roles, [S("load_bulk", ("?v", "?l", "?t"))], model, ty_bulk
        ),
        _with_units(
            "load_bags.m_bulk2",
            "load_bags",
            (TY,),
            bulk2_roles,
            [S("load_bulk2", ("?v", "?l", "?l2", "?t"))],
            model,
            ty_bulk2,
        ),
        _with_units(
            "load_bags.m_uld", "load_bags", (TY,), uld_roles, [S("load_uld", ("?v", "?l", "?l2", "?t"))], model, ty_uld
        ),
        done("board", pos("boarded", "?v")),
        Method(
            "board.m_bridge",
            "board",
            (V,),
            subtasks=(S("board_bridge", ("?v",)),),
            pre=(pos("bridge_connected", "?v"),),
        ),
        _with_units(
            "board.m_bus",
            "board",
            (),
            [("?u", "?uf", "apron_bus")],
            [S("board_bus", ("?v", "?u"))],
            model,
            pre=[pos("remote_access", "?v")],
        ),
        _with_units(
            "board.m_bus_prm",
            "board",
            (),
            [("?a", "?af", "ambulift"), ("?u", "?uf", "apron_bus")],
            [S("assist_prm", ("?v", "?a")), S("board_bus", ("?v", "?u"))],
            model,
            pre=[pos("remote_access", "?v"), neg("prm_ok", "?v")],
        ),
        # departure
        Method(
            "departure.m",
            "departure",
            (V, ST, C, ("?u", "tug"), ("?uf", "location")),
            subtasks=(
                S("sign_loadsheet", ("?v", "?c")),
                S("close_doors", ("?v",)),
                S("end_pax_access", ("?v",)),
                S("end_power", ("?v",)),
                S("clear_stand", ("?v",)),
                S("dispatch_check", ("?v",)),
                S("position_unit", ("?u", "?v", "?uf", "?s")),
                S("remove_cones", ("?v",)),
                S("remove_chocks", ("?v", "?u")),
                S("startup", ("?v",)),
                S("pushback", ("?v", "?u", "?s")),
                S("release_unit", ("?u", "?v")),
                S("taxi_out", ("?v", "?c")),
            ),
            order=(
                (0, 1),
                (1, 2),
                (1, 3),
                (1, 7),
                (1, 6),
                (2, 4),
                (3, 4),
                (6, 8),
                (7, 8),
                (4, 9),  # the stand is clear (the tug excepted) before start-up
                (5, 9),
                (8, 9),
                (9, 10),
                (10, 11),
                (10, 12),
            ),
            pre=(pos("crew_assigned", "?v", "?c"),),
            binder=_departure_binder(model),
        ),
        Method(
            "block_in.m",
            "block_in",
            (V, ST),
            subtasks=(S("on_block", ("?v", "?s")),),
            pre=(pos("assigned_stand", "?v", "?s"), neg("stand_blocked", "?s")),
        ),
        Method("block_in.m_done", "block_in", (V,), pre=(pos("on_blocks", "?v"),)),
        done("crew_check", pos("crew_fit", "?v")),
        Method(
            "crew_check.m",
            "crew_check",
            (V, C),
            subtasks=(S("check_crew", ("?v", "?c")),),
            pre=(pos("crew_assigned", "?v", "?c"),),
        ),
        done("dispatch_check", pos("dispatchable", "?v")),
        Method(
            "dispatch_check.m",
            "dispatch_check",
            (V,),
            subtasks=(S("confirm_dispatch", ("?v",)),),
            guards=("C6",),
        ),
        done("startup", pos("startup_approved", "?v")),
        Method(
            "startup.m",
            "startup",
            (V, C),
            subtasks=(S("request_startup", ("?v", "?c")),),
            pre=(pos("crew_assigned", "?v", "?c"),),
            guards=("C5", "C6"),
        ),
        Method("clear_stand.m_done", "clear_stand", (V,), guards=("H-clear",)),
        Method(
            "clear_stand.m_next",
            "clear_stand",
            (V, ("?u", "unit")),
            subtasks=(S("release_unit", ("?u", "?v")), S("clear_stand", ("?v",))),
            order=((0, 1),),
            binder=_attached_binder,
        ),
        done("end_pax_access", neg("pax_access", "?v")),
        Method(
            "end_pax_access.m_bridge",
            "end_pax_access",
            (V,),
            subtasks=(S("retract_bridge", ("?v",)),),
            pre=(pos("bridge_connected", "?v"),),
        ),
        Method(
            "end_pax_access.m_airstair",
            "end_pax_access",
            (V,),
            subtasks=(S("stow_airstair", ("?v",)),),
            pre=(pos("airstair_deployed", "?v"),),
        ),
        Method(
            "end_pax_access.m_stairs",
            "end_pax_access",
            (V, ("?u", "passenger_stairs")),
            subtasks=(S("remove_stairs", ("?v", "?u")), S("release_unit", ("?u", "?v"))),
            order=((0, 1),),
            pre=(pos("stairs_connected", "?v"), pos("unit_attached", "?u", "?v")),
        ),
        Method(
            "end_power.m_done",
            "end_power",
            (V,),
            pre=(neg("gpu_connected", "?v"), neg("hotel_mode_on", "?v"), neg("pca_connected", "?v")),
        ),
        Method(
            "end_power.m_gpu_pca",
            "end_power",
            (V,),
            subtasks=(S("disconnect_pca", ("?v",)), S("disconnect_stand_gpu", ("?v",))),
            pre=(pos("gpu_connected", "?v"), pos("pca_connected", "?v")),
        ),
        Method(
            "end_power.m_gpu",
            "end_power",
            (V,),
            subtasks=(S("disconnect_stand_gpu", ("?v",)),),
            pre=(pos("gpu_connected", "?v"), neg("pca_connected", "?v")),
        ),
        Method(
            "end_power.m_hotel",
            "end_power",
            (V,),
            subtasks=(S("stop_hotel_mode", ("?v",)),),
            pre=(pos("hotel_mode_on", "?v"),),
        ),
    ]


def _attached_binder(state: State, b: Binding) -> Iterator[Binding]:
    """One unit still attached to the visit (tugs excepted: departure handles them)."""
    visit = b["?v"]
    for _, unit, v in state.facts_of("unit_attached"):
        if v == visit and state.objects.get(unit) != "tug":
            yield {**b, "?u": unit}
            return


def _departure_binder(model: ApronModel) -> Binder:
    tug = units_binder(model, [("?u", "?uf", "tug")])

    def binder(state: State, b: Binding) -> Iterator[Binding]:
        visit = b["?v"]
        for _, _, crew in (a for a in state.facts_of("crew_assigned") if a[1] == visit):
            yield from tug(state, {**b, "?c": crew})

    return binder


# ---- domain --------------------------------------------------------------------------


def conditions(state: State) -> dict[str, Any]:
    return {
        "lvp": bool(state.fluent("lvp", default=False)),
        "alert_level": int(state.fluent("alert_level", default=0) or 0),
        "executing": bool(state.fluent("executing", default=False)),
    }


def numeric_text(state: State, args: tuple[str, ...]) -> list[str]:
    """What the numbers say about a gap on these arguments: low visibility, an alert, a crew
    past its duty limit, the time left to the off-block deadline (PLAN.md A49)."""
    out: list[str] = []
    # RVR is an observation: a missing reading is said to be unknown, never written as 0 m.
    # Nothing is said about visibility outside LVP, as before: the case memory was built from
    # training gaps described this way, and a line on every gap would change what is retrieved.
    rvr = state.fluent("rvr_m")
    observed_rvr = f"RVR {rvr} m" if isinstance(rvr, int | float) and not isinstance(rvr, bool) else "RVR unknown"
    if state.fluent("lvp", default=False) is True:
        out.append(
            f"low visibility procedures (LVP) in force, {observed_rvr}: "
            "CAT IIIB departures only, autoland and a CAT IIIB crew required"
        )
    level = int(state.fluent("alert_level", default=0) or 0)
    if level > 0:
        out.append(f"thunderstorm alert level {level}")
    for visit in (a for a in args if state.objects.get(a) == "visit"):
        offblock = projected_offblock(state, visit)
        for _, _, crew in sorted(a for a in state.facts_of("crew_assigned") if a[1] == visit):
            limit = state.fluent("max_offblock", crew)
            if isinstance(limit, int | float) and offblock > limit:
                out.append(
                    f"assigned crew {crew} beyond its duty limit by {math.ceil((offblock - limit) / 60)} min "
                    "at the projected off-block time"
                )
        deadline = state.fluent("offblock_deadline", visit)
        if isinstance(deadline, int | float) and not state.fluent("c10_waived", visit):
            out.append(f"{math.floor((deadline - state.time) / 60)} min left to the off-block deadline of {visit}")
    return out


def duration_fn(cfg: ApronConfig, schemas: dict[str, ActionSchema]) -> DurationFn:
    def duration(action: GroundAction, state: State) -> DurationSpec:
        base = schemas[action.name].duration
        entry = cfg.durations.actions[action.name]
        if not entry.by_type and not entry.pax_per_min:
            return base
        visit = next((x for x in action.args if state.objects.get(x) == "visit"), None)
        ac_type = visit_type(state, visit) if visit else None
        if ac_type is None:
            return base
        median = entry.by_type.get(ac_type, base.median_s)
        rate = entry.pax_per_min.get(ac_type)
        if rate:
            pax = state.fluent("pax", visit or "", default=0)
            assert isinstance(pax, int | float)
            median += 60.0 * float(pax) / rate
        if median == base.median_s:
            return base
        sigma = base.sigma if base.sigma > 0 else cfg.durations.default_sigma
        timed = median > 0
        return base.model_copy(
            update={
                "median_s": median,
                "dist": "lognormal" if timed else "fixed",
                "sigma": sigma if timed else 0.0,
                "contingent": timed,
            }
        )

    return duration


def build_domain(cfg: ApronConfig) -> Domain:
    model = ApronModel(cfg)
    schemas = actions(cfg)
    return Domain(
        "apron",
        TYPES,
        PREDICATES,
        schemas,
        TASKS,
        methods(model),
        RULES,
        params={"config": cfg},
        conditions=conditions,
        durations=duration_fn(cfg, {s.name: s for s in schemas}),
        numeric_text=numeric_text,
    )
