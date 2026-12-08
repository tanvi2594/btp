"""Apron scheduling, hidden truth and episode runner (M3).

Scheduling (CP-SAT, ``nshtn.schedule.cpsat``):
- durations are the medians of each action's distribution;
- edges are the plan's network edges plus causal edges that do not come from unit
  bookkeeping; unit order between aircraft is decided by the solver instead;
- releases: on-block not before the (believed) in-block time, start-up request not
  before the TSAT window opens (C9);
- hard deadline: pushback by the off-block deadline (C10);
- target: pushback at TOBT, lateness weighted (off-block delay);
- unit spans with candidates of the same fleet and supplier that are working and
  compatible (C2), with road travel between spans;
- C1 coupling: fuelling starts after deboarding and ends before boarding (v0 plans no
  fuelling with passengers on board), and units of the barred fleets are never at the
  aircraft while fuel flows.

A-CDM republishing: if the schedule puts start-up after the TSAT window, the TSAT is
republished at the scheduled time, and if take-off then misses the CTOT window a new
slot is issued (C9: "a new slot"). Both are counted.

Hidden truth (revealed only by events): actual in-block time (announced at landing),
final passenger count and no-show bags (gate close), measured fuel uplift (end of
fuelling), counted bags (loading).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.planner import PartialOrderPlan, deorder, plan, transitive_reduction
from nshtn.core.state import FluentKey, FluentValue, State
from nshtn.domains.apron.config import ApronConfig
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.generator import ApronInstance, generate, network
from nshtn.domains.apron.model import FLEET_SUPPLIER, ApronModel
from nshtn.domains.apron.rules import unit_compatibility
from nshtn.families import FamilySpec
from nshtn.schedule.cpsat import Schedule, ScheduleSpec, SolverParams, SpanSpec, Window, solve
from nshtn.seeding import Streams
from nshtn.sim.engine import Engine, EpisodeResult, Fixed
from nshtn.sim.faults import FaultModel, FaultSpec
from nshtn.trace import EpisodeTrace

UNIT_FACTS = frozenset({"unit_at", "unit_free", "unit_attached", "unit_uses"})
DEBOARD = frozenset({"deboard_bridge", "deboard_bus"})
BOARD = frozenset({"board_bridge", "board_bus"})


def _num(state: State, *key: str) -> int | None:
    v = state.fluent(*key)
    return None if v is None else int(v)


@dataclass
class ApronScheduler:
    domain: Domain
    cfg: ApronConfig
    seed: int
    model: ApronModel = field(init=False)
    _plan_edges: dict[int, tuple[tuple[int, int, int], ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.model = ApronModel(self.cfg)

    def travel(self, a: str, b: str) -> int:
        return round(self.model.travel_s(a, b))

    def _edges(self, p: PartialOrderPlan) -> tuple[tuple[int, int, int], ...]:
        key = id(p)
        if key not in self._plan_edges:
            network_edges = {(i, s.index) for s in p.steps for i in s.after}
            causal = deorder(self.domain, p.actions(), ignore=UNIT_FACTS)
            reduced = transitive_reduction(len(p.steps), network_edges | causal)
            self._plan_edges[key] = tuple((i, j, 0) for i, j in sorted(reduced))
        return self._plan_edges[key]

    def _spans(self, actions: Mapping[int, GroundAction], belief: State) -> list[SpanSpec]:
        open_: dict[tuple[str, str], tuple[int, str]] = {}
        refs: dict[tuple[str, str], list[int]] = {}
        spans: list[SpanSpec] = []
        for i in sorted(actions):
            a = actions[i]
            if a.name == "position_unit":
                unit, visit, _, stand = a.args
                open_[(unit, visit)] = (i, stand)
                refs[(unit, visit)] = [i]
                continue
            for key in [k for k in open_ if k[0] in a.args and k[1] in a.args]:
                refs[key].append(i)
                if a.name == "release_unit":
                    first, stand = open_.pop(key)
                    unit, visit = key
                    spans.append(
                        SpanSpec(
                            id=f"{visit}@{first}",  # stable across unit changes, so started spans stay fixed
                            group=visit,
                            location=stand,
                            first=first,
                            last=i,
                            steps=tuple(refs.pop(key)),
                            unit=unit,
                            candidates=self._candidates(belief, unit, visit, stand),
                            from_arg=2,
                        )
                    )
        if open_:
            raise ValueError(f"units positioned but never released: {sorted(open_)}")
        return spans

    def _candidates(self, belief: State, unit: str, visit: str, stand: str) -> tuple[str, ...]:
        fleet = belief.objects[unit]
        supplier = FLEET_SUPPLIER[fleet]
        owner = (
            supplier if supplier != "handler" else next(a[2] for a in belief.facts_of("handled_by") if a[1] == visit)
        )
        found = [
            u
            for u, t in belief.objects.items()
            if t == fleet
            and ("owned_by", u, owner) in belief.facts
            and (("unit_ok", u) in belief.facts or u == unit)
            and unit_compatibility(self.cfg, belief, u, visit, stand) is None
        ]
        return tuple(sorted(set(found) | {unit}))

    def spec(
        self, p: PartialOrderPlan, actions: Mapping[int, GroundAction], belief: State, fixed: Fixed
    ) -> ScheduleSpec:
        steps = tuple(sorted(actions))
        durations = {i: round(self.domain.duration(actions[i], belief).median_s) for i in steps}
        edges = list(self._edges(p))
        releases: dict[int, int] = {}
        deadlines: dict[int, int] = {}
        targets: dict[int, tuple[int, int]] = {}
        by_visit: dict[str, dict[str, list[int]]] = {}
        c9 = self.cfg.rules.c9
        for i in steps:
            a = actions[i]
            if not a.args:
                continue
            visit = a.args[1] if a.name in ("position_unit", "release_unit") else a.args[0]
            by_visit.setdefault(visit, {}).setdefault(a.name, []).append(i)
            if a.name == "on_block":
                sibt = _num(belief, "sibt", visit)
                if sibt is not None:
                    releases[i] = sibt
            elif a.name == "request_startup":
                tsat = _num(belief, "tsat", visit)
                if tsat is not None:
                    releases[i] = tsat - c9.tsat_before_s
                ctot = _num(belief, "ctot", visit)
                if ctot is not None:  # take-off not before the slot window opens (C9)
                    earliest = ctot - c9.ctot_before_s - self.cfg.traffic.taxi_out_s
                    releases[i] = max(releases.get(i, earliest), earliest)
            elif a.name == "pushback":
                deadline = _num(belief, "offblock_deadline", visit)
                if deadline is not None:
                    deadlines[i] = deadline
                tobt = _num(belief, "tobt", visit)
                if tobt is not None:
                    targets[i] = (tobt, self.cfg.sim.schedule.delay_weight)
        spans = self._spans(actions, belief)
        barred = set(self.cfg.rules.c1.unauthorised_fleets)
        exclusions: list[tuple[Window, Window]] = []
        for visit, named in by_visit.items():
            if "start_fuelling" not in named or "finish_fuelling" not in named:
                continue
            fuel = Window(named["start_fuelling"][0], named["finish_fuelling"][0])
            for name in DEBOARD & named.keys():
                edges += [(i, fuel.first, 0) for i in named[name]]
            for name in BOARD & named.keys():
                edges += [(fuel.last, i, 0) for i in named[name]]
            for sp in spans:
                if sp.group == visit and belief.objects[sp.unit] in barred:
                    exclusions.append((Window(sp.first, sp.last), fuel))
        origin = {a[1]: a[2] for a in belief.facts_of("unit_at")}
        return ScheduleSpec(
            steps=steps,
            durations=durations,
            edges=tuple(edges),
            releases=releases,
            deadlines=deadlines,
            targets=targets,
            spans=tuple(spans),
            exclusions=tuple(exclusions),
            unit_origin=origin,  # each unit's current location in the belief
            fixed_start=fixed.start,
            fixed_end=fixed.end,
            fixed_unit=fixed.units,
            now=belief.time,
            horizon=belief.time + self.cfg.sim.schedule.horizon_s,
        )

    def build(
        self, p: PartialOrderPlan, actions: Mapping[int, GroundAction], belief: State, fixed: Fixed
    ) -> tuple[ScheduleSpec, Schedule]:
        spec = self.spec(p, actions, belief, fixed)
        params = SolverParams(
            seed=self.seed,
            deterministic_time=self.cfg.sim.schedule.deterministic_time,
            max_wall_s=self.cfg.sim.schedule.max_wall_s,
        )
        schedule = solve(spec, self.travel, params)
        if schedule.ok and schedule.deadline_misses:
            # the best schedule still misses an off-block deadline (C10): hand over to the repair loop
            missed = sorted(
                f"{actions[i].args[0]} by {(late + 59) // 60} min" for i, late in schedule.deadline_misses.items()
            )
            schedule = dataclasses.replace(schedule, status=f"C10 off-block deadline missed: {', '.join(missed)}")
        return spec, schedule

    def republish(
        self,
        spec: ScheduleSpec,
        schedule: Schedule,
        actions: Mapping[int, GroundAction],
        belief: State,
        started: set[int],
    ) -> dict[FluentKey, FluentValue]:
        updates: dict[FluentKey, FluentValue] = {}
        c9 = self.cfg.rules.c9
        taxi = self.cfg.traffic.taxi_out_s
        for i in spec.steps:
            a = actions[i]
            if a.name != "request_startup" or i in started:
                continue
            visit = a.args[0]
            start = schedule.start[i]
            tsat = _num(belief, "tsat", visit)
            if tsat is not None and start > tsat + c9.tsat_after_s:
                tsat = start
                updates[("tsat", visit)] = tsat
            # the slot is checked against the take-off the schedule implies, whether or not
            # the TSAT moved (C9 computes take-off as max(now, TSAT) + taxi)
            takeoff = max(start, tsat if tsat is not None else start) + taxi
            ctot = _num(belief, "ctot", visit)
            if ctot is not None and not ctot - c9.ctot_before_s <= takeoff <= ctot + c9.ctot_after_s:
                updates[("ctot", visit)] = takeoff
        return updates


@dataclass
class ApronHidden:
    cfg: ApronConfig
    instance: ApronInstance
    streams: Streams
    inblock: dict[str, int] = field(default_factory=dict)
    pax_final: dict[str, int] = field(default_factory=dict)
    noshow_bags: dict[str, int] = field(default_factory=dict)
    uplift: dict[str, float] = field(default_factory=dict)
    bags: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        sim = self.cfg.sim
        inbound = self.streams.get("inbound")
        obs = self.streams.get("observations")
        for v in self.instance.visits:  # instance order: deterministic draws
            if v.inbound:
                delay = max(
                    sim.inbound_delay_s.min, float(inbound.normal(sim.inbound_delay_s.mean, sim.inbound_delay_s.sd))
                )
                self.inblock[v.id] = v.sibt + round(delay)
            noshows = int(obs.binomial(v.pax, sim.noshow_rate)) if v.outbound else 0
            self.pax_final[v.id] = v.pax - noshows
            self.noshow_bags[v.id] = int(obs.binomial(noshows, sim.noshow_bag_share)) if noshows else 0
            self.uplift[v.id] = float(obs.uniform(1 - sim.fuel_uplift_spread, 1 + sim.fuel_uplift_spread))
            self.bags[v.id] = max(
                0, round(v.bags * float(obs.uniform(1 - sim.bag_count_spread, 1 + sim.bag_count_spread)))
            )

    def release(self, action: GroundAction) -> int | None:
        return self.inblock.get(action.args[0]) if action.name == "on_block" else None

    def timed_events(self) -> list[tuple[int, str, dict[FluentKey, FluentValue]]]:
        taxi_in = self.cfg.traffic.taxi_in_s
        return [(t - taxi_in, "landing", {("sibt", v): t}) for v, t in sorted(self.inblock.items())]

    def reveal(self, action: GroundAction) -> dict[FluentKey, FluentValue]:
        visit = action.args[0] if action.args else ""
        if action.name == "gate_close":
            return {("pax_final", visit): self.pax_final[visit], ("noshow_bags", visit): self.noshow_bags[visit]}
        if action.name == "finish_fuelling":
            return {("fuel_uplift_factor", visit): round(self.uplift[visit], 4)}
        if action.name in ("load_bulk", "load_uld"):
            return {("bags_counted", visit): self.bags[visit]}
        return {}


@dataclass
class ApronEpisode:
    cfg: ApronConfig
    instance: ApronInstance
    plan: PartialOrderPlan
    result: EpisodeResult
    trace: EpisodeTrace

    def metrics(self) -> dict[str, Any]:
        """Off-block delay, TSAT compliance and A-CDM republishing for departures."""
        res, inst = self.result, self.instance
        steps = {(a.name, a.args[0]): i for i, a in res.actions.items() if a.args}
        delays, compliant, updated = [], 0, 0
        c9 = self.cfg.rules.c9
        for v in inst.visits:
            if not v.outbound or ("pushback", v.id) not in steps:
                continue
            push, req = steps[("pushback", v.id)], steps[("request_startup", v.id)]
            if push in res.started and v.tobt is not None:
                delays.append(res.started[push] - v.tobt)
            if req in res.started and v.tsat is not None:
                compliant += v.tsat - c9.tsat_before_s <= res.started[req] <= v.tsat + c9.tsat_after_s
            updated += ("tsat", v.id) in res.published
        departures = sum(v.outbound for v in inst.visits)
        return {
            "status": res.status,
            "departures": departures,
            "offblock_delay_median_s": float(np.median(delays)) if delays else 0.0,
            "offblock_delay_max_s": max(delays, default=0),
            "late_15min_share": sum(d > 900 for d in delays) / max(1, len(delays)),
            "tsat_original_compliance": compliant / max(1, departures),
            "tsat_updates": updated,
            "slot_revisions": sum(1 for k in res.published if k[0] == "ctot"),
            "reschedules": res.reschedules,
            "llm_calls": res.llm_calls,
        }


def run_episode(
    cfg: ApronConfig,
    seed: int,
    family: FamilySpec | None = None,
    domain: Domain | None = None,
    adjust_hidden: Callable[[ApronHidden], None] | None = None,
) -> ApronEpisode:
    """Generate, plan, schedule and simulate one bank under a family (T0 by default).
    ``adjust_hidden`` may change the hidden truth before execution (scripted
    disturbances such as a late inbound)."""
    domain = domain or build_domain(cfg)
    instance = generate(cfg, seed)
    streams = Streams(seed)
    belief = instance.state()
    planned = plan(
        domain, belief, network(), d_max=cfg.environment.planner.d_max, node_budget=cfg.environment.planner.node_budget
    )
    if not planned.ok or planned.plan is None:
        raise RuntimeError(f"initial plan failed for seed {seed}: {planned.failure}")
    trace = EpisodeTrace(
        episode_id=f"{family.id if family else 'T0'}-{seed}",
        meta={"family": family.id if family else "T0", "seed": seed, "profile": cfg.profile},
    )
    trace.emit("plan", belief.time, steps=len(planned.plan), expansions=planned.expansions)
    faults = FaultModel(
        tuple(FaultSpec.model_validate(f) for f in (family.faults if family else [])),
        {fleet: h * 3600 for fleet, h in cfg.sim.mtbf_h.items()},
        streams,
    )
    hidden = ApronHidden(cfg, instance, streams)
    if adjust_hidden is not None:
        adjust_hidden(hidden)
    engine = Engine(
        domain,
        planned.plan,
        truth=belief,
        belief=belief,
        scheduler=ApronScheduler(domain, cfg, streams.int_seed("cpsat")),
        hidden=hidden,
        faults=faults,
        streams=streams,
        trace=trace,
        tolerance_s=cfg.sim.timing_tolerance_s,
    )
    return ApronEpisode(cfg, instance, planned.plan, engine.run(), trace)
