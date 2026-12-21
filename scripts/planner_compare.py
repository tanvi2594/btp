"""The HTN planner and the repair ladder against classical state-space planners.

  uv run python scripts/planner_compare.py plan --workers 8      # planning a bank from scratch
  uv run python scripts/planner_compare.py repair --workers 4    # repairing the held-out gaps
  uv run python scripts/planner_compare.py prefix --workers 6    # one aircraft, growing goals
  uv run python scripts/planner_compare.py analyse               # runs/planners/summary.json

plan: banks of 1, 2, 4 and 15 tails (the v0 bank), seeds 0-4. The HTN planner plans each
bank; A* and GBFS (nshtn.baselines.statespace) get the same start state and, as goal, every
task goal the HTN plan reaches and keeps (each aircraft serviced, loaded and departed, or
parked), with every pending stand, crew, TSAT and turnaround dealt with and every unit
released. They have every action schema and the same rule guards, but no methods.

repair: the 48 gaps of the RL-1 test seeds (0-4, families with method gaps), live, as in
``rl.py eval``. At each gap the ladder's own proposers (bounded search, RL-1) and the
state-space planners each try to reach the gap task's goal in at most k_max actions; every
solution they offer is judged by the full validator (checks 1-10), up to
``validate_per_rung`` solutions each.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from apron_families import FAMILIES, _setup

from nshtn.analysis.stats import mcnemar, wilson
from nshtn.baselines.statespace import StateSpaceConfig, statespace_search
from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.core.planner import PartialOrderPlan, plan
from nshtn.core.state import Literal, State, neg, pos
from nshtn.domains.apron.generator import generate, network

OUT = Path("runs/planners")
SIZES = (1, 2, 4, 15)
SEEDS = range(5)
BASELINES = (("astar", "goal_count"), ("gbfs", "goal_count"), ("gbfs", "hadd"))
GAP_FAMILIES = ["T1", "T3", "T4", "T5", "T6", "T7", "T9", "T10"]
SYM = ("unit", "engineer")


def bank_goal(domain: Domain, start: State, htn: PartialOrderPlan, visits: list[str]) -> frozenset[Literal]:
    """What the HTN plan achieves and keeps: every task goal of every visit that holds after
    the plan, no pending stand, crew, TSAT or turnaround, and every unit it attached released."""
    s, attached = start, set()
    for step in sorted(htn.steps, key=lambda x: x.index):
        s = domain.apply(s, step.action)
        attached |= {f for f in s.facts if f[0] == "unit_attached"}
    goal: set[Literal] = set()
    for ts in domain.tasks.values():
        if ts.goal and len(ts.params) == 1:
            for v in visits:
                if domain.is_a(start.objects.get(v, ""), ts.params[0][1]):
                    goal |= {lit for lit in ts.goal_for((v,)) if s.holds(lit)}
    goal |= {neg(*f) for f in start.facts if f[0].startswith("pending_")}
    goal |= {neg(*f) for f in attached if f not in s.facts}
    return frozenset(goal)


def check_plan(domain: Domain, start: State, actions: list[GroundAction], goal: frozenset[Literal]) -> bool:
    s = start
    for ga in actions:
        if not domain.applicable(s, ga, temporal=False).ok:
            return False
        s = domain.apply(s, ga)
    return all(s.holds(lit) for lit in goal)


def plan_worker(tails: int, seed: int, method: str, wall_s: float) -> dict[str, Any]:
    cfg, domain = _setup()
    c = cfg.model_copy(update={"traffic": cfg.traffic.model_copy(update={"tails": tails})})
    inst = generate(c, seed)
    start = inst.state()
    pl = cfg.environment.planner
    t0 = time.perf_counter()
    htn = plan(domain, start, network(), d_max=pl.d_max, node_budget=pl.node_budget)
    htn_s = time.perf_counter() - t0
    row: dict[str, Any] = {"tails": tails, "seed": seed, "visits": len(inst.visits), "method": method}
    if htn.plan is None:
        return {**row, "error": "HTN found no plan"}
    goal = bank_goal(domain, start, htn.plan, [v.id for v in inst.visits])
    row["goal_literals"] = len(goal)
    row["unmet_at_start"] = sum(not start.holds(lit) for lit in goal)
    if method == "htn":
        acts = [s.action for s in sorted(htn.plan.steps, key=lambda x: x.index)]
        return {
            **row,
            "solved": htn.ok,
            "valid": check_plan(domain, start, acts, goal),
            "length": len(htn.plan),
            "nodes": htn.expansions,
            "wall_s": round(htn_s, 3),
        }
    alg, heur = method.split("/")
    res = statespace_search(
        domain,
        start,
        goal,
        cfg=StateSpaceConfig(algorithm=alg, heuristic=heur, node_budget=10**9, wall_s=wall_s),  # type: ignore[arg-type]
    )
    found = res.plan
    return {
        **row,
        "solved": found is not None,
        "valid": check_plan(domain, start, found, goal) if found is not None else None,
        "length": len(found) if found is not None else None,
        "htn_length": len(htn.plan),
        "nodes": res.nodes,
        "generated": res.generated,
        "unmet_left": res.unmet_left,
        "wall_s": round(res.wall_ms / 1000, 1),
        "budget_hit": res.budget_hit,
    }


PREFIXES = (4, 8, 12, 16, 20, 24, 32, 40)


def prefix_worker(seed: int, length: int, method: str, wall_s: float) -> dict[str, Any]:
    """One aircraft (one tail), goal = every fact the first ``length`` steps of the HTN plan
    change (added facts true, deleted facts false): a problem whose plan length grows with
    ``length``, to see how the search effort of each baseline grows."""
    cfg, domain = _setup()
    c = cfg.model_copy(update={"traffic": cfg.traffic.model_copy(update={"tails": 1})})
    start = generate(c, seed).state()
    pl = cfg.environment.planner
    t0 = time.perf_counter()
    htn = plan(domain, start, network(), d_max=pl.d_max, node_budget=pl.node_budget)
    htn_s = time.perf_counter() - t0
    assert htn.plan is not None
    steps = sorted(htn.plan.steps, key=lambda x: x.index)
    s = start
    for step in steps[:length]:
        s = domain.apply(s, step.action)
    goal = frozenset({pos(*f) for f in s.facts - start.facts} | {neg(*f) for f in start.facts - s.facts})
    row: dict[str, Any] = {"seed": seed, "prefix": length, "method": method, "goal_literals": len(goal)}
    row["htn_full_s"] = round(htn_s, 3)
    row["htn_full_length"] = len(steps)
    alg, heur = method.split("/")
    res = statespace_search(
        domain,
        start,
        goal,
        cfg=StateSpaceConfig(algorithm=alg, heuristic=heur, node_budget=10**9, wall_s=wall_s),  # type: ignore[arg-type]
    )
    found = res.plan
    return {
        **row,
        "solved": found is not None,
        "valid": check_plan(domain, start, found, goal) if found is not None else None,
        "length": len(found) if found is not None else None,
        "nodes": res.nodes,
        "generated": res.generated,
        "wall_s": round(res.wall_ms / 1000, 2),
    }


def repair_worker(family_id: str, seed: int, wall_s: float) -> dict[str, Any]:
    from nshtn.domains.apron.simulation import run_episode
    from nshtn.families import load_family
    from nshtn.repair.proposal import Proposal
    from nshtn.repair.search import SearchConfig, gap_rules, search_repairs
    from nshtn.repair.settings import load_repair_settings
    from nshtn.repair.validator import Validator
    from nshtn.retrieval.relevance import relevance_closure
    from nshtn.rl.features import Featurizer
    from nshtn.rl.policy import LinearPolicy

    cfg, domain = _setup()
    family = load_family(FAMILIES / f"{family_id}.yaml")
    settings = load_repair_settings()
    fz = Featurizer(domain)
    policy = LinearPolicy.load(Path("runs/v33/rl/policy.npz"))
    rng = np.random.default_rng(1000 * seed + sum(map(ord, family_id)))
    rows: list[dict[str, Any]] = []

    def on_gap(site: Any, task: Any) -> None:
        state = site.at_gap
        goal = domain.task_goal(task)
        closure = relevance_closure(domain, state, goal, (), settings.closure_depth)
        ctx = site.gap_context(task, closure, settings.k_max)
        validator = Validator(site.c.cfg.validator)
        row: dict[str, Any] = {"family": family_id, "seed": seed, "gap": task.id, "task": task.name}

        def judged(name: str) -> tuple[Any, dict[str, Any]]:
            rec: dict[str, Any] = {"admitted": False, "validations": 0, "checks": []}

            def accept(seq: list[GroundAction]) -> bool:
                v = validator.validate(Proposal.of(task.id, seq, name), ctx)
                rec["validations"] += 1
                rec["checks"].append(v.first_failed_check)
                if v.admitted:
                    rec["admitted"] = True
                    rec["length"] = len(seq)
                return v.admitted or rec["validations"] >= settings.validate_per_rung

            return accept, rec

        # the ladder's own proposers: bounded search (rung 4), then RL-1 (up to 8 rollouts)
        accept, rec = judged("search")
        t0 = time.perf_counter()
        found = search_repairs(
            domain,
            state,
            goal,
            closure,
            focus=ctx.extra.get("focus"),
            symmetric_types=SYM,
            cfg=SearchConfig(
                max_len=settings.k_max, node_budget=settings.search.node_budget, wall_s=settings.search.wall_s
            ),
            accept=accept,
            rules=gap_rules(ctx),
        )
        row["search"] = {**rec, "nodes": found.nodes, "ms": round((time.perf_counter() - t0) * 1000)}
        rec = {"admitted": False, "validations": 0, "checks": []}
        t0 = time.perf_counter()
        info = fz.info_from_ctx(ctx)
        tried: set[tuple[str, ...]] = set()
        for k in range(8):  # as in the v3.2 test: the greedy rollout, then samples, 8 in all
            t = policy.rollout(fz, info, settings.k_max, rng, greedy=(k == 0))
            key = tuple(map(str, t.actions))
            if not t.actions or key in tried:
                continue
            tried.add(key)
            v = validator.validate(Proposal.of(task.id, t.actions, "rl"), ctx)
            rec["validations"] += 1
            rec["checks"].append(v.first_failed_check)
            if v.admitted:
                rec["admitted"] = True
                rec["length"] = len(t.actions)
                break
        row["rl"] = {**rec, "ms": round((time.perf_counter() - t0) * 1000)}
        # classical planners over every action schema, no relevance, focus or symmetry
        for alg, heur in BASELINES:
            accept, rec = judged(f"{alg}/{heur}")
            res = statespace_search(
                domain,
                state,
                goal,
                cfg=StateSpaceConfig(
                    algorithm=alg,  # type: ignore[arg-type]
                    heuristic=heur,  # type: ignore[arg-type]
                    node_budget=10**9,
                    wall_s=wall_s,
                    max_len=settings.k_max,
                    max_solutions=settings.validate_per_rung,
                ),
                accept=accept,
            )
            row[f"{alg}/{heur}"] = {
                **rec,
                "solutions": len(res.solutions),
                "nodes": res.nodes,
                "ms": round(res.wall_ms),
                "budget_hit": res.budget_hit,
                "grounding_timeout": res.grounding_timeout,
            }
        rows.append(row)

    t0 = time.perf_counter()
    try:
        ep = run_episode(cfg, seed, family=family, domain=domain, proposer=None, settings=settings, on_gap=on_gap)
        status = ep.result.status
    except LookupError:
        status = "no_target"
    except Exception as exc:  # recorded, the batch goes on
        status = f"error: {type(exc).__name__}: {exc}"[:200]
    return {
        "family": family_id,
        "seed": seed,
        "status": status,
        "rows": rows,
        "wall_s": round(time.perf_counter() - t0),
    }


def cmd_plan(args: argparse.Namespace) -> None:
    """Size by size. A search that solved no bank of one size is not run on larger banks (the
    same rule as for the external planners, scripts/run_planners.py); the HTN planner comes last."""
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "plan.jsonl"
    solved: dict[tuple[int, int, str], bool] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            solved[(r["tails"], r["seed"], r["method"])] = bool(r.get("solved"))
    searches = [f"{a}/{h}" for a, h in BASELINES]

    def hopeless(tails: int, method: str) -> bool:
        return any(all(solved.get((t, s, method)) is False for s in SEEDS) for t in SIZES if t < tails)

    with ProcessPoolExecutor(args.workers) as pool, path.open("a", encoding="utf-8") as fh:
        for tails, methods in [*((t, searches) for t in SIZES), *((t, ["htn"]) for t in SIZES)]:
            run_now = [m for m in methods if not hopeless(tails, m)]
            for m in set(methods) - set(run_now):
                print(m, tails, "not run: nothing solved on smaller banks", flush=True)
            jobs = [(tails, s, m) for s in SEEDS for m in run_now if (tails, s, m) not in solved]
            for f in as_completed([pool.submit(plan_worker, *job, args.wall_s) for job in jobs]):
                r = f.result()
                solved[(r["tails"], r["seed"], r["method"])] = bool(r.get("solved"))
                fh.write(json.dumps(r) + "\n")
                fh.flush()
                print(r["method"], r["tails"], r["seed"], r.get("solved"), r.get("wall_s"), r.get("nodes"), flush=True)


def cmd_prefix(args: argparse.Namespace) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "prefix.jsonl"
    methods = [f"{a}/{h}" for a, h in BASELINES]
    jobs = [(sd, n, m) for sd in SEEDS for n in PREFIXES for m in methods]
    jobs.sort(key=lambda j: -j[1])
    with ProcessPoolExecutor(args.workers) as pool, path.open("w", encoding="utf-8") as fh:
        futs = [pool.submit(prefix_worker, sd, n, m, args.wall_s) for sd, n, m in jobs]
        for f in as_completed(futs):
            r = f.result()
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(r["method"], r["prefix"], r["seed"], r["solved"], r["wall_s"], r["nodes"], flush=True)


def cmd_repair(args: argparse.Namespace) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "repair.jsonl"
    jobs = [(f, s) for f in GAP_FAMILIES for s in SEEDS]
    with ProcessPoolExecutor(args.workers) as pool, path.open("w", encoding="utf-8") as fh:
        futs = [pool.submit(repair_worker, f, s, args.wall_s) for f, s in jobs]
        for f in as_completed(futs):
            r = f.result()
            for row in r["rows"]:
                fh.write(json.dumps(row) + "\n")
            fh.flush()
            print(r["family"], r["seed"], r["status"][:60], len(r["rows"]), "gaps", r["wall_s"], "s", flush=True)


def cmd_analyse(args: argparse.Namespace) -> None:
    res: dict[str, Any] = {}
    rows = [json.loads(x) for x in (OUT / "plan.jsonl").read_text(encoding="utf-8").splitlines()]
    plan_sum: dict[str, Any] = {}
    for t in SIZES:
        for m in ["htn", *(f"{a}/{h}" for a, h in BASELINES)]:
            sel = [r for r in rows if r["tails"] == t and r["method"] == m and "error" not in r]
            if not sel:
                continue
            solved = [r for r in sel if r["solved"]]
            plan_sum[f"{t}/{m}"] = {
                "tails": t,
                "method": m,
                "n": len(sel),
                "visits": statistics.median(r["visits"] for r in sel),
                "goal_literals": statistics.median(r["goal_literals"] for r in sel),
                "solved": len(solved),
                "valid": sum(bool(r.get("valid")) for r in solved),
                "length_median": statistics.median(r["length"] for r in solved) if solved else None,
                "htn_length_median": statistics.median(r.get("htn_length", r["length"] or 0) for r in sel),
                "wall_s_median": statistics.median(r["wall_s"] for r in sel),
                "wall_s_max": max(r["wall_s"] for r in sel),
                "nodes_median": statistics.median(r["nodes"] for r in sel),
                "unmet_left_median": statistics.median(r["unmet_left"] for r in sel if r.get("unmet_left") is not None)
                if any(r.get("unmet_left") is not None for r in sel)
                else None,
                "unmet_at_start_median": statistics.median(r["unmet_at_start"] for r in sel),
            }
    res["plan"] = plan_sum
    path = OUT / "prefix.jsonl"
    if path.exists():
        px = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        pre_sum: dict[str, Any] = {}
        for n in PREFIXES:
            for m in (f"{a}/{h}" for a, h in BASELINES):
                sel = [r for r in px if r["prefix"] == n and r["method"] == m]
                if not sel:
                    continue
                solved = [r for r in sel if r["solved"]]
                pre_sum[f"{n}/{m}"] = {
                    "prefix": n,
                    "method": m,
                    "n": len(sel),
                    "solved": len(solved),
                    "valid": sum(bool(r["valid"]) for r in solved),
                    "goal_literals_median": statistics.median(r["goal_literals"] for r in sel),
                    "wall_s_median": statistics.median(r["wall_s"] for r in sel),  # unsolved count at the limit
                    "wall_s_solved_max": max((r["wall_s"] for r in solved), default=None),
                    "nodes_median": statistics.median(r["nodes"] for r in sel),
                    "length_median": statistics.median(r["length"] for r in solved) if solved else None,
                }
        res["prefix"] = pre_sum
        res["htn_full_one_tail"] = {
            "length_median": statistics.median(r["htn_full_length"] for r in px),
            "length_min": min(r["htn_full_length"] for r in px),
            "length_max": max(r["htn_full_length"] for r in px),
            "wall_s_max": max(r["htn_full_s"] for r in px),
        }
    path = OUT / "repair.jsonl"
    if path.exists():
        gaps = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        names = ["search", "rl", *(f"{a}/{h}" for a, h in BASELINES)]
        rep: dict[str, Any] = {"gaps": len(gaps)}
        for name in names:
            ok = [bool(g[name]["admitted"]) for g in gaps]
            rec = [g[name] for g in gaps]
            first_checks: dict[str, int] = {}
            for r in rec:
                if r["checks"] and not r["admitted"]:
                    k = str(r["checks"][0])
                    first_checks[k] = first_checks.get(k, 0) + 1
            rep[name] = {
                "admitted": sum(ok),
                "ci": wilson(sum(ok), len(ok)),
                "offered": sum(r["validations"] > 0 for r in rec),
                "rejected_offers": sum(r["validations"] - int(r["admitted"]) for r in rec),
                "first_rejection_check": first_checks,
                "ms_median": statistics.median(r["ms"] for r in rec),
                "nodes_median": statistics.median(r["nodes"] for r in rec) if "nodes" in rec[0] else None,
                "by_family": {
                    f: sum(bool(g[name]["admitted"]) for g in gaps if g["family"] == f) for f in GAP_FAMILIES
                },
            }
            if name != "search":
                t = mcnemar([bool(g["search"]["admitted"]) for g in gaps], ok)
                rep[name]["vs_search"] = {"search_only": t.a_only, "it_only": t.b_only, "p": t.p}
        best_ours = [bool(g["search"]["admitted"] or g["rl"]["admitted"]) for g in gaps]
        rep["ours_either"] = sum(best_ours)
        rep["by_family_n"] = {f: sum(g["family"] == f for g in gaps) for f in GAP_FAMILIES}
        res["repair"] = rep
    (OUT / "summary.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2)[:8000])


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--wall-s", type=float, default=300.0)
    r = sub.add_parser("repair")
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--wall-s", type=float, default=30.0)
    x = sub.add_parser("prefix")
    x.add_argument("--workers", type=int, default=6)
    x.add_argument("--wall-s", type=float, default=120.0)
    sub.add_parser("analyse")
    args = ap.parse_args()
    {"plan": cmd_plan, "repair": cmd_repair, "prefix": cmd_prefix, "analyse": cmd_analyse}[args.cmd](args)


if __name__ == "__main__":
    main()
