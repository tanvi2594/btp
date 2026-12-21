"""Procedure corpus (RAG-3) and validator check 9 (grounding).

``Corpus.search`` ranks clauses for a query with BM25 and TF-IDF cosine, fused by
reciprocal rank (PLAN.md c14), keeping only clauses in force on the ``as_of`` date. The
prompt shows the top clauses for the gap.

Check 9 asks whether every action of a repair is grounded in a procedure in force: some
``permits`` clause covers it and no ``prohibits`` clause does. It is computed by the
system, so it applies to every proposer, symbolic or LLM.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Literal as Lit

import yaml
from pydantic import BaseModel, Field

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.repair.proposal import Rejection
from nshtn.retrieval.text import BM25, TfIdf, ranking, rrf, tokenize


class Clause(BaseModel):
    id: str
    version: int = 1
    effective_date: date
    kind: Lit["permits", "prohibits"] = "permits"
    rule_id: str | None = None
    title: str
    text: str
    applies_to: list[str] = Field(default_factory=list)

    def doc(self) -> str:
        return f"{self.title}. {self.text} {' '.join(self.applies_to)} {self.rule_id or ''}"


class Corpus:
    def __init__(self, clauses: Sequence[Clause], domain: Domain, as_of: date) -> None:
        library = sorted(n for n, s in domain.actions.items() if not getattr(s, "repair_only", False))
        self.clauses = [
            c.model_copy(
                update={"applies_to": sorted({x for a in c.applies_to for x in (library if a == "@library" else [a])})}
            )
            for c in clauses
        ]
        self.as_of = as_of
        docs = [tokenize(c.doc()) for c in self.clauses]
        self._bm25 = BM25(docs)
        self._tfidf = TfIdf(docs)

    def in_force(self, c: Clause, as_of: date | None = None) -> bool:
        return c.effective_date <= (as_of or self.as_of)

    def search(
        self,
        query: str,
        k: int = 4,
        as_of: date | None = None,
        skip_general: bool = True,
        actions: Sequence[str] = (),
    ) -> list[Clause]:
        """The ``k`` clauses in force that fit the query best. ``actions``: the action names
        ranked by their distance to the gap's goal (RAG-1); a clause then also ranks by its
        best action, because words alone do not say which procedure can reach the goal."""
        q = tokenize(query)
        rankings = [ranking(self._bm25.scores(q)), ranking(self._tfidf.scores(q))]
        if actions:
            place = {a: i for i, a in enumerate(actions)}
            best = {i: min(place[a] for a in c.applies_to if a in place)
                    for i, c in enumerate(self.clauses) if any(a in place for a in c.applies_to)}  # fmt: skip
            rankings.append(sorted(best, key=lambda i: (best[i], i)))
        fused = rrf(rankings)
        order = sorted(fused, key=lambda i: (-fused[i], i))
        out = []
        for i in order:
            c = self.clauses[i]
            if not self.in_force(c, as_of) or (skip_general and "@library" in c.id):
                continue
            if skip_general and c.id.startswith("GEN-"):
                continue
            out.append(c)
            if len(out) >= k:
                break
        return out

    def covering(self, action: str, as_of: date | None = None) -> tuple[list[Clause], list[Clause]]:
        cs = [c for c in self.clauses if action in c.applies_to and self.in_force(c, as_of)]
        return [c for c in cs if c.kind == "permits"], [c for c in cs if c.kind == "prohibits"]

    def grounding_check(self, actions: Sequence[GroundAction]) -> Rejection | None:
        for i, a in enumerate(actions):
            permits, prohibits = self.covering(a.name)
            if prohibits:
                c = prohibits[0]
                return Rejection(
                    check_id=9,
                    rule_id=c.rule_id,
                    message=f"{a.name} is prohibited by procedure {c.id} ({c.title})",
                    offending_action=i,
                )
            if not permits:
                return Rejection(check_id=9, message=f"no procedure in force covers {a.name}", offending_action=i)
        return None


def load_corpus(path: Path, domain: Domain) -> Corpus:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    as_of = date.fromisoformat(str(data.get("as_of", "2026-12-08")))
    return Corpus([Clause.model_validate(c) for c in data["clauses"]], domain, as_of)
