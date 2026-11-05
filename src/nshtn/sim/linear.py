"""Plan executor without resources, failures or a timing model, used until the SimPy
engine and CP-SAT scheduler (M3).

Steps run in the plan's progression order. Each starts when its predecessors (plan
edges) have finished, and its duration is drawn from the ``durations`` stream. Every
action is checked against the state before it is applied, but only for the
non-temporal rules and with the clock left at the plan's start: without release times
(TSAT windows, slots) and resource calendars the start times here are not a schedule,
so they go into the trace only. Timing (C5 duty at off-block, C9, C10) is checked by
the scheduler and the SimPy engine.
"""

from __future__ import annotations

from dataclasses import dataclass

from nshtn.core.domain import Domain
from nshtn.core.planner import PartialOrderPlan
from nshtn.core.state import State
from nshtn.seeding import Streams
from nshtn.trace import EpisodeTrace


@dataclass(frozen=True)
class ExecResult:
    ok: bool
    final_state: State
    makespan_s: int
    failed_step: int | None = None
    reason: str = ""


def execute_linear(
    domain: Domain, state: State, plan: PartialOrderPlan, streams: Streams, trace: EpisodeTrace
) -> ExecResult:
    rng = streams.get("durations")
    preds: dict[int, list[int]] = {s.index: [] for s in plan.steps}
    for i, j in plan.edges:
        preds[j].append(i)
    end: dict[int, int] = {}
    start_time = state.time
    for step in plan.steps:
        start = max((end[p] for p in preds[step.index]), default=start_time)
        app = domain.applicable(state, step.action, temporal=False)
        if not app.ok:
            trace.emit("action_failed", start, step=step.index, action=str(step.action), reason=app.reason)
            return ExecResult(False, state, max(end.values(), default=start_time) - start_time, step.index, app.reason)
        duration = domain.duration(step.action, state).sample(rng)
        end[step.index] = start + duration
        state = domain.apply(state, step.action)
        trace.emit("action", start, step=step.index, action=str(step.action), end=end[step.index], task=step.parent)
    finish = max(end.values(), default=start_time)
    return ExecResult(True, state.with_time(finish), finish - start_time)
