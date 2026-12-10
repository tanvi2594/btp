"""Classical state-space baselines (A*, GBFS, h_add) on a one-aircraft apron bank."""

from __future__ import annotations

import pytest

from nshtn.baselines.statespace import HAdd, StateSpaceConfig, statespace_search
from nshtn.core.state import neg, pos
from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.generator import generate
from nshtn.repair.search import SearchConfig, _Grounder

CFG = load_apron().cfg
DOMAIN = build_domain(CFG)
ONE = CFG.model_copy(update={"traffic": CFG.traffic.model_copy(update={"tails": 1})})
START = generate(ONE, 0).state()
VISIT = next(f[1] for f in START.facts if f[0] == "pending_turn")


@pytest.mark.parametrize(
    ("algorithm", "heuristic"), [("astar", "goal_count"), ("gbfs", "goal_count"), ("gbfs", "hadd")]
)
def test_finds_a_short_plan(algorithm: str, heuristic: str) -> None:
    goal = {pos("turn_open", VISIT), neg("pending_turn", VISIT)}
    res = statespace_search(
        DOMAIN,
        START,
        goal,
        cfg=StateSpaceConfig(algorithm=algorithm, heuristic=heuristic, wall_s=60),  # type: ignore[arg-type]
    )
    assert res.plan is not None and [a.name for a in res.plan] == ["open_turnaround"]
    s = START
    for ga in res.plan:
        assert DOMAIN.applicable(s, ga, temporal=False).ok
        s = DOMAIN.apply(s, ga)
    assert all(s.holds(lit) for lit in goal)


def test_hadd_is_zero_at_the_goal_and_positive_before() -> None:
    goal = frozenset({pos("turn_open", VISIT)})
    grounder = _Grounder(DOMAIN, sorted(DOMAIN.actions), {}, frozenset(), SearchConfig())
    h = HAdd(DOMAIN, grounder, goal, START)
    assert h(START) == 1
    after = DOMAIN.apply(START, next(a for a in grounder.successors(START) if a.name == "open_turnaround"))
    assert h(after) == 0


def test_accept_can_refuse_solutions() -> None:
    goal = {pos("turn_open", VISIT)}
    offered: list[int] = []

    def accept(seq: list[object]) -> bool:
        offered.append(len(seq))
        return False

    res = statespace_search(
        DOMAIN, START, goal, cfg=StateSpaceConfig(max_solutions=2, max_len=3, wall_s=60), accept=accept
    )
    assert res.accepted is None and len(offered) == 2 and len(res.solutions) == 2


def test_budget_stops_an_unsolvable_search() -> None:
    goal = {pos("departed", VISIT)}  # dozens of actions away
    res = statespace_search(DOMAIN, START, goal, cfg=StateSpaceConfig(node_budget=50, wall_s=60))
    assert res.plan is None and res.budget_hit and res.nodes == 50
