"""Proposer interface. A proposer suggests repairs for one gap; the validator decides."""

from __future__ import annotations

from typing import Protocol

from nshtn.repair.certificate import FailureCertificate
from nshtn.repair.proposal import Proposal, Rejection
from nshtn.repair.validator import GapContext

RawProposal = str | Proposal


class Proposer(Protocol):
    name: str

    def propose(
        self,
        ctx: GapContext,
        feedback: list[Rejection],
        n: int,
        certificate: FailureCertificate | None,
    ) -> list[RawProposal]:
        """Up to ``n`` candidate repairs for ``ctx.task``; ``feedback`` holds the
        rejections of earlier attempts on this gap, most recent last."""
        ...
