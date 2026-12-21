"""The job runner for the external planners (no planner is started here)."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture()
def runner(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setitem(sys.modules, "resource", types.ModuleType("resource"))  # Linux only
    path = Path(__file__).parents[2] / "scripts" / "run_planners.py"
    spec = importlib.util.spec_from_file_location("run_planners", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_planner_that_solved_no_small_bank_is_not_run_on_larger_ones(
    runner: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import json

    sizes = (1, 2, 4)
    jobs = [
        {"id": f"t{n}s{s}{kind}", "dir": "x", "config": c}
        for n in sizes
        for s in (0, 1)
        for c, kind in (("good", ""), ("bad", ""), ("half", "-partial"), ("half", "-total"))
    ]
    ran: list[tuple[str, str]] = []

    def solve(job: dict[str, Any], *_: Any) -> dict[str, Any]:
        ran.append((job["id"], job["config"]))
        n, seed = runner.size(job), job["id"].partition("-")[0][-1]
        ok = job["config"] == "good" or (job["config"] == "half" and "partial" in job["id"] and (n == 1 or seed == "0"))
        return {"id": job["id"], "config": job["config"], "plans": [["(a)"]] if ok else [], "wall_s": 0.0}

    monkeypatch.setattr(runner, "solve", solve)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(jobs))
    monkeypatch.setattr(sys, "argv", ["run_planners.py", str(path)])
    runner.main()
    by = {(c, n) for i, c in ran for n in sizes if i.startswith(f"t{n}s") and "total" not in i}
    assert by == {("good", 1), ("good", 2), ("good", 4), ("bad", 1), ("half", 1), ("half", 2), ("half", 4)}
    assert {i for i, _ in ran if "total" in i} == {"t1s0-total", "t1s1-total"}  # each order is judged by itself
    n = len(ran)
    runner.main()  # a second start runs nothing again
    assert len(ran) == n


def test_repair_jobs_are_never_skipped(runner: Any) -> None:
    jobs = [{"id": f"T5-{s}-0", "dir": "x", "config": "lama"} for s in range(3)]
    assert runner.size(jobs[0]) is None
    assert not any(runner.hopeless(j, jobs, {("T5-0-0", "lama"): False}) for j in jobs)
