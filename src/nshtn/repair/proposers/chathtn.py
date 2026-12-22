"""A planning-time gap filler in the manner of ChatHTN (Munoz-Avila et al., 2025), the
direct neuro-symbolic baseline.

ChatHTN runs an HTN planner and, when a compound task has no applicable method, asks a
language model for a decomposition into primitive actions. A symbolic verifier accepts the
answer if the actions are executable in order and achieve the task. Here the planner is this
project's planner over the whole remaining bank, replanned at each disruption; the model,
the local context and the number of attempts are those of the ladder's last rung. The
verifier is the operator model with the domain rules as preconditions (validator checks 1 to
6). What the baseline does not have is everything outside the operator model: the symbolic
ladder before the model is asked, and checks 7 to 10 (completed work and records, deadlines,
procedures, the rest of the plan).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from nshtn.core.planner import PlanFailure
from nshtn.llm.client import ChatClient, LLMSettings
from nshtn.llm.prompt import build_messages
from nshtn.repair.certificate import FailureCertificate, MethodTried
from nshtn.repair.proposal import Rejection
from nshtn.repair.proposers.base import RawProposal
from nshtn.repair.proposers.llm import LLMProposer
from nshtn.repair.validator import GapContext, ValidatorConfig

VERIFIER = ValidatorConfig(enabled=frozenset({1, 2, 3, 4, 5, 6}))

SYSTEM = """You help a hierarchical task network planner. It must accomplish a compound task for which it
has no applicable method. Decompose the task into a sequence of 1 to {k} primitive actions, chosen only from
the PERMITTED ACTIONS, whose arguments are only objects listed under OBJECTS (or constants shown in the state).
Variables such as ?v are placeholders you must replace with objects of the stated type.
The planner accepts your decomposition if every action's preconditions (and the rules listed with it) are true
when the action runs, and the task's goal holds after the last action.
Answer with one JSON object and nothing else:
{{"task_id": "<the task id>", "actions": [{{"name": "<action>", "args": ["<object>", ...]}}],
 "rationale": "<one sentence>"}}"""


class ChatHTNFiller(LLMProposer):
    name = "chathtn"

    def __init__(self, settings: LLMSettings, client: ChatClient | None = None, log_path: Path | None = None):
        super().__init__(settings, client, log_path)

    def fill(self, ctx: GapContext, gap: PlanFailure, feedback: list[Rejection]) -> list[RawProposal]:
        """One answer for the task the planner could not refine (none: the endpoint failed)."""
        blocked = blocked_certificate(ctx, gap)
        return self.ask(build_messages(ctx, blocked, feedback, self.settings.prompt, None, system=SYSTEM), 1)


def blocked_certificate(ctx: GapContext, gap: PlanFailure) -> FailureCertificate:
    """What the planner tried for the task it could not refine (no ladder: the baseline has none)."""
    return FailureCertificate(
        gap_id=ctx.task.id,
        task_id=ctx.task.id,
        task_name=ctx.task.name,
        task_args=list(ctx.task.args),
        level=0,
        parent_chain=[t.id for t in gap.parent_chain],
        state_digest="",
        methods_tried=[MethodTried(method_id=m.method_id, source=m.source, reason=m.reason) for m in gap.methods_tried],
    )


class ProposerFiller:
    """The same planning-time gap filler with another proposer in place of the language model
    (the learned policy, RL-1): one answer per call, the next call told the last rejection.
    Review item 8 of the paper draft: full replanning with access to the system's own proposer."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.name = f"chathtn-{getattr(inner, 'name', 'proposer')}"

    def __getattr__(self, attr: str) -> Any:  # the episode's counters (calls) are the inner proposer's
        return getattr(self.inner, attr)

    def fill(self, ctx: GapContext, gap: PlanFailure, feedback: list[Rejection]) -> list[RawProposal]:
        return list(self.inner.propose(ctx, feedback, 1, blocked_certificate(ctx, gap)))[:1]
