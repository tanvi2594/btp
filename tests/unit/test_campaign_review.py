"""Regression checks for the technical review: evidence accounting and cache isolation.

These use tiny synthetic ledgers; they are software tests, not experimental evidence.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from analyse import analyse, coverage, text  # noqa: E402
from campaign import ARMS, FAMILIES, LLM_ARMS, ensure_manifest, rows  # noqa: E402


def row(arm: str, family: str, seed: int, *, status: str = "completed") -> dict:
    return {
        "arm": arm,
        "family": family,
        "seed": seed,
        "status": status,
        "metrics": {
            "departed": int(status == "completed"),
            "departures": 1,
            "departed_in_time": int(status == "completed"),
            "offblock_delay_median_s": 0,
            "offblock_delay_mean_s": 0,
            "late_15min_share": 0,
        },
    }


def write(path: Path, data: list[dict]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in data), encoding="utf-8")


def test_main_model_has_a_complete_two_by_two_design() -> None:
    for name, rag, naive in [
        ("llm_rag", True, False),
        ("llm_plain", False, False),
        ("llm_naive", True, True),
        ("llm_plain_naive", False, True),
    ]:
        kind, options, families, _ = ARMS[name]
        assert name in LLM_ARMS
        assert kind == "llm" and options["llm_config"] == "llm_nvidia.yaml"
        assert families == FAMILIES
        assert bool(options.get("rag")) == rag and bool(options.get("naive")) == naive


def test_ledger_refuses_duplicates_and_corruption(tmp_path: Path) -> None:
    p = tmp_path / "v3.jsonl"
    r = row("v3", "T1", 20)
    write(p, [r, r])
    with pytest.raises(ValueError, match="duplicate"):
        rows(p)
    p.write_text(json.dumps(r) + '\n{"unfinished')
    with pytest.raises(ValueError, match="reconcile"):
        rows(p)


def test_coverage_does_not_hide_missing_arms_or_errors() -> None:
    failed = row("llm_rag", "T1", 20, status="error")
    no_instance = row("llm_rag", "T2", 20, status="no_target")
    found = coverage({"llm_rag": {("T1", 20): failed, ("T2", 20): no_instance}}, range(20, 21))
    assert found["llm_rag"]["requested"] == 10
    assert found["llm_rag"]["missing"] == [(f, 20) for f in ("T10", "T3", "T4", "T5", "T6", "T7", "T8", "T9")]
    assert found["llm_rag"]["errors"] == [("T1", 20)]
    assert found["llm_rag"]["no_instance"] == [("T2", 20)]
    assert found["llm_plain"]["recorded"] == 0


def test_all_family_results_are_not_restricted_to_t5_t6(tmp_path: Path) -> None:
    write(tmp_path / "v3.jsonl", [row("v3", f, 20) for f in ("T0", "T1", "T5", "T7")])
    write(tmp_path / "llm_rag.jsonl", [row("llm_rag", f, 20) for f in ("T1", "T5", "T7")])
    result = analyse(tmp_path, range(20, 21))
    assert result["llm_all_families"]["arms"]["llm_rag"]["completed"]["n"] == 3
    assert result["llm"]["arms"]["llm_rag"]["completed"]["n"] == 1
    assert result["llm_all_families"]["arms"]["llm_rag"]["new_answer_requests"] is None
    assert "all available families" in text(result)


def test_manifest_prevents_mixing_code_or_legacy_rows(tmp_path: Path) -> None:
    old = {"arm": "v3", "implementation": {"a.py": "old"}}
    new = {"arm": "v3", "implementation": {"a.py": "new"}}
    ensure_manifest(tmp_path, "v3", old)
    ensure_manifest(tmp_path, "v3", old)
    with pytest.raises(ValueError, match="changed"):
        ensure_manifest(tmp_path, "v3", new)
    write(tmp_path / "replan.jsonl", [row("replan", "T1", 20)])
    with pytest.raises(ValueError, match="legacy ledger"):
        ensure_manifest(tmp_path, "replan", {"arm": "replan"})
