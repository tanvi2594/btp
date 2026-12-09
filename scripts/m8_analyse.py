"""Analysis of the M8 campaign, v3.2 (leave-one-family-out RL) and v4 (warehouse).

    uv run python scripts/m8_analyse.py            # writes runs/m8/analysis.{json,md}

Paired by (family, seed). Success is "completed". Intervals are Wilson 95%; paired
tests are exact McNemar, Holm-adjusted over the planned comparisons; plan churn (H3)
uses the Wilcoxon signed-rank test on the first repair of each episode.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from nshtn.analysis.stats import holm, mcnemar, wilcoxon, wilson

M8 = Path("runs/m8")
FAMILIES = [f"T{i}" for i in range(1, 11)]
ARM_LABEL = {
    "static": "Static HTN (no recovery)",
    "replan": "Full replanning",
    "v3_none": "v3 symbolic (no proposer)",
    "v3_rl": "v3 + RL-1",
    "v3_learned_rl": "v3 + learned methods + RL-1",
    "naive_rl": "RL-1 without validation",
    "search_llm_budget": "v3 + search at LLM budget",
    "oracle": "v3 + reference (oracle)",
}
# (A, B, question): A is the arm expected to be better
COMPARISONS = [
    ("v3_none", "static", "H1: local repair vs no recovery"),
    ("v3_none", "replan", "H1: local repair vs full replanning"),
    ("replan", "static", "baseline: replanning vs no recovery"),
    ("v3_rl", "v3_none", "last rung: RL-1 policy vs none"),
    ("v3_learned_rl", "v3_rl", "H4: learned methods at rung 2"),
    ("v3_learned_rl", "v3_none", "complete CPU system vs symbolic v3"),
    ("v3_rl", "naive_rl", "H2: validation vs none (same proposer)"),
    ("search_llm_budget", "v3_rl", "H5: library search at the LLM's budget vs RL-1"),
    ("oracle", "v3_learned_rl", "headroom: oracle vs complete CPU system"),
]


def load(arm: str, seeds: range) -> dict[tuple[str, int], dict[str, Any]]:
    path = M8 / f"{arm}.jsonl"
    out: dict[tuple[str, int], dict[str, Any]] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r["seed"] in seeds and not r.get("copy_check_only"):
            out[(r["family"], r["seed"])] = r
    return out


def ok(r: dict[str, Any] | None) -> bool:
    """Completed, and (where recorded) every outbound aircraft actually pushed back."""
    if not r or r.get("status") != "completed":
        return False
    m = r.get("metrics") or {}
    return "departed" not in m or m["departed"] == m.get("departures")


def hollow(r: dict[str, Any]) -> bool:
    """Reported completed although some outbound aircraft never departed (a dropped visit)."""
    m = r.get("metrics") or {}
    return r.get("status") == "completed" and "departed" in m and m["departed"] != m.get("departures")


def pct(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({100 * k / n:.0f}%, CI {100 * lo:.0f}-{100 * hi:.0f})" if n else "-"


THROUGHPUT_COMPARISONS = [
    ("v3_none", "static", "throughput: local repair vs no recovery"),
    ("v3_none", "replan", "throughput: local repair vs full replanning"),
    ("v3_learned_rl", "v3_none", "throughput: complete CPU system vs symbolic v3"),
    ("v3_rl", "naive_rl", "throughput: validation vs none (same proposer)"),
]

STRUCTURAL = {"method_gap", "new_branch", "encoded_alternative", "full_replan"}


def first_change(r: dict[str, Any]) -> dict[str, Any] | None:
    """The first repair that changed the plan's structure (not a deadline waiver or a
    reschedule, which the two arms share)."""
    for rep in r.get("repairs", []):
        if rep.get("outcome") in STRUCTURAL and rep.get("churn") is not None:
            return dict(rep)
    return None


def analyse_m8(seeds: range) -> tuple[dict[str, Any], list[str]]:
    arms = {a: load(a, seeds) for a in ARM_LABEL}
    arms = {a: rows for a, rows in arms.items() if rows}
    t0 = load("t0", seeds)
    flyable = {s for (_, s), r in t0.items() if ok(r)}
    keys = sorted({k for rows in arms.values() for k in rows if k[0] in FAMILIES})
    common = [k for k in keys if all(k in rows for rows in arms.values())]
    md: list[str] = []
    res: dict[str, Any] = {"seeds": [seeds.start, seeds.stop - 1], "episodes_paired": len(common)}
    res["t0_flyable"] = {"k": len(flyable), "n": len(t0)}
    md += [f"Seeds {seeds.start}-{seeds.stop - 1}; {len(common)} (family, seed) pairs complete in every arm.", ""]
    md += [f"T0 (no disruption) completes on {pct(len(flyable), len(t0))} seeds.", ""]

    # 1. success per arm, overall and on flyable seeds
    md += [
        "| Arm | Completed (all) | Completed (T0-flyable seeds) | Proposer calls | Median wall s |",
        "|---|---|---|---|---|",
    ]
    res["arms"] = {}
    for a, rows in arms.items():
        ks = [k for k in common]
        kf = [k for k in common if k[1] in flyable]
        n_ok, n_fly = sum(ok(rows[k]) for k in ks), sum(ok(rows[k]) for k in kf)
        calls = sum(rows[k].get("proposer_calls", 0) for k in ks)
        walls = [rows[k].get("wall_s", 0) for k in ks if not rows[k].get("copied")]
        res["arms"][a] = {
            "completed": n_ok,
            "n": len(ks),
            "ci": wilson(n_ok, len(ks)),
            "completed_flyable": n_fly,
            "n_flyable": len(kf),
            "ci_flyable": wilson(n_fly, len(kf)),
            "proposer_calls": calls,
            "statuses": Counter(rows[k]["status"] for k in ks),
            "copied": sum(bool(rows[k].get("copied")) for k in ks),
            "hollow_completions": sum(hollow(rows[k]) for k in ks),
            "replan_budget_exhausted": sum("node budget" in rows[k].get("reason", "") for k in ks),
            "median_wall_s": st.median(walls) if walls else None,
        }
        md.append(
            f"| {ARM_LABEL[a]} | {pct(n_ok, len(ks))} | {pct(n_fly, len(kf))} | {calls} | "
            f"{st.median(walls) if walls else 0:.0f} |"
        )
    md.append("")

    # 2. per family
    md += ["| Family | " + " | ".join(ARM_LABEL[a] for a in arms) + " |", "|---" * (len(arms) + 1) + "|"]
    res["families"] = {}
    for f in FAMILIES:
        ks = [k for k in common if k[0] == f]
        row = {a: sum(ok(arms[a][k]) for k in ks) for a in arms}
        res["families"][f] = {"n": len(ks), **row}
        md.append(f"| {f} | " + " | ".join(f"{row[a]}/{len(ks)}" for a in arms) + " |")
    md.append("")

    # 3. paired comparisons
    tests, pvals = {}, {}
    for a, b, q in COMPARISONS:
        if a not in arms or b not in arms:
            continue
        r = mcnemar([ok(arms[a][k]) for k in common], [ok(arms[b][k]) for k in common])
        tests[f"{a} vs {b}"] = {"question": q, **r.__dict__}
        pvals[f"{a} vs {b}"] = r.p
    adj = holm(pvals)
    md += [
        "| Comparison (A vs B) | Question | Only A | Only B | Difference A-B (95% CI) | p (exact) | p (Holm) |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, t in tests.items():
        t["p_holm"] = adj[name]
        a, b = name.split(" vs ")
        lo, hi = t["diff_ci"]
        md.append(
            f"| {ARM_LABEL[a]} vs {ARM_LABEL[b]} | {t['question']} | {t['a_only']} | {t['b_only']} | "
            f"{100 * t['diff']:+.1f} pp ({100 * lo:+.1f}, {100 * hi:+.1f}) | {t['p']:.2g} | {t['p_holm']:.2g} |"
        )
    res["tests"] = tests
    md.append("")

    # 3b. throughput and punctuality: aircraft that actually departed (a stopped episode
    # counts those that pushed back before the stop), and delays where both arms complete
    res["throughput"] = {"arms": {}, "tests": {}}
    md += [
        "| Arm | Departed / scheduled | Mean departed per bank | Median off-block delay (completed) | "
        "Late > 15 min (completed) |",
        "|---|---|---|---|---|",
    ]

    def departed(r: dict[str, Any]) -> tuple[int, int]:
        m = r.get("metrics") or {}
        return int(m.get("departed", 0)), int(m.get("departures", 0))

    for a, rows in arms.items():
        dep = [departed(rows[k]) for k in common]
        done = [rows[k].get("metrics") or {} for k in common if ok(rows[k])]
        delays = [m.get("offblock_delay_median_s", 0) / 60 for m in done]
        late = [m.get("late_15min_share", 0) for m in done]
        tot_d, tot_s = sum(d for d, _ in dep), sum(s for _, s in dep)
        res["throughput"]["arms"][a] = {
            "departed": tot_d,
            "scheduled": tot_s,
            "share": tot_d / tot_s if tot_s else 0.0,
            "mean_per_bank": tot_d / len(dep) if dep else 0.0,
            "delay_median_min": st.median(delays) if delays else None,
            "late_share_mean": st.mean(late) if late else None,
        }
        md.append(
            f"| {ARM_LABEL[a]} | {tot_d}/{tot_s} ({100 * tot_d / max(1, tot_s):.0f}%) | "
            f"{tot_d / max(1, len(dep)):.1f} | "
            f"{(st.median(delays) if delays else 0):.1f} min | {100 * (st.mean(late) if late else 0):.0f}% |"
        )
    t0_rows = list(t0.values())
    if t0_rows:
        dep = [departed(r) for r in t0_rows]
        done = [r.get("metrics") or {} for r in t0_rows if ok(r)]
        delays = [m.get("offblock_delay_median_s", 0) / 60 for m in done]
        late = [m.get("late_15min_share", 0) for m in done]
        tot_d, tot_s = sum(d for d, _ in dep), sum(s for _, s in dep)
        res["throughput"]["t0"] = {
            "departed": tot_d,
            "scheduled": tot_s,
            "share": tot_d / tot_s if tot_s else 0.0,
            "delay_median_min": st.median(delays) if delays else None,
            "late_share_mean": st.mean(late) if late else None,
        }
        md.append(
            f"| T0, no disruption ({len(t0_rows)} banks) | {tot_d}/{tot_s} ({100 * tot_d / max(1, tot_s):.0f}%) | "
            f"{tot_d / max(1, len(dep)):.1f} | {(st.median(delays) if delays else 0):.1f} min | "
            f"{100 * (st.mean(late) if late else 0):.0f}% |"
        )
    md.append("")
    for a, b, q in THROUGHPUT_COMPARISONS:
        if a not in arms or b not in arms:
            continue
        diffs = [departed(arms[a][k])[0] - departed(arms[b][k])[0] for k in common]
        w = wilcoxon(diffs)
        both = [k for k in common if ok(arms[a][k]) and ok(arms[b][k])]
        ddiff = [
            (
                (arms[a][k].get("metrics") or {}).get("offblock_delay_median_s", 0)
                - (arms[b][k].get("metrics") or {}).get("offblock_delay_median_s", 0)
            )
            / 60
            for k in both
        ]
        wd = wilcoxon(ddiff) if any(ddiff) else None
        res["throughput"]["tests"][f"{a} vs {b}"] = {
            "question": q,
            "mean_diff": st.mean(diffs) if diffs else 0.0,
            "more": sum(d > 0 for d in diffs),
            "fewer": sum(d < 0 for d in diffs),
            "wilcoxon": w.__dict__,
            "delay_pairs": len(both),
            "delay_median_diff_min": st.median(ddiff) if ddiff else None,
            "delay_wilcoxon": wd.__dict__ if wd else None,
        }
        md.append(
            f"- {q}: {ARM_LABEL[a]} departs {st.mean(diffs) if diffs else 0:+.2f} aircraft per bank vs "
            f"{ARM_LABEL[b]} (more in {sum(d > 0 for d in diffs)}, fewer in {sum(d < 0 for d in diffs)} of "
            f"{len(diffs)}; Wilcoxon p={w.p:.2g}, r={w.r_rb:.2f}). Where both complete ({len(both)}): median "
            f"off-block delay difference {st.median(ddiff) if ddiff else 0:+.1f} min"
            + (f" (p={wd.p:.2g})." if wd else ".")
        )
    md.append("")

    # 4. H3: plan churn of the first repair, v3 vs full replanning
    res["churn"] = {}
    if "replan" in arms and "v3_none" in arms:
        pairs = []
        for k in common:
            a, b = first_change(arms["v3_none"][k]), first_change(arms["replan"][k])
            # the same disruption seen at the same kind of trigger by both arms
            if a and b and a.get("trigger") == b.get("trigger") and a.get("owner") == b.get("owner"):
                c3 = (a["churn"], a.get("remaining") or 0)
                cr = (b["churn"], b.get("remaining") or 0)
                pairs.append((k, c3, cr))
        if pairs:
            diffs = [cr[0] - c3[0] for _, c3, cr in pairs]
            w = wilcoxon(diffs)
            v3c, rpc = [c3[0] for _, c3, _ in pairs], [cr[0] for _, _, cr in pairs]
            share3 = [c3[0] / c3[1] for _, c3, _ in pairs if c3[1]]
            sharer = [cr[0] / cr[1] for _, _, cr in pairs if cr[1]]
            res["churn"] = {
                "pairs": len(pairs),
                "v3_median": st.median(v3c),
                "replan_median": st.median(rpc),
                "v3_share_median": st.median(share3) if share3 else None,
                "replan_share_median": st.median(sharer) if sharer else None,
                "wilcoxon": w.__dict__,
                "pairs_list": [[k[0], k[1], c3[0], c3[1], cr[0], cr[1]] for k, c3, cr in pairs],
                "per_family": {
                    f: {
                        "n": sum(1 for k, _, _ in pairs if k[0] == f),
                        "v3_median": st.median([c3[0] for k, c3, _ in pairs if k[0] == f] or [0]),
                        "replan_median": st.median([cr[0] for k, _, cr in pairs if k[0] == f] or [0]),
                    }
                    for f in FAMILIES
                },
            }
            md += [
                f"H3 (plan stability): first repair of {len(pairs)} paired episodes. Steps changed: v3 median "
                f"{st.median(v3c):.0f}, full replanning median {st.median(rpc):.0f}; share of the remaining plan "
                f"{100 * (st.median(share3) if share3 else 0):.1f}% vs "
                f"{100 * (st.median(sharer) if sharer else 0):.1f}%. "
                f"Wilcoxon signed-rank W+={w.w_plus:.0f}, W-={w.w_minus:.0f}, p={w.p:.2g}, "
                f"rank-biserial r={w.r_rb:.2f}.",
                "",
            ]

    # 5. H2: what the validator would have rejected in the naive arm
    if "naive_rl" in arms:
        reps = [rep for k in common for rep in arms["naive_rl"][k].get("repairs", []) if rep.get("gated")]
        shadow = Counter(rep.get("shadow") for rep in reps)
        failed = Counter(
            (rep.get("repair_step_failed"), rep.get("repair_step_stage"))
            for k in common
            for rep in arms["naive_rl"][k].get("repairs", [])
            if rep.get("repair_step_failed")
        )
        bad = sum(v for c, v in shadow.items() if c is not None)
        res["h2"] = {
            "gated_repairs": len(reps),
            "shadow": {str(k): v for k, v in shadow.items()},
            "would_reject": bad,
            "would_reject_ci": wilson(bad, len(reps)),
            "repair_step_failures": {f"{a}/{b}": v for (a, b), v in failed.items()},
        }
        md += [
            f"H2 (no validation): RL-1's first proposal was executed unchecked {len(reps)} times; the validator "
            f"would have rejected {pct(bad, len(reps))} of them (by check: "
            + ", ".join(f"{c}: {v}" for c, v in sorted(shadow.items(), key=lambda x: str(x[0])) if c is not None)
            + "). Failures of an unchecked repair step during execution: "
            + (", ".join(f"{a} at {b}: {v}" for (a, b), v in failed.items()) or "none")
            + ".",
            "",
        ]
        if "v3_rl" in arms:
            rej = Counter(
                c
                for k in common
                for rep in arms["v3_rl"][k].get("repairs", [])
                for c in rep.get("proposer_rejections", [])
            )
            res["h2"]["v3_rl_proposer_rejections"] = {str(k): v for k, v in sorted(rej.items())}
            md += [
                "With validation (v3 + RL-1), proposals rejected by check: "
                + (", ".join(f"{k}: {v}" for k, v in sorted(rej.items())) or "none")
                + ".",
                "",
            ]

    # 6. the copy check for proposer-only arms
    checks = {}
    for a in ("v3_rl", "oracle", "search_llm_budget"):
        rows = (
            [json.loads(x) for x in (M8 / f"{a}.jsonl").read_text(encoding="utf-8").splitlines()]
            if (M8 / f"{a}.jsonl").exists()
            else []
        )
        cc = [r for r in rows if r.get("copy_check") and (r["family"], r["seed"]) in arms.get("v3_none", {})]
        same = sum(r.get("trace_hash") == arms["v3_none"][(r["family"], r["seed"])].get("trace_hash") for r in cc)
        same_status = sum(r["status"] == arms["v3_none"][(r["family"], r["seed"])]["status"] for r in cc)
        checks[a] = {"checked": len(cc), "same_trace": same, "same_status": same_status}
    res["copy_checks"] = checks
    md += [
        "Copy check (episodes where v3 never exhausts a level, run anyway): "
        + "; ".join(
            f"{a}: {c['same_status']}/{c['checked']} same outcome, {c['same_trace']} same trace"
            for a, c in checks.items()
        )
        + ".",
        "",
    ]
    return res, md


def analyse_lofo(path: Path) -> tuple[dict[str, Any], list[str]]:
    if not path.exists():
        return {}, []
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    pols = ["uniform", "sft", "sft_lofo"]
    md = [
        "| Family | Gaps | " + " | ".join(f"{p} first / any" for p in pols) + " | search any |",
        "|---|---|" + "---|" * (len(pols) + 1),
    ]
    res: dict[str, Any] = {"families": {}}
    by_f: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_f[r["family"]].append(r)
    for f, rs in sorted(by_f.items(), key=lambda x: int(x[0][1:])):
        entry = {"gaps": len(rs)}
        cells = []
        for p in pols:
            first = sum(r[p]["first"] for r in rs)
            anyk = sum(r[p]["any"] for r in rs)
            entry[p] = {"first": first, "any": anyk}
            cells.append(f"{first} / {anyk}")
        entry["search_any"] = sum(r["search"]["any"] for r in rs)
        res["families"][f] = entry
        md.append(f"| {f} | {len(rs)} | " + " | ".join(cells) + f" | {entry['search_any']} |")
    n = len(rows)
    tot = {p: {"first": sum(r[p]["first"] for r in rows), "any": sum(r[p]["any"] for r in rows)} for p in pols}
    md.append(
        f"| all | {n} | "
        + " | ".join(f"{tot[p]['first']} / {tot[p]['any']}" for p in pols)
        + f" | {sum(r['search']['any'] for r in rows)} |"
    )
    t_any = mcnemar([r["sft"]["any"] for r in rows], [r["sft_lofo"]["any"] for r in rows])
    t_lofo_uni = mcnemar([r["sft_lofo"]["any"] for r in rows], [r["uniform"]["any"] for r in rows])
    res |= {"gaps": n, "totals": tot, "sft_vs_lofo": t_any.__dict__, "lofo_vs_uniform": t_lofo_uni.__dict__}
    md += [
        "",
        f"Seen vs unseen family (SFT on all families vs SFT without the tested family), any-hit: "
        f"{tot['sft']['any']}/{n} vs {tot['sft_lofo']['any']}/{n}, difference {100 * t_any.diff:+.1f} pp "
        f"(95% CI {100 * t_any.diff_ci[0]:+.1f} to {100 * t_any.diff_ci[1]:+.1f}), exact McNemar p={t_any.p:.2g}. "
        f"Unseen-family SFT vs the untrained policy: {tot['sft_lofo']['any']}/{n} vs {tot['uniform']['any']}/{n}, "
        f"p={t_lofo_uni.p:.2g}.",
        "",
    ]
    return res, md


def analyse_v4(path: Path) -> tuple[dict[str, Any], list[str]]:
    if not path.exists():
        return {}, []
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    by: dict[str, dict[tuple[str, int], dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        by[r["arm"]][(r["family"], r["seed"])] = r
    arms = ["static", "replan", "v3", "v3_reference", "naive"]
    fams = sorted({r["family"] for r in rows})
    keys = sorted(k for k in by["v3"] if all(k in by[a] for a in arms if a in by))
    keys = [k for k in keys if by["v3"][k]["status"] not in ("no_target", "no_impact", "error")]
    md = ["| Family | " + " | ".join(arms) + " | naive unsafe |", "|---|" + "---|" * (len(arms) + 1)]
    res: dict[str, Any] = {"families": {}, "episodes": len(keys)}
    for f in fams:
        ks = [k for k in keys if k[0] == f]
        cells = {a: sum(ok(by[a][k]) for k in ks) for a in arms if a in by}
        unsafe = sum(by["naive"][k]["status"] == "unsafe" for k in ks) if "naive" in by else 0
        res["families"][f] = {"n": len(ks), **cells, "naive_unsafe": unsafe}
        md.append(
            f"| {f} | " + " | ".join(f"{cells[a]}/{len(ks)}" for a in arms if a in by) + f" | {unsafe}/{len(ks)} |"
        )
    inj = Counter()
    for k in keys:
        for a in ("v3", "v3_reference"):
            for x, v in (by[a][k].get("injector") or {}).items():
                inj[x] += v
    rungs = Counter(rep.get("rung") for k in keys for rep in by["v3"][k].get("repairs", []))
    tests = {
        "v3 vs replan": mcnemar([ok(by["v3"][k]) for k in keys], [ok(by["replan"][k]) for k in keys]).__dict__,
        "v3 vs naive": mcnemar([ok(by["v3"][k]) for k in keys], [ok(by["naive"][k]) for k in keys]).__dict__,
    }
    res |= {"injector": dict(inj), "rungs": dict(rungs), "tests": tests}
    n = len(keys)
    md += [
        "",
        f"{n} episodes with an effective disruption. v3 completes {pct(sum(ok(by['v3'][k]) for k in keys), n)}; "
        f"full replanning {pct(sum(ok(by['replan'][k]) for k in keys), n)}; "
        f"no validation {pct(sum(ok(by['naive'][k]) for k in keys), n)}. "
        f"Repairs by rung (v3): {dict(rungs)}. Fault injector over admitted repairs: {inj['built']} corrupted "
        f"proposals, {inj['admitted']} admitted, {inj['matched']}/{inj['expected']} rejected at the expected check. "
        f"v3 vs replanning p={tests['v3 vs replan']['p']:.2g}; v3 vs no validation p={tests['v3 vs naive']['p']:.2g}.",
        "",
    ]
    return res, md


def main() -> None:
    global M8
    ap = argparse.ArgumentParser()
    ap.add_argument("--first-seed", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--dir", type=Path, default=Path("runs/m8"), help="campaign results")
    args = ap.parse_args()
    M8 = args.dir
    M8.mkdir(parents=True, exist_ok=True)
    seeds = range(args.first_seed, args.first_seed + args.seeds)
    m8, md8 = analyse_m8(seeds)
    lofo, mdl = analyse_lofo(Path("runs/rl/lofo_eval.jsonl"))
    v4, md4 = analyse_v4(Path("runs/v4/warehouse.jsonl"))
    out = {"m8": m8, "lofo": lofo, "v4": v4}
    (M8 / "analysis.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    md = [
        "## M8 campaign",
        "",
        *md8,
        "## v3.2 unseen families (leave one family out)",
        "",
        *mdl,
        "## v4 warehouse",
        "",
        *md4,
    ]
    (M8 / "analysis.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
