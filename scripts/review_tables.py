"""Tables the technical review asks for, from the campaign ledgers (review items A2, B7, B9).

    uv run python scripts/review_tables.py --runs runs/v33_review/test --out runs/v33_review/tables

- validator: the validator on errors that occurred naturally. In the arms without validation
  every proposal is executed and the validator's verdict is recorded beside it (the shadow
  verdict). What followed tells whether the proposal was harmful: a step of it refused at
  dispatch or caught by the lookahead, or the episode ending without completing after it.
  Rejected and harmful is a correct refusal; rejected and harmless a false refusal; admitted and
  harmful a false acceptance. The simulator refuses at dispatch every step whose preconditions or
  rules fail, so no violation is ever executed: harm here means a stop, not an unsafe action.
- traps: trap presentations counted once per bank, trap and proposal (the same trap meets the
  same bank in every arm).
- failures: every bank the complete system did not complete, with what the other arms did.
- cost: median time per part of an episode (nshtn.timing; ledgers of commit 4020b38 on) and the
  LLM's requests, tokens and latency per admitted repair.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

NAIVE = [
    "rl_naive",
    "rl_naive_fix",
    "uniform_naive",
    "uniform_naive_fix",
    "llm_naive",
    "llm_plain_naive",
    "qwen_naive",
    "qwen_plain_naive",
]
COMPARE = ["oracle", "replan", "static", "rl_naive", "llm_rag", "v3_fix"]
LLM_ARMS = ["llm_rag", "llm_plain", "llm_naive", "llm_plain_naive", "chathtn", "qwen_rag", "qwen_naive"]
PARTS = [
    ("plan_initial", "Initial plan"),
    ("htn_plan", "All HTN planning"),
    ("schedule", "CP-SAT scheduling"),
    ("checks", "Validation (checks 1-10)"),
    ("check_8", "of which check 8 (schedule and rest of the plan; check 10 reuses it)"),
    ("recovery", "Recovery (ladder and replanning)"),
    ("prompt_and_retrieval", "Prompt and retrieval"),
    ("llm_fresh", "LLM answers (fresh)"),
]


def load(runs: Path) -> dict[str, list[dict[str, Any]]]:
    out = {}
    for path in sorted(runs.glob("*.jsonl")):
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        out[path.stem] = [r for r in rows if r.get("family") != "T0"]
    return out


def harmful(r: dict[str, Any], i: int) -> bool:
    """Whether the executed proposal ``i`` did harm: a step of it was refused at dispatch or caught
    by the lookahead, the same task stopped again (the repair did not accomplish it), or it was
    the last proposal executed and the episode did not complete."""
    repairs = r.get("repairs", [])
    # the next record about a gap (a replanning record in between, such as a new branch after the
    # lookahead, names none)
    nxt = next((x for x in repairs[i + 1 :] if x.get("gap_task") is not None or x.get("repair_step_failed")), None)
    if nxt is not None and (nxt.get("repair_step_failed") or nxt.get("gap_task") == repairs[i].get("gap_task")):
        return True
    later = any(x.get("gated") for x in repairs[i + 1 :])
    return not later and r.get("status") != "completed"


def validator(arms: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    res: dict[str, Any] = {}
    for arm in NAIVE:
        if arm not in arms:
            continue
        m: Counter[str] = Counter()
        by_check: Counter[str] = Counter()
        refused_dispatch = caught_lookahead = 0
        for r in arms[arm]:
            for i, x in enumerate(r.get("repairs", [])):
                if x.get("repair_step_failed"):
                    if x.get("repair_step_stage") == "dispatch":
                        refused_dispatch += 1
                    else:
                        caught_lookahead += 1
                if not x.get("gated"):
                    continue
                rejected = x.get("shadow") is not None
                bad = harmful(r, i)
                m[("rejected" if rejected else "admitted") + "/" + ("harmful" if bad else "harmless")] += 1
                if rejected:
                    by_check[f"check {x['shadow']}" + (" (harmful)" if bad else " (harmless)")] += 1
        n = sum(m.values())
        res[arm] = {
            "proposals": n,
            "confusion": dict(m),
            "false_refusal_rate": _rate(m["rejected/harmless"], m["rejected/harmless"] + m["admitted/harmless"]),
            "false_acceptance_rate": _rate(m["admitted/harmful"], m["admitted/harmful"] + m["rejected/harmful"]),
            "rejections_by_check": dict(sorted(by_check.items())),
            "repair_steps_refused_at_dispatch": refused_dispatch,
            "repair_steps_caught_by_lookahead": caught_lookahead,
            "executed_violations": 0,
        }
    return res


def _rate(k: int, n: int) -> str:
    return f"{k}/{n}" + (f" ({100 * k / n:.0f}%)" if n else "")


def traps(arms: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Each planted trap counted once per (bank, trap, proposal) over all arms that showed it to
    the validator: refused in every arm, and at the check it was written for in every arm; the
    presentations that some arm admitted are listed with their arm."""
    shown: dict[tuple[str, int, str, str], list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for arm, rows in arms.items():
        for r in rows:
            for t in r.get("traps") or []:
                if not t.get("bound"):  # the trap does not apply at this gap and was not shown
                    continue
                key = (r["family"], r["seed"], t["trap"], json.dumps(t.get("proposal"), sort_keys=True))
                shown[key].append((arm, t))
    by_trap: dict[str, Counter[str]] = defaultdict(Counter)
    admitted: Counter[str] = Counter()
    for (fam, seed, name, _), seen in shown.items():
        mine = by_trap[f"{fam} {name}"]
        mine["unique"] += 1
        mine["caught"] += all(t.get("check") is not None for _, t in seen)
        mine["at expected check"] += all(t.get("check") == t.get("expected") for _, t in seen)
        for arm, t in seen:
            if t.get("check") is None:
                admitted[f"{arm} {fam}/{seed} {name}"] += 1
    return {
        "presentations": sum(len(v) for v in shown.values()),
        "unique": len(shown),
        "caught": sum(v["caught"] for v in by_trap.values()),
        "caught_at_expected_check": sum(v["at expected check"] for v in by_trap.values()),
        "median_arms_per_unique": st.median(len({a for a, _ in v}) for v in shown.values()) if shown else 0,
        "admitted_presentations": dict(sorted(admitted.items())),
        "by_trap": {k: dict(v) for k, v in sorted(by_trap.items())},
    }


def failures(arms: dict[str, list[dict[str, Any]]], arm: str) -> list[dict[str, Any]]:
    index = {a: {(r["family"], r["seed"]): r for r in rows} for a, rows in arms.items()}
    out = []
    for r in sorted(arms.get(arm, []), key=lambda r: (r["family"], r["seed"])):
        if r.get("status") == "completed":
            continue
        m = r.get("metrics") or {}
        checks = Counter(c for x in r.get("repairs", []) for c in x.get("rejections", []))
        last = r.get("repairs", [])[-1] if r.get("repairs") else {}
        out.append(
            {
                "bank": f"{r['family']}/{r['seed']}",
                "status": r.get("status"),
                "target": r.get("target"),
                "flights_in_time": f"{m.get('departed_in_time', '-')}/{m.get('departures', '-')}",
                "stopped_at": last.get("gap_task"),
                "repairs": len(r.get("repairs", [])),
                "rejected_by_check": dict(sorted((str(k), v) for k, v in checks.items() if k is not None)),
                "reason": (r.get("reason") or "")[:300],
                "others": {
                    a: (
                        index[a][(r["family"], r["seed"])].get("status")
                        if (r["family"], r["seed"]) in index[a]
                        else None
                    )
                    for a in COMPARE
                    if a in index and a != arm
                },
            }
        )
    return out


def cost(arms: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    res: dict[str, Any] = {}
    for arm, rows in arms.items():
        timed = [r for r in rows if r.get("timings")]
        if not timed:
            continue
        per_family: dict[str, dict[str, Any]] = {}
        for fam in sorted({r["family"] for r in timed}, key=lambda f: int(f[1:]) if f[1:].isdigit() else 99):
            mine = [r for r in timed if r["family"] == fam]
            row: dict[str, Any] = {"episodes": len(mine), "episode_s": round(st.median(r["wall_s"] for r in mine), 1)}
            for key, _ in PARTS:
                vals = [_part(r, key) for r in mine]
                row[key] = round(st.median(vals), 2)
            per_family[fam] = row
        res[arm] = per_family
    for arm in LLM_ARMS:
        rows = arms.get(arm)
        if not rows:
            continue
        admitted = sum(
            1
            for r in rows
            for x in r.get("repairs", [])
            if x.get("rung") == "proposer" and x.get("status") == "admitted"
        )
        calls = sum(r.get("llm_calls") or 0 for r in rows)
        tokens = sum(_tokens(r.get("llm_tokens")) for r in rows)
        latency = sum(r.get("llm_latency_s") or 0 for r in rows)
        res.setdefault("llm", {})[arm] = {
            "episodes": len(rows),
            "episodes_asking": sum(1 for r in rows if r.get("llm_calls")),
            "requests": calls,
            "admitted_repairs": admitted,
            "tokens": tokens,
            "tokens_per_admitted_repair": round(tokens / admitted) if admitted else None,
            "latency_s_per_request": round(latency / calls, 1) if calls else None,
            "stored_answer_hits": sum(r.get("llm_cache_hits") or 0 for r in rows),
            "http_attempts": sum(r.get("llm_http_attempts") or 0 for r in rows) or None,
        }
    return res


def _tokens(x: Any) -> int:
    """Prompt and completion tokens: a pair in the ledgers, or one number."""
    return int(sum(x)) if isinstance(x, list | tuple) else int(x or 0)


def _part(r: dict[str, Any], key: str) -> float:
    t = r.get("timings") or {}
    if key == "checks":
        return sum(v[0] for k, v in t.items() if k.startswith("check_"))
    return t.get(key, [0.0, 0])[0]


def repeats(dirs: list[str], arm: str = "llm_rag") -> dict[str, Any]:
    """Independent fresh runs of one LLM arm (each its own empty answer store): completion and
    flights per run, their mean and SD, how often the runs admit the same repair on a bank, and
    the requests, tokens, latency, served model and dates read from each run's stored answers."""
    runs: dict[str, dict[tuple[str, int], dict[str, Any]]] = {}
    meta: dict[str, dict[str, Any]] = {}
    for d in dirs:
        path = Path(d) / f"{arm}.jsonl"
        if not path.exists():
            continue
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        runs[d] = {(r["family"], r["seed"]): r for r in rows if r["family"] in ("T5", "T6")}
        answers = [json.loads(f.read_text(encoding="utf-8")) for f in (Path(d) / "llm_cache" / arm).rglob("*.json")]
        meta[d] = {
            "served_models": sorted({a.get("served_model") or "?" for a in answers}),
            "first_asked": min((a.get("asked_at", "") for a in answers), default=None),
            "last_asked": max((a.get("asked_at", "") for a in answers), default=None),
            "stored_answers": len(answers),
        }
    if not runs:
        return {}
    # the independent repeats are compared on the banks they all ran (a bank without an initial
    # plan is not a bank); the main campaign run, where present, is checked against them
    repeat = [d for d in runs if not d.rstrip("/").endswith("test")]
    repeat = repeat if len(repeat) >= 2 else list(runs)
    common = sorted(
        k for k in set.intersection(*(set(runs[d]) for d in repeat)) if runs[repeat[0]][k].get("status") != "error"
    )
    per_run = {}
    for d, rows in runs.items():
        mine = [rows[k] for k in common if k in rows]
        per_run[d] = {
            "episodes": len(mine),
            "completed": sum(r.get("status") == "completed" for r in mine),
            "flights_in_time": sum((r.get("metrics") or {}).get("departed_in_time") or 0 for r in mine),
            "requests": sum(r.get("llm_calls") or 0 for r in mine),
            "tokens": sum(_tokens(r.get("llm_tokens")) for r in mine),
            "latency_s_per_request": round(
                sum(r.get("llm_latency_s") or 0 for r in mine) / max(1, sum(r.get("llm_calls") or 0 for r in mine)), 1
            ),
            **meta[d],
        }

    def admitted(r: dict[str, Any]) -> tuple[tuple[str, ...], ...]:
        return tuple(
            tuple(x.get("repair", []))
            for x in r.get("repairs", [])
            if x.get("rung") == "proposer" and x.get("status") == "admitted"
        )

    same_outcome = sum(len({runs[d][k].get("status") for d in repeat}) == 1 for k in common)
    same_repairs = sum(len({admitted(runs[d][k]) for d in repeat}) == 1 for k in common)
    main = {}
    for d in runs:
        if d in repeat:
            continue
        mine = [k for k in common if k in runs[d]]
        main[d] = {
            "banks": len(mine),
            "same_outcome": sum(runs[d][k].get("status") == runs[repeat[0]][k].get("status") for k in mine),
            "same_admitted_repairs": sum(admitted(runs[d][k]) == admitted(runs[repeat[0]][k]) for k in mine),
        }
    completed = [per_run[d]["completed"] for d in repeat]
    flights = [per_run[d]["flights_in_time"] for d in repeat]
    return {
        "arm": arm,
        "banks": len(common),
        "repeats": repeat,
        "runs": per_run,
        "completed_mean": round(st.mean(completed), 2),
        "completed_sd": round(st.stdev(completed), 2) if len(completed) > 1 else 0.0,
        "flights_mean": round(st.mean(flights), 1),
        "flights_sd": round(st.stdev(flights), 1) if len(flights) > 1 else 0.0,
        "banks_same_outcome_in_all_runs": same_outcome,
        "banks_same_admitted_repairs_in_all_runs": same_repairs,
        "main_run_against_repeats": main,
    }


def lofo_llm(path: Path) -> dict[str, Any]:
    """Unseen families (review A3, PLAN.md A76): on the same live gaps of each held-out family,
    the policy trained on all families, the policy trained without the family, bounded search and
    the LLM whose memory leaves the family out; up to four proposals each for the comparison, and
    the LLM as a fallback after the held-out policy."""
    from nshtn.analysis.stats import mcnemar, seed_paired_binary

    if not path.exists():
        return {}
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    rows = [r for r in rows if "llm" in r]

    def within(r: dict[str, Any], who: str, k: int) -> bool:
        d = r[who]
        return bool(d.get("any")) and (d.get("hit_at") or 1) <= k

    fams = sorted({r["family"] for r in rows}, key=lambda f: int(f[1:]))
    table = {}
    for fam in [*fams, "all"]:
        mine = [r for r in rows if fam in ("all", r["family"])]
        table[fam] = {
            "gaps": len(mine),
            "policy_seen": sum(within(r, "sft", 8) for r in mine),
            "policy_held_out": sum(within(r, "sft_lofo", 8) for r in mine),
            "policy_held_out_within_4": sum(within(r, "sft_lofo", 4) for r in mine),
            "policy_held_out_first": sum(bool(r["sft_lofo"].get("first")) for r in mine),
            "search": sum(bool(r["search"].get("any")) for r in mine),
            "llm_within_4": sum(within(r, "llm", 4) for r in mine),
            "llm_first": sum(bool(r["llm"].get("first")) for r in mine),
            "held_out_then_llm": sum(within(r, "sft_lofo", 8) or within(r, "llm", 4) for r in mine),
        }
    llm = [within(r, "llm", 4) for r in rows]
    pol = [within(r, "sft_lofo", 4) for r in rows]
    test = mcnemar(llm, pol)
    episodes = {(r["family"], r["seed"]) for r in rows}
    by_seed = seed_paired_binary([r["seed"] for r in rows], llm, pol) if rows else None
    failures: Counter[str] = Counter()
    for r in rows:
        if not within(r, "llm", 4):
            checks = [c for c in r["llm"].get("checks", []) if c is not None]
            failures[
                "no answer"
                if r["llm"].get("unavailable")
                else f"rejected, last by check {checks[-1]}"
                if checks
                else "?"
            ] += 1
    return {
        "families": table,
        "llm_vs_held_out_policy_within_4": {
            "llm_only": test.a_only,
            "policy_only": test.b_only,
            "both": test.both,
            "neither": test.neither,
            "p_exact_mcnemar": test.p,
            "episodes": len(episodes),
            "seed_level": by_seed,  # 5 development seeds: the smallest possible p is 2/2^5
        },
        "llm_failures": dict(failures),
        "llm_tokens": sum(r["llm"].get("tokens", 0) for r in rows),
        "llm_requests": sum(r["llm"].get("calls", 0) for r in rows),
        "llm_seconds_median": round(st.median(r["llm"]["ms"] for r in rows) / 1000, 1) if rows else None,
    }


def markdown(res: dict[str, Any]) -> str:
    out = ["# Review tables", ""]
    out += ["## Validator on naturally occurring errors (arms without validation)", ""]
    out += [
        "| Arm | Proposals | Rejected, harmful | Rejected, harmless | Admitted, harmful | Admitted, harmless | "
        "False refusals | False acceptances | Refused at dispatch | Caught by lookahead | Executed violations |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for arm, d in res["validator"].items():
        c = d["confusion"]
        out.append(
            f"| {arm} | {d['proposals']} | {c.get('rejected/harmful', 0)} | {c.get('rejected/harmless', 0)} | "
            f"{c.get('admitted/harmful', 0)} | {c.get('admitted/harmless', 0)} | {d['false_refusal_rate']} | "
            f"{d['false_acceptance_rate']} | {d['repair_steps_refused_at_dispatch']} | "
            f"{d['repair_steps_caught_by_lookahead']} | {d['executed_violations']} |"
        )
    out += ["", "Shadow rejections by check:", ""]
    for arm, d in res["validator"].items():
        out.append(f"- {arm}: {d['rejections_by_check']}")
    t = res["traps"]
    out += [
        "",
        "## Traps, each counted once",
        "",
        f"{t['presentations']} presentations in all arms are {t['unique']} distinct (bank, trap, proposal); "
        f"{t['caught']} of them refused in every arm, {t['caught_at_expected_check']} at the expected check "
        f"in every arm (each met in a median of {t['median_arms_per_unique']} arms). Presentations admitted: "
        f"{t['admitted_presentations'] or 'none'}.",
        "",
        "| Family and trap | Distinct | Refused | At expected check |",
        "|---|---|---|---|",
    ]
    for k, v in t["by_trap"].items():
        out.append(f"| {k} | {v['unique']} | {v['caught']} | {v['at expected check']} |")
    for arm, rows in res["failures"].items():
        out += ["", f"## Banks {arm} did not complete", ""]
        out += [
            "| Bank | Target | Flights in time | Stopped at | Repairs | Rejected by check | Other arms | Reason |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for f in rows:
            others = ", ".join(f"{a} {s}" for a, s in f["others"].items() if s)
            out.append(
                f"| {f['bank']} | {f['target']} | {f['flights_in_time']} | {f['stopped_at']} | {f['repairs']} | "
                f"{f['rejected_by_check']} | {others} | {f['reason'][:160]} |"
            )
    if res["cost"]:
        out += ["", "## Cost per episode (median seconds; wall clock)", ""]
        for arm, fams in res["cost"].items():
            if arm == "llm":
                continue
            out += [f"### {arm}", ""]
            out += ["| Family | Episodes | Episode | " + " | ".join(n for _, n in PARTS) + " |"]
            out += ["|---" * (3 + len(PARTS)) + "|"]
            for fam, d in fams.items():
                out.append(
                    f"| {fam} | {d['episodes']} | {d['episode_s']} | " + " | ".join(str(d[k]) for k, _ in PARTS) + " |"
                )
            out.append("")
        if "llm" in res["cost"]:
            out += ["### LLM use", ""]
            out += [
                "| Arm | Episodes | Asking | Requests | Admitted repairs | Tokens | Tokens per admitted repair | "
                "Latency per request (s) |",
                "|---|---|---|---|---|---|---|---|",
            ]
            for arm, d in res["cost"]["llm"].items():
                out.append(
                    f"| {arm} | {d['episodes']} | {d['episodes_asking']} | {d['requests']} | {d['admitted_repairs']} | "
                    f"{d['tokens']} | {d['tokens_per_admitted_repair']} | {d['latency_s_per_request']} |"
                )
    lo = res.get("lofo_llm") or {}
    if lo:
        out += ["", "## Unseen families: the same gaps, policy against LLM", ""]
        out += [
            "| Held-out family | Gaps | Policy, family seen | Policy, held out | held out, within 4 | "
            "held out, first | Search | LLM, within 4 | LLM, first | Held-out policy, then LLM |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for fam, d in lo["families"].items():
            out.append(
                f"| {fam} | {d['gaps']} | {d['policy_seen']} | {d['policy_held_out']} | "
                f"{d['policy_held_out_within_4']} | {d['policy_held_out_first']} | {d['search']} | "
                f"{d['llm_within_4']} | {d['llm_first']} | {d['held_out_then_llm']} |"
            )
        m = lo["llm_vs_held_out_policy_within_4"]
        out += [
            "",
            f"Within four proposals: LLM only {m['llm_only']}, held-out policy only {m['policy_only']}, both "
            f"{m['both']}, neither {m['neither']} (exact McNemar p = {m['p_exact_mcnemar']:.2g}). LLM failures: "
            f"{lo['llm_failures']}. {lo['llm_requests']} requests, {lo['llm_tokens']} tokens, median "
            f"{lo['llm_seconds_median']} s per gap.",
        ]
    rep = res.get("repeats") or {}
    if rep:
        out += ["", f"## Fresh repeats of {rep['arm']} on T5 and T6 ({rep['banks']} banks)", ""]
        out += [
            "| Run | Completed | Flights in time | Requests | Tokens | Latency per request (s) | Served model "
            "| Asked (UTC) |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for d, v in rep["runs"].items():
            out.append(
                f"| {d} | {v['completed']}/{v['episodes']} | {v['flights_in_time']} | {v['requests']} | "
                f"{v['tokens']} | "
                f"{v['latency_s_per_request']} | {', '.join(v['served_models'])} | "
                f"{(v['first_asked'] or '')[:16]} to {(v['last_asked'] or '')[:16]} |"
            )
        out += [
            "",
            f"Completed: mean {rep['completed_mean']}, SD {rep['completed_sd']}; flights in time: mean "
            f"{rep['flights_mean']}, SD {rep['flights_sd']}. Same outcome in every run on "
            f"{rep['banks_same_outcome_in_all_runs']} of {rep['banks']} banks; the same admitted repairs on "
            f"{rep['banks_same_admitted_repairs_in_all_runs']} (repeats: {', '.join(rep['repeats'])}). "
            f"Main run against the repeats: {rep['main_run_against_repeats'] or 'not compared'}.",
        ]
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", default=["runs/v33_review/test"])
    ap.add_argument("--out", default="runs/v33_review/tables")
    ap.add_argument("--fail-arms", nargs="+", default=["v3", "v3_fix"])
    ap.add_argument(
        "--repeat-dirs",
        nargs="+",
        default=["runs/v33_review/test", *(f"runs/v33_review/repeat_{k}" for k in (1, 2, 3))],
        help="fresh runs of the primary LLM arm, each with its own answer store",
    )
    ap.add_argument("--lofo", default="runs/v33_review/lofo_llm/rows.jsonl")
    args = ap.parse_args()
    arms: dict[str, list[dict[str, Any]]] = {}
    for d in args.runs:
        for arm, rows in load(Path(d)).items():
            arms.setdefault(arm, []).extend(rows)
    res = {
        "runs": args.runs,
        "validator": validator(arms),
        "traps": traps(arms),
        "failures": {a: failures(arms, a) for a in args.fail_arms if a in arms},
        "cost": cost(arms),
        "repeats": repeats(args.repeat_dirs),
        "lofo_llm": lofo_llm(Path(args.lofo)),
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "review_tables.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    (out / "review_tables.md").write_text(markdown(res), encoding="utf-8")
    print(markdown(res))


if __name__ == "__main__":
    main()
