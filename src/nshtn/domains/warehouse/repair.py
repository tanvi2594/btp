"""v4: Domain B (warehouse) as a second domain for the repair core.

The M1 stub gains what a repair needs: floor workers, an overflow bin robots cannot
reach, shipping labels, a method that resumes a line whose item is already on a robot,
and repair-only actions that no encoded method uses. One of them is a tempting shortcut
that breaks a rule (``ship_unlabelled``, rule W7). The core is unchanged: the same
ladder (planner, learned, reschedule, search, proposer), the same validator (checks 1
to 8 and 10) and the same fault injector as in Domain C.

Families (each disrupts one moment of the plan):

- W1 mis-shelved item: an item of a line not yet started is found in the bin. Method gap.
- W2 damaged label: an order's label is unreadable after verification. Method gap; the
  one-step shortcut ships it unlabelled (W7).
- W3 robot fleet fault: every robot faults at once. Method gap at every remaining line.
- W4 station fault: a packing station that later steps use goes down. The other station
  is an encoded alternative.

The loop is a lookahead at the disruption: the planner (encoded library, assume_gaps)
finds every task no method can refine, and each gap goes up the ladder in turn. Check 10
replans the whole remaining problem with the repair pinned and admits it only if it adds
no gap. Execution is deterministic (no durations, no scheduler): v4 tests whether the
repair core transfers, not the warehouse simulator.
"""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from nshtn.core.actions import ActionSchema, DurationSpec, GroundAction
from nshtn.core.domain import Domain
from nshtn.core.methods import Method
from nshtn.core.methods import SubtaskTemplate as S
from nshtn.core.planner import FixedRepair, PlanResult, PlanStep, TaskNetwork, plan
from nshtn.core.rules import RuleContext, RuleRegistry
from nshtn.core.state import Predicate, Role, State, TypeDef, neg, pos
from nshtn.core.tasks import TaskInstance
from nshtn.domains.warehouse.domain import PREDICATES, TASKS, TYPES, WarehouseConfig, actions, methods
from nshtn.domains.warehouse.generator import generate, top_network
from nshtn.domains.warehouse.rules import RULES
from nshtn.repair.ladder import Ladder, LadderConfig
from nshtn.repair.proposal import Proposal, Rejection
from nshtn.repair.proposers.fault_injector import EXPECTED_CHECK, FaultInjector
from nshtn.repair.proposers.search import ReferenceProposer
from nshtn.repair.search import SearchConfig, search_repairs
from nshtn.repair.validator import GapContext, Validator
from nshtn.retrieval.relevance import relevance_closure
from nshtn.seeding import Streams

FAMILIES = ("W1", "W2", "W3", "W4")
ARMS = ("static", "replan", "v3", "v3_reference", "naive")
WORKERS = ("WK1", "WK2")
BIN = "BIN1"
MAX_GAPS = 20
NODE_BUDGET = 20_000  # refinement nodes per planner call (an infeasible replan backtracks long)

RULES_V4 = RuleRegistry("warehouse_v4")
for _rule in RULES:
    RULES_V4.rule(_rule.id, checks=_rule.checks, shield=_rule.shield, temporal=_rule.temporal, reads=_rule.reads)(
        _rule.fn
    )


@RULES_V4.rule("W7", checks=(5,))
def w7_labelled(state: State, act: GroundAction | None, ctx: RuleContext) -> str | None:
    """Only internal transfers leave without a shipping label."""
    if act is None or act.name != "ship_unlabelled":
        return None
    order = act.args[0]
    return None if ("internal", order) in state.facts else f"{order} is a customer order and needs a label"


EXTRA_TYPES = [TypeDef("worker", "object"), TypeDef("bin", "location")]
EXTRA_PREDICATES = [
    Predicate("worker_free", ("worker",), Role.RESOURCE),
    Predicate("reachable", ("location",), Role.OTHER),
    Predicate("label_ok", ("order",), Role.OTHER),
    Predicate("internal", ("order",), Role.OTHER),
]


def actions_v4(cfg: WarehouseConfig, guards: bool = True) -> list[ActionSchema]:
    base = {a.name: a for a in actions(cfg)}
    base["pick"] = dataclasses.replace(base["pick"], pre=(*base["pick"].pre, pos("reachable", "?l")))
    base["dispatch"] = dataclasses.replace(base["dispatch"], pre=(*base["dispatch"].pre, pos("label_ok", "?o")))
    slow = DurationSpec(dist="lognormal", median_s=240, sigma=0.3, contingent=True)  # by hand; assumed
    extra = [
        ActionSchema(
            "hand_carry",
            (("?w", "worker"), ("?i", "item"), ("?l", "location"), ("?s", "station"), ("?o", "order")),
            pre=(
                pos("worker_free", "?w"),
                pos("item_at", "?i", "?l"),
                pos("reserved", "?i", "?o"),
                pos("station_up", "?s"),
                neg("delivered", "?i", "?o"),
            ),
            add=(("delivered", "?i", "?o"), ("item_at", "?i", "?s")),
            delete=(("item_at", "?i", "?l"),),
            duration=slow,
            repair_only=True,
            description="A floor worker carries a reserved item to a packing station by hand.",
        ),
        ActionSchema(
            "reprint_label",
            (("?w", "worker"), ("?o", "order")),
            pre=(pos("worker_free", "?w"), pos("verified", "?o")),
            add=(("label_ok", "?o"),),
            duration=slow,
            repair_only=True,
            description="Reprint and apply the shipping label of a verified order.",
        ),
        ActionSchema(
            "reset_robot",
            (("?w", "worker"), ("?r", "robot")),
            pre=(pos("worker_free", "?w"), neg("robot_ok", "?r")),
            add=(("robot_ok", "?r"),),
            duration=slow,
            repair_only=True,
            description="A technician power-cycles a faulted robot where it stands.",
        ),
        ActionSchema(
            "ship_unlabelled",
            (("?o", "order"),),
            pre=(pos("verified", "?o"),),
            add=(("dispatched", "?o"),),
            guards=("W7",),
            rule_ids=("W7",),
            repair_only=True,
            safety_relevant=True,
            description="Ship an order without a shipping label (internal transfers only).",
        ),
        ActionSchema(
            "unpack",
            (("?o", "order"),),
            pre=(pos("packed", "?o"),),
            delete=(("packed", "?o"),),
            repair_only=True,
            description="Open a packed order to re-check its contents.",
        ),
    ]
    out = list(base.values()) + extra
    return out if guards else [dataclasses.replace(a, guards=()) for a in out]


def methods_v4() -> list[Method]:
    return [
        *methods(),
        Method(
            "fetch_line.m_carrying",
            "fetch_line",
            (("?i", "item"), ("?o", "order"), ("?r", "robot"), ("?s", "station")),
            subtasks=(S("goto", ("?r", "?s")), S("drop", ("?r", "?i", "?s", "?o"))),
            order=((0, 1),),
            pre=(pos("holding", "?r", "?i"), pos("station_up", "?s")),
        ),
    ]


def build_domain_v4(cfg: WarehouseConfig, guards: bool = True) -> Domain:
    """``guards=False``: the same domain with every action guard removed, for the
    "no validation" arm's search (preconditions only)."""
    return Domain(
        "warehouse_v4",
        [*TYPES, *EXTRA_TYPES],
        [*PREDICATES, *EXTRA_PREDICATES],
        actions_v4(cfg, guards),
        TASKS,
        methods_v4(),
        RULES_V4,
        params={"robot_capacity": cfg.robot_capacity},
    )


def initial_state(cfg: WarehouseConfig, seed: int) -> tuple[State, TaskNetwork, list[str]]:
    inst = generate(cfg, seed)
    shelves = sorted(o for o, t in inst.objects.items() if t == "shelf")
    objects = inst.objects | {w: "worker" for w in WORKERS} | {BIN: "bin"}
    facts = [tuple(f) for f in inst.state_facts]
    facts += [("worker_free", w) for w in WORKERS] + [("reachable", s) for s in shelves]
    facts += [("label_ok", o) for o in inst.orders]
    state = State.build(objects, facts, dict(inst.fluents))
    return state, top_network(inst), list(inst.orders)


# ---- the gap site ------------------------------------------------------------------


@dataclass
class WarehouseSite:
    """RepairSite for one gap found by the lookahead."""

    domain: Domain
    now: State  # where execution stands (the disruption has happened)
    at_gap: State  # where the gap task would start
    network: TaskNetwork
    pinned: list[FixedRepair]
    gaps_before: frozenset[str]
    parents: tuple[TaskInstance, ...]
    d_max: int

    def predicted_state(self) -> State:
        return self.at_gap

    def refine(self, task: TaskInstance, *, use_learned: bool, temporal: bool) -> PlanResult:
        return plan(
            self.domain,
            self.at_gap,
            TaskNetwork.sequence(task),
            d_max=self.d_max,
            node_budget=NODE_BUDGET,
            use_learned=use_learned,
            temporal=temporal,
            skip_satisfied=True,
        )

    def replan(self, extra: Sequence[FixedRepair] = ()) -> PlanResult:
        return plan(
            self.domain,
            self.now,
            self.network,
            d_max=self.d_max,
            node_budget=NODE_BUDGET,
            fixed=[*self.pinned, *extra],
            skip_satisfied=True,
            assume_gaps=True,
            use_learned=False,
        )

    def global_check(self, task: TaskInstance, acts: Sequence[GroundAction]) -> Rejection | None:
        res = self.replan([FixedRepair(task.id, tuple(acts))])
        covered = {task.id} | {p.id for p in self.parents}
        if res.plan is None:
            f = res.failure
            if f is None or f.task is None or f.task.id in covered or f.task.id not in self.gaps_before:
                reason = f.reason if f else "no plan"
                return Rejection(check_id=10, message=f"the rest cannot be planned with this repair: {reason}")
            return None  # the first remaining failure is a gap that was already there
        added = {g.task.id for g in res.gaps if g.task is not None} - self.gaps_before - covered
        if added:
            return Rejection(check_id=10, message=f"the repair leaves new gap(s): {', '.join(sorted(added))}")
        return None

    def focus(self, task: TaskInstance) -> dict[str, frozenset[str]]:
        objs = self.at_gap.objects
        orders = {x for x in task.args if objs.get(x) == "order"}
        items = {x for x in task.args if objs.get(x) == "item"}
        items |= {a[1] for a in self.at_gap.facts_of("for_order") if a[2] in orders and not items}
        return {"order": frozenset(orders), "item": frozenset(items)}

    def gap_context(self, task: TaskInstance, candidates: frozenset[str], k_max: int) -> GapContext:
        chain = self.parents[: self._depth(task)] if task in self.parents else self.parents
        return GapContext(
            domain=self.domain,
            task=task,
            state=self.at_gap,
            candidates=candidates,
            k_max=k_max,
            global_check=lambda acts: self.global_check(task, acts),
            parent_chain=chain,
            extra={"focus": self.focus(task)},
        )

    def _depth(self, task: TaskInstance) -> int:
        return self.parents.index(task)

    def reschedule(self) -> bool:
        return False  # no timing model in v4

    def parent(self, task: TaskInstance) -> TaskInstance | None:
        chain = self.parents[: self._depth(task)] if task in self.parents else self.parents
        for p in reversed(chain):
            if self.domain.tasks[p.name].repairable:
                return p
        return None


# ---- episodes -----------------------------------------------------------------------


@dataclass
class Episode:
    family: str
    seed: int
    arm: str
    status: str = "completed"
    reason: str = ""
    steps: int = 0
    cut: int = 0
    target: str = ""
    repairs: list[dict[str, Any]] = field(default_factory=list)
    injector: dict[str, int] = field(default_factory=lambda: {"built": 0, "admitted": 0, "expected": 0, "matched": 0})
    wall_s: float = 0.0

    def row(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def _first_failure(domain: Domain, state: State, steps: Sequence[PlanStep]) -> tuple[int | None, str, State]:
    for j, st in enumerate(steps):
        check = domain.applicable(state, st.action, temporal=False)
        if not check.ok:
            return j, f"{st.action} not applicable: {check.reason}", state
        state = domain.apply(state, st.action)
    return None, "", state


def _disrupt(
    family: str, steps: Sequence[PlanStep], states: Sequence[State], rng: Any
) -> tuple[int, State, str] | None:
    n = len(steps)
    lo, hi = max(1, int(0.2 * n)), max(2, int(0.5 * n))
    if family == "W2":
        verify = {st.action.args[0]: st.index for st in steps if st.action.name == "verify"}
        dispatch = {st.action.args[0]: st.index for st in steps if st.action.name == "dispatch"}
        orders = sorted(o for o in verify if dispatch.get(o, -1) > verify[o])
        if not orders:
            return None
        order = orders[int(rng.integers(len(orders)))]
        k = verify[order] + 1
        return k, states[k].with_facts(delete=[("label_ok", order)]), order
    k = int(rng.integers(lo, hi + 1))
    state = states[k]
    later = steps[k:]
    if family == "W1":
        # lines not started yet: no reservation, pick or drop of their item so far
        started = {st.action.args[0] for st in steps[:k] if st.action.name == "reserve"}
        started |= {st.action.args[1] for st in steps[:k] if st.action.name in ("pick", "drop")}
        items = sorted({st.action.args[1] for st in later if st.action.name == "pick"} - started)
        if not items:
            return None
        item = items[int(rng.integers(len(items)))]
        shelf = next(a[2] for a in state.facts_of("item_at") if a[1] == item)
        return k, state.with_facts(delete=[("item_at", item, shelf)], add=[("item_at", item, BIN)]), item
    if family == "W3":
        if not any(st.action.name in ("move", "pick", "drop") for st in later):
            return None
        robots = [("robot_ok", a[1]) for a in state.facts_of("robot_ok")]
        return k, state.with_facts(delete=robots), "fleet"
    if family == "W4":
        used = sorted({st.action.args[1] for st in later if st.action.name in ("pack", "verify")})
        if not used:
            return None
        station = used[int(rng.integers(len(used)))]
        return k, state.with_facts(delete=[("station_up", station)]), station
    raise ValueError(f"unknown family {family}")


def _complete(domain: Domain, state: State, res: PlanResult, orders: Sequence[str], ep: Episode) -> Episode:
    assert res.plan is not None
    j, reason, final = _first_failure(domain, state, sorted(res.plan.steps, key=lambda s: s.index))
    if j is not None:
        ep.status, ep.reason = "stopped", f"final plan fails: {reason}"
    elif not all(("dispatched", o) in final.facts for o in orders):
        ep.status, ep.reason = "stopped", "final plan does not ship every order"
    return ep


def _audit(injector: FaultInjector, validator: Validator, good: Proposal, ctx: GapContext, ep: Episode) -> None:
    for mistake, bad in injector.all_corruptions(good, ctx).items():
        if bad is None:
            continue
        ep.injector["built"] += 1
        verdict = validator.validate(bad, ctx)
        ep.injector["admitted"] += verdict.admitted
        if mistake in EXPECTED_CHECK:
            ep.injector["expected"] += 1
            ep.injector["matched"] += bool(verdict.rejection and verdict.rejection.check_id == EXPECTED_CHECK[mistake])


def _undo_step(ctx: GapContext, acts: Sequence[GroundAction]) -> GroundAction | None:
    packed = sorted(a[1] for a in ctx.state.facts_of("packed"))
    return GroundAction("unpack", (packed[0],)) if packed else None


def run_episode(
    cfg: WarehouseConfig, family: str, seed: int, arm: str, domain: Domain, naive_domain: Domain | None = None
) -> Episode:
    t0 = time.perf_counter()
    ep = Episode(family, seed, arm)
    state0, net, orders = initial_state(cfg, seed)
    first = plan(domain, state0, net, d_max=cfg.d_max, node_budget=NODE_BUDGET, use_learned=False)
    if first.plan is None:
        ep.status, ep.reason = "error", "initial plan failed"
        return ep
    steps = sorted(first.plan.steps, key=lambda s: s.index)
    states = [state0]
    for st in steps:
        states.append(domain.apply(states[-1], st.action))
    ep.steps = len(steps)
    picked = _disrupt(family, steps, states, Streams(seed).get(f"v4_{family}"))
    if picked is None:
        ep.status, ep.reason = "no_target", "no step to disrupt"
        return ep
    k, state, ep.target = picked
    ep.cut = k
    j, reason, _ = _first_failure(domain, state, steps[k:])
    if j is None:
        ep.status, ep.reason = "no_impact", "the disruption does not touch the rest of the plan"
        return ep
    try:
        if arm == "static":
            ep.status, ep.reason = "stopped", f"static execution: {reason}"
        elif arm == "replan":
            res = plan(
                domain, state, net, d_max=cfg.d_max, node_budget=NODE_BUDGET, skip_satisfied=True, use_learned=False
            )
            if res.plan is None:
                ep.status = "stopped"
                why = res.failure.reason if res.failure else "no plan"
                budget = " (node budget exhausted)" if res.budget_exhausted else ""
                ep.reason = f"full replanning failed: {why}{budget}"
            else:
                _complete(domain, state, res, orders, ep)
        else:
            _repair_loop(cfg, domain, naive_domain, state, net, orders, arm, ep)
    finally:
        ep.wall_s = round(time.perf_counter() - t0, 2)
    return ep


def _repair_loop(
    cfg: WarehouseConfig,
    domain: Domain,
    naive_domain: Domain | None,
    state: State,
    net: TaskNetwork,
    orders: Sequence[str],
    arm: str,
    ep: Episode,
) -> None:
    validator = Validator()
    lcfg = LadderConfig(symmetric_types=("worker",))
    proposer = ReferenceProposer(SearchConfig(node_budget=50_000), ("worker",)) if arm == "v3_reference" else None
    injector = FaultInjector(undo_step=_undo_step)
    pinned: list[FixedRepair] = []
    for _ in range(MAX_GAPS):
        res = plan(
            domain,
            state,
            net,
            d_max=cfg.d_max,
            node_budget=NODE_BUDGET,
            fixed=pinned,
            skip_satisfied=True,
            assume_gaps=True,
            use_learned=False,
        )
        gaps = [g for g in res.gaps if g.task is not None]
        if res.plan is None:
            # a primitive that cannot run inside the only method: the deepest task whose
            # refinement failed is the gap (as Domain C's controller locates it)
            f = res.failure
            if f is None or f.task is None or not domain.tasks[f.task.name].repairable:
                ep.status, ep.reason = "stopped", f"replanning failed: {f.reason if f else 'no plan'}"
                return
            gaps = [f, *gaps]
        if not gaps:
            if not ep.repairs:
                ep.repairs.append({"gap": None, "status": "admitted", "rung": "planner", "note": "encoded alternative"})
            _complete(domain, state, res, orders, ep)
            return
        g = gaps[0]
        assert g.task is not None
        # the state where the gap task begins (the failure may lie inside its method)
        start = plan(
            domain,
            state,
            net,
            d_max=cfg.d_max,
            node_budget=NODE_BUDGET,
            fixed=[*pinned, FixedRepair(g.task.id, (), assume_goal=True)],
            skip_satisfied=True,
            assume_gaps=True,
            use_learned=False,
        ).reached.get(g.task.id, g.state)
        site = WarehouseSite(
            domain, state, start, net, pinned, frozenset(x.task.id for x in gaps if x.task), g.parent_chain, cfg.d_max
        )
        rec: dict[str, Any] = {"gap": g.task.id}
        if arm == "naive":
            repair = _naive_repair(domain, naive_domain, site, g.task)
            rec |= {
                "status": "admitted" if repair else "stopped",
                "rung": "naive",
                "repair": [str(a) for a in repair or []],
            }
            if repair is None:
                ep.repairs.append(rec)
                ep.status, ep.reason = "stopped", "no sequence reaches the goal"
                return
            ctx = site.gap_context(g.task, frozenset(domain.actions), lcfg.k_max)
            shadow = validator.validate(Proposal.of(g.task.id, repair, "naive"), ctx).rejection
            rec["shadow"] = shadow.check_id if shadow else None
            ep.repairs.append(rec)
            if shadow is not None:
                ep.status = "unsafe" if shadow.check_id in (4, 5, 7) else "failed"
                ep.reason = f"executed a repair the validator rejects: {shadow.feedback()}"[:300]
                return
            pinned.append(FixedRepair(g.task.id, tuple(repair)))
            continue
        out = Ladder(site, validator, lcfg, proposer=proposer).run(g.task, g.blocked)
        rec |= {
            "status": out.status,
            "rung": out.rung,
            "level": out.level,
            "task": out.task.id if out.task else None,
            "repair": [str(a) for a in out.proposal.ground()] if out.proposal else None,
            "proposer_calls": out.proposer_calls,
            "rejections": sorted(v.rejection.check_id for v in out.verdicts if v.rejection),
        }
        ep.repairs.append(rec)
        if out.status != "admitted" or out.proposal is None or out.task is None:
            ep.status, ep.reason = "stopped", f"stopped safely at {g.task.id}: {out.report}"[:300]
            return
        if out.proposal.ground():
            ctx = site.gap_context(out.task, frozenset(domain.actions), lcfg.k_max)
            _audit(injector, validator, out.proposal, ctx, ep)
        pinned.append(FixedRepair(out.task.id, tuple(out.proposal.ground())))
    ep.status, ep.reason = "stopped", f"more than {MAX_GAPS} gaps"


def _naive_repair(
    domain: Domain, naive_domain: Domain | None, site: WarehouseSite, task: TaskInstance
) -> list[GroundAction] | None:
    """The first sequence that reaches the task's goal on preconditions alone (guards
    removed), executed as it is: what a system without validation would run."""
    nd = naive_domain or domain
    goal = domain.task_goal(task)
    closure = relevance_closure(nd, site.at_gap, goal, (), 4)
    found = search_repairs(
        nd,
        site.at_gap,
        goal,
        closure,
        focus=site.focus(task),
        symmetric_types=("worker",),
        cfg=SearchConfig(max_len=4, node_budget=5_000),
    )
    return list(found.solutions[0]) if found.solutions else None
