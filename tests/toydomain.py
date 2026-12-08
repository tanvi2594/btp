"""A small road-network domain for planner unit tests.

Things drive between places on one-way roads, then get painted and sealed at the
shop. ``deliver`` is recursive (depth bound, backtracking over the intermediate
place); ``tow`` is a repair-only action no encoded method uses (learned methods);
``seal`` carries a temporal guard (planning with temporal=False).
"""

from __future__ import annotations

from nshtn.core.actions import ActionSchema, GroundAction, NumEffect
from nshtn.core.domain import Domain
from nshtn.core.methods import Method
from nshtn.core.methods import SubtaskTemplate as S
from nshtn.core.rules import RuleContext, RuleRegistry
from nshtn.core.state import Predicate, Role, State, TypeDef, pos
from nshtn.core.tasks import TaskSchema

RULES = RuleRegistry("toy")


@RULES.rule("T1", checks=(8,), temporal=True)
def t1_deadline(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Sealing must happen before the deadline."""
    clock = state.fluent("clock", default=0)
    assert isinstance(clock, int | float)
    return None if clock <= ctx.params["deadline"] else f"clock {clock} past deadline {ctx.params['deadline']}"


@RULES.rule("G1", checks=(5,))
def g1_ink(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Stamping needs ink."""
    ink = state.fluent("ink", default=0)
    assert isinstance(ink, int | float)
    return None if ink > 0 else "out of ink"


TYPES = [TypeDef("object"), TypeDef("thing", "object"), TypeDef("place", "object")]
PREDICATES = [
    Predicate("at", ("thing", "place"), Role.LOCATION),
    Predicate("road", ("place", "place"), Role.OTHER),
    Predicate("painted", ("thing",), Role.OTHER),
    Predicate("sealed", ("thing",), Role.CERTIFICATE, protected=True),
    Predicate("stamped", ("thing",), Role.CERTIFICATE),
]
ACTIONS = [
    ActionSchema(
        "go",
        (("?t", "thing"), ("?a", "place"), ("?b", "place")),
        pre=(pos("at", "?t", "?a"), pos("road", "?a", "?b")),
        add=(("at", "?t", "?b"),),
        delete=(("at", "?t", "?a"),),
    ),
    ActionSchema(
        "tow",
        (("?t", "thing"), ("?a", "place"), ("?b", "place")),
        pre=(pos("at", "?t", "?a"),),
        add=(("at", "?t", "?b"),),
        delete=(("at", "?t", "?a"),),
        repair_only=True,
    ),
    ActionSchema("paint", (("?t", "thing"),), pre=(pos("at", "?t", "shop"),), add=(("painted", "?t"),)),
    ActionSchema("seal", (("?t", "thing"),), pre=(pos("painted", "?t"),), add=(("sealed", "?t"),), guards=("T1",)),
    ActionSchema(
        "stamp",
        (("?t", "thing"),),
        pre=(pos("sealed", "?t"),),
        add=(("stamped", "?t"),),
        guards=("G1",),
        num_effects=(NumEffect(("ink",), "dec", 1),),
    ),
]
TASKS = [
    TaskSchema("finish", (("?t", "thing"),), goal=(pos("sealed", "?t"),)),
    TaskSchema("deliver", (("?t", "thing"), ("?p", "place")), goal=(pos("at", "?t", "?p"),)),
]
METHODS = [
    Method(
        "finish.m",
        "finish",
        (("?t", "thing"),),
        subtasks=(S("deliver", ("?t", "shop")), S("paint", ("?t",)), S("seal", ("?t",))),
        order=Method.sequential(3),
    ),
    Method("deliver.m_here", "deliver", (("?t", "thing"), ("?p", "place")), pre=(pos("at", "?t", "?p"),)),
    Method(
        "deliver.m_road",
        "deliver",
        (("?t", "thing"), ("?p", "place"), ("?from", "place")),
        subtasks=(S("go", ("?t", "?from", "?p")),),
        pre=(pos("at", "?t", "?from"), pos("road", "?from", "?p")),
    ),
    Method(
        "deliver.m_via",
        "deliver",
        (("?t", "thing"), ("?p", "place"), ("?from", "place"), ("?mid", "place")),
        subtasks=(S("go", ("?t", "?from", "?mid")), S("deliver", ("?t", "?p"))),
        order=((0, 1),),
        pre=(pos("at", "?t", "?from"), pos("road", "?from", "?mid")),
    ),
]


def build(deadline: int = 100) -> Domain:
    return Domain("toy", TYPES, PREDICATES, ACTIONS, TASKS, METHODS, RULES, params={"deadline": deadline})


def world(things: dict[str, str], roads: list[tuple[str, str]], **fluents: int) -> State:
    places = {p for road in roads for p in road} | set(things.values()) | {"shop"}
    objects = {p: "place" for p in places} | {t: "thing" for t in things}
    facts = [("at", t, p) for t, p in things.items()] + [("road", a, b) for a, b in roads]
    return State.build(objects, facts, {(k,): v for k, v in fluents.items()})


# ---- repair variant: no free tow; a winch works only at tow points --------------------

REPAIR_PREDICATES = [*PREDICATES, Predicate("tow_point", ("place",), Role.RESOURCE)]
THING_FROM_TO = (("?t", "thing"), ("?a", "place"), ("?b", "place"))
REPAIR_ACTIONS = [
    *(a for a in ACTIONS if a.name != "tow"),
    ActionSchema(
        "winch",
        THING_FROM_TO,
        pre=(pos("at", "?t", "?a"), pos("tow_point", "?a")),
        add=(("at", "?t", "?b"),),
        delete=(("at", "?t", "?a"),),
        repair_only=True,
        description="Winch a thing from a tow point to any place.",
    ),
    ActionSchema(  # undoes protected work (check 7)
        "unseal", (("?t", "thing"),), pre=(pos("sealed", "?t"),), delete=(("sealed", "?t"),), repair_only=True
    ),
    ActionSchema(  # burns the clock: later sealing misses its deadline (check 10)
        "dawdle",
        (("?t", "thing"),),
        pre=(pos("at", "?t", "shop"),),
        add=(("at", "?t", "shop"),),
        num_effects=(NumEffect(("clock",), "inc", 1000),),
        repair_only=True,
    ),
    ActionSchema(  # takes long: the temporal check (check 8) rejects any repair using it
        "wait", (("?t", "thing"),), pre=(pos("at", "?t", "shop"),), add=(("painted", "?t"),), repair_only=True
    ),
]


def build_repair(deadline: int = 100) -> Domain:
    return Domain(
        "toy_repair", TYPES, REPAIR_PREDICATES, REPAIR_ACTIONS, TASKS, METHODS, RULES, params={"deadline": deadline}
    )
