"""Summarise the LLM runs with and without retrieval (runs/rag_*.jsonl and the live run).

uv run python scripts/summarize_rag_llm.py      # writes runs/rag_llm_summary.json, prints a table
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

RUNS = Path("runs")


def load(path: Path, families: set[str] | None = None) -> list[dict]:
    if not path.exists():
        return []
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    return [r for r in rows if families is None or r["family"] in families]


def arm(label: str, rows: list[dict]) -> dict:
    gaps = reached = first_ok = admitted_llm = 0
    checks: Counter[int] = Counter()
    for r in rows:
        for rep in r.get("repairs", []):
            if rep.get("outcome") != "method_gap":
                continue
            gaps += 1
            if rep.get("proposer_calls"):
                reached += 1
                ok = rep.get("rung") == "proposer" and rep.get("status") == "admitted"
                admitted_llm += ok
                first_ok += ok and rep.get("proposer_calls") == 1
                checks.update(rep.get("proposer_rejections", []))
    return {
        "label": label,
        "episodes": len(rows),
        "completed": sum(r["status"] == "completed" for r in rows),
        "by_family": {
            f: sum(r["status"] == "completed" for r in rows if r["family"] == f)
            for f in sorted({r["family"] for r in rows})
        },
        "calls": sum(r.get("llm_calls", 0) for r in rows),
        "gaps_reaching_llm": reached,
        "admitted_from_llm": admitted_llm,
        "admitted_first_call": first_ok,
        "prompt_tokens": sum(r.get("llm_tokens", [0, 0])[0] for r in rows),
        "completion_tokens": sum(r.get("llm_tokens", [0, 0])[1] for r in rows),
        "format_errors": sum(r.get("llm_format_errors", 0) for r in rows),
        "unavailable": sum(r.get("llm_unavailable", 0) for r in rows),
        "rejections_by_check": dict(sorted(checks.items())),
    }


def main() -> None:
    arms = [
        arm("qwen3.8-27b, T5+T6, no RAG", load(RUNS / "rag_qwen_none.jsonl")),
        arm("qwen3.8-27b, T5+T6, RAG", load(RUNS / "rag_qwen_rag.jsonl")),
        arm("gpt-oss-20b, T6, no RAG", load(RUNS / "llm_trial_T6-T10_20b.jsonl", {"T6"})),
        arm("gpt-oss-20b, T6, RAG", load(RUNS / "rag_20b_T6.jsonl")),
    ]
    arms = [a for a in arms if a["episodes"]]
    (RUNS / "rag_llm_summary.json").write_text(json.dumps({"arms": arms}, indent=1))
    for a in arms:
        print(
            f"{a['label']:32} completed {a['completed']}/{a['episodes']} {a['by_family']}  calls {a['calls']}"
            f"  admitted {a['admitted_from_llm']}/{a['gaps_reaching_llm']} (first call {a['admitted_first_call']})"
            f"  tokens {a['prompt_tokens']}+{a['completion_tokens']}  rejections {a['rejections_by_check']}"
            f"  format {a['format_errors']} unavailable {a['unavailable']}"
        )


if __name__ == "__main__":
    main()
