"""Repair proposals and validator verdicts (pydantic, so they log and serialise as-is).

A proposal repairs one pinned task instance with a short sequence of ground actions.
It is data: nothing in it is ever executed except through the validator and the
simulator.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from nshtn.core.actions import GroundAction


class ProposedAction(BaseModel):
    name: str
    args: list[str] = Field(default_factory=list)
    cites: list[str] = Field(default_factory=list)  # procedure clause ids (check 9)

    def ground(self) -> GroundAction:
        return GroundAction(self.name, tuple(self.args))


class Proposal(BaseModel):
    task_id: str
    actions: list[ProposedAction]
    rationale: str = ""
    source: str = ""  # proposer or ladder rung that produced it

    def ground(self) -> list[GroundAction]:
        return [a.ground() for a in self.actions]

    @staticmethod
    def of(task_id: str, actions: list[GroundAction], source: str = "") -> Proposal:
        return Proposal(
            task_id=task_id, actions=[ProposedAction(name=a.name, args=list(a.args)) for a in actions], source=source
        )


class Rejection(BaseModel):
    check_id: int
    rule_id: str | None = None
    message: str
    offending_action: int | None = None  # index into the proposal's actions

    def feedback(self) -> str:
        """The reason sent back to a proposer for its next attempt."""
        where = f" at action {self.offending_action + 1}" if self.offending_action is not None else ""
        rule = f", rule {self.rule_id}" if self.rule_id else ""
        return f"check {self.check_id}{rule}{where}: {self.message}"


class Verdict(BaseModel):
    admitted: bool
    rejection: Rejection | None = None
    passed: list[int] = Field(default_factory=list)
    proposal: Proposal | None = None
    timings_ms: dict[int, float] = Field(default_factory=dict)  # volatile

    @property
    def first_failed_check(self) -> int | None:
        return self.rejection.check_id if self.rejection else None


def parse_proposal(raw: str | dict[str, Any] | Proposal) -> Proposal | str:
    """A Proposal, or the reason the input is not one (validator check 1)."""
    if isinstance(raw, Proposal):
        return raw
    data: Any = raw
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("```"):  # tolerate a fenced block, nothing else
            text = text.strip("`").removeprefix("json").strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            return f"not valid JSON: {exc.msg}"
    try:
        return Proposal.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        return f"not a proposal: {'.'.join(str(p) for p in first['loc'])}: {first['msg']}"
