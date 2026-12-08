"""Search-based proposers.

``SearchProposer`` searches the candidate set C(t) within a budget (the same search
ladder rung 4 runs; as a proposer it is the "search at the LLM's budget" baseline).
``ReferenceProposer`` searches the whole action library with a large budget: the
exhaustive reference that checks every disruption family is repairable at all.
"""

from __future__ import annotations

from collections.abc import Iterable

from nshtn.repair.certificate import FailureCertificate
from nshtn.repair.proposal import Proposal, Rejection
from nshtn.repair.proposers.base import RawProposal
from nshtn.repair.search import SearchConfig, search_repairs
from nshtn.repair.validator import GapContext


class SearchProposer:
    name = "search"

    def __init__(self, cfg: SearchConfig, symmetric_types: Iterable[str] = (), library: bool = False) -> None:
        self.cfg = cfg
        self.symmetric_types = tuple(symmetric_types)
        self.library = library
        self.calls = 0
        self.last_nodes = 0

    def propose(
        self, ctx: GapContext, feedback: list[Rejection], n: int, certificate: FailureCertificate | None
    ) -> list[RawProposal]:
        self.calls += 1
        schemas = ctx.domain.actions if self.library else ctx.candidates
        # skip the solutions already returned in earlier attempts on this gap
        skip = len(feedback)
        result = search_repairs(
            ctx.domain,
            ctx.state,
            ctx.task_goal(),
            schemas,
            focus=ctx.extra.get("focus"),
            symmetric_types=self.symmetric_types,
            cfg=SearchConfig(
                max_len=min(self.cfg.max_len, ctx.k_max),
                node_budget=self.cfg.node_budget,
                wall_s=self.cfg.wall_s,
                max_solutions=skip + n,
                max_free_enum=self.cfg.max_free_enum,
            ),
        )
        self.last_nodes = result.nodes
        return [Proposal.of(ctx.task.id, seq, source=self.name) for seq in result.solutions[skip : skip + n]]


class ReferenceProposer(SearchProposer):
    name = "reference"

    def __init__(self, cfg: SearchConfig, symmetric_types: Iterable[str] = ()) -> None:
        super().__init__(cfg, symmetric_types, library=True)
