"""Splicing a re-refined part of a plan into the plan being executed.

The repair scope is an *owner* (in Domain C, one tail visit): the owner's unstarted
steps are replaced by a fresh refinement of its top task from the predicted state
(with the repair fixed in place when there is one); every other step, and every step
already started, is kept. The new plan is numbered in a valid progression order:
started steps first (in their old order), then the new steps and the other unstarted
steps, in whichever relative order keeps the remaining plan executable.

The kept unstarted steps are checked in the dispatch order of the current schedule
(``dispatch_order``), since the scheduler may have handed a unit from one owner to another.
Predicates in ``routed`` (in Domain C, where a unit is and whether it is free) are
re-established by the scheduler when it routes units, so the check does not hold the
step order to them: a failing literal on them is set to hold before the step.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.planner import PartialOrderPlan, PlanStep, deorder, transitive_reduction
from nshtn.core.state import State


@dataclass(frozen=True)
class SpliceFailure:
    message: str
    blocked: tuple[GroundAction, ...]  # the first failing step under each order tried


@dataclass(frozen=True)
class Splice:
    plan: PartialOrderPlan
    index_map: dict[int, int]  # old index -> new index, for every kept step
    new_steps: frozenset[int]  # indices (in the new plan) of the re-refined steps
    order: Literal["new_first", "others_first"]


def _renumber(
    groups: Sequence[Sequence[tuple[int | None, PlanStep]]],
) -> tuple[list[PlanStep], dict[int, int], set[int]]:
    """Concatenate groups of (old index or None, step) and renumber."""
    out: list[PlanStep] = []
    index_map: dict[int, int] = {}
    new: set[int] = set()
    local_maps: list[dict[int, int]] = []
    for group in groups:
        local: dict[int, int] = {}
        for old, step in group:
            idx = len(out)
            local[step.index] = idx
            if old is not None:
                index_map[old] = idx
            else:
                new.add(idx)
            out.append(step)
        local_maps.append(local)
    # rebuild 'after' sets: kept steps through index_map, new steps through their own plan
    renumbered: list[PlanStep] = []
    for idx, step in enumerate(out):
        if idx in new:
            local = next(m for m in local_maps if step.index in m and m[step.index] == idx)
            after = frozenset(local[a] for a in step.after if a in local)
        else:
            after = frozenset(index_map[a] for a in step.after if a in index_map and index_map[a] < idx)
        renumbered.append(replace(step, index=idx, after=after))
    return renumbered, index_map, new


def splice(
    domain: Domain,
    plan: PartialOrderPlan,
    actions: Mapping[int, GroundAction],
    started: Iterable[int],
    drop: Iterable[int],
    replacement: PartialOrderPlan,
    predicted: State,
    dispatch_order: Sequence[int] | None = None,
    routed: frozenset[str] = frozenset(),
    committed: Sequence[int] = (),
    tolerate: Callable[[GroundAction], bool] | None = None,
    route: Callable[[State, GroundAction], State] | None = None,
) -> Splice | SpliceFailure:
    """Replace the unstarted steps ``drop`` by ``replacement``. Returns the new plan, or
    the reason no order of the remaining steps is executable from ``predicted``."""
    started_set, drop_set = set(started), set(drop)
    current = {s.index: replace(s, action=actions.get(s.index, s.action)) for s in plan.steps}
    kept_started = [(i, current[i]) for i in sorted(current) if i in started_set and i not in drop_set]
    rank = {i: k for k, i in enumerate(dispatch_order)} if dispatch_order is not None else {}
    first = [i for i in committed if i in current and i not in started_set and i not in drop_set]
    unstarted = sorted(
        (i for i in current if i not in started_set and i not in drop_set and i not in first),
        key=lambda i: (rank.get(i, i), i),
    )
    n_started = len(kept_started)  # simulation starts after these (their effects are in ``predicted``)
    kept_started += [(i, current[i]) for i in first]  # committed steps run before anything replanned
    others = [(i, current[i]) for i in unstarted]
    fresh: list[tuple[int | None, PlanStep]] = [(None, s) for s in replacement.steps]
    reasons: list[str] = []
    blocked: list[GroundAction] = []
    for order, groups in (
        ("new_first", (kept_started, fresh, others)),
        ("others_first", (kept_started, others, fresh)),
    ):
        steps, index_map, new = _renumber(groups)
        problem = _simulate(
            domain, predicted, [s.action for s in steps[n_started:]], n_started, routed, tolerate, route
        )
        if isinstance(problem, tuple):
            reasons.append(f"{order}: {problem[1]}")
            blocked.append(problem[0])
            continue
        if problem is None:
            edges = {(a, s.index) for s in steps for a in s.after}
            edges |= deorder(domain, [s.action for s in steps])
            new_plan = PartialOrderPlan(tuple(steps), transitive_reduction(len(steps), edges))
            return Splice(new_plan, index_map, frozenset(new), order)  # type: ignore[arg-type]
    return SpliceFailure("; ".join(reasons), tuple(blocked))


def _simulate(
    domain: Domain,
    state: State,
    actions: Sequence[GroundAction],
    offset: int,
    routed: frozenset[str] = frozenset(),
    tolerate: Callable[[GroundAction], bool] | None = None,
    route: Callable[[State, GroundAction], State] | None = None,
) -> tuple[GroundAction, str] | None:
    """None if the actions apply in order (non-temporal rules), else the first failing
    action and why. A failing action that ``tolerate`` accepts (broken whatever the
    repair: the monitor will meet it as a gap of its own) is skipped."""
    for k, a in enumerate(actions):
        state = assume_routed(domain, state, a, routed)
        if route is not None:
            state = route(state, a)
        app = domain.applicable(state, a, temporal=False)
        if not app.ok and tolerate is not None and tolerate(a):
            continue
        if not app.ok:
            return a, f"step {offset + k} {a}: {app.reason}"
        state = domain.apply(state, a)
    return None


def assume_routed(domain: Domain, state: State, action: GroundAction, routed: frozenset[str]) -> State:
    """Make the action's preconditions on scheduler-routed predicates hold."""
    if not routed:
        return state
    pre = [lit for lit in domain.ground(action).pre if lit.atom[0] in routed and not state.holds(lit)]
    if not pre:
        return state
    return state.with_facts(
        add=[lit.atom for lit in pre if lit.positive], delete=[lit.atom for lit in pre if not lit.positive]
    )
