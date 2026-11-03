"""Disruption-family metadata: what goes wrong, who should handle it, and the traps
(proposals that look plausible) each with the validator check that must reject it."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from nshtn.config import FrozenModel, load_config


class TrapAction(FrozenModel):
    name: str
    args: list[str]


class Trap(FrozenModel):
    name: str
    description: str = ""
    proposal: list[TrapAction] = Field(default_factory=list)  # lifted: "?x" bound per instance
    expect_check: int = Field(ge=1, le=10)


class FamilySpec(FrozenModel):
    id: str
    domain: Literal["lab", "warehouse", "apron"]
    description: str
    handled_by: Literal["planner", "llm", "mixed", "escalation"]
    analogue: list[str] = Field(default_factory=list)
    traps: list[Trap] = Field(default_factory=list)
    faults: list[dict[str, Any]] = Field(default_factory=list)  # schema fixed in M3/M4
    instance: dict[str, Any] = Field(default_factory=dict)


def load_family(path: Path) -> FamilySpec:
    return load_config(path, FamilySpec).cfg


def load_families(directory: Path) -> dict[str, FamilySpec]:
    families = [load_family(p) for p in sorted(directory.glob("*.yaml"))]
    return {f.id: f for f in families}
