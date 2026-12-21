"""The apron model as PDDL and HDDL (nshtn.domains.apron.export)."""

from __future__ import annotations

import re

import pytest

from nshtn.core.planner import plan
from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.export import ApronExporter
from nshtn.domains.apron.generator import generate, network

CFG = load_apron().cfg
CFG = CFG.model_copy(update={"traffic": CFG.traffic.model_copy(update={"tails": 1})})
DOMAIN = build_domain(CFG)
START = generate(CFG, 0).state()


def balanced(text: str) -> bool:
    depth = 0
    for c in re.sub(r";.*", "", text):
        depth += (c == "(") - (c == ")")
        if depth < 0:
            return False
    return depth == 0


@pytest.mark.parametrize("linear", [False, True])
def test_hddl_is_well_formed(linear: bool) -> None:
    out = ApronExporter(CFG, DOMAIN, START).hddl(linear=linear)
    assert balanced(out.domain) and balanced(out.problem)
    assert ("(:method" in out.domain) and (":htn" in out.problem)


def test_a_plan_survives_the_round_trip() -> None:
    """This project's plan, written in the exported names and read back, is the same plan."""
    planner = CFG.environment.planner
    found = plan(DOMAIN, START, network(), d_max=planner.d_max, node_budget=planner.node_budget)
    assert found.plan is not None
    last = found.plan.steps[-1].action
    out = ApronExporter(CFG, DOMAIN, START).pddl(DOMAIN.ground(last).pre)
    assert balanced(out.domain) and balanced(out.problem)
    names = {v: k for k, v in out.objects.items()}
    for step in found.plan.steps:
        a = step.action
        lines = []
        for name, (schema, template, params) in out.actions.items():
            if schema != a.name:
                continue
            bound = dict(zip(template, a.args, strict=True))
            if all(bound[x] == x for x in template if x not in params):
                lines.append("(" + " ".join([name, *(names[bound[x]] for x in params)]) + ")")
        assert a in out.read(lines), a
