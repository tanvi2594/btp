"""Pydantic models and loader for the apron configuration (one directory per profile)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from nshtn.config import CalibrationError, FrozenModel, Loaded, Todo, load_yaml, resolve_placeholders
from nshtn.paths import domain_config_dir

CODES = "ABCDEF"


def hhmm(text: str) -> int:
    """'06:30' -> seconds since 00:00."""
    hours, minutes = text.split(":")
    return int(hours) * 3600 + int(minutes) * 60


class IntRange(FrozenModel):
    min: int
    max: int


class FloatRange(FrozenModel):
    min: float
    max: float


class Stand(FrozenModel):
    id: str
    pier: str | None = None
    kind: Literal["contact", "remote"]
    max_code: Literal["A", "B", "C", "D", "E", "F"]
    bridge: Literal["none", "single", "dual"]
    hydrant: bool
    gpu: bool
    pca: bool
    taxilane: str
    road_node: str
    cul_de_sac_neighbour: str | None = None
    mars_group: str | None = None
    mars_slot: Literal["W", "L", "R"] | None = None


class RoadEdge(FrozenModel):
    a: str
    b: str
    travel_s: float
    crosses_taxilane: str | None = None


class Infrastructure(FrozenModel):
    geometry_calibrated: bool
    stands: list[Stand]
    depots: dict[str, str]
    road_nodes: list[str]
    road_edges: list[RoadEdge]

    @model_validator(mode="after")
    def _references(self) -> Infrastructure:
        nodes = set(self.road_nodes)
        missing = {s.road_node for s in self.stands} | set(self.depots.values())
        missing |= {e.a for e in self.road_edges} | {e.b for e in self.road_edges}
        if missing - nodes:
            raise ValueError(f"unknown road nodes: {sorted(missing - nodes)}")
        return self


class AircraftType(FrozenModel):
    id: str
    name: str
    code: Literal["A", "B", "C", "D", "E", "F"]
    seats: int
    wide_body: bool
    hold: Literal["bulk", "uld"]
    belt_loaders: int
    high_loaders: int
    catering_trucks: int
    own_airstair: bool
    hotel_mode: bool
    apu: bool
    remote_only: bool
    allowed_bridges: list[Literal["single", "dual"]]
    min_turn_s: int
    wake: Literal["L", "M", "H"]  # ICAO wake turbulence category, used for scheduled-turnaround statistics


class AircraftTypes(FrozenModel):
    types: list[AircraftType]


class Fleet(FrozenModel):
    id: str
    owners: dict[str, int]
    compatible_types: list[str]
    special: dict[str, int] = Field(default_factory=dict)  # capability -> number of units having it
    special_needed_by: list[str] = Field(default_factory=list)  # types that need a special unit
    needs_stand: Literal["hydrant"] | None = None
    capacity_pax: int | None = None

    @property
    def count(self) -> int:
        return sum(self.owners.values())


class Fleets(FrozenModel):
    scaled_counts: bool
    fleets: list[Fleet]


class Percentiles(FrozenModel):
    p10: float
    p50: float
    p90: float
    source: str | None = None


class Airline(FrozenModel):
    id: str
    kind: str
    handler: str
    share: float
    type_mix: dict[str, float]
    international_share: float


class CrewTraffic(FrozenModel):
    standby_airport: int
    standby_home: int
    offblock_margin_s: IntRange
    cat3b_share: float


class Traffic(FrozenModel):
    window_start: str
    window_end: str
    tails: int
    organisations: list[str]
    airlines: list[Airline]
    movements_per_tail: dict[int, float]
    overnight_share: float
    first_arrival_s: IntRange
    first_departure_s: IntRange
    away_s: IntRange
    scheduled_turnaround_min: dict[str, Percentiles]  # by wake category: scheduled STD - STA
    prm_wchc_share: float
    licensed_engineers: int
    taxi_in_s: int
    taxi_out_s: int
    load_factor: FloatRange
    bags_per_pax: float
    ctot_share: float
    ctot_offset_s: IntRange
    crew: CrewTraffic

    @property
    def start_s(self) -> int:
        return hhmm(self.window_start)

    @property
    def end_s(self) -> int:
        return hhmm(self.window_end)


class DurationEntry(FrozenModel):
    """Median = ``median_s`` (or ``by_type``), plus 60 * passengers / rate when
    ``pax_per_min`` gives a rate for the aircraft type (deplaning, boarding)."""

    median_s: float
    sigma: float | None = None
    by_type: dict[str, float] = Field(default_factory=dict)
    pax_per_min: dict[str, float] = Field(default_factory=dict)
    source: str | None = None


class Durations(FrozenModel):
    references: dict[str, str] = Field(default_factory=dict)
    default_sigma: float
    actions: dict[str, DurationEntry]


class C1Params(FrozenModel):
    unauthorised_fleets: list[str]


class C3Params(FrozenModel):
    lmc_limit_pax: int


class C6Params(FrozenModel):
    deferrable_items: list[str]


class C7Params(FrozenModel):
    stand_buffer_s: int


class C8Params(FrozenModel):
    top_alert_level: int


class C9Params(FrozenModel):
    tsat_before_s: int
    tsat_after_s: int
    ctot_before_s: int
    ctot_after_s: int


class C10Params(FrozenModel):
    max_offblock_delay_s: int


class RuleParams(FrozenModel):
    c1: C1Params
    c3: C3Params
    c6: C6Params
    c7: C7Params
    c8: C8Params
    c9: C9Params
    c10: C10Params


class Acdm(FrozenModel):
    runway_departures_per_hour: int
    runway_departures_per_hour_lvp: int


class Weather(FrozenModel):
    lvp: bool
    rvr_m: int = 2000  # runway visual range
    lvp_rvr_m: int = 300  # its value while low visibility procedures are in force
    alert_level: int
    wind_kt: float


class PlannerParams(FrozenModel):
    d_max: int
    node_budget: int
    max_unit_alternatives: int


class Environment(FrozenModel):
    acdm: Acdm
    weather: Weather
    planner: PlannerParams


class InboundDelay(FrozenModel):
    mean: float
    sd: float
    min: float


class ScheduleParams(FrozenModel):
    delay_weight: int
    deterministic_time: float
    max_wall_s: float | None = None
    horizon_s: int
    # cpsat: the optimising scheduler (the system); fcfs / planner / jit: greedy dispatch
    # baselines for the throughput comparison (nshtn.schedule.dispatch)
    method: Literal["cpsat", "fcfs", "planner", "jit"] = "cpsat"
    warm_start: bool = True  # cpsat: start the search from the better of two greedy schedules
    store: str | None = None  # cpsat: directory of solved schedules to reuse (campaigns)
    jit_margin_s: int = 600  # jit: a unit is requested this long before its latest start


class SimParams(FrozenModel):
    inbound_delay_s: InboundDelay
    noshow_rate: float
    noshow_bag_share: float
    fuel_uplift_spread: float
    bag_count_spread: float
    timing_tolerance_s: int
    mtbf_h: dict[str, float]
    schedule: ScheduleParams


class ApronConfig(FrozenModel):
    profile: str
    infrastructure: Infrastructure
    aircraft_types: AircraftTypes
    fleets: Fleets
    traffic: Traffic
    durations: Durations
    rules: RuleParams
    environment: Environment
    sim: SimParams

    def type(self, type_id: str) -> AircraftType:
        return next(t for t in self.aircraft_types.types if t.id == type_id)

    def stand(self, stand_id: str) -> Stand:
        return next(s for s in self.infrastructure.stands if s.id == stand_id)

    def fleet(self, fleet_id: str) -> Fleet:
        return next(f for f in self.fleets.fleets if f.id == fleet_id)

    @model_validator(mode="after")
    def _cross_references(self) -> ApronConfig:
        type_ids = {t.id for t in self.aircraft_types.types}
        for fleet in self.fleets.fleets:
            unknown = (set(fleet.compatible_types) | set(fleet.special_needed_by)) - type_ids
            if unknown:
                raise ValueError(f"fleet {fleet.id}: unknown aircraft types {sorted(unknown)}")
        for airline in self.traffic.airlines:
            if set(airline.type_mix) - type_ids:
                raise ValueError(f"airline {airline.id}: unknown aircraft types")
        return self


FILES = ("infrastructure", "aircraft_types", "fleets", "traffic", "durations", "rules", "environment", "sim")


def load_apron(
    profile: str = "v0", root: Path | None = None, *, strict_calibration: bool = False
) -> Loaded[ApronConfig]:
    """Load every file of an apron profile into one validated config."""
    directory = (root or domain_config_dir("apron")) / profile
    raw: dict[str, object] = {"profile": profile}
    todos: list[Todo] = []
    for name in FILES:
        value, file_todos = resolve_placeholders(load_yaml(directory / f"{name}.yaml"), name)
        raw[name] = value
        todos.extend(file_todos)
    open_ = [t for t in todos if t.kind == "todo"]
    if strict_calibration and open_:
        raise CalibrationError(f"{directory}: {len(open_)} uncalibrated placeholder(s)")
    return Loaded(cfg=ApronConfig.model_validate(raw), todos=tuple(todos), source=directory)


def code_at_most(code: str, limit: str) -> bool:
    return CODES.index(code) <= CODES.index(limit)
