"""Mature planners written by others against this project's planner and repair ladder.

    uv run python scripts/external_planners.py export-plan      # banks of 1, 2, 4, 15 tails
    uv run python scripts/external_planners.py export-repair    # the gaps of seeds 0-4
    (Linux) python3 scripts/run_planners.py runs/planners/ext/plan.json --limit 300
    (Linux) python3 scripts/run_planners.py runs/planners/ext/repair.json --limit 30
    uv run python scripts/external_planners.py check            # -> runs/planners/ext/summary.json

Planning: the problem of ``planner_compare.py plan`` (same start, same goal), as PDDL for Fast
Downward (LAMA's first iteration; greedy best-first search with h_FF and preferred operators;
A* with LM-cut) and as HDDL, with this project's methods, for PANDA (progression search with
the RC^FF heuristic, greedy and A*), once with the partially ordered networks as they are and
once totally ordered in the order this project's planner refines them.

Repair: at each gap, Fast Downward (LAMA, anytime) gets the state at the gap, the gap task's
goal and every action schema, repair-only ones included. PANDA cannot be asked: a gap is a
task for which the HTN model has no method.

Every plan is read back as ground actions and judged here: planning by executing it under
this project's model and rules, repair by the full validator (checks 1-10).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import statistics
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from apron_families import FAMILIES, _setup
from planner_compare import GAP_FAMILIES, SEEDS, SIZES, bank_goal, check_plan

from nshtn.analysis.stats import wilson
from nshtn.core.planner import plan
from nshtn.domains.apron.export import ApronExporter
from nshtn.domains.apron.generator import generate, network

OUT = Path("runs/planners/ext")
PLAN_CONFIGS = ("lama-first", "gbfs-ff", "astar-lmcut")
HTN_CONFIGS = ("panda-gbfs", "panda-astar")
OPTIMAL = ("astar-lmcut", "panda-astar")  # they run on one and two aircraft only


def linux(path: Path) -> str:
    p = path.resolve().as_posix()
    return f"/mnt/{p[0].lower()}{p[2:]}" if p[1:2] == ":" else p


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def problem(tails: int, seed: int) -> tuple[Any, ...]:
    """The planning problem of one bank: (config, domain, start, goal, HTN plan length)."""
    cfg, domain = _setup()
    c = cfg.model_copy(update={"traffic": cfg.traffic.model_copy(update={"tails": tails})})
    inst = generate(c, seed)
    start, pl = inst.state(), cfg.environment.planner
    htn = plan(domain, start, network(), d_max=pl.d_max, node_budget=pl.node_budget)
    assert htn.plan is not None
    return c, domain, start, bank_goal(domain, start, htn.plan, [v.id for v in inst.visits]), len(htn.plan)


def export_plan(_: argparse.Namespace) -> None:
    jobs = []
    for tails in SIZES:
        for seed in SEEDS:
            c, domain, start, goal, _length = problem(tails, seed)
            name = f"t{tails}s{seed}"
            exporter = ApronExporter(c, domain, start)
            pddl = exporter.pddl(goal)
            write(OUT / name / "domain.pddl", pddl.domain)
            write(OUT / name / "problem.pddl", pddl.problem)
            jobs += [
                {"id": name, "dir": linux(OUT / name), "config": k}
                for k in PLAN_CONFIGS
                if tails <= 2 or k not in OPTIMAL
            ]
            for kind in ("partial", "total"):
                hddl = exporter.hddl(linear=kind == "total")
                d = OUT / f"{name}-{kind}"
                write(d / "domain.hddl", hddl.domain)
                write(d / "problem.hddl", hddl.problem)
                jobs += [
                    {"id": f"{name}-{kind}", "dir": linux(d), "config": k}
                    for k in HTN_CONFIGS
                    if tails <= 2 or k not in OPTIMAL
                ]
            print(name, flush=True)
    write(OUT / "plan.json", json.dumps(jobs, indent=1))


def gap_worker(family_id: str, seed: int, plans: dict[str, list[list[str]]] | None) -> list[dict[str, Any]]:
    """Run one episode up to its gaps. ``plans`` None: export each gap's problem; else judge
    the external plans (gap name -> plans) with the full validator in the live gap."""
    from nshtn.domains.apron.simulation import run_episode
    from nshtn.families import load_family
    from nshtn.repair.proposal import Proposal
    from nshtn.repair.settings import load_repair_settings
    from nshtn.repair.validator import Validator
    from nshtn.retrieval.relevance import relevance_closure

    cfg, domain = _setup()
    settings = load_repair_settings()
    rows: list[dict[str, Any]] = []

    def on_gap(site: Any, task: Any) -> None:
        name = f"{family_id}-{seed}-{len(rows)}"
        state, goal = site.at_gap, domain.task_goal(task)
        visits = {x for x in task.args if state.objects.get(x) == "visit"}
        exported = ApronExporter(cfg, domain, state, repairs=True, focus=visits).pddl(goal)
        row: dict[str, Any] = {"id": name, "family": family_id, "seed": seed, "gap": task.id}
        rows.append(row)
        if plans is None:
            write(OUT / "gaps" / name / "domain.pddl", exported.domain)
            write(OUT / "gaps" / name / "problem.pddl", exported.problem)
            return
        ctx = site.gap_context(task, relevance_closure(domain, state, goal, (), settings.closure_depth), settings.k_max)
        validator = Validator(site.c.cfg.validator)
        row.update(offered=0, admitted=False, checks=[], lengths=[])
        for lines in plans.get(name, [])[: settings.validate_per_rung]:
            actions = exported.read(lines)
            verdict = validator.validate(Proposal.of(task.id, actions, "external"), ctx)
            row["offered"] += 1
            row["lengths"].append(len(actions))
            row["checks"].append(verdict.first_failed_check)
            if verdict.admitted:
                row["admitted"] = True
                break

    with contextlib.suppress(LookupError):  # no visit fits the family in this bank
        run_episode(
            cfg,
            seed,
            family=load_family(FAMILIES / f"{family_id}.yaml"),
            domain=domain,
            settings=settings,
            on_gap=on_gap,
        )
    return rows


def gaps(
    plans: dict[str, list[list[str]]] | None, workers: int, families: list[str] = GAP_FAMILIES
) -> list[dict[str, Any]]:
    jobs = [(f, s) for f in families for s in SEEDS]
    with ProcessPoolExecutor(workers) as pool:
        futures = [pool.submit(gap_worker, f, s, plans) for f, s in jobs]
        return [row for fut in futures for row in fut.result()]


def export_repair(args: argparse.Namespace) -> None:
    rows = gaps(None, args.workers, args.families)
    jobs = [{"id": r["id"], "dir": linux(OUT / "gaps" / r["id"]), "config": "lama"} for r in rows]
    if set(args.families) != set(GAP_FAMILIES):  # some families again: keep the other gaps
        old = json.loads((OUT / "repair.json").read_text(encoding="utf-8"))
        jobs += [j for j in old if j["id"].split("-")[0] not in args.families]
        jobs.sort(key=lambda j: [GAP_FAMILIES.index(j["id"].split("-")[0]), *map(int, j["id"].split("-")[1:])])
    write(OUT / "repair.json", json.dumps(jobs, indent=1))
    print(len(jobs), "gaps")


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def check(args: argparse.Namespace) -> None:
    summary: dict[str, Any] = {}
    results = lines(OUT / "plan_out.jsonl")
    checked: list[dict[str, Any]] = []
    for tails in SIZES:
        for seed in SEEDS:
            c, domain, start, goal, length = problem(tails, seed)
            for r in results:
                name, _, kind = r["id"].partition("-")
                if name != f"t{tails}s{seed}":
                    continue
                exporter = ApronExporter(c, domain, start)
                exported = exporter.hddl(linear=kind == "total") if kind else exporter.pddl(goal)
                found = [exported.read(p) for p in r["plans"]]
                checked.append(
                    {
                        "tails": tails,
                        "seed": seed,
                        "method": r["config"] + (f" ({kind} order)" if kind else ""),
                        "solved": bool(found),
                        "valid": bool(found) and check_plan(domain, start, found[-1], goal),
                        "length": len(found[-1]) if found else None,
                        "htn_length": length,
                        "wall_s": r["wall_s"],
                        "expanded": r.get("expanded"),
                        "operators": r.get("operators"),
                        "end": r.get("end") or r.get("code"),
                    }
                )
    write(OUT / "plan_checked.jsonl", "".join(json.dumps(r) + "\n" for r in checked))
    for tails in SIZES:
        for m in sorted({r["method"] for r in checked}):
            sel = [r for r in checked if r["tails"] == tails and r["method"] == m]
            ok = [r for r in sel if r["solved"]]
            if sel:
                summary.setdefault("plan", {})[f"{tails}/{m}"] = {
                    "n": len(sel),
                    "solved": len(ok),
                    "valid": sum(r["valid"] for r in ok),
                    "wall_s_median": statistics.median(r["wall_s"] for r in sel),
                    "wall_s_max": max(r["wall_s"] for r in sel),
                    "length_median": statistics.median(r["length"] for r in ok) if ok else None,
                    "htn_length_median": statistics.median(r["htn_length"] for r in sel),
                }
    out = lines(OUT / "repair_out.jsonl")
    if out:
        rows = gaps({r["id"]: r["plans"] for r in out}, args.workers)
        wall = {r["id"]: r["wall_s"] for r in out}
        write(OUT / "repair_checked.jsonl", "".join(json.dumps(r | {"wall_s": wall.get(r["id"])}) + "\n" for r in rows))
        ok_rows = [r for r in rows if r["admitted"]]
        summary["repair"] = {
            "gaps": len(rows),
            "offered": sum(r["offered"] > 0 for r in rows),
            "admitted": len(ok_rows),
            "ci": wilson(len(ok_rows), len(rows)),
            "by_family": {
                f: [sum(r["admitted"] for r in rows if r["family"] == f), sum(r["family"] == f for r in rows)]
                for f in GAP_FAMILIES
            },
            "first_plan_refused_by_check": Counter(
                str(r["checks"][0]) for r in rows if r["checks"] and r["checks"][0] is not None
            ),
            "first_plan_length_median": statistics.median([r["lengths"][0] for r in rows if r["lengths"]] or [0]),
        }
    write(OUT / "summary.json", json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("export-plan", export_plan), ("export-repair", export_repair), ("check", check)):
        p = sub.add_parser(name)
        p.add_argument("--workers", type=int, default=6)
        p.add_argument("--families", nargs="+", default=GAP_FAMILIES, help="export-repair only")
        p.set_defaults(fn=fn)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
