"""Repair memory (RAG-2): past proposals, admitted and rejected, retrievable by gap.

A case is one validated proposal at one recorded gap: the gap's text (task, unmet goal,
blocking rules, the aircraft's situation), its role-abstracted graph (WL features), the
actions, and the verdict. ``MemoryIndex.query`` ranks cases by

    sim = alpha * k_WL(graph, graph') + (1 - alpha) * cos(tfidf(text), tfidf(text'))

and returns the top admitted and the top rejected cases for the gap, which the prompt
shows as worked examples and as warnings. Admitted cases also feed the compiler
(``repair/compiler.py``), which turns them into learned methods for ladder rung 2.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.state import Literal, State
from nshtn.core.tasks import TaskInstance
from nshtn.repair.recorder import RecordedGap
from nshtn.retrieval.graph import role_graph, wl_features, wl_kernel
from nshtn.retrieval.text import TfIdf, tokenize


def gap_rule_ids(domain: Domain, task_name: str) -> list[str]:
    return sorted({g for m in domain.methods_for(task_name) for g in m.guards})


def symptom_predicates(domain: Domain) -> frozenset[str]:
    """Predicates a repair depends on: preconditions of repair-only actions and what the
    rules read."""
    preds: set[str] = set()
    for schema in domain.actions.values():
        if getattr(schema, "repair_only", False):
            preds |= {lit.atom[0] for lit in schema.pre}
    for rid in {g for s in domain.actions.values() for g in s.guards}:
        if rid in domain.rules:
            preds |= set(domain.rules[rid].reads)
    return frozenset(preds)


def method_needs(domain: Domain, task_name: str, depth: int = 3) -> frozenset[str]:
    """Predicates in the preconditions of the actions the task's encoded methods use."""
    preds: set[str] = set()
    frontier, seen = [task_name], set()
    for _ in range(depth):
        nxt = []
        for t in frontier:
            if t in seen:
                continue
            seen.add(t)
            for m in domain.encoded_methods(t):
                preds |= {lit.atom[0] for lit in m.pre}
                for st in m.subtasks:
                    if st.name in domain.actions:
                        preds |= {lit.atom[0] for lit in domain.actions[st.name].pre}
                    else:
                        nxt.append(st.name)
        frontier = nxt
    return frozenset(preds)


def gap_text(domain: Domain, task: TaskInstance, goal: Iterable[Literal], state: State) -> str:
    """What the gap is about, in words a retriever can match: the task and its methods, the
    goal and what is unmet, the rules involved, the unusual symptom facts about the task's
    arguments and the objects next to them (held by fewer than half of the objects of the
    same type), and what the task's methods need that those objects lack (a dead bridge:
    the stand lacks bridge_ok, which other stands have)."""
    goal = sorted(goal, key=str)  # a set has no order of its own: the text must not depend on the run
    unmet = [g for g in goal if not state.holds(g)]
    rules = gap_rule_ids(domain, task.name)
    reads = sorted({p for r in rules if r in domain.rules for p in domain.rules[r].reads})
    args = set(task.args)
    visit_types = {state.objects.get(a) for a in task.args}
    linked = set(args)
    for a in state.facts:
        if args & set(a[1:]):
            linked |= {x for x in a[1:] if x in state.objects and (x in args or state.objects[x] not in visit_types)}
    by_type: dict[str, int] = {}
    for t in state.objects.values():
        by_type[t] = by_type.get(t, 0) + 1
    holders: dict[tuple[str, str], set[str]] = {}  # (predicate, type of first argument) -> objects
    for a in state.facts:
        if len(a) >= 2 and a[1] in state.objects:
            holders.setdefault((a[0], state.objects[a[1]]), set()).add(a[1])
    symptoms = symptom_predicates(domain)
    unusual = set()
    for a in state.facts:
        if len(a) >= 2 and a[1] in linked and a[0] in symptoms:
            typ = state.objects.get(a[1], "")
            if len(holders.get((a[0], typ), ())) < 0.5 * by_type.get(typ, 1):
                unusual.add(a[0])
    needs = method_needs(domain, task.name)
    lacks = set()
    for o in linked - args:
        typ = state.objects.get(o, "")
        for (pred, t), objs in holders.items():
            if t == typ and pred in needs and o not in objs:  # o has no fact of this predicate at all
                lacks.add(pred)
    methods = sorted({m.id.split(".")[-1] for m in domain.encoded_methods(task.name)})
    globals_ = sorted({a[0] for a in state.facts if len(a) == 1})
    parts = [
        f"task {task.name} methods " + " ".join(methods),
        "goal " + " ".join(g.atom[0] for g in goal),
        "unmet " + " ".join(("not " if not g.positive else "") + g.atom[0] for g in unmet),
        "rules " + " ".join(rules) + " reads " + " ".join(reads),
        "unusual " + " ".join(sorted(unusual)),
        "lacks " + " ".join(sorted(lacks)),
        "conditions " + " ".join(globals_),
    ]
    numeric = domain.numeric_text(state, task.args)
    if numeric:
        parts.append("numeric " + "; ".join(numeric))
    return " | ".join(parts)


def describe_object(state: State, obj: str, task: TaskInstance, limit: int = 4) -> str:
    if obj in task.args:
        return f"{obj}: the task's {state.objects.get(obj, 'argument')}"
    typ = state.objects.get(obj)
    if typ is None:
        return f"{obj}: constant"
    preds = sorted({a[0] for a in state.facts if obj in a[1:] and len(a) <= 3})
    return f"{obj}: {typ}" + (f" ({', '.join(preds[:limit])})" if preds else "")


@dataclass
class CaseRecord:
    case_id: str
    family: str
    seed: int
    task_name: str
    task_id: str
    text: str
    wl: dict[str, int]
    actions: list[list[str]]
    roles: list[str]  # one line per object the actions use (role or type, a few facts)
    outcome: str  # admitted | rejected
    check: int | None = None
    message: str = ""
    source: str = ""

    def ground(self) -> list[GroundAction]:
        return [GroundAction(a[0], tuple(a[1:])) for a in self.actions]

    def signature(self) -> tuple[object, ...]:
        return (self.task_name, tuple(a[0] for a in self.actions), self.outcome, self.check)

    def render(self) -> str:
        acts = "; ".join(f"{a[0]}({', '.join(a[1:])})" for a in self.actions)
        head = f"[{self.outcome}{'' if self.outcome == 'admitted' else f', check {self.check}'}] {self.task_id}: {acts}"
        lines = [head] + [f"    {r}" for r in self.roles]
        if self.outcome != "admitted" and self.message:
            lines.append(f"    why: {self.message[:160]}")
        return "\n".join(lines)


def case_from(gap: RecordedGap, domain: Domain, actions: Sequence[GroundAction], **kw: object) -> CaseRecord:
    objs = sorted({x for a in actions for x in a.args}, key=lambda o: (o not in gap.task.args, o))
    return CaseRecord(
        case_id=f"{gap.family}-{gap.seed}-{gap.key}-"
        + hashlib.sha1(json.dumps([[a.name, *a.args] for a in actions]).encode()).hexdigest()[:8],
        family=gap.family,
        seed=gap.seed,
        task_name=gap.task.name,
        task_id=gap.task.id,
        text=gap_text(domain, gap.task, gap.goal, gap.state),
        wl=dict(wl_features(role_graph(gap.state, gap.task.args))),
        actions=[[a.name, *a.args] for a in actions],
        roles=[describe_object(gap.state, o, gap.task) for o in objs],
        **kw,  # type: ignore[arg-type]
    )


def build_cases(gaps: Iterable[RecordedGap], domain: Domain, max_rejected_per_gap: int = 6) -> list[CaseRecord]:
    """One admitted case per distinct admitted sequence and up to ``max_rejected_per_gap``
    rejected ones per gap (those that got furthest through the checks, traps first)."""
    cases: list[CaseRecord] = []
    for gap in gaps:
        seen: set[tuple[GroundAction, ...]] = set()
        for v in gap.admitted:
            key = tuple(v.actions or ())
            if key in seen:
                continue
            seen.add(key)
            cases.append(case_from(gap, domain, list(key), outcome="admitted", source=v.source))
        rejected = sorted(gap.rejected, key=lambda v: (v.source != "trap", -(v.check or 0)))
        n = 0
        for v in rejected:
            key = tuple(v.actions or ())
            if key in seen or n >= max_rejected_per_gap:
                continue
            seen.add(key)
            n += 1
            cases.append(
                case_from(gap, domain, list(key), outcome="rejected", check=v.check, message=v.message, source=v.source)
            )
    return cases


def save_cases(cases: Iterable[CaseRecord], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for c in cases:
            f.write(json.dumps(asdict(c)) + "\n")


def load_cases(path: Path) -> list[CaseRecord]:
    return [CaseRecord(**json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


@dataclass
class Hit:
    case: CaseRecord
    score: float
    wl: float
    text: float


@dataclass
class MemoryIndex:
    cases: list[CaseRecord]
    alpha: float = 0.5
    _tfidf: TfIdf = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._tfidf = TfIdf([tokenize(c.text) for c in self.cases])

    def query(
        self,
        task_name: str,
        wl: dict[str, int],
        text: str,
        k_admitted: int = 2,
        k_rejected: int = 2,
        exclude: tuple[str, int] | None = None,
    ) -> tuple[list[Hit], list[Hit]]:
        """Top admitted and top rejected cases, one per distinct repair pattern; only cases
        of the same task schema when there are any, else the most similar of other tasks."""
        qv = self._tfidf.vector(tokenize(text))
        hits = []
        for i, c in enumerate(self.cases):
            if exclude is not None and (c.family, c.seed) == exclude:
                continue
            k = wl_kernel(wl, c.wl)
            t = TfIdf.cosine(qv, self._tfidf.vectors[i])
            hits.append(Hit(c, self.alpha * k + (1 - self.alpha) * t, k, t))
        hits.sort(key=lambda h: (h.case.task_name != task_name, -h.score))

        def pick(outcome: str, k: int) -> list[Hit]:
            out: list[Hit] = []
            seen: set[tuple[object, ...]] = set()
            same = any(h.case.outcome == outcome and h.case.task_name == task_name for h in hits)
            for h in hits:
                if h.case.outcome != outcome or h.case.signature() in seen:
                    continue
                if same and h.case.task_name != task_name:
                    break  # cases of this task exist: do not pad with other tasks' cases
                seen.add(h.case.signature())
                out.append(h)
                if len(out) >= k:
                    break
            return out

        return pick("admitted", k_admitted), pick("rejected", k_rejected)

    def query_gap(
        self, domain: Domain, task: TaskInstance, goal: Iterable[Literal], state: State, **kw: object
    ) -> tuple[list[Hit], list[Hit]]:
        wl = dict(wl_features(role_graph(state, task.args)))
        return self.query(task.name, wl, gap_text(domain, task, goal, state), **kw)  # type: ignore[arg-type]
