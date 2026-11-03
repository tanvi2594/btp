"""YAML config loading with explicit calibration placeholders.

Every domain number lives in YAML. A value the spec does not give is written as
``{value: ..., todo: "..."}``; the loader substitutes the value, records the path and
the TODO text, and can refuse to load while any placeholder remains
(``strict_calibration``). Configs are validated into pydantic v2 models.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generic, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict

T = TypeVar("T", bound=BaseModel)

PLACEHOLDER_KEYS = frozenset({"value", "todo"})


class FrozenModel(BaseModel):
    """Base for config models: immutable and strict about unknown keys."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class CalibrationError(ValueError):
    """Raised when strict calibration is requested and placeholders remain."""


@dataclass(frozen=True)
class Todo:
    path: str
    value: Any
    todo: str


@dataclass(frozen=True)
class Loaded(Generic[T]):
    cfg: T
    todos: tuple[Todo, ...] = field(default_factory=tuple)
    source: Path | None = None


def _is_placeholder(node: Any) -> bool:
    return isinstance(node, dict) and set(node) == PLACEHOLDER_KEYS


def resolve_placeholders(node: Any, path: str = "") -> tuple[Any, list[Todo]]:
    """Replace every ``{value, todo}`` mapping by its value; return the TODO list."""
    if _is_placeholder(node):
        return node["value"], [Todo(path or "<root>", node["value"], str(node["todo"]))]
    todos: list[Todo] = []
    if isinstance(node, dict):
        out: dict[Any, Any] = {}
        for key, child in node.items():
            out[key], sub = resolve_placeholders(child, f"{path}.{key}" if path else str(key))
            todos.extend(sub)
        return out, todos
    if isinstance(node, list):
        items = []
        for i, child in enumerate(node):
            value, sub = resolve_placeholders(child, f"{path}[{i}]")
            items.append(value)
            todos.extend(sub)
        return items, todos
    return node, todos


def load_yaml(path: Path) -> Any:
    with Path(path).open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_config(path: Path | str, model: type[T], *, strict_calibration: bool = False) -> Loaded[T]:
    """Load ``path`` into ``model``; placeholders are resolved and reported."""
    source = Path(path)
    raw, todos = resolve_placeholders(load_yaml(source))
    if strict_calibration and todos:
        listed = "; ".join(f"{t.path}: {t.todo}" for t in todos)
        raise CalibrationError(f"{source}: {len(todos)} uncalibrated placeholder(s): {listed}")
    return Loaded(cfg=model.model_validate(raw), todos=tuple(todos), source=source)


def todo_report(*loaded: Loaded[Any]) -> list[str]:
    """One line per placeholder across the given configs, for the run banner."""
    lines: list[str] = []
    for item in loaded:
        prefix = f"{item.source}:" if item.source else ""
        lines.extend(f"{prefix}{t.path} = {t.value!r}  # TODO {t.todo}" for t in item.todos)
    return lines
