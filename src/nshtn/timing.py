"""Wall-clock timings of the parts of an episode, for the cost breakdown (technical revision).

A process-wide accumulator: ``timed("check_10")`` adds the time spent in a block and counts the
calls. Timings are recorded, never used: no decision depends on them, so episodes stay
deterministic. Nested blocks are counted in each of their names (planning inside check 10 counts
in both), so the names are read as "time spent in", not as a partition of the episode.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager

_TOTALS: dict[str, list[float]] = {}


@contextmanager
def timed(name: str) -> Iterator[None]:
    t0 = time.perf_counter()
    try:
        yield
    finally:
        add(name, time.perf_counter() - t0)


def add(name: str, seconds: float, calls: int = 1) -> None:
    entry = _TOTALS.setdefault(name, [0.0, 0])
    entry[0] += seconds
    entry[1] += calls


def reset() -> None:
    _TOTALS.clear()


def snapshot() -> dict[str, list[float]]:
    """{name: [seconds, calls]}, seconds rounded to the millisecond."""
    return {k: [round(v[0], 3), int(v[1])] for k, v in sorted(_TOTALS.items())}
