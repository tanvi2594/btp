"""The apron model in PDDL and HDDL, for planners written by others.

Fast Downward (PDDL) and PANDA (HDDL) read text, not Python, so the rule guards are written
out as preconditions:

- a rule that cannot change while planning (equipment fit C2, duty limits C5, bag match C4,
  MEL restrictions C6 without repair actions) becomes a static predicate, computed by calling
  the rule itself on the start state;
- the fuelling rule C1 becomes a condition on the same facts the rule reads;
- the stand rule C7 (which other aircraft are on stands that cannot be used at the same
  time) becomes one action per aircraft and stand with the conflicts listed as negative
  preconditions. This needs no axioms, so every heuristic of Fast Downward applies.

Temporal rules are left out, as in the HTN planner (the scheduler handles them). The HDDL
version has this project's methods. Choices its binders make in Python (which unit, which
stand) are left to the planner; the order in which stands, crews and start-up times are dealt
with is the binders'. Plans come back through ``Exported.read`` as ground actions and are
checked by executing them in this project's model.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from nshtn.core.actions import ActionSchema, GroundAction
from nshtn.core.domain import Domain
from nshtn.core.methods import Method
from nshtn.core.rules import RuleContext
from nshtn.core.state import Atom, Literal, State
from nshtn.domains.apron.config import ApronConfig
from nshtn.domains.apron.model import FLEET_SUPPLIER, UNIT_FLEETS
from nshtn.domains.apron.rules import (
    BOARDING_ACTIONS,
    RULES,
    mars_conflict,
    stand_compatibility,
    unit_compatibility,
    visit_type,
)

PAX_FUELLING = "(and (fuel_comm ?v) (cabin_crew_at_doors ?v) (exits_clear ?v) (not (door_obstructed ?v)))"
BANK_TASKS = ("operate_bank", "stands", "crew_control", "acdm_sequence", "equipment", "turnarounds")


def _name(x: str) -> str:
    return re.sub(r"[^a-z0-9_]", "_", x.lower())


def _term(x: str) -> str:
    return x if x.startswith("?") else _name(x)


def _atom(atom: Iterable[str]) -> str:
    return "(" + " ".join(_term(x) for x in atom) + ")"


def _lit(lit: Literal) -> str:
    return _atom(lit.atom) if lit.positive else f"(not {_atom(lit.atom)})"


def _params(params: Sequence[tuple[str, str]]) -> str:
    return "(" + " ".join(f"{v} - {t}" for v, t in params) + ")"


@dataclass
class Exported:
    domain: str
    problem: str
    # exported action name -> (schema name, arguments with the exported parameters as ?x)
    actions: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = field(default_factory=dict)
    objects: dict[str, str] = field(default_factory=dict)  # exported object name -> id

    def ground(self, name: str, args: Sequence[str]) -> GroundAction:
        schema, template, params = self.actions[name]
        bound = dict(zip(params, args, strict=True))
        return GroundAction(schema, tuple(self.objects[bound[x]] if x in bound else x for x in template))

    def read(self, lines: Iterable[str]) -> list[GroundAction]:
        """Ground actions from lines ``(name arg ...)`` (Fast Downward) or ``name arg ...``."""
        plan = []
        for line in lines:
            words = line.strip().strip("()").lower().split()
            if words and words[0] in self.actions:
                plan.append(self.ground(words[0], words[1:]))
        return plan


class ApronExporter:
    """``repairs``: include the repair-only actions (for the problem of one gap). ``focus``:
    the visits whose stand may still be chosen or entered (all by default)."""

    def __init__(
        self, cfg: ApronConfig, domain: Domain, start: State, repairs: bool = False, focus: set[str] | None = None
    ) -> None:
        self.cfg, self.domain, self.start, self.repairs = cfg, domain, start, repairs
        visits = domain.objects_of_type(start, "visit")
        self.visits = [v for v in visits if focus is None or v in focus]
        self.stands = domain.objects_of_type(start, "stand")
        self.units = domain.objects_of_type(start, "unit")
        self.static: set[Atom] = set()
        self.extra: dict[str, tuple[str, ...]] = {}  # added predicates: name -> parameter types
        self.map: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {}
        self.ctx = domain.rule_context(start)
        self.linear = False
        self._compile_static()

    # ---- rules as facts --------------------------------------------------------------

    def _add(self, name: str, types: tuple[str, ...], *args: str) -> None:
        self.extra[name] = types
        self.static.add((name, *args))

    def _ok(self, rule: str, name: str, *args: str) -> bool:
        ctx = RuleContext(params=self.ctx.params, conditions=self.ctx.conditions)
        return RULES[rule](self.start, GroundAction(name, args), ctx).ok

    def _compile_static(self) -> None:
        cfg, state = self.cfg, self.start
        for name, types in (
            ("c2_type", ("unit", "visit")),
            ("c2_stand", ("unit", "stand")),
            ("supplies", ("unit", "visit")),
            ("not_tug", ("unit",)),
            ("c4_ok", ("visit",)),
            ("c5_ok", ("visit", "crew")),
            ("c6_release_ok", ("visit",)),
            ("c6_apu_ok", ("visit",)),
            ("c6_dispatch_ok", ("visit",)),
            ("swapped", ("visit",)),
        ):
            self.extra[name] = types
        hydrant = next(s.id for s in cfg.infrastructure.stands if s.hydrant)
        owner = {a[1]: a[2] for a in state.facts_of("owned_by")}
        handler = {a[1]: a[2] for a in state.facts_of("handled_by")}
        all_visits = self.domain.objects_of_type(state, "visit")
        for u in self.units:
            fleet = state.objects[u]
            if fleet != "tug":
                self.static.add(("not_tug", u))
            for s in self.stands:
                if cfg.fleet(fleet).needs_stand != "hydrant" or cfg.stand(s).hydrant:
                    self.static.add(("c2_stand", u, s))
            for v in all_visits:
                if unit_compatibility(cfg, state, u, v, hydrant) is None:
                    self.static.add(("c2_type", u, v))
                supplier = FLEET_SUPPLIER[fleet]
                if owner.get(u) == (handler.get(v) if supplier == "handler" else supplier):
                    self.static.add(("supplies", u, v))
        crews = self.domain.objects_of_type(state, "crew")
        for v in all_visits:
            if self._ok("C4", "close_doors", v):
                self.static.add(("c4_ok", v))
            if self._ok("C6", "technical_release", v):
                self.static.add(("c6_release_ok", v))
            if self._ok("C6", "start_apu", v, ""):
                self.static.add(("c6_apu_ok", v))
            if self._ok("C6", "dispatch_check", v):
                self.static.add(("c6_dispatch_ok", v))
            for c in crews:
                if self._ok("C5", "check_crew", v, c):
                    self.static.add(("c5_ok", v, c))

    def _guards(self, schema: ActionSchema) -> list[str]:
        """The non-temporal rule guards of a lifted action, as conditions."""
        n, out = schema.name, []
        if "C1" in schema.guards:
            if n == "start_fuelling":
                barred = set(self.cfg.rules.c1.unauthorised_fleets)
                out += ["(chocks_in ?v)", "(engines_off ?v)"]
                out += [f"(not (unit_attached {_name(u)} ?v))" for u in self.units if self.start.objects[u] in barred]
                empty = "(and (deboarded ?v) (not (boarding ?v)) (not (boarded ?v)))"
                out.append(f"(or {empty} {PAX_FUELLING})")
            elif n in BOARDING_ACTIONS:
                out.append(f"(or (not (fuel_in_progress ?v)) {PAX_FUELLING})")
        if "C2" in schema.guards:
            out += ["(c2_type ?u ?v)", "(c2_stand ?u ?s)"]
        if "C3" in schema.guards and n != "issue_loadsheet":
            out.append("(loadsheet_issued ?v)")
        if "C4" in schema.guards:
            out.append("(c4_ok ?v)")
        if "C5" in schema.guards:
            out.append("(c5_ok ?v ?c)")
        if "C6" in schema.guards:
            out += self._mel(n)
        if "C9" in schema.guards:
            out.append("(tsat_published ?v)" if n == "request_startup" else "(startup_approved ?v)")
        return out

    def _mel(self, action: str) -> list[str]:
        if action == "start_apu":
            return ["(c6_apu_ok ?v)"]
        if not self.repairs:
            return ["(c6_release_ok ?v)" if action == "technical_release" else "(c6_dispatch_ok ?v)"]
        # with repair actions an item can be deferred, and the flight given to a spare tail
        out = []
        for item in self.domain.objects_of_type(self.start, "mel_item"):
            i = _name(item)
            barred = item == "autoland" and self.ctx.conditions.get("lvp") and action != "technical_release"
            deferred = "" if barred else f" (mel_deferred ?v {i})"
            out.append(f"(or (not (mel_open ?v {i})) (swapped ?v){deferred})")
        return out

    # ---- actions ----------------------------------------------------------------------

    def _stand_conflicts(self, action: str, v: str, s: str) -> list[str] | None:
        """C7 for one aircraft and stand: None if it can never use it, else the facts that
        must be false."""
        cfg, state = self.cfg, self.start
        ac_type = visit_type(state, v)
        if ac_type is None or stand_compatibility(cfg, ac_type, s) is not None:
            return None
        out = []
        for other in self.domain.objects_of_type(state, "visit"):
            if other == v:
                continue
            if action != "on_block" and not self._overlap(v, other):
                continue
            predicate = "ac_on_stand" if action == "on_block" else "assigned_stand"
            out += [f"(not ({predicate} {_name(other)} {_name(t)}))" for t in self.stands if mars_conflict(cfg, s, t)]
        return out

    def _overlap(self, a: str, b: str) -> bool:
        def window(v: str) -> tuple[float, float]:
            # on stand from the start without an arrival, to the end without a departure
            lo, hi = self.start.fluent("sibt", v), self.start.fluent("sobt", v)
            return (
                float(lo) if isinstance(lo, int | float) else float("-inf"),
                float(hi) if isinstance(hi, int | float) else float("inf"),
            )

        buffer = self.cfg.rules.c7.stand_buffer_s
        (s1, e1), (s2, e2) = window(a), window(b)
        return s1 < e2 + buffer and s2 < e1 + buffer

    def _action(self, schema: ActionSchema) -> list[str]:
        pre = [_lit(p) for p in schema.pre]
        add, delete = [_atom(a) for a in schema.add], [f"(not {_atom(a)})" for a in schema.delete]
        if schema.name == "swap_tail":
            add.append("(swapped ?v)")
        variables = schema.param_vars
        if "C7" not in schema.guards:
            name = _name(schema.name)
            self.map[name] = (schema.name, variables, variables)
            same = [
                f"(not (= {a} {b}))"
                for i, (a, ta) in enumerate(schema.params)
                for b, tb in schema.params[i + 1 :]
                if ta == tb
            ]
            body = [*pre, *same, *self._guards(schema)]
            return [self._write(name, _params(schema.params), body, [*add, *delete])]
        out = []
        target = "?n" if schema.name == "reassign_stand" else "?s"
        for v in self.visits:
            for s in self.stands:
                conflicts = self._stand_conflicts(schema.name, v, s)
                if conflicts is None:
                    continue
                name = f"{_name(schema.name)}__{_name(v)}__{_name(s)}"
                rest = [(x, t) for x, t in schema.params if x not in ("?v", target)]
                template = tuple({"?v": v, target: s}.get(x, x) for x in variables)
                self.map[name] = (schema.name, template, tuple(x for x, _ in rest))

                def fill(texts: list[str], v: str = v, s: str = s) -> list[str]:
                    return [re.sub(re.escape(target) + r"\b", _name(s), re.sub(r"\?v\b", _name(v), t)) for t in texts]

                out.append(self._write(name, _params(rest), fill(pre) + conflicts, fill([*add, *delete])))
        return out

    @staticmethod
    def _write(name: str, params: str, pre: list[str], effect: list[str]) -> str:
        body = " ".join(dict.fromkeys(pre))
        return (
            f"(:action {name}\n :parameters {params}\n :precondition (and {body})\n :effect (and {' '.join(effect)}))"
        )

    # ---- files ------------------------------------------------------------------------

    def _header(self, requirements: str) -> list[str]:
        types: dict[str, list[str]] = {}
        for t in self.domain.types.values():
            if t.name != "object":
                types.setdefault(t.parent or "object", []).append(t.name)
        predicates = [(p.name, p.arg_types) for p in self.domain.predicates.values()]
        predicates += list(self.extra.items())
        constants: dict[str, list[str]] = {}
        for o, kind in sorted(self.start.objects.items()):
            constants.setdefault(kind, []).append(_name(o))
        return [
            "(define (domain apron)",
            f"(:requirements {requirements})",
            "(:types " + " ".join(f"{' '.join(kids)} - {parent}" for parent, kids in types.items()) + ")",
            "(:constants " + " ".join(f"{' '.join(names)} - {t}" for t, names in constants.items()) + ")",
            "(:predicates "
            + " ".join(f"({n} {' '.join(f'?x{i} - {t}' for i, t in enumerate(args))})" for n, args in predicates)
            + ")",
        ]

    def _init(self) -> str:
        known = set(self.domain.predicates)
        facts = sorted(a for a in self.start.facts if a[0] in known) + sorted(self.static)
        return "(:init " + " ".join(_atom(a) for a in facts) + ")"

    def _schemas(self) -> list[ActionSchema]:
        return [s for s in self.domain.actions.values() if self.repairs or not s.repair_only]

    def _result(self, domain: list[str], problem: list[str]) -> Exported:
        names = {_name(o): o for o in self.start.objects}
        if len(names) != len(self.start.objects):
            raise ValueError("two objects have the same exported name")
        return Exported("\n".join(domain) + "\n)\n", "\n".join(problem) + "\n", dict(self.map), names)

    def pddl(self, goal: Iterable[Literal]) -> Exported:
        self.map = {}
        domain = self._header(":typing :negative-preconditions :disjunctive-preconditions :equality")
        for schema in self._schemas():
            domain += self._action(schema)
        wanted = " ".join(sorted(_lit(g) for g in goal))
        return self._result(
            domain,
            ["(define (problem bank) (:domain apron)", self._init(), f"(:goal (and {wanted}))", ")"],
        )

    # ---- HDDL -------------------------------------------------------------------------

    def hddl(self, tasks: Sequence[str] | None = None, linear: bool = False) -> Exported:
        """The whole bank as a task network: every pending stand, crew and start-up time in
        the binders' order, then every turnaround, in any order. ``tasks``: instead of whole
        turnarounds, these tasks of each aircraft one after another (smaller problems).
        ``linear``: every network totally ordered, in the order in which this project's
        planner refines it (it linearises depth first), instead of partially ordered."""
        self.map, self.linear = {}, linear
        domain = self._header(":hierarchy :typing :negative-preconditions :disjunctive-preconditions :equality")
        visits = self.domain.objects_of_type(self.start, "visit")
        domain.append("(:task choose_stand :parameters (?v - visit))")
        for t in self.domain.tasks.values():
            if t.name not in BANK_TASKS:
                domain.append(f"(:task {t.name} :parameters {_params(t.params)})")
        actions = [text for schema in self._schemas() for text in self._action(schema)]
        for name, (schema, args, _) in self.map.items():
            if schema == "allocate_stand":
                v, s = _name(args[0]), _name(args[1])
                domain.append(self._method(f"choose__{v}__{s}", f"(choose_stand {v})", "()", [], [f"({name})"], ()))
            elif schema == "on_block":
                v, s = _name(args[0]), _name(args[1])
                pre = [f"(assigned_stand {v} {s})", f"(not (stand_blocked {s}))"]
                domain.append(self._method(f"block_in__{v}__{s}", f"(block_in {v})", "()", pre, [f"({name})"], ()))
        for task in self.domain.tasks:
            for m in self.domain.encoded_methods(task):
                if task not in BANK_TASKS and m.id != "block_in.m":
                    domain.append(self._lifted(m))
        domain += actions

        def pending(predicate: str) -> list[str]:
            found = [a[1] for a in self.start.facts_of(predicate)]
            return sorted(found, key=lambda v: (self.start.fluent("start", v, default=0), v))

        crew = {a[1]: a[2] for a in self.start.facts_of("paired")}
        before = [f"(choose_stand {_name(v)})" for v in pending("pending_stand")]
        before += [f"(confirm_crew {_name(v)} {_name(crew[v])})" for v in pending("pending_crew")]
        before += [f"(publish_tsat {_name(v)})" for v in pending("pending_tsat")]
        turns = [
            f"({task} {_name(v)})" for v in pending("pending_turn") if v in visits for task in tasks or ["turnaround"]
        ]
        subtasks = " ".join(f"(t{i} {t})" for i, t in enumerate([*before, *turns]))
        order = [f"(< t{i} t{i + 1})" for i in range(len(before) - 1)]
        first = len(before)
        order += [f"(< t{first - 1} t{first + k})" for k in range(len(turns)) if before]
        order += [f"(< t{first + k} t{first + k + 1})" for k in range(len(turns) - 1) if tasks and (k + 1) % len(tasks)]
        if linear:
            order = [f"(< t{i} t{i + 1})" for i in range(len(before) + len(turns) - 1)]
        network = f"(:htn :parameters () :subtasks (and {subtasks}) :ordering (and {' '.join(order)}))"
        return self._result(domain, ["(define (problem bank) (:domain apron)", network, self._init(), ")"])

    @staticmethod
    def _method(
        name: str, task: str, params: str, pre: list[str], subtasks: list[str], order: Iterable[tuple[int, int]]
    ) -> str:
        text = f"(:method {name}\n :parameters {params}\n :task {task}\n :precondition (and {' '.join(pre)})"
        if subtasks:
            text += "\n :subtasks (and " + " ".join(f"(s{i} {t})" for i, t in enumerate(subtasks)) + ")"
            pairs = " ".join(f"(< s{i} s{j})" for i, j in order)
            if pairs:
                text += f"\n :ordering (and {pairs})"
        else:
            text += "\n :subtasks ()"
        return text + ")"

    def _lifted(self, m: Method) -> str:
        pre = [_lit(p) for p in m.pre]
        fleets = [(x, t) for x, t in m.params if t in UNIT_FLEETS]
        if m.id != "end_pax_access.m_stairs":
            pre += [f"(supplies {x} ?v)" for x, _ in fleets]
        pre += [f"(not (= {a} {b}))" for i, (a, ta) in enumerate(fleets) for b, tb in fleets[i + 1 :] if ta == tb]
        if m.id == "clear_stand.m_next":
            pre += ["(not_tug ?u)", "(unit_attached ?u ?v)"]
        for guard in m.guards:
            if guard == "H-clear":
                others = [u for u in self.units if self.start.objects[u] != "tug"]
                pre += [f"(not (unit_attached {_name(u)} ?v))" for u in others]
            elif guard == "C5":
                pre.append("(c5_ok ?v ?c)")
            elif guard == "C6":
                pre.append("(c6_dispatch_ok ?v)")
            else:
                raise ValueError(f"{m.id}: guard {guard} has no HDDL form")
        head = self.domain.tasks[m.task]
        mine = [x for x, _ in m.params][: len(head.params)]
        subtasks = [_atom((s.name, *s.args)) for s in m.subtasks]
        order = m.order
        if self.linear:
            line = _topological(len(subtasks), m.order)
            order = tuple(itertools.pairwise(line))
        return self._method(_name(m.id), _atom((m.task, *mine)), _params(m.params), pre, subtasks, order)


def _topological(n: int, order: Iterable[tuple[int, int]]) -> list[int]:
    """0..n-1 in an order that keeps ``order``, lowest index first among the ready ones."""
    before = {j: {i for i, k in order if k == j} for j in range(n)}
    line: list[int] = []
    while len(line) < n:
        line.append(min(j for j in range(n) if j not in line and before[j] <= set(line)))
    return line
