"""Loader for ``configs/repair.yaml``."""

from __future__ import annotations

from pathlib import Path

from nshtn.config import FrozenModel, load_config
from nshtn.paths import config_dir
from nshtn.repair.controller import RepairConfig
from nshtn.repair.ladder import LadderConfig
from nshtn.repair.search import SearchConfig
from nshtn.repair.validator import CheckFn, ValidatorConfig


class Budget(FrozenModel):
    node_budget: int
    wall_s: float | None = None  # wall-clock cap (None: node budget only, deterministic)
    max_validated: int = 50  # goal-reaching sequences checked before the search gives up


class RepairSettings(FrozenModel):
    k_max: int
    closure_depth: int
    search: Budget
    validate_per_rung: int
    attempts_per_level: int
    levels: int
    samples: int
    max_repairs: int
    reference: Budget
    check9: bool

    def ladder(self, symmetric_types: tuple[str, ...]) -> LadderConfig:
        return LadderConfig(
            k_max=self.k_max,
            closure_depth=self.closure_depth,
            search=SearchConfig(max_len=self.k_max, node_budget=self.search.node_budget, wall_s=self.search.wall_s),
            validate_per_rung=self.validate_per_rung,
            attempts_per_level=self.attempts_per_level,
            levels=self.levels,
            samples=self.samples,
            symmetric_types=symmetric_types,
        )

    def repair_config(
        self, d_max: int, node_budget: int, symmetric_types: tuple[str, ...], grounding: CheckFn | None = None
    ) -> RepairConfig:
        """``grounding``: the domain's check 9 (its procedure corpus); check 9 is on only
        when it is enabled here and the domain has a corpus."""
        on = self.check9 and grounding is not None
        enabled = frozenset(range(1, 11)) - (frozenset() if on else {9})
        return RepairConfig(
            d_max=d_max,
            node_budget=node_budget,
            ladder=self.ladder(symmetric_types),
            validator=ValidatorConfig(enabled=enabled),
            max_repairs=self.max_repairs,
            grounding=grounding if on else None,
        )

    def reference_search(self) -> SearchConfig:
        return SearchConfig(
            max_len=self.k_max,
            node_budget=self.reference.node_budget,
            wall_s=self.reference.wall_s,
            max_solutions=self.reference.max_validated,
        )


def load_repair_settings(path: Path | None = None) -> RepairSettings:
    return load_config(path or config_dir() / "repair.yaml", RepairSettings).cfg
