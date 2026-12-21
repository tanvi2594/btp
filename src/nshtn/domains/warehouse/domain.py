"""Domain B stub: order fulfilment with mobile robots.

Small on purpose. It exists to exercise every core interface (typed objects, role
tags, protected predicates, numeric fluents, rule guards, recursive and binder
methods, partial order) before Domain C, and to keep the core domain-independent.
"""

from __future__ import annotations

from collections.abc import Iterator

from pydantic import BaseModel

from nshtn.config import FrozenModel
from nshtn.core.actions import ActionSchema, DurationSpec, NumEffect, ResourceNeed
from nshtn.core.domain import Domain
from nshtn.core.methods import Binding, Method, SubtaskTemplate
from nshtn.core.state import Predicate, Role, State, TypeDef, neg, pos
from nshtn.core.tasks import TaskSchema
from nshtn.domains.warehouse.rules import RULES

S = SubtaskTemplate


class Range(FrozenModel):
    min: int
    max: int


class DurationCfg(FrozenModel):
    median_s: float
    sigma: float = 0.0


class WarehouseConfig(FrozenModel):
    robots: int
    shelves: int
    stations: int
    orders: Range
    lines_per_order: Range
    robot_capacity: int
    d_max: int
    durations: dict[str, DurationCfg]
    slack_s: dict[str, Range]


TYPES = [
    TypeDef("object"),
    TypeDef("robot", "object"),
    TypeDef("location", "object"),
    TypeDef("shelf", "location"),
    TypeDef("station", "location"),
    TypeDef("item", "object"),
    TypeDef("order", "object"),
]

PREDICATES = [
    Predicate("robot_at", ("robot", "location"), Role.LOCATION),
    Predicate("item_at", ("item", "location"), Role.LOCATION),
    Predicate("holding", ("robot", "item"), Role.CUSTODIAN),
    Predicate("for_order", ("item", "order"), Role.COMMITTED_ITEM),
    Predicate("reserved", ("item", "order"), Role.COMMITTED_ITEM),
    Predicate("delivered", ("item", "order"), Role.COMMITTED_ITEM),
    Predicate("packed", ("order",), Role.COMMITTED_ITEM, protected=True),
    Predicate("verified", ("order",), Role.CERTIFICATE, protected=True),
    Predicate("dispatched", ("order",), Role.COMMITTED_ITEM, protected=True),
    Predicate("robot_ok", ("robot",), Role.RESOURCE),
    Predicate("station_up", ("station",), Role.RESOURCE),
]


def _duration(cfg: WarehouseConfig, name: str) -> DurationSpec:
    d = cfg.durations[name]
    return DurationSpec(
        dist="lognormal" if d.sigma > 0 else "fixed", median_s=d.median_s, sigma=d.sigma, contingent=d.sigma > 0
    )


def actions(cfg: WarehouseConfig) -> list[ActionSchema]:
    robot = ResourceNeed(kind="unit", pool="robot", param="?r")
    return [
        ActionSchema(
            "reserve",
            (("?i", "item"), ("?o", "order")),
            pre=(pos("for_order", "?i", "?o"), neg("reserved", "?i", "?o")),
            add=(("reserved", "?i", "?o"),),
            guards=("W1",),
            duration=_duration(cfg, "reserve"),
            rule_ids=("W1",),
            description="Reserve an item in stock for an order line.",
        ),
        ActionSchema(
            "move",
            (("?r", "robot"), ("?from", "location"), ("?to", "location")),
            pre=(pos("robot_at", "?r", "?from"), pos("robot_ok", "?r")),
            add=(("robot_at", "?r", "?to"),),
            delete=(("robot_at", "?r", "?from"),),
            duration=_duration(cfg, "move"),
            resources=(robot,),
            description="Drive a robot from one location to another.",
        ),
        ActionSchema(
            "pick",
            (("?r", "robot"), ("?i", "item"), ("?l", "shelf"), ("?o", "order")),
            pre=(
                pos("robot_at", "?r", "?l"),
                pos("item_at", "?i", "?l"),
                pos("reserved", "?i", "?o"),
                pos("robot_ok", "?r"),
            ),
            add=(("holding", "?r", "?i"),),
            delete=(("item_at", "?i", "?l"),),
            guards=("W1", "W3"),
            num_effects=(NumEffect(("load", "?r"), "inc", 1),),
            duration=_duration(cfg, "pick"),
            resources=(robot,),
            rule_ids=("W1", "W3"),
            observes=("pick_outcome",),
            description="Pick a reserved item from a shelf onto the robot.",
        ),
        ActionSchema(
            "drop",
            (("?r", "robot"), ("?i", "item"), ("?s", "station"), ("?o", "order")),
            pre=(pos("robot_at", "?r", "?s"), pos("holding", "?r", "?i"), pos("reserved", "?i", "?o")),
            add=(("delivered", "?i", "?o"), ("item_at", "?i", "?s")),
            delete=(("holding", "?r", "?i"),),
            num_effects=(NumEffect(("load", "?r"), "dec", 1),),
            duration=_duration(cfg, "drop"),
            resources=(robot,),
            description="Hand an item over at a packing station, with a scan.",
        ),
        ActionSchema(
            "pack",
            (("?o", "order"), ("?s", "station")),
            pre=(pos("station_up", "?s"), neg("packed", "?o")),
            add=(("packed", "?o"),),
            guards=("W6",),
            duration=_duration(cfg, "pack"),
            rule_ids=("W6",),
            description="Pack every delivered line of an order.",
        ),
        ActionSchema(
            "verify",
            (("?o", "order"), ("?s", "station")),
            pre=(pos("packed", "?o"), pos("station_up", "?s")),
            add=(("verified", "?o"),),
            ledger_add=(("signed", "verification", "?o"),),
            duration=_duration(cfg, "verify"),
            description="Verify a packed order by scan and weight.",
        ),
        ActionSchema(
            "dispatch",
            (("?o", "order"),),
            pre=(pos("packed", "?o"),),
            add=(("dispatched", "?o"),),
            guards=("W5",),
            ledger_add=(("released", "shipment", "?o"),),
            duration=_duration(cfg, "dispatch"),
            rule_ids=("W5",),
            safety_relevant=True,
            description="Label and dispatch a verified order.",
        ),
    ]


TASKS = [
    TaskSchema("fulfil_order", (("?o", "order"),), goal=(pos("dispatched", "?o"),), owner_org="warehouse"),
    TaskSchema("fetch_all", (("?o", "order"),), repairable=False),
    TaskSchema("fetch_line", (("?i", "item"), ("?o", "order")), goal=(pos("delivered", "?i", "?o"),)),
    TaskSchema("ensure_reserved", (("?i", "item"), ("?o", "order")), goal=(pos("reserved", "?i", "?o"),)),
    TaskSchema("goto", (("?r", "robot"), ("?l", "location")), goal=(pos("robot_at", "?r", "?l"),)),
]


def _fetch_binder(state: State, b: Binding) -> Iterator[Binding]:
    """Robots that are working and have room, the item's shelf, an open station."""
    item = b["?i"]
    shelves = sorted(a[2] for a in state.facts_of("item_at") if a[1] == item)
    stations = sorted(a[1] for a in state.facts_of("station_up"))
    robots = sorted(a[1] for a in state.facts_of("robot_ok"))

    def load(r: str) -> float:
        value = state.fluent("load", r, default=0)
        assert isinstance(value, int | float)
        return float(value)

    for r in sorted(robots, key=lambda r: (load(r), r)):
        for shelf in shelves:
            for st in stations:
                yield {**b, "?r": r, "?l": shelf, "?s": st}


def methods() -> list[Method]:
    return [
        Method(
            "fulfil_order.m_standard",
            "fulfil_order",
            (("?o", "order"), ("?s", "station")),
            subtasks=(
                S("fetch_all", ("?o",)),
                S("pack", ("?o", "?s")),
                S("verify", ("?o", "?s")),
                S("dispatch", ("?o",)),
            ),
            order=Method.sequential(4),
            pre=(pos("station_up", "?s"),),
        ),
        Method("fetch_all.m_done", "fetch_all", (("?o", "order"),), guards=("W6",)),
        Method(
            "fetch_all.m_next",
            "fetch_all",
            (("?o", "order"), ("?i", "item")),
            subtasks=(S("fetch_line", ("?i", "?o")), S("fetch_all", ("?o",))),
            order=((0, 1),),
            pre=(pos("for_order", "?i", "?o"), neg("delivered", "?i", "?o")),
        ),
        Method(
            "fetch_line.m_robot",
            "fetch_line",
            (("?i", "item"), ("?o", "order"), ("?r", "robot"), ("?l", "shelf"), ("?s", "station")),
            subtasks=(
                S("ensure_reserved", ("?i", "?o")),
                S("goto", ("?r", "?l")),
                S("pick", ("?r", "?i", "?l", "?o")),
                S("goto", ("?r", "?s")),
                S("drop", ("?r", "?i", "?s", "?o")),
            ),
            # reservation and the drive to the shelf may overlap
            order=((0, 2), (1, 2), (2, 3), (3, 4)),
            binder=_fetch_binder,
        ),
        Method(
            "ensure_reserved.m_done",
            "ensure_reserved",
            (("?i", "item"), ("?o", "order")),
            pre=(pos("reserved", "?i", "?o"),),
        ),
        Method(
            "ensure_reserved.m_reserve",
            "ensure_reserved",
            (("?i", "item"), ("?o", "order")),
            subtasks=(S("reserve", ("?i", "?o")),),
        ),
        Method("goto.m_there", "goto", (("?r", "robot"), ("?l", "location")), pre=(pos("robot_at", "?r", "?l"),)),
        Method(
            "goto.m_move",
            "goto",
            (("?r", "robot"), ("?l", "location"), ("?from", "location")),
            subtasks=(S("move", ("?r", "?from", "?l")),),
            pre=(pos("robot_at", "?r", "?from"), neg("robot_at", "?r", "?l")),
        ),
    ]


def build_domain(cfg: WarehouseConfig) -> Domain:
    return Domain(
        "warehouse",
        TYPES,
        PREDICATES,
        actions(cfg),
        TASKS,
        methods(),
        RULES,
        params={"robot_capacity": cfg.robot_capacity},
    )


class Instance(BaseModel):
    seed: int
    state_facts: list[tuple[str, ...]]
    objects: dict[str, str]
    fluents: list[tuple[tuple[str, ...], float | int]]
    orders: list[str]

    def state(self) -> State:
        return State.build(self.objects, self.state_facts, dict(self.fluents))
