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
and their units fixed. The LLM is never involved. Anything else that goes wrong (an
inapplicable action, a unit failure) stops the episode with a status for the repair
loop (M4).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import simpy

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.planner import PartialOrderPlan
from nshtn.core.state import FluentKey, FluentValue, State
from nshtn.repair.monitor import Outcome, classify_timing
from nshtn.schedule.cpsat import Schedule, ScheduleSpec, assign_units, dispatch_edges
from nshtn.seeding import Streams
from nshtn.sim.faults import FaultModel
from nshtn.trace import EpisodeTrace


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
    failed_step: int | None = None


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
        self.actions: dict[int, GroundAction] = {s.index: s.action for s in plan.steps}
        self.started: dict[int, int] = {}
        self.finished: dict[int, int] = {}
        self.reschedules = 0
        self.deviations = 0
        self.published: dict[FluentKey, list[FluentValue]] = {}
        self.stop_reason: str | None = None
        self._timing_retries: set[tuple[int, int]] = set()
        self.failed_step: int | None = None
        self.spec: ScheduleSpec
        self.schedule: Schedule
        self.preds: dict[int, list[tuple[int, int]]] = {}
        self.env = simpy.Environment(initial_time=truth.time)
        self.wake = self.env.event()

    # ---- scheduling -------------------------------------------------------------------

    def _fixed(self) -> Fixed:
        units: dict[str, str] = {}
        if hasattr(self, "spec"):
            for sp in self.spec.spans:
                if sp.first in self.started:
                    units[sp.id] = self.schedule.unit_of[sp.id]
        return Fixed(dict(self.started), dict(self.finished), units)

    def _schedule(self, why: str) -> bool:
        now = int(self.env.now)
        belief = self.belief.with_time(now)
        spec, schedule = self.scheduler.build(self.plan, self.actions, belief, self._fixed())
        self.trace.emit(
            "schedule",
            now,
            why=why,
            status=schedule.status,
            objective=schedule.objective,
            volatile={"wall_ms": schedule.wall_ms, "hit_wall_limit": schedule.hit_wall_limit},
        )
        if not schedule.ok:
            self._stop(f"no feasible schedule ({schedule.status}) after {why}")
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
        return True

    def _reschedule(self, why: str) -> None:
        self.deviations += 1
        if self.reschedules >= self.max_reschedules:
            self._stop("reschedule limit reached")
            return
        self.reschedules += 1
        self._schedule(why)

    # ---- dispatch ---------------------------------------------------------------------

    def _earliest(self, j: int) -> int | None:
        """Earliest time step j may start, or None while a predecessor is unfinished."""
        t = int(self.env.now)
        for i, lag in self.preds[j]:
            if i not in self.finished:
                return None
            t = max(t, self.finished[i] + lag)
        release = self.hidden.release(self.actions[j])
        t = max(t, self.spec.releases.get(j, t), release if release is not None else t)
        return t

    def _stop(self, reason: str, step: int | None = None) -> None:
        if self.stop_reason is None:
            self.stop_reason = reason
            self.failed_step = step
            self.trace.emit("stop", int(self.env.now), reason=reason, step=step)
        self._poke()

    def _poke(self) -> None:
        if not self.wake.triggered:
            self.wake.succeed()

    def _dispatcher(self) -> Any:
        env = self.env
        while self.stop_reason is None and len(self.finished) < len(self.actions):
            now = int(env.now)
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
                    env.process(self._run(j))
            if late:
                j = late[0]
                if (j, now) in self._timing_retries:
                    self._stop(f"{self.actions[j]} still breaks a timing rule after rescheduling", j)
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
            if not waiting and running == 0 and len(self.finished) < len(self.actions):
                self._stop("no step can start")
                break
            events = [self.wake]
            if waiting:
                events.append(env.timeout(min(waiting) - now))
            yield env.any_of(events)
            if self.wake.triggered:
                self.wake = env.event()

    def _timing_blocked(self, j: int, now: int) -> bool:
        """True if step j fails now only because of a temporal rule (TSAT window, slot,
        deadline). That is a timing deviation: reschedule, which republishes TSATs and
        slots, rather than execute or stop."""
        truth = self.truth.with_time(now)
        action = self.actions[j]
        if self.domain.applicable(truth, action).ok:
            return False
        return self.domain.applicable(truth, action, temporal=False).ok

    def _run(self, j: int) -> Any:
        env = self.env
        start = int(env.now)
        action = self.actions[j]
        self.truth = self.truth.with_time(start)
        app = self.domain.applicable(self.truth, action)
        if not app.ok:
            self.trace.emit("action_failed", start, step=j, action=str(action), reason=app.reason)
            self._stop(f"{action} not applicable: {app.reason}", j)
            return
        duration = self.domain.duration(action, self.belief).sample(self.rng)
        fault = self.faults.strike(action, duration, self.truth)
        if fault is not None and fault.offset_s < duration:
            yield env.timeout(fault.offset_s)
            failed = [("unit_ok", fault.unit)]
            self.truth = self.truth.with_facts(delete=failed)
            self.belief = self.belief.with_facts(delete=failed)
            self.trace.emit("unit_failed", int(env.now), step=j, action=str(action), unit=fault.unit, cause=fault.cause)
            self._stop(f"{fault.unit} failed during {action}", j)
            return
        yield env.timeout(duration)
        end = int(env.now)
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
        if self.stop_reason is None and len(self.finished) < len(self.actions):
            verdict = classify_timing(self.schedule.end[j], end, self.tolerance, f"{action} end")
            if verdict.outcome is Outcome.TIMING_DEVIATION:
                self.trace.emit("monitor", end, outcome=verdict.outcome.value, detail=verdict.detail)
                self._reschedule(verdict.detail)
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
        self.trace.emit(kind, int(self.env.now), updates=[[list(k), v] for k, v in updates.items()])
        if moved > self.tolerance and self.stop_reason is None and len(self.finished) < len(self.actions):
            verdict = classify_timing(0, int(moved), self.tolerance, kind)
            self.trace.emit("monitor", int(self.env.now), outcome=verdict.outcome.value, detail=verdict.detail)
            self._reschedule(verdict.detail)
        self._poke()

    def run(self) -> EpisodeResult:
        if self._schedule("initial schedule"):
            for t, kind, updates in self.hidden.timed_events():
                self.env.process(self._timed(t, kind, updates))
            self.env.process(self._dispatcher())
            self.env.run()
        status: Literal["completed", "stopped"] = "completed" if self.stop_reason is None else "stopped"
        self.trace.emit(
            "end",
            int(self.env.now),
            status=status,
            reason=self.stop_reason or "",
            reschedules=self.reschedules,
            llm_calls=0,
        )
        return EpisodeResult(
            status=status,
            reason=self.stop_reason or "",
            truth=self.truth.with_time(int(self.env.now)),
            belief=self.belief.with_time(int(self.env.now)),
            started=self.started,
            finished=self.finished,
            actions=self.actions,
            reschedules=self.reschedules,
            deviations=self.deviations,
            published=self.published,
            failed_step=self.failed_step,
        )
