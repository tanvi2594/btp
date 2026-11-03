"""STRIPS regression over literal sets.

R(G, a) = (G \\ add(a)) ∪ pre(a), defined only when a deletes no goal atom. With
negative literals: a positive goal literal is achieved by ``add`` and destroyed by
``del``; a negative goal literal is achieved by ``del`` and destroyed by ``add``.
Delete-then-add semantics: an atom in both lists ends up true.

Only the propositional layer is regressed. Rule guards (numeric conditions) are not,
which is why learned methods are re-simulated before every reuse.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from nshtn.core.actions import GroundedAction
from nshtn.core.state import Literal


def consistent(literals: Iterable[Literal]) -> bool:
    seen: dict[tuple[str, ...], bool] = {}
    return all(seen.setdefault(lit.atom, lit.positive) == lit.positive for lit in literals)


def regress(goal: Iterable[Literal], action: GroundedAction) -> frozenset[Literal] | None:
    """The weakest literal set before ``action`` that guarantees ``goal`` after it,
    or None if ``action`` destroys part of the goal or its precondition contradicts
    what remains."""
    adds = frozenset(action.add)
    dels = action.effective_delete
    remaining: set[Literal] = set()
    for lit in goal:
        if lit.positive:
            if lit.atom in dels:
                return None
            if lit.atom not in adds:
                remaining.add(lit)
        else:
            if lit.atom in adds:
                return None
            if lit.atom not in dels:
                remaining.add(lit)
    remaining.update(action.pre)
    return frozenset(remaining) if consistent(remaining) else None


def regress_through(goal: Iterable[Literal], actions: Sequence[GroundedAction]) -> frozenset[Literal] | None:
    """R(R(...R(G, a_k)..., a_2), a_1): the precondition of the sequence a_1..a_k."""
    current = frozenset(goal)
    if not consistent(current):
        return None
    for action in reversed(actions):
        regressed = regress(current, action)
        if regressed is None:
            return None
        current = regressed
    return current
