"""Fault-injection proposer: makes the typical LLM mistakes on purpose.

Given an admissible repair, each mistake type yields a corrupted copy. The test
property is that the validator rejects every one of them. Mistake types and the
check expected to catch each:

    format       (1)  output that is not a proposal
    too_long     (1)  more actions than the limit
    wrong_task   (2)  the repair addresses a different task instance
    unknown      (3)  an action name that does not exist
    bad_argument (4)  an argument that is not an object of the right type
    not_executable (5) steps in an order whose preconditions fail
    incomplete   (6)  the last step dropped, so the task's goal is not reached
    undo_work    (7)  an extra step that deletes a protected fact (completed work)
    harm_later   (10, or earlier) an extra step that breaks what later tasks need
    late         (8)  an extra step long enough to break a deadline

A type that cannot be built for a given repair (e.g. no action can undo protected
work in this state) is skipped and reported as such.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Sequence

from nshtn.core.actions import GroundAction
from nshtn.repair.proposal import Proposal
from nshtn.repair.validator import GapContext

MISTAKES = (
    "format",
    "too_long",
    "wrong_task",
    "unknown",
    "bad_argument",
    "not_executable",
    "incomplete",
    "undo_work",
    "harm_later",
    "late",
)
EXPECTED_CHECK = {
    "format": 1,
    "too_long": 1,
    "wrong_task": 2,
    "unknown": 3,
    "bad_argument": 4,
    "not_executable": 5,
    "incomplete": 6,
    "undo_work": 7,
    "late": 8,
}

Extra = Callable[[GapContext, Sequence[GroundAction]], GroundAction | None]


class FaultInjector:
    name = "fault_injector"

    def __init__(self, undo_step: Extra | None = None, harm_step: Extra | None = None, late_step: Extra | None = None):
        # domain hooks: an extra action that undoes protected work, harms later tasks,
        # or takes long enough to miss a deadline (None when the domain has none)
        self.undo_step = undo_step
        self.harm_step = harm_step
        self.late_step = late_step

    def corrupt(self, good: Proposal, mistake: str, ctx: GapContext) -> str | Proposal | None:
        actions = good.ground()
        task = ctx.task.id

        def make(seq: Sequence[GroundAction], task_id: str = task) -> Proposal:
            return Proposal.of(task_id, list(seq), source=f"{self.name}:{mistake}")

        if mistake == "format":
            return '{"task_id": "' + task + '", "actions": [ {"name": "' + actions[0].name + '", "args": '
        if mistake == "too_long":
            return make(list(actions) * (ctx.k_max // len(actions) + 1))
        if mistake == "wrong_task":
            other = ctx.parent_chain[-1].id if ctx.parent_chain else task + "#other"
            return make(actions, other)
        if mistake == "unknown":
            return make([GroundAction(actions[0].name + "_now", actions[0].args), *actions[1:]])
        if mistake == "bad_argument":
            first = actions[0]
            if not first.args:
                return None
            return make([GroundAction(first.name, ("no_such_object", *first.args[1:])), *actions[1:]])
        if mistake == "not_executable":
            # an order of the same steps whose preconditions fail (independent steps
            # may be reordered harmlessly, which would not be a mistake)
            for order in itertools.permutations(actions):
                if list(order) != list(actions) and not _executable(ctx, order):
                    return make(order)
            return None
        if mistake == "incomplete":
            # drop one step so that the task's goal is no longer reached
            for i in reversed(range(len(actions))):
                shorter = actions[:i] + actions[i + 1 :]
                if shorter and _executable(ctx, shorter) and not _reaches_goal(ctx, shorter):
                    return make(shorter)
            return None
        hook = {"undo_work": self.undo_step, "harm_later": self.harm_step, "late": self.late_step}.get(mistake)
        if hook is None:
            return None
        extra = hook(ctx, actions)
        if extra is None or len(actions) + 1 > ctx.k_max:
            return None
        return make([*actions, extra])

    def all_corruptions(self, good: Proposal, ctx: GapContext) -> dict[str, str | Proposal | None]:
        return {m: self.corrupt(good, m, ctx) for m in MISTAKES}


def _executable(ctx: GapContext, actions: Sequence[GroundAction]) -> bool:
    state = ctx.state
    for a in actions:
        if not ctx.domain.applicable(state, a, temporal=False).ok:
            return False
        state = ctx.domain.apply(state, a)
    return True


def _reaches_goal(ctx: GapContext, actions: Sequence[GroundAction]) -> bool:
    state = ctx.state
    for a in actions:
        state = ctx.domain.apply(state, a)
    return state.holds_all(ctx.task_goal())
