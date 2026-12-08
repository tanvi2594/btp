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
from nshtn.domains.apron.model import FLEET_SUPPLIER, UNIT_FLEETS, ApronModel
from nshtn.domains.apron.rules import RULES, c7_stand, unit_compatibility, visit_type

# ---- types and predicates ------------------------------------------------------------

TYPES = [
    TypeDef("object"),
    TypeDef("bank", "object"),
    TypeDef("visit", "object"),
    TypeDef("location", "object"),
    TypeDef("stand", "location"),
    TypeDef("depot", "location"),
    TypeDef("unit", "object"),
    *(TypeDef(f, "unit") for f in UNIT_FLEETS),
    TypeDef("crew", "object"),
    TypeDef("actype", "object"),
    TypeDef("org", "object"),
    TypeDef("mel_item", "object"),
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
    _p("mel_open", ("visit", "mel_item")),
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
]

# ---- actions -------------------------------------------------------------------------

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
            guards=["C5"],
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
            [pos("ac_on_stand", "?v", "?s"), pos("stand_bridge", "?s"), pos("chocks_in", "?v")],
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
            [pos("ac_on_stand", "?v", "?s"), pos("stand_gpu", "?s"), pos("chocks_in", "?v")],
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
            [pos("remote_access", "?v"), pos("unit_attached", "?b", "?v"), neg("deboarded", "?v")],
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
            (V,),
            [pos("transit_checked", "?v")],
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
            (V, ("?f", "unit")),
            [pos("unit_attached", "?f", "?v"), neg("fuelled", "?v"), neg("fuel_in_progress", "?v")],
            [("fuel_in_progress", "?v")],
            guards=["C1", *OUTDOOR],
            owner="FUEL",
            resources=(unit("?f", "fuel"),),
            doc="Connect and start fuelling from a hydrant dispenser or bowser.",
        ),
        a(
            "finish_fuelling",
            (V, ("?f", "unit")),
            [pos("fuel_in_progress", "?v"), pos("unit_attached", "?f", "?v")],
            [("fuelled", "?v")],
            [("fuel_in_progress", "?v")],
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
            [pos("gate_closed", "?v"), pos("fuelled", "?v"), pos("bags_loaded", "?v")],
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
            guards=["C5", "C6"],
            owner="AOC",
            doc="Taxi to the runway (LVP taxi under LVP).",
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
    TaskSchema("fuel", (V,), goal=(pos("fuelled", "?v"),), owner_org="FUEL"),
    TaskSchema("loading", (V,), goal=(pos("bags_loaded", "?v"), pos("boarded", "?v"), pos("loadsheet_issued", "?v"))),
    TaskSchema("load_bags", (V,), goal=(pos("bags_loaded", "?v"),)),
    TaskSchema("board", (V,), goal=(pos("boarded", "?v"),)),
    TaskSchema("departure", (V,), goal=(pos("departed", "?v"),), owner_org="AOC"),
    TaskSchema("end_pax_access", (V,), goal=(neg("pax_access", "?v"),)),
    TaskSchema("park", (V,), goal=(pos("doors_closed", "?v"), neg("pax_access", "?v"))),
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
    first, then nearest by road."""
    owner = _supplier(state, fleet, visit)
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
    return [(u, loc) for *_, u, loc in sorted(found)]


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
            ),
            order=((0, 1), (1, 2), (1, 3), (2, 4), (3, 4)),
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
            ),
            order=((0, 1), (1, 2), (1, 3), (2, 4), (3, 4)),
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
                S("on_block", ("?v", "?s")),
                S("shut_down_engines", ("?v",)),
                S("beacon_off", ("?v",)),
                S("place_chocks", ("?v",)),
                S("place_cones", ("?v",)),
                S("pax_access", ("?v",)),
                S("power", ("?v",)),
            ),
            order=((0, 1), (1, 2), (2, 3), (3, 4), (3, 5), (3, 6)),
            pre=(neg("on_blocks", "?v"), pos("assigned_stand", "?v", "?s")),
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
            (V,),
            subtasks=(S("transit_check", ("?v",)), S("technical_release", ("?v",))),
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
        done("fuel", pos("fuelled", "?v")),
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
                S("position_unit", ("?u", "?v", "?uf", "?s")),
                S("remove_cones", ("?v",)),
                S("remove_chocks", ("?v", "?u")),
                S("request_startup", ("?v", "?c")),
                S("pushback", ("?v", "?u", "?s")),
                S("release_unit", ("?u", "?v")),
                S("taxi_out", ("?v", "?c")),
            ),
            order=(
                (0, 1),
                (1, 2),
                (1, 3),
                (1, 5),
                (4, 6),
                (5, 6),
                (2, 7),
                (3, 7),
                (6, 7),
                (7, 8),
                (8, 9),
                (8, 10),
            ),
            pre=(pos("crew_assigned", "?v", "?c"),),
            binder=_departure_binder(model),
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
    )
