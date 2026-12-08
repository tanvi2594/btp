"""T0 (nominal bank) under the SimPy engine over a range of seeds: completion, delays,
TSAT compliance, rescheduling and solver time. Used for the milestone reports.

    uv run python scripts/apron_t0_stats.py [--seeds 20] [--repeat-seed 3]

``--repeat-seed`` runs that seed twice and checks the trace hashes match.
"""

from __future__ import annotations

import argparse
import statistics as stats
import time
from collections import Counter

from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.simulation import run_episode
from nshtn.domains.apron.turn_time import ground_times


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--repeat-seed", type=int, default=None)
    args = parser.parse_args()

    cfg = load_apron().cfg
    domain = build_domain(cfg)
    for type_id, g in ground_times(cfg).items():
        minimum = cfg.type(type_id).min_turn_s / 60
        print(
            f"{type_id}: critical-path turn {g.turn_s / 60:.1f} min (minimum turn {minimum:.1f}), "
            f"originate {g.originate_s / 60:.1f} min"
        )

    rows, stops, solve_ms, walls, wall_hits = [], Counter(), [], [], 0
    for seed in range(args.seeds):
        t = time.perf_counter()
        ep = run_episode(cfg, seed, domain=domain)
        walls.append(time.perf_counter() - t)
        m = ep.metrics()
        rows.append(m)
        solves = [e for e in ep.trace.events if e.kind == "schedule"]
        solve_ms += [e.volatile["wall_ms"] for e in solves]
        wall_hits += sum(bool(e.volatile.get("hit_wall_limit")) for e in solves)
        if m["status"] != "completed":
            stops[ep.result.reason.split(":")[0][:60]] += 1
        print(
            f"  seed {seed}: {m['status']:9s} departures={m['departures']:2d} wall={walls[-1]:6.1f}s "
            f"max_solve={max(e.volatile['wall_ms'] for e in solves):7.0f}ms {ep.result.reason[:90]}",
            flush=True,
        )

    done = sum(r["status"] == "completed" for r in rows)
    print(f"completed {done}/{len(rows)}; stops: {dict(stops)}")
    for k in (
        "departures",
        "offblock_delay_median_s",
        "offblock_delay_max_s",
        "late_15min_share",
        "tsat_original_compliance",
        "tsat_updates",
        "slot_revisions",
        "reschedules",
    ):
        v = [r[k] for r in rows]
        print(f"{k:26s} mean {stats.mean(v):8.2f}  min {min(v):8.2f}  max {max(v):8.2f}")
    solve_ms.sort()
    print(
        f"CP-SAT solve ms: median {stats.median(solve_ms):.0f}, p95 {solve_ms[int(0.95 * (len(solve_ms) - 1))]:.0f}, "
        f"max {solve_ms[-1]:.0f}; solves ended by the wall-clock limit: {wall_hits}"
    )
    print(f"episode wall s: median {stats.median(walls):.1f}, max {max(walls):.1f}")
    print("llm calls total:", sum(r["llm_calls"] for r in rows))

    if args.repeat_seed is not None:
        a = run_episode(cfg, args.repeat_seed, domain=domain).trace.trace_hash()
        b = run_episode(cfg, args.repeat_seed, domain=domain).trace.trace_hash()
        print(f"seed {args.repeat_seed} reproducible: {a == b}")


if __name__ == "__main__":
    main()
