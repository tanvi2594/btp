"""RL-1 training: reward, datasets from recorded gaps, SFT, DPO and GRPO.

Reward (PLAN.md c17, decision A4): an admitted repair scores 1 (the stability and cost
terms are set to zero here; their weights are experiment parameters), a rejected one
0.5 * (j - 1) / 10 where j is the first failed check, so a proposal that gets further
through the checks scores more.

- SFT: maximum likelihood of the admitted repairs recorded on the training seeds
  (behaviour cloning of the search and reference proposers).
- DPO (Rafailov et al., 2023): for pairs (admitted, rejected) at the same gap,
  -log sigmoid(beta * [(log pi(y_w) - log pi_ref(y_w)) - (log pi(y_l) - log pi_ref(y_l))]),
  pi_ref = the SFT policy.
- GRPO (Shao et al., 2024): groups of G rollouts per gap from the current policy, rewards
  from the live validator, advantages normalised within the group, the clipped
  policy-ratio objective, and a proximal penalty to the reference weights in place of the
  KL term.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

import numpy as np

from nshtn.repair.proposal import Verdict
from nshtn.repair.recorder import RecordedGap
from nshtn.rl.features import DIM, Featurizer
from nshtn.rl.policy import LinearPolicy, Trajectory


def rl1_reward(admitted: bool, first_failed: int | None, completed: bool | None = None) -> float:
    if admitted:
        return 0.5 if completed is False else 1.0  # A4: admitted but the episode then fails -> j = 11
    j = first_failed or 1
    return 0.5 * (j - 1) / 10


def verdict_reward(v: Verdict) -> float:
    return rl1_reward(v.admitted, v.first_failed_check)


class Adam:
    def __init__(self, lr: float = 0.05, b1: float = 0.9, b2: float = 0.999, eps: float = 1e-8) -> None:
        self.lr, self.b1, self.b2, self.eps = lr, b1, b2, eps
        self.m = np.zeros(DIM)
        self.v = np.zeros(DIM)
        self.t = 0

    def ascend(self, w: np.ndarray, grad: np.ndarray) -> None:
        self.t += 1
        idx = np.flatnonzero(grad)
        g = grad[idx]
        self.m[idx] = self.b1 * self.m[idx] + (1 - self.b1) * g
        self.v[idx] = self.b2 * self.v[idx] + (1 - self.b2) * g * g
        mh = self.m[idx] / (1 - self.b1**self.t)
        vh = self.v[idx] / (1 - self.b2**self.t)
        w[idx] += self.lr * mh / (np.sqrt(vh) + self.eps)


# ---- datasets ------------------------------------------------------------------------


@dataclass
class GapData:
    gap: RecordedGap
    expert: list[Trajectory] = field(default_factory=list)
    rejected: list[tuple[Trajectory, int]] = field(default_factory=list)  # (trajectory, first failed check)


def build_dataset(
    fz: Featurizer, gaps: Iterable[RecordedGap], max_rejected: int = 4, include_traps: bool = True
) -> list[GapData]:
    gaps = list(gaps)
    # trap probes are validated in their own context (no candidates) at the same gap: merge them in
    probes: dict[tuple[object, ...], list[object]] = {}
    for g in gaps:
        if not g.candidates:
            probes.setdefault((g.family, g.seed, g.task.id, g.state.time, len(g.state.facts)), []).extend(g.verdicts)
    out = []
    for g in gaps:
        if not g.candidates:
            continue
        g.verdicts.extend(probes.pop((g.family, g.seed, g.task.id, g.state.time, len(g.state.facts)), []))  # type: ignore[arg-type]
        info = fz.info(g.task, g.goal, g.state, g.candidates, g.focus)
        data = GapData(g)
        seen = set()
        for v in g.admitted:
            key = tuple(v.actions or ())
            if v.source == "trap" or key in seen:
                continue
            seen.add(key)
            data.expert.append(LinearPolicy.replay(fz, info, list(key), g.k_max))
        rej = sorted(
            (v for v in g.rejected if (include_traps or v.source != "trap") and (v.check or 0) > 1),
            key=lambda v: -(v.check or 0),
        )
        for v in rej:
            key = tuple(v.actions or ())
            if key in seen or len(data.rejected) >= max_rejected or len(key) > g.k_max:
                continue
            seen.add(key)
            data.rejected.append((LinearPolicy.replay(fz, info, list(key), g.k_max), v.check or 1))
        if data.expert or data.rejected:
            out.append(data)
    return out


# ---- SFT ----------------------------------------------------------------------------


def sft(
    data: Sequence[GapData], epochs: int = 8, lr: float = 0.05, l2: float = 1e-4, seed: int = 0
) -> tuple[LinearPolicy, list[dict[str, float]]]:
    policy = LinearPolicy()
    opt = Adam(lr)
    rng = np.random.default_rng(seed)
    trajs = [t for d in data for t in d.expert]
    log = []
    for ep in range(epochs):
        order = rng.permutation(len(trajs))
        nll, n = 0.0, 0
        for i in order:
            grad = np.zeros(DIM)
            for step in trajs[i].steps:
                policy.add_grad(grad, step, 1.0)
            grad -= l2 * policy.w
            opt.ascend(policy.w, grad)
        for t in trajs:
            nll -= policy.traj_logp(t)
            n += 1
        acc = _step_accuracy(policy, trajs)
        log.append({"epoch": ep + 1, "nll": nll / max(n, 1), "step_accuracy": acc})
    return policy, log


def _step_accuracy(policy: LinearPolicy, trajs: Sequence[Trajectory]) -> float:
    hit = tot = 0
    for t in trajs:
        for s in t.steps:
            tot += 1
            hit += int(np.argmax(policy.probs(s.feats)) == s.chosen)
    return hit / max(tot, 1)


# ---- DPO ----------------------------------------------------------------------------


def dpo(
    data: Sequence[GapData],
    ref: LinearPolicy,
    epochs: int = 6,
    beta: float = 0.5,
    lr: float = 0.02,
    seed: int = 0,
) -> tuple[LinearPolicy, list[dict[str, float]]]:
    policy = ref.copy()
    opt = Adam(lr)
    pairs = [(w, l_) for d in data for w in d.expert for l_, _ in d.rejected]
    ref_lp = {id(t): ref.traj_logp(t) for p in pairs for t in p}
    rng = np.random.default_rng(seed)
    log = []
    for ep in range(epochs):
        loss = 0.0
        wins = 0
        for i in rng.permutation(len(pairs)):
            yw, yl = pairs[i]
            margin = beta * ((policy.traj_logp(yw) - ref_lp[id(yw)]) - (policy.traj_logp(yl) - ref_lp[id(yl)]))
            sig = 1 / (1 + math.exp(-max(-50.0, min(50.0, margin))))
            loss += -math.log(sig + 1e-12)
            grad = np.zeros(DIM)
            scale = beta * (1 - sig)
            for s in yw.steps:
                policy.add_grad(grad, s, scale)
            for s in yl.steps:
                policy.add_grad(grad, s, -scale)
            opt.ascend(policy.w, grad)
        for yw, yl in pairs:
            wins += int(policy.traj_logp(yw) > policy.traj_logp(yl))
        log.append({"epoch": ep + 1, "loss": loss / max(len(pairs), 1), "pair_accuracy": wins / max(len(pairs), 1)})
    return policy, log


# ---- GRPO ---------------------------------------------------------------------------


def grpo_update(
    policy: LinearPolicy,
    groups: Sequence[Sequence[Trajectory]],
    ref: LinearPolicy,
    lr: float = 0.02,
    clip: float = 0.2,
    prox: float = 1e-3,
    passes: int = 2,
    temperature: float = 1.0,
) -> dict[str, float]:
    """One GRPO update from groups of rollouts (each trajectory carries its reward and the
    log-probabilities of the policy that sampled it). ``temperature``: the one the rollouts
    were sampled at; the policy that is updated is the one that explored."""
    opt = Adam(lr)
    used = 0
    for _ in range(passes):
        grad = np.zeros(DIM)
        for group in groups:
            r = np.array([t.reward for t in group])
            if r.std() < 1e-9:
                continue  # no signal: every rollout scored the same
            adv = (r - r.mean()) / (r.std() + 1e-6)
            for t, a in zip(group, adv, strict=True):
                for s in t.steps:
                    ratio = math.exp(policy.step_logp(s, temperature) - s.old_logp)
                    if (a > 0 and ratio > 1 + clip) or (a < 0 and ratio < 1 - clip):
                        continue  # clipped: no gradient
                    policy.add_grad(grad, s, a * ratio / len(group), temperature)
            used += 1
        grad -= prox * (policy.w - ref.w)
        opt.ascend(policy.w, grad)
    rewards = [t.reward for g in groups for t in g]
    return {
        "groups": float(len(groups)),
        "groups_with_signal": used / max(passes, 1),
        "mean_reward": float(np.mean(rewards)) if rewards else 0.0,
        "admitted_share": float(np.mean([t.reward >= 1.0 for t in rewards_trajs(groups)])) if rewards else 0.0,
    }


def rewards_trajs(groups: Sequence[Sequence[Trajectory]]) -> list[Trajectory]:
    return [t for g in groups for t in g]
