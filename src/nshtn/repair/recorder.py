"""Recording of every validation during an episode: the raw material of the repair
memory (RAG-2), the compiler (learned methods) and RL-1 training.

Each gap context is written once (the predicted state, the task, its goal, the
candidate schemas and the focus objects), then one line per verdict on that context:
the proposal, where it came from (planner, search, proposer, trap) and the outcome
(admitted, or the first failed check). Files are JSON lines, one per episode.
"""

from __future__ import annotations

import hashlib
import json
import weakref
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nshtn.core.actions import GroundAction
from nshtn.core.state import Literal, State
from nshtn.core.tasks import TaskInstance
from nshtn.repair.proposal import Proposal, Verdict
from nshtn.repair.validator import GapContext


def state_to_json(state: State) -> dict[str, Any]:
    return {
        "objects": dict(state.objects),
        "facts": sorted(list(a) for a in state.facts),
        "fluents": sorted(([*k], v) for k, v in state.fluents.items()),
        "time": state.time,
        "ledger": sorted(list(e) for e in state.ledger),
    }


def state_from_json(data: Mapping[str, Any]) -> State:
    return State.build(
        objects=data["objects"],
        facts=[tuple(a) for a in data["facts"]],
        fluents={tuple(k): v for k, v in data["fluents"]},
        time=data["time"],
        ledger=[tuple(e) for e in data.get("ledger", [])],
    )


def _gap_key(ctx: GapContext) -> str:
    text = json.dumps([ctx.task.id, ctx.state.digest(), sorted(ctx.candidates)])
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


class CaseRecorder:
    """Validator observer that appends gap contexts and verdicts to a JSONL file."""

    def __init__(self, path: Path, meta: Mapping[str, Any]) -> None:
        self.path = path
        self.meta = dict(meta)
        self._keys: dict[int, tuple[weakref.ref[GapContext], str]] = {}  # id(ctx) -> (weak ref, key)
        self.verdicts = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")

    def _write(self, record: Mapping[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")

    def key(self, ctx: GapContext) -> str:
        known = self._keys.get(id(ctx))
        if known is not None and known[0]() is ctx:
            return known[1]
        key = _gap_key(ctx)
        # a weak reference: holding the context would keep the whole paused engine alive
        self._keys[id(ctx)] = (weakref.ref(ctx), key)
        focus = ctx.extra.get("focus") or {}
        self._write(
            {
                "type": "gap",
                **self.meta,
                "gap": key,
                "task": [ctx.task.name, *ctx.task.args],
                "task_id": ctx.task.id,
                "goal": [[list(g.atom), g.positive] for g in sorted(ctx.task_goal())],
                "candidates": sorted(ctx.candidates),
                "k_max": ctx.k_max,
                "parents": [t.id for t in ctx.parent_chain],
                "focus": {t: sorted(objs) for t, objs in focus.items()},
                "state": state_to_json(ctx.state),
            }
        )
        return key

    def observe(
        self, raw: str | dict[str, Any] | Proposal, ctx: GapContext, verdict: Verdict, source: str | None = None
    ) -> None:
        key = self.key(ctx)
        proposal = verdict.proposal
        rejection = verdict.rejection
        self.verdicts += 1
        self._write(
            {
                "type": "verdict",
                **self.meta,
                "gap": key,
                "source": source
                or (proposal.source if proposal and proposal.source else "unparsed" if not proposal else "unknown"),
                "actions": [[a.name, *a.args] for a in proposal.actions] if proposal else None,
                "raw": None if proposal else (raw if isinstance(raw, str) else json.dumps(raw))[:2000],
                "admitted": verdict.admitted,
                "check": rejection.check_id if rejection else None,
                "rule": rejection.rule_id if rejection else None,
                "message": rejection.message[:300] if rejection else "",
                "offending": rejection.offending_action if rejection else None,
            }
        )


@dataclass
class RecordedVerdict:
    source: str
    actions: list[GroundAction] | None
    admitted: bool
    check: int | None
    rule: str | None
    message: str


@dataclass
class RecordedGap:
    """A gap as recorded: enough to rebuild a static GapContext (checks 1 to 7)."""

    key: str
    family: str
    seed: int
    task: TaskInstance
    goal: frozenset[Literal]
    candidates: frozenset[str]
    k_max: int
    parents: list[str]
    focus: dict[str, frozenset[str]]
    state: State
    verdicts: list[RecordedVerdict] = field(default_factory=list)

    @property
    def admitted(self) -> list[RecordedVerdict]:
        return [v for v in self.verdicts if v.admitted and v.actions]

    @property
    def rejected(self) -> list[RecordedVerdict]:
        return [v for v in self.verdicts if not v.admitted and v.actions]


def iter_gaps(paths: list[Path]) -> Iterator[RecordedGap]:
    """Recorded gaps with their verdicts, file by file (verdicts follow their gap)."""
    for path in sorted(paths):
        gaps: dict[str, RecordedGap] = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:  # a file still being written ends mid-line
                continue
            if r["type"] == "gap":
                name, *args = r["task"]
                gaps[r["gap"]] = RecordedGap(
                    key=r["gap"],
                    family=r.get("family", ""),
                    seed=int(r.get("seed", -1)),
                    task=TaskInstance(r.get("task_id") or TaskInstance.of(name, *args).id, name, tuple(args)),
                    goal=frozenset(Literal(tuple(a), bool(p)) for a, p in r["goal"]),
                    candidates=frozenset(r["candidates"]),
                    k_max=int(r["k_max"]),
                    parents=list(r["parents"]),
                    focus={t: frozenset(o) for t, o in r["focus"].items()},
                    state=state_from_json(r["state"]),
                )
            elif r["gap"] in gaps:
                acts = r["actions"]
                gaps[r["gap"]].verdicts.append(
                    RecordedVerdict(
                        source=r["source"],
                        actions=[GroundAction(a[0], tuple(a[1:])) for a in acts] if acts else None,
                        admitted=bool(r["admitted"]),
                        check=r["check"],
                        rule=r["rule"],
                        message=r["message"],
                    )
                )
        yield from gaps.values()
