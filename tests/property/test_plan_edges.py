"""The plan's partial order is sound: every linearisation consistent with its edges is
executable and reaches the same facts as the planner's own order."""

from __future__ import annotations

import random

from hypothesis import given, settings
from hypothesis import strategies as st

from nshtn.core.planner import PartialOrderPlan, plan
from nshtn.domains.warehouse import generator as gen
from nshtn.domains.warehouse.domain import build_domain

CFG = gen.load().cfg
DOMAIN = build_domain(CFG)


def random_linearisation(p: PartialOrderPlan, rnd: random.Random) -> list[int]:
    preds = {s.index: set(p.predecessors(s.index)) for s in p.steps}
    done: list[int] = []
    remaining = set(preds)
    while remaining:
        ready = sorted(i for i in remaining if preds[i] <= set(done))
        pick = rnd.choice(ready)
        done.append(pick)
        remaining.remove(pick)
    return done


@settings(max_examples=40, deadline=None)
@given(seed=st.integers(0, 10_000), rnd=st.randoms(use_true_random=False))
def test_any_consistent_linearisation_executes(seed: int, rnd: random.Random) -> None:
    inst = gen.generate(CFG, seed)
    start = inst.state()
    result = plan(DOMAIN, start, gen.top_network(inst), d_max=CFG.d_max)
    assert result.ok and result.plan is not None and result.final_state is not None
    state = start
    for index in random_linearisation(result.plan, rnd):
        action = result.plan.steps[index].action
        assert DOMAIN.applicable(state, action).ok, f"step {index} {action} not applicable"
        state = DOMAIN.apply(state, action)
    assert state.facts == result.final_state.facts
    assert dict(state.fluents) == dict(result.final_state.fluents)
