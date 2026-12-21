"""The paired evaluation campaign of v3.3: every arm runs every episode itself.

Each arm runs the same (family, seed) instances, so outcomes are paired. No episode is copied
between arms, and nothing in an episode depends on the clock: searches end on node budgets,
CP-SAT on its deterministic limit, and language-model answers are stored and replayed. Seeds
0-19 are for development and training; 20 and up are the test seeds.

    uv run python scripts/campaign.py run --workers 10               # CPU arms, seeds 20-39, resumable
    uv run python scripts/campaign.py run --arms v3 replan --first-seed 0 --seeds 10 --out runs/v33/dev
    uv run python scripts/campaign.py llm                            # LLM arms, until the daily quota is spent
    uv run python scripts/campaign.py record                         # training gaps, seeds 5-19 (runs/v33/cases)
    uv run python scripts/campaign.py repeat --arms v3 --seeds 2     # run again and compare trace hashes
    uv run python scripts/campaign.py list

Results: <out>/<arm>.jsonl, one line per episode.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from apron_families import run_one

OUT = Path("runs/v33/test")
FAMILIES = [f"T{i}" for i in range(1, 11)]
ALL = ["T0", *FAMILIES]
RL = "runs/v33/rl/policy.npz"
LEARNED = "runs/v33/memory/learned_methods.pkl"
FULL: dict[str, Any] = {"weights": RL, "learned": LEARNED}
NO_V33 = {"joint": False, "late": False, "fallback_replan": False}
MEMORY = "runs/v33/memory/cases.jsonl"
QWEN = "qwen/qwen3.8-27b"
MAIN = {"llm_config": "llm_nvidia.yaml"}  # one model at one service in all four main arms (PLAN.md A66)
RAG = ["rerank", "memory", "procedures"]
CASES = Path("runs/v33/cases")
STORE = "runs/v33/solves"  # schedules of identical problems are solved once (nshtn.schedule.store)

# name -> (proposer, options, families, what it is)
ARMS: dict[str, tuple[str, dict[str, Any], list[str], str]] = {
    # baselines
    "static": ("none", {"mode": "static"}, ALL, "baseline: static HTN execution, no recovery"),
    "replan": ("none", {"mode": "replan"}, ALL, "baseline: full replanning with the encoded library"),
    # the system and its ablations, all on the CPU
    "v3": ("rl", FULL, ALL, "the complete system: learned methods, RL-1 on the last rung, the v3.3 rungs"),
    "v32": ("rl", FULL | NO_V33, FAMILIES, "ablation: the system without the v3.3 rungs (joint, late, full replan)"),
    "v3_nojoint": ("rl", FULL | {"joint": False}, FAMILIES, "ablation: the system without joint repair"),
    "v3_noreplan": ("rl", FULL | {"fallback_replan": False}, FAMILIES, "ablation: without the full-replan rung"),
    "v3_rl": ("rl", {"weights": RL}, FAMILIES, "ablation: without learned methods"),
    "v3_none": ("none", {}, FAMILIES, "ablation: no proposer and no learned methods"),
    "rl_naive": ("rl", {"weights": RL, "naive": True}, FAMILIES, "ablation: RL-1's first proposal, unvalidated"),
    # an unreliable proposer with and without the validator, on the families that reach the last rung
    "uniform": ("rl", {"weights": "uniform"}, ["T5", "T6"], "an untrained policy on the last rung, validated"),
    "uniform_naive": (
        "rl",
        {"weights": "uniform", "naive": True},
        ["T5", "T6"],
        "ablation: an untrained policy's first proposal, unvalidated",
    ),
    "search": ("search_budget", {"search_budget": {"node_budget": 20_000}}, FAMILIES, "search over the whole library"),
    "oracle": ("reference", {}, FAMILIES, "upper bound: the exhaustive reference proposer on the last rung"),
    # schedulers under the complete system
    "s_short": ("rl", FULL | {"solve_limit": 0.25}, ALL, "scheduler: CP-SAT with an eighth of the time limit"),
    "s_fcfs": ("rl", FULL | {"schedule": "fcfs"}, ALL, "scheduler: first come, first served"),
    "s_planner": ("rl", FULL | {"schedule": "planner"}, ALL, "scheduler: the planner's units, as early as possible"),
    "s_jit": ("rl", FULL | {"schedule": "jit"}, ALL, "scheduler: TOBT-ordered, just in time (deadline-aware)"),
    # the language model, one model in every arm
    "llm_rag": ("llm", MAIN | {"rag": RAG, "memory": MEMORY}, FAMILIES, "the LLM on the last rung, with retrieval"),
    "llm_plain": ("llm", MAIN, FAMILIES, "the LLM on the last rung, without retrieval"),
    "llm_naive": (
        "llm",
        MAIN | {"rag": RAG, "memory": MEMORY, "naive": True},
        FAMILIES,
        "ablation: the LLM's first proposal, unvalidated",
    ),
    # a second open model: the free endpoint limits each model by itself (PLAN.md A62)
    "qwen_rag": ("llm", {"rag": RAG, "memory": MEMORY, "model": QWEN}, FAMILIES, "as llm_rag, with the second model"),
    "qwen_plain": ("llm", {"model": QWEN}, FAMILIES, "as llm_plain, with the second model"),
    "qwen_naive": (
        "llm",
        {"rag": RAG, "memory": MEMORY, "model": QWEN, "naive": True},
        FAMILIES,
        "ablation: qwen_rag's first proposal, unvalidated",
    ),
    "qwen_plain_naive": ("llm", {"model": QWEN, "naive": True}, FAMILIES, "ablation: qwen_plain's, unvalidated"),
    "chathtn": ("llm", MAIN | {"mode": "chathtn"}, FAMILIES, "baseline: ChatHTN-style gap filling while replanning"),
}
LLM_ARMS = ["llm_rag", "qwen_rag", "llm_plain", "qwen_plain", "llm_naive", "qwen_naive", "qwen_plain_naive", "chathtn"]
CPU_ARMS = [a for a in ARMS if a not in LLM_ARMS]
PARTIAL = [*LLM_ARMS, "uniform", "uniform_naive"]  # arms that do not run every family on every seed
LAST_RUNG = ("T5", "T6")  # the families whose gaps reach the last rung: only these say anything about PARTIAL


def rows(path: Path) -> dict[tuple[str, int], dict[str, Any]]:
    out: dict[tuple[str, int], dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:  # a line cut off when a campaign was stopped
                continue
            out[(r["family"], r["seed"])] = r
    return out


def job(arm: str, family: str, seed: int, extra: dict[str, Any], record: Path | None = None) -> dict[str, Any]:
    proposer, opts, _, _ = ARMS[arm]
    row = run_one(family, seed, proposer, opts.get("model"), record, opts | extra)
    row["arm"] = arm
    return row


def campaign(
    arms: list[str],
    seeds: list[int],
    out: Path,
    workers: int,
    only: list[str] | None = None,
    store: bool = True,
    record: Path | None = None,
    pause: Path | None = None,
    stored: bool = False,
) -> bool:
    """Seed by seed (every arm of a seed before the next), so a campaign stopped early still
    holds complete pairs. False: stopped because the language model's daily quota is spent;
    the same command goes on from there. ``pause``: while this file exists no new episode starts.
    ``stored``: run only what the stored model answers can answer, without the network; an
    episode that asks something new is left for a later run."""
    out.mkdir(parents=True, exist_ok=True)
    done = {a: rows(out / f"{a}.jsonl") for a in arms}
    queue = [
        (a, f, s)
        for s in seeds
        for a in arms
        for f in ARMS[a][2]
        if (f, s) not in done[a] and (only is None or f in only)
    ]
    print(f"{len(queue)} episodes to run over {len(arms)} arm(s) with {workers} workers", flush=True)
    queue.reverse()
    spent = False
    with ProcessPoolExecutor(max_workers=workers) as pool:
        running: dict[Any, tuple[str, str, int]] = {}
        while running or (queue and not spent):
            if queue and pause is not None and pause.exists():
                print(f"paused: {pause} exists, {len(queue)} episodes left", flush=True)
                queue.clear()
            while queue and not spent and len(running) < workers:
                a, f, s = queue.pop()
                extra = {"log_dir": str(out / "llm_logs" / a), "store": STORE if store else None}
                if stored:
                    extra["replay"] = True
                running[pool.submit(job, a, f, s, extra, record)] = (a, f, s)
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for fut in finished:
                a, f, s = running.pop(fut)
                try:
                    row = fut.result()
                except BrokenProcessPool:
                    raise  # stopped from outside: write nothing, a rerun resumes
                except Exception as exc:  # a failed episode is a result too
                    row = {"arm": a, "family": f, "seed": s, "status": "error", "reason": repr(exc)[:400]}
                if stored and "CacheMissError" in (row.get("reason") or ""):
                    print(a, f, s, "asks something new: left for later", flush=True)
                    continue
                if row.get("llm_unavailable"):
                    spent = True  # not a result: the answers so far are stored, the episode runs again
                    print("the endpoint refused: daily quota spent; run the same command again tomorrow", flush=True)
                    continue
                with (out / f"{a}.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row) + "\n")
                print(a, f, s, row["status"], row.get("wall_s", ""), row.get("reason", "")[:110], flush=True)
    return not spent


def cmd_run(args: argparse.Namespace) -> None:
    campaign(args.arms or CPU_ARMS, seeds_of(args), args.out, args.workers, args.families)


def cmd_llm(args: argparse.Namespace) -> None:
    campaign(
        args.arms or LLM_ARMS,
        seeds_of(args),
        args.out,
        args.workers,
        args.families,
        pause=args.pause,
        stored=args.stored,
    )


def cmd_record(args: argparse.Namespace) -> None:
    """Training data: the reference proposer on seeds 5-19, with every validation recorded."""
    campaign(["oracle"], list(range(5, 20)), Path("runs/v33/train"), args.workers, args.families, record=CASES)


def cmd_repeat(args: argparse.Namespace) -> None:
    """Run episodes a second time, with every schedule solved again and under whatever load
    there is, and compare trace hashes."""
    again = args.out / "repeat"
    arms = args.arms or ["v3", "replan", "oracle"]
    campaign(arms, seeds_of(args), again, args.workers, args.families, store=False)
    same = total = 0
    for a in arms:
        first, second = rows(args.out / f"{a}.jsonl"), rows(again / f"{a}.jsonl")
        for k in sorted(set(first) & set(second)):
            total += 1
            same += first[k].get("trace_hash") == second[k].get("trace_hash")
            if first[k].get("trace_hash") != second[k].get("trace_hash"):
                print("DIFFERENT", a, *k)
    print(f"{same}/{total} episodes repeat exactly")


def cmd_list(args: argparse.Namespace) -> None:
    for name, (proposer, _, families, what) in ARMS.items():
        print(f"{name:12} {len(rows(args.out / f'{name}.jsonl')):4}/{20 * len(families)}  {proposer:13} {what}")


def seeds_of(args: argparse.Namespace) -> list[int]:
    return list(range(args.first_seed, args.first_seed + args.seeds))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, workers in (
        ("run", cmd_run, 10),
        ("llm", cmd_llm, 2),
        ("record", cmd_record, 10),
        ("repeat", cmd_repeat, 10),
        ("list", cmd_list, 1),
    ):
        p = sub.add_parser(name)
        p.add_argument("--arms", nargs="+", choices=list(ARMS))
        p.add_argument("--families", nargs="+")
        p.add_argument("--first-seed", type=int, default=20)
        p.add_argument("--seeds", type=int, default=20)
        p.add_argument("--workers", type=int, default=workers)
        p.add_argument("--out", type=Path, default=OUT)
        p.add_argument("--pause", type=Path, help="llm: start no new episode while this file exists")
        p.add_argument("--stored", action="store_true", help="llm: only what stored answers can answer, no network")
        p.set_defaults(fn=fn)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
