"""How planning, scheduling and validation scale (technical revision, review item B5).

    uv run python scripts/scaling.py run --workers 6      # resumable: runs/v33_review/scaling/rows.jsonl
    uv run python scripts/scaling.py table                # runs/v33_review/scaling/scaling.md

One factor at a time around the apron of the campaign (15 aircraft rotations, 10 stands, the
fleets as configured, one disruption):

- aircraft rotations (tails) 5, 10, 15, 20, 25 crossed with stands 5, 10, 15, 20, disruption T3;
- simultaneous disruptions on one aircraft 1-4 (T3, D2, D3, D4) crossed with resources
  low, medium and high (every fleet, engineer and standby crew x0.5, x1, x2).

Stands beyond the ten of the apron are copies of its stands on new piers with their own service
roads; five stands keep A1, A2, B1, B2 and R1. Each configuration uses the first bank of each
seed that can be flown undisturbed (at most ten draws looked at), as the campaign does; a
configuration with no such bank is reported as infeasible. Fresh seeds 40-42; the complete
system with the revised check 10. Times are wall-clock on the laptop of the campaign, with
nothing else running, and are recorded, never used (nshtn.timing).
"""

from __future__ import annotations

import argparse
import copy
import json
import statistics as st
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import apron_families as af
from campaign import ARMS

from nshtn.config import BASES, load_yaml, resolve_placeholders
from nshtn.domains.apron import generator
from nshtn.domains.apron.config import FILES, ApronConfig
from nshtn.domains.apron.domain import build_domain
from nshtn.domains.apron.feasibility import first_feasible
from nshtn.families import load_family
from nshtn.paths import domain_config_dir

OUT = Path("runs/v33_review/scaling")
SEEDS = (40, 41, 42)
ARM = "v3_fix"
KEEP_FIVE = ["A1", "A2", "B1", "B2", "R1"]


def grid() -> list[dict[str, Any]]:
    out = [
        {"tails": t, "stands": s, "family": "T3", "resources": 1.0}
        for t in (5, 10, 15, 20, 25)
        for s in (5, 10, 15, 20)
    ]
    out += [
        {"tails": 15, "stands": 10, "family": f, "resources": r}
        for f in ("T3", "D2", "D3", "D4")
        for r in (0.5, 1.0, 2.0)
        if not (f == "T3" and r == 1.0)  # already in the first part
    ]
    return out


def _scale(x: Any, factor: float) -> Any:
    if isinstance(x, bool):
        return x
    if isinstance(x, int):
        return max(1, round(x * factor))
    if isinstance(x, float):
        return x * factor
    if isinstance(x, dict):
        return {k: _scale(v, factor) for k, v in x.items()}
    return x


def _walk(node: Any, factor: float) -> Any:
    """Scale every value whose basis names the resources sweep (as scripts/sensitivity.py)."""
    if isinstance(node, dict):
        basis = " ".join(str(node.get(b, "")) for b in BASES) if "value" in node else ""
        if "sweep: resources" in basis:
            return node | {"value": _scale(node["value"], factor)}
        return {k: _walk(v, factor) for k, v in node.items()}
    if isinstance(node, list):
        return [_walk(v, factor) for v in node]
    return node


def _physical(stands: list[dict[str, Any]]) -> int:
    """Physical stands, as the apron counts them (ten): a MARS group is one stand, used by one
    wide-body or two narrow-bodies."""
    return sum(1 for s in stands if not s.get("mars_group")) + len(
        {s["mars_group"] for s in stands if s.get("mars_group")}
    )


def _stands(infra: dict[str, Any], n: int) -> dict[str, Any]:
    infra = copy.deepcopy(infra)
    stands = infra["stands"]
    if n == _physical(stands):
        return infra
    if n < _physical(stands):
        kept = [s for s in stands if s["id"] in KEEP_FIVE[:n]]
        for s in kept:
            for k in ("cul_de_sac_neighbour", "mars_group", "mars_slot"):
                s.pop(k, None)
        infra["stands"] = kept
        return infra
    templates = [s for s in stands if s["id"] in ("A1", "A2", "B1", "B2", "R4")]
    piers = [("C", "J3"), ("D", "J4"), ("E", "J5")]
    k = 0
    while _physical(infra["stands"]) < n:
        pier, junction = piers[k // 5]
        base = copy.deepcopy(templates[k % 5])
        for key in ("cul_de_sac_neighbour", "mars_group", "mars_slot"):
            base.pop(key, None)
        sid, node = f"{pier}{k % 5 + 1}", f"N{pier}{k % 5 + 1}"
        base.update(id=sid, road_node=node)
        if base.get("pier"):
            base["pier"] = pier
        infra["stands"].append(base)
        infra["road_nodes"].append(node)
        prev = junction if k % 5 == 0 else f"N{pier}{k % 5}"
        infra["road_edges"].append({"a": prev, "b": node, "travel_s": 40})
        k += 1
    return infra


def config(tails: int, stands: int, resources: float) -> ApronConfig:
    raw: dict[str, Any] = {"profile": "v0"}
    for name in FILES:
        node = load_yaml(domain_config_dir("apron") / "v0" / f"{name}.yaml")
        if resources != 1.0:
            node = _walk(node, resources)
        raw[name], _ = resolve_placeholders(node, name)
    if resources != 1.0:  # every fleet once: a fleet whose sizes carry the label was scaled above
        labelled = {
            f["id"]
            for f in load_yaml(domain_config_dir("apron") / "v0" / "fleets.yaml")["fleets"]
            if isinstance(f.get("owners"), dict) and "value" in f["owners"]
        }
        for fleet in raw["fleets"]["fleets"]:
            if fleet["id"] not in labelled:
                fleet["owners"] = _scale(fleet["owners"], resources)
    raw["traffic"]["tails"] = tails
    raw["infrastructure"] = _stands(raw["infrastructure"], stands)
    return ApronConfig.model_validate(raw)


def key(c: dict[str, Any], seed: int) -> str:
    return f"{c['family']}|{c['tails']}|{c['stands']}|{c['resources']}|{seed}"


def job(c: dict[str, Any], seed: int) -> dict[str, Any]:
    cfg = config(c["tails"], c["stands"], c["resources"])
    domain = build_domain(cfg)
    af._CACHE.clear()
    af._LEARNED.clear()
    af._CACHE["v0"] = (cfg, domain)
    path = af.FAMILIES / f"{c['family']}.yaml"
    family = load_family(path if path.exists() else af.COMBINATIONS / f"{c['family']}.yaml")
    row: dict[str, Any] = {"key": key(c, seed), **c, "seed": seed}
    try:
        draw, _ = first_feasible(cfg, domain, seed, [family], max_draws=10)
    except RuntimeError:
        return row | {"status": "infeasible", "reason": "no bank of 10 draws can be flown undisturbed"}
    instance = generator.generate(cfg, seed, draw)
    generator._DRAWS["draws"] = {str(seed): draw}  # run_episode generates the same bank
    proposer, opts, _, _ = ARMS[ARM]
    result = af.run_one(c["family"], seed, proposer, None, None, dict(opts))
    m = result.get("metrics") or {}
    return row | {
        "draw": draw,
        "visits": len(instance.visits),
        "dropped": len(instance.dropped),
        "status": result["status"],
        "departures": m.get("departures"),
        "departed_in_time": m.get("departed_in_time"),
        "repairs": len(result.get("repairs", [])),
        "wall_s": result.get("wall_s"),
        "timings": result.get("timings", {}),
        "reason": (result.get("reason") or "")[:200],
    }


def cmd_run(args: argparse.Namespace) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows_path = OUT / "rows.jsonl"
    done = set()
    if rows_path.exists():
        done = {json.loads(x)["key"] for x in rows_path.read_text(encoding="utf-8").splitlines() if x.strip()}
    jobs = [(c, s) for c in grid() for s in SEEDS if key(c, s) not in done]
    print(f"{len(jobs)} episodes to run", flush=True)
    # a fresh process per episode: the domain and the draw table are set per configuration
    with ProcessPoolExecutor(max_workers=args.workers, max_tasks_per_child=1) as pool:
        futures = {pool.submit(job, c, s): (c, s) for c, s in jobs}
        for fut in as_completed(futures):
            c, s = futures[fut]
            try:
                row = fut.result()
            except Exception as exc:  # a failed configuration is a result too
                row = {"key": key(c, s), **c, "seed": s, "status": "error", "reason": repr(exc)[:300]}
            with rows_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
            print(row["key"], row["status"], row.get("wall_s", ""), flush=True)


def _t(row: dict[str, Any], *names: str) -> float:
    t = row.get("timings") or {}
    return sum(t.get(n, [0.0, 0])[0] for n in names)


def _med(x: list[float]) -> str:
    return f"{st.median(x):.1f}" if x else "-"


def cmd_table(_: argparse.Namespace) -> None:
    rows = [json.loads(x) for x in (OUT / "rows.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    checks = [f"check_{i}" for i in range(1, 11)]
    lines = [
        "| Family | Tails | Stands | Resources | Banks | Aircraft visits | Completed | Flights in time | "
        "Initial plan (s) | All HTN planning (s) | Scheduling (s) | Validation (s) | Recovery (s) | Episode (s) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in grid():
        mine = [r for r in rows if r["key"].rsplit("|", 1)[0] == key(c, 0).rsplit("|", 1)[0]]
        ran = [r for r in mine if r["status"] not in ("infeasible", "error")]
        if not mine:
            continue
        if not ran:
            reason = "infeasible" if all(r["status"] == "infeasible" for r in mine) else "error"
            lines.append(
                f"| {c['family']} | {c['tails']} | {c['stands']} | x{c['resources']} | 0 of {len(mine)} ({reason}) |"
                + " - |" * 9
            )
            continue
        flights = sum(r["departed_in_time"] or 0 for r in ran), sum(r["departures"] or 0 for r in ran)
        lines.append(
            f"| {c['family']} | {c['tails']} | {c['stands']} | x{c['resources']} | {len(ran)} of {len(mine)} | "
            f"{_med([r['visits'] for r in ran])} | {sum(r['status'] == 'completed' for r in ran)} | "
            f"{flights[0]}/{flights[1]} | {_med([_t(r, 'plan_initial') for r in ran])} | "
            f"{_med([_t(r, 'htn_plan') for r in ran])} | {_med([_t(r, 'schedule') for r in ran])} | "
            f"{_med([_t(r, *checks) for r in ran])} | {_med([_t(r, 'recovery') for r in ran])} | "
            f"{_med([r['wall_s'] for r in ran])} |"
        )
    (OUT / "scaling.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--workers", type=int, default=6)
    r.set_defaults(fn=cmd_run)
    t = sub.add_parser("table")
    t.set_defaults(fn=cmd_table)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
