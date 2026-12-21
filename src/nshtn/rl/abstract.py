"""Name-free features: what an action does for the gap, in terms every domain shares.

No schema, task, predicate, type or rule name enters a feature, so a policy trained on some
domains runs in another one without retraining (hypothesis H8). What is left:

- how far the action is from the goal: its layer in the backward closure of the unmet goal
  predicates and of what the blocking rules read;
- whether it closes the gap, how many goal literals it meets, what it undoes;
- the roles of the facts it makes true (resource, certificate, committed item, ...);
- whether only repairs use it, whether one of its rules is checked after generation only;
- how long it takes next to the domain's typical action, and how it links to the prefix.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import median

import numpy as np

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.state import State
from nshtn.rl.features import Featurizer, GapInfo, hkey

MAX_LAYER = 4


def _clip(x: int, low: int, high: int) -> int:
    return max(low, min(high, x))


class AbstractFeaturizer(Featurizer):
    def __init__(self, domain: Domain, symmetric_types: Sequence[str] = (), max_preds: int = 10) -> None:
        super().__init__(domain, symmetric_types, max_preds)
        times = [a.duration.median_s for a in domain.actions.values() if a.duration.median_s]
        self.typical_s = float(median(times)) if times else 1.0
        self._layers: tuple[GapInfo, dict[str, int]] | None = None

    def layers(self, info: GapInfo) -> dict[str, int]:
        if self._layers is not None and self._layers[0] is info:
            return self._layers[1]
        rules = self.domain.rules
        front = {g.atom[0] for g in info.goal if not info.state.holds(g)}
        for rid in info.rules:
            if rid in rules:
                front |= set(rules[rid].reads)
        depth: dict[str, int] = {}
        seen: set[str] = set()
        for level in range(MAX_LAYER):
            seen |= front
            new = [
                n for n in info.schemas if n not in depth and any(a[0] in front for a in (*self.domain.actions[n].add,))
            ]
            nxt: set[str] = set()
            for n in new:
                depth[n] = level
                nxt |= {lit.atom[0] for lit in self.domain.actions[n].pre}
                for rid in self.domain.actions[n].guards:
                    if rid in rules:
                        nxt |= set(rules[rid].reads)
            front = nxt - seen
            if not front:
                break
        self._layers = (info, depth)
        return depth

    def action_features(
        self, info: GapInfo, state: State, prefix: Sequence[GroundAction], ga: GroundAction, unmet_now: int
    ) -> np.ndarray:
        d = self.domain
        schema = d.actions[ga.name]
        grounded = d.ground(ga)
        after = state.apply(grounded)
        unmet = self.unmet(info, after)
        layers = self.layers(info)
        layer = layers.get(ga.name, MAX_LAYER)
        only = schema.repair_only
        keys = ["abs:act", f"layer={layer}", f"only={only}", f"layer={layer}|only={only}", f"k={len(prefix)}"]
        dh = _clip(unmet_now - unmet, -2, 2)
        keys += [f"dh={dh}", f"closes={unmet == 0}", f"dh={dh}|only={only}", f"closes={unmet == 0}|only={only}"]
        # a rule that generation does not enforce: the validator may still refuse the action
        late_rule = any(r in d.rules and not d.rules[r].shield for r in schema.rule_ids)
        keys += [f"late_rule={late_rule}|only={only}", f"late_rule={late_rule}|only={only}|closes={unmet == 0}"]
        new = set(grounded.add) - set(state.facts)
        roles = {d.predicates[a[0]].role.value for a in new if a[0] in d.predicates} or {"nothing"}
        keys += [f"adds={r}" for r in roles] + [f"adds={r}|layer={layer}|only={only}" for r in roles]
        deleted = set(grounded.delete) & set(state.facts)
        if deleted & info.protected:
            keys.append("undoes_protected")
        if any(g.positive and g.atom in deleted for g in info.goal):
            keys.append("undoes_goal")
        keys.append(f"undoes={_clip(len(deleted), 0, 2)}")
        seconds = schema.duration.median_s or 0.0
        pace = _clip(round(math.log2(max(seconds, 1.0) / self.typical_s)), -3, 3)
        keys += [f"pace={pace}", f"pace={pace}|only={only}"]
        others = [x for x in ga.args if x not in info.task.args]
        keys += [f"others={_clip(len(others), 0, 4)}", f"about_task={len(others) < len(ga.args)}"]
        if prefix:
            last = prefix[-1]
            made = set(d.ground(last).add)
            uses = any(lit.positive and lit.atom in made for lit in grounded.pre)
            before = layers.get(last.name, MAX_LAYER)
            keys += [f"uses_last={uses}", f"same={last.name == ga.name}", f"nearer={_clip(before - layer, -1, 1)}"]
            keys.append(f"uses_last={uses}|nearer={_clip(before - layer, -1, 1)}")
            keys.append(f"shares_object={bool({x for a in prefix for x in a.args} & set(others))}")
        return np.fromiter((hkey(s) for s in keys), dtype=np.int64)

    def stop_features(self, info: GapInfo, state: State, prefix: Sequence[GroundAction], unmet_now: int) -> np.ndarray:
        met = unmet_now == 0
        keys = ["abs:stop", f"stop|met={met}", f"stop|k={len(prefix)}|met={met}"]
        return np.fromiter((hkey(s) for s in keys), dtype=np.int64)
