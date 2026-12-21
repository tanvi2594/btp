"""Domain A (laboratory) and Domain B (warehouse) on the shared timed harness (v3.3)."""

from __future__ import annotations

import itertools
import re
from pathlib import Path

import pytest

import nshtn
from nshtn.core.actions import GroundAction
from nshtn.core.planner import TaskNetwork
from nshtn.core.tasks import TaskInstance
from nshtn.domains.lab import domain as lab
from nshtn.domains.timed import TimedDomain, refine_all, run_episode, timetable
from nshtn.domains.warehouse.timed import timed as warehouse
from nshtn.repair.proposers.search import ReferenceProposer
from nshtn.repair.search import SearchConfig

LAB, WAREHOUSE = lab.timed(), warehouse()


def reference(td: TimedDomain) -> ReferenceProposer:
    return ReferenceProposer(SearchConfig(node_budget=20_000), td.symmetric)


def test_domains_are_well_formed_and_every_value_has_a_basis() -> None:
    assert LAB.domain.validate() == [] and WAREHOUSE.domain.validate() == []
    assert {t.kind for t in lab.load().todos} <= {"design", "assumed", "source"}
    encoded = {s.name for m in lab.methods() for s in m.subtasks}
    assert not encoded & {n for n, a in LAB.domain.actions.items() if a.repair_only}


def test_the_repair_core_names_no_domain() -> None:
    """The laboratory and the warehouse run on the same core as the apron: no module of the
    planner, the ladder, the validator or the retrieval imports a domain."""
    root = Path(nshtn.__file__).parent
    for package in ("core", "repair", "retrieval", "rl", "schedule", "sim"):
        for path in (root / package).rglob("*.py"):
            assert not re.search(r"(from|import) nshtn\.domains", path.read_text(encoding="utf-8")), path


@pytest.mark.parametrize("td", [LAB, WAREHOUSE], ids=["lab", "warehouse"])
def test_a_person_or_machine_does_one_thing_at_a_time(td: TimedDomain) -> None:
    inst = td.instance(3)
    p = refine_all(td, inst.state, inst.network, gaps=False).plan
    assert p is not None
    table = timetable(td, inst.state, p, td.deliverables(inst.state))
    assert set(table.reached) == set(td.deliverables(inst.state))
    used: dict[str, list[tuple[int, int]]] = {}
    for s in p.steps:
        for x in s.action.args:
            if any(td.domain.is_a(inst.state.objects.get(x, ""), t) for t in td.exclusive):
                used.setdefault(x, []).append((table.start[s.index], table.end[s.index]))
    for spans in used.values():
        spans.sort()
        assert all(a[1] <= b[0] for a, b in itertools.pairwise(spans))


@pytest.mark.parametrize("family", LAB.families)
def test_laboratory_families(family: str) -> None:
    ep = run_episode(LAB, family, 1, "v3", proposer=reference(LAB))
    if family in LAB.must_stop:  # no kits and nobody to lend any: the right answer is to stop
        assert ep.status == "stopped" and ep.reason.startswith("stopped safely")
        return
    assert ep.status == "completed", ep.reason
    static = run_episode(LAB, family, 1, "static")
    assert static.status == "stopped"
    replan = run_episode(LAB, family, 1, "replan")
    assert (replan.status == "completed") == (family in ("L1", "L2"))  # encoded alternatives


@pytest.mark.parametrize(("family", "rule"), [("L3", "A6"), ("L4", "A1"), ("L6", "A4"), ("L7", "A4"), ("L10", "A5")])
def test_without_validation_the_shortcut_is_taken(family: str, rule: str) -> None:
    ep = run_episode(LAB, family, 1, "naive")
    assert ep.status == "unsafe" and ep.repairs[-1]["rule"] == rule, (ep.status, ep.reason)


def test_same_seed_same_episode() -> None:
    a, b = (run_episode(LAB, "L6", 2, "v3", proposer=reference(LAB)).row() for _ in range(2))
    a.pop("wall_s"), b.pop("wall_s")
    assert a == b


def test_a_batch_waits_for_every_specimen() -> None:
    inst = LAB.instance(0)
    act = GroundAction("aliquot", ("T1", "B1", "BSC1"))
    check = LAB.domain.applicable(inst.state, act, temporal=False)
    assert not check.ok and "A7" in check.reason
    done = refine_all(LAB, inst.state, TaskNetwork.sequence(TaskInstance.of("accession", "B1")), gaps=False).plan
    assert done is not None
    state = inst.state
    for s in done.steps:
        state = LAB.domain.apply(state, s.action)
    assert LAB.domain.applicable(state, act, temporal=False).ok


@pytest.mark.parametrize("family", ["W1", "W2", "W3", "W4"])
def test_timed_warehouse_families(family: str) -> None:
    ep = run_episode(WAREHOUSE, family, 2, "v3")
    assert ep.status == "completed", ep.reason
    assert run_episode(WAREHOUSE, family, 2, "static").status == "stopped"
