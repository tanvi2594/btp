"""Fill the numbers of the technical revision that change while runs finish (``@@NAME@@`` in
docs/final_report/report.md): CPU episodes reproduced, passing tests, and the coverage of the
main model's run on all families. Run after ``runs/v33_review/assemble.sh``.

    uv run python scripts/fill_report_numbers.py [--tests N]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs" / "final_report" / "report.md"
FINAL = ROOT / "runs" / "v33_review" / "final"
FACTORIAL = ("llm_rag", "llm_plain", "llm_naive", "llm_plain_naive")
FAMILIES = [f"T{i}" for i in range(1, 11)]


def rows(arm: str) -> list[dict]:
    path = FINAL / f"{arm}.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def leading_seeds(arm: str) -> int:
    """Seeds 20, 21, ... that every family has run, in a row."""
    have = {(r["family"], r["seed"]) for r in rows(arm)}
    n = 0
    while all((f, 20 + n) in have for f in FAMILIES):
        n += 1
    return n


def values(tests: int | None) -> dict[str, str]:
    repro = json.loads((FINAL / "reproduction.json").read_text(encoding="utf-8"))
    same = repro["compared"].get("cpu same", 0)
    if repro["cpu_differences"]:
        raise SystemExit(f"CPU traces differ: {repro['cpu_differences'][:5]}")
    lead = [leading_seeds(a) for a in FACTORIAL]
    lo, hi = min(lead), max(lead)
    seeds = f"20-{19 + lo}" if lo == hi else f"20-{19 + lo} to 20-{19 + hi}"
    rag = rows("llm_rag")
    asked = sum(1 for r in rag if r.get("llm_calls"))
    done = sum(len(rows(a)) for a in (*FACTORIAL, "chathtn"))
    out = {
        "CPU_SAME": f"{same:,}",
        "LLM_SEEDS": seeds,
        "LLM_ASKED": f"{asked} of {len(rag)}",
        "LLM_DONE": f"{done:,}",
        "CHAT_DONE": str(len(rows("chathtn"))),
    }
    if tests is not None:
        out["TESTS"] = str(tests)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tests", type=int, help="passing tests of the full suite")
    args = ap.parse_args()
    text = REPORT.read_text(encoding="utf-8")
    for name, value in values(args.tests).items():
        text = text.replace(f"@@{name}@@", value)
        print(name, value)
    left = sorted(set(re.findall(r"@@([A-Z_]+)@@", text)))
    REPORT.write_text(text, encoding="utf-8", newline="\n")
    if left:
        print("not filled:", left)


if __name__ == "__main__":
    main()
