"""Deterministic scripted proposer for tests: returns fixed proposals per task name.

Scripts are lifted: ``?task.N`` in an argument is replaced by the task's N-th argument
(0-based), so one script serves every instance of a task.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from nshtn.core.actions import GroundAction
from nshtn.repair.certificate import FailureCertificate
from nshtn.repair.proposal import Proposal, Rejection
from nshtn.repair.proposers.base import RawProposal
from nshtn.repair.validator import GapContext

Script = Sequence[tuple[str, Sequence[str]]] | Callable[[GapContext], Sequence[GroundAction]]


def _bind(arg: str, ctx: GapContext) -> str:
    if arg.startswith("?task."):
        return ctx.task.args[int(arg.removeprefix("?task."))]
    return arg


class StubProposer:
    name = "stub"

    def __init__(self, scripts: Mapping[str, Sequence[Script]]) -> None:
        self.scripts = scripts  # task name -> proposals tried in order, one per attempt
        self.calls = 0

    def propose(
        self, ctx: GapContext, feedback: list[Rejection], n: int, certificate: FailureCertificate | None
    ) -> list[RawProposal]:
        self.calls += 1
        options = self.scripts.get(ctx.task.name, ())
        attempt = len(feedback) // max(1, n)
        out: list[RawProposal] = []
        for script in list(options)[attempt * n : attempt * n + n]:
            if callable(script):
                actions = list(script(ctx))
            else:
                actions = [GroundAction(name, tuple(_bind(a, ctx) for a in args)) for name, args in script]
            out.append(Proposal.of(ctx.task.id, actions, source=self.name))
        return out
