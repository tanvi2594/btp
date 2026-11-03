"""Episode event log and its reproducibility hash.

The trace hash is the sha256 of the canonical JSON of every event, excluding each
event's ``volatile`` part (wall-clock times, latencies). Same seed and config must give
the same hash; model sampling is the one source this cannot control, and it is logged.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def _canonical(obj: Any) -> Any:
    if isinstance(obj, BaseModel):
        return _canonical(obj.model_dump(mode="python"))
    if is_dataclass(obj) and not isinstance(obj, type):
        return _canonical(asdict(obj))
    if isinstance(obj, Enum):
        return _canonical(obj.value)
    if isinstance(obj, Mapping):
        return {str(k): _canonical(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, set | frozenset):
        return sorted((_canonical(v) for v in obj), key=lambda v: json.dumps(v, sort_keys=True))
    if isinstance(obj, list | tuple):
        return [_canonical(v) for v in obj]
    if isinstance(obj, float):
        if obj != obj or obj in (float("inf"), float("-inf")):
            return repr(obj)
        return round(obj, 9)
    if obj is None or isinstance(obj, bool | int | str):
        return obj
    raise TypeError(f"cannot canonicalise {type(obj).__name__}")


def canonical_json(obj: Any) -> str:
    """Deterministic JSON: sorted keys, sets sorted, floats rounded to 1e-9."""
    return json.dumps(_canonical(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_of(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("ascii")).hexdigest()


class Event(BaseModel):
    seq: int
    t: int  # simulated time, seconds since 00:00 local
    kind: str
    data: dict[str, Any] = Field(default_factory=dict)
    volatile: dict[str, Any] = Field(default_factory=dict)  # excluded from the hash


class EpisodeTrace(BaseModel):
    episode_id: str
    meta: dict[str, Any] = Field(default_factory=dict)
    events: list[Event] = Field(default_factory=list)

    def emit(self, kind: str, t: int, volatile: dict[str, Any] | None = None, **data: Any) -> Event:
        event = Event(seq=len(self.events), t=t, kind=kind, data=data, volatile=volatile or {})
        self.events.append(event)
        return event

    def count(self, kind: str) -> int:
        return sum(1 for e in self.events if e.kind == kind)

    def trace_hash(self) -> str:
        return sha256_of({"meta": self.meta, "events": [(e.seq, e.t, e.kind, e.data) for e in self.events]})
