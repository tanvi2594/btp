"""The log-linear repair policy: sampling, replay, log-probabilities and gradients.

pi(o | s, prefix) = softmax_o( w . phi(o) ) over the applicable actions and STOP (STOP is
masked at the first step: a repair has 1 to k_max actions). A trajectory stores, per step,
the options' feature index arrays and the chosen option, so gradients can be recomputed
for any weights (offline SFT and DPO, the GRPO update).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from nshtn.core.actions import GroundAction
from nshtn.rl.features import DIM, Featurizer, GapInfo


@dataclass
class Step:
    feats: list[np.ndarray]  # one index array per option; the last option is STOP if stop_ok
    chosen: int
    old_logp: float = 0.0


@dataclass
class Trajectory:
    actions: list[GroundAction]
    steps: list[Step] = field(default_factory=list)
    reward: float = 0.0
    gap: str = ""


def _logits(w: np.ndarray, feats: Sequence[np.ndarray]) -> np.ndarray:
    return np.array([w[f].sum() for f in feats], dtype=np.float64)


def _softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max()
    e = np.exp(z)
    return e / e.sum()


class LinearPolicy:
    def __init__(self, w: np.ndarray | None = None) -> None:
        self.w = np.zeros(DIM, dtype=np.float64) if w is None else w

    def copy(self) -> LinearPolicy:
        return LinearPolicy(self.w.copy())

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        nz = np.flatnonzero(self.w)
        np.savez_compressed(path, idx=nz, val=self.w[nz])

    @staticmethod
    def load(path: Path) -> LinearPolicy:
        data = np.load(path)
        w = np.zeros(DIM, dtype=np.float64)
        w[data["idx"]] = data["val"]
        return LinearPolicy(w)

    # ---- per step --------------------------------------------------------------------

    def probs(self, feats: Sequence[np.ndarray], temperature: float = 1.0) -> np.ndarray:
        return _softmax(_logits(self.w, feats) / temperature)

    def step_logp(self, step: Step, temperature: float = 1.0) -> float:
        return float(np.log(self.probs(step.feats, temperature)[step.chosen] + 1e-300))

    def traj_logp(self, traj: Trajectory) -> float:
        return sum(self.step_logp(s) for s in traj.steps)

    def add_grad(self, grad: np.ndarray, step: Step, scale: float, temperature: float = 1.0) -> None:
        """grad += scale * d log pi(chosen) / dw = scale / temperature * (phi(chosen) - E_pi[phi])."""
        p = self.probs(step.feats, temperature)
        scale /= temperature
        np.add.at(grad, step.feats[step.chosen], scale)
        for f, pi in zip(step.feats, p, strict=True):
            if pi > 1e-12:
                np.add.at(grad, f, -scale * pi)

    # ---- rollouts --------------------------------------------------------------------

    def rollout(
        self,
        fz: Featurizer,
        info: GapInfo,
        k_max: int,
        rng: np.random.Generator | None = None,
        greedy: bool = False,
        temperature: float = 1.0,
    ) -> Trajectory:
        state = info.state
        prefix: list[GroundAction] = []
        steps: list[Step] = []
        for k in range(k_max + 1):
            unmet = fz.unmet(info, state)
            opts = fz.options(info, state, prefix) if k < k_max else []
            feats = [fz.action_features(info, state, prefix, a, unmet) for a in opts]
            stop_ok = k > 0
            if stop_ok:
                feats.append(fz.stop_features(info, state, prefix, unmet))
            if not feats:
                break
            p = self.probs(feats, temperature)
            i = int(np.argmax(p)) if greedy or rng is None else int(rng.choice(len(p), p=p))
            steps.append(Step(feats, i, float(np.log(p[i] + 1e-300))))
            if stop_ok and i == len(feats) - 1:
                break
            ga = opts[i]
            prefix.append(ga)
            state = fz.domain.apply(state, ga)
        return Trajectory(prefix, steps)

    @staticmethod
    def replay(fz: Featurizer, info: GapInfo, actions: Sequence[GroundAction], k_max: int = 4) -> Trajectory:
        """The trajectory that produces ``actions`` then STOPs (an action the shield would
        not offer, e.g. a rejected non-executable one, is added as an extra option)."""
        state = info.state
        prefix: list[GroundAction] = []
        steps: list[Step] = []
        for ga in actions:
            unmet = fz.unmet(info, state)
            opts = fz.options(info, state, prefix)
            if ga not in opts:
                opts = [*opts, ga]
            feats = [fz.action_features(info, state, prefix, a, unmet) for a in opts]
            if prefix:
                feats.append(fz.stop_features(info, state, prefix, unmet))
            steps.append(Step(feats, opts.index(ga)))
            prefix.append(ga)
            state = fz.domain.apply(state, ga)
        unmet = fz.unmet(info, state)
        last = fz.options(info, state, prefix) if len(prefix) < k_max else []
        feats = [fz.action_features(info, state, prefix, a, unmet) for a in last]
        feats.append(fz.stop_features(info, state, prefix, unmet))
        steps.append(Step(feats, len(feats) - 1))
        return Trajectory(list(actions), steps)
