"""Named rules with rule ids.

A rule is written once as a function and registered with its id. The same function
object is used as an action guard by the planner and validator check 5, as an
invariant by check 8, by check 9's guard evaluation, and by the RL-2 action masks,
which import it and never copy it.

A rule function returns ``None`` when the rule holds and a message string when it is
violated; the registry wraps the result in a ``RuleResult`` carrying the rule id.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from nshtn.core.actions import GroundAction
    from nshtn.core.state import State


@dataclass(frozen=True)
class RuleResult:
    ok: bool
    rule_id: str
    message: str = ""


@dataclass(frozen=True)
class RuleContext:
    """Domain parameters (limits, thresholds) and active conditions (LVP, alerts)."""

    params: Mapping[str, Any] = field(default_factory=dict)
    conditions: Mapping[str, Any] = field(default_factory=dict)


# (state, subject, ctx) -> None if the rule holds, else a violation message. The subject
# is the action being checked, or for a method guard GroundAction(task, method args).
RuleFn = Callable[["State", "GroundAction | None", RuleContext], "str | None"]


@dataclass(frozen=True)
class Rule:
    id: str
    fn: RuleFn
    checks: tuple[int, ...] = ()  # validator checks that enforce it
    shield: bool = False  # used for RL-2 action masks
    temporal: bool = False  # skipped when planning with temporal=False (ladder rung 3)
    description: str = ""
    reads: tuple[str, ...] = ()  # predicates the rule looks at (relevance for repair search)

    def __call__(self, state: State, action: GroundAction | None, ctx: RuleContext) -> RuleResult:
        message = self.fn(state, action, ctx)
        return RuleResult(message is None, self.id, message or "")


class UnknownRuleError(KeyError):
    pass


class RuleRegistry:
    def __init__(self, domain: str) -> None:
        self.domain = domain
        self._rules: dict[str, Rule] = {}

    def rule(
        self,
        rule_id: str,
        *,
        checks: tuple[int, ...] = (),
        shield: bool = False,
        temporal: bool = False,
        reads: tuple[str, ...] = (),
    ) -> Callable[[RuleFn], Rule]:
        def register(fn: RuleFn) -> Rule:
            if rule_id in self._rules:
                raise ValueError(f"{self.domain}: rule {rule_id} registered twice")
            entry = Rule(rule_id, fn, checks, shield, temporal, (fn.__doc__ or "").strip(), reads)
            self._rules[rule_id] = entry
            return entry

        return register

    def __getitem__(self, rule_id: str) -> Rule:
        try:
            return self._rules[rule_id]
        except KeyError:
            raise UnknownRuleError(f"{self.domain}: no rule {rule_id}") from None

    def __contains__(self, rule_id: object) -> bool:
        return rule_id in self._rules

    def __iter__(self) -> Iterator[Rule]:
        return iter(self._rules.values())

    def __len__(self) -> int:
        return len(self._rules)

    def ids(self) -> list[str]:
        return list(self._rules)

    def shield_rules(self) -> list[Rule]:
        return [r for r in self._rules.values() if r.shield]
