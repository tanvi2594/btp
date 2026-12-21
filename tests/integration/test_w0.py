"""W0 (planner only, no disturbance) on the warehouse stub, and reproducibility."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from nshtn.config import CalibrationError
from nshtn.core.planner import plan
from nshtn.domains.warehouse import generator as gen
from nshtn.domains.warehouse.domain import build_domain
from nshtn.families import load_families
from nshtn.paths import domain_config_dir
from nshtn.seeding import Streams
from nshtn.sim.linear import execute_linear
from nshtn.trace import EpisodeTrace

CFG = gen.load().cfg


def run_w0(seed: int) -> tuple[EpisodeTrace, bool, list[str]]:
    domain = build_domain(CFG)
    inst = gen.generate(CFG, seed)
    trace = EpisodeTrace(episode_id=f"W0-{seed}", meta={"family": "W0", "seed": seed})
    result = plan(domain, inst.state(), gen.top_network(inst), d_max=CFG.d_max)
    assert result.ok and result.plan is not None
    trace.emit("plan", 0, steps=len(result.plan), edges=len(result.plan.edges), expansions=result.expansions)
    executed = execute_linear(domain, inst.state(), result.plan, Streams(seed), trace)
    trace.emit("end", executed.final_state.time, ok=executed.ok, makespan=executed.makespan_s, llm_calls=0)
    shipped = [a[1] for a in executed.final_state.facts_of("dispatched")]
    return trace, executed.ok, shipped


def test_domain_and_family_files_are_well_formed() -> None:
    assert build_domain(CFG).validate() == []
    families = load_families(domain_config_dir("warehouse") / "families")
    assert families["W0"].handled_by == "planner"


@pytest.mark.parametrize("seed", range(20))
def test_w0_completes_every_order(seed: int) -> None:
    trace, ok, shipped = run_w0(seed)
    assert ok
    assert shipped == gen.generate(CFG, seed).orders
    assert trace.events[-1].data["llm_calls"] == 0


def test_same_seed_same_trace_hash() -> None:
    first, _, _ = run_w0(11)
    again, _, _ = run_w0(11)
    other, _, _ = run_w0(12)
    assert first.trace_hash() == again.trace_hash()
    assert first.trace_hash() != other.trace_hash()


def test_every_value_has_a_basis_and_an_open_one_blocks_strict_runs(tmp_path: Path) -> None:
    shipped = gen.load(strict_calibration=True)  # no open placeholder is left in the repository
    assert shipped.todos and {t.kind for t in shipped.todos} <= {"source", "design", "assumed"}
    text = (domain_config_dir("warehouse") / "warehouse.yaml").read_text(encoding="utf-8")
    opened = re.sub(r"(design|assumed): ", "todo: ", text, count=1)
    assert opened != text
    path = tmp_path / "warehouse.yaml"
    path.write_text(opened, encoding="utf-8")
    assert any(t.kind == "todo" for t in gen.load(path).todos)
    with pytest.raises(CalibrationError):
        gen.load(path, strict_calibration=True)
