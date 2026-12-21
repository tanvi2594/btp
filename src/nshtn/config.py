"""YAML config loading with the provenance of every value.

Every domain number lives in YAML. A value written as ``{value: ..., <basis>: "..."}`` says
where it comes from:

- ``source``: measured or published data, with the reference;
- ``design``: a choice of the experiment (how many tails, which equipment a fault hits),
  which has no true value to look up, with the reason;
- ``assumed``: an empirical quantity for which no public figure was found; the text names
  the sensitivity sweep that covers it (``scripts/sensitivity.py``);
- ``todo``: an unresolved placeholder.

The loader substitutes the value and records its path and basis. ``strict_calibration``
refuses to load while a ``todo`` remains. Configs are validated into pydantic v2 models.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generic, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict

T = TypeVar("T", bound=BaseModel)

BASES = ("source", "design", "assumed", "todo")


class FrozenModel(BaseModel):
    """Base for config models: immutable and strict about unknown keys."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class CalibrationError(ValueError):
    """Raised when strict calibration is requested and placeholders remain."""


@dataclass(frozen=True)
class Todo:
    """A value and its basis (``kind``: source, design, assumed or todo)."""

    path: str
    value: Any
    todo: str
    kind: str = "todo"


@dataclass(frozen=True)
class Loaded(Generic[T]):
    cfg: T
    todos: tuple[Todo, ...] = field(default_factory=tuple)
    source: Path | None = None


def _basis(node: Any) -> str | None:
    """The basis of a ``{value, <basis>}`` mapping, or None for any other node."""
    if isinstance(node, dict) and "value" in node and len(node) == 2:
        return next((b for b in BASES if b in node), None)
    return None


def resolve_placeholders(node: Any, path: str = "") -> tuple[Any, list[Todo]]:
    """Replace every ``{value, <basis>}`` mapping by its value; return their provenance."""
    basis = _basis(node)
    if basis is not None:
        return node["value"], [Todo(path or "<root>", node["value"], str(node[basis]), basis)]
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
    open_ = [t for t in todos if t.kind == "todo"]
    if strict_calibration and open_:
        listed = "; ".join(f"{t.path}: {t.todo}" for t in open_)
        raise CalibrationError(f"{source}: {len(open_)} uncalibrated placeholder(s): {listed}")
    return Loaded(cfg=model.model_validate(raw), todos=tuple(todos), source=source)


def todo_report(*loaded: Loaded[Any]) -> list[str]:
    """One line per placeholder across the given configs, for the run banner."""
    lines: list[str] = []
    for item in loaded:
        prefix = f"{item.source}:" if item.source else ""
        lines.extend(f"{prefix}{t.path} = {t.value!r}  # TODO {t.todo}" for t in item.todos if t.kind == "todo")
    return lines
