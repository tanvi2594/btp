"""Analysis of the v3.3 campaign (scripts/campaign.py).

    uv run python scripts/analyse.py                       # runs/v33/test -> analysis.json, analysis.md
    uv run python scripts/analyse.py --dir runs/v33/dev0 --first-seed 0 --seeds 6

Episodes are paired by (family, seed). An episode counts as completed when it ran to the end
and every departure pushed back. Intervals are Wilson 95 %; paired tests are exact McNemar
(completion) and Wilcoxon signed-rank (counts, delays, plan churn), Holm-adjusted within a
table. Every figure is given on all seeds and on the seeds whose undisturbed bank (T0) the
system completes ("flyable" seeds). The language-model arms are paired among themselves and
with the CPU arms on the episodes that all of them have run.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from campaign import ARMS, FAMILIES, LAST_RUNG, LLM_ARMS, PARTIAL, rows

from nshtn.analysis.stats import (
    cluster_interval,
    holm,
    mcnemar,
    seed_counts,
    seed_paired_binary,
    seed_sign_flip,
    wilcoxon,
    wilson,
)

Key = tuple[str, int]
Row = dict[str, Any]
Arm = dict[Key, Row]

LABEL = {
    "static": "Static HTN execution",
    "replan": "Full replanning",
    "v3": "Complete system (v3.3)",
    "v32": "without the v3.3 rungs (v3.2)",
    "v3_nojoint": "without joint repair",
    "v3_noreplan": "without the replanning rung",
    "v3_rl": "without learned methods",
    "v3_none": "without learned methods and proposer",
    "rl_naive": "RL-1, no validation",
    "search": "Library search as last rung",
    "oracle": "Exhaustive reference proposer",
    "v3_fix": "Complete system, revised check 10",
    "v3_rl_fix": "without learned methods, revised check 10",
    "rl_naive_fix": "RL-1, no validation (revised shadow)",
    "uniform_naive_fix": "untrained policy, no validation (revised shadow)",
    "s_short": "CP-SAT, an eighth of the limit",
    "s_fcfs": "First come, first served",
    "s_planner": "Planner's units, at once",
    "s_jit": "TOBT-ordered, just in time",
    "uniform": "Untrained policy on the last rung",
    "uniform_naive": "Untrained policy, no validation",
    "llm_rag": "qwen4-35b-a3b with retrieval",
    "llm_plain": "qwen4-35b-a3b without retrieval",
    "llm_naive": "qwen4-35b-a3b with retrieval, no validation",
    "llm_plain_naive": "qwen4-35b-a3b without retrieval or validation",
    "qwen_rag": "qwen3.8-27b with retrieval",
    "qwen_plain": "qwen3.8-27b without retrieval",
    "qwen_naive": "qwen3.8-27b with retrieval, no validation",
    "qwen_plain_naive": "qwen3.8-27b without retrieval or validation",
    "chathtn": "ChatHTN-style gap filling",
}
COMPARE = [
    ("v3", "static"),
    ("v3", "replan"),
    ("v3", "v32"),
    ("v3", "v3_nojoint"),
    ("v3", "v3_noreplan"),
    ("v3", "v3_rl"),
    ("v3", "v3_none"),
    ("v3_rl", "rl_naive"),  # the same ladder and policy; only the verdict is ignored
    ("v3", "search"),
    ("v3", "oracle"),
]
# the revised check 10 (PLAN.md A73), Holm-adjusted as a group of its own, so that the ten
# planned comparisons above keep the adjustment they were planned with
REVISION_COMPARE = [
    ("v3_fix", "v3"),
    ("v3_fix", "static"),
    ("v3_fix", "replan"),
    ("v3_rl_fix", "v3_rl"),
    ("v3_rl_fix", "rl_naive_fix"),
]
REVISION = {"v3_fix", "v3_rl_fix", "rl_naive_fix", "uniform_naive_fix"}
SCHEDULERS = ["s_short", "s_fcfs", "s_planner", "s_jit"]
# what the model adds to the symbolic ladder, how it compares with the learned policy on the same rung,
# what retrieval and validation add, and whether the choice of model matters
LLM_COMPARE = [
    ("qwen_rag", "v3_none"),
    ("qwen_rag", "v3_rl"),
    ("qwen_rag", "qwen_plain"),
    ("qwen_rag", "qwen_naive"),
    ("qwen_plain", "qwen_plain_naive"),
    ("llm_rag", "v3_none"),
    ("llm_rag", "qwen_rag"),
    ("llm_rag", "llm_plain"),
    ("llm_rag", "llm_naive"),
    ("llm_plain", "llm_plain_naive"),
    ("llm_naive", "llm_plain_naive"),  # retrieval without validation (the 2x2 of the review)
    ("llm_rag", "chathtn"),
    ("v3", "llm_rag"),  # the learned policy against the LLM on the last rung, all families
    ("uniform", "uniform_naive"),
]


def metric(r: Row, name: str) -> Any:
    return (r.get("metrics") or {}).get(name)


def completed(r: Row) -> bool:
    return bool(
        r["status"] == "completed"
        and metric(r, "departures") is not None
        and metric(r, "departed") == metric(r, "departures")
    )


def in_time(r: Row) -> int:
    """Flights that left within their off-block limit (C10)."""
    return int(metric(r, "departed_in_time") or 0)


def unsafe(r: Row) -> int:
    """Repairs that were executed although the validator, asked afterwards, rejects them."""
    return sum(1 for x in r.get("repairs", []) if x.get("shadow") is not None)


def share(k: int, n: int) -> dict[str, Any]:
    low, high = wilson(k, n)
    return {
        "k": k,
        "n": n,
        "pct": round(100 * k / n, 1) if n else None,
        "ci": [round(100 * low, 1), round(100 * high, 1)],
    }


def describe(arm: Arm, keys: Iterable[Key]) -> dict[str, Any]:
    keys = list(keys)
    mine = [arm[k] for k in keys]
    done = [r for r in mine if completed(r)]
    per_bank = [(int(in_time(r)), int(metric(r, "departures") or 0)) for r in mine]
    # Resample seeds, not individual flights or repeated disrupted copies of the same bank.
    groups = seed_counts([k[1] for k in keys], per_bank)
    low, high = cluster_interval(groups)
    complete_groups = seed_counts([k[1] for k in keys], [(int(completed(r)), 1) for r in mine])
    c_low, c_high = cluster_interval(complete_groups)
    completed_share = share(len(done), len(mine))
    completed_share["seed_ci"] = [round(100 * c_low, 1), round(100 * c_high, 1)]
    in_time_share = share(sum(k for k, _ in per_bank), sum(n for _, n in per_bank))
    in_time_share["ci"] = [round(100 * low, 1), round(100 * high, 1)]
    gaps = [x for r in mine for x in r.get("repairs", []) if x.get("gap_task")]
    return {
        "completed": completed_share,
        "seed_clusters": len(complete_groups),
        "flights_in_time": in_time_share,
        "statuses": dict(Counter(r["status"] for r in mine)),
        "offblock_delay_median_min": _med([metric(r, "offblock_delay_median_s") / 60 for r in done]),
        "offblock_delay_mean_min": _mean([metric(r, "offblock_delay_mean_s") / 60 for r in done]),
        "late_15min_pct": _mean([100 * metric(r, "late_15min_share") for r in done]),
        "gaps": len(gaps),
        "rungs": dict(Counter(x["rung"] or "none" for x in gaps)),
        "replanned_together": dict(
            sorted(
                Counter(len(x["replanned"]) for r in mine for x in r.get("repairs", []) if x.get("replanned")).items()
            )
        ),
        "proposer_calls": sum(r.get("proposer_calls", 0) for r in mine),
        "executed_but_invalid": sum(unsafe(r) for r in mine),
        "episodes_with_invalid": sum(unsafe(r) > 0 for r in mine),
        # Goal failures or conservative feasibility rejections are not actual rule
        # violations. Report shadow-check classes and dispatch refusals separately.
        "unchecked_shadow_checks": dict(
            Counter(x["shadow"] for r in mine for x in r.get("repairs", []) if x.get("shadow") is not None)
        ),
        "chathtn_admitted_shadow_checks": dict(
            Counter(
                check
                for r in mine
                for x in r.get("repairs", [])
                if x.get("status") == "admitted"
                for check in x.get("shadow_fills", [])
                if check is not None
            )
        ),
        "repair_rule_dispatch_refusals": sum(
            x.get("repair_step_failed") == "rule" and x.get("repair_step_stage") == "dispatch"
            for r in mine
            for x in r.get("repairs", [])
        ),
        "missing_departure_metrics": sum(metric(r, "departures") is None for r in mine),
        "schedule_cpu_s_median": _med([r["schedule_cpu_s"] for r in mine if "schedule_cpu_s" in r]),
    }


def _med(x: list[float]) -> float | None:
    return round(st.median(x), 2) if x else None


def _mean(x: list[float]) -> float | None:
    return round(st.fmean(x), 2) if x else None


def paired(a: Arm, b: Arm, keys: list[Key], value: Callable[[Row], float]) -> dict[str, Any]:
    diffs = [value(a[k]) - value(b[k]) for k in keys]
    w = wilcoxon(diffs)
    seed_level: dict[str, Any] = {}
    if all(float(d).is_integer() for d in diffs):  # counts (flights): exact test over seeds
        s = seed_sign_flip([k[1] for k in keys], [int(d) for d in diffs])
        seed_level = {"p_seed": s["p"], "seed_clusters": s["clusters"]}
    return seed_level | {
        "n": len(keys),
        "mean_difference": _mean(diffs),
        "median_difference": _med(diffs),
        "p": w.p,
        "effect": round(w.r_rb, 3),
        "a_better": sum(d > 0 for d in diffs),
        "b_better": sum(d < 0 for d in diffs),
    }


def compare(
    arms: dict[str, Arm], pairs: list[tuple[str, str]], keys_of: Callable[[str, str], list[Key]]
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for a, b in pairs:
        if a not in arms or b not in arms or not (keys := keys_of(a, b)):
            continue
        test = mcnemar([completed(arms[a][k]) for k in keys], [completed(arms[b][k]) for k in keys])
        clustered = seed_paired_binary(
            [k[1] for k in keys], [completed(arms[a][k]) for k in keys], [completed(arms[b][k]) for k in keys]
        )
        both = [k for k in keys if completed(arms[a][k]) and completed(arms[b][k])]
        out[f"{a} vs {b}"] = {
            "n": len(keys),
            "only_a": test.a_only,
            "only_b": test.b_only,
            "difference_pp": round(100 * test.diff, 1),
            "ci_pp": [round(100 * x, 1) for x in test.diff_ci],
            # The episode-level McNemar result is retained for historical comparison.
            # The seed-level sensitivity analysis accounts for repeated bank seeds.
            "p": test.p,
            "seed_clusters": clustered["clusters"],
            "seed_ci_pp": [round(100 * x, 1) for x in clustered["ci"]],
            "p_seed": clustered["p"],
            "flights_in_time": paired(arms[a], arms[b], keys, in_time),
            # less delay is better: sign turned so that "a_better" keeps its meaning
            "mean_delay_min": paired(arms[a], arms[b], both, lambda r: -metric(r, "offblock_delay_mean_s") / 60)
            if both
            else None,
        }
    for field, get in (
        ("p_holm", lambda v: v["p"]),
        ("p_seed_holm", lambda v: v["p_seed"]),
        ("p_holm_flights", lambda v: v["flights_in_time"]["p"]),
        ("p_seed_holm_flights", lambda v: v["flights_in_time"].get("p_seed", 1.0)),
        ("p_holm_delay", lambda v: v["mean_delay_min"]["p"] if v["mean_delay_min"] else 1.0),
    ):
        for name, p in holm({k: get(v) for k, v in out.items()}).items() if out else ():
            out[name][field] = p
    return out


def churn(arms: dict[str, Arm], keys: list[Key]) -> dict[str, Any] | None:
    """H3: the share of the remaining plan changed by the first repair of the same episode."""

    def first(r: Row) -> float | None:
        for x in r.get("repairs", []):
            if x.get("outcome") != "deadline_waived" and x.get("churn") is not None and x.get("remaining"):
                return float(x["churn"]) / float(x["remaining"])
        return None

    if "v3" not in arms or "replan" not in arms:
        return None
    both = [(first(arms["v3"][k]), first(arms["replan"][k])) for k in keys]
    found = [(a, b) for a, b in both if a is not None and b is not None]
    if not found:
        return None
    w = wilcoxon([b - a for a, b in found])
    return {
        "n": len(found),
        "v3_pct": _med([100 * a for a, _ in found]),
        "replan_pct": _med([100 * b for _, b in found]),
        "p": w.p,
        "effect": round(w.r_rb, 3),
    }


def traps(arms: dict[str, Arm]) -> dict[str, Any]:
    """Each family's tempting wrong repair, shown to the validator at every gap."""
    out: dict[str, Counter[str]] = {}
    for name in ("v3", "v3_none", "oracle"):
        for (family, _), r in arms.get(name, {}).items():
            for t in r.get("traps", []):
                if not t["bound"]:
                    continue
                c = out.setdefault(f"{family} {t['trap']} (check {t['expected']})", Counter())
                c["shown"] += 1
                c["rejected"] += t["check"] is not None
                c["by_expected_check"] += t["check"] == t["expected"]
    return {k: dict(v) for k, v in sorted(out.items(), key=lambda kv: (int(kv[0].split()[0][1:]), kv[0]))}


def invalid(r: Row) -> bool:
    """No instance to compare: the family found nothing to strike, or the bank has no plan even
    before the disruption (then no arm can start; PLAN.md A65)."""
    return r["status"] == "no_target" or "initial plan failed" in (r.get("reason") or "")


def coverage(ledger: dict[str, Arm], seeds: range) -> dict[str, Any]:
    """Report every requested slot, even for an absent arm or invalid instance.

    An error, a missing episode and a no-target/no-initial-plan episode are different
    outcomes. Never silently promote an intersection of completed runs to a full campaign.
    """
    out: dict[str, Any] = {}
    for a, (_, _, families, _) in ARMS.items():
        expected = {(f, s) for f in families for s in seeds}
        found = ledger.get(a, {})
        invalid_keys = sorted(k for k in expected & found.keys() if invalid(found[k]))
        errors = sorted(k for k in expected & found.keys() if found[k]["status"] == "error" and not invalid(found[k]))
        missing = sorted(expected - found.keys())
        out[a] = {
            "requested": len(expected),
            "recorded": len(expected & found.keys()),
            "no_instance": invalid_keys,
            "errors": errors,
            "missing": missing,
            "all_slots_accounted_for": not missing and not errors,
        }
    return out


def analyse(folder: Path, seeds: range) -> dict[str, Any]:
    ledger = {a: rows(folder / f"{a}.jsonl") for a in ARMS}
    arms: dict[str, Arm] = {}
    for a in ARMS:
        found = {k: r for k, r in ledger[a].items() if k[1] in seeds and not invalid(r)}
        if found:
            arms[a] = found
    disrupted = [(f, s) for s in seeds for f in FAMILIES]
    # the revised arms (A73) do not narrow the pairing of the others: they are compared on
    # the episodes they share with it
    cpu = [a for a in arms if a not in PARTIAL and a not in REVISION]
    common = [k for k in disrupted if cpu and all(k in arms[a] for a in cpu)]
    undisturbed = [("T0", s) for s in seeds if ("T0", s) in arms.get("v3", {})]
    flyable = {s for _, s in undisturbed if completed(arms["v3"][("T0", s)])}
    fly = [k for k in common if k[1] in flyable]
    res: dict[str, Any] = {
        "coverage": coverage(ledger, seeds),
        "episodes": {a: len(x) for a, x in arms.items()},
        "errors": {a: n for a, x in arms.items() if (n := sum(r["status"] == "error" for r in x.values()))},
        "paired_episodes": len(common),
        "no_instance": sorted({k for a in ARMS for k, r in ledger[a].items() if k[1] in seeds and invalid(r)}),
        "flyable_seeds": share(len(flyable), len(undisturbed)),
        "all_seeds": {a: describe(arms[a], common) for a in cpu},
        "flyable": {a: describe(arms[a], fly) for a in cpu},
        "undisturbed": {
            a: describe(arms[a], [k for k in undisturbed if k in arms[a]]) for a in cpu if ("T0", seeds[0]) in arms[a]
        },
        "families": {
            f: {a: share(sum(completed(arms[a][k]) for k in keys), len(keys)) for a in cpu}
            for f in FAMILIES
            if (keys := [k for k in common if k[0] == f])
        },
        "comparisons": compare(arms, COMPARE, lambda a, b: common),
        "revision": compare(arms, REVISION_COMPARE, lambda a, b: [k for k in common if k in arms[a] and k in arms[b]]),
        "revision_arms": {
            a: describe(arms[a], [k for k in common if k in arms[a]]) for a in sorted(REVISION) if a in arms
        },
        "churn": churn(arms, common),
        "traps": traps(arms),
    }
    banks = [k for k in [*undisturbed, *common] if all(k in arms[a] for a in SCHEDULERS if a in arms)]
    res["schedulers"] = {
        "episodes": len(banks),
        "arms": {a: describe(arms[a], banks) for a in ("v3", *SCHEDULERS) if a in arms},
        "comparisons": compare(arms, [("v3", a) for a in SCHEDULERS], lambda a, b: banks),
    }
    # Full-family LLM evidence, independently of the focused T5/T6 table below.
    # A missing arm has zero recorded slots, rather than vanishing from the coverage table.
    full_llm = [a for a in LLM_ARMS if a in arms]
    if full_llm:
        own_all = {a: [k for k in disrupted if k in arms[a]] for a in full_llm}
        res["llm_all_families"] = {
            "arms": {a: describe(arms[a], own_all[a]) | usage(arms[a], own_all[a]) for a in full_llm},
            "flyable": {a: describe(arms[a], [k for k in own_all[a] if k[1] in flyable]) for a in full_llm},
            "comparisons": compare(
                arms, LLM_COMPARE, lambda a, b: [k for k in disrupted if k in arms[a] and k in arms[b]]
            ),
        }
    llm = [a for a in PARTIAL if a in arms]
    if llm:  # every arm on the episodes it has run: the arms differ in how far the daily allowance took them
        last = [k for k in disrupted if k[0] in LAST_RUNG]  # elsewhere the proposer is never asked
        own = {a: [k for k in last if k in arms[a] and all(k in arms[c] for c in cpu)] for a in llm}
        res["llm"] = {
            "arms": {
                a: describe(arms[a], own[a])
                | usage(arms[a], own[a])
                | {
                    "model": sorted({r["llm_model"] for r in arms[a].values() if r.get("llm_model")}),
                    "seeds": sorted({s for _, s in own[a]}),
                    "families": {
                        f: share(sum(completed(arms[a][k]) for k in keys), len(keys))
                        for f in FAMILIES
                        if (keys := [k for k in own[a] if k[0] == f])
                    },
                    "same_episodes": {c: describe(arms[c], own[a]) for c in ("v3_none", "v3_rl", "v3") if c in arms},
                }
                for a in llm
                if own[a]
            },
            "comparisons": compare(
                arms,
                LLM_COMPARE,
                lambda a, b: [k for k in last if k in arms[a] and k in arms[b]],
            ),
        }
    return res


def usage(arm: Arm, keys: list[Key]) -> dict[str, Any]:
    mine = [arm[k] for k in keys]
    refused = Counter(c for r in mine for x in r.get("repairs", []) for c in x.get("proposer_rejections", []))
    return {
        "llm_calls": sum(r.get("llm_calls", 0) for r in mine),
        # Legacy ledgers lack these counters. Null is unknown, not zero fresh calls.
        "stored_answer_hits": sum(r["llm_cache_hits"] for r in mine)
        if all("llm_cache_hits" in r for r in mine)
        else None,
        "new_answer_requests": sum(r["llm_cache_misses"] for r in mine)
        if all("llm_cache_misses" in r for r in mine)
        else None,
        "tokens": [sum(r.get("llm_tokens", [0, 0])[i] for r in mine) for i in (0, 1)],
        "format_errors": sum(r.get("llm_format_errors", 0) for r in mine),
        "proposals_refused_by_check": {str(k): v for k, v in sorted(refused.items(), key=str)},
    }


# ---- text ------------------------------------------------------------------------------


def _share(x: dict[str, Any]) -> str:
    return f"{x['k']}/{x['n']} ({x['pct']} %, {x['ci'][0]}-{x['ci'][1]})" if x["n"] else "-"


def _p(p: float) -> str:
    return "<0.001" if p < 0.001 else f"{p:.3f}"


def table(head: list[str], body: list[list[Any]]) -> list[str]:
    return [
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
        *("| " + " | ".join(map(str, r)) + " |" for r in body),
        "",
    ]


def arm_table(arms: dict[str, Any]) -> list[str]:
    head = ["Arm", "Completed", "Flights out in time", "Median delay (min)", "Invalid repairs executed", "Rungs"]
    return table(
        head,
        [
            [
                LABEL[a],
                _share(d["completed"]),
                _share(d["flights_in_time"]),
                d["offblock_delay_median_min"],
                d["executed_but_invalid"],
                ", ".join(f"{k} {v}" for k, v in sorted(d["rungs"].items(), key=lambda kv: -kv[1])),
            ]
            for a, d in arms.items()
        ],
    )


def test_table(tests: dict[str, Any]) -> list[str]:
    head = [
        "Comparison",
        "n",
        "Only first",
        "Only second",
        "Difference (pp)",
        "p episode (Holm)",
        "Seed CI (pp)",
        "p seed (Holm)",
        "Flights in time",
        "p (Holm)",
        "p seed (Holm)",
        "Delay (min)",
        "p (Holm)",
    ]
    body = []
    for name, t in tests.items():
        a, b = name.split(" vs ")
        delay = t["mean_delay_min"]
        body.append(
            [
                f"{LABEL[a]} / {LABEL[b]}",
                t["n"],
                t["only_a"],
                t["only_b"],
                f"{t['difference_pp']:+} ({t['ci_pp'][0]} to {t['ci_pp'][1]})",
                _p(t["p_holm"]),
                f"{t['seed_ci_pp'][0]} to {t['seed_ci_pp'][1]}",
                _p(t["p_seed_holm"]),
                f"{t['flights_in_time']['mean_difference']:+}",
                _p(t["p_holm_flights"]),
                _p(t.get("p_seed_holm_flights", 1.0)),
                f"{-delay['mean_difference']:+}" if delay else "-",
                _p(t["p_holm_delay"]),
            ]
        )
    return table(head, body)


def text(r: dict[str, Any]) -> str:
    out = [
        "# v3.3 campaign",
        "",
        f"Paired disrupted episodes: {r['paired_episodes']} (no valid instance: {r['no_instance'] or 'none'}). "
        f"Errors: {r['errors'] or 'none'}.",
    ]
    out += [
        "## Coverage of requested episodes",
        "",
        *table(
            ["Arm", "Requested", "Recorded", "No instance", "Error", "Missing"],
            [
                [a, x["requested"], x["recorded"], len(x["no_instance"]), len(x["errors"]), len(x["missing"])]
                for a, x in r["coverage"].items()
            ],
        ),
    ]
    out += [f"Undisturbed banks (T0) completed by the system: {_share(r['flyable_seeds'])}.", ""]
    out += ["## All seeds", "", *arm_table(r["all_seeds"]), "## Flyable seeds", "", *arm_table(r["flyable"])]
    out += [
        "## Undisturbed banks",
        "",
        *arm_table(r["undisturbed"]),
        "## Paired comparisons",
        "",
        *test_table(r["comparisons"]),
        *(
            ["## Revised check 10 (A73)", "", *arm_table(r["revision_arms"]), *test_table(r["revision"])]
            if r.get("revision")
            else []
        ),
    ]
    arms = list(r["all_seeds"])
    out += ["## Completed by family", ""]
    out += table(
        ["Family", *arms], [[f, *(f"{x[a]['k']}/{x[a]['n']}" for a in arms)] for f, x in r["families"].items()]
    )
    if r["churn"]:
        c = r["churn"]
        out += [
            f"Plan change of the first repair: {c['v3_pct']} % (system) and {c['replan_pct']} % (replanning) of the"
        ]
        out += [f"remaining steps, n = {c['n']}, p {_p(c['p'])}, rank-biserial {c['effect']}.", ""]
    out += ["## Traps shown to the validator", ""]
    out += table(
        ["Trap", "Shown", "Rejected", "By the expected check"],
        [[k, v["shown"], v["rejected"], v["by_expected_check"]] for k, v in r["traps"].items()],
    )
    s = r["schedulers"]
    if len(s["arms"]) > 1:
        out += [
            f"## Schedulers ({s['episodes']} banks, undisturbed and disrupted)",
            "",
            *arm_table(s["arms"]),
            *test_table(s["comparisons"]),
        ]
    if "llm_all_families" in r:
        m = r["llm_all_families"]
        out += [
            "## Language model - all available families (see coverage above)",
            "",
            *arm_table(m["arms"]),
            "## Language model - T0-completing seeds",
            "",
            *arm_table(m["flyable"]),
            *test_table(m["comparisons"]),
        ]
        out += table(
            ["Arm", "Logical requests", "Stored answer hits", "Fresh requests"],
            [
                [LABEL[a], d["llm_calls"], d["stored_answer_hits"], d["new_answer_requests"]]
                for a, d in m["arms"].items()
            ],
        )
        out += table(
            [
                "Arm",
                "Unchecked shadow checks",
                "ChatHTN admitted shadow checks",
                "Rule dispatch refusals",
                "Missing flight metrics",
            ],
            [
                [
                    LABEL[a],
                    d["unchecked_shadow_checks"],
                    d["chathtn_admitted_shadow_checks"],
                    d["repair_rule_dispatch_refusals"],
                    d["missing_departure_metrics"],
                ]
                for a, d in m["arms"].items()
            ],
        )
    if "llm" in r:
        m = r["llm"]
        out += ["## Language model (focused T5/T6 subset only)", ""]
        out += [*arm_table(m["arms"]), *test_table(m["comparisons"])]
        out += table(
            ["Arm", "Seeds", "Same episodes: symbolic ladder", "learned policy", "By family"],
            [
                [
                    LABEL[a],
                    f"{min(d['seeds'])}-{max(d['seeds'])}",
                    *(
                        _share(d["same_episodes"][c]["completed"]) if c in d["same_episodes"] else "-"
                        for c in ("v3_none", "v3_rl")
                    ),
                    ", ".join(f"{f} {x['k']}/{x['n']}" for f, x in d["families"].items()),
                ]
                for a, d in m["arms"].items()
            ],
        )
        out += table(
            ["Arm", "Calls", "Tokens in / out", "Format errors", "Proposals refused by check"],
            [
                [
                    LABEL[a],
                    d["llm_calls"],
                    " / ".join(map(str, d["tokens"])),
                    d["format_errors"],
                    d["proposals_refused_by_check"],
                ]
                for a, d in m["arms"].items()
                if d["llm_calls"]
            ],
        )
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, default=Path("runs/v33/test"))
    ap.add_argument("--first-seed", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--out", type=Path, help="where to write analysis.json and .md (default: --dir)")
    args = ap.parse_args()
    res = analyse(args.dir, range(args.first_seed, args.first_seed + args.seeds))
    out = args.out or args.dir
    out.mkdir(parents=True, exist_ok=True)
    (out / "analysis.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    (out / "analysis.md").write_text(text(res), encoding="utf-8")
    print(text(res))


if __name__ == "__main__":
    main()
