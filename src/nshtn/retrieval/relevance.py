"""Backward-relevance closure C(t) over action schemas (RAG-1, symbolic part).

    L0 = (G_t \\ s) ∪ B,   A_{i+1} = A_i ∪ {a : add(a) ∩ L_i ≠ ∅},   L_{i+1} = L_i ∪ pre(A_{i+1})

computed at predicate level (a schema is relevant if it can add a needed predicate,
or delete one needed false), to depth k. Every action of an irredundant repair adds a
literal needed later, so it lies in the closure. M6 adds the dense reranking and the
completeness test against exhaustive search on every family.
"""

from __future__ import annotations

from collections.abc import Iterable

from nshtn.core.domain import Domain
from nshtn.core.state import Literal, State


def relevance_closure(
    domain: Domain, state: State, goal: Iterable[Literal], blocked: Iterable[Literal], depth: int
) -> frozenset[str]:
    needed = {(lit.atom[0], lit.positive) for lit in goal if not state.holds(lit)}
    needed |= {(lit.atom[0], lit.positive) for lit in blocked}
    chosen: set[str] = set()
    for _ in range(depth):
        new = {
            a.name
            for a in domain.actions.values()
            if a.name not in chosen
            and (
                any((atom[0], True) in needed for atom in a.add) or any((atom[0], False) in needed for atom in a.delete)
            )
        }
        if not new:
            break
        chosen |= new
        for name in new:
            needed |= {(lit.atom[0], lit.positive) for lit in domain.actions[name].pre}
    return frozenset(chosen)
