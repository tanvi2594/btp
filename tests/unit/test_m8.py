"""M8: statistics, the "no validation" gate, and the baselines' building blocks."""

from __future__ import annotations

import math

import pytest
from test_repair_toy import CTX, DELIVER, GOOD, SITE, p

from nshtn.analysis.stats import holm, mcnemar, wilcoxon, wilson
from nshtn.core.actions import GroundAction as GA
from nshtn.repair.ladder import Ladder, LadderConfig
from nshtn.repair.proposers.stub import StubProposer
from nshtn.repair.search import SearchConfig
from nshtn.repair.validator import FORMAT_ONLY, Validator
from nshtn.schedule.cpsat import _topological

# ---- statistics ----------------------------------------------------------------------


def test_wilson_matches_known_values() -> None:
    lo, hi = wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-4) and hi == pytest.approx(0.7634, abs=1e-4)
    assert wilson(0, 10)[0] == 0.0 and wilson(0, 10)[1] == pytest.approx(0.2775, abs=1e-4)
    assert wilson(0, 0) == (0.0, 1.0)


def test_mcnemar_exact() -> None:
    a = [True] * 5 + [False] * 5
    b = [False] * 5 + [False] * 5
    r = mcnemar(a, b)
    assert (r.a_only, r.b_only, r.both, r.neither) == (5, 0, 0, 5)
    assert r.p == pytest.approx(2 / 32)
    assert r.diff == pytest.approx(0.5)
    r2 = mcnemar([True] * 9 + [False], [False] * 9 + [True])
    assert r2.p == pytest.approx(2 * 11 / 1024)
    assert mcnemar([True, False], [True, False]).p == 1.0  # no discordant pair


def test_holm_is_step_down_and_monotone() -> None:
    adj = holm({"a": 0.01, "b": 0.04, "c": 0.03})
    assert adj == {"a": pytest.approx(0.03), "c": pytest.approx(0.06), "b": pytest.approx(0.06)}
    assert holm({"x": 0.6, "y": 0.7}) == {"x": 1.0, "y": 1.0}


def test_wilcoxon_exact_and_normal() -> None:
    r = wilcoxon([1, 2, 3, 4, 5])
    assert r.exact and r.w_plus == 15 and r.p == pytest.approx(2 / 32) and r.r_rb == 1.0
    assert wilcoxon([0, 0, 0]).p == 1.0
    tied = wilcoxon([1, 1, -1, 2, 2, 3])  # average ranks for ties
    assert tied.w_plus + tied.w_minus == pytest.approx(21)
    diffs = [((i * 7) % 11) - 4 for i in range(40)]
    exact, approx = wilcoxon(diffs, exact_limit=100), wilcoxon(diffs, exact_limit=0)
    assert not approx.exact and math.isclose(exact.p, approx.p, abs_tol=0.03)


# ---- the "no validation" gate ----------------------------------------------------------


def test_format_only_gate_lets_wrong_repairs_through() -> None:
    gate = Validator(FORMAT_ONLY)
    wrong = p(GA("go", ("t", "x", "y")))  # executable, but the thing is not at the shop (check 6)
    assert gate.validate(wrong, CTX).admitted
    assert Validator().validate(wrong, CTX).rejection.check_id == 6  # type: ignore[union-attr]
    assert not gate.validate(p(GA("teleport", ("t", "shop"))), CTX).admitted  # not an action (check 3)
    assert gate.validate(p(*GOOD), CTX).admitted


def test_gated_ladder_admits_the_first_proposal_and_records_the_shadow_verdict() -> None:
    no_search = LadderConfig(search=SearchConfig(node_budget=0))
    stub = StubProposer({"deliver": [[("go", ("?task.0", "x", "y"))]]})
    out = Ladder(SITE, Validator(), no_search, proposer=stub, gate=Validator(FORMAT_ONLY)).run(DELIVER)
    assert out.status == "admitted" and out.rung == "proposer" and out.gated
    assert out.shadow is not None and out.shadow.check_id == 6
    # without the gate the same proposal is rejected and the gap is not repaired by it
    out2 = Ladder(SITE, Validator(), no_search, proposer=stub).run(DELIVER)
    assert not out2.gated and out2.shadow is None


# ---- scheduler order -------------------------------------------------------------------


def test_topological_order_handles_backward_edges_and_rejects_cycles() -> None:
    preds = {0: [], 1: [(2, 0)], 2: []}  # an edge from step 2 to step 1
    assert _topological([0, 1, 2], preds) == [0, 2, 1]
    with pytest.raises(ValueError, match="cycle"):
        _topological([0, 1], {0: [(1, 0)], 1: [(0, 0)]})


def test_full_replanning_keeps_turnarounds_under_way() -> None:
    # regression: the bank task reaches only pending visits, so a turnaround that has
    # begun must be added to the network, or full replanning silently drops the aircraft
    from nshtn.core.state import State
    from nshtn.domains.apron.simulation import ApronAdapter

    adapter = ApronAdapter(["V01a", "V02a", "V03a"])
    state = State(facts=frozenset({("turn_open", "V01a"), ("turn_open", "V03a"), ("pending_turn", "V02a")}))
    net = adapter.bank_network(state, ["V03a", "V02a", "V01a"])  # order of finishing
    names = [(t.name, t.args) for t in net.items]
    # begun turnarounds first, in the order given: V03a may still hold the stand V01a needs
    assert names[:3] == [("turnaround", ("V03a",)), ("turnaround", ("V01a",)), ("operate_bank", ("BANK",))]
    assert ("turnaround", ("V02a",)) not in names  # still pending: operate_bank reaches it
    assert net.order == ()


def test_left_shift_order_respects_zero_length_predecessors() -> None:
    # regression (KeyError in left_shift): a zero-length step starting with a successor
    # of lower index must still come first; otherwise the order is start, then index
    from nshtn.schedule.cpsat import _by_start

    preds = {1: [(5, 0)], 2: [], 5: [], 7: [(2, 0)]}
    at = {1: 100, 2: 50, 5: 100, 7: 90}
    assert _by_start(preds, preds, at) == [2, 7, 5, 1]
    # no conflict: the same as sorting by (start, index)
    plain = {1: [], 2: [(1, 0)], 3: []}
    times = {1: 10, 2: 20, 3: 15}
    assert _by_start(plain, plain, times) == sorted(plain, key=lambda j: (times[j], j))
    # a zero-length cycle does not crash
    cyc = {1: [(2, 0)], 2: [(1, 0)]}
    assert sorted(_by_start(cyc, cyc, {1: 5, 2: 5})) == [1, 2]
