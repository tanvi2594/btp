"""Execution monitor: sorts every observed outcome into one of five cases.

- EXPECTED: facts as predicted, timing within tolerance.
- TIMING_DEVIATION: facts as predicted, timing off by more than the tolerance;
  handled by a CP-SAT reschedule, never by the LLM.
- NEW_BRANCH: an observation selects another encoded method branch; replan.
- ENCODED_ALTERNATIVE: a failure that the method library can work around; replan.
- METHOD_GAP: replanning finds a task no method can refine; symbolic ladder, then
  the LLM only if the ladder fails.

M3 implements the timing cases; the other three arrive with the validator in M4.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Outcome(StrEnum):
    EXPECTED = "expected"
    NEW_BRANCH = "new_branch"
    ENCODED_ALTERNATIVE = "encoded_alternative"
    TIMING_DEVIATION = "timing_deviation"
    METHOD_GAP = "method_gap"


@dataclass(frozen=True)
class MonitorVerdict:
    outcome: Outcome
    detail: str = ""
    deviation_s: int = 0


def classify_timing(scheduled: int, actual: int, tolerance_s: int, what: str = "") -> MonitorVerdict:
    """Compare an observed time with the schedule (end of an action, a landing, or a
    step still not started past its scheduled start)."""
    deviation = actual - scheduled
    if abs(deviation) > tolerance_s:
        return MonitorVerdict(Outcome.TIMING_DEVIATION, f"{what} {deviation:+d} s against the schedule", deviation)
    return MonitorVerdict(Outcome.EXPECTED, what, deviation)
