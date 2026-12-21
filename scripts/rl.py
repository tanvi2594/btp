"""RL-1: train and evaluate the repair policy.

  uv run python scripts/rl.py offline                       # dataset from runs/v33/cases, SFT, DPO
  uv run python scripts/rl.py grpo --temperature 2 --group 16 --tag grpo_t2g16   # online, seeds 5-19
  uv run python scripts/rl.py eval --policies sft dpo grpo_t2g16   # per gap, development seeds 0-4
  uv run python scripts/rl.py lofo                          # v3.2: SFT without one family, tested on it

Training uses only seeds 5-19 (recorded by apron_families.py --record); evaluation uses
seeds 0-4. Online steps run whole episodes (no proposer on the last rung: an episode stops at a gap
bounded search cannot repair) and, at every located gap, roll the policy out in the live
gap context and score each rollout with the full validator (checks 1-10).
"""

from __future__ import annotations

import argparse
import json
import pickle
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from apron_families import FAMILIES, _setup

from nshtn.core.actions import GroundAction
from nshtn.families import load_family
from nshtn.repair.proposal import Proposal
from nshtn.repair.recorder import iter_gaps
from nshtn.repair.search import SearchConfig, gap_rules, search_repairs
from nshtn.repair.settings import load_repair_settings
from nshtn.repair.validator import Validator
from nshtn.retrieval.relevance import relevance_closure
from nshtn.rl.features import Featurizer
from nshtn.rl.policy import LinearPolicy, Trajectory
from nshtn.rl.train import build_dataset, dpo, grpo_update, sft, verdict_reward

OUT = Path("runs/v33/rl")
STORE = "runs/v33/solves"
GAP_FAMILIES = ["T1", "T3", "T4", "T5", "T6", "T7", "T9", "T10"]  # T2 and T8 have no method gaps
SYM = ("unit", "engineer")


def _policy(path: str | None) -> LinearPolicy:
    return LinearPolicy() if path in (None, "uniform") else LinearPolicy.load(Path(path))


def episode_worker(
    mode: str,
    family_id: str,
    seed: int,
    weights: dict[str, str],
    group: int,
    out: str,
    temperature: float = 1.0,
    llm: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from nshtn.domains.apron.simulation import run_episode

    cfg, domain = _setup()
    schedule = cfg.sim.schedule.model_copy(update={"store": STORE})
    cfg = cfg.model_copy(update={"sim": cfg.sim.model_copy(update={"schedule": schedule})})
    family = load_family(FAMILIES / f"{family_id}.yaml")
    settings = load_repair_settings()
    proposer = None  # the gaps are what matter here; no oracle (an episode stops at a gap search cannot repair)
    fz = Featurizer(domain)
    policies = {k: _policy(v) for k, v in weights.items()}
    rng = np.random.default_rng(1000 * seed + sum(map(ord, family_id)))
    groups: list[list[Trajectory]] = []
    rows: list[dict[str, Any]] = []
    asker = _llm_proposer(llm, family_id, seed) if llm else None

    def on_gap(site: Any, task: Any) -> None:
        state = site.at_gap
        goal = domain.task_goal(task)
        closure = relevance_closure(domain, state, goal, (), settings.closure_depth)
        ctx = site.gap_context(task, closure, settings.k_max)
        validator = Validator(site.c.cfg.validator)
        info = fz.info_from_ctx(ctx)

        def judge(actions: list[GroundAction]) -> tuple[bool, int | None, float]:
            v = validator.validate(Proposal.of(task.id, actions, "rl"), ctx)
            return v.admitted, v.first_failed_check, verdict_reward(v)

        if mode == "grpo":
            pol = policies["current"]
            group_trajs = []
            for _ in range(group):
                t = pol.rollout(fz, info, settings.k_max, rng, temperature=temperature)
                if not t.actions:
                    continue
                _, _, t.reward = judge(t.actions)
                t.gap = task.id
                group_trajs.append(t)
            groups.append(group_trajs)
            rows.append({"gap": task.id, "rewards": [t.reward for t in group_trajs]})
            return
        # eval: every policy, then bounded search, on the same live gap
        row: dict[str, Any] = {"family": family_id, "seed": seed, "gap": task.id, "task": task.name}
        for name, pol in policies.items():
            t0 = time.perf_counter()
            tried: set[tuple[str, ...]] = set()
            first, n_val, hit_at, checks = None, 0, None, []
            for k in range(group):
                t = pol.rollout(fz, info, settings.k_max, rng, greedy=(k == 0))
                key = tuple(map(str, t.actions))
                if not t.actions or key in tried:
                    continue
                tried.add(key)
                ok, chk, _ = judge(t.actions)
                n_val += 1
                checks.append(chk)
                if first is None:
                    first = ok
                if ok:
                    hit_at = n_val
                    break
            row[name] = {
                "first": bool(first),
                "any": hit_at is not None,
                "validations": n_val,
                "hit_at": hit_at,
                "checks": checks,
                "ms": round((time.perf_counter() - t0) * 1000),
            }
        t0 = time.perf_counter()
        validated = [0]
        verdict_ok = [False]

        def accept(seq: list[GroundAction]) -> bool:
            validated[0] += 1
            ok, _, _ = judge(seq)
            verdict_ok[0] = verdict_ok[0] or ok
            return ok or validated[0] >= settings.validate_per_rung

        found = search_repairs(
            domain,
            state,
            goal,
            closure,
            focus=ctx.extra.get("focus"),
            symmetric_types=SYM,
            cfg=SearchConfig(max_len=settings.k_max, node_budget=settings.search.node_budget),
            accept=accept,
            rules=gap_rules(ctx),
        )
        row["search"] = {
            "any": verdict_ok[0],
            "validations": validated[0],
            "nodes": found.nodes,
            "ms": round((time.perf_counter() - t0) * 1000),
        }
        if asker is not None:
            row["llm"] = _ask_llm(asker, site, task, ctx, validator, llm or {})
        rows.append(row)

    t0 = time.perf_counter()
    try:
        ep = run_episode(cfg, seed, family=family, domain=domain, proposer=proposer, settings=settings, on_gap=on_gap)
        status = ep.result.status
    except LookupError:
        status = "no_target"
    except Exception as exc:  # recorded, the batch goes on
        status = f"error: {type(exc).__name__}: {exc}"[:200]
    if mode == "grpo" and groups:
        Path(out).mkdir(parents=True, exist_ok=True)
        with open(Path(out) / f"{family_id}-{seed}.pkl", "wb") as f:
            pickle.dump(groups, f)
    return {
        "family": family_id,
        "seed": seed,
        "status": status,
        "rows": rows,
        "wall_s": round(time.perf_counter() - t0),
    }


def _llm_proposer(llm: dict[str, Any], family_id: str, seed: int) -> Any:
    """The LLM proposer of the arm llm_rag, with its retrieval memory minus the held-out family."""
    from nshtn.llm.cache import CachedClient
    from nshtn.llm.client import OpenAICompatibleClient, load_llm_settings
    from nshtn.llm.rag import RagSettings
    from nshtn.paths import config_dir
    from nshtn.repair.proposers.llm import LLMProposer

    settings = load_llm_settings(config_dir() / llm["config"])
    rag = RagSettings(rerank=True, memory=llm["memory"], procedures=llm["procedures"])
    settings = settings.model_copy(update={"rag": rag})
    log = Path(llm["cache"]).parent / "logs" / f"{family_id}-{seed}.jsonl"
    client = CachedClient(
        settings, Path(llm["cache"]) / f"{family_id}-{seed}", lambda: OpenAICompatibleClient(settings, log)
    )
    return LLMProposer(settings, client=client, log_path=log)


def _ask_llm(asker: Any, site: Any, task: Any, ctx: Any, validator: Validator, llm: dict[str, Any]) -> dict[str, Any]:
    """Up to ``attempts`` LLM proposals with the validator's feedback, as on the ladder's last rung.
    The certificate says what is true here: the encoded methods failed, no learned method of an
    unseen family exists, and search is not run first (every gap is asked, for the comparison)."""
    from nshtn.repair.certificate import FailureCertificate, RungRecord
    from nshtn.repair.ladder import _best, _tried

    encoded = site.refine(task, use_learned=False, temporal=True)
    state = site.predicted_state()
    certificate = FailureCertificate(
        gap_id=f"lofo-{task.id}",
        task_id=task.id,
        task_name=task.name,
        task_args=list(task.args),
        level=0,
        parent_chain=[p.id for p in ctx.parent_chain],
        state_digest=state.digest(),
        relevant_facts=[list(a) for a in sorted(state.facts) if any(x in a for x in task.args)][:200],
        methods_tried=_tried(encoded.failure),
        rungs=[
            RungRecord(
                rung="planner", outcome="failed", detail=encoded.failure.reason if encoded.failure else "no plan"
            ),
            RungRecord(rung="learned", outcome="not_applicable", detail="no learned method for this kind of gap"),
            RungRecord(rung="reschedule", outcome="not_applicable"),
            RungRecord(rung="search", outcome="not_applicable", detail="not run"),
        ],
    )
    t0 = time.perf_counter()
    calls_before, tokens_before = asker.llm_calls, asker.prompt_tokens + asker.completion_tokens
    feedback: list[Any] = []
    checks: list[int | None] = []
    first, hit_at = None, None
    for k in range(llm.get("attempts", 4)):
        raws = asker.propose(ctx, feedback, 1, certificate)
        if not raws:
            break
        verdict = validator.validate(raws[0], ctx)
        checks.append(verdict.first_failed_check)
        if first is None:
            first = verdict.admitted
        if verdict.admitted:
            hit_at = k + 1
            break
        assert verdict.rejection is not None
        feedback.append(_best([verdict.rejection]))
    return {
        "first": bool(first),
        "any": hit_at is not None,
        "validations": len(checks),
        "hit_at": hit_at,
        "checks": checks,
        "calls": asker.llm_calls - calls_before,
        "tokens": asker.prompt_tokens + asker.completion_tokens - tokens_before,
        "unavailable": asker.unavailable,
        "ms": round((time.perf_counter() - t0) * 1000),
    }


def cmd_lofo_llm(args: argparse.Namespace) -> None:
    """Technical revision (review item A3): the held-out policy, bounded search and the LLM on the
    same live gaps of each held-out family. The LLM's retrieval memory leaves out the held-out
    family's cases, so the family is as new to it as to the policy (the procedure corpus is the
    domain's manuals and stays). Development seeds 0-4, as in the v3.3 study."""
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    families = args.families or GAP_FAMILIES
    cases = [json.loads(x) for x in Path(args.memory).read_text(encoding="utf-8").splitlines() if x.strip()]
    jobs = []
    for fam in families:
        memory = out_dir / f"memory_minus_{fam}.jsonl"
        memory.write_text("".join(json.dumps(c) + "\n" for c in cases if c["family"] != fam), encoding="utf-8")
        llm = {
            "config": args.llm_config,
            "memory": str(memory.resolve()),
            "procedures": args.procedures,
            "cache": str((out_dir / "llm_cache").resolve()),
            "attempts": args.attempts,
        }
        weights = {"sft": str(OUT / "sft.npz"), "sft_lofo": str(OUT / "lofo" / f"sft_minus_{fam}.npz")}
        jobs += [
            ("eval", fam, s, weights, args.group, "", 1.0, llm)
            for s in range(args.first_seed, args.first_seed + args.seeds)
        ]
    rows_path = out_dir / "rows.jsonl"
    done = set()
    if rows_path.exists():
        done = {(r["family"], r["seed"]) for r in map(json.loads, rows_path.read_text(encoding="utf-8").splitlines())}
    status_path = out_dir / "episodes.jsonl"
    seen = set()
    if status_path.exists():
        seen = {(r["family"], r["seed"]) for r in map(json.loads, status_path.read_text(encoding="utf-8").splitlines())}
    jobs = [j for j in jobs if (j[1], j[2]) not in done | seen]
    print(f"{len(jobs)} episodes to run", flush=True)
    with ProcessPoolExecutor(args.workers) as pool:
        for r in pool.map(episode_worker, *zip(*jobs, strict=True)):
            with rows_path.open("a", encoding="utf-8") as fh:
                for row in r["rows"]:
                    fh.write(json.dumps(row) + "\n")
            with status_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({k: r[k] for k in ("family", "seed", "status", "wall_s")}) + "\n")
            print(r["family"], r["seed"], r["status"], len(r["rows"]), "gaps", r["wall_s"], "s", flush=True)


def cmd_offline(args: argparse.Namespace) -> None:
    _, domain = _setup()
    fz = Featurizer(domain)
    t0 = time.perf_counter()
    gaps = list(iter_gaps(sorted(Path(args.cases).glob("*.jsonl"))))
    data = build_dataset(fz, gaps)
    stats = {
        "gaps_recorded": len(gaps),
        "gaps_used": len(data),
        "expert_trajectories": sum(len(d.expert) for d in data),
        "rejected_trajectories": sum(len(d.rejected) for d in data),
        "dpo_pairs": sum(len(d.expert) * len(d.rejected) for d in data),
        "build_s": round(time.perf_counter() - t0),
    }
    print(stats, flush=True)
    sft_policy, sft_log = sft(data, epochs=args.sft_epochs)
    sft_policy.save(OUT / "sft.npz")
    dpo_policy, dpo_log = dpo(data, sft_policy, epochs=args.dpo_epochs)
    dpo_policy.save(OUT / "dpo.npz")
    (OUT / "offline_log.json").write_text(json.dumps({"stats": stats, "sft": sft_log, "dpo": dpo_log}, indent=1))
    print("sft", sft_log[-1], "\ndpo", dpo_log[-1])


def cmd_grpo(args: argparse.Namespace) -> None:
    ref = LinearPolicy.load(OUT / f"{args.init}.npz")
    current = ref.copy()
    tag = args.tag
    current.save(OUT / f"{tag}_epoch0.npz")
    log = []
    seeds = range(args.first_seed, args.first_seed + args.seeds)
    for epoch in range(1, args.epochs + 1):
        weights = {"current": str(OUT / f"{tag}_epoch{epoch - 1}.npz")}
        roll = OUT / f"{tag}_rollouts_{epoch}"
        jobs = [("grpo", f, s, weights, args.group, str(roll), args.temperature) for f in GAP_FAMILIES for s in seeds]
        t0 = time.perf_counter()
        with ProcessPoolExecutor(args.workers) as pool:
            results = list(pool.map(episode_worker, *zip(*jobs, strict=True)))
        groups = []
        for p in sorted(roll.glob("*.pkl")):
            with open(p, "rb") as f:
                groups += pickle.load(f)
        stats = grpo_update(current, groups, ref, lr=args.lr, temperature=args.temperature)
        rewards = [t.reward for g in groups for t in g]
        entry = {
            "epoch": epoch,
            "temperature": args.temperature,
            "group": args.group,
            "episodes": len(results),
            "gaps": len(groups),
            "rollouts": len(rewards),
            "mean_reward_before": float(np.mean(rewards)) if rewards else 0.0,
            "admitted_share_before": float(np.mean([r >= 1.0 for r in rewards])) if rewards else 0.0,
            **stats,
            "wall_s": round(time.perf_counter() - t0),
        }
        log.append(entry)
        print(entry, flush=True)
        current.save(OUT / f"{tag}_epoch{epoch}.npz")
        (OUT / f"{tag}_log.json").write_text(json.dumps(log, indent=1))
    current.save(OUT / f"{tag}.npz")


def cmd_eval(args: argparse.Namespace) -> None:
    weights = {"uniform": "uniform"} | {p: str(OUT / f"{p}.npz") for p in args.policies}
    seeds = range(args.first_seed, args.first_seed + args.seeds)
    jobs = [("eval", f, s, weights, args.group, "") for f in GAP_FAMILIES for s in seeds]
    out = OUT / args.out
    with ProcessPoolExecutor(args.workers) as pool, out.open("w", encoding="utf-8") as fh:
        for r in pool.map(episode_worker, *zip(*jobs, strict=True)):
            for row in r["rows"]:
                fh.write(json.dumps(row) + "\n")
            fh.flush()
            print(r["family"], r["seed"], r["status"], len(r["rows"]), "gaps", r["wall_s"], "s", flush=True)


def cmd_lofo(args: argparse.Namespace) -> None:
    """v3.2 (H7, unseen families): for each family with method gaps, SFT on the recorded
    gaps of the other families only, then evaluate on that family's live gaps next to
    the SFT policy trained on all families (paired, same gaps and random draws)."""
    _, domain = _setup()
    fz = Featurizer(domain)
    lofo = OUT / "lofo"
    lofo.mkdir(parents=True, exist_ok=True)
    families = args.families or GAP_FAMILIES
    stats = {}
    jobs = []
    seeds = range(args.first_seed, args.first_seed + args.seeds)
    out = OUT / args.out
    marker = out.with_suffix(".done")  # names the episodes the output holds
    key = json.dumps({"families": families, "seeds": list(seeds), "group": args.group})
    if out.exists() and marker.exists() and marker.read_text(encoding="utf-8") == key:
        print(f"{out} already holds these episodes (another --out runs them again)")
        return
    for fam in families:
        path = lofo / f"sft_minus_{fam}.npz"
        # build_dataset merges probes into the gaps it is given: read the recordings afresh
        gaps = [g for g in iter_gaps(sorted(Path(args.cases).glob("*.jsonl"))) if g.family != fam]
        data = build_dataset(fz, gaps)
        if not path.exists():
            policy, log = sft(data, epochs=args.sft_epochs)
            policy.save(path)
            stats[fam] = {
                "gaps_used": len(data),
                "expert_trajectories": sum(len(d.expert) for d in data),
                "sft": log[-1],
            }
        weights = {"uniform": "uniform", "sft": str(OUT / "sft.npz"), "sft_lofo": str(path)}
        jobs += [("eval", fam, s, weights, args.group, "") for s in seeds]
        print(fam, stats.get(fam), flush=True)
    if stats:
        (lofo / "train_log.json").write_text(json.dumps(stats, indent=1))
    with ProcessPoolExecutor(args.workers) as pool, out.open("w", encoding="utf-8") as fh:
        for r in pool.map(episode_worker, *zip(*jobs, strict=True)):
            for row in r["rows"]:
                fh.write(json.dumps(row) + "\n")
            fh.flush()
            print(r["family"], r["seed"], r["status"], len(r["rows"]), "gaps", r["wall_s"], "s", flush=True)
    marker.write_text(key, encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("offline")
    o.add_argument("--cases", default="runs/v33/cases")
    o.add_argument("--sft-epochs", type=int, default=8)
    o.add_argument("--dpo-epochs", type=int, default=6)
    g = sub.add_parser("grpo")
    g.add_argument("--init", default="dpo")
    g.add_argument("--epochs", type=int, default=2)
    g.add_argument("--first-seed", type=int, default=5)
    g.add_argument("--seeds", type=int, default=15)
    g.add_argument("--group", type=int, default=8)
    g.add_argument("--temperature", type=float, default=1.0, help="sampling temperature of the rollouts")
    g.add_argument("--workers", type=int, default=10)
    g.add_argument("--lr", type=float, default=0.02)
    g.add_argument("--tag", default="grpo", help="output name prefix")
    e = sub.add_parser("eval")
    e.add_argument("--first-seed", type=int, default=0)
    e.add_argument("--seeds", type=int, default=5)
    e.add_argument("--group", type=int, default=8)
    e.add_argument("--workers", type=int, default=10)
    e.add_argument("--policies", nargs="+", default=["sft", "dpo"], help="names of weight files")
    e.add_argument("--out", default="eval_gaps.jsonl")
    lo = sub.add_parser("lofo")
    lo.add_argument("--cases", default="runs/v33/cases")
    lo.add_argument("--families", nargs="+")
    lo.add_argument("--sft-epochs", type=int, default=8)
    lo.add_argument("--first-seed", type=int, default=0)
    lo.add_argument("--seeds", type=int, default=5)
    lo.add_argument("--group", type=int, default=8)
    lo.add_argument("--workers", type=int, default=2)
    lo.add_argument("--out", default="lofo_eval.jsonl")
    ll = sub.add_parser("lofo_llm")
    ll.add_argument("--families", nargs="+")
    ll.add_argument("--first-seed", type=int, default=0)
    ll.add_argument("--seeds", type=int, default=5)
    ll.add_argument("--group", type=int, default=8)
    ll.add_argument("--attempts", type=int, default=4, help="LLM proposals per gap, as attempts_per_level")
    ll.add_argument("--workers", type=int, default=2)
    ll.add_argument("--memory", default="runs/v33/memory/cases.jsonl")
    ll.add_argument("--procedures", default="configs/domains/apron/v0/procedures.yaml")
    ll.add_argument("--llm-config", default="llm_nvidia.yaml")
    ll.add_argument("--out-dir", default="runs/v33_review/lofo_llm")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    {"offline": cmd_offline, "grpo": cmd_grpo, "eval": cmd_eval, "lofo": cmd_lofo, "lofo_llm": cmd_lofo_llm}[args.cmd](
        args
    )


if __name__ == "__main__":
    main()
