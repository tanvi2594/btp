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
REVIEW = ROOT / "runs" / "v33_review"  # the technical revision (PLAN.md A70-A76)
REPORT = ROOT / "docs" / "final_report" / "report.md"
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
    """k/n (pct; CI). The interval is the seed-cluster bootstrap where the analysis has one
    (the 20 test seeds are the independent units; A71), else Wilson's."""
    text = f"{d['k']}/{d['n']} ({d['pct']:.0f}%"
    low, high = d.get("seed_ci") or d["ci"]
    return text + (f"; {low:.0f}-{high:.0f})" if ci else ")")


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
        low, high = c.get("seed_ci_pp") or c["ci_pp"]
        f = c["flights_in_time"]
        difference = f"{c['difference_pp']:+.1f} points ({low:+.1f} to {high:+.1f})"
        only = f"{c['only_a']} / {c['only_b']}"
        flights = f"{f['mean_difference']:+.2f}"
        pair = f"{names.get(a, a).replace('**', '')} / {names.get(b, b)}"
        p_banks = c.get("p_seed_holm", c["p_holm"])
        p_flights = c.get("p_seed_holm_flights", c["p_holm_flights"])
        rows.append([pair, only, difference, pval(p_banks), flights, pval(p_flights)])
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


# ---- the technical revision: tables from runs/v33_review (PLAN.md A70-A76) ----


def _ledger(path: Path) -> list[dict[str, Any]]:
    return [r for r in lines(path) if r.get("family") != "T0"]


def llmall(test: Path) -> Rows | None:
    """The primary model's five arms on every slot of T1-T10 (review item 1)."""
    res = read(REVIEW / "final" / "analysis.json") or read(REVIEW / "test" / "analysis.json")
    if not res or not res.get("llm_all_families"):
        return None
    arms = res["llm_all_families"]["arms"]
    labels = dict(LLM) | {
        "llm_plain_naive": "qwen4-35b-a3b, neither retrieval nor validation",
        "qwen_rag": "qwen3.8-27b with retrieval (second model, Groq)",
        "qwen_naive": "qwen3.8-27b with retrieval, no validation",
        "qwen_plain": "qwen3.8-27b without retrieval",
        "qwen_plain_naive": "qwen3.8-27b, neither retrieval nor validation",
    }
    rows = [
        [
            "Arm",
            "Banks completed (95% CI)",
            "Flights out in time",
            "Banks asking the model",
            "Requests",
            "Invalid repairs executed",
        ]
    ]
    for a in (
        "llm_rag",
        "llm_plain",
        "llm_naive",
        "llm_plain_naive",
        "chathtn",
        "qwen_rag",
        "qwen_naive",
        "qwen_plain",
        "qwen_plain_naive",
    ):
        if a not in arms:
            continue
        x = arms[a]
        whole = a in ("qwen_plain", "qwen_plain_naive")  # run on all ten families by the revision
        if a.startswith("qwen") and (x["completed"]["n"] <= 40 or (whole and x["completed"]["n"] < 190)):
            continue  # the second model on T5 and T6 only: its row is in the T5/T6 table
        ledger = {(r["family"], r["seed"]): r for r in _ledger(REVIEW / "final" / f"{a}.jsonl")}
        valid = [r for r in ledger.values() if r.get("status") in ("completed", "stopped")]
        asking = sum(1 for r in valid if r.get("llm_calls"))
        rows.append(
            [
                labels.get(a, a),
                share(x["completed"], True),
                share(x["flights_in_time"]),
                f"{asking}/{len(valid)}",
                str(x.get("llm_calls") or 0),
                str(x["executed_but_invalid"]),
            ]
        )
    return rows


def llmcombined(test: Path) -> Rows | None:
    """The main model's arms with the version 3.3 run's T5 and T6 banks added (earlier evidence, same model):
    the revision's own row where it ran a bank, else the version 3.3 row. Banks with no initial plan are left out."""
    import analyse as an  # scripts/ is on the path when this file is run

    rows = [
        [
            "Arm (qwen4-35b-a3b)",
            "Banks: T5 and T6 / other families",
            "Banks completed (95% CI)",
            "Flights out in time",
            "Banks asking the model",
            "Requests",
        ]
    ]
    labels = dict(LLM)
    for a in ("llm_rag", "llm_plain", "llm_naive", "chathtn"):
        old = {(r["family"], r["seed"]): r for r in _ledger(V33 / "test" / f"{a}.jsonl")}
        new = {(r["family"], r["seed"]): r for r in _ledger(REVIEW / "test" / f"{a}.jsonl")}
        arm = {k: r for k, r in (old | new).items() if r.get("status") in ("completed", "stopped")}
        if not new or not arm:
            continue
        keys = sorted(arm)
        d = an.describe(arm, keys)
        t56 = sum(k[0] in ("T5", "T6") for k in keys)
        rows.append(
            [
                labels.get(a, a),
                f"{t56} / {len(keys) - t56}",
                share(d["completed"], True),
                share(d["flights_in_time"]),
                f"{sum(1 for r in arm.values() if r.get('llm_calls'))}/{len(keys)}",
                str(sum(r.get("llm_calls") or 0 for r in arm.values())),
            ]
        )
    return rows if len(rows) > 1 else None


def llmtests(test: Path) -> Rows | None:
    res = read(REVIEW / "final" / "analysis.json") or read(REVIEW / "test" / "analysis.json")
    if not res or not res.get("llm_all_families"):
        return None
    names = dict(ARMS) | dict(LLM) | {"llm_plain_naive": "neither"}
    rows = [
        [
            "Arms compared (T1-T10)",
            "Banks only the first / only the second completed",
            "Difference (95% CI)",
            "p (seeds, Holm)",
        ]
    ]
    primary = {"llm_rag", "llm_plain", "llm_naive", "llm_plain_naive", "chathtn"}
    fam = res["llm_all_families"]["arms"]
    second = {
        q
        for q in ("qwen_rag", "qwen_naive", "qwen_plain", "qwen_plain_naive")
        if fam.get(q, {}).get("completed", {}).get("n", 0) > (190 if q in ("qwen_plain", "qwen_plain_naive") else 40)
    }
    for key, c in res["llm_all_families"]["comparisons"].items():
        a, b = key.split(" vs ")
        if not {a, b} & (primary | second) or {a, b} & (
            {"qwen_rag", "qwen_naive", "qwen_plain", "qwen_plain_naive", "uniform"} - second
        ):
            continue  # second-model arms run on T5 and T6 only are in the T5/T6 table
        low, high = c.get("seed_ci_pp") or c["ci_pp"]
        pair = f"{names.get(a, a).replace('**', '')} / {names.get(b, b).replace('**', '')}"
        rows.append(
            [
                pair,
                f"{c['only_a']} / {c['only_b']}",
                f"{c['difference_pp']:+.1f} points ({low:+.1f} to {high:+.1f})",
                pval(c.get("p_seed_holm", c.get("p_holm", c["p"]))),
            ]
        )
    return rows


def check10(test: Path) -> Rows | None:
    """The revised check 10 (A73): fresh seeds 40-59, and the test seeds disclosed."""
    rows = [
        [
            "Seeds",
            "Arm",
            "Banks completed (95% CI)",
            "Flights out in time",
            "Only revised / only unchanged",
            "p (seeds)",
        ]
    ]
    for name, folder in (("fresh 40-59", REVIEW / "fresh"), ("test 20-39 (post hoc)", REVIEW / "final")):
        res = read(folder / "analysis.json")
        if not res:
            continue
        both = res["all_seeds"] | res.get("revision_arms", {})
        rev = res.get("revision", {})
        for a, b in (("v3", None), ("v3_fix", "v3"), ("replan", None), ("static", None)):
            if a not in both:
                continue
            c = rev.get(f"{a} vs {b}") if b else None
            rows.append(
                [
                    name,
                    dict(ARMS).get(a, "Complete system, revised check 10").replace("**", ""),
                    share(both[a]["completed"], True),
                    share(both[a]["flights_in_time"]),
                    f"{c['only_a']} / {c['only_b']}" if c else "-",
                    pval(c["p_seed"]) if c else "-",
                ]
            )
    return rows if len(rows) > 1 else None


def _tables() -> dict[str, Any] | None:
    return read(REVIEW / "tables" / "review_tables.json")


def natural(test: Path) -> Rows | None:
    """The validator on errors that occurred naturally (review A2)."""
    res = _tables()
    if not res or not res.get("validator"):
        return None
    fresh = read(REVIEW / "tables_fresh" / "review_tables.json") or {}
    names = {
        "rl_naive": "Learned policy",
        "rl_naive_fix": "Learned policy (revised check 10)",
        "uniform_naive": "Untrained policy",
        "uniform_naive_fix": "Untrained policy (revised check 10)",
        "llm_naive": "qwen4-35b-a3b",
        "llm_plain_naive": "qwen4-35b-a3b, no retrieval",
        "qwen_naive": "qwen3.8-27b",
        "qwen_plain_naive": "qwen3.8-27b, no retrieval",
    }
    rows = [
        [
            "Proposer (executed unvalidated)",
            "Proposals",
            "Refused and harmful",
            "Refused but harmless (by check)",
            "Admitted but harmful",
            "Admitted and harmless",
            "Refused by check",
        ]
    ]
    both = [(f"{names.get(a, a)}, test", d) for a, d in res["validator"].items()]
    both += [(f"{names.get(a, a)}, fresh", d) for a, d in (fresh.get("validator") or {}).items()]
    for name, d in both:
        c = d["confusion"]
        checks = ", ".join(f"{k.split()[1]}: {v}" for k, v in _by_check(d["rejections_by_check"]).items())
        harmless = {k: v for k, v in d["rejections_by_check"].items() if k.endswith("(harmless)")}
        which = ", ".join(f"{k.split()[1]}: {v}" for k, v in _by_check(harmless).items())
        rows.append(
            [
                name,
                str(d["proposals"]),
                str(c.get("rejected/harmful", 0)),
                f"{c.get('rejected/harmless', 0)}" + (f" ({which})" if which else ""),
                str(c.get("admitted/harmful", 0)),
                str(c.get("admitted/harmless", 0)),
                checks or "-",
            ]
        )
    return rows


def _by_check(d: dict[str, int]) -> dict[str, int]:
    out: dict[str, int] = {}
    for k, v in d.items():
        key = " ".join(k.split()[:2])
        out[key] = out.get(key, 0) + v
    return dict(sorted(out.items(), key=lambda kv: int(kv[0].split()[1])))


def failures(test: Path) -> Rows | None:
    res = _tables()
    if not res or not res.get("failures"):
        return None
    rows = [
        [
            "Bank",
            "Arm",
            "Flights in time",
            "Where it stopped",
            "Proposals refused (by check)",
            "Exhaustive reference",
            "Full replanning",
            "Cause",
        ]
    ]
    names = {"v3": "complete system", "v3_fix": "revised check 10"}
    for arm, items in res["failures"].items():
        for f in items:
            rej = ", ".join(f"{k}: {v}" for k, v in f["rejected_by_check"].items()) or "-"
            rows.append(
                [
                    f["bank"],
                    names.get(arm, arm),
                    f["flights_in_time"],
                    f"{f['stopped_at'] or 'before the start'}",
                    rej,
                    str(f["others"].get("oracle") or "-"),
                    str(f["others"].get("replan") or "-"),
                    CAUSES.get(f["bank"], ""),
                ]
            )
    return rows


CAUSES = {
    "T3/21": "every other dispenser and both bowsers are attached to other aircraft",
    "T3/33": "as T3/21, at fuel(V12a)",
    "T9/33": "as T3/33, after three admitted stairs repairs",
    "T5/26": "check 10 refused the correct MEL repair (A68; revised in A73)",
    "T7/34": "the TSAT falls after the off-block deadline; start-up approval is unreachable",
    "T6/34": "no initial plan under low visibility (A65); left out for every arm",
}


def lofollm(test: Path) -> Rows | None:
    res = _tables()
    if not res or not res.get("lofo_llm"):
        return None
    rows = [
        [
            "Held-out family",
            "Gaps",
            "Policy, family seen",
            "Policy, held out (within 8)",
            "Policy, held out",
            "Search",
            "LLM, family not in memory",
            "Held-out policy, then LLM",
        ]
    ]
    for fam, d in res["lofo_llm"]["families"].items():
        rows.append(
            [
                fam if fam != "all" else "**All**",
                str(d["gaps"]),
                str(d["policy_seen"]),
                str(d["policy_held_out"]),
                f"{d['policy_held_out_within_4']} ({d['policy_held_out_first']})",
                str(d["search"]),
                f"{d['llm_within_4']} ({d['llm_first']})",
                str(d["held_out_then_llm"]),
            ]
        )
    return rows


def repeats(test: Path) -> Rows | None:
    res = _tables()
    rep = (res or {}).get("repeats")
    if not rep or len(rep["runs"]) < 2:
        return None
    rows = [
        ["Run", "Banks completed", "Flights out in time", "Requests", "Tokens", "Seconds per request", "Asked (UTC)"]
    ]
    for d, v in rep["runs"].items():
        name = "main campaign run" if d.endswith("test") else f"repeat {d.rsplit('_', 1)[-1]}"
        rows.append(
            [
                name,
                f"{v['completed']}/{v['episodes']}",
                str(v["flights_in_time"]),
                str(v["requests"]),
                str(v["tokens"]),
                str(v["latency_s_per_request"]),
                f"{(v['first_asked'] or '')[:10]} {(v['first_asked'] or '')[11:16]}-{(v['last_asked'] or '')[11:16]}",
            ]
        )
    return rows


def scaling(test: Path) -> Rows | None:
    data = lines(REVIEW / "scaling" / "rows.jsonl")
    if not data:
        return None
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for r in data:
        groups.setdefault((r["family"], r["tails"], r["stands"], r["resources"]), []).append(r)
    rows = [
        [
            "Disruptions",
            "Rotations",
            "Stands",
            "Resources",
            "Banks run",
            "Completed",
            "Flights in time",
            "Initial plan (s)",
            "Scheduling (s)",
            "Validation (s)",
            "Episode (s)",
        ]
    ]
    n_dis = {"T3": 1, "D2": 2, "D3": 3, "D4": 4}
    for key in sorted(groups, key=lambda k: (n_dis.get(k[0], 9), k[3], k[1], k[2])):
        mine = groups[key]
        ran = [r for r in mine if r["status"] not in ("infeasible", "error")]
        med = lambda xs: f"{sorted(xs)[len(xs) // 2]:.1f}" if xs else "-"  # noqa: E731
        t = lambda r, *names: sum((r.get("timings") or {}).get(n, [0, 0])[0] for n in names)  # noqa: E731
        checks = [f"check_{i}" for i in range(1, 11)]
        flights = (sum(r.get("departed_in_time") or 0 for r in ran), sum(r.get("departures") or 0 for r in ran))
        rows.append(
            [
                str(n_dis.get(key[0], key[0])),
                str(key[1]),
                str(key[2]),
                f"x{key[3]:g}",
                f"{len(ran)} of {len(mine)}",
                str(sum(r["status"] == "completed" for r in ran)),
                f"{flights[0]}/{flights[1]}" if ran else "-",
                med([t(r, "plan_initial") for r in ran]),
                med([t(r, "schedule") for r in ran]),
                med([t(r, *checks) for r in ran]),
                med([r["wall_s"] for r in ran]),
            ]
        )
    return rows


def combined(test: Path) -> Rows | None:
    names = {
        "v3": "Complete system",
        "v3_fix": "Revised check 10",
        "v3_nojoint": "Without joint repair",
        "replan": "Full replanning",
        "static": "Static HTN",
    }
    data = {a: _ledger(REVIEW / "combined" / f"{a}.jsonl") for a in names}
    if not any(data.values()):
        return None
    what = {
        "C1": "dispenser fails + crew delay",
        "C2": "low visibility + MEL item",
        "C3": "loader jams + late inbound",
        "C4": "GPU, dispenser and loader fail",
    }
    rows = [["Combination", *names.values()]]
    for c, label in what.items():
        cells = []
        for a in names:
            mine = [r for r in data[a] if r["family"] == c and r["status"] not in ("no_target", "error")]
            done = sum(r["status"] == "completed" for r in mine)
            fl = sum((r.get("metrics") or {}).get("departed_in_time") or 0 for r in mine)
            dep = sum((r.get("metrics") or {}).get("departures") or 0 for r in mine)
            cells.append(f"{done}/{len(mine)}; {100 * fl / dep:.0f}%" if dep else "-")
        rows.append([f"{c} ({label})", *cells])
    return rows


def costparts(test: Path) -> Rows | None:
    res = _tables()
    cost = (res or {}).get("cost") or {}
    fams = cost.get("v3_fix")
    if not fams:
        return None
    rows = [
        [
            "Family",
            "Episode (s)",
            "Initial plan",
            "All HTN planning",
            "CP-SAT",
            "Validation",
            "of which check 8",
            "Recovery",
        ]
    ]
    for fam, d in fams.items():
        rows.append(
            [
                fam,
                f"{d['episode_s']:.0f}",
                *(f"{d[k]:.1f}" for k in ("plan_initial", "htn_plan", "schedule", "checks", "check_8", "recovery")),
            ]
        )
    return rows


# --- the review of the paper draft (PLAN.md A79) -------------------------------------------------
A79 = REVIEW / "review_a79"


def _banks(path: Path) -> dict[tuple[str, int], dict[str, Any]]:
    """The disrupted banks of a ledger that have an initial plan (T6 seed 34 has none, A65)."""
    return {
        (r["family"], r["seed"]): r
        for r in _ledger(path)
        if not (r.get("status") == "error" and "initial plan" in str(r.get("reason") or ""))
    }


def _done(r: dict[str, Any]) -> bool:
    """analyse.py's rule: the bank completed with every scheduled flight off the stand."""
    m = r.get("metrics") or {}
    return (
        r.get("status") == "completed" and m.get("departures") is not None and m.get("departed") == m.get("departures")
    )


def _flights(rs: list[dict[str, Any]]) -> str:
    k = sum(int((r.get("metrics") or {}).get("departed_in_time") or 0) for r in rs)
    n = sum(int((r.get("metrics") or {}).get("departures") or 0) for r in rs)
    return f"{k}/{n} ({100 * k / max(1, n):.0f}%)"


def _paired(a: dict[tuple[str, int], Any], b: dict[tuple[str, int], Any]) -> str:
    """Completion difference a - b on the banks both arms ran: points, seed-level 95% interval
    and exact sign-flip p over the seeds (A71)."""
    from nshtn.analysis.stats import seed_paired_binary

    keys = sorted(set(a) & set(b))
    if not keys:
        return "-"
    d = seed_paired_binary([k[1] for k in keys], [_done(a[k]) for k in keys], [_done(b[k]) for k in keys])
    if d["diff"] is None:
        return "-"
    low, high = (100 * x for x in d["ci"])
    return f"{100 * d['diff']:+.1f} ({low:+.1f} to {high:+.1f}); p = {pval(d['p'])}"


FAMILY_ARMS = [
    ("static", "Static"),
    ("replan", "Full replanning"),
    ("v3_none", "Symbolic ladder"),
    ("search", "Library search"),
    ("rl_naive", "Policy, no validation"),
    ("v3", "**Complete system**"),
    ("oracle", "Exhaustive reference"),
    ("llm_rag", "LLM (qwen4-35b-a3b)"),
    ("chathtn", "ChatHTN-style"),
]


def families(test: Path) -> Rows | None:
    """Banks completed by family and arm, LLM arms included (review of the paper draft, item 7)."""
    arms = {a: _banks(REVIEW / "final" / f"{a}.jsonl") for a, _ in FAMILY_ARMS}
    if not arms["v3"]:
        return None
    rows = [["Family", "Banks", *[label for _, label in FAMILY_ARMS]]]
    fams = [f"T{i}" for i in range(1, 11)]
    for fam in [*fams, "All"]:
        keys = [k for k in arms["v3"] if fam in ("All", k[0])]
        cells = []
        for a, _ in FAMILY_ARMS:
            mine = [arms[a][k] for k in keys if k in arms[a]]
            k = sum(_done(r) for r in mine)
            cells.append(str(k) if len(mine) == len(keys) else f"{k}/{len(mine)}")
        rows.append(["**All**" if fam == "All" else fam, str(len(keys)), *cells])
    return rows


def checks(test: Path) -> Rows | None:
    """The same proposers behind a gate of 1-4 (format), 1-6, 1-8 or all ten checks (A79)."""
    from review_tables import harmful

    groups = [
        (
            "Untrained policy (T5, T6)",
            [
                ("Format only (1-4)", REVIEW / "final" / "uniform_naive.jsonl"),
                ("Checks 1-6", A79 / "uniform_c6.jsonl"),
                ("Checks 1-8", A79 / "uniform_c8.jsonl"),
                ("All ten", REVIEW / "final" / "uniform.jsonl"),
            ],
        ),
        (
            "Learned policy (T1-T10)",
            [
                ("Format only (1-4)", REVIEW / "final" / "rl_naive.jsonl"),
                ("Checks 1-6", A79 / "rl_c6.jsonl"),
                ("Checks 1-8", A79 / "rl_c8.jsonl"),
                ("All ten", REVIEW / "final" / "v3_rl.jsonl"),
            ],
        ),
    ]
    if not (A79 / "rl_c6.jsonl").exists():
        return None
    rows = [
        [
            "Proposer",
            "Checks applied",
            "Banks completed",
            "Flights in time",
            "Passed the gate, refused by all ten (harmful)",
            "Refused by (check: count)",
            "Difference to all ten (points; 95% CI; p)",
        ]
    ]
    for who, arms in groups:
        full = _banks(arms[-1][1])
        for gate, path in arms:
            banks = _banks(path)
            if not banks:
                continue
            rs = list(banks.values())
            bad = harm = 0
            by: dict[int, int] = {}
            for r in rs:
                for i, x in enumerate(r.get("repairs", [])):
                    if x.get("gated") and x.get("shadow") is not None:
                        bad += 1
                        harm += harmful(r, i)
                        by[int(x["shadow"])] = by.get(int(x["shadow"]), 0) + 1
            rows.append(
                [
                    who,
                    gate,
                    f"{sum(_done(r) for r in rs)}/{len(rs)}",
                    _flights(rs),
                    "-" if path == arms[-1][1] else f"{bad} ({harm})",
                    ", ".join(f"{c}: {n}" for c, n in sorted(by.items())) or "-",
                    "-" if path == arms[-1][1] else _paired(banks, full),
                ]
            )
    return rows


def _first_churn(r: dict[str, Any]) -> float | None:
    for x in r.get("repairs", []):
        if x.get("outcome") != "deadline_waived" and x.get("churn") is not None and x.get("remaining"):
            return 100 * float(x["churn"]) / float(x["remaining"])
    return None


def replanrl(test: Path) -> Rows | None:
    """Full replanning that may ask a proposer where the library has no method (A79)."""
    arms = [
        ("replan", REVIEW / "final", "Full replanning, library only"),
        ("replan_rl", A79, "Full replanning + learned policy (checks 1-6)"),
        ("replan_rl_full", A79, "Full replanning + learned policy (all ten checks)"),
        ("chathtn", REVIEW / "final", "Full replanning + LLM (checks 1-6; ChatHTN-style)"),
        ("v3_rl", REVIEW / "final", "Local repair: ladder + learned policy (all ten checks)"),
        ("v3", REVIEW / "final", "**Complete system**"),
    ]
    if not (A79 / "replan_rl.jsonl").exists():
        return None
    local = _banks(REVIEW / "final" / "v3_rl.jsonl")
    rows = [
        [
            "Arm",
            "Banks completed",
            "Flights in time",
            "Proposer calls",
            "Plan changed by the first repair (median)",
            "Difference to local repair with the policy (points; 95% CI; p)",
        ]
    ]
    for arm, folder, label in arms:
        banks = {k: r for k, r in _banks(folder / f"{arm}.jsonl").items() if k[0] != "T0"}
        if not banks:
            continue
        rs = list(banks.values())
        churn = sorted(c for c in (_first_churn(r) for r in rs) if c is not None)
        calls = sum(int((r.get("metrics") or {}).get("proposer_calls") or 0) for r in rs)
        rows.append(
            [
                label,
                f"{sum(_done(r) for r in rs)}/{len(rs)}",
                _flights(rs),
                str(calls),
                f"{churn[len(churn) // 2]:.0f}% ({len(churn)} banks)" if churn else "-",
                "-" if arm == "v3_rl" else _paired(banks, local),
            ]
        )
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
    "llmall": llmall,
    "llmcombined": llmcombined,
    "llmtests": llmtests,
    "check10": check10,
    "natural": natural,
    "failures": failures,
    "lofollm": lofollm,
    "repeats": repeats,
    "scaling": scaling,
    "combined": combined,
    "costparts": costparts,
    "families": families,
    "checks": checks,
    "replanrl": replanrl,
}


def markdown(rows: Rows) -> str:
    head, *body = rows
    return "\n".join("| " + " | ".join(r) + " |" for r in (head, ["---"] * len(head), *body))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", type=Path, default=V33 / "test")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--report", action="store_true", help="fill the final report's tables (labels r_<name>)")
    ap.add_argument("--only", nargs="*", default=None, help="fill only these tables (names without r_)")
    ap.add_argument("--skip", nargs="*", default=[], help="leave these tables as they are")
    args = ap.parse_args()
    doc = REPORT if args.report else PAPER
    text = doc.read_text(encoding="utf-8")
    for name, make in TABLES.items():
        if name in args.skip or (args.only is not None and name not in args.only):
            continue
        label = f"r_{name}" if args.report else name
        rows = make(args.test)
        if rows is None:
            print(f"{label}: no results yet")
            continue
        if args.show:
            print(f"\n{label}\n{markdown(rows)}")
            continue
        found = re.compile(rf"(^!table {label} \| [^\n]*\n)(?:\|[^\n]*\n?)*", re.M)
        if not found.search(text):
            print(f"{label}: not in {doc.name}")
            continue
        text = found.sub(lambda m, rows=rows: m.group(1) + markdown(rows) + "\n", text)
        print(f"{label}: {len(rows) - 1} rows")
    if not args.show:
        doc.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
