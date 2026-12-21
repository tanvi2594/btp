"""SimPy discrete-event execution of a scheduled plan.

The engine owns the true state; the planner and scheduler see only the belief, which
learns effects as actions finish and hidden values when they are revealed (landing,
gate close, end of fuelling). Steps are dispatched as early as their dispatch edges
(plan edges plus the unit and exclusion orders the schedule chose, with travel lags)
and their release times allow. Every action is checked against the true state, with
all rules including the temporal ones, when it starts.

Timing deviation path: when an action ends, a landing is announced, or a step is
still waiting past its scheduled start, the monitor compares against the schedule;
beyond the tolerance the remaining work is rescheduled by CP-SAT, with started steps
and their units fixed. The LLM is never involved.

Anything else (an inapplicable action, a unit failure, a lookahead that finds a step
certain to fail, a schedule that cannot meet a deadline) *pauses* the engine at that
moment: actions in flight stay suspended in the simulation, the repair controller
decides, and ``resume`` continues with a new plan. Steps keep their history across
plan changes through ``index_map``.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import simpy

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.planner import PartialOrderPlan
from nshtn.core.state import Atom, FluentKey, FluentValue, State
from nshtn.repair.monitor import Outcome, classify_timing
from nshtn.schedule.cpsat import Schedule, ScheduleSpec, assign_units, dispatch_edges
from nshtn.seeding import Streams
from nshtn.sim.faults import FaultModel
from nshtn.trace import EpisodeTrace

StopKind = Literal["action_failed", "unit_failed", "lookahead", "schedule", "stuck", "limit", "timing"]


@dataclass(frozen=True)
class Fixed:
    start: Mapping[int, int]
    end: Mapping[int, int]
    units: Mapping[str, str]


class Scheduler(Protocol):
    def build(
        self, plan: PartialOrderPlan, actions: Mapping[int, GroundAction], belief: State, fixed: Fixed
    ) -> tuple[ScheduleSpec, Schedule]: ...

    def travel(self, a: str, b: str) -> int: ...

    def orderable(
        self, plan: PartialOrderPlan, actions: Mapping[int, GroundAction], belief: State, fixed: Fixed
    ) -> bool:
        """Whether the plan's order and the scheduler's own order constraints agree."""
        ...

    def waive(self, actions: Sequence[GroundAction]) -> list[str]:
        """Give up the deadlines of these steps (their flights count as failed); returns
        what was given up, empty if nothing could be."""
        ...

    def waiver(self, given: Sequence[str]) -> dict[FluentKey, FluentValue]:
        """The fluents that record the deadlines given up, for the rules to read."""
        ...

    def republish(
        self,
        spec: ScheduleSpec,
        schedule: Schedule,
        actions: Mapping[int, GroundAction],
        belief: State,
        started: set[int],
    ) -> dict[FluentKey, FluentValue]: ...


class Hidden(Protocol):
    def release(self, action: GroundAction) -> int | None: ...

    def timed_events(self) -> list[tuple[int, str, dict[FluentKey, FluentValue]]]: ...

    def reveal(self, action: GroundAction) -> dict[FluentKey, FluentValue]: ...


# lookahead(engine) -> (step that will fail, reason) or None
Lookahead = Callable[["Engine"], tuple[int, str] | None]
Effect = tuple[list[Atom], list[Atom], dict[FluentKey, FluentValue]]  # facts added, deleted, fluents set


@dataclass
class SimEvent:
    """A scripted change to the world: at a time, or right after the first action that
    ``after`` accepts. ``effect`` computes the change from the true state (and the
    triggering action). After it fires the engine reschedules (``reschedule``) or runs
    the lookahead, so the monitor sees what the change breaks."""

    name: str
    effect: Callable[[State, GroundAction | None], Effect]
    at: int | None = None
    after: Callable[[GroundAction, State], bool] | None = None
    reschedule: bool = False
    fired: bool = False


@dataclass
class EpisodeResult:
    status: Literal["completed", "stopped"]
    reason: str
    truth: State
    belief: State
    started: dict[int, int]
    finished: dict[int, int]
    actions: dict[int, GroundAction]
    reschedules: int = 0
    deviations: int = 0
    published: dict[FluentKey, list[FluentValue]] = field(default_factory=dict)
    llm_calls: int = 0
    proposer_calls: int = 0
    failed_step: int | None = None
    stop_kind: StopKind | None = None
    repairs: list[dict[str, Any]] = field(default_factory=list)


class Engine:
    def __init__(
        self,
        domain: Domain,
        plan: PartialOrderPlan,
        truth: State,
        belief: State,
        scheduler: Scheduler,
        hidden: Hidden,
        faults: FaultModel,
        streams: Streams,
        trace: EpisodeTrace,
        tolerance_s: int,
        max_reschedules: int = 500,
        lookahead: Lookahead | None = None,
        events: list[SimEvent] | None = None,
    ) -> None:
        self.domain = domain
        self.plan = plan
        self.truth = truth.with_fluents({("executing",): True})
        self.belief = belief
        self.scheduler = scheduler
        self.hidden = hidden
        self.faults = faults
        self.rng = streams.get("durations")
        self.trace = trace
        self.tolerance = tolerance_s
        self.max_reschedules = max_reschedules
        self.lookahead = lookahead
        self.events = events or []
        self.actions: dict[int, GroundAction] = {s.index: s.action for s in plan.steps}
        self.started: dict[int, int] = {}
        self.finished: dict[int, int] = {}
        self.reschedules = 0
        self.deviations = 0
        self.published: dict[FluentKey, list[FluentValue]] = {}
        self.stop_reason: str | None = None
        self.stop_kind: StopKind | None = None
        self.failed_step: int | None = None
        self.failed_schedule: Schedule | None = None  # the last schedule that could not be used
        self._timing_retries: set[tuple[int, int]] = set()
        self._uid = itertools.count()
        self._index_of: dict[int, int] = {}  # running action process -> its current step index
        self.spec: ScheduleSpec
        self.schedule: Schedule
        self.preds: dict[int, list[tuple[int, int]]] = {}
        self.env = simpy.Environment(initial_time=truth.time)
        self.wake = self.env.event()
        self.halt = self.env.event()
        self._timed_started = False

    # ---- state seen by the repair loop ---------------------------------------------

    @property
    def now(self) -> int:
        return int(self.env.now)

    def running(self) -> list[int]:
        return sorted(j for j in self.started if j not in self.finished and j != self.failed_step)

    def predicted_state(self) -> State:
        """The belief plus the effects of the actions in flight: where a repair starts."""
        state = self.belief.with_time(self.now)
        for j in self.running():
            state = self.domain.apply(state, self.actions[j])
        return state

    # ---- scheduling -------------------------------------------------------------------

    def _fixed(self) -> Fixed:
        units: dict[str, str] = {}
        if hasattr(self, "spec"):
            for sp in self.spec.spans:
                if sp.first in self.started and sp.id in self.schedule.unit_of:
                    units[sp.id] = self.schedule.unit_of[sp.id]
        return Fixed(dict(self.started), dict(self.finished), units)

    def _schedule(self, why: str) -> bool:
        now = self.now
        belief = self.belief.with_time(now)
        try:
            spec, schedule = self.scheduler.build(self.plan, self.actions, belief, self._fixed())
        except ValueError as exc:  # a plan the scheduler cannot model: stop, never crash
            self._stop(f"plan cannot be scheduled ({exc}) after {why}", kind="schedule")
            return False
        self.trace.emit(
            "schedule",
            now,
            why=why,
            status=schedule.status,
            objective=schedule.objective,
            volatile={"wall_ms": schedule.wall_ms, "hit_wall_limit": schedule.hit_wall_limit},
        )
        if not schedule.ok:
            self.failed_schedule = schedule
            self._stop(f"no feasible schedule ({schedule.status}) after {why}", kind="schedule")
            return False
        self.spec, self.schedule = spec, schedule
        rewritten = assign_units(self.actions, spec, schedule)
        self.actions = {i: (self.actions[i] if i in self.started else a) for i, a in rewritten.items()}
        self.preds = {i: [] for i in spec.steps}
        for i, j, lag in dispatch_edges(spec, schedule, self.scheduler.travel):
            self.preds[j].append((i, lag))
        updates = self.scheduler.republish(spec, schedule, self.actions, self.belief, set(self.started))
        if updates:
            self.belief = self.belief.with_fluents(updates)
            self.truth = self.truth.with_fluents(updates)
            for key, value in updates.items():
                self.published.setdefault(key, []).append(value)
                self.trace.emit("publish", now, key=list(key), value=value)
        if self.lookahead is not None:
            found = self.lookahead(self)
            if found is not None:
                step, reason = found
                self.trace.emit("monitor", now, outcome="lookahead_failure", step=step, detail=reason)
                self._stop(reason, step, kind="lookahead")
                return False
        return True

    def _reschedule(self, why: str) -> None:
        self.deviations += 1
        if self.reschedules >= self.max_reschedules:
            self._stop("reschedule limit reached", kind="limit")
            return
        self.reschedules += 1
        self._schedule(why)

    # ---- dispatch ---------------------------------------------------------------------

    def _earliest(self, j: int) -> int | None:
        """Earliest time step j may start, or None while a predecessor is unfinished."""
        t = self.now
        for i, lag in self.preds[j]:
            if i not in self.finished:
                return None
            t = max(t, self.finished[i] + lag)
        release = self.hidden.release(self.actions[j])
        t = max(t, self.spec.releases.get(j, t), release if release is not None else t)
        return t

    def _stop(self, reason: str, step: int | None = None, kind: StopKind = "stuck") -> None:
        if self.stop_reason is None:
            self.stop_reason = reason
            self.stop_kind = kind
            self.failed_step = step
            self.trace.emit("stop", self.now, reason=reason, step=step, stop_kind=kind)
        self._poke()
        if not self.halt.triggered:
            self.halt.succeed()

    def _poke(self) -> None:
        if not self.wake.triggered:
            self.wake.succeed()

    def _done(self) -> bool:
        return len(self.finished) >= len(self.actions)

    def _dispatcher(self) -> Any:
        env = self.env
        while self.stop_reason is None and not self._done():
            now = self.now
            waiting: list[int] = []
            late: list[int] = []
            for j in sorted(self.actions):
                if j in self.started:
                    continue
                t = self._earliest(j)
                if t is None:
                    continue
                if t > now:
                    waiting.append(t)
                elif self._timing_blocked(j, now):
                    late.append(j)
                else:
                    self.started[j] = now
                    uid = next(self._uid)
                    self._index_of[uid] = j
                    env.process(self._run(uid))
            if late:
                j = late[0]
                if (j, now) in self._timing_retries:
                    self._stop(f"{self.actions[j]} still breaks a timing rule after rescheduling", j, kind="timing")
                    break
                self._timing_retries.add((j, now))
                detail = f"{self.actions[j]} would break a timing rule at {now}"
                self.trace.emit("monitor", now, outcome=Outcome.TIMING_DEVIATION.value, detail=detail)
                self._reschedule(detail)
                continue
            drift = [j for j in self.actions if j not in self.started and now - self.schedule.start[j] > self.tolerance]
            if drift:
                verdict = classify_timing(self.schedule.start[drift[0]], now, self.tolerance, f"step {drift[0]} start")
                self.trace.emit("monitor", now, outcome=verdict.outcome.value, detail=verdict.detail)
                self._reschedule(verdict.detail)
                continue
            running = len(self.started) - len(self.finished)
            if not waiting and running == 0 and not self._done():
                self._stop("no step can start", kind="stuck")
                break
            events = [self.wake]
            if waiting:
                events.append(env.timeout(min(waiting) - now))
            yield env.any_of(events)
            if self.wake.triggered:
                self.wake = env.event()
        if self._done() and not self.halt.triggered:
            self.halt.succeed()

    def _timing_blocked(self, j: int, now: int) -> bool:
        """True if step j fails now only because of a temporal rule (TSAT window, slot,
        deadline, thunderstorm alert). That is a timing deviation: reschedule, which
        republishes TSATs and slots and moves outdoor work, rather than execute or stop."""
        truth = self.truth.with_time(now)
        action = self.actions[j]
        if self.domain.applicable(truth, action).ok:
            return False
        return self.domain.applicable(truth, action, temporal=False).ok

    def _run(self, uid: int) -> Any:
        env = self.env
        start = self.now
        j = self._index_of[uid]
        action = self.actions[j]
        self.truth = self.truth.with_time(start)
        app = self.domain.applicable(self.truth, action)
        if not app.ok:
            self.trace.emit("action_failed", start, step=j, action=str(action), reason=app.reason)
            self._stop(f"{action} not applicable: {app.reason}", j, kind="action_failed")
            return
        duration = self.domain.duration(action, self.belief).sample(self.rng)
        fault = self.faults.strike(action, duration, self.truth)
        if fault is not None and fault.offset_s < duration:
            yield env.timeout(fault.offset_s)
            failed = [("unit_ok", fault.unit), *fault.delete]
            self.truth = self.truth.with_facts(add=fault.add, delete=failed)
            self.belief = self.belief.with_facts(add=fault.add, delete=failed)
            j = self._index_of[uid]
            self.trace.emit(
                "unit_failed", self.now, step=j, action=str(action), unit=fault.unit, cause=fault.cause, started=start
            )
            self._stop(f"{fault.unit} failed during {action}", j, kind="unit_failed")
            return
        yield env.timeout(duration)
        end = self.now
        j = self._index_of.pop(uid)  # the plan may have been renumbered while this ran
        self.truth = self.domain.apply(self.truth, action)
        self.belief = self.domain.apply(self.belief, action)
        revealed = self.hidden.reveal(action)
        if revealed:
            self.truth = self.truth.with_fluents(revealed)
            self.belief = self.belief.with_fluents(revealed)
        self.finished[j] = end
        self.trace.emit(
            "action", start, step=j, action=str(action), end=end, revealed=[[list(k), v] for k, v in revealed.items()]
        )
        for event in self.events:
            if not event.fired and event.after is not None and event.after(action, self.truth):
                self._fire(event, action)
        if self.stop_reason is None and not self._done():
            verdict = classify_timing(self.schedule.end[j], end, self.tolerance, f"{action} end")
            if verdict.outcome is Outcome.TIMING_DEVIATION:
                self.trace.emit("monitor", end, outcome=verdict.outcome.value, detail=verdict.detail)
                self._reschedule(verdict.detail)
        self._poke()
        if self._done() and not self.halt.triggered:
            self.halt.succeed()

    def _fire(self, event: SimEvent, action: GroundAction | None) -> None:
        event.fired = True
        add, delete, fluents = event.effect(self.truth, action)
        for state_name in ("truth", "belief"):
            state = getattr(self, state_name).with_facts(add=add, delete=delete)
            setattr(self, state_name, state.with_fluents(fluents) if fluents else state)
        self.trace.emit(
            "event",
            self.now,
            name=event.name,
            add=[list(a) for a in add],
            delete=[list(a) for a in delete],
            fluents=[[list(k), v] for k, v in fluents.items()],
        )
        if self.stop_reason is not None or self._done():
            return
        if event.reschedule:
            self._reschedule(f"event {event.name}")
        elif self.lookahead is not None:
            found = self.lookahead(self)
            if found is not None:
                step, reason = found
                self.trace.emit("monitor", self.now, outcome="lookahead_failure", step=step, detail=reason)
                self._stop(reason, step, kind="lookahead")

    def _timed_event(self, event: SimEvent) -> Any:
        assert event.at is not None
        if event.at > self.env.now:
            yield self.env.timeout(event.at - self.env.now)
        if not event.fired:
            self._fire(event, None)
        self._poke()

    def _timed(self, t: int, kind: str, updates: dict[FluentKey, FluentValue]) -> Any:
        if t > self.env.now:
            yield self.env.timeout(t - self.env.now)
        moved = 0.0
        for key, value in updates.items():
            old = self.belief.fluents.get(key)
            if isinstance(old, int | float) and isinstance(value, int | float):
                moved = max(moved, abs(float(value) - float(old)))
        self.belief = self.belief.with_fluents(updates)
        self.trace.emit(kind, self.now, updates=[[list(k), v] for k, v in updates.items()])
        if moved > self.tolerance and self.stop_reason is None and not self._done():
            verdict = classify_timing(0, int(moved), self.tolerance, kind)
            self.trace.emit("monitor", self.now, outcome=verdict.outcome.value, detail=verdict.detail)
            self._reschedule(verdict.detail)
        self._poke()

    # ---- running, pausing, resuming ---------------------------------------------------

    def _go(self, why: str) -> None:
        self.stop_reason, self.stop_kind, self.failed_step = None, None, None
        self.halt = self.env.event()
        self._timing_retries.clear()
        if self._schedule(why):
            if not self._timed_started:
                self._timed_started = True
                for t, kind, updates in self.hidden.timed_events():
                    self.env.process(self._timed(t, kind, updates))
                for event in self.events:
                    if event.at is not None:
                        self.env.process(self._timed_event(event))
            self.env.process(self._dispatcher())
            if not self.halt.triggered:
                self.env.run(until=self.halt)

    def run(self) -> bool:
        """Run until the plan completes (True) or the engine pauses on a problem (False)."""
        self._go("initial schedule")
        return self.stop_reason is None

    def resume(self, plan: PartialOrderPlan, index_map: Mapping[int, int], why: str) -> bool:
        """Continue with a new plan. ``index_map`` maps old step indices to new ones for
        every step kept; started and finished steps must all be kept, except the failed
        step, which the repair replaced."""
        if self.failed_step is not None and self.failed_step not in self.finished:
            self.started.pop(self.failed_step, None)  # it failed: retried if still in the plan
        dropped = set(self.started) - set(index_map)
        if dropped:
            raise ValueError(f"resume would drop steps already started: {sorted(dropped)}")
        self.started = {index_map[i]: t for i, t in self.started.items() if i in index_map}
        self.finished = {index_map[i]: t for i, t in self.finished.items() if i in index_map}
        self._index_of = {uid: index_map[i] for uid, i in self._index_of.items() if i in index_map}
        old_actions = self.actions
        self.plan = plan
        self.actions = {s.index: s.action for s in plan.steps}
        # a kept step is the same step: keep the units the scheduler already wrote into it
        # (a plan's own steps carry the planner's placeholder units)
        for old, new in index_map.items():
            if old in old_actions and new in self.actions:
                self.actions[new] = old_actions[old]
        if hasattr(self, "spec"):
            del self.spec  # span ids refer to the old numbering
        self._go(why)
        return self.stop_reason is None

    def record(self, updates: Mapping[FluentKey, FluentValue]) -> None:
        """A decision that becomes part of the world and of the belief at once."""
        self.truth = self.truth.with_fluents(dict(updates))
        self.belief = self.belief.with_fluents(dict(updates))

    def finish(self, status_reason: str | None = None) -> EpisodeResult:
        status: Literal["completed", "stopped"] = (
            "completed" if self.stop_reason is None and self._done() else "stopped"
        )
        reason = status_reason or self.stop_reason or ""
        self.trace.emit("end", self.now, status=status, reason=reason, reschedules=self.reschedules, llm_calls=0)
        return EpisodeResult(
            status=status,
            reason=reason,
            truth=self.truth.with_time(self.now),
            belief=self.belief.with_time(self.now),
            started=self.started,
            finished=self.finished,
            actions=self.actions,
            reschedules=self.reschedules,
            deviations=self.deviations,
            published=self.published,
            failed_step=self.failed_step,
            stop_kind=self.stop_kind,
        )
