"""Typed objects, ground facts, numeric fluents and role tags.

A state has two layers. ``facts`` is the propositional part: action preconditions,
add and delete lists, STRIPS regression and the relevance closure work only on it.
``fluents`` holds numeric and categorical values (fuel, counts, visibility) that only
rule guards read. ``ledger`` records protected history (completed tasks, released
records, signed documents, commitments) for the preservation check.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from nshtn.trace import sha256_of

if TYPE_CHECKING:
    from nshtn.core.actions import GroundedAction

Atom = tuple[str, ...]  # ("chocks_in", "AC12"); element 0 is the predicate name
FluentKey = tuple[str, ...]  # ("fuel_kg", "AC12")
FluentValue = float | int | str | bool
LedgerEntry = tuple[str, ...]  # ("completed", task_id) | ("released", rec) | ("signed", doc) | ...

VAR_PREFIX = "?"


class Role(StrEnum):
    """Domain-independent predicate roles, used for cross-domain retrieval (RAG-2)."""

    RESOURCE = "Resource"
    CUSTODIAN = "Custodian"
    COMMITTED_ITEM = "CommittedItem"
    DEADLINE = "Deadline"
    LOCATION = "Location"
    CERTIFICATE = "Certificate"
    OTHER = "Other"


@dataclass(frozen=True)
class TypeDef:
    name: str
    parent: str | None = None


@dataclass(frozen=True)
class Predicate:
    name: str
    arg_types: tuple[str, ...]
    role: Role = Role.OTHER
    protected: bool = False  # deleting a true instance undoes completed work (check 7)
    description: str = ""

    @property
    def arity(self) -> int:
        return len(self.arg_types)


@dataclass(frozen=True, order=True)
class Literal:
    atom: Atom
    positive: bool = True

    def negate(self) -> Literal:
        return Literal(self.atom, not self.positive)

    def __str__(self) -> str:
        text = f"{self.atom[0]}({', '.join(self.atom[1:])})"
        return text if self.positive else f"not {text}"


def pos(*atom: str) -> Literal:
    return Literal(tuple(atom), True)


def neg(*atom: str) -> Literal:
    return Literal(tuple(atom), False)


def is_var(term: str) -> bool:
    return term.startswith(VAR_PREFIX)


def _frozen_map(data: Mapping[Any, Any] | None) -> Mapping[Any, Any]:
    return MappingProxyType(dict(data or {}))


@dataclass(frozen=True)
class State:
    """Immutable world (or belief) state; every change returns a new State."""

    objects: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))  # id -> type
    facts: frozenset[Atom] = frozenset()
    fluents: Mapping[FluentKey, FluentValue] = field(default_factory=lambda: MappingProxyType({}))
    time: int = 0  # seconds since 00:00 local
    ledger: frozenset[LedgerEntry] = frozenset()

    @staticmethod
    def build(
        objects: Mapping[str, str],
        facts: Iterable[Atom] = (),
        fluents: Mapping[FluentKey, FluentValue] | None = None,
        time: int = 0,
        ledger: Iterable[LedgerEntry] = (),
    ) -> State:
        return State(
            objects=_frozen_map(objects),
            facts=frozenset(tuple(a) for a in facts),
            fluents=_frozen_map(fluents),
            time=time,
            ledger=frozenset(ledger),
        )

    def holds(self, lit: Literal) -> bool:
        return (lit.atom in self.facts) == lit.positive

    def holds_all(self, lits: Iterable[Literal]) -> bool:
        return all(self.holds(lit) for lit in lits)

    def fluent(self, *key: str, default: FluentValue | None = None) -> FluentValue | None:
        return self.fluents.get(tuple(key), default)

    def apply(self, ga: GroundedAction) -> State:
        """STRIPS semantics: delete, then add (an atom in both lists ends up true)."""
        facts = (self.facts - frozenset(ga.delete)) | frozenset(ga.add)
        fluents = dict(self.fluents)
        for eff in ga.num_effects:
            fluents[eff.key] = eff.apply(fluents.get(eff.key), self.fluents)
        return replace(
            self,
            facts=facts,
            fluents=MappingProxyType(fluents),
            ledger=self.ledger | frozenset(ga.ledger_add),
        )

    def with_facts(self, add: Iterable[Atom] = (), delete: Iterable[Atom] = ()) -> State:
        return replace(self, facts=(self.facts - frozenset(delete)) | frozenset(add))

    def with_fluents(self, updates: Mapping[FluentKey, FluentValue]) -> State:
        return replace(self, fluents=MappingProxyType({**self.fluents, **updates}))

    def with_time(self, time: int) -> State:
        return replace(self, time=time)

    def with_ledger(self, entries: Iterable[LedgerEntry]) -> State:
        return replace(self, ledger=self.ledger | frozenset(entries))

    def facts_of(self, predicate: str) -> list[Atom]:
        return sorted(a for a in self.facts if a[0] == predicate)

    def digest(self) -> str:
        return sha256_of(
            {
                "objects": dict(self.objects),
                "facts": sorted(self.facts),
                "fluents": sorted((list(k), v) for k, v in self.fluents.items()),
                "time": self.time,
                "ledger": sorted(self.ledger),
            }
        )
