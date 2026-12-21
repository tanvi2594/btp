"""Schedules stored by their exact problem.

CP-SAT on its deterministic limit is a function of the model, the seed and the limit: the
same problem gives the same schedule. Episodes of one bank under different families and arms
pose the same problems until they diverge, so a campaign can look a schedule up instead of
solving it again. An episode with the store is identical to one without it
(``scripts/campaign.py repeat`` runs episodes again with the store off and compares hashes).
The stored solver time counts as the schedule's cost either way.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import pickle
import tempfile
from collections.abc import Mapping
from dataclasses import fields
from pathlib import Path
from typing import Any

from nshtn.schedule.cpsat import Schedule, ScheduleSpec, SolverParams


def _plain(value: Any) -> Any:
    """Mappings as sorted pairs, so that equal problems have equal text."""
    return tuple(sorted(value.items())) if isinstance(value, Mapping) else value


class SolveStore:
    """``context``: what else the solve depends on (the road network behind ``travel``)."""

    def __init__(self, directory: Path, context: str) -> None:
        self.dir = directory
        self.context = context
        self.hits = 0

    def key(self, spec: ScheduleSpec, params: SolverParams, warm: Schedule | None) -> str:
        parts = [self.context, repr(params)]
        parts += [f"{f.name}={_plain(getattr(spec, f.name))!r}" for f in fields(spec)]
        if warm is not None:
            parts += [repr(_plain(x)) for x in (warm.start, warm.unit_of)]
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()

    def _path(self, key: str) -> Path:
        return self.dir / key[:2] / f"{key}.pkl"

    def get(self, key: str) -> tuple[Schedule, float] | None:
        """The schedule and the time it took to build, or None."""
        try:
            found: tuple[Schedule, float] = pickle.loads(self._path(key).read_bytes())
        except (OSError, EOFError, pickle.UnpicklingError):
            return None
        self.hits += 1
        return found

    def put(self, key: str, schedule: Schedule, seconds: float) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=path.parent)
        with os.fdopen(handle, "wb") as f:
            pickle.dump((schedule, seconds), f)
        try:
            os.replace(name, path)
        except OSError:  # another worker is writing or reading the same answer
            with contextlib.suppress(OSError):
                os.unlink(name)
