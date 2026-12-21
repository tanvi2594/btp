"""The trained policy as a proposer (the last rung, in place of the LLM or the oracle).

Each call returns up to ``per_call`` distinct repairs for the gap: the greedy one first,
then samples; a sequence already proposed for this gap is not proposed again. The ladder
validates every one with all checks, as it does for any proposer.
"""

from __future__ import annotations

import numpy as np

from nshtn.core.domain import Domain
from nshtn.repair.certificate import FailureCertificate
from nshtn.repair.proposal import Proposal, Rejection
from nshtn.repair.proposers.base import RawProposal
from nshtn.repair.validator import GapContext
from nshtn.rl.features import Featurizer
from nshtn.rl.policy import LinearPolicy


class RLProposer:
    name = "rl"

    def __init__(
        self,
        policy: LinearPolicy,
        domain: Domain,
        per_call: int = 4,
        seed: int = 0,
        max_tries: int = 40,
        featurizer: Featurizer | None = None,
    ) -> None:
        self.policy = policy
        self.fz = featurizer or Featurizer(domain)
        self.per_call = per_call
        self.rng = np.random.default_rng(seed)
        self.max_tries = max_tries
        self._tried: dict[str, set[tuple[str, ...]]] = {}
        self.calls = 0
        self.llm_calls = 0  # never an LLM: kept for the episode counters

    def propose(
        self, ctx: GapContext, feedback: list[Rejection], n: int, certificate: FailureCertificate | None
    ) -> list[RawProposal]:
        self.calls += 1
        info = self.fz.info_from_ctx(ctx)
        tried = self._tried.setdefault(f"{ctx.task.id}@{ctx.state.time}", set())
        out: list[RawProposal] = []
        for attempt in range(self.max_tries):
            traj = self.policy.rollout(self.fz, info, ctx.k_max, self.rng, greedy=not tried and attempt == 0)
            key = tuple(str(a) for a in traj.actions)
            if not traj.actions or key in tried:
                continue
            tried.add(key)
            out.append(Proposal.of(ctx.task.id, traj.actions, "rl"))
            if len(out) >= self.per_call:
                break
        return out
