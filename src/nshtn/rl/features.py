"""Features of a partial repair: one sparse, hashed feature vector per option.

Options at a step are the ground actions applicable in the current simulated state
(``search._Grounder``: candidate schemas = the gap's closure plus the actions the prompt
would show, focus objects only, interchangeable units tried once) and STOP. Features are
role-abstracted, so they transfer across aircraft, stands and units: the action schema
(alone and with the task, the step, the previous action and the gap's rules), its effect on
the unmet goal, whether it deletes protected or goal facts, and for each argument its role
(a task argument or its type) and the predicates that hold of it.
"""

from __future__ import annotations

import zlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.state import Atom, Literal, State
from nshtn.core.tasks import TaskInstance
from nshtn.repair.search import SearchConfig, _Grounder
from nshtn.repair.validator import GapContext

DIM = 1 << 20


def hkey(key: str) -> int:
    return zlib.crc32(key.encode("utf-8")) % DIM


@dataclass(frozen=True)
class GapInfo:
    task: TaskInstance
    goal: frozenset[Literal]
    state: State
    schemas: frozenset[str]
    focus: dict[str, frozenset[str]]
    rules: frozenset[str]
    protected: frozenset[Atom]


class Featurizer:
    def __init__(self, domain: Domain, symmetric_types: Sequence[str] = ("unit", "engineer"), max_preds: int = 10):
        self.domain = domain
        self.symmetric = frozenset(symmetric_types)
        self.max_preds = max_preds

    # ---- the gap ---------------------------------------------------------------------

    def info(
        self,
        task: TaskInstance,
        goal: Iterable[Literal],
        state: State,
        candidates: Iterable[str],
        focus: dict[str, frozenset[str]] | None = None,
        shown: int = 20,
    ) -> GapInfo:
        from nshtn.llm.prompt import select_actions  # the menu the LLM sees

        goal = frozenset(goal)
        ctx = GapContext(
            domain=self.domain,
            task=task,
            state=state,
            candidates=frozenset(candidates),
            goal=goal,
            extra={"focus": focus or {}},
        )
        schemas = frozenset(candidates) | frozenset(select_actions(ctx, shown))
        rules = frozenset(g for m in self.domain.methods_for(task.name) for g in m.guards)
        protected = frozenset(
            a for a in state.facts if a[0] in self.domain.predicates and self.domain.predicates[a[0]].protected
        )
        return GapInfo(task, goal, state, schemas, dict(focus or {}), rules, protected)

    def info_from_ctx(self, ctx: GapContext) -> GapInfo:
        return self.info(ctx.task, ctx.task_goal(), ctx.state, ctx.candidates, ctx.extra.get("focus") or {})

    # ---- options and features --------------------------------------------------------

    def options(self, info: GapInfo, state: State, prefix: Sequence[GroundAction]) -> list[GroundAction]:
        grounder = _Grounder(self.domain, info.schemas, info.focus, self.symmetric, SearchConfig())
        done = set(prefix)
        return sorted((ga for ga in grounder.successors(state) if ga not in done), key=str)

    def unmet(self, info: GapInfo, state: State) -> int:
        return sum(not state.holds(g) for g in info.goal)

    def action_features(
        self, info: GapInfo, state: State, prefix: Sequence[GroundAction], ga: GroundAction, unmet_now: int
    ) -> np.ndarray:
        d = self.domain
        n, t, k = ga.name, info.task.name, len(prefix)
        keys = ["bias:act", f"a={n}", f"a={n}|t={t}", f"a={n}|k={k}"]
        keys += [f"a={n}|r={r}" for r in info.rules]
        keys += [f"a={n}|g={g.atom[0]}" for g in info.goal]
        prev = prefix[-1].name if prefix else "^"
        keys.append(f"prev={prev}|a={n}")
        grounded = d.ground(ga)
        after = state.apply(grounded)
        dh = unmet_now - self.unmet(info, after)
        keys += [f"dh={max(-2, min(2, dh))}", f"a={n}|dh={max(-2, min(2, dh))}"]
        keys.append(f"a={n}|closes={self.unmet(info, after) == 0}")
        deleted = set(grounded.delete) & set(state.facts)
        if deleted & info.protected:
            keys += ["delprot", f"a={n}|delprot"]
        if any(g.positive and g.atom in deleted for g in info.goal):
            keys.append("delgoal")
        used = {x for a in prefix for x in a.args}
        for i, x in enumerate(ga.args):
            role = f"ARG{info.task.args.index(x)}" if x in info.task.args else state.objects.get(x, "const")
            keys.append(f"a={n}|{i}={role}")
            if x in used:
                keys.append(f"a={n}|{i}|reused")
            if x in state.objects and x not in info.task.args:
                preds = sorted({f"{a[0]}@{a.index(x)}" for a in state.facts if x in a[1:]})[: self.max_preds]
                keys += [f"a={n}|{i}|{p}" for p in preds]
        return np.fromiter((hkey(s) for s in keys), dtype=np.int64)

    def stop_features(self, info: GapInfo, state: State, prefix: Sequence[GroundAction], unmet_now: int) -> np.ndarray:
        met = unmet_now == 0
        keys = ["STOP", f"STOP|met={met}", f"STOP|k={len(prefix)}", f"STOP|t={info.task.name}|met={met}"]
        return np.fromiter((hkey(s) for s in keys), dtype=np.int64)
