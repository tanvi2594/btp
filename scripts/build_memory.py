"""Build the repair memory (RAG-2) and the learned methods from recorded training gaps,
and measure the retrievers offline (no LLM calls).

  uv run python scripts/build_memory.py            # runs/v33/cases -> runs/v33/memory

Writes cases.jsonl (memory), learned_methods.pkl and .json (compiler), and
retrieval_eval.json with:
- RAG-1: closure completeness (every admitted repair's actions inside C(t)) and menu recall
  (the admitted repair's actions among the 20 actions the prompt shows, with and without
  reranking);
- RAG-2: hit@k of the memory (the top admitted case has the admitted repair's action
  pattern), leaving the query's own episode out, for alpha = 0 (text), 0.5, 1 (graph);
- RAG-3: hit@4 of the procedure corpus (a clause covering the repair's repair-only actions
  is among the top four).
"""

from __future__ import annotations

import argparse
import json
import pickle
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from apron_families import _setup

from nshtn.llm.prompt import select_actions
from nshtn.llm.rag import RagSettings, Retrieval
from nshtn.paths import domain_config_dir
from nshtn.repair.compiler import compile_gaps
from nshtn.repair.memory import MemoryIndex, build_cases, gap_text, save_cases
from nshtn.repair.recorder import RecordedGap, iter_gaps
from nshtn.repair.validator import GapContext
from nshtn.retrieval.graph import role_graph, wl_features
from nshtn.retrieval.procedures import load_corpus


def pattern(actions: list[Any]) -> tuple[str, ...]:
    return tuple(a.name if hasattr(a, "name") else a[0] for a in actions)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default="runs/v33/cases")
    ap.add_argument("--out", default="runs/v33/memory")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    _, domain = _setup()
    gaps: list[RecordedGap] = list(iter_gaps(sorted(Path(args.cases).glob("*.jsonl"))))
    ladder_gaps = [g for g in gaps if g.candidates]

    cases = build_cases(gaps, domain)
    save_cases(cases, out / "cases.jsonl")
    methods = compile_gaps(domain, ladder_gaps)
    with open(out / "learned_methods.pkl", "wb") as f:
        pickle.dump([m for m, _ in methods], f)
    (out / "learned_methods.json").write_text(
        json.dumps(
            [
                {
                    "id": m.id,
                    "task": m.task,
                    "support": n,
                    "subtasks": [[s.name, *s.args] for s in m.subtasks],
                    "params": [list(p) for p in m.params],
                    "pre": [str(p) for p in m.pre],
                }
                for m, n in methods
            ],
            indent=1,
        )
    )

    # ---- evaluation -------------------------------------------------------------------
    corpus = load_corpus(domain_config_dir("apron") / "v0" / "procedures.yaml", domain)
    rerank = Retrieval(RagSettings(rerank=True), domain)
    plain = Retrieval(RagSettings(rerank=False), domain)
    indexes = {a: MemoryIndex(cases, alpha=a) for a in (0.0, 0.5, 1.0)}
    per: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for g in ladder_gaps:
        admitted = [v for v in g.admitted if v.source not in ("trap", "planner", "learned")]
        if not admitted:
            continue
        acts = admitted[0].actions or []
        names = {a.name for a in acts}
        fam = g.family
        per[fam]["closure_complete"].append(float(names <= g.candidates))
        ctx = GapContext(
            domain=domain,
            task=g.task,
            state=g.state,
            candidates=g.candidates,
            goal=g.goal,
            k_max=g.k_max,
            extra={"focus": g.focus},
        )
        ranked = select_actions(ctx, 10_000)
        menu_plain = set(plain.rerank(ctx, ranked, 20))
        menu_rag = set(rerank.rerank(ctx, ranked, 20))
        per[fam]["menu_recall_plain"].append(len(names & menu_plain) / len(names))
        per[fam]["menu_recall_rerank"].append(len(names & menu_rag) / len(names))
        wl = dict(wl_features(role_graph(g.state, g.task.args)))
        text = gap_text(domain, g.task, g.goal, g.state)
        for a, idx in indexes.items():
            hits, _ = idx.query(g.task.name, wl, text, k_admitted=2, k_rejected=0, exclude=(g.family, g.seed))
            pats = [pattern(h.case.actions) for h in hits]
            per[fam][f"memory_hit1_a{a}"].append(float(bool(pats) and pats[0] == pattern(acts)))
            per[fam][f"memory_hit2_a{a}"].append(float(pattern(acts) in pats))
        repair_only = {n for n in names if getattr(domain.actions[n], "repair_only", False)} or names
        for key, near in (("procedure_hit4_text_only", []), ("procedure_hit4", ranked)):
            top = corpus.search(text, k=4, actions=near)
            per[fam][key].append(float(any(repair_only & set(c.applies_to) for c in top)))

    summary: dict[str, Any] = {
        "gaps_recorded": len(gaps),
        "ladder_gaps": len(ladder_gaps),
        "cases": len(cases),
        "admitted_cases": sum(c.outcome == "admitted" for c in cases),
        "rejected_cases": sum(c.outcome == "rejected" for c in cases),
        "learned_methods": len(methods),
        "learned_by_task": {m.task: n for m, n in methods},
        "families": {
            f: {k: round(sum(v) / len(v), 3) for k, v in d.items()} | {"gaps": len(d["closure_complete"])}
            for f, d in sorted(per.items(), key=lambda kv: int(kv[0][1:]))
        },
    }
    allv: dict[str, list[float]] = defaultdict(list)
    for d in per.values():
        for k, v in d.items():
            allv[k] += v
    summary["all"] = {k: round(sum(v) / len(v), 3) for k, v in allv.items()} | {"gaps": len(allv["closure_complete"])}
    (out / "retrieval_eval.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary["all"], indent=1))
    print(f"{len(cases)} cases, {len(methods)} learned methods")


if __name__ == "__main__":
    main()
