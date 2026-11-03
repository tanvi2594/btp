"""Primitive action schemas: typed parameters, STRIPS pre/add/del, rule guards,
numeric effects, duration distribution, resource needs and rule ids."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal as Lit

import numpy as np
from pydantic import BaseModel, ConfigDict

from nshtn.core.state import Atom, FluentKey, FluentValue, LedgerEntry, Literal, is_var

Binding = Mapping[str, str]  # "?x" -> object id


class DurationSpec(BaseModel):
    """Duration of one action. Contingent durations are bounded for the STNU by
    the ``q_lo`` and ``q_hi`` quantiles of the distribution."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dist: Lit["fixed", "lognormal", "uniform"] = "fixed"
    median_s: float = 0.0
    sigma: float = 0.0  # lognormal shape; uniform half-width as a fraction of the median
    contingent: bool = False
    q_lo: float = 0.05
    q_hi: float = 0.95

    def sample(self, rng: np.random.Generator) -> int:
        """One realised duration in whole seconds."""
        if self.dist == "fixed" or self.sigma == 0:
            return round(self.median_s)
        if self.dist == "lognormal":
            return max(0, round(self.median_s * float(np.exp(self.sigma * rng.standard_normal()))))
        half = self.sigma * self.median_s
        return max(0, round(float(rng.uniform(self.median_s - half, self.median_s + half))))


class ResourceNeed(BaseModel):
    """``param`` names the action argument that is the unit or person, if any;
    otherwise the need is a count drawn from the pool ``pool``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Lit["unit", "staff"]
    pool: str  # fleet or qualification
    param: str | None = None
    count: int = 1


@dataclass(frozen=True)
class NumEffect:
    key: tuple[str, ...]  # may contain variables
    op: Lit["set", "inc", "dec"]
    value: FluentValue  # a constant, or a variable name bound to an object id

    def ground(self, binding: Binding) -> GroundNumEffect:
        value = binding.get(self.value, self.value) if isinstance(self.value, str) else self.value
        return GroundNumEffect(substitute(self.key, binding), self.op, value)


@dataclass(frozen=True)
class GroundNumEffect:
    key: FluentKey
    op: Lit["set", "inc", "dec"]
    value: FluentValue

    def apply(self, old: FluentValue | None) -> FluentValue:
        if self.op == "set":
            return self.value
        if not isinstance(self.value, int | float) or isinstance(self.value, bool):
            raise TypeError(f"{self.op} needs a numeric value, got {self.value!r}")
        base = 0 if old is None else old
        if not isinstance(base, int | float) or isinstance(base, bool):
            raise TypeError(f"{self.op} on non-numeric fluent {self.key}")
        return base + self.value if self.op == "inc" else base - self.value


def substitute(atom: tuple[str, ...], binding: Binding) -> tuple[str, ...]:
    head, *terms = atom
    return (head, *(binding.get(t, t) if is_var(t) else t for t in terms))


def substitute_literal(lit: Literal, binding: Binding) -> Literal:
    return Literal(substitute(lit.atom, binding), lit.positive)


@dataclass(frozen=True)
class ActionSchema:
    name: str
    params: tuple[tuple[str, str], ...]  # (variable, type)
    pre: tuple[Literal, ...] = ()
    add: tuple[Atom, ...] = ()
    delete: tuple[Atom, ...] = ()
    guards: tuple[str, ...] = ()  # rule ids evaluated on (state, grounded action)
    num_effects: tuple[NumEffect, ...] = ()
    ledger_add: tuple[LedgerEntry, ...] = ()
    duration: DurationSpec = field(default_factory=DurationSpec)
    resources: tuple[ResourceNeed, ...] = ()
    rule_ids: tuple[str, ...] = ()  # rules this action is subject to, for citation and retrieval
    owner_org: str | None = None
    observes: tuple[str, ...] = ()  # hidden variables this action reveals
    repair_only: bool = False  # not used by any encoded method
    safety_relevant: bool = False  # must cite a clause under check 9
    description: str = ""

    @property
    def param_vars(self) -> tuple[str, ...]:
        return tuple(v for v, _ in self.params)

    @property
    def param_types(self) -> tuple[str, ...]:
        return tuple(t for _, t in self.params)

    def ground(self, args: tuple[str, ...]) -> GroundedAction:
        if len(args) != len(self.params):
            raise ValueError(f"{self.name} expects {len(self.params)} argument(s), got {len(args)}")
        binding = dict(zip(self.param_vars, args, strict=True))
        return GroundedAction(
            name=self.name,
            args=tuple(args),
            pre=tuple(substitute_literal(lit, binding) for lit in self.pre),
            add=tuple(substitute(a, binding) for a in self.add),
            delete=tuple(substitute(a, binding) for a in self.delete),
            guards=self.guards,
            num_effects=tuple(e.ground(binding) for e in self.num_effects),
            ledger_add=tuple(substitute(e, binding) for e in self.ledger_add),
            schema=self,
        )


@dataclass(frozen=True)
class GroundAction:
    """An action as written in a plan or a proposal: a schema name and object ids."""

    name: str
    args: tuple[str, ...] = ()

    def __str__(self) -> str:
        return f"{self.name}({', '.join(self.args)})"


@dataclass(frozen=True)
class GroundedAction:
    """A schema with its arguments substituted; what a state applies."""

    name: str
    args: tuple[str, ...]
    pre: tuple[Literal, ...]
    add: tuple[Atom, ...]
    delete: tuple[Atom, ...]
    guards: tuple[str, ...]
    num_effects: tuple[GroundNumEffect, ...]
    ledger_add: tuple[LedgerEntry, ...]
    schema: ActionSchema = field(repr=False, compare=False, hash=False)

    @property
    def ground_action(self) -> GroundAction:
        return GroundAction(self.name, self.args)

    @property
    def effective_delete(self) -> frozenset[Atom]:
        """Atoms actually false afterwards (an atom both added and deleted stays true)."""
        return frozenset(self.delete) - frozenset(self.add)

    def __str__(self) -> str:
        return f"{self.name}({', '.join(self.args)})"
