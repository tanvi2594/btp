"""M4 gate for Domain C: run families over instance seeds with a chosen last rung.

For each (family, seed) episode it records the outcome, every repair (trigger, gap,
rung, proposer calls, rejections) and, at every located gap owned by the target, the
verdict on each of the family's traps (bound to that gap's state). Writes one JSON line
per episode and prints a summary table.

    uv run python scripts/apron_families.py --families T1 T2 --seeds 20 --workers 6
"""

from __future__ import annotations

import argparse
import json
import pickle
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from nshtn import timing
from nshtn.core.domain import Domain
from nshtn.core.tasks import TaskInstance
from nshtn.domains.apron.config import ApronConfig, load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.families import bind_trap
from nshtn.domains.apron.simulation import ApronAdapter, run_episode
from nshtn.families import FamilySpec, load_family
from nshtn.llm.cache import CACHE_SCHEMA, CachedClient
from nshtn.llm.client import OpenAICompatibleClient, load_llm_settings
from nshtn.llm.rag import RagSettings
from nshtn.paths import config_dir, domain_config_dir
from nshtn.repair.compiler import install
from nshtn.repair.proposal import Proposal
from nshtn.repair.proposers.chathtn import ChatHTNFiller, ProposerFiller
from nshtn.repair.proposers.llm import LLMProposer
from nshtn.repair.proposers.search import ReferenceProposer, SearchProposer
from nshtn.repair.recorder import CaseRecorder
from nshtn.repair.search import SearchConfig
from nshtn.repair.settings import load_repair_settings
from nshtn.rl.policy import LinearPolicy
from nshtn.rl.proposer import RLProposer

FAMILIES = domain_config_dir("apron") / "v0" / "families"
COMBINATIONS = domain_config_dir("apron") / "v0" / "combinations"  # scripts/make_combinations.py
_CACHE: dict[str, tuple[ApronConfig, Domain]] = {}
_LEARNED: dict[str, Domain] = {}


def _setup() -> tuple[ApronConfig, Domain]:
    if "v0" not in _CACHE:
        cfg = load_apron().cfg
        _CACHE["v0"] = (cfg, build_domain(cfg))
    return _CACHE["v0"]


RAG_PATHS = {"memory": "runs/memory/cases.jsonl", "procedures": "configs/domains/apron/v0/procedures.yaml"}


def rag_path(kind: str, opts: dict[str, Any]) -> str | None:
    if kind not in opts.get("rag", []):
        return None
    return opts.get("memory") or RAG_PATHS[kind] if kind == "memory" else RAG_PATHS[kind]


def _learned(path: str) -> Domain:
    """A fork of this process's domain with the compiled learned methods installed (once
    per file). The base domain stays without them, so a worker can serve both kinds of
    episodes in one pool."""
    if path not in _LEARNED:
        _, domain = _setup()
        fork = domain.fork()
        with open(path, "rb") as f:
            install(fork, pickle.load(f))
        _LEARNED[path] = fork
    return _LEARNED[path]


def run_one(
    family_id: str,
    seed: int,
    proposer_name: str,
    model: str | None = None,
    record: Path | None = None,
    opts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    opts = opts or {}
    cfg, domain = _setup()
    changed: dict[str, Any] = {}
    if opts.get("schedule"):  # a greedy dispatch baseline in place of CP-SAT (throughput comparison)
        changed["method"] = opts["schedule"]
    if opts.get("solve_limit"):  # CP-SAT with another deterministic time limit
        changed["deterministic_time"] = opts["solve_limit"]
    if opts.get("store"):  # reuse schedules of identical problems (campaigns)
        changed["store"] = opts["store"]
    if changed:
        schedule = cfg.sim.schedule.model_copy(update=changed)
        cfg = cfg.model_copy(update={"sim": cfg.sim.model_copy(update={"schedule": schedule})})
    if opts.get("learned"):
        domain = _learned(opts["learned"])
    path = FAMILIES / f"{family_id}.yaml"
    family: FamilySpec = load_family(path if path.exists() else COMBINATIONS / f"{family_id}.yaml")
    settings = load_repair_settings()
    overrides = {k: opts[k] for k in ("attempts_per_level", "levels") if opts.get(k)}
    if overrides:  # a controlled ablation (e.g. capping LLM calls per gap); both arms use the same caps
        settings = settings.model_copy(update=overrides)
    proposer: Any = None
    if proposer_name == "reference":
        proposer = ReferenceProposer(settings.reference_search(), ApronAdapter.symmetric_types)
    elif proposer_name == "llm":
        llm = load_llm_settings(config_dir() / opts["llm_config"] if opts.get("llm_config") else None)
        if model:
            llm = llm.model_copy(update={"model": model})
        rag = {p: True for p in opts.get("rag", [])}
        if rag:
            llm = llm.model_copy(
                update={
                    "rag": RagSettings(
                        rerank=rag.get("rerank", False),
                        memory=rag_path("memory", opts),
                        procedures=rag_path("procedures", opts),
                    )
                }
            )
        log_path = Path(opts.get("log_dir") or llm.log_dir) / f"{family_id}-{seed}.jsonl"
        client: CachedClient | None = None
        cache_dir = opts.get("cache_dir") or llm.cache_dir
        if cache_dir:
            # Each campaign arm/episode receives an independent cache namespace.
            # A replay uses the exact original namespace and cannot contact the service.
            make = None if opts.get("replay") else (lambda: OpenAICompatibleClient(llm, log_path))
            client = CachedClient(llm, Path(cache_dir), make)
        elif opts.get("replay"):
            raise ValueError("replay requires a configured answer cache")
        kind = ChatHTNFiller if opts.get("mode") == "chathtn" else LLMProposer
        proposer = kind(llm, client=client, log_path=log_path)
    elif proposer_name == "rl":
        weights = opts["weights"]
        policy = LinearPolicy() if weights == "uniform" else LinearPolicy.load(Path(weights))
        proposer = RLProposer(policy, domain, seed=seed)
        if opts.get("mode") == "chathtn":  # full replanning that asks RL-1 where the library has no method
            proposer = ProposerFiller(proposer)
    elif proposer_name == "search_budget":  # H5: search over the whole library at the LLM's time budget
        budget = opts.get("search_budget") or {"node_budget": 20000}
        proposer = SearchProposer(
            SearchConfig(max_len=settings.k_max, node_budget=budget["node_budget"]),
            ApronAdapter.symmetric_types,
            library=True,
        )
    traps: list[dict[str, Any]] = []
    recorder = (
        CaseRecorder(record / f"{family_id}-{seed}.jsonl", {"family": family_id, "seed": seed}) if record else None
    )

    def on_gap(site: Any, task: TaskInstance) -> None:
        if recorder is not None and site.c.validator.observer is None:
            site.c.validator.observer = recorder.observe
            if hasattr(proposer, "validator"):
                proposer.validator.observer = lambda raw, ctx, v: recorder.observe(raw, ctx, v, "reference-internal")
        for trap in family.traps:
            bound = bind_trap(trap, site.at_gap, site.owner, task)
            if bound is None:
                traps.append({"trap": trap.name, "gap": task.id, "bound": False})
                continue
            ctx = site.gap_context(task, frozenset(), settings.k_max)
            verdict = site.c.validator.validate(Proposal.of(task.id, bound, "trap"), ctx)
            got = verdict.rejection.check_id if verdict.rejection else None
            traps.append(
                {
                    "trap": trap.name,
                    "gap": task.id,
                    "bound": True,
                    "proposal": [str(a) for a in bound],
                    "check": got,
                    "expected": trap.expect_check,
                    "message": verdict.rejection.message if verdict.rejection else "",
                }
            )

    timing.reset()
    t0 = time.perf_counter()
    try:
        overrides = {
            k: opts[k]
            for k in ("mode", "naive", "node_budget", "joint", "late", "fallback_replan", "keep_under_way")
            if opts.get(k) is not None
        }
        if opts.get("gate_checks"):
            overrides["gate_checks"] = tuple(opts["gate_checks"])
        if opts.get("chathtn_full"):
            overrides["chathtn_full"] = True
        ep = run_episode(
            cfg,
            seed,
            family=family,
            domain=domain,
            proposer=proposer,
            settings=settings,
            on_gap=on_gap,
            repair_overrides=overrides,
        )
    except KeyError as exc:  # a KeyError is a bug, not a missing target
        return {"family": family_id, "seed": seed, "status": "error", "reason": f"KeyError: {exc}"[:400]}
    except LookupError as exc:  # no visit matches the family's target in this instance
        return {"family": family_id, "seed": seed, "status": "no_target", "reason": str(exc)}
    except Exception as exc:  # a crash is a result too: record it and keep the batch going
        return {"family": family_id, "seed": seed, "status": "error", "reason": f"{type(exc).__name__}: {exc}"[:400]}
    res = ep.result
    return {
        "family": family_id,
        "seed": seed,
        "target": ep.target,
        "status": res.status,
        "reason": res.reason[:400],
        "initial_gaps": list(ep.initial_gaps),
        "repairs": [
            {k: r.get(k) for k in ("trigger", "outcome", "owner", "gap_task", "status", "rung", "level", "repair")}
            | {
                "rejections": r.get("rejections", []),
                "proposer_rejections": r.get("proposer_rejections", []),
                "proposer_calls": r.get("proposer_calls", 0),
            }
            | {
                k: r[k]
                for k in (
                    "churn",
                    "remaining",
                    "gated",
                    "shadow",
                    "repair_step_failed",
                    "repair_step_stage",
                    "owners",
                    "replanned",
                    "shadow_fills",
                )
                if k in r
            }
            for r in res.repairs
        ],
        "proposer_calls": res.proposer_calls,
        "llm_model": getattr(getattr(proposer, "settings", None), "model", None),
        "llm_calls": res.llm_calls,
        # Logical requests include replayed answers; do not call them all fresh API calls.
        "llm_cache_schema": CACHE_SCHEMA if isinstance(getattr(proposer, "client", None), CachedClient) else None,
        "llm_cache_hits": getattr(getattr(proposer, "client", None), "hits", 0),
        "llm_cache_misses": getattr(getattr(proposer, "client", None), "misses", 0),
        "llm_cache_requests": getattr(getattr(proposer, "client", None), "requests", 0),
        # HTTP requests behind the misses, retries included (what a provider may bill)
        "llm_http_attempts": getattr(getattr(proposer, "client", None), "http_attempts", 0),
        "rl_calls": getattr(proposer, "calls", 0) if proposer_name == "rl" else 0,
        "learned": bool(opts.get("learned")),
        "scheduler": cfg.sim.schedule.method,
        "rag": opts.get("rag", []),
        "llm_tokens": [getattr(proposer, "prompt_tokens", 0), getattr(proposer, "completion_tokens", 0)],
        "llm_latency_s": round(getattr(proposer, "latency_s", 0.0), 1),
        "llm_format_errors": getattr(proposer, "format_errors", 0),
        "llm_unavailable": getattr(proposer, "unavailable", 0),
        "traps": traps,
        "metrics": ep.metrics(),
        "trace_hash": ep.trace.trace_hash(),
        "schedule_cpu_s": round(ep.schedule_cpu_s, 1),
        "schedule_calls": ep.schedule_calls,
        "wall_s": round(time.perf_counter() - t0, 1),
        "timings": timing.snapshot(),  # {part: [seconds, calls]}: recorded, never used (nshtn.timing)
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--families", nargs="+", default=[f"T{i}" for i in range(1, 11)])
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--first-seed", type=int, default=0)
    ap.add_argument("--proposer", choices=["reference", "llm", "rl", "search_budget", "none"], default="reference")
    ap.add_argument("--mode", choices=["v3", "static", "replan"], default="v3", help="baselines of the M8 campaign")
    ap.add_argument("--naive", action="store_true", help="no validation of the proposer's output (ablation)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", type=Path, default=Path("runs/m4_gate.jsonl"))
    ap.add_argument("--model", default=None, help="override the model in configs/llm.yaml")
    ap.add_argument("--record", type=Path, default=None, help="directory for per-episode validation records")
    ap.add_argument("--weights", default="runs/rl/grpo.npz", help="policy weights for --proposer rl")
    ap.add_argument("--learned", default=None, help="pickled learned methods to install (ladder rung 2)")
    ap.add_argument("--rag", default="", help="comma list for the LLM prompt: rerank,memory,procedures")
    ap.add_argument("--log-dir", default=None, help="LLM log directory (default from configs/llm.yaml)")
    ap.add_argument("--attempts", type=int, default=None, help="override proposer attempts per level")
    ap.add_argument("--levels", type=int, default=None, help="override escalation levels")
    args = ap.parse_args()
    opts = {
        "weights": args.weights,
        "learned": args.learned,
        "rag": [x for x in args.rag.split(",") if x],
        "log_dir": args.log_dir,
        "attempts_per_level": args.attempts,
        "levels": args.levels,
        "mode": args.mode if args.mode != "v3" else None,
        "naive": args.naive,
    }
    jobs = [
        (f, s, args.proposer, args.model, args.record, opts)
        for f in args.families
        for s in range(args.first_seed, args.first_seed + args.seeds)
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool, args.out.open("w", encoding="utf-8") as fh:
        for row in pool.map(run_one, *zip(*jobs, strict=True)):
            rows.append(row)
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            print(row["family"], row["seed"], row["status"], row.get("reason", "")[:160], flush=True)
    print("\nfamily  completed  stopped  no_target  repairs  proposer_calls  rungs                 traps ok/bound")
    for f in args.families:
        mine = [r for r in rows if r["family"] == f]
        status = Counter(r["status"] for r in mine)
        rungs = Counter(rep["rung"] or rep["outcome"] for r in mine for rep in r.get("repairs", []))
        bound = [t for r in mine for t in r.get("traps", []) if t["bound"]]
        ok = sum(t["check"] == t["expected"] for t in bound)
        print(
            f"{f:6}  {status['completed']:9}  {status['stopped']:7}  {status['no_target']:9}  {status['error']:5}"
            f"  {sum(len(r.get('repairs', [])) for r in mine):7}  {sum(r.get('proposer_calls', 0) for r in mine):14}"
            f"  {dict(rungs)!s:20}  {ok}/{len(bound)}"
        )


if __name__ == "__main__":
    main()
