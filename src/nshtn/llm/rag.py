"""Retrieval for the repair prompt: RAG-1 (action reranking), RAG-2 (similar past
cases) and RAG-3 (procedures).

- RAG-1 ranks the permitted actions by fusing the goal-distance order of
  ``prompt.select_actions`` with a BM25 ranking of the actions' descriptions against the
  gap's text (reciprocal-rank fusion), so a repair-only action that the gap's words point
  to (a tail swap for a dispatch restriction) is shown even when it is far from the goal.
- RAG-2 shows the most similar admitted repairs from memory as worked examples and the
  most similar rejected ones as warnings (``repair/memory.py``); actions of the admitted
  examples are always among the permitted actions shown.
- RAG-3 shows the procedure clauses that best match the gap (``retrieval/procedures.py``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from nshtn.config import FrozenModel
from nshtn.core.domain import Domain
from nshtn.paths import REPO_ROOT
from nshtn.repair.memory import MemoryIndex, gap_text, load_cases
from nshtn.repair.validator import GapContext
from nshtn.retrieval.procedures import Corpus, load_corpus
from nshtn.retrieval.text import BM25, ranking, rrf, tokenize


class RagSettings(FrozenModel):
    rerank: bool = False  # RAG-1
    memory: str | None = None  # RAG-2: JSONL of cases (scripts/build_memory.py)
    procedures: str | None = None  # RAG-3: the domain's procedure corpus (YAML)
    k_admitted: int = 2
    k_rejected: int = 2
    k_clauses: int = 4
    alpha: float = 0.5  # weight of the WL graph kernel against text similarity

    @property
    def any(self) -> bool:
        return self.rerank or bool(self.memory) or bool(self.procedures)


@dataclass
class Retrieval:
    settings: RagSettings
    domain: Domain
    memory: MemoryIndex | None = None
    corpus: Corpus | None = None
    _action_bm25: BM25 | None = field(default=None, repr=False)
    _action_names: list[str] = field(default_factory=list, repr=False)

    @staticmethod
    def load(settings: RagSettings, domain: Domain) -> Retrieval:
        def resolve(p: str) -> Path:
            path = Path(p)
            return path if path.is_absolute() else REPO_ROOT / path

        memory = MemoryIndex(load_cases(resolve(settings.memory)), settings.alpha) if settings.memory else None
        corpus = load_corpus(resolve(settings.procedures), domain) if settings.procedures else None
        return Retrieval(settings, domain, memory, corpus)

    def query_text(self, ctx: GapContext) -> str:
        return gap_text(ctx.domain, ctx.task, ctx.task_goal(), ctx.state)

    def rerank(self, ctx: GapContext, ranked: list[str], limit: int, must: set[str] | None = None) -> list[str]:
        """RAG-1: fuse the goal-distance ranking with BM25 over action descriptions."""
        if not self.settings.rerank:
            out = list(ranked[:limit])
        else:
            if self._action_bm25 is None:
                self._action_names = sorted(self.domain.actions)
                docs = []
                for n in self._action_names:
                    s = self.domain.actions[n]
                    docs.append(tokenize(f"{n} {s.description} {' '.join(s.guards)}"))
                self._action_bm25 = BM25(docs)
            scores = self._action_bm25.scores(tokenize(self.query_text(ctx)))
            lexical = [self._action_names[i] for i in ranking(scores) if scores[i] > 0]
            names = sorted(set(ranked) | set(lexical))
            index = {n: i for i, n in enumerate(names)}
            fused = rrf([[index[n] for n in ranked], [index[n] for n in lexical]])
            out = [names[i] for i in sorted(fused, key=lambda i: (-fused[i], names[i]))][:limit]
        for n in sorted(must or ()):
            if n not in out and n in self.domain.actions:
                out.append(n)
        return out

    def memory_section(self, ctx: GapContext) -> tuple[list[str], set[str]]:
        """RAG-2 lines for the prompt, and the action names of the admitted examples."""
        if self.memory is None:
            return [], set()
        admitted, rejected = self.memory.query_gap(
            ctx.domain,
            ctx.task,
            ctx.task_goal(),
            ctx.state,
            k_admitted=self.settings.k_admitted,
            k_rejected=self.settings.k_rejected,
        )
        lines: list[str] = []
        if admitted:
            lines.append("SIMILAR PAST GAPS, REPAIRS THAT WERE ADMITTED (adapt them to this gap's objects):")
            lines += [h.case.render() for h in admitted]
        if rejected:
            lines.append("SIMILAR PAST GAPS, PROPOSALS THAT WERE REJECTED (do not repeat these mistakes):")
            lines += [h.case.render() for h in rejected]
        names = {a[0] for h in admitted for a in h.case.actions}
        return lines, names

    def procedure_section(self, ctx: GapContext, ranked: Sequence[str] = ()) -> list[str]:
        """RAG-3: the clauses in force that fit the gap. ``ranked``: the actions by their
        distance to the goal."""
        if self.corpus is None:
            return []
        clauses = self.corpus.search(self.query_text(ctx), k=self.settings.k_clauses, actions=ranked)
        if not clauses:
            return []
        lines = [
            "RELEVANT PROCEDURES (every action must be covered by a procedure in force; never by a prohibited one):"
        ]
        for c in clauses:
            tag = "PROHIBITED" if c.kind == "prohibits" else "permits " + ", ".join(c.applies_to[:6])
            lines.append(f"- {c.id} {c.title} [{tag}]: {c.text}")
        return lines
