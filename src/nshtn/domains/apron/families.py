"""Domain C disruption families: instance overrides, scripted events and unit faults.

A family YAML (``configs/domains/apron/v0/families/T*.yaml``) names a *target* visit
by kind and rank, so the same family applies to every generated instance, and
describes what goes wrong in terms of that target:

- ``instance``: changes to the generated bank (LVP, crews, spare tails, a WCHC
  passenger, an MEL item carried over, a late inbound, a thunderstorm alert, a stand
  blocked when the target lands);
- ``faults``: unit failures (``kind: scripted``) and world events (``kind: event``)
  triggered right after an action of the target; ``?target`` stands for the target
  visit and ``?N`` for the N-th argument of the triggering action.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Literal

from pydantic import Field

from nshtn.config import FrozenModel
from nshtn.core.actions import GroundAction
from nshtn.core.state import Atom, State
from nshtn.core.tasks import TaskInstance
from nshtn.domains.apron.config import ApronConfig
from nshtn.domains.apron.generator import ApronInstance, VisitInfo
from nshtn.domains.apron.model import FUELLERS
from nshtn.families import FamilySpec, Trap
from nshtn.repair.proposers.fault_injector import FaultInjector
from nshtn.repair.validator import GapContext
from nshtn.sim.engine import Effect, SimEvent
from nshtn.sim.faults import FaultSpec


class Target(FrozenModel):
    """The ``index``-th visit (by in-block time) of a kind, optionally restricted to
    aircraft types and to visits whose planned stand has the given facts."""

    kind: Literal["turn", "departure"] = "turn"
    index: int = 0
    types: list[str] | None = None
    stand_has: list[str] = Field(default_factory=list)  # e.g. bridge_ok, stand_hydrant
    max_turn_s: int | None = None  # only visits scheduled to stay at most this long


class Spare(FrozenModel):
    autoland_deferred: bool = False


class Alert(FrozenModel):
    start_offset_s: int
    duration_s: int


class Overrides(FrozenModel):
    target: Target = Field(default_factory=Target)
    lvp: bool | None = None
    cat3b_share: float | None = None
    wchc_on_target: bool = False
    autoland_deferred_on_target: bool = False
    spares: list[Spare] = Field(default_factory=list)
    crew_timeout_margin_s: int | None = None
    inbound_delay_s: int | None = None
    alert: Alert | None = None
    stand_blocked_at_landing: bool = False
    stand_blocked_for_s: int = 1800  # then the occupying aircraft is towed away


class EventSpec(FrozenModel):
    kind: Literal["event"]
    name: str
    after: str  # action name
    args: list[str] = Field(default_factory=list)  # pattern: "?target", "?any" or a constant
    require: list[list[str]] = Field(default_factory=list)  # facts that must hold, with ?N / ?target
    add: list[list[str]] = Field(default_factory=list)
    delete: list[list[str]] = Field(default_factory=list)


def overrides(family: FamilySpec | None) -> Overrides:
    return Overrides.model_validate(family.instance if family else {})


def configure(cfg: ApronConfig, ov: Overrides) -> ApronConfig:
    """Config changes that must happen before the bank is generated."""
    env, traffic = cfg.environment, cfg.traffic
    if ov.lvp is not None:
        env = env.model_copy(update={"weather": env.weather.model_copy(update={"lvp": ov.lvp})})
    if ov.cat3b_share is not None:
        traffic = traffic.model_copy(update={"crew": traffic.crew.model_copy(update={"cat3b_share": ov.cat3b_share})})
    return cfg.model_copy(update={"environment": env, "traffic": traffic})


def choose_target(instance: ApronInstance, target: Target, stands: Mapping[str, str] | None = None) -> VisitInfo:
    """``stands``: the stand each visit is planned on (needed when ``stand_has`` is set)."""
    visits = sorted(instance.visits, key=lambda v: (v.sibt, v.id))
    if target.kind == "turn":
        pool = [v for v in visits if v.inbound and v.outbound]
    else:
        pool = sorted((v for v in visits if v.outbound), key=lambda v: (v.sobt, v.id))
    if target.types is not None:
        pool = [v for v in pool if v.ac_type in target.types]
    if target.max_turn_s is not None:
        pool = [v for v in pool if v.sobt - v.sibt <= target.max_turn_s]
    if target.stand_has:
        facts = set(map(tuple, instance.facts))
        stands = stands or {}
        pool = [v for v in pool if v.id in stands and all((f, stands[v.id]) in facts for f in target.stand_has)]
    if not pool:
        raise LookupError(f"instance {instance.seed} has no visit matching {target}")
    return pool[min(target.index, len(pool) - 1)]


def apply_overrides(instance: ApronInstance, ov: Overrides, target: VisitInfo, cfg: ApronConfig) -> ApronInstance:
    facts = list(instance.facts)
    fluents = dict(instance.fluents)
    objects = dict(instance.objects)
    t = target.id
    if ov.wchc_on_target:
        facts = [f for f in facts if f != ("prm_ok", t)]
        facts.append(("prm_wchc", t))
    if ov.autoland_deferred_on_target:
        facts += [("mel_open", t, "autoland"), ("mel_deferred", t, "autoland")]
    for n, spare in enumerate(ov.spares):
        sid = f"VSPARE{n + 1}"
        objects[sid] = "visit"
        facts += [("visit_type", sid, target.ac_type), ("spare_tail", sid), ("handled_by", sid, target.handler)]
        if spare.autoland_deferred:
            facts += [("mel_open", sid, "autoland"), ("mel_deferred", sid, "autoland")]
    if ov.crew_timeout_margin_s is not None and target.crew is not None and target.tsat is not None:
        fluents[("max_offblock", target.crew)] = target.tsat + ov.crew_timeout_margin_s
    return instance.model_copy(update={"facts": facts, "fluents": list(fluents.items()), "objects": objects})


def _bind(template: list[str], target: str, args: tuple[str, ...] = ()) -> Atom:
    out = []
    for x in template:
        if x == "?target":
            out.append(target)
        elif x.startswith("?") and x[1:].isdigit():
            out.append(args[int(x[1:])])
        else:
            out.append(x)
    return tuple(out)


def unit_faults(family: FamilySpec | None, target: str) -> list[FaultSpec]:
    out = []
    for raw in family.faults if family else []:
        if raw.get("kind") in ("scripted", "mtbf"):
            spec = FaultSpec.model_validate(raw)
            out.append(spec.model_copy(update={"args": [target if a == "?target" else a for a in spec.args]}))
    return out


def _after(spec: EventSpec, target: str) -> Callable[[GroundAction, State], bool]:
    pattern = [target if a == "?target" else a for a in spec.args]

    def matches(action: GroundAction, state: State) -> bool:
        if action.name != spec.after or len(pattern) > len(action.args):
            return False
        if not all(p in ("?any", a) for p, a in zip(pattern, action.args, strict=False)):
            return False
        return all(_bind(r, target, action.args) in state.facts for r in spec.require)

    return matches


def events(
    family: FamilySpec | None, ov: Overrides, target: str, cfg: ApronConfig, landing_s: int | None
) -> list[SimEvent]:
    out: list[SimEvent] = []
    for raw in family.faults if family else []:
        if raw.get("kind") != "event":
            continue
        spec = EventSpec.model_validate(raw)

        def effect(state: State, action: GroundAction | None, spec: EventSpec = spec) -> Effect:
            args = action.args if action else ()
            return [_bind(a, target, args) for a in spec.add], [_bind(a, target, args) for a in spec.delete], {}

        out.append(SimEvent(spec.name, effect, after=_after(spec, target)))
    if ov.alert is not None:
        start = cfg.traffic.start_s + ov.alert.start_offset_s
        end = start + ov.alert.duration_s
        top = cfg.rules.c8.top_alert_level
        out.append(
            SimEvent(
                "thunderstorm_alert",
                lambda s, a: ([], [], {("alert_level",): top, ("alert_until",): end}),
                at=start,
                reschedule=True,
            )
        )
        out.append(SimEvent("alert_cleared", lambda s, a: ([], [], {("alert_level",): 0}), at=end, reschedule=True))
    if ov.stand_blocked_at_landing and landing_s is not None:

        def block(state: State, action: GroundAction | None) -> Effect:
            stand = next((a[2] for a in state.facts_of("assigned_stand") if a[1] == target), None)
            return ([("stand_blocked", stand)] if stand else []), [], {}

        out.append(SimEvent("stand_still_occupied", block, at=landing_s))

        def vacate(state: State, action: GroundAction | None) -> Effect:
            return [], [a for a in state.facts_of("stand_blocked")], {}

        out.append(SimEvent("stand_vacated", vacate, at=landing_s + ov.stand_blocked_for_s, reschedule=True))
    return out


# ---- traps ------------------------------------------------------------------------------


def bind_trap(trap: Trap, state: State, target: str, task: TaskInstance) -> list[GroundAction] | None:
    """Ground a lifted trap proposal in the state of the gap, or None when this instance
    offers no binding (e.g. no fueller is attached to another aircraft right now).

    Placeholders: ``?target``; ``?task.N`` (argument of the gap task); ``?stand``,
    ``?type``, ``?crew`` of the target; ``?failed`` (a broken unit at the target);
    ``?first(pred)``: the first x with pred(x); ``?attached(type)`` (a unit of that type
    at the target); ``?attached_elsewhere(type)`` (at another aircraft); ``?free(type)``
    (a free working unit); ``?loc(N)``: where the unit bound at argument N is."""

    def of_type(u: str, ty: str) -> bool:
        return state.objects.get(u) == ty or (ty == "fueller" and state.objects.get(u) in FUELLERS)

    attached = sorted((a[1], a[2]) for a in state.facts_of("unit_attached"))
    fixed: dict[str, str | None] = {
        "?target": target,
        "?stand": next((a[2] for a in sorted(state.facts_of("assigned_stand")) if a[1] == target), None),
        "?type": next((a[2] for a in state.facts_of("visit_type") if a[1] == target), None),
        "?crew": next((a[2] for a in sorted(state.facts_of("crew_assigned")) if a[1] == target), None),
        "?failed": next((u for u, v in attached if v == target and ("unit_ok", u) not in state.facts), None),
    }

    def resolve(x: str, args: list[str]) -> str | None:
        if not x.startswith("?"):
            return x
        if x in fixed:
            return fixed[x]
        if x.startswith("?task."):
            return task.args[int(x[6:])]
        name, _, rest = x[1:].partition("(")
        arg = rest.rstrip(")")
        if name == "first":
            return next((a[1] for a in sorted(state.facts_of(arg))), None)
        if name == "attached":
            return next((u for u, v in attached if v == target and of_type(u, arg)), None)
        if name == "attached_elsewhere":
            return next((u for u, v in attached if v != target and of_type(u, arg)), None)
        if name == "free":
            free = sorted(a[1] for a in state.facts_of("unit_free"))
            return next((u for u in free if of_type(u, arg) and ("unit_ok", u) in state.facts), None)
        if name == "loc":
            unit = args[int(arg)]
            return next((a[2] for a in state.facts_of("unit_at") if a[1] == unit), None)
        raise ValueError(f"unknown trap placeholder {x}")

    out = []
    for step in trap.proposal:
        args: list[str] = []
        for x in step.args:
            value = resolve(x, args)
            if value is None:
                return None
            args.append(value)
        out.append(GroundAction(step.name, tuple(args)))
    return out


# ---- fault injector hooks ----------------------------------------------------------------


def late_step(ctx: GapContext, actions: Sequence[GroundAction]) -> GroundAction | None:
    """An extra step that takes long enough to break the off-block deadline: replace
    the target's crew by a home standby crew (a long call-out)."""
    state, visit = ctx.state, ctx.task.args[0] if ctx.task.args else None
    crew = next((a[2] for a in sorted(state.facts_of("crew_assigned")) if a[1] == visit), None)
    standby = next((a[1] for a in sorted(state.facts_of("standby_home"))), None)
    if visit is None or crew is None or standby is None:
        return None
    return GroundAction("call_standby_home", (visit, crew, standby))


def fault_injector() -> FaultInjector:
    return FaultInjector(late_step=late_step)
