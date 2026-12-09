"""M8: the paired evaluation campaign (baselines, ablations and the system on fresh seeds).

Every arm runs the same (family, seed) instances, so outcomes are paired. Seeds 20 and
up were never used for recording, memory, learned methods or RL training (those used 5-19).

    uv run python scripts/m8.py run --workers 10                 # default arms, seeds 20-39, resumable
    uv run python scripts/m8.py run --arms v3_none static --seeds 5
    uv run python scripts/m8.py list

Results: runs/m8/<arm>.jsonl, one line per episode (as scripts/apron_families.py writes
them, plus the arm's name). The analysis is scripts/m8_analyse.py.
"""

from __future__ import annotations

import argparse
import heapq
import json
import sys
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from apron_families import run_one

OUT = Path("runs/m8")
FAMILIES = [f"T{i}" for i in range(1, 11)]
SFT_GRPO = "runs/rl/grpo_sft.npz"
LEARNED = "runs/memory/learned_methods.pkl"
# the LLM's mean latency per call in the live run (about 2 s); 4 calls per level as for the LLM
LLM_BUDGET = {"node_budget": 50_000, "wall_s": 2.5}

# name -> (proposer, options, families or None for T1-T10, what it is)
ARMS: dict[str, tuple[str, dict[str, Any], list[str] | None, str]] = {
    "t0": ("none", {}, ["T0"], "undisturbed bank: which instances can be flown at all"),
    "static": ("none", {"mode": "static"}, None, "baseline: static HTN execution, no recovery"),
    "replan": ("none", {"mode": "replan"}, None, "baseline: full replanning of the bank with the encoded library"),
    "v3_none": ("none", {}, None, "v3 symbolic: encoded alternatives, planner, reschedule, search; no proposer"),
    "v3_learned_rl": (
        "rl",
        {"weights": SFT_GRPO, "learned": LEARNED},
        None,
        "v3 complete on the CPU: learned methods at rung 2, RL-1 (SFT+GRPO) on the last rung",
    ),
    "v3_rl": ("rl", {"weights": SFT_GRPO}, None, "v3 with RL-1 (SFT+GRPO) on the last rung"),
    "naive_rl": (
        "rl",
        {"weights": SFT_GRPO, "naive": True},
        None,
        "ablation: RL-1's first proposal executed without validation",
    ),
    "v3_learned": ("none", {"learned": LEARNED}, None, "v3 with learned methods, no proposer"),
    "v3_uniform": ("rl", {"weights": "uniform"}, None, "v3 with an untrained (uniform) policy on the last rung"),
    "naive_uniform": (
        "rl",
        {"weights": "uniform", "naive": True},
        None,
        "ablation: an untrained policy's first proposal executed without validation",
    ),
    "search_llm_budget": (
        "search_budget",
        {"search_budget": LLM_BUDGET},
        None,
        "H5: search over the whole library at the LLM's time per call, on the last rung",
    ),
    "oracle": ("reference", {}, None, "upper bound: exhaustive reference proposer on the last rung"),
    # throughput: the complete CPU system under three schedulers, on T0 and T1-T10
    "tp_cpsat": (
        "rl",
        {"weights": SFT_GRPO, "learned": LEARNED},
        ["T0", *FAMILIES],
        "throughput: the complete CPU system with CP-SAT (as v3_learned_rl, plus T0)",
    ),
    "tp_fcfs": (
        "rl",
        {"weights": SFT_GRPO, "learned": LEARNED, "schedule": "fcfs"},
        ["T0", *FAMILIES],
        "throughput: the complete CPU system with first-come-first-served dispatch",
    ),
    "tp_planner": (
        "rl",
        {"weights": SFT_GRPO, "learned": LEARNED, "schedule": "planner"},
        ["T0", *FAMILIES],
        "throughput: the complete CPU system with the planner's units, dispatched as early as possible",
    ),
}


# Arms that differ from v3_none only by the proposer on the last rung. Where v3_none never
# exhausts a ladder level, the proposer is never called and the episode is the same
# (same seed, same code path): those rows are copied from v3_none (copied: true), and a
# few are run anyway to check the copy (trace hashes must match).
PROPOSER_ONLY = {"v3_rl", "v3_uniform", "search_llm_budget", "oracle"}
DEFAULT_ARMS = [
    "t0",
    "v3_none",
    "replan",
    "v3_learned_rl",
    "naive_rl",
    "static",
    "v3_rl",
    "oracle",
    "search_llm_budget",
]


def reaches_proposer(row: dict[str, Any]) -> bool:
    """Did some ladder level run out of rungs (a proposer would have been called)?"""
    if row.get("status") == "error":
        return True
    return any(
        (r.get("level") or 0) > 0 or (r.get("status") == "stopped" and r.get("gap_task"))
        for r in row.get("repairs", [])
    )


def _rows(path: Path) -> dict[tuple[str, int], dict[str, Any]]:
    out: dict[tuple[str, int], dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            out[(r["family"], r["seed"])] = r
    return out


def _done(path: Path) -> set[tuple[str, int]]:
    return set(_rows(path))


def _job(arm: str, family: str, seed: int) -> dict[str, Any]:
    proposer, opts, _, _ = ARMS[arm]
    row = run_one(family, seed, proposer, None, None, dict(opts))
    row["arm"] = arm
    return row


def _write(row: dict[str, Any]) -> None:
    with (OUT / f"{row['arm']}.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def cmd_run(args: argparse.Namespace) -> None:
    """Seed-major order (every arm of seed 20, then seed 21, ...), so that a campaign
    stopped early still holds complete pairs. Proposer-only arms are queued as soon as
    the v3_none episode they depend on is known."""
    OUT.mkdir(parents=True, exist_ok=True)
    arms = args.arms or DEFAULT_ARMS
    prio = {a: i for i, a in enumerate(arms)}
    seeds = list(range(args.first_seed, args.first_seed + args.seeds))
    base = _rows(OUT / "v3_none.jsonl")
    queue: list[tuple[int, int, str, str]] = []  # (seed, arm priority, family, arm)
    checks: dict[str, int] = {
        a: len([r for r in _rows(OUT / f"{a}.jsonl").values() if r.get("copy_check")]) for a in arms
    }

    def enqueue_dependent(family: str, seed: int, row: dict[str, Any], only: str | None = None) -> None:
        for arm in arms:
            if (only and arm != only) or arm not in PROPOSER_ONLY or (family, seed) in _done(OUT / f"{arm}.jsonl"):
                continue
            if reaches_proposer(row):
                heapq.heappush(queue, (seed, prio[arm], family, arm))
            elif checks[arm] < args.check_copies:
                checks[arm] += 1
                heapq.heappush(queue, (seed, prio[arm], family, arm + "#check"))
            else:
                _write({**row, "arm": arm, "copied": True})

    for arm in arms:
        done = _done(OUT / f"{arm}.jsonl")
        families = ARMS[arm][2] or args.families or FAMILIES
        for f in families:
            for s in seeds:
                if (f, s) in done:
                    continue
                if arm in PROPOSER_ONLY:
                    if (f, s) in base:
                        enqueue_dependent(f, s, base[(f, s)], only=arm)  # once per arm on a resume
                    continue  # queued when v3_none finishes this episode
                heapq.heappush(queue, (s, prio[arm], f, arm))
    print(f"{len(queue)} episodes queued over {len(arms)} arm(s) with {args.workers} workers", flush=True)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        running: dict[Any, tuple[str, str, int]] = {}
        while queue or running:
            while queue and len(running) < args.workers:
                seed, _, family, tag = heapq.heappop(queue)
                arm = tag.split("#")[0]
                running[pool.submit(_job, arm, family, seed)] = (tag, family, seed)
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for fut in finished:
                tag, family, seed = running.pop(fut)
                arm = tag.split("#")[0]
                try:
                    row = fut.result()
                except BrokenProcessPool:
                    raise  # the campaign was stopped: write nothing, a rerun resumes
                except Exception as exc:  # a failed episode: record it, keep the campaign going
                    row = {"arm": arm, "family": family, "seed": seed, "status": "error", "reason": repr(exc)[:400]}
                if tag.endswith("#check"):
                    row["copy_check"] = True
                _write(row)
                print(tag, family, seed, row["status"], row.get("wall_s", ""), row.get("reason", "")[:100], flush=True)
                if arm == "v3_none":
                    enqueue_dependent(family, seed, row)


def cmd_list(_: argparse.Namespace) -> None:
    for name, (proposer, opts, _, what) in ARMS.items():
        n = len(_done(OUT / f"{name}.jsonl"))
        print(f"{name:18} {n:4} done  proposer={proposer:13} {json.dumps(opts):70} {what}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--arms", nargs="+", choices=list(ARMS))
    r.add_argument("--families", nargs="+")
    r.add_argument("--first-seed", type=int, default=20)
    r.add_argument("--seeds", type=int, default=20)
    r.add_argument("--workers", type=int, default=10)
    r.add_argument("--check-copies", type=int, default=5, help="copied episodes per arm run anyway as a check")
    r.set_defaults(fn=cmd_run)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
