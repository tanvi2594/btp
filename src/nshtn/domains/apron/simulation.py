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
import functools
import itertools
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.planner import PartialOrderPlan, TaskNetwork, deorder, plan, transitive_reduction
from nshtn.core.state import FluentKey, FluentValue, State
from nshtn.core.tasks import TaskInstance
from nshtn.domains.apron import families as fam
from nshtn.domains.apron.config import ApronConfig
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.generator import ApronInstance, generate, network
from nshtn.domains.apron.model import FLEET_SUPPLIER, UNIT_FLEETS, ApronModel
from nshtn.domains.apron.rules import mars_conflict, unit_compatibility
from nshtn.families import FamilySpec
from nshtn.paths import domain_config_dir
from nshtn.repair.controller import RepairController
from nshtn.repair.proposal import Rejection
from nshtn.repair.proposers.base import Proposer
from nshtn.repair.settings import RepairSettings, load_repair_settings
from nshtn.retrieval.procedures import load_corpus
from nshtn.schedule.cpsat import Schedule, ScheduleSpec, SolverParams, SpanSpec, Window, orderable, solve
from nshtn.schedule.dispatch import dispatch
from nshtn.schedule.store import SolveStore
from nshtn.seeding import Streams
from nshtn.sim.engine import Engine, EpisodeResult, Fixed
from nshtn.sim.faults import FaultModel
from nshtn.timing import add as add_timing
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
    store: SolveStore | None = field(init=False)
    waived: set[str] = field(default_factory=set)  # flights past their off-block deadline (C10): failed
    calls: int = 0  # schedules built (the engine's and the validator's)
    cpu_s: float = 0.0  # time spent building them (volatile)
    # by id; the plan is kept with its edges, or a later plan could get a dead one's id and edges
    _plan_edges: dict[int, tuple[PartialOrderPlan, tuple[tuple[int, int, int], ...]]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.model = ApronModel(self.cfg)
        where = self.cfg.sim.schedule.store
        self.store = SolveStore(Path(where), repr(self.cfg.infrastructure)) if where else None

    def travel(self, a: str, b: str) -> int:
        return round(self.model.travel_s(a, b))

    def _edges(self, p: PartialOrderPlan) -> tuple[tuple[int, int, int], ...]:
        key = id(p)
        if key not in self._plan_edges:
            network_edges = {(i, s.index) for s in p.steps for i in s.after}
            causal = deorder(self.domain, p.actions(), ignore=UNIT_FACTS)
            reduced = transitive_reduction(len(p.steps), network_edges | causal)
            self._plan_edges[key] = p, tuple((i, j, 0) for i, j in sorted(reduced))
        return self._plan_edges[key][1]

    def _spans(self, actions: Mapping[int, GroundAction], belief: State, started: Mapping[int, int]) -> list[SpanSpec]:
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
                            candidates=self._candidates(belief, unit, visit, stand, keep=first in started),
                            from_arg=2,
                        )
                    )
        if open_:
            raise ValueError(f"units positioned but never released: {sorted(open_)}")
        return spans

    def _candidates(self, belief: State, unit: str, visit: str, stand: str, keep: bool) -> tuple[str, ...]:
        """Working, compatible units of the same fleet and supplier; the unit named in the
        plan stays a candidate only if its span has started (it is then fixed)."""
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
            and ("unit_ok", u) in belief.facts
            and unit_compatibility(self.cfg, belief, u, visit, stand) is None
        ]
        return tuple(sorted(set(found) | ({unit} if keep or not found else set())))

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
                if deadline is not None and visit not in self.waived:
                    deadlines[i] = deadline
                tobt = _num(belief, "tobt", visit)
                if tobt is not None:
                    targets[i] = (tobt, self.cfg.sim.schedule.delay_weight)
        # C8: while the top thunderstorm alert is in force, outdoor work that has not
        # started waits for the announced end of the alert (work in flight finishes)
        level, until = _num(belief, "alert_level") or 0, _num(belief, "alert_until")
        if level >= self.cfg.rules.c8.top_alert_level and until is not None:
            for i in steps:
                if i not in fixed.start and "C8" in self.domain.actions[actions[i].name].guards:
                    releases[i] = max(releases.get(i, until), until)
        edges += self._stand_edges(actions, belief, fixed.start)
        spans = self._spans(actions, belief, fixed.start)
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
            # a span whose positioning step has started keeps the unit named in that step
            fixed_unit={**fixed.units, **{sp.id: sp.unit for sp in spans if sp.first in fixed.start}},
            now=belief.time,
            horizon=belief.time + self.cfg.sim.schedule.horizon_s,
        )

    def _stand_edges(
        self, actions: Mapping[int, GroundAction], belief: State, started: Mapping[int, int]
    ) -> list[tuple[int, int, int]]:
        """C7 in the schedule: on each stand, an aircraft blocks in only after the one before
        it has pushed back, plus the stand buffer; the same for two stands that overlap (MARS).
        The order: an aircraft already on the stand first, then actual block-in times, then
        planned in-block times."""
        on: dict[str, dict[str, int]] = {}
        off: dict[str, dict[str, int]] = {}
        for i, a in actions.items():
            if a.name == "on_block":
                on.setdefault(a.args[1], {})[a.args[0]] = i
            elif a.name == "pushback":
                off.setdefault(a.args[2], {})[a.args[0]] = i
        buffer = self.cfg.rules.c7.stand_buffer_s
        edges: list[tuple[int, int, int]] = []

        def key(v: str, ons: dict[str, int]) -> tuple[bool, int, str]:
            if v not in ons:
                return (False, 0, v)
            return (True, started.get(ons[v], _num(belief, "sibt", v) or 0), v)

        stands = sorted(set(on) | set(off))
        for stand in stands:
            visits = set(on.get(stand, {})) | set(off.get(stand, {}))
            ons = on.get(stand, {})
            for prev, nxt in itertools.pairwise(sorted(visits, key=functools.partial(key, ons=ons))):
                if prev in off.get(stand, {}) and nxt in ons and ons[nxt] not in started:
                    edges.append((off[stand][prev], on[stand][nxt], buffer))
        for left, entered in itertools.permutations(stands, 2):
            if not mars_conflict(self.cfg, left, entered):
                continue
            for prev, pushback in off.get(left, {}).items():
                for nxt, block_in in on.get(entered, {}).items():
                    before = key(prev, on.get(left, {})) < key(nxt, on[entered])
                    if prev != nxt and before and block_in not in started:
                        edges.append((pushback, block_in, buffer))
        return edges

    def build(
        self, p: PartialOrderPlan, actions: Mapping[int, GroundAction], belief: State, fixed: Fixed
    ) -> tuple[ScheduleSpec, Schedule]:
        t0 = time.perf_counter()
        spec = self.spec(p, actions, belief, fixed)
        method = self.cfg.sim.schedule.method
        if method == "cpsat":
            params = SolverParams(
                seed=self.seed,
                deterministic_time=self.cfg.sim.schedule.deterministic_time,
                max_wall_s=self.cfg.sim.schedule.max_wall_s,
            )
            warm = self._warm(spec) if self.cfg.sim.schedule.warm_start else None
            key = self.store.key(spec, params, warm) if self.store else ""
            stored = self.store.get(key) if self.store else None
            if stored is not None:
                schedule, spent = stored
                t0 -= spent
            else:
                t1 = time.perf_counter()
                schedule = solve(spec, self.travel, params, warm)
                if self.store:
                    self.store.put(key, schedule, time.perf_counter() - t1)
        else:  # a greedy dispatch baseline (throughput comparison)
            schedule = dispatch(spec, self.travel, method, self.cfg.sim.schedule.jit_margin_s)
        self.calls += 1
        self.cpu_s += time.perf_counter() - t0
        add_timing("schedule", time.perf_counter() - t0)
        if schedule.ok and schedule.deadline_misses:
            # the best schedule still misses an off-block deadline (C10): hand over to the repair loop
            missed = sorted(
                f"{actions[i].args[0]} by {(late + 59) // 60} min" for i, late in schedule.deadline_misses.items()
            )
            schedule = dataclasses.replace(schedule, status=f"C10 off-block deadline missed: {', '.join(missed)}")
        return spec, schedule

    def orderable(self, p: PartialOrderPlan, actions: Mapping[int, GroundAction], belief: State, fixed: Fixed) -> bool:
        try:
            return orderable(self.spec(p, actions, belief, fixed))
        except ValueError:  # cannot be modelled for another reason: check 8 reports it
            return True

    def _warm(self, spec: ScheduleSpec) -> Schedule | None:
        """The better of two greedy schedules, for CP-SAT to start from."""
        margin = self.cfg.sim.schedule.jit_margin_s
        greedy = [s for m in ("fcfs", "jit") if (s := dispatch(spec, self.travel, m, margin)).ok]

        def cost(s: Schedule) -> tuple[int, int]:
            return sum(s.deadline_misses.values()), sum(s.lateness(spec).values())

        return min(greedy, key=cost, default=None)

    def waive(self, actions: Sequence[GroundAction]) -> list[str]:
        """C10: a flight that cannot leave by its off-block deadline counts as failed in the
        episode; its deadline is dropped so the rest of the bank can be scheduled."""
        given = sorted({a.args[0] for a in actions if a.name == "pushback"} - self.waived)
        self.waived |= set(given)
        return given

    def waiver(self, given: Sequence[str]) -> dict[FluentKey, FluentValue]:
        """What the world records when these flights' deadlines are given up (rule C10
        reads it: a failed flight still leaves, late, instead of stopping the bank)."""
        return {("c10_waived", v): True for v in given}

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


class ApronAdapter:
    """Ownership in Domain C: every step belongs to the tail visit it serves, and the
    owner's top task is that visit's turnaround. Spare tails have no turnaround: they
    enter a repair only through the visit whose flight they take over."""

    symmetric_types: tuple[str, ...] = ("unit", "engineer")  # interchangeable when their facts match
    # CP-SAT chooses the unit of every span that has not started and routes it (from_arg)
    routed: frozenset[str] = frozenset({"unit_at", "unit_free", "unit_ok"})

    def __init__(self, visits: Sequence[str], cfg: ApronConfig | None = None) -> None:
        self.visits = frozenset(visits)
        self.cfg = cfg

    def bank_network(self, state: State, owners: Sequence[str]) -> TaskNetwork:
        # operate_bank reaches only the visits still pending; a turnaround already opened
        # is added explicitly, or replanning would silently drop that aircraft
        begun = [v for v in owners if ("turn_open", v) in state.facts]
        # listed first and in plan order: the planner refines left to right, and these
        # aircraft are ahead in time (one may still hold the stand the next one needs)
        return TaskNetwork.parallel(*(self.owner_task(v) for v in begun), *network().items)

    def owner_of(self, action: GroundAction, state: State) -> str | None:
        return next((x for x in action.args if x in self.visits), None)

    def owner_task(self, owner: str) -> TaskInstance:
        return TaskInstance.of("turnaround", owner)

    def owners_in(self, actions: Sequence[GroundAction], state: State) -> set[str]:
        return {x for a in actions for x in a.args if x in self.visits}

    def route(self, state: State, action: GroundAction) -> State:
        # a unit sent to this aircraft has finished its job elsewhere first (C2's "one
        # aircraft at a time" is the scheduler's span constraint); it is remembered, and is
        # back at the other aircraft for that aircraft's steps, which really come before
        units = [x for x in action.args if state.objects.get(x) in UNIT_FLEETS]
        visit = self.owner_of(action, state)
        if not units or visit is None:
            return state
        add: list[tuple[str, ...]] = []
        delete: list[tuple[str, ...]] = []
        for u in units:
            back = ("rerouted", u, visit) in state.facts
            if action.name != "position_unit" and not back:
                continue
            away = [a for a in state.facts_of("unit_attached") if a[1] == u and a[2] != visit]
            delete += away
            add += [("rerouted", u, a[2]) for a in away]
            if back:
                delete.append(("rerouted", u, visit))
                if action.name != "position_unit":
                    add.append(("unit_attached", u, visit))
        return state.with_facts(add=add, delete=delete) if add or delete else state

    def _on_stand(self, state: State, visit: str, stand: str) -> list[tuple[str, str, str]]:
        """Other aircraft on this stand, or on one that cannot be used at the same time."""
        return [
            (p, v, s)
            for p, v, s in state.facts_of("ac_on_stand")
            if v != visit and (s == stand or (self.cfg is not None and mars_conflict(self.cfg, s, stand)))
        ]

    def vacated(self, state: State, owners: set[str]) -> State:
        here = {a[1] for a in state.facts_of("ac_on_stand")}
        due = [(a[1], a[2]) for a in state.facts_of("assigned_stand") if a[1] in owners - here]
        gone = [a for v, s in due for a in self._on_stand(state, v, s) if a[1] not in owners]
        return state.with_facts(add=[("stand_free", a[2]) for a in gone], delete=gone) if gone else state

    def waits(self, action: GroundAction, state: State) -> bool:
        return action.name == "on_block" and bool(self._on_stand(state, action.args[0], action.args[1]))

    def committed(self, action: GroundAction, state: State) -> bool:
        # a unit attached for work already done is still released, whatever is replanned
        return action.name == "release_unit" and ("unit_attached", *action.args) in state.facts

    def focus(self, task: TaskInstance, state: State) -> dict[str, frozenset[str]]:
        spares = {a[1] for a in state.facts_of("spare_tail")}
        return {"visit": frozenset({x for x in task.args if state.objects.get(x) == "visit"} | spares)}


@dataclass
class ApronEpisode:
    cfg: ApronConfig
    instance: ApronInstance
    plan: PartialOrderPlan
    result: EpisodeResult
    trace: EpisodeTrace
    target: str | None = None
    initial_gaps: tuple[str, ...] = ()
    schedule_calls: int = 0
    schedule_cpu_s: float = 0.0  # volatile

    def metrics(self) -> dict[str, Any]:
        """Off-block delay, TSAT compliance, A-CDM republishing and repairs."""
        res, inst = self.result, self.instance
        steps = {(a.name, a.args[0]): i for i, a in res.actions.items() if a.args}
        delays, compliant, updated = [], 0, 0
        c9 = self.cfg.rules.c9
        for v in inst.visits:
            if not v.outbound or ("pushback", v.id) not in steps:
                continue
            push, req = steps[("pushback", v.id)], steps.get(("request_startup", v.id))
            if push in res.started and v.tobt is not None:
                delays.append(res.started[push] - v.tobt)
            if req is not None and req in res.started and v.tsat is not None:
                compliant += v.tsat - c9.tsat_before_s <= res.started[req] <= v.tsat + c9.tsat_after_s
            updated += ("tsat", v.id) in res.published
        departures = sum(v.outbound for v in inst.visits)
        gone = {
            v.id
            for v in inst.visits
            if v.outbound and ("pushback", v.id) in steps and steps[("pushback", v.id)] in res.started
        }
        departed = len(gone)
        offblocks = [
            res.started[steps[("pushback", v.id)]]
            for v in inst.visits
            if v.outbound and ("pushback", v.id) in steps and steps[("pushback", v.id)] in res.started
        ]
        failed = {v for r in res.repairs if r.get("outcome") == "deadline_waived" for v in r["owners"]}
        return {
            "status": res.status,
            "departures": departures,
            "departed": departed,
            "offblock_delay_median_s": float(np.median(delays)) if delays else 0.0,
            "offblock_delay_max_s": max(delays, default=0),
            "offblock_delay_mean_s": float(np.mean(delays)) if delays else 0.0,
            # pushed back and not failed at the off-block deadline (C10)
            "departed_in_time": len(gone - failed),
            "on_time_share": sum(d <= 900 for d in delays) / max(1, departures),
            # last off-block from the start of the bank (truncated if the episode stopped)
            "last_offblock_s": (max(offblocks) - inst.start_s) if offblocks else 0,
            "schedule_calls": self.schedule_calls,
            "schedule_cpu_s": round(self.schedule_cpu_s, 3),
            "late_15min_share": sum(d > 900 for d in delays) / max(1, len(delays)),
            "tsat_original_compliance": compliant / max(1, departures),
            "tsat_updates": updated,
            "slot_revisions": sum(1 for k in res.published if k[0] == "ctot"),
            "reschedules": res.reschedules,
            "repairs": sum(r.get("outcome") != "deadline_waived" for r in res.repairs),
            "c10_failed": sorted(v for r in res.repairs if r.get("outcome") == "deadline_waived" for v in r["owners"]),
            "proposer_calls": res.proposer_calls,
            "llm_calls": res.llm_calls,
        }


_CORPUS: dict[int, Any] = {}


def procedures(domain: Domain, profile: str = "v0") -> Callable[[Sequence[GroundAction]], Rejection | None] | None:
    """Check 9 for the apron: the procedure corpus in the profile's config, if present."""
    path = domain_config_dir("apron") / profile / "procedures.yaml"
    if not path.exists():
        return None
    if id(domain) not in _CORPUS:
        _CORPUS[id(domain)] = load_corpus(path, domain)
    return _CORPUS[id(domain)].grounding_check


def run_episode(
    cfg: ApronConfig,
    seed: int,
    family: FamilySpec | None = None,
    domain: Domain | None = None,
    adjust_hidden: Callable[[ApronHidden], None] | None = None,
    proposer: Proposer | None = None,
    settings: RepairSettings | None = None,
    on_gap: Callable[[Any, TaskInstance], None] | None = None,
    repair_overrides: dict[str, Any] | None = None,
) -> ApronEpisode:
    """Generate, plan, schedule and simulate one bank under a family (T0 by default),
    with the repair loop watching. ``adjust_hidden`` may change the hidden truth before
    execution; ``proposer`` is the last rung of the ladder (none: stop safely there)."""
    domain = domain or build_domain(cfg)
    settings = settings or load_repair_settings()
    ov = fam.overrides(family)
    instance = generate(fam.configure(cfg, ov), seed)
    planner = cfg.environment.planner
    target = None
    if family is not None and family.id != "T0":
        stands: dict[str, str] = {v.id: v.stand for v in instance.visits if v.stand}
        if ov.target.stand_has:  # the target is chosen by its planned stand: plan the bank once to see
            first = plan(domain, instance.state(), network(), d_max=planner.d_max, node_budget=planner.node_budget)
            if first.plan is not None:
                stands |= {
                    s.action.args[0]: s.action.args[1] for s in first.plan.steps if s.action.name == "allocate_stand"
                }
        target = fam.choose_target(instance, ov.target, stands)
        instance = fam.apply_overrides(instance, ov, target, cfg)
    streams = Streams(seed)
    belief = instance.state()
    t_plan = time.perf_counter()
    planned = plan(domain, belief, network(), d_max=planner.d_max, node_budget=planner.node_budget, use_learned=False)
    if not planned.ok:
        # a gap already in the initial plan (e.g. an aircraft that cannot be dispatched):
        # plan around it; the lookahead stops at the first step that depends on it
        planned = plan(
            domain,
            belief,
            network(),
            d_max=planner.d_max,
            node_budget=planner.node_budget,
            assume_gaps=True,
            use_learned=False,
        )
    add_timing("plan_initial", time.perf_counter() - t_plan)
    if planned.plan is None:
        raise RuntimeError(f"initial plan failed for seed {seed}: {planned.failure}")
    family_id = family.id if family else "T0"
    trace = EpisodeTrace(
        episode_id=f"{family_id}-{seed}",
        meta={"family": family_id, "seed": seed, "profile": cfg.profile, "target": target.id if target else None},
    )
    gaps = tuple(g.task.id for g in planned.gaps if g.task is not None)
    trace.emit("plan", belief.time, steps=len(planned.plan), expansions=planned.expansions, gaps=list(gaps))
    faults = FaultModel(
        tuple(fam.unit_faults(family, target.id if target else "")),
        {fleet: h * 3600 for fleet, h in cfg.sim.mtbf_h.items()},
        streams,
    )
    hidden = ApronHidden(cfg, instance, streams)
    if target is not None and ov.inbound_delay_s is not None and target.id in hidden.inblock:
        # the delay is the family's, not the family's plus the random one; it becomes known
        # at landing (A-CDM milestone 6), as every actual in-block time does
        hidden.inblock[target.id] = target.sibt + ov.inbound_delay_s
    if adjust_hidden is not None:
        adjust_hidden(hidden)
    landing = hidden.inblock.get(target.id) if target is not None else None
    events = (
        fam.events(family, ov, target.id, cfg, None if landing is None else landing - cfg.traffic.taxi_in_s)
        if target is not None
        else []
    )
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
        events=events,
    )
    adapter = ApronAdapter([v.id for v in instance.visits], cfg)
    repair_cfg = settings.repair_config(
        planner.d_max, planner.node_budget, adapter.symmetric_types, procedures(domain, cfg.profile)
    )
    if repair_overrides:  # baselines and ablations (mode, naive) of the M8 campaign
        repair_cfg = dataclasses.replace(repair_cfg, **repair_overrides)
    controller = RepairController(domain, engine, adapter, repair_cfg, proposer, on_gap)
    result = controller.run()
    scheduler = engine.scheduler
    return ApronEpisode(
        cfg,
        instance,
        planned.plan,
        result,
        trace,
        target.id if target else None,
        gaps,
        schedule_calls=getattr(scheduler, "calls", 0),
        schedule_cpu_s=getattr(scheduler, "cpu_s", 0.0),
    )
