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
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from nshtn.core.domain import Domain
from nshtn.core.tasks import TaskInstance
from nshtn.domains.apron.config import ApronConfig, load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.families import bind_trap
from nshtn.domains.apron.simulation import ApronAdapter, run_episode
from nshtn.families import FamilySpec, load_family
from nshtn.llm.client import load_llm_settings
from nshtn.paths import domain_config_dir
from nshtn.repair.proposal import Proposal
from nshtn.repair.proposers.llm import LLMProposer
from nshtn.repair.proposers.search import ReferenceProposer
from nshtn.repair.settings import load_repair_settings

FAMILIES = domain_config_dir("apron") / "v0" / "families"
_CACHE: dict[str, tuple[ApronConfig, Domain]] = {}


def _setup() -> tuple[ApronConfig, Domain]:
    if "v0" not in _CACHE:
        cfg = load_apron().cfg
        _CACHE["v0"] = (cfg, build_domain(cfg))
    return _CACHE["v0"]


def run_one(family_id: str, seed: int, proposer_name: str, model: str | None = None) -> dict[str, Any]:
    cfg, domain = _setup()
    family: FamilySpec = load_family(FAMILIES / f"{family_id}.yaml")
    settings = load_repair_settings()
    proposer: Any = None
    if proposer_name == "reference":
        proposer = ReferenceProposer(settings.reference_search(), ApronAdapter.symmetric_types)
    elif proposer_name == "llm":
        llm = load_llm_settings()
        if model:
            llm = llm.model_copy(update={"model": model})
        proposer = LLMProposer(llm, log_path=Path(llm.log_dir) / f"{family_id}-{seed}.jsonl")
    traps: list[dict[str, Any]] = []

    def on_gap(site: Any, task: TaskInstance) -> None:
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

    t0 = time.perf_counter()
    try:
        ep = run_episode(cfg, seed, family=family, domain=domain, proposer=proposer, settings=settings, on_gap=on_gap)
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
            | {"rejections": r.get("rejections", []), "proposer_calls": r.get("proposer_calls", 0)}
            for r in res.repairs
        ],
        "proposer_calls": res.proposer_calls,
        "llm_model": getattr(getattr(proposer, "settings", None), "model", None),
        "llm_calls": res.llm_calls,
        "llm_tokens": [getattr(proposer, "prompt_tokens", 0), getattr(proposer, "completion_tokens", 0)],
        "llm_latency_s": round(getattr(proposer, "latency_s", 0.0), 1),
        "llm_format_errors": getattr(proposer, "format_errors", 0),
        "llm_unavailable": getattr(proposer, "unavailable", 0),
        "traps": traps,
        "metrics": ep.metrics(),
        "trace_hash": ep.trace.trace_hash(),
        "wall_s": round(time.perf_counter() - t0, 1),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--families", nargs="+", default=[f"T{i}" for i in range(1, 11)])
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--first-seed", type=int, default=0)
    ap.add_argument("--proposer", choices=["reference", "llm", "none"], default="reference")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", type=Path, default=Path("runs/m4_gate.jsonl"))
    ap.add_argument("--model", default=None, help="override the model in configs/llm.yaml")
    args = ap.parse_args()
    jobs = [
        (f, s, args.proposer, args.model)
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
