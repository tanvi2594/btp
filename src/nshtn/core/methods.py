"""Lifted HTN methods with partially ordered subtask networks."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Literal as Lit

from nshtn.core.actions import substitute
from nshtn.core.state import Literal

if TYPE_CHECKING:
    from nshtn.core.state import State

Binding = Mapping[str, str]
Binder = Callable[["State", Binding], Iterable[Binding]]


@dataclass(frozen=True)
class SubtaskTemplate:
    """One subtask: an action schema name or a task schema name, with arguments
    that are method variables or constants."""

    name: str
    args: tuple[str, ...] = ()

    def ground(self, binding: Binding) -> tuple[str, tuple[str, ...]]:
        _, *args = substitute((self.name, *self.args), binding)
        return self.name, tuple(args)


@dataclass(frozen=True)
class Method:
    """``params`` starts with the task's parameters (bound positionally to the task
    arguments); further parameters are bound by ``binder`` or, if there is no
    binder, by enumerating objects of their type.

    ``order`` holds index pairs (i, j): subtask i precedes subtask j. Unordered
    subtasks may run concurrently; the planner linearises them depth-first."""

    id: str
    task: str
    params: tuple[tuple[str, str], ...]
    subtasks: tuple[SubtaskTemplate, ...] = ()
    order: tuple[tuple[int, int], ...] = ()
    pre: tuple[Literal, ...] = ()
    guards: tuple[str, ...] = ()
    binder: Binder | None = None
    source: Lit["encoded", "learned", "fixed"] = "encoded"
    provenance: str | None = None  # for learned methods: the admitted repair it came from
    description: str = ""

    @property
    def param_vars(self) -> tuple[str, ...]:
        return tuple(v for v, _ in self.params)

    @staticmethod
    def sequential(n: int) -> tuple[tuple[int, int], ...]:
        """Total order over ``n`` subtasks."""
        return tuple((i, i + 1) for i in range(n - 1))
