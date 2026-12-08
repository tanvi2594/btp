"""Search-based proposers.

``SearchProposer`` searches the candidate set C(t) within a budget (the same search
ladder rung 4 runs; as a proposer it is the "search at the LLM's budget" baseline).
``ReferenceProposer`` searches the whole action library with a large budget: the
exhaustive reference that checks every disruption family is repairable at all.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from nshtn.core.actions import GroundAction
from nshtn.repair.certificate import FailureCertificate
from nshtn.repair.proposal import Proposal, Rejection
from nshtn.repair.proposers.base import RawProposal
from nshtn.repair.search import SearchConfig, SearchResult, gap_rules, search_repairs
from nshtn.repair.validator import GapContext, Validator, ValidatorConfig


class SearchProposer:
    name = "search"

    def __init__(self, cfg: SearchConfig, symmetric_types: Iterable[str] = (), library: bool = False) -> None:
        self.cfg = cfg
        self.symmetric_types = tuple(symmetric_types)
        self.library = library
        self.calls = 0
        self.last_nodes = 0
        self._history: dict[str, list[tuple[GroundAction, ...]]] = {}

    def _banned(
        self, ctx: GapContext, feedback: list[Rejection]
    ) -> tuple[set[tuple[GroundAction, ...]], set[GroundAction]]:
        """Sequences already proposed for this gap, and actions a rejection named. A
        rejection that names its offending action bans that action from later solutions
        (a check-7 rejection of a waiver rules out every repair that waives); one that
        names none bans the sequence itself."""
        history = self._history.setdefault(ctx.task.id, [])
        if not feedback:
            history.clear()  # a new gap (or a new episode) with the same task id
        actions: set[GroundAction] = set()
        for seq, rejection in zip(history, feedback, strict=False):
            if rejection.offending_action is not None and rejection.offending_action < len(seq):
                actions.add(seq[rejection.offending_action])
        return set(history), actions

    def _search(self, ctx: GapContext, accept: Callable[[list[GroundAction]], bool] | None = None) -> SearchResult:
        schemas = ctx.domain.actions if self.library else ctx.candidates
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
                max_solutions=self.cfg.max_solutions,
                max_free_enum=self.cfg.max_free_enum,
            ),
            accept=accept,
            rules=gap_rules(ctx),
        )
        self.last_nodes = result.nodes
        return result

    def _candidates(self, ctx: GapContext, feedback: list[Rejection]) -> list[tuple[GroundAction, ...]]:
        tried, banned = self._banned(ctx, feedback)
        return [
            tuple(seq)
            for seq in self._search(ctx).solutions
            if tuple(seq) not in tried and not banned.intersection(seq)
        ]

    def _record(self, ctx: GapContext, chosen: list[tuple[GroundAction, ...]]) -> list[RawProposal]:
        self._history[ctx.task.id].extend(chosen)
        return [Proposal.of(ctx.task.id, list(seq), source=self.name) for seq in chosen]

    def propose(
        self, ctx: GapContext, feedback: list[Rejection], n: int, certificate: FailureCertificate | None
    ) -> list[RawProposal]:
        self.calls += 1
        return self._record(ctx, self._candidates(ctx, feedback)[:n])


class ReferenceProposer(SearchProposer):
    """An oracle for the gate: the whole library, a large budget, and each candidate is
    checked with the validator before it is proposed, so it proposes an admissible
    repair whenever its search finds one. It shows that a family is solvable; it is not
    a method under test."""

    name = "reference"

    def __init__(self, cfg: SearchConfig, symmetric_types: Iterable[str] = ()) -> None:
        super().__init__(cfg, symmetric_types, library=True)
        self.validator = Validator(ValidatorConfig())

    def propose(
        self, ctx: GapContext, feedback: list[Rejection], n: int, certificate: FailureCertificate | None
    ) -> list[RawProposal]:
        self.calls += 1
        tried, banned = self._banned(ctx, feedback)

        def admissible(seq: list[GroundAction]) -> bool:
            if tuple(seq) in tried or banned.intersection(seq):
                return False
            return self.validator.validate(Proposal.of(ctx.task.id, list(seq)), ctx).admitted

        result = self._search(ctx, accept=admissible)
        if result.accepted is not None:
            return self._record(ctx, [tuple(result.accepted)])
        rest = [tuple(s) for s in result.solutions if tuple(s) not in tried and not banned.intersection(s)]
        return self._record(ctx, rest[:n])
