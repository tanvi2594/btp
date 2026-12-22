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
import hashlib
import json
import os
import sys
import tempfile
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from apron_families import run_one

ROOT = Path(__file__).resolve().parents[1]
OUT = Path("runs/v33/test")
FAMILIES = [f"T{i}" for i in range(1, 11)]
ALL = ["T0", *FAMILIES]
COMBOS = ["C1", "C2", "C3", "C4", "D2", "D3", "D4"]  # combined disruptions (scripts/make_combinations.py)
RL = "runs/v33/rl/policy.npz"
LEARNED = "runs/v33/memory/learned_methods.pkl"
FULL: dict[str, Any] = {"weights": RL, "learned": LEARNED}
NO_V33 = {"joint": False, "late": False, "fallback_replan": False}
MEMORY = "runs/v33/memory/cases.jsonl"
QWEN = "qwen/qwen3.8-27b"
MAIN = {"llm_config": "llm_nvidia.yaml"}  # one model at one service in all four main arms (PLAN.md A66)
RAG = ["rerank", "memory", "procedures"]
CASES = Path("runs/v33/cases")
STORE = "solves"  # under the campaign's root: schedules of identical problems are solved once (nshtn.schedule.store)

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
    "uniform_naive_fix": (
        "rl",
        {"weights": "uniform", "naive": True, "keep_under_way": True},
        ["T5", "T6"],
        "uniform_naive, its shadow verdicts from the revised check 10 (new false acceptances)",
    ),
    "search": ("search_budget", {"search_budget": {"node_budget": 20_000}}, FAMILIES, "search over the whole library"),
    "oracle": ("reference", {}, FAMILIES, "upper bound: the exhaustive reference proposer on the last rung"),
    # technical revision (PLAN.md A73): check 10 keeps work already under way; evaluated on
    # fresh seeds 40-59, and on the test seeds only to show what it changes there (found there)
    "v3_fix": ("rl", FULL | {"keep_under_way": True}, ALL, "v3 with check 10 keeping work under way (A73)"),
    "v3_rl_fix": (
        "rl",
        {"weights": RL, "keep_under_way": True},
        FAMILIES,
        "v3_rl with check 10 keeping work under way",
    ),
    "rl_naive_fix": (
        "rl",
        {"weights": RL, "naive": True, "keep_under_way": True},
        FAMILIES,
        "rl_naive, its shadow verdicts from the revised check 10",
    ),
    # review of the paper draft (PLAN.md A79): the validator with fewer checks, and full replanning
    # with the system's own proposer; on the test seeds, disclosed as added after the results
    "rl_c6": ("rl", {"weights": RL, "gate_checks": [1, 2, 3, 4, 5, 6]}, FAMILIES, "RL-1 checked by checks 1-6 only"),
    "rl_c8": ("rl", {"weights": RL, "gate_checks": [1, 2, 3, 4, 5, 6, 7, 8]}, FAMILIES, "RL-1 checked by checks 1-8"),
    "uniform_c6": (
        "rl",
        {"weights": "uniform", "gate_checks": [1, 2, 3, 4, 5, 6]},
        ["T5", "T6"],
        "the untrained policy checked by checks 1-6 only",
    ),
    "uniform_c8": (
        "rl",
        {"weights": "uniform", "gate_checks": [1, 2, 3, 4, 5, 6, 7, 8]},
        ["T5", "T6"],
        "the untrained policy checked by checks 1-8",
    ),
    "replan_rl": (
        "rl",
        {"weights": RL, "mode": "chathtn"},
        FAMILIES,
        "full replanning that asks RL-1 where the library has no method, verified by checks 1-6",
    ),
    "replan_rl_full": (
        "rl",
        {"weights": RL, "mode": "chathtn", "chathtn_full": True},
        FAMILIES,
        "full replanning that asks RL-1 where the library has no method, verified by all checks",
    ),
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
    "llm_plain_naive": (
        "llm",
        MAIN | {"naive": True},
        FAMILIES,
        "ablation: same main model, without retrieval or validation",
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
LLM_ARMS = [
    "llm_rag",
    "qwen_rag",
    "llm_plain",
    "qwen_plain",
    "llm_naive",
    "llm_plain_naive",
    "qwen_naive",
    "qwen_plain_naive",
    "chathtn",
]
# The primary model runs the retrieval x validation factorial and the direct
# comparison. Alternate-model arms remain available for a separate sensitivity run.
PRIMARY_LLM_ARMS = ["llm_rag", "llm_plain", "llm_naive", "llm_plain_naive", "chathtn"]
CPU_ARMS = [a for a in ARMS if a not in LLM_ARMS]
PARTIAL = [
    *LLM_ARMS,
    "uniform",
    "uniform_naive",
    "uniform_naive_fix",
]  # arms that do not run every family on every seed
# fresh seeds 40-59 (A73): the unchanged and the revised check 10, the baselines, and the arms
# without validation whose shadow verdicts count false refusals and false acceptances
FRESH_ARMS = [
    "static",
    "replan",
    "v3",
    "v3_fix",
    "rl_naive",
    "rl_naive_fix",
    "uniform",
    "uniform_naive",
    "uniform_naive_fix",
]
REVISION_ARMS = ["v3_fix", "v3_rl_fix", "rl_naive_fix", "uniform_naive_fix"]  # also on the test seeds, disclosed
LAST_RUNG = ("T5", "T6")  # the families whose gaps reach the last rung: only these say anything about PARTIAL


def rows(path: Path) -> dict[tuple[str, int], dict[str, Any]]:
    """Read a result ledger without quietly overwriting duplicate or damaged episodes.

    A malformed ledger must be repaired explicitly from the original run logs. Silently
    skipping an episode or selecting the last duplicate changes the paired sample.
    """
    out: dict[tuple[str, int], dict[str, Any]] = {}
    if path.exists():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            try:
                r = json.loads(line)
                key = (r["family"], r["seed"])
                if r.get("arm") != path.stem or key[0] not in [*ALL, *COMBOS] or not isinstance(key[1], int):
                    raise ValueError("row has a different arm, an unknown family or a noninteger seed")
                if key in out:
                    raise ValueError(f"duplicate episode {key}")
                out[key] = r
            except (json.JSONDecodeError, ValueError, TypeError, KeyError) as exc:
                raise ValueError(f"{path}:{number}: {exc}; preserve and reconcile the ledger before resuming") from exc
    return out


def digest(path: Path, text: bool = False) -> str:
    """Hash files in blocks to avoid loading full model artifacts into memory. ``text``: line
    endings are normalised, so that a checkout with CRLF and one with LF hash alike."""
    h = hashlib.sha256()
    if text:
        h.update(path.read_bytes().replace(b"\r\n", b"\n"))
        return h.hexdigest()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run_manifest(arm: str) -> dict[str, Any]:
    """Freeze implementation, configuration and train-time inputs for a resumable arm.

    Model/API secrets are never read. A hosted model alias is not an immutable
    snapshot: the exact responses are separately versioned in the answer cache.
    """
    proposer, options, families, _ = ARMS[arm]
    # What runs an episode: the package (its analysis code reads finished ledgers only), the
    # episode runner, the configuration and the locked dependencies. The arm's own options are
    # recorded below, so a new arm in this file or a change to the report scripts does not
    # stop a campaign from resuming (PLAN.md A71).
    paths = [
        *(p for p in ROOT.glob("src/nshtn/**/*.py") if "analysis" not in p.relative_to(ROOT).parts),
        ROOT / "scripts" / "apron_families.py",
        *ROOT.glob("configs/**/*.yaml"),
        *ROOT.glob("configs/**/*.json"),
        ROOT / "pyproject.toml",
        ROOT / "uv.lock",
    ]
    inputs = {}
    for name in ("weights", "learned", "memory"):
        value = options.get(name)
        if value and value != "uniform":
            path = ROOT / value
            if not path.is_file():
                raise FileNotFoundError(f"{arm} needs {value}; generate or restore its training artifact")
            inputs[name] = {"path": value, "sha256": digest(path)}
    return {
        "schema": 1,
        "arm": arm,
        "proposer": proposer,
        "options": options,
        "families": families,
        "inputs": inputs,
        "implementation": {p.relative_to(ROOT).as_posix(): digest(p, text=True) for p in sorted(paths)},
    }


def ensure_manifest(out: Path, arm: str, manifest: dict[str, Any]) -> None:
    """Reject stale resume state before any worker is started.

    Legacy ledgers have no trustworthy implementation fingerprint. Keep them for
    reference, but start the revised campaign in a fresh directory.
    """
    path = out / f"{arm}.manifest.json"
    existing = out / f"{arm}.jsonl"
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != manifest:
            raise ValueError(f"{path}: implementation/options changed; use a fresh --out directory")
        return
    if existing.exists() and existing.stat().st_size:
        raise ValueError(f"{existing}: legacy ledger has no manifest; use a fresh --out directory")
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(manifest, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def families_of(arm: str, only: list[str] | None) -> list[str]:
    """The arm's families, or those of ``only`` among them; combined disruptions run only when
    named, and only in arms that run every disrupted family."""
    own = ARMS[arm][2]
    picked = [f for f in own if only is None or f in only]
    return picked + [f for f in (only or []) if f in COMBOS and set(FAMILIES) <= set(own)]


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
    cache_root: Path | None = None,
) -> bool:
    """Seed by seed (every arm of a seed before the next), so a campaign stopped early still
    holds complete pairs. False: stopped because the language model's daily quota is spent;
    the same command goes on from there. ``pause``: while this file exists no new episode starts.
    ``stored``: run only what the stored model answers can answer, without the network; an
    episode that asks something new is left for a later run."""
    out.mkdir(parents=True, exist_ok=True)
    # Validate every arm before queuing jobs; do not mix experiments from different code
    # or trained-policy versions after resume.
    for a in arms:
        ensure_manifest(out, a, run_manifest(a))
    done = {a: rows(out / f"{a}.jsonl") for a in arms}
    queue = [(a, f, s) for s in seeds for a in arms for f in families_of(a, only) if (f, s) not in done[a]]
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
                extra = {"log_dir": str(out / "llm_logs" / a), "store": str(out / STORE) if store else None}
                if a in LLM_ARMS:
                    # Separate genuine samples between arms/episodes. A resumed episode
                    # reuses only its own exact prompt responses; replay never calls the API.
                    extra["cache_dir"] = str((cache_root or out / "llm_cache") / a / f"{f}-{s}")
                if stored:
                    extra["replay"] = True
                running[pool.submit(job, a, f, s, extra, record)] = (a, f, s)
            if not running:
                break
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
                # Only the parent writes ledgers. A complete JSON row is flushed before
                # scheduling another job; duplicate or damaged rows fail closed on resume.
                with (out / f"{a}.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                print(a, f, s, row["status"], row.get("wall_s", ""), row.get("reason", "")[:110], flush=True)
    return not spent


def cmd_run(args: argparse.Namespace) -> None:
    campaign(args.arms or CPU_ARMS, seeds_of(args), args.out, args.workers, args.families)


def cmd_llm(args: argparse.Namespace) -> None:
    campaign(
        args.arms or PRIMARY_LLM_ARMS,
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
    """Fresh, cache-free scheduling rerun; fail on missing/hashless/unequal episodes."""
    arms = args.arms or ["v3", "replan", "oracle"]
    requested = {
        a: {(f, s) for f in ARMS[a][2] if args.families is None or f in args.families for s in seeds_of(args)}
        for a in arms
    }
    originals = {a: rows(args.out / f"{a}.jsonl") for a in arms}
    missing = [(a, *k) for a in arms for k in sorted(requested[a] - originals[a].keys())]
    if missing:
        raise SystemExit(f"Cannot verify repeat: {len(missing)} original rows absent; first: {missing[:5]}")
    # Never count a previously generated repeat result as a new repeat.
    again = Path(tempfile.mkdtemp(prefix="repeat-", dir=args.out))
    campaign(
        arms,
        seeds_of(args),
        again,
        args.workers,
        args.families,
        store=False,
        stored=True,
        cache_root=args.out / "llm_cache",
    )
    same = total = 0
    for a in arms:
        second = rows(again / f"{a}.jsonl")
        for k in sorted(requested[a]):
            total += 1
            first_hash = originals[a][k].get("trace_hash")
            next_hash = second.get(k, {}).get("trace_hash")
            # Two absent hashes are NOT evidence of identical traces.
            if first_hash and first_hash == next_hash:
                same += 1
            else:
                print("MISSING OR DIFFERENT", a, *k)
    print(f"{same}/{total} episodes repeat exactly; new run: {again}")
    if total == 0 or same != total:
        raise SystemExit(1)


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
        p.add_argument("--families", nargs="+", choices=[*ALL, *COMBOS])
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
