"""A simple pre-departure sequencer (PLAN.md A18).

Departures are taken in order of their target take-off time (TOBT plus taxi-out, or
the CTOT for slot-controlled flights) and given the next free runway slot at the
configured departure rate. TSAT is the slot time minus taxi-out, never before TOBT.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Departure:
    visit: str
    tobt: int
    ctot: int | None = None


def sequence(departures: list[Departure], *, per_hour: int, taxi_out_s: int) -> dict[str, int]:
    if per_hour <= 0:
        raise ValueError("runway capacity must be positive")
    spacing = 3600 / per_hour

    def target(d: Departure) -> int:
        earliest = d.tobt + taxi_out_s
        return max(earliest, d.ctot) if d.ctot is not None else earliest

    tsat: dict[str, int] = {}
    last_takeoff: float | None = None
    for d in sorted(departures, key=lambda d: (target(d), d.visit)):
        takeoff = float(target(d))
        if last_takeoff is not None:
            takeoff = max(takeoff, last_takeoff + spacing)
        last_takeoff = takeoff
        tsat[d.visit] = max(d.tobt, round(takeoff) - taxi_out_s)
    return tsat
