"""Throughput of the complete CPU system under three schedulers (runs/m8/tp_*.jsonl).

The same banks (T0 undisturbed, T1-T10 disrupted; seeds 20-39) are run with the CP-SAT
scheduler (the system), first-come-first-served dispatch, and the planner's own units
dispatched as early as possible (nshtn.schedule.dispatch). Everything else, planner,
repair ladder and validator, is the same; the validator's deadline check uses whichever
scheduler the arm uses.

    uv run python scripts/throughput_analyse.py            # writes runs/m8/throughput_sched.json

Per arm: banks completed (every departure pushed back), departures out, departures out by
their off-block deadline (C10), departures within 15 minutes of their target off-block
time, off-block delay, the last off-block of the bank, and the time spent scheduling.
Paired against CP-SAT: completion (exact McNemar), departures per bank (Wilcoxon), and,
on the banks both arms complete, delay and last off-block (Wilcoxon). Holm over the tests.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from nshtn.analysis.stats import holm, mcnemar, wilcoxon, wilson

M8 = Path("runs/m8")
ARMS = {
    "tp_cpsat": "CP-SAT (the system)",
    "tp_fcfs": "First come, first served",
    "tp_planner": "Planner's units, as early as possible",
}
SEEDS = range(20, 40)
DISRUPTED = [f"T{i}" for i in range(1, 11)]


def load(arm: str) -> dict[tuple[str, int], dict[str, Any]]:
    out: dict[tuple[str, int], dict[str, Any]] = {}
    path = M8 / f"{arm}.jsonl"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r["seed"] in SEEDS:
                out[(r["family"], r["seed"])] = r
    return out


def ok(r: dict[str, Any] | None) -> bool:
    if not r or r.get("status") != "completed":
        return False
    m = r.get("metrics") or {}
    return m.get("departed") == m.get("departures")


def m(r: dict[str, Any] | None, key: str, default: float = 0.0) -> float:
    return float(((r or {}).get("metrics") or {}).get(key, default))


def summarise(rows: dict[str, dict[tuple[str, int], dict[str, Any]]], keys: list[tuple[str, int]]) -> dict[str, Any]:
    arms: dict[str, Any] = {}
    for arm, rs in rows.items():
        sel = [rs.get(k) for k in keys]
        n = len(keys)
        done = sum(ok(r) for r in sel)
        scheduled = sum(m(r, "departures") for r in sel)
        departed = sum(m(r, "departed") for r in sel)
        # flights failed at the off-block deadline (C10): exact; "departed by the deadline"
        # is not, as a waived flight may or may not push back before the episode stops
        c10 = sum(len((r.get("metrics") or {}).get("c10_failed") or []) for r in sel if r)
        on_time = sum(m(r, "on_time_share") * m(r, "departures") for r in sel)
        delays = [m(r, "offblock_delay_mean_s") / 60 for r in sel if r and m(r, "departed") > 0]
        cpu = [m(r, "schedule_cpu_s") for r in sel if r]
        wall = [float(r.get("wall_s", 0)) for r in sel if r]
        arms[arm] = {
            "n": n,
            "missing": sum(r is None for r in sel),
            "completed": done,
            "completed_ci": wilson(done, n),
            "scheduled": int(scheduled),
            "departed": int(departed),
            "c10_failed": c10,
            "on_time_15": round(on_time),
            "mean_delay_min_median": statistics.median(delays) if delays else None,
            "schedule_cpu_s_median": statistics.median(cpu) if cpu else None,
            "schedule_share_of_wall": (sum(cpu) / sum(wall)) if wall and sum(wall) else None,
            "wall_s_median": statistics.median(wall) if wall else None,
        }
    return arms


def paired(
    rows: dict[str, dict[tuple[str, int], dict[str, Any]]], keys: list[tuple[str, int]], arm: str
) -> dict[str, Any]:
    base, other = rows["tp_cpsat"], rows[arm]
    ks = [k for k in keys if k in base and k in other]
    comp = mcnemar([ok(base[k]) for k in ks], [ok(other[k]) for k in ks])
    dep = wilcoxon([m(base[k], "departed") - m(other[k], "departed") for k in ks])
    both = [k for k in ks if ok(base[k]) and ok(other[k])]
    delay = wilcoxon(
        [m(base[k], "offblock_delay_mean_s") / 60 - m(other[k], "offblock_delay_mean_s") / 60 for k in both]
    )
    last = wilcoxon([m(base[k], "last_offblock_s") / 60 - m(other[k], "last_offblock_s") / 60 for k in both])
    return {
        "pairs": len(ks),
        "completion": {
            "cpsat_only": comp.a_only,
            "other_only": comp.b_only,
            "diff": comp.diff,
            "diff_ci": comp.diff_ci,
            "p": comp.p,
        },
        "departed": {
            "mean_diff": statistics.mean(m(base[k], "departed") - m(other[k], "departed") for k in ks) if ks else 0.0,
            "cpsat_more": sum(m(base[k], "departed") > m(other[k], "departed") for k in ks),
            "cpsat_fewer": sum(m(base[k], "departed") < m(other[k], "departed") for k in ks),
            "p": dep.p,
        },
        "both_complete": len(both),
        "delay_min": {
            "median_cpsat": statistics.median(m(base[k], "offblock_delay_mean_s") / 60 for k in both) if both else None,
            "median_other": statistics.median(m(other[k], "offblock_delay_mean_s") / 60 for k in both)
            if both
            else None,
            "median_diff": delay.median_diff,
            "p": delay.p,
        },
        "last_offblock_min": {
            "median_cpsat": statistics.median(m(base[k], "last_offblock_s") / 60 for k in both) if both else None,
            "median_other": statistics.median(m(other[k], "last_offblock_s") / 60 for k in both) if both else None,
            "median_diff": last.median_diff,
            "p": last.p,
        },
    }


def stop_reason(r: dict[str, Any]) -> str:
    """Why a bank did not complete, in four kinds."""
    if ok(r):
        return "completed"
    why = r.get("reason", "")
    if "INFEASIBLE" in why:
        return "no feasible schedule"
    if "still breaks a timing rule" in why:
        return "pushback breaks a timing rule"  # TSAT window, slot or off-block deadline
    if "no admissible repair" in why:
        return "no admissible repair"
    return "other"


def reasons(
    rows: dict[str, dict[tuple[str, int], dict[str, Any]]], keys: list[tuple[str, int]]
) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for arm, rs in rows.items():
        c: dict[str, int] = {}
        for k in keys:
            if k in rs:
                why = stop_reason(rs[k])
                c[why] = c.get(why, 0) + 1
        out[arm] = c
    return out


def determinism(rows: dict[str, dict[tuple[str, int], dict[str, Any]]]) -> dict[str, Any]:
    """tp_cpsat on T1-T10 is the configuration of M8's v3_learned_rl: same traces?"""
    ref = load("v3_learned_rl")
    ks = [k for k in rows["tp_cpsat"] if k in ref and k[0] != "T0"]
    differ = [k for k in ks if rows["tp_cpsat"][k].get("trace_hash") != ref[k].get("trace_hash")]
    same_status = sum(rows["tp_cpsat"][k].get("status") == ref[k].get("status") for k in ks)
    return {
        "checked": len(ks),
        "same_trace": len(ks) - len(differ),
        "same_status": same_status,
        "differ": [f"{f}/{s}" for f, s in differ],
    }


def main() -> None:
    rows = {arm: load(arm) for arm in ARMS}
    res: dict[str, Any] = {"arms": ARMS}
    for scope, fams in (("undisturbed", ["T0"]), ("disrupted", DISRUPTED)):
        keys = [(f, s) for f in fams for s in SEEDS]
        res[scope] = {
            "summary": summarise(rows, keys),
            "vs_cpsat": {a: paired(rows, keys, a) for a in ARMS if a != "tp_cpsat"},
            "reasons": reasons(rows, keys),
        }
    ps = {
        f"{scope}/{a}/{what}": res[scope]["vs_cpsat"][a][what]["p"]
        for scope in ("undisturbed", "disrupted")
        for a in ARMS
        if a != "tp_cpsat"
        for what in ("completion", "departed")
    }
    res["holm"] = holm(ps)
    res["determinism"] = determinism(rows)
    out = M8 / "throughput_sched.json"
    out.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2)[:6000])
    print("wrote", out)


if __name__ == "__main__":
    main()
