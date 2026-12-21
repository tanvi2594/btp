"""Name-free features and GRPO at a temperature (v3.3)."""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest

from nshtn.core.domain import Domain
from nshtn.core.planner import TaskNetwork
from nshtn.core.tasks import TaskInstance
from nshtn.domains.lab import domain as lab
from nshtn.domains.timed import refine_all
from nshtn.repair.settings import load_repair_settings
from nshtn.retrieval.relevance import relevance_closure
from nshtn.rl.abstract import AbstractFeaturizer
from nshtn.rl.features import DIM, GapInfo
from nshtn.rl.policy import LinearPolicy, Trajectory
from nshtn.rl.train import grpo_update

TD = lab.timed()
K = load_repair_settings().k_max


def gap() -> tuple[AbstractFeaturizer, GapInfo]:
    """A specimen whose label is unreadable (L3)."""
    inst = TD.instance(0)
    state = inst.state.with_facts(delete=[("labelled", "S01")])
    task = TaskInstance.of("account", "S01")
    assert refine_all(TD, state, TaskNetwork.sequence(task), gaps=False).plan is None
    goal = TD.domain.task_goal(task)
    closure = relevance_closure(TD.domain, state, goal, (), 4)
    fz = AbstractFeaturizer(TD.domain, TD.symmetric)
    return fz, fz.info(task, goal, state, closure, TD.focus(task, state))


def test_renaming_the_domain_does_not_change_a_feature() -> None:
    fz, info = gap()
    act = next(a for a in fz.options(info, info.state, []) if a.name == "relabel")
    plain = fz.action_features(info, info.state, [], act, 1)
    d = TD.domain
    renamed = [dataclasses.replace(a, name="x9") if a.name == "relabel" else a for a in d.actions.values()]
    twin = Domain(
        "other", list(d.types.values()), list(d.predicates.values()), renamed, [*d.tasks.values()], [], d.rules
    )
    other = AbstractFeaturizer(twin, TD.symmetric)
    schemas = frozenset("x9" if s == "relabel" else s for s in info.schemas)
    changed = dataclasses.replace(info, schemas=schemas)
    assert sorted(other.action_features(changed, info.state, [], dataclasses.replace(act, name="x9"), 1)) == sorted(
        plain
    )


def test_the_goal_is_one_layer_from_its_achiever() -> None:
    fz, info = gap()
    layers = fz.layers(info)
    assert layers["register"] == 0 and layers["relabel"] == 1


def test_a_temperature_flattens_the_policy_and_scales_the_gradient() -> None:
    fz, info = gap()
    rng = np.random.default_rng(0)
    policy = LinearPolicy(rng.normal(size=DIM))
    traj = policy.rollout(fz, info, K, rng, temperature=2.0)
    step = traj.steps[0]
    assert step.old_logp == pytest.approx(policy.step_logp(step, 2.0))
    assert max(policy.probs(step.feats, 2.0)) < max(policy.probs(step.feats, 1.0))
    grad = np.zeros(DIM)
    policy.add_grad(grad, step, 1.0, 2.0)
    eps, i = 1e-5, int(step.feats[step.chosen][0])
    up = policy.copy()
    up.w[i] += eps
    assert grad[i] == pytest.approx((up.step_logp(step, 2.0) - policy.step_logp(step, 2.0)) / eps, abs=1e-4)


def test_grpo_raises_the_rewarded_repair_and_skips_a_group_without_signal() -> None:
    fz, info = gap()
    rng = np.random.default_rng(1)
    policy = LinearPolicy()
    group: list[Trajectory] = []
    while len({str(t.actions) for t in group}) < 2 or len(group) < 8:
        group.append(policy.rollout(fz, info, K, rng, temperature=2.0))
    good = str(group[0].actions)
    for t in group:
        t.reward = 1.0 if str(t.actions) == good else 0.2
    before = math.exp(policy.traj_logp(group[0]))
    stats = grpo_update(policy, [group], LinearPolicy(), lr=0.1, temperature=2.0)
    assert stats["groups_with_signal"] == 1 and math.exp(policy.traj_logp(group[0])) > before
    for t in group:
        t.reward = 1.0
    same = policy.copy()
    assert grpo_update(same, [group], policy, temperature=2.0)["groups_with_signal"] == 0
    assert np.allclose(same.w, policy.w)
