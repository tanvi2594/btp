from __future__ import annotations

import pytest

import toydomain as toy
from nshtn.core.actions import GroundAction as GA
from nshtn.core.methods import Method, SubtaskTemplate
from nshtn.core.planner import FixedRepair, TaskNetwork, plan, transitive_reduction
from nshtn.core.state import pos
from nshtn.core.tasks import TaskInstance

FINISH_T = TaskInstance.of("finish", "t")


def acts(result) -> list[str]:  # type: ignore[no-untyped-def]
    return [str(a) for a in result.plan.actions()]


def test_direct_road_plan() -> None:
    s = toy.world({"t": "a"}, [("a", "shop")])
    r = plan(toy.build(), s, TaskNetwork.sequence(FINISH_T), d_max=10)
    assert r.ok
    assert acts(r) == ["go(t, a, shop)", "paint(t)", "seal(t)"]
    assert ("sealed", "t") in r.final_state.facts


def test_backtracks_over_dead_end() -> None:
    # via b is tried first (objects sorted) and is a dead end; via c reaches the shop
    s = toy.world({"t": "a"}, [("a", "b"), ("a", "c"), ("c", "shop")])
    r = plan(toy.build(), s, TaskNetwork.sequence(FINISH_T), d_max=10)
    assert r.ok
    assert acts(r)[:2] == ["go(t, a, c)", "go(t, c, shop)"]


def test_depth_bound() -> None:
    s = toy.world({"t": "a"}, [("a", "b"), ("b", "c"), ("c", "d"), ("d", "shop")])
    shallow = plan(toy.build(), s, TaskNetwork.sequence(FINISH_T), d_max=3)
    assert not shallow.ok and shallow.failure is not None
    assert shallow.failure.kind == "depth_bound"
    assert plan(toy.build(), s, TaskNetwork.sequence(FINISH_T), d_max=8).ok


def test_failure_reports_task_state_parents_and_methods() -> None:
    s = toy.world({"t": "a"}, [("b", "shop")])  # no road out of a
    r = plan(toy.build(), s, TaskNetwork.sequence(FINISH_T), d_max=10)
    assert not r.ok and r.failure is not None
    f = r.failure
    assert f.task == TaskInstance.of("deliver", "t", "shop")
    assert f.parent_chain == (FINISH_T,)
    assert f.state == s
    assert [m.method_id for m in f.methods_tried] == ["deliver.m_here", "deliver.m_road", "deliver.m_via"]
    assert f.methods_tried[0].failed_literal == pos("at", "t", "shop")
    assert pos("at", "t", "shop") in f.blocked


def test_inapplicable_action_names_its_parent_task() -> None:
    s = toy.world({"t": "a"}, [("a", "shop")], clock=500)  # past deadline: seal's guard fails
    r = plan(toy.build(deadline=100), s, TaskNetwork.sequence(FINISH_T), d_max=10)
    assert not r.ok and r.failure is not None
    assert r.failure.kind == "action_inapplicable"
    assert r.failure.failed_action == GA("seal", ("t",))
    assert r.failure.task == FINISH_T
    assert "T1" in r.failure.reason


def test_temporal_false_skips_temporal_guards() -> None:
    s = toy.world({"t": "a"}, [("a", "shop")], clock=500)
    assert plan(toy.build(deadline=100), s, TaskNetwork.sequence(FINISH_T), d_max=10, temporal=False).ok


def test_assume_gaps_reports_every_gap_in_order() -> None:
    s = toy.world({"t": "a", "u": "x"}, [("b", "shop")])
    net = TaskNetwork.sequence(FINISH_T, TaskInstance.of("finish", "u"))
    r = plan(toy.build(), s, net, d_max=10, assume_gaps=True)
    assert not r.ok
    assert [g.task.id for g in r.gaps if g.task] == ["deliver(t,shop)", "deliver(u,shop)"]
    assert r.failure == r.gaps[0]
    # the assumed goal lets the rest of each turnaround be planned
    assert acts(r) == ["paint(t)", "seal(t)", "paint(u)", "seal(u)"]


def test_fixed_repair_is_used_for_its_task() -> None:
    s = toy.world({"t": "a"}, [("a", "shop"), ("a", "c"), ("c", "shop")])
    fixed = FixedRepair("deliver(t,shop)", (GA("go", ("t", "a", "c")), GA("go", ("t", "c", "shop"))))
    r = plan(toy.build(), s, TaskNetwork.sequence(FINISH_T), d_max=10, fixed=[fixed])
    assert r.ok and acts(r)[:2] == ["go(t, a, c)", "go(t, c, shop)"]


def test_inapplicable_fixed_repair_fails() -> None:
    s = toy.world({"t": "a"}, [("a", "shop")])
    fixed = FixedRepair("deliver(t,shop)", (GA("go", ("t", "a", "c")),))  # no road a->c
    r = plan(toy.build(), s, TaskNetwork.sequence(FINISH_T), d_max=10, fixed=[fixed])
    assert not r.ok and r.failure is not None
    assert r.failure.kind == "action_inapplicable"
    assert r.failure.task == TaskInstance.of("deliver", "t", "shop")


def test_learned_methods_are_optional() -> None:
    domain = toy.build().fork()
    domain.add_learned_method(
        Method(
            "deliver.learned_tow",
            "deliver",
            (("?t", "thing"), ("?p", "place"), ("?from", "place")),
            subtasks=(SubtaskTemplate("tow", ("?t", "?from", "?p")),),
            pre=(pos("at", "?t", "?from"),),
            source="learned",
        )
    )
    s = toy.world({"t": "a"}, [])
    assert not plan(domain, s, TaskNetwork.sequence(FINISH_T), d_max=10, use_learned=False).ok
    r = plan(domain, s, TaskNetwork.sequence(FINISH_T), d_max=10)
    assert r.ok and acts(r)[0] == "tow(t, a, shop)"
    assert toy.build().learned_methods("deliver") == []  # fork did not leak


def test_node_budget() -> None:
    s = toy.world({"t": "a"}, [("a", "shop")])
    r = plan(toy.build(), s, TaskNetwork.sequence(FINISH_T), d_max=10, node_budget=2)
    assert not r.ok and r.budget_exhausted


def test_parallel_tasks_stay_unordered_and_sequence_orders_them() -> None:
    s = toy.world({"t": "a", "u": "b"}, [("a", "shop"), ("b", "shop")])
    tasks = (FINISH_T, TaskInstance.of("finish", "u"))
    par = plan(toy.build(), s, TaskNetwork.parallel(*tasks), d_max=10)
    seq = plan(toy.build(), s, TaskNetwork.sequence(*tasks), d_max=10)
    assert par.ok and seq.ok
    assert len(par.plan.edges) == 4  # two independent chains of three steps
    assert len(seq.plan.edges) == 5  # one chain of six


def test_duplicate_tasks_get_distinct_stable_ids() -> None:
    s = toy.world({"t": "a"}, [("a", "shop")])
    deliver = TaskInstance.of("deliver", "t", "shop")
    again = TaskInstance.of("deliver", "t", "shop", occurrence=1)
    r = plan(toy.build(), s, TaskNetwork.sequence(deliver, again), d_max=10)
    assert r.ok and again.id == "deliver(t,shop)#1"


def test_top_level_action_and_bad_inputs() -> None:
    s = toy.world({"t": "shop"}, [])
    assert acts(plan(toy.build(), s, TaskNetwork.sequence(GA("paint", ("t",))), d_max=1)) == ["paint(t)"]
    with pytest.raises(ValueError):
        plan(toy.build(), s, TaskNetwork.sequence(GA("fly", ("t",))), d_max=1)
    with pytest.raises(ValueError):
        plan(toy.build(), s, TaskNetwork.sequence(FINISH_T), d_max=0)


def test_transitive_reduction() -> None:
    assert transitive_reduction(3, {(0, 1), (1, 2), (0, 2)}) == {(0, 1), (1, 2)}
    assert transitive_reduction(4, {(0, 2), (1, 2), (2, 3), (0, 3)}) == {(0, 2), (1, 2), (2, 3)}
    with pytest.raises(ValueError):
        transitive_reduction(2, {(1, 0)})


def test_skip_satisfied_re_refines_a_partly_done_task() -> None:
    # the thing already reached the shop and was painted: only sealing is left
    s = toy.world({"t": "shop"}, [("a", "shop")]).with_facts(add=[("painted", "t")])
    redo = plan(toy.build(), s, TaskNetwork.sequence(FINISH_T), d_max=10)
    assert acts(redo) == ["paint(t)", "seal(t)"]  # without skipping, paint is planned again
    resumed = plan(toy.build(), s, TaskNetwork.sequence(FINISH_T), d_max=10, skip_satisfied=True)
    assert resumed.ok and acts(resumed) == ["seal(t)"]
