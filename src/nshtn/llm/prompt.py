"""The repair prompt: only the local context of one gap.

It holds the failed task and its goal, why the library and the symbolic ladder failed
(from the failure certificate), the part of the state that matters, the objects that may
be named, the permitted actions with their conditions and the rules guarding them, the
completed work that must not be undone, and the reasons earlier proposals were rejected.
Its size depends on the gap, not on the plan.
"""

from __future__ import annotations

import json
from collections.abc import Iterable

from nshtn.core.actions import ActionSchema
from nshtn.core.domain import Domain
from nshtn.core.state import Literal
from nshtn.llm.client import PromptLimits
from nshtn.llm.rag import Retrieval
from nshtn.repair.certificate import FailureCertificate
from nshtn.repair.proposal import Rejection
from nshtn.repair.search import gap_rules
from nshtn.repair.validator import GapContext

SYSTEM = """You repair one failed task in a plan that is being executed.
Propose a short sequence of 1 to {k} actions, chosen only from the PERMITTED ACTIONS, whose arguments are
only objects listed under OBJECTS (or constants shown in the state). Variables such as ?v are placeholders
you must replace with objects of the stated type.
A symbolic validator decides; it rejects a proposal at the first check it fails:
1 format, 2 the repair is for the given task id, 3 known actions, 4 rules hold in the current state,
5 the actions are executable in order (every precondition true when the action runs),
6 the task's goal holds afterwards, 7 nothing completed or recorded is undone,
8 the schedule still meets the off-block deadlines, 9 every action is covered by a procedure in force,
10 the rest of the plan can still be carried out.
Prefer the cheapest safe repair. Never undo completed work, never break a rule, never shortcut a safety step.
Answer with one JSON object and nothing else:
{{"task_id": "<the task id>", "actions": [{{"name": "<action>", "args": ["<object>", ...]}}],
 "rationale": "<one sentence>"}}"""


def _lit(lit: Literal) -> str:
    text = f"{lit.atom[0]}({', '.join(lit.atom[1:])})"
    return text if lit.positive else f"not {text}"


def _atom(atom: Iterable[str]) -> str:
    parts = list(atom)
    return f"{parts[0]}({', '.join(parts[1:])})"


def _schema_line(domain: Domain, schema: ActionSchema) -> str:
    params = ", ".join(f"{v}:{t}" for v, t in schema.params)
    pre = "; ".join(_lit(p) for p in schema.pre) or "-"
    add = "; ".join(_atom(a) for a in schema.add) or "-"
    dele = "; ".join(_atom(a) for a in schema.delete) or "-"
    rules = []
    for rid in schema.guards:
        if rid in domain.rules and rid.startswith("C"):
            doc = domain.rules[rid].description.split("\n")[0].strip()
            rules.append(f"{rid} ({doc})" if doc else rid)
    line = f"- {schema.name}({params}) | pre: {pre} | adds: {add} | deletes: {dele}"
    if rules:
        line += f" | rules: {'; '.join(rules)}"
    if schema.description:
        line += f" | {schema.description}"
    return line


def select_actions(ctx: GapContext, limit: int) -> list[str]:
    """The permitted actions shown, nearest to the goal first: actions that change a goal
    predicate or a predicate the gap's rules read (depth 0), then actions that change a
    precondition of those (depth 1), and so on; repair-only actions first within a depth.
    Check 3 admits library actions outside C(t) when ``allow_library`` is set, so the
    relevant part of the library is shown, not only the closure (which ignores rules)."""
    domain = ctx.domain
    names = sorted(set(ctx.candidates) | (set(domain.actions) if ctx.allow_library else set()))
    frontier = {g.atom[0] for g in ctx.task_goal()}
    for rid in gap_rules(ctx):
        if rid in domain.rules:
            frontier |= set(domain.rules[rid].reads)
    depth: dict[str, int] = {}
    seen: set[str] = set()
    level = 0
    while frontier and level < 6:
        seen |= frontier
        nxt: set[str] = set()
        for n in names:
            if n in depth:
                continue
            schema = domain.actions[n]
            if any(a[0] in frontier for a in (*schema.add, *schema.delete)):
                depth[n] = level
                nxt |= {lit.atom[0] for lit in schema.pre}
                for rid in schema.guards:
                    if level == 0 and rid in domain.rules:
                        nxt |= set(domain.rules[rid].reads)
        frontier = nxt - seen
        level += 1
    ranked = sorted(depth, key=lambda n: (depth[n], not getattr(domain.actions[n], "repair_only", False), n))
    return ranked[:limit] or names[:limit]


def _focus_objects(ctx: GapContext) -> set[str]:
    state = ctx.state
    focus = {x for x in ctx.task.args if x in state.objects}
    for values in ctx.extra.get("focus", {}).values():
        focus |= set(values)
    near = frozenset(focus)  # one step away only: growing the set while reading it depended on the order of a set
    for atom in state.facts:
        if any(x in near for x in atom[1:]) and atom[0] in ("unit_attached", "assigned_stand", "crew_assigned"):
            focus |= set(atom[1:])
    return focus


def _usable(ctx: GapContext, o: str, focus: set[str]) -> bool:
    """Objects the repair may name: the gap's own; free working units; never another
    aircraft (out of scope for a local repair)."""
    domain, state = ctx.domain, ctx.state
    if o in focus:
        return True
    kind = state.objects[o]
    if domain.is_a(kind, "visit"):
        return False
    if domain.is_a(kind, "unit"):
        return ("unit_free", o) in state.facts and ("unit_ok", o) in state.facts
    return True


def select_objects(ctx: GapContext, actions: list[str], limit: int) -> dict[str, list[str]]:
    domain, state = ctx.domain, ctx.state
    focus = _focus_objects(ctx)
    types = sorted({t for n in actions for _, t in domain.actions[n].params})
    out: dict[str, list[str]] = {}
    for typ in types:
        objs = sorted(o for o, t in state.objects.items() if domain.is_a(t, typ))
        usable = [o for o in objs if _usable(ctx, o, focus)]
        ranked = sorted(usable, key=lambda o: (o not in focus, o))
        out[typ] = ranked[:limit]
    return out


def select_facts(ctx: GapContext, objects: dict[str, list[str]], limit: int) -> list[str]:
    state = ctx.state
    focus = _focus_objects(ctx)
    shown = {o for objs in objects.values() for o in objs}
    other_visits = {o for o, t in state.objects.items() if ctx.domain.is_a(t, "visit")} - focus
    first = sorted(a for a in state.facts if any(x in focus for x in a[1:]) and not other_visits & set(a[1:]))
    rest = sorted(
        a
        for a in state.facts
        if a not in set(first) and a[1:] and all(x in shown for x in a[1:]) and not other_visits & set(a[1:])
    )
    return [_atom(a) for a in (first + rest)[:limit]]


def protected_facts(ctx: GapContext) -> list[str]:
    domain, state = ctx.domain, ctx.state
    focus = _focus_objects(ctx)
    facts = [
        _atom(a)
        for a in sorted(state.facts)
        if a[0] in domain.predicates and domain.predicates[a[0]].protected and any(x in focus for x in a[1:])
    ]
    ledger = [" ".join(map(str, e)) for e in sorted(state.ledger) if any(x in focus for x in map(str, e))]
    return facts + ledger


def build_messages(
    ctx: GapContext,
    certificate: FailureCertificate,
    feedback: list[Rejection],
    limits: PromptLimits,
    retrieval: Retrieval | None = None,
    system: str = SYSTEM,
) -> list[dict[str, str]]:
    memory_lines: list[str] = []
    procedure_lines: list[str] = []
    if retrieval is not None:
        memory_lines, must = retrieval.memory_section(ctx)
        ranked = select_actions(ctx, 10_000)
        procedure_lines = retrieval.procedure_section(ctx, ranked)
        actions = retrieval.rerank(ctx, ranked, limits.max_actions, must)
    else:
        actions = select_actions(ctx, limits.max_actions)
    objects = select_objects(ctx, actions, limits.max_objects_per_type)
    facts = select_facts(ctx, objects, limits.max_facts)
    tried = [f"- {m.method_id}: {m.reason}" for m in certificate.methods_tried[:8]] or ["- no encoded method applies"]
    rungs = [f"- {r.rung}: {r.outcome}" + (f" ({r.detail})" if r.detail else "") for r in certificate.rungs]
    sections = [
        f"TASK: {ctx.task.id}",
        "GOAL (must hold after your actions): " + "; ".join(_lit(g) for g in sorted(ctx.task_goal(), key=str)),
        "PARENT TASKS: " + (" > ".join(t.id for t in ctx.parent_chain) or "-"),
        "WHY THE ENCODED METHODS FAILED:",
        *tried,
        *(["SYMBOLIC RECOVERY ALREADY TRIED (all failed):", *rungs] if rungs else []),
        "CURRENT STATE (relevant facts):",
        *(f"- {f}" for f in facts),
        "NUMERIC CONDITIONS:",
        *(f"- {n}" for n in ctx.domain.numeric_text(ctx.state, ctx.task.args) or ["(nothing unusual)"]),
        "OBJECTS (by type):",
        *(f"- {t}: {', '.join(objs) if objs else '(none)'}" for t, objs in objects.items()),
        "PERMITTED ACTIONS:",
        *(_schema_line(ctx.domain, ctx.domain.actions[n]) for n in actions),
        "COMPLETED WORK AND RECORDS (must not be undone):",
        *(f"- {p}" for p in protected_facts(ctx) or ["(none)"]),
    ]
    sections += procedure_lines + memory_lines
    if feedback:
        sections += ["EARLIER PROPOSALS WERE REJECTED:", *(f"- {r.feedback()}" for r in feedback)]
    sections.append(f'Answer with the JSON object only; use "task_id": {json.dumps(ctx.task.id)}.')
    return [
        {"role": "system", "content": system.format(k=ctx.k_max)},
        {"role": "user", "content": "\n".join(sections)},
    ]
