"""Compound task schemas and task instances."""

from __future__ import annotations

from dataclasses import dataclass

from nshtn.core.actions import substitute_literal
from nshtn.core.state import Literal


@dataclass(frozen=True)
class TaskSchema:
    name: str
    params: tuple[tuple[str, str], ...]  # (variable, type)
    goal: tuple[Literal, ...] = ()  # local goal: checked by validator check 6, assumed for gaps
    owner_org: str | None = None
    repairable: bool = True  # may be pinned as a method gap
    description: str = ""

    @property
    def param_vars(self) -> tuple[str, ...]:
        return tuple(v for v, _ in self.params)

    def goal_for(self, args: tuple[str, ...]) -> frozenset[Literal]:
        binding = dict(zip(self.param_vars, args, strict=True))
        return frozenset(substitute_literal(lit, binding) for lit in self.goal)


def task_key(name: str, args: tuple[str, ...]) -> str:
    return f"{name}({','.join(args)})"


@dataclass(frozen=True)
class TaskInstance:
    """A compound task with ground arguments. ``id`` is derived from name and
    arguments (plus an occurrence suffix when the same task appears twice), so it
    stays the same when the network around it is replanned."""

    id: str
    name: str
    args: tuple[str, ...] = ()

    @staticmethod
    def of(name: str, *args: str, occurrence: int = 0) -> TaskInstance:
        key = task_key(name, tuple(args))
        return TaskInstance(key if occurrence == 0 else f"{key}#{occurrence}", name, tuple(args))

    def __str__(self) -> str:
        return self.id
