"""Summarise gate and LLM runs (JSONL from scripts/apron_families.py) as Markdown tables.

uv run python scripts/summarize_runs.py runs/m4_gate.jsonl --kind gate > docs/results/m4_gate.md
uv run python scripts/summarize_runs.py runs/llm_trial.jsonl --kind llm > docs/results/llm_trial.md
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


def load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def order(families: set[str]) -> list[str]:
    return sorted(families, key=lambda f: int(f[1:]))


def stop_kind(r: dict[str, Any]) -> str:
    reason = r.get("reason", "")
    if r["status"] == "error":
        return "error: " + reason.split(":")[0]
    if r["status"] != "stopped":
        return r["status"]
    if "plan cannot be scheduled" in reason:
        return "plan could not be scheduled (unit bookkeeping)"
    if "repair limit" in reason:
        return "repair limit reached"
    if "timing rule" in reason:
        return "timing rule still broken after rescheduling"
    m = re.search(r"stopped safely at (\w+)\((\w+)\)", reason)
    if m:
        who = "target" if r.get("target") == m.group(2) else "another aircraft"
        return f"no admissible repair at {m.group(1)} ({who})"
    if "gap not located" in reason:
        return "gap not located"
    return reason[:60]


def failed_flights(r: dict[str, Any]) -> int:
    return len(r.get("metrics", {}).get("c10_failed", []) or [])


def gate(rows: list[dict[str, Any]]) -> str:
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by[r["family"]].append(r)
    out = [
        "| Family | Episodes | Completed | of which with C10-failed flights | Stopped safely | No target | Error"
        " | Repairs by rung | Proposer calls | Traps hit / bound |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    totals: Counter[str] = Counter()
    for f in order(set(by)):
        rs = by[f]
        st = Counter(r["status"] for r in rs)
        with_failed = sum(1 for r in rs if r["status"] == "completed" and failed_flights(r))
        rungs: Counter[str] = Counter()
        for r in rs:
            for rep in r.get("repairs", []):
                if rep.get("outcome") == "deadline_waived":
                    continue
                key = rep.get("rung") if rep.get("outcome") == "method_gap" else rep.get("outcome")
                rungs[key or "none"] += 1
        traps = [t for r in rs for t in r.get("traps", []) if t.get("bound")]
        hit = sum(t["check"] == t["expected"] for t in traps)
        calls = sum(r.get("proposer_calls", 0) for r in rs)
        rung_text = ", ".join(f"{k} {v}" for k, v in sorted(rungs.items(), key=lambda kv: -kv[1])) or "-"
        out.append(
            f"| {f} | {len(rs)} | {st['completed']} | {with_failed} | {st['stopped']} | {st['no_target']} |"
            f" {st['error']} | {rung_text} | {calls} | {hit} / {len(traps)} |"
        )
        totals.update(st)
        totals["with_failed"] += with_failed
        totals["traps_hit"] += hit
        totals["traps"] += len(traps)
    n = len(rows)
    out.append(
        f"| **All** | {n} | **{totals['completed']}** | {totals['with_failed']} | {totals['stopped']} |"
        f" {totals['no_target']} | {totals['error']} | | | {totals['traps_hit']} / {totals['traps']} |"
    )
    reasons = Counter(stop_kind(r) for r in rows if r["status"] in ("stopped", "error"))
    out += ["", "Why the other episodes ended:", "", "| Reason | Episodes |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in reasons.most_common()]
    walls = [r["wall_s"] for r in rows if "wall_s" in r]
    if walls:
        out += ["", f"Episode wall time: median {statistics.median(walls):.0f} s, max {max(walls):.0f} s."]
    return "\n".join(out)


def llm(rows: list[dict[str, Any]]) -> str:
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by[r["family"]].append(r)
    out = [
        "| Family | Model | Episodes | Completed | Stopped safely | Error | Gaps | Gaps reaching the LLM | LLM calls"
        " | Admitted from the LLM | Rejections at those gaps, by check (LLM and search) |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    tot: Counter[str] = Counter()
    for f in order(set(by)):
        rs = by[f]
        st = Counter(r["status"] for r in rs)
        gaps = reached = admitted = 0
        checks: Counter[int] = Counter()
        for r in rs:
            for rep in r.get("repairs", []):
                if rep.get("outcome") != "method_gap":
                    continue
                gaps += 1
                if rep.get("proposer_calls"):
                    reached += 1
                    admitted += rep.get("rung") == "proposer" and rep.get("status") == "admitted"
                    # proposer rejections are the tail after rung-4 validations; count all for the profile
                    checks.update(rep.get("rejections", []))
        calls = sum(r.get("llm_calls", 0) for r in rs)
        check_text = ", ".join(f"{k}: {v}" for k, v in sorted(checks.items())) or "-"
        # rows written before the model was recorded all used the configured default
        models = sorted({(r.get("llm_model") or "openai/gpt-oss-120b").removeprefix("openai/") for r in rs})
        out.append(
            f"| {f} | {', '.join(models)} | {len(rs)} | {st['completed']} | {st['stopped']} | {st['error']} |"
            f" {gaps} | {reached} | {calls} | {admitted} | {check_text} |"
        )
        tot.update({"n": len(rs), "completed": st["completed"], "gaps": gaps, "reached": reached})
        tot.update({"calls": calls, "admitted": admitted})
    out.append(
        f"| **All** | | {tot['n']} | **{tot['completed']}** | | | {tot['gaps']} | {tot['reached']} | {tot['calls']}"
        f" | {tot['admitted']} | |"
    )
    pt = sum(r.get("llm_tokens", [0, 0])[0] for r in rows)
    ct = sum(r.get("llm_tokens", [0, 0])[1] for r in rows)
    lat = sum(r.get("llm_latency_s", 0.0) for r in rows)
    fmt = sum(r.get("llm_format_errors", 0) for r in rows)
    una = sum(r.get("llm_unavailable", 0) for r in rows)
    out += [
        "",
        f"Tokens: {pt} prompt, {ct} completion; LLM time {lat:.0f} s over {tot['calls']} calls"
        + (f" ({lat / tot['calls']:.1f} s per call)" if tot["calls"] else "")
        + f"; invalid-JSON answers {fmt}; calls the endpoint refused (rate limits) {una}.",
        f"Share of method gaps that reached the LLM: {tot['reached']} of {tot['gaps']}"
        + (f" ({100 * tot['reached'] / tot['gaps']:.0f}%)." if tot["gaps"] else "."),
    ]
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--kind", choices=["gate", "llm"], required=True)
    args = ap.parse_args()
    rows = load(args.path)
    print(gate(rows) if args.kind == "gate" else llm(rows))


if __name__ == "__main__":
    main()
