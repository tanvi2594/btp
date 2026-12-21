"""A planning domain: types, predicates, action and task schemas, methods and rules.

Planner, simulator and validator all go through the same ``Domain`` so that
"applicable" and "goal achieved" mean the same thing during planning, execution
and validation.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from nshtn.core.actions import ActionSchema, DurationSpec, GroundAction, GroundedAction
from nshtn.core.methods import Method
from nshtn.core.rules import RuleContext, RuleRegistry, RuleResult
from nshtn.core.state import Atom, Literal, Predicate, State, TypeDef, is_var
from nshtn.core.tasks import TaskInstance, TaskSchema

ConditionsFn = Callable[[State], Mapping[str, Any]]
DurationFn = Callable[[GroundAction, State], DurationSpec]


@dataclass(frozen=True)
class Applicability:
    ok: bool
    failed_literal: Literal | None = None
    failed_rule: RuleResult | None = None
    reason: str = ""


class DomainError(ValueError):
    pass


NumericTextFn = Callable[[State, tuple[str, ...]], list[str]]


class Domain:
    def __init__(
        self,
        name: str,
        types: Iterable[TypeDef],
        predicates: Iterable[Predicate],
        actions: Iterable[ActionSchema],
        tasks: Iterable[TaskSchema],
        methods: Iterable[Method],
        rules: RuleRegistry,
        params: Mapping[str, Any] | None = None,
        conditions: ConditionsFn | None = None,
        durations: DurationFn | None = None,
        numeric_text: NumericTextFn | None = None,
    ) -> None:
        self.name = name
        self._numeric_text = numeric_text
        self.types = {t.name: t for t in types}
        self.predicates = {p.name: p for p in predicates}
        self.actions = {a.name: a for a in actions}
        self.tasks = {t.name: t for t in tasks}
        self._encoded: dict[str, list[Method]] = {}
        self._learned: dict[str, list[Method]] = {}
        for m in methods:
            self._encoded.setdefault(m.task, []).append(m)
        self.rules = rules
        self.params: Mapping[str, Any] = dict(params or {})
        self._conditions = conditions
        self._durations = durations
        self._ground_cache: dict[GroundAction, GroundedAction] = {}
        overlap = set(self.actions) & set(self.tasks)
        if overlap:
            raise DomainError(f"names used for both actions and tasks: {sorted(overlap)}")

    # ---- types and objects -------------------------------------------------------

    def is_a(self, type_name: str, ancestor: str) -> bool:
        current: str | None = type_name
        while current is not None:
            if current == ancestor:
                return True
            current = self.types[current].parent if current in self.types else None
        return False

    def objects_of_type(self, state: State, type_name: str) -> list[str]:
        return sorted(o for o, t in state.objects.items() if self.is_a(t, type_name))

    def check_args(self, state: State, name: str, args: tuple[str, ...]) -> str | None:
        """None if every argument names an existing object of the declared type."""
        if name in self.actions:
            params = self.actions[name].params
        elif name in self.tasks:
            params = self.tasks[name].params
        else:
            return f"unknown action or task {name!r}"
        if len(args) != len(params):
            return f"{name} expects {len(params)} argument(s), got {len(args)}"
        for (var, typ), arg in zip(params, args, strict=True):
            if arg not in state.objects:
                return f"{name}: {var} = {arg!r} is not a known object"
            if not self.is_a(state.objects[arg], typ):
                return f"{name}: {var} = {arg!r} has type {state.objects[arg]}, expected {typ}"
        return None

    # ---- actions -----------------------------------------------------------------

    def is_action(self, name: str) -> bool:
        return name in self.actions

    def is_task(self, name: str) -> bool:
        return name in self.tasks

    def ground(self, ga: GroundAction) -> GroundedAction:
        cached = self._ground_cache.get(ga)
        if cached is None:
            if ga.name not in self.actions:
                raise DomainError(f"unknown action {ga.name!r}")
            cached = self.actions[ga.name].ground(ga.args)
            self._ground_cache[ga] = cached
        return cached

    def duration(self, action: GroundAction, state: State) -> DurationSpec:
        """The duration distribution of ``action`` (may depend on, e.g., aircraft type)."""
        if self._durations is not None:
            return self._durations(action, state)
        return self.actions[action.name].duration

    def numeric_text(self, state: State, args: tuple[str, ...]) -> list[str]:
        """The numeric state that matters to a task on ``args``, in words (visibility,
        alerts, margins): facts alone do not show it, and rules depend on it."""
        return self._numeric_text(state, args) if self._numeric_text else []

    def rule_context(self, state: State) -> RuleContext:
        conditions = self._conditions(state) if self._conditions else {}
        return RuleContext(params=self.params, conditions=conditions)

    def check_guards(
        self,
        state: State,
        guard_ids: Iterable[str],
        action: GroundAction | None,
        *,
        temporal: bool = True,
        ctx: RuleContext | None = None,
    ) -> RuleResult | None:
        """The first violated guard, or None."""
        ctx = ctx or self.rule_context(state)
        for rule_id in guard_ids:
            rule = self.rules[rule_id]
            if rule.temporal and not temporal:
                continue
            result = rule(state, action, ctx)
            if not result.ok:
                return result
        return None

    def applicable(
        self, state: State, action: GroundAction | GroundedAction, *, temporal: bool = True
    ) -> Applicability:
        ga = self.ground(action) if isinstance(action, GroundAction) else action
        for lit in ga.pre:
            if not state.holds(lit):
                return Applicability(False, failed_literal=lit, reason=f"precondition {lit} is false")
        failed = self.check_guards(state, ga.guards, ga.ground_action, temporal=temporal)
        if failed is not None:
            return Applicability(False, failed_rule=failed, reason=f"rule {failed.rule_id}: {failed.message}")
        return Applicability(True)

    def apply(self, state: State, action: GroundAction | GroundedAction) -> State:
        ga = self.ground(action) if isinstance(action, GroundAction) else action
        return state.apply(ga)

    # ---- tasks and methods -------------------------------------------------------

    def task_goal(self, task: TaskInstance) -> frozenset[Literal]:
        return self.tasks[task.name].goal_for(task.args)

    def methods_for(self, task_name: str) -> list[Method]:
        """Encoded methods in declared order, then learned methods."""
        return [*self._encoded.get(task_name, []), *self._learned.get(task_name, [])]

    def encoded_methods(self, task_name: str) -> list[Method]:
        return list(self._encoded.get(task_name, []))

    def learned_methods(self, task_name: str) -> list[Method]:
        return list(self._learned.get(task_name, []))

    def add_learned_method(self, method: Method) -> None:
        if method.source != "learned":
            raise DomainError("only learned methods can be added at run time")
        problems = self._check_method(method)
        if problems:
            raise DomainError("; ".join(problems))
        self._learned.setdefault(method.task, []).append(method)

    def fork(self) -> Domain:
        """A copy sharing schemas and rules but with its own learned-method store."""
        clone = object.__new__(Domain)
        clone.__dict__.update(self.__dict__)
        clone._learned = {k: list(v) for k, v in self._learned.items()}
        clone._ground_cache = dict(self._ground_cache)
        return clone

    # ---- integrity ---------------------------------------------------------------

    def _check_atom(self, atom: Atom, scope: set[str], where: str) -> list[str]:
        problems = []
        pred = self.predicates.get(atom[0])
        if pred is None:
            return [f"{where}: unknown predicate {atom[0]!r}"]
        if len(atom) - 1 != pred.arity:
            problems.append(f"{where}: {atom[0]} expects {pred.arity} argument(s), got {len(atom) - 1}")
        problems.extend(f"{where}: unbound variable {t}" for t in atom[1:] if is_var(t) and t not in scope)
        return problems

    def _check_types(self, params: Iterable[tuple[str, str]], where: str) -> list[str]:
        return [f"{where}: unknown type {t!r}" for _, t in params if t not in self.types]

    def _check_method(self, m: Method) -> list[str]:
        where = f"method {m.id}"
        if m.task not in self.tasks:
            return [f"{where}: unknown task {m.task!r}"]
        problems = self._check_types(m.params, where)
        task_params = self.tasks[m.task].params
        if tuple(t for _, t in m.params[: len(task_params)]) != tuple(t for _, t in task_params):
            problems.append(f"{where}: leading parameters must match task {m.task} parameters")
        scope = set(m.param_vars)
        for lit in m.pre:
            problems.extend(self._check_atom(lit.atom, scope, where))
        problems.extend(f"{where}: unknown guard {g}" for g in m.guards if g not in self.rules)
        for st in m.subtasks:
            if st.name in self.actions:
                arity = len(self.actions[st.name].params)
            elif st.name in self.tasks:
                arity = len(self.tasks[st.name].params)
            else:
                problems.append(f"{where}: unknown subtask {st.name!r}")
                continue
            if len(st.args) != arity:
                problems.append(f"{where}: {st.name} expects {arity} argument(s), got {len(st.args)}")
            problems.extend(f"{where}: unbound variable {a}" for a in st.args if is_var(a) and a not in scope)
        n = len(m.subtasks)
        if any(not (0 <= i < n and 0 <= j < n) or i == j for i, j in m.order):
            problems.append(f"{where}: order index out of range")
        elif _has_cycle(n, m.order):
            problems.append(f"{where}: subtask order has a cycle")
        return problems

    def validate(self) -> list[str]:
        """Static integrity problems; an empty list means the domain is well formed."""
        problems: list[str] = []
        for t in self.types.values():
            if t.parent is not None and t.parent not in self.types:
                problems.append(f"type {t.name}: unknown parent {t.parent!r}")
        for p in self.predicates.values():
            problems.extend(f"predicate {p.name}: unknown type {t!r}" for t in p.arg_types if t not in self.types)
        for a in self.actions.values():
            where = f"action {a.name}"
            problems.extend(self._check_types(a.params, where))
            scope = set(a.param_vars)
            for atom in [*(lit.atom for lit in a.pre), *a.add, *a.delete]:
                problems.extend(self._check_atom(atom, scope, where))
            problems.extend(f"{where}: unknown guard {g}" for g in a.guards if g not in self.rules)
            for need in a.resources:
                if need.param is not None and need.param not in scope:
                    problems.append(f"{where}: resource parameter {need.param} is not a parameter")
        for task in self.tasks.values():
            problems.extend(self._check_types(task.params, f"task {task.name}"))
            for lit in task.goal:
                problems.extend(self._check_atom(lit.atom, set(task.param_vars), f"task {task.name} goal"))
        for methods in self._encoded.values():
            for m in methods:
                problems.extend(self._check_method(m))
        return problems


def _has_cycle(n: int, edges: Iterable[tuple[int, int]]) -> bool:
    succ: dict[int, list[int]] = {i: [] for i in range(n)}
    indeg = [0] * n
    for i, j in edges:
        succ[i].append(j)
        indeg[j] += 1
    queue = [i for i in range(n) if indeg[i] == 0]
    seen = 0
    while queue:
        i = queue.pop()
        seen += 1
        for j in succ[i]:
            indeg[j] -= 1
            if indeg[j] == 0:
                queue.append(j)
    return seen != n
