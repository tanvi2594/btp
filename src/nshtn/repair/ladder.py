"""The recovery ladder for a method gap, strictly in this order:

1. the planner with the full encoded library, from the predicted state;
2. learned methods (from memory, re-simulated before use);
3. a CP-SAT reschedule, if the gap is only temporal (the task refines with temporal
   rules switched off);
4. bounded best-first search over the relevance closure C(t).

A repair found on rungs 1, 2 or 4 still goes through the validator. Only if all four
rungs fail is a failure certificate built and the proposer (the LLM from M5; the stub,
search or reference proposer before that) called: up to ``attempts_per_level``
attempts, each told the previous rejection. Then the gap escalates to the parent task,
which climbs the ladder again, for at most ``levels`` levels; after that the episode
stops safely with a status report.
"""

from __future__ import annotations

import dataclasses
import time
from dataclasses import dataclass, field
from typing import Literal as Lit
from typing import Protocol

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.planner import PlanFailure, PlanResult
from nshtn.core.state import Literal, State
from nshtn.core.tasks import TaskInstance
from nshtn.repair.certificate import FailureCertificate, MethodTried, RungRecord
from nshtn.repair.compiler import ground_learned
from nshtn.repair.proposal import Proposal, Rejection, Verdict
from nshtn.repair.proposers.base import Proposer
from nshtn.repair.search import SearchConfig, gap_rules, search_repairs
from nshtn.repair.validator import GapContext, Validator
from nshtn.retrieval.relevance import relevance_closure


class RepairSite(Protocol):
    """What the ladder needs from the environment it repairs."""

    domain: Domain

    def predicted_state(self) -> State: ...

    def refine(self, task: TaskInstance, *, use_learned: bool, temporal: bool) -> PlanResult: ...

    def gap_context(self, task: TaskInstance, candidates: frozenset[str], k_max: int) -> GapContext: ...

    def reschedule(self) -> bool: ...

    def parent(self, task: TaskInstance) -> TaskInstance | None: ...


@dataclass(frozen=True)
class LadderConfig:
    k_max: int = 4
    closure_depth: int = 4
    search: SearchConfig = field(default_factory=lambda: SearchConfig(node_budget=5_000, wall_s=5.0))
    validate_per_rung: int = 5  # search solutions validated before rung 4 gives up
    attempts_per_level: int = 4
    levels: int = 3
    samples: int = 1
    symmetric_types: tuple[str, ...] = ()


Rung = Lit["planner", "learned", "reschedule", "search", "proposer", "none"]


@dataclass
class LadderOutcome:
    status: Lit["admitted", "rescheduled", "stopped"]
    task: TaskInstance | None
    level: int
    rung: Rung
    proposal: Proposal | None = None
    verdicts: list[Verdict] = field(default_factory=list)
    certificates: list[FailureCertificate] = field(default_factory=list)
    proposer_calls: int = 0
    report: str = ""
    # set only under a gate (the "no validation" ablation): what the full validator says
    # of the proposal the gate let through (None: it would have been admitted too)
    shadow: Rejection | None = None
    gated: bool = False


def _tried(failure: PlanFailure | None) -> list[MethodTried]:
    if failure is None:
        return []
    return [
        MethodTried(
            method_id=m.method_id,
            source=m.source,
            reason=m.reason,
            failed_literal=str(m.failed_literal) if m.failed_literal else None,
            failed_rule=m.failed_rule,
        )
        for m in failure.methods_tried
    ]


def _best(rejections: list[Rejection]) -> Rejection:
    """The rejection that got furthest through the checks."""
    return max(rejections, key=lambda r: r.check_id)


class Ladder:
    def __init__(
        self,
        site: RepairSite,
        validator: Validator,
        cfg: LadderConfig,
        proposer: Proposer | None = None,
        gate: Validator | None = None,
    ) -> None:
        self.site = site
        self.validator = validator
        self.cfg = cfg
        self.proposer = proposer
        # the "no validation" ablation: the proposer's output passes this gate instead of
        # the validator (rungs 1 to 4 are the system's own reasoning and keep their checks)
        self.gate = gate
        self.reuse_refused = 0  # learned-method groundings the validator refused

    def run(self, task: TaskInstance, blocked: tuple[Literal, ...] = (), gap_id: str = "gap") -> LadderOutcome:
        verdicts: list[Verdict] = []
        certificates: list[FailureCertificate] = []
        calls = 0
        current: TaskInstance | None = task
        history: list[str] = []
        for level in range(self.cfg.levels):
            if current is None:
                break
            outcome = self._level(current, level, blocked, gap_id, verdicts, certificates)
            calls += outcome.proposer_calls
            if outcome.status != "stopped":
                outcome.verdicts, outcome.certificates, outcome.proposer_calls = verdicts, certificates, calls
                return outcome
            history.append(f"level {level} {current.id}: {outcome.report}")
            current = self.site.parent(current)
            blocked = ()
        report = "no admissible repair at any level; stopping safely. " + " | ".join(history)
        return LadderOutcome("stopped", None, len(history), "none", None, verdicts, certificates, calls, report)

    def _level(
        self,
        task: TaskInstance,
        level: int,
        blocked: tuple[Literal, ...],
        gap_id: str,
        verdicts: list[Verdict],
        certificates: list[FailureCertificate],
    ) -> LadderOutcome:
        site, domain = self.site, self.site.domain
        state = site.predicted_state()
        rungs: list[RungRecord] = []

        # rung 1: the planner with the encoded library
        t0 = time.perf_counter()
        encoded = site.refine(task, use_learned=False, temporal=True)
        if encoded.ok and encoded.plan is not None:
            actions = encoded.plan.actions()
            if not actions:
                return LadderOutcome("admitted", task, level, "planner", Proposal.of(task.id, [], "planner"))
            ctx = site.gap_context(task, frozenset(a.name for a in actions), max(self.cfg.k_max, len(actions)))
            verdict = self.validator.validate(Proposal.of(task.id, actions, "planner"), ctx)
            verdicts.append(verdict)
            if verdict.admitted:
                return LadderOutcome("admitted", task, level, "planner", verdict.proposal)
            reason = verdict.rejection.feedback() if verdict.rejection else ""
            rungs.append(RungRecord(rung="planner", outcome="failed", detail=reason))
        else:
            rungs.append(
                RungRecord(
                    rung="planner",
                    outcome="failed",
                    detail=encoded.failure.reason if encoded.failure else "no plan",
                    wall_ms=(time.perf_counter() - t0) * 1000,
                )
            )
        failure = encoded.failure
        blocked = blocked + (failure.blocked if failure else ())

        # rung 2: learned methods, each grounding re-checked by the validator before reuse
        learned_tried: list[MethodTried] = []
        methods = domain.learned_methods(task.name)
        if methods:
            names = frozenset(st.name for m in methods for st in m.subtasks)
            ctx = site.gap_context(task, names, self.cfg.k_max)
            groundings = 0
            for m in methods:
                refused = 0
                for seq in ground_learned(
                    domain, m, task, state, self.cfg.symmetric_types, limit=self.cfg.validate_per_rung
                ):
                    groundings += 1
                    verdict = self.validator.validate(Proposal.of(task.id, seq, "learned"), ctx)
                    verdicts.append(verdict)
                    if verdict.admitted:
                        return LadderOutcome("admitted", task, level, "learned", verdict.proposal)
                    refused += 1
                    self.reuse_refused += 1
                learned_tried.append(
                    MethodTried(
                        method_id=m.id,
                        source="learned",
                        reason=f"{refused} grounding(s) refused by the validator"
                        if refused
                        else "no grounding applies",
                    )
                )
            rungs.append(
                RungRecord(
                    rung="learned",
                    outcome="failed",
                    detail=f"{len(methods)} learned method(s), {groundings} grounding(s) validated, none admitted",
                )
            )
        else:
            rungs.append(RungRecord(rung="learned", outcome="not_applicable", detail="no learned method for this task"))

        # rung 3: the gap is only temporal -> reschedule (judged with the encoded library: a
        # learned method was tried and validated at rung 2, and would hide a real gap here)
        relaxed = site.refine(task, use_learned=False, temporal=False)
        if relaxed.ok:
            if site.reschedule():
                return LadderOutcome("rescheduled", task, level, "reschedule")
            rungs.append(RungRecord(rung="reschedule", outcome="failed", detail="no feasible schedule"))
        else:
            rungs.append(RungRecord(rung="reschedule", outcome="not_applicable", detail="not only temporal"))

        # rung 4: bounded search over the relevance closure
        goal = domain.task_goal(task)
        closure = relevance_closure(domain, state, goal, blocked, self.cfg.closure_depth)
        ctx = site.gap_context(task, closure, self.cfg.k_max)
        validated = 0
        admitted: list[Verdict] = []

        def accept(seq: list[GroundAction]) -> bool:
            nonlocal validated
            validated += 1
            verdict = self.validator.validate(Proposal.of(task.id, seq, "search"), ctx)
            verdicts.append(verdict)
            if verdict.admitted:
                admitted.append(verdict)
                return True
            return validated >= self.cfg.validate_per_rung

        found = search_repairs(
            domain,
            state,
            goal,
            closure,
            focus=ctx.extra.get("focus"),
            symmetric_types=self.cfg.symmetric_types,
            cfg=dataclasses.replace(self.cfg.search, max_len=self.cfg.k_max),
            accept=accept,
            rules=gap_rules(ctx),
        )
        if admitted:
            return LadderOutcome("admitted", task, level, "search", admitted[0].proposal)
        rungs.append(
            RungRecord(
                rung="search",
                outcome="failed",
                detail=f"{len(found.solutions)} sequences reached the goal, {validated} validated, none admitted"
                + (" (budget hit)" if found.budget_hit else ""),
                nodes=found.nodes,
                wall_ms=found.wall_ms,
                candidates_validated=validated,
            )
        )

        certificate = FailureCertificate(
            gap_id=gap_id,
            task_id=task.id,
            task_name=task.name,
            task_args=list(task.args),
            level=level,
            parent_chain=[p.id for p in ctx.parent_chain],
            state_digest=state.digest(),
            relevant_facts=[list(a) for a in sorted(state.facts) if any(x in a for x in task.args)][:200],
            methods_tried=_tried(failure),
            learned_tried=learned_tried,
            rungs=rungs,
            closure_size=len(closure),
        )
        certificates.append(certificate)

        # proposer, only after the ladder failed
        calls = 0
        if self.proposer is not None:
            feedback: list[Rejection] = []
            for _ in range(self.cfg.attempts_per_level):
                calls += 1
                raws = self.proposer.propose(ctx, feedback, self.cfg.samples, certificate)
                if not raws:
                    break
                rejections = []
                for raw in raws:
                    verdict = (self.gate or self.validator).validate(raw, ctx)
                    verdicts.append(verdict)
                    if verdict.admitted:
                        outcome = LadderOutcome(
                            "admitted", task, level, "proposer", verdict.proposal, proposer_calls=calls
                        )
                        if self.gate is not None:  # shadow verdict: recorded, never acted on
                            outcome.gated = True
                            outcome.shadow = self.validator.validate(raw, ctx).rejection
                        return outcome
                    assert verdict.rejection is not None
                    rejections.append(verdict.rejection)
                feedback.append(_best(rejections))
            detail = f"proposer: {len(feedback)} attempt(s) rejected" + (
                f", last {feedback[-1].feedback()}" if feedback else ""
            )
        else:
            detail = "no proposer configured"
        return LadderOutcome("stopped", task, level, "none", proposer_calls=calls, report=detail)
