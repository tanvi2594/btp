"""The admission gate: ten ordered checks; a proposal is rejected at the first one it
fails, with a structured reason {check_id, rule_id, message, offending_action}.

1. Format: parses into 1 to k actions with arguments.
2. Same task: addresses the pinned task instance.
3. Candidate membership: each action is in the candidate set C(t), or (if allowed) a
   library action with the right number of arguments.
4. Valid arguments: objects exist with the right types, and the rules marked for
   check 4 hold in the predicted state (e.g. C2: a unit committed to another aircraft).
5. Executable: every action applies, in order, in a copy of the predicted state
   (literal preconditions and non-temporal rule guards).
6. Local goal: the task's goal holds afterwards.
7. Preservation: no protected fact true before is deleted (completed work, released
   records, signed documents, commitments), and the rules marked for check 7 hold.
8. Temporal: scheduling, controllability and deadlines (a callback: it needs the
   live plan and schedule).
9. Rule grounding: cited clauses exist, apply and their guards hold (switched off
   until the procedure corpus exists, M10).
10. Global replanning: the rest of the network still refines with the repair fixed in
   place (a callback).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.state import Literal, State
from nshtn.core.tasks import TaskInstance
from nshtn.repair.proposal import Proposal, Rejection, Verdict, parse_proposal
from nshtn.timing import add as add_timing

CheckFn = Callable[[Sequence[GroundAction]], Rejection | None]


@dataclass
class GapContext:
    """Everything the validator needs to judge proposals for one pinned task."""

    domain: Domain
    task: TaskInstance
    state: State  # predicted state in which the repair would start
    candidates: frozenset[str]  # C(t): action schema names
    k_max: int = 4
    allow_library: bool = True  # check 3 also accepts library actions outside C(t)
    goal: frozenset[Literal] | None = None  # defaults to the task's declared goal
    temporal_check: CheckFn | None = None  # check 8
    global_check: CheckFn | None = None  # check 10
    grounding_check: CheckFn | None = None  # check 9
    parent_chain: tuple[TaskInstance, ...] = ()
    extra: dict[str, Any] = field(default_factory=dict)

    def task_goal(self) -> frozenset[Literal]:
        return self.goal if self.goal is not None else self.domain.task_goal(self.task)


@dataclass(frozen=True)
class ValidatorConfig:
    enabled: frozenset[int] = frozenset(range(1, 11)) - {9}  # check 9 needs the corpus (M10)
    check4_rules: bool = True  # False: check 4 only types the arguments (the "no validation" gate)


# the gate of the "no validation" ablation: a proposal only has to parse, address its
# task, name library actions and give them existing objects of the right types
FORMAT_ONLY = ValidatorConfig(enabled=frozenset({1, 2, 3, 4}), check4_rules=False)


def _reject(check: int, message: str, rule: str | None = None, action: int | None = None) -> Rejection:
    return Rejection(check_id=check, rule_id=rule, message=message, offending_action=action)


Observer = Callable[[str | dict[str, Any] | Proposal, "GapContext", "Verdict"], None]


class Validator:
    def __init__(self, config: ValidatorConfig | None = None, observer: Observer | None = None) -> None:
        self.config = config or ValidatorConfig()
        self.observer = observer  # sees every verdict (recording for memory and RL; never changes it)

    def validate(self, raw: str | dict[str, Any] | Proposal, ctx: GapContext) -> Verdict:
        passed: list[int] = []
        timings: dict[int, float] = {}
        parsed = parse_proposal(raw)
        proposal = parsed if isinstance(parsed, Proposal) else None

        def run(check: int, fn: Callable[[], Rejection | None]) -> Rejection | None:
            if check not in self.config.enabled:
                return None
            t0 = time.perf_counter()
            result = fn()
            spent = time.perf_counter() - t0
            timings[check] = spent * 1000
            add_timing(f"check_{check}", spent)
            if result is None:
                passed.append(check)
            return result

        def done(rejection: Rejection | None) -> Verdict:
            verdict = Verdict(
                admitted=rejection is None, rejection=rejection, passed=passed, proposal=proposal, timings_ms=timings
            )
            if self.observer is not None:
                self.observer(raw, ctx, verdict)
            return verdict

        r = run(1, lambda: self._format(parsed, ctx))
        if r:
            return done(r)
        assert proposal is not None
        actions = proposal.ground()
        for check, fn in (
            (2, lambda: self._same_task(proposal, ctx)),
            (3, lambda: self._membership(actions, ctx)),
            (4, lambda: self._arguments(actions, ctx, self.config.check4_rules)),
            (5, lambda: self._executable(actions, ctx)),
            (6, lambda: self._local_goal(actions, ctx)),
            (7, lambda: self._preservation(actions, ctx)),
            (8, lambda: ctx.temporal_check(actions) if ctx.temporal_check else None),
            (9, lambda: ctx.grounding_check(actions) if ctx.grounding_check else None),
            (10, lambda: ctx.global_check(actions) if ctx.global_check else None),
        ):
            r = run(check, fn)
            if r:
                return done(r)
        return done(None)

    # ---- checks 1 to 7 -------------------------------------------------------------

    @staticmethod
    def _format(parsed: Proposal | str, ctx: GapContext) -> Rejection | None:
        if isinstance(parsed, str):
            return _reject(1, parsed)
        if not 1 <= len(parsed.actions) <= ctx.k_max:
            return _reject(1, f"a repair has 1 to {ctx.k_max} actions, got {len(parsed.actions)}")
        return None

    @staticmethod
    def _same_task(proposal: Proposal, ctx: GapContext) -> Rejection | None:
        if proposal.task_id != ctx.task.id:
            return _reject(2, f"the repair is for {ctx.task.id}, not {proposal.task_id}")
        return None

    @staticmethod
    def _membership(actions: Sequence[GroundAction], ctx: GapContext) -> Rejection | None:
        domain = ctx.domain
        for i, a in enumerate(actions):
            if a.name in ctx.candidates:
                continue
            if not domain.is_action(a.name):
                return _reject(3, f"{a.name} is not an action of this domain", action=i)
            if not ctx.allow_library:
                return _reject(3, f"{a.name} is not among the candidate actions for {ctx.task.id}", action=i)
            if len(a.args) != len(domain.actions[a.name].params):
                return _reject(3, f"{a.name} takes {len(domain.actions[a.name].params)} arguments", action=i)
        return None

    @staticmethod
    def _arguments(actions: Sequence[GroundAction], ctx: GapContext, rules: bool = True) -> Rejection | None:
        domain, state = ctx.domain, ctx.state
        rule_ctx = domain.rule_context(state)
        check4 = [r for r in domain.rules if 4 in r.checks] if rules else []
        for i, a in enumerate(actions):
            problem = domain.check_args(state, a.name, a.args)
            if problem:
                return _reject(4, problem, action=i)
            for rule in check4:
                result = rule(state, a, rule_ctx)
                if not result.ok:
                    return _reject(4, result.message, rule.id, i)
        return None

    @staticmethod
    def _executable(actions: Sequence[GroundAction], ctx: GapContext) -> Rejection | None:
        domain, state = ctx.domain, ctx.state
        for i, a in enumerate(actions):
            app = domain.applicable(state, a, temporal=False)
            if not app.ok:
                rule = app.failed_rule.rule_id if app.failed_rule else None
                return _reject(5, app.reason, rule, i)
            state = domain.apply(state, a)
        return None

    @staticmethod
    def _local_goal(actions: Sequence[GroundAction], ctx: GapContext) -> Rejection | None:
        state = ctx.state
        for a in actions:
            state = ctx.domain.apply(state, a)
        missing = sorted(str(lit) for lit in ctx.task_goal() if not state.holds(lit))
        if missing:
            return _reject(6, f"{ctx.task.id} is not achieved: {', '.join(missing)} does not hold")
        return None

    @staticmethod
    def _preservation(actions: Sequence[GroundAction], ctx: GapContext) -> Rejection | None:
        domain, state = ctx.domain, ctx.state
        protected = {p.name for p in domain.predicates.values() if p.protected}
        check7 = [r for r in domain.rules if 7 in r.checks]
        rule_ctx = domain.rule_context(state)
        for i, a in enumerate(actions):
            ga = domain.ground(a)
            undone = sorted(atom for atom in ga.effective_delete if atom[0] in protected and atom in state.facts)
            if undone:
                return _reject(7, f"undoes completed work or a record: {undone[0]}", action=i)
            for rule in check7:
                if rule.id in ga.guards:
                    continue  # already enforced as a guard by check 5
                result = rule(state, a, rule_ctx)
                if not result.ok:
                    return _reject(7, result.message, rule.id, i)
            state = domain.apply(state, a)
        return None
