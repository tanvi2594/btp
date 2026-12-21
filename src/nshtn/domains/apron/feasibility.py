"""Is a generated bank worth disrupting? (filter of the instance generator, PLAN.md A50)

A bank is feasible if, when nothing goes wrong, every departure can leave within
``MAX_NOMINAL_DELAY_S`` of its target off-block time, half of the delay after which a flight
counts as failed (rule C10), so a disruption meets a bank with time in hand: the HTN planner plans it and CP-SAT
schedules the plan with median durations and planned arrival times. It must also contain a
visit that every disruption family can target, so that all families run on every seed. The
check looks only at the undisturbed plan. It runs no simulation and no disruption, so it
cannot favour any method of recovery.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from nshtn.core.domain import Domain
from nshtn.core.planner import plan
from nshtn.domains.apron import families as fam
from nshtn.domains.apron.config import ApronConfig
from nshtn.domains.apron.generator import generate, network
from nshtn.domains.apron.simulation import ApronScheduler
from nshtn.families import FamilySpec
from nshtn.sim.engine import Fixed

MAX_NOMINAL_DELAY_S = 1800


@dataclass(frozen=True)
class Feasibility:
    ok: bool
    reason: str
    worst_delay_s: int = 0


def assess(cfg: ApronConfig, domain: Domain, seed: int, draw: int, families: Iterable[FamilySpec] = ()) -> Feasibility:
    instance = generate(cfg, seed, draw)
    planner = cfg.environment.planner
    result = plan(
        domain, instance.state(), network(), d_max=planner.d_max, node_budget=planner.node_budget, use_learned=False
    )
    if not result.ok or result.plan is None:
        return Feasibility(False, "no plan")
    stands = {v.id: v.stand for v in instance.visits if v.stand}
    stands |= {s.action.args[0]: s.action.args[1] for s in result.plan.steps if s.action.name == "allocate_stand"}
    for family in families:
        try:
            fam.choose_target(instance, fam.overrides(family).target, stands)
        except LookupError:
            return Feasibility(False, f"no target for {family.id}")
    scheduler = ApronScheduler(domain, cfg, 0)
    actions = {s.index: s.action for s in result.plan.steps}
    spec, schedule = scheduler.build(result.plan, actions, instance.state(), Fixed({}, {}, {}))
    if not schedule.start:
        return Feasibility(False, f"no schedule ({schedule.status})")
    worst = max(schedule.lateness(spec).values(), default=0)
    if worst > MAX_NOMINAL_DELAY_S:
        return Feasibility(False, "a departure is over 30 min late in the undisturbed plan", worst)
    return Feasibility(True, "", worst)


def first_feasible(
    cfg: ApronConfig, domain: Domain, seed: int, families: Iterable[FamilySpec] = (), max_draws: int = 50
) -> tuple[int, list[Feasibility]]:
    """The first feasible draw of a seed, and the assessment of every draw looked at."""
    families = list(families)
    tried: list[Feasibility] = []
    for draw in range(max_draws):
        tried.append(assess(cfg, domain, seed, draw, families))
        if tried[-1].ok:
            return draw, tried
    raise RuntimeError(f"seed {seed}: no feasible bank in {max_draws} draws")
