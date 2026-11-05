"""Primitive action schemas: typed parameters, STRIPS pre/add/del, rule guards,
numeric effects, duration distribution, resource needs and rule ids."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from statistics import NormalDist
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

    def bounds(self) -> tuple[int, int]:
        """[q_lo, q_hi] quantiles in whole seconds: the contingent interval for the STNU."""
        if self.dist == "fixed" or self.sigma == 0:
            d = round(self.median_s)
            return d, d
        if self.dist == "lognormal":
            z_lo, z_hi = NormalDist().inv_cdf(self.q_lo), NormalDist().inv_cdf(self.q_hi)
            return math.floor(self.median_s * math.exp(self.sigma * z_lo)), math.ceil(
                self.median_s * math.exp(self.sigma * z_hi)
            )
        half = self.sigma * self.median_s
        lo, hi = self.median_s - half, self.median_s + half
        return math.floor(lo + (hi - lo) * self.q_lo), math.ceil(lo + (hi - lo) * self.q_hi)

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


NumOp = Lit["set", "inc", "dec", "copy"]


@dataclass(frozen=True)
class NumEffect:
    """``set``/``inc``/``dec`` take a constant (or a variable bound to an object id);
    ``copy`` takes a fluent key (may contain variables) whose value before the action
    is copied, e.g. the passenger figure frozen onto a load sheet."""

    key: tuple[str, ...]  # may contain variables
    op: NumOp
    value: FluentValue | tuple[str, ...]

    def ground(self, binding: Binding) -> GroundNumEffect:
        if isinstance(self.value, tuple):
            value: FluentValue | FluentKey = substitute(self.value, binding)
        elif isinstance(self.value, str):
            value = binding.get(self.value, self.value)
        else:
            value = self.value
        return GroundNumEffect(substitute(self.key, binding), self.op, value)


@dataclass(frozen=True)
class GroundNumEffect:
    key: FluentKey
    op: NumOp
    value: FluentValue | FluentKey

    def apply(self, old: FluentValue | None, before: Mapping[FluentKey, FluentValue] | None = None) -> FluentValue:
        if self.op == "copy":
            if not isinstance(self.value, tuple):
                raise TypeError("copy needs a fluent key")
            if before is None or self.value not in before:
                raise KeyError(f"copy source {self.value} is not set")
            return before[self.value]
        if isinstance(self.value, tuple):
            raise TypeError(f"{self.op} needs a value, not a fluent key")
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
