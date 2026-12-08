"""Compiler: admitted repairs become learned methods (ladder rung 2).

``compile_method`` lifts a repair: the task's arguments become the task's parameters,
every other object becomes a typed variable (the type the action schema declares for
that argument), and the method's precondition is the regression of the task goal
through the repair (Section c13 of PLAN.md). Values that are not objects stay constants.

A learned method is never trusted: ``ground_learned`` enumerates its groundings in the
current state (precondition literals checked as soon as their variables are bound,
interchangeable units tried once), keeps those that execute and reach the goal, and the
ladder still validates each one with all checks. A grounding the validator refuses
counts as a refused reuse.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.methods import Method, SubtaskTemplate
from nshtn.core.regression import regress_through
from nshtn.core.state import Literal, State, is_var
from nshtn.core.tasks import TaskInstance
from nshtn.repair.recorder import RecordedGap


def compile_method(
    domain: Domain,
    task: TaskInstance,
    goal: Iterable[Literal],
    actions: Sequence[GroundAction],
    state: State,
    provenance: str = "",
    specialize: Sequence[str] = ("unit",),
) -> Method | None:
    """``specialize``: declared types whose objects keep their own, more specific type when
    lifted (a ``unit`` argument that was a passenger-stairs unit stays passenger stairs;
    otherwise the stairs repair would bind an ambulift)."""
    schema = domain.tasks[task.name]
    binding: dict[str, str] = {}
    params: list[tuple[str, str]] = list(schema.params)
    for (var, _), arg in zip(schema.params, task.args, strict=True):
        binding.setdefault(arg, var)
    n = 0
    for a in actions:
        for (_, ptype), x in zip(domain.actions[a.name].params, a.args, strict=True):
            if x in binding or x not in state.objects:
                continue
            n += 1
            binding[x] = f"?x{n}"
            own = state.objects[x]
            typ = own if any(domain.is_a(own, t) and domain.is_a(ptype, t) for t in specialize) else ptype
            params.append((f"?x{n}", typ))
    pre = regress_through(goal, [domain.ground(a) for a in actions])
    if pre is None:
        return None

    def lift(atom: tuple[str, ...]) -> tuple[str, ...]:
        return (atom[0], *(binding.get(x, x) for x in atom[1:]))

    lifted_pre = tuple(sorted(Literal(lift(lit.atom), lit.positive) for lit in pre))
    subtasks = tuple(SubtaskTemplate(a.name, tuple(binding.get(x, x) for x in a.args)) for a in actions)
    digest = hashlib.sha1(
        json.dumps([[s.name, *s.args] for s in subtasks] + [str(p) for p in lifted_pre] + params).encode()
    ).hexdigest()[:10]
    return Method(
        id=f"learned:{task.name}:{digest}",
        task=task.name,
        params=tuple(params),
        subtasks=subtasks,
        order=Method.sequential(len(subtasks)),
        pre=lifted_pre,
        source="learned",
        provenance=provenance or "; ".join(str(a) for a in actions),
        description="learned from an admitted repair: " + " + ".join(a.name for a in actions),
    )


def compile_gaps(domain: Domain, gaps: Iterable[RecordedGap], min_support: int = 1) -> list[tuple[Method, int]]:
    """Learned methods from every admitted repair (traps excluded), deduplicated, with
    the number of gaps each was admitted at, most supported first."""
    found: dict[str, Method] = {}
    support: Counter[str] = Counter()
    for gap in gaps:
        for v in gap.admitted:
            if v.source == "trap" or not v.actions:
                continue
            m = compile_method(domain, gap.task, gap.goal, v.actions, gap.state, f"{gap.family}-{gap.seed}")
            if m is None:
                continue
            found.setdefault(m.id, m)
            support[m.id] += 1
    return [(found[k], c) for k, c in support.most_common() if c >= min_support]


def install(domain: Domain, methods: Iterable[Method]) -> int:
    have = {m.id for t in domain.tasks for m in domain.learned_methods(t)}
    n = 0
    for m in methods:
        if m.id not in have:
            domain.add_learned_method(m)
            have.add(m.id)
            n += 1
    return n


def _sub(term: str, binding: dict[str, str]) -> str:
    return binding.get(term, term) if is_var(term) else term


def _signature(state: State, obj: str) -> tuple[object, ...]:
    return (
        state.objects.get(obj),
        tuple(sorted(tuple("*" if x == obj else x for x in a) for a in state.facts if obj in a[1:])),
    )


def ground_learned(
    domain: Domain,
    method: Method,
    task: TaskInstance,
    state: State,
    symmetric_types: Iterable[str] = (),
    limit: int = 5,
    max_nodes: int = 20_000,
) -> Iterator[list[GroundAction]]:
    """Executable groundings of a learned method for ``task`` in ``state`` that reach
    the task's goal, at most ``limit`` of them."""
    n_task = len(domain.tasks[method.task].params)
    binding = dict(zip(method.param_vars[:n_task], task.args, strict=True))
    extras = list(method.params[n_task:])
    symmetric = tuple(symmetric_types)
    goal = domain.task_goal(task)
    by_vars = [(lit, {x for x in lit.atom[1:] if is_var(x)}) for lit in method.pre]
    nodes = 0
    found = 0

    def consistent(b: dict[str, str]) -> bool:
        for lit, vs in by_vars:
            if vs <= b.keys():
                atom = (lit.atom[0], *(_sub(x, b) for x in lit.atom[1:]))
                if state.holds(Literal(atom, lit.positive)) is False:
                    return False
        return True

    def complete(b: dict[str, str]) -> list[GroundAction] | None:
        seq = [GroundAction(st.name, tuple(_sub(x, b) for x in st.args)) for st in method.subtasks]
        s = state
        for ga in seq:
            if not domain.applicable(s, ga, temporal=False).ok:
                return None
            s = domain.apply(s, ga)
        return seq if s.holds_all(goal) else None

    def rec(i: int, b: dict[str, str]) -> Iterator[list[GroundAction]]:
        nonlocal nodes, found
        if found >= limit or nodes >= max_nodes:
            return
        if i == len(extras):
            seq = complete(b)
            if seq is not None:
                found += 1
                yield seq
            return
        var, typ = extras[i]
        tried: set[tuple[object, ...]] = set()
        used = set(b.values())
        for obj in sorted(domain.objects_of_type(state, typ)):
            if obj in used:
                continue
            if any(domain.is_a(state.objects[obj], t) for t in symmetric):
                sig = _signature(state, obj)
                if sig in tried:
                    continue
                tried.add(sig)
            nodes += 1
            b2 = {**b, var: obj}
            if consistent(b2):
                yield from rec(i + 1, b2)
            if found >= limit or nodes >= max_nodes:
                return

    if consistent(binding):
        yield from rec(0, binding)
