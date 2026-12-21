"""Write the paper's result tables from the analysis files, so that no number is copied by hand.

    python scripts/paper_tables.py                        # replaces the rows of the tables in paper.md
    python scripts/paper_tables.py --show --test DIR      # print them instead, e.g. for the development run

A table is found by its label (``!table arms | caption``); the caption stays, the rows are replaced.
A table whose results do not exist yet is left as it is and reported.
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
V33 = ROOT / "runs" / "v33"
PAPER = ROOT / "docs" / "paper" / "paper.md"
Rows = list[list[str]]
SKIP = ("no_target", "no_impact")  # the disruption found nothing to strike

ARMS = [
    ("static", "Static HTN"),
    ("replan", "Full replanning"),
    ("rl_naive", "Policy without validation"),
    ("v3_none", "Symbolic ladder only"),
    ("search", "Library search"),
    ("v3_rl", "Without learned methods"),
    ("v32", "Without the wider remedies"),
    ("v3_nojoint", "Without joint repair"),
    ("v3_noreplan", "Without replanning"),
    ("v3", "**Complete system**"),
    ("oracle", "Exhaustive reference"),
]
SCHEDULERS = [
    ("v3", "CP-SAT"),
    ("s_short", "CP-SAT, an eighth of the limit"),
    ("s_jit", "TOBT-ordered, just in time"),
    ("s_fcfs", "First come, first served"),
    ("s_planner", "Planner's units, at once"),
]
LLM = [
    ("llm_rag", "qwen4-35b-a3b with retrieval"),
    ("llm_plain", "qwen4-35b-a3b without retrieval"),
    ("llm_naive", "qwen4-35b-a3b with retrieval, no validation"),
    ("chathtn", "ChatHTN-style baseline (qwen4-35b-a3b)"),
    ("qwen_rag", "qwen3.8-27b with retrieval"),
    ("qwen_plain", "qwen3.8-27b without retrieval"),
    ("qwen_naive", "qwen3.8-27b with retrieval, no validation"),
    ("qwen_plain_naive", "qwen3.8-27b, neither"),
    ("uniform", "Untrained policy"),
    ("uniform_naive", "Untrained policy, no validation"),
]


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def share(d: dict[str, Any], ci: bool = False) -> str:
    text = f"{d['k']}/{d['n']} ({d['pct']:.0f}%"
    return text + (f"; {d['ci'][0]:.0f}-{d['ci'][1]:.0f})" if ci else ")")


def minutes(x: float | None) -> str:
    return "-" if x is None else f"{x:.1f} min"


def pval(p: float) -> str:
    if p >= 0.001:
        return f"{p:.3f}" if p < 0.995 else "1"
    mantissa, exponent = f"{p:.1e}".split("e")
    sup = str(int(exponent)).translate(str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹"))
    return f"{mantissa} × 10{sup}"


def campaign(test: Path) -> Rows | None:
    res = read(test / "analysis.json")
    if not res:
        return None
    rows = [
        [
            "Arm",
            "Flights out in time (95% CI)",
            "Banks completed (95% CI)",
            "Flyable seeds: flights, banks",
            "Off-block delay",
        ]
    ]
    for a, label in ARMS:
        if a in res["all_seeds"]:
            x, y = res["all_seeds"][a], res["flyable"][a]
            both = f"{y['flights_in_time']['pct']:.0f}%, {y['completed']['pct']:.0f}%"
            rows.append(
                [
                    label,
                    share(x["flights_in_time"], True),
                    share(x["completed"], True),
                    both,
                    minutes(x["offblock_delay_mean_min"]),
                ]
            )
    for a, x in res["undisturbed"].items():
        if a == "v3":
            rows.append(
                [
                    "No disruption (reference)",
                    share(x["flights_in_time"]),
                    share(x["completed"]),
                    "-",
                    minutes(x["offblock_delay_mean_min"]),
                ]
            )
    return rows


def tests(test: Path) -> Rows | None:
    res = read(test / "analysis.json")
    if not res or not res["comparisons"]:
        return None
    names = dict(ARMS) | dict(LLM)
    rows = [
        [
            "Arm compared",
            "Banks only the first / only the second completed",
            "Difference (95% CI)",
            "p",
            "Flights per bank",
            "p",
        ]
    ]
    for key, c in res["comparisons"].items():
        a, b = key.split(" vs ")
        low, high = c["ci_pp"]
        f = c["flights_in_time"]
        difference = f"{c['difference_pp']:+.1f} points ({low:+.1f} to {high:+.1f})"
        only = f"{c['only_a']} / {c['only_b']}"
        flights = f"{f['mean_difference']:+.2f}"
        pair = f"{names.get(a, a).replace('**', '')} / {names.get(b, b)}"
        rows.append([pair, only, difference, pval(c["p_holm"]), flights, pval(c["p_holm_flights"])])
    return rows


def schedulers(test: Path) -> Rows | None:
    res = read(test / "analysis.json")
    if not res or len(res["schedulers"]["arms"]) < 2:
        return None
    rows = [
        [
            "Scheduler",
            "Flights out in time",
            "Banks completed",
            "Within 15 min of target",
            "Mean off-block delay",
            "Scheduling time per bank",
        ]
    ]
    for a, label in SCHEDULERS:
        if a in res["schedulers"]["arms"]:
            x = res["schedulers"]["arms"][a]
            late = x["late_15min_pct"]
            prompt = "-" if late is None else f"{100 - late:.0f}%"
            delay, cpu = minutes(x["offblock_delay_mean_min"]), f"{x['schedule_cpu_s_median']:.1f} s"
            rows.append([label, share(x["flights_in_time"]), share(x["completed"]), prompt, delay, cpu])
    return rows


def policies(test: Path) -> Rows | None:
    data = lines(V33 / "rl" / "eval_gaps.jsonl")
    if not data:
        return None
    names = [("uniform", "Untrained"), ("sft", "SFT"), ("dpo", "SFT + DPO")]
    names += [(f"grpo_t{t}g{g}", f"SFT + GRPO, T = {t}, G = {g}") for g in (8, 16) for t in (1, 2)]
    rows = [["Policy", "First proposal admitted", "Admitted within 8 proposals"]]
    for k, label in names:
        if k in data[0]:
            rows.append([label, *(f"{sum(bool(r[k][m]) for r in data)} of {len(data)}" for m in ("first", "any"))])
    return rows


def small(test: Path) -> Rows | None:
    data = lines(V33 / "transfer" / "episodes.jsonl")
    if not data:
        return None
    arms = [
        ("static", "Static"),
        ("replan", "Full replanning"),
        ("naive", "No validation (unsafe)"),
        ("v3", "Symbolic ladder"),
        ("v3_other", "Ladder + policy from the other domains"),
        ("v3_ref", "Ladder + reference"),
    ]
    arms = [(a, label) for a, label in arms if any(r["arm"] == a for r in data)]
    rows = [["Family", *(label for _, label in arms)]]
    families = sorted({r["family"] for r in data}, key=lambda f: (f[0], int(f[1:])))
    for f in families:
        row = [f]
        for a, _ in arms:
            mine = [r for r in data if (r["family"], r["arm"]) == (f, a) and r["status"] not in SKIP]
            done = sum(r["status"] == "completed" for r in mine)
            unsafe = sum(r["status"] == "unsafe" for r in mine)
            row.append(f"{done}/{len(mine)}" + (f" ({unsafe})" if a == "naive" else ""))
        rows.append(row)
    return rows


def llm(test: Path) -> Rows | None:
    res = read(test / "analysis.json")
    if not res or not res.get("llm"):
        return None
    arms = res["llm"]["arms"]
    rows = [
        [
            "Arm",
            "Banks completed",
            "Symbolic ladder, same banks",
            "Learned policy, same banks",
            "Flights out in time",
            "LLM calls",
            "Invalid repairs executed",
        ]
    ]
    for a, label in LLM:
        if a in arms:
            x = arms[a]
            same = x["same_episodes"]
            rows.append([label, share(x["completed"]), *(share(same[c]["completed"]) for c in ("v3_none", "v3_rl")),
                         share(x["flights_in_time"]), str(x["llm_calls"] or "-"),
                         str(x["executed_but_invalid"])])  # fmt: skip
    return rows if len(rows) > 1 else None


def planners(test: Path) -> Rows | None:
    """Banks planned from scratch: this planner, the own state-space searches and the mature ones."""
    own, ext = read(ROOT / "runs/planners/summary.json"), read(ROOT / "runs/planners/ext/summary.json")
    if not own or "plan" not in own:
        return None
    sizes = (1, 2, 4, 15)

    def cell(d: dict[str, Any] | None) -> str:
        if d is None:
            return "not run"
        took = f" ({d['wall_s_median']:.{1 if d['wall_s_median'] < 10 else 0}f} s)" if d["valid"] else ""
        return f"{d['valid']}/{d['n']}{took}"

    def row(label: str, plan: dict[str, Any], key: str) -> list[str]:
        return [label, *(cell(plan.get(f"{t}/{key}")) for t in sizes)]

    rows = [["Planner", *(f"{t} aircraft" for t in sizes)], row("**HTN planner (this work)**", own["plan"], "htn")]
    for key, label in (
        ("astar/goal_count", "A*, goal count"),
        ("gbfs/goal_count", "GBFS, goal count"),
        ("gbfs/hadd", "GBFS, h_add"),
    ):
        rows.append(row(label, own["plan"], key))
    names = {
        "lama-first": "Fast Downward, LAMA (first plan)",
        "gbfs-ff": "Fast Downward, GBFS with h_FF",
        "astar-lmcut": "Fast Downward, A* with LM-cut (optimal)",
        "panda-gbfs (partial order)": "PANDA, GBFS, our methods",
        "panda-gbfs (total order)": "PANDA, GBFS, methods made totally ordered",
        "panda-astar (partial order)": "PANDA, A*, our methods",
        "panda-astar (total order)": "PANDA, A*, methods made totally ordered",
    }
    plan = (ext or {}).get("plan", {})
    rows += [row(label, plan, k) for k, label in names.items() if any(f"{t}/{k}" in plan for t in sizes)]
    return rows


def lofo(test: Path) -> Rows | None:
    data = lines(V33 / "rl" / "lofo_eval.jsonl")
    if not data:
        return None
    families = sorted({r["family"] for r in data}, key=lambda f: int(f[1:]))
    rows = [["Family", "Gaps", "Seen in training", "Left out", "Bounded search", "Untrained"]]
    for f in [*families, "All"]:
        mine = [r for r in data if f in ("All", r["family"])]

        def both(name: str, mine: list[dict[str, Any]] = mine) -> str:
            return f"{sum(r[name]['any'] for r in mine)} ({sum(r[name]['first'] for r in mine)})"

        found = str(sum(r["search"]["any"] for r in mine))
        rows.append([f, str(len(mine)), both("sft"), both("sft_lofo"), found, both("uniform")])
    return rows


def cost(test: Path) -> Rows | None:
    """Measured costs. Times per plan and per gap come from the runs on an otherwise idle machine;
    CPU time and tokens, which do not depend on the load, come from the campaign."""
    own = read(ROOT / "runs/planners/summary.json")
    v3 = [r for r in lines(test / "v3.jsonl") if r.get("schedule_calls")]
    if not own or "plan" not in own or "repair" not in own or not v3:
        return None

    def mid(xs: list[float], q: float = 0.5) -> float:
        xs = sorted(xs)
        return xs[min(len(xs) - 1, int(q * len(xs)))]

    plan, gap = own["plan"]["15/htn"], own["repair"]
    per = [r["schedule_cpu_s"] / r["schedule_calls"] for r in v3]
    rows = [
        ["Part", "Cost"],
        ["Planning a full bank (HTN planner)", f"median {plan['wall_s_median']:.2f} s"],
        [
            "One CP-SAT schedule, mean over an episode",
            f"median {mid(per):.1f} s of CPU time; 90% below {mid(per, 0.9):.1f} s",
        ],
        ["Schedules per episode", f"median {mid([r['schedule_calls'] for r in v3]):.0f}"],
        ["Bounded search at a gap, with validation", f"median {gap['search']['ms_median'] / 1000:.1f} s"],
        ["RL-1 at a gap, up to 8 proposals with validation", f"median {gap['rl']['ms_median'] / 1000:.1f} s"],
    ]
    for arm, name in (("qwen_rag", "qwen3.8-27b"), ("llm_rag", "qwen4-35b-a3b")):
        asked = [r for r in lines(test / f"{arm}.jsonl") if r.get("llm_calls")]
        if asked:
            calls = sum(r["llm_calls"] for r in asked)
            read_, wrote = (sum(r["llm_tokens"][i] for r in asked) / calls for i in (0, 1))
            wait = sum(r["llm_latency_s"] for r in asked) / calls
            rows.append([f"One call to {name}", f"mean {read_:,.0f} tokens read, {wrote:,.0f} written; {wait:.1f} s"])
    epochs = [e["wall_s"] for e in read(V33 / "rl" / "grpo_t1g8_log.json") or []]
    if epochs:
        rows.append(["One GRPO epoch (1,248 validated repairs)", f"{sum(epochs) / len(epochs) / 60:.0f} minutes"])
    return rows


TABLES: dict[str, Callable[[Path], Rows | None]] = {
    "campaign": campaign,
    "tests": tests,
    "sched": schedulers,
    "rleval": policies,
    "small": small,
    "llm": llm,
    "planners": planners,
    "lofo": lofo,
    "cost": cost,
}


def markdown(rows: Rows) -> str:
    head, *body = rows
    return "\n".join("| " + " | ".join(r) + " |" for r in (head, ["---"] * len(head), *body))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", type=Path, default=V33 / "test")
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()
    text = PAPER.read_text(encoding="utf-8")
    for label, make in TABLES.items():
        rows = make(args.test)
        if rows is None:
            print(f"{label}: no results yet")
            continue
        if args.show:
            print(f"\n{label}\n{markdown(rows)}")
            continue
        found = re.compile(rf"(^!table {label} \| [^\n]*\n)(?:\|[^\n]*\n?)*", re.M)
        if not found.search(text):
            print(f"{label}: not in the paper")
            continue
        text = found.sub(lambda m, rows=rows: m.group(1) + markdown(rows) + "\n", text)
        print(f"{label}: {len(rows) - 1} rows")
    if not args.show:
        PAPER.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
