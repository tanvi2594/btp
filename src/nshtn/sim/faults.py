"""Equipment failure injection: scripted faults from a family's YAML, and random
failures by mean time between failures (MTBF) while a unit works.

A fault strikes a unit during an action that uses it. The action stops at that
moment and the unit is no longer ``unit_ok``; recovery is the monitor's business.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from pydantic import Field

from nshtn.config import FrozenModel
from nshtn.core.actions import GroundAction
from nshtn.core.state import State
from nshtn.seeding import Streams

ANY = "?any"


class FaultSpec(FrozenModel):
    """``scripted``: fail the unit at argument ``unit_arg`` of the first action matching
    ``action`` and ``args`` (``?any`` matches anything) when ``progress`` of it has
    elapsed. ``mtbf``: random failures of every unit, by fleet."""

    kind: Literal["scripted", "mtbf"]
    action: str | None = None
    args: list[str] = Field(default_factory=list)
    unit_arg: int = 0
    progress: float = Field(default=0.5, ge=0.0, le=1.0)
    occurrence: int = 1  # the n-th matching action
    # extra facts changed when the unit fails; "?N" is the N-th argument of the action
    add: list[list[str]] = Field(default_factory=list)
    delete: list[list[str]] = Field(default_factory=list)


@dataclass(frozen=True)
class Fault:
    offset_s: int  # after the action's start
    unit: str
    cause: str
    add: tuple[tuple[str, ...], ...] = ()
    delete: tuple[tuple[str, ...], ...] = ()


def bind_atom(template: list[str], args: tuple[str, ...]) -> tuple[str, ...]:
    """Replace "?N" by the N-th action argument."""
    return tuple(args[int(x[1:])] if x.startswith("?") and x[1:].isdigit() else x for x in template)


@dataclass
class FaultModel:
    specs: tuple[FaultSpec, ...]
    mtbf_s: Mapping[str, float]  # fleet -> mean seconds between failures while working
    streams: Streams
    _seen: dict[int, int] = field(default_factory=dict)

    @property
    def mtbf_enabled(self) -> bool:
        return any(s.kind == "mtbf" for s in self.specs)

    def _matches(self, spec: FaultSpec, action: GroundAction) -> bool:
        if spec.action != action.name or len(spec.args) > len(action.args):
            return False
        return all(p in (ANY, a) for p, a in zip(spec.args, action.args, strict=False))

    def strike(self, action: GroundAction, duration_s: int, state: State) -> Fault | None:
        """Called once per started action, in dispatch order (deterministic)."""
        for k, spec in enumerate(self.specs):
            if spec.kind != "scripted" or not self._matches(spec, action):
                continue
            self._seen[k] = self._seen.get(k, 0) + 1
            if self._seen[k] == spec.occurrence:
                return Fault(
                    round(spec.progress * duration_s),
                    action.args[spec.unit_arg],
                    f"scripted fault {k}",
                    tuple(bind_atom(a, action.args) for a in spec.add),
                    tuple(bind_atom(a, action.args) for a in spec.delete),
                )
        if not self.mtbf_enabled:
            return None
        rng = self.streams.get("faults")
        for arg in action.args:
            fleet = state.objects.get(arg, "")
            if fleet in self.mtbf_s:
                t = float(rng.exponential(self.mtbf_s[fleet]))
                if t < duration_s:
                    return Fault(int(t), arg, f"random failure (MTBF {self.mtbf_s[fleet] / 3600:.0f} h)")
        return None
