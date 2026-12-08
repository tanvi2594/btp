"""The failure certificate: proof that the symbolic ladder ran and failed on a gap.

Only the ladder builds certificates with every rung exhausted, and the LLM client
(M5) refuses any call without one. The certificate also tells the model what not to
repeat: every method and learned method tried with the precondition it failed, and
the search budget spent.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

RUNGS = ("planner", "learned", "reschedule", "search")


class MethodTried(BaseModel):
    method_id: str
    source: str
    reason: str
    failed_literal: str | None = None
    failed_rule: str | None = None


class RungRecord(BaseModel):
    rung: Literal["planner", "learned", "reschedule", "search"]
    outcome: Literal["failed", "not_applicable", "solved"]
    detail: str = ""
    nodes: int = 0
    wall_ms: float = 0.0
    candidates_validated: int = 0


class FailureCertificate(BaseModel):
    gap_id: str
    task_id: str
    task_name: str
    task_args: list[str]
    level: int  # 0 = the failing task, 1 = its parent, 2 = grandparent
    parent_chain: list[str]
    state_digest: str
    relevant_facts: list[list[str]] = Field(default_factory=list)
    methods_tried: list[MethodTried] = Field(default_factory=list)
    learned_tried: list[MethodTried] = Field(default_factory=list)
    rungs: list[RungRecord] = Field(default_factory=list)
    closure_size: int = 0

    @property
    def ladder_exhausted(self) -> bool:
        """True when all four rungs ran and none solved the gap."""
        seen: dict[str, str] = {r.rung: r.outcome for r in self.rungs}
        return all(seen.get(rung) in ("failed", "not_applicable") for rung in RUNGS)
