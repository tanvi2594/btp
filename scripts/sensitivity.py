"""Do the conclusions depend on the values no public source gives? (item 12, PLAN.md A52)

Every assumed value in configs/domains/apron/v0 names its sweep ("sweep: atr"). This script
scales all values of one sweep together, down and up, and runs the complete system and the
full-replanning baseline on the same banks and disruptions (development seeds 0-2, all ten
families). Learned methods and the policy stay those trained with the reference values.

  uv run python scripts/sensitivity.py run --workers 10      # resumable
  uv run python scripts/sensitivity.py table                 # the summary
  uv run python scripts/sensitivity.py parameters            # docs/PARAMETERS.md: every value and its basis
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import apron_families as af
import campaign as ca

from nshtn.config import BASES, load_yaml, resolve_placeholders
from nshtn.domains.apron.config import FILES, ApronConfig, load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.paths import domain_config_dir

OUT = Path("runs/v33/sensitivity")
ARMS = ("v3", "replan")
LABEL = re.compile(r"sweep: (\w+)")
# sweep -> (low factor, high factor, what it is); durations by a quarter, the rest by half
SWEEPS: dict[str, tuple[float, float, str]] = {
    "atr": (0.75, 1.25, "ATR 72 ground times (no public chart)"),
    "other": (0.75, 1.25, "times and shares the manufacturers' charts omit"),
    "sigma": (0.5, 1.5, "spread of every activity time"),
    "repairs": (0.5, 1.5, "times of the repair-only actions"),
    "stand_buffer": (0.5, 1.5, "time kept free between two aircraft on a stand"),
    "inbound_delay": (0.5, 1.5, "arrival delay: mean and spread"),
    "runway": (0.75, 1.25, "departures per runway and hour"),
    "deadline": (0.5, 1.5, "delay after which a flight counts as failed"),
    "resources": (0.8, 1.2, "vehicles, engineers and standby crews"),
}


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


def _walk(node: Any, sweep: str, factor: float) -> Any:
    if isinstance(node, dict):
        basis = next((str(node[b]) for b in BASES if b in node), "") if "value" in node else ""
        if sweep in LABEL.findall(basis):
            return node | {"value": _scale(node["value"], factor)}
        return {k: _walk(v, sweep, factor) for k, v in node.items()}
    if isinstance(node, list):
        return [_walk(v, sweep, factor) for v in node]
    return node


def scaled(sweep: str, factor: float) -> ApronConfig:
    raw: dict[str, Any] = {"profile": "v0"}
    for name in FILES:
        node = _walk(load_yaml(domain_config_dir("apron") / "v0" / f"{name}.yaml"), sweep, factor)
        raw[name], _ = resolve_placeholders(node, name)
    if sweep == "resources":  # the fleet sizes as a whole are the choice: scale every fleet
        # once: a fleet whose sizes carry the sweep label was scaled by _walk already (until the
        # technical revision the tugs were scaled twice; PLAN.md A74)
        labelled = {
            f["id"]
            for f in load_yaml(domain_config_dir("apron") / "v0" / "fleets.yaml")["fleets"]
            if isinstance(f.get("owners"), dict) and "value" in f["owners"]
        }
        for fleet in raw["fleets"]["fleets"]:
            if fleet["id"] not in labelled:
                fleet["owners"] = _scale(fleet["owners"], factor)
    if sweep == "runway":  # the normal rate is sourced, the low-visibility one is not: scale both
        acdm = raw["environment"]["acdm"]
        acdm["runway_departures_per_hour"] = round(acdm["runway_departures_per_hour"] * factor)
    return ApronConfig.model_validate(raw)


def job(sweep: str, level: str, arm: str, family: str, seed: int) -> dict[str, Any]:
    low, high, _ = SWEEPS.get(sweep, (1.0, 1.0, ""))
    cfg = load_apron().cfg if sweep == "base" else scaled(sweep, low if level == "low" else high)
    af._CACHE["v0"] = (cfg, build_domain(cfg))
    af._LEARNED.clear()  # learned methods are installed on this configuration's domain
    row = ca.job(arm, family, seed, {"store": ca.STORE})
    return row | {"sweep": sweep, "level": level}


def cmd_run(args: argparse.Namespace) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "episodes.jsonl"
    done = {(r["sweep"], r["level"], r["arm"], r["family"], r["seed"]) for r in load(path)}
    settings = [("base", "")] + [(s, lv) for s in SWEEPS for lv in ("low", "high")]
    jobs = [(s, lv, a, f, n) for n in range(args.seeds) for s, lv in settings for a in ARMS for f in ca.FAMILIES]
    jobs = [j for j in jobs if j not in done]
    print(f"{len(jobs)} episodes to run", flush=True)
    with ProcessPoolExecutor(args.workers) as pool, path.open("a", encoding="utf-8") as fh:
        futures = {pool.submit(job, *j): j for j in jobs}
        for fut in as_completed(futures):
            if (OUT / "STOP").exists():  # finish what runs, start nothing more; the same command goes on later
                for other in futures:
                    other.cancel()
            if fut.cancelled():
                continue
            row = fut.result()
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            print(*futures[fut], row["status"], row.get("reason", "")[:100], flush=True)


def load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def cmd_table(args: argparse.Namespace) -> None:
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in load(OUT / "episodes.jsonl"):
        if r["status"] != "no_target":
            groups[(r["sweep"], r["level"], r["arm"])].append(r)
    out = []
    for sweep in ("base", *SWEEPS):
        for level in ("",) if sweep == "base" else ("low", "high"):
            line: dict[str, Any] = {"sweep": sweep, "level": level}
            if sweep != "base":
                low, high, line["what"] = SWEEPS[sweep]
                line["factor"] = low if level == "low" else high
            for arm in ARMS:
                mine = groups[(sweep, level, arm)]
                ok = [r for r in mine if r["status"] == "completed"]
                waived = sum(len(r["metrics"]["c10_failed"]) for r in ok)
                flights = sum(r["metrics"]["departures"] for r in ok)
                line[arm] = {
                    "episodes": len(mine),
                    "completed": len(ok),
                    "in_time": sum(r["metrics"]["departed_in_time"] for r in mine if "metrics" in r),
                    "scheduled": sum(r["metrics"]["departures"] for r in mine if "metrics" in r),
                    "flights_failed_pct": round(100 * waived / flights, 2) if flights else None,
                    "statuses": dict(Counter(r["status"] for r in mine)),
                }
            out.append(line)
    (OUT / "summary.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    for x in out:
        cells = "  ".join(
            f"{a} {x[a]['completed']:3}/{x[a]['episodes']:3} flights {x[a]['in_time']:4}/{x[a]['scheduled']:4}"
            for a in ARMS
        )
        print(f"{x['sweep']:14}{x['level']:5}{x.get('factor', ''):>5}  {cells}  late {x['v3']['flights_failed_pct']}%")


def cmd_parameters(args: argparse.Namespace) -> None:
    """Every number of the three domains that is not plain arithmetic, with its basis."""
    from nshtn.domains.lab.domain import load as load_lab
    from nshtn.domains.warehouse.generator import load as load_warehouse

    apron = load_apron()
    refs = apron.cfg.durations.references
    lines = [
        "# Parameters and where they come from",
        "",
        "Generated by `scripts/sensitivity.py parameters` from the configuration files; do not edit.",
        "",
        "- **source**: published data, with the reference",
        "- **design**: a choice of the experiment, with the reason; there is no true value to look up",
        "- **assumed**: no public figure was found; the note names the sensitivity sweep",
        "",
    ]
    for title, loaded in (("Apron", apron), ("Laboratory", load_lab()), ("Warehouse", load_warehouse())):
        count = Counter(t.kind for t in loaded.todos)
        lines += [f"## {title}", "", ", ".join(f"{n} {k}" for k, n in sorted(count.items())), ""]
        lines += ["| Parameter | Value | Basis | Note |", "|---|---|---|---|"]
        for t in loaded.todos:
            note = t.todo.replace("|", "/")
            lines.append(f"| `{t.path}` | {t.value} | {t.kind} | {note} |")
        lines.append("")
        if title == "Apron":
            lines += ["Durations read from the manufacturers' charts (`durations.yaml`, seconds):", ""]
            lines += ["| Action | Median | By type | Passengers per minute | Source |", "|---|---|---|---|---|"]
            for name, d in apron.cfg.durations.actions.items():
                if d.source:
                    cells = (d.median_s, d.by_type or "", d.pax_per_min or "", d.source)
                    lines.append(f"| `{name}` | " + " | ".join(str(c) for c in cells) + " |")
            lines += ["", *(f"- {k}: {v}" for k, v in refs.items()), ""]
    Path("docs/PARAMETERS.md").write_text("\n".join(lines), encoding="utf-8")
    print("docs/PARAMETERS.md", len(lines), "lines")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("run", cmd_run), ("table", cmd_table), ("parameters", cmd_parameters)):
        p = sub.add_parser(name)
        p.add_argument("--workers", type=int, default=10)
        p.add_argument("--seeds", type=int, default=3)
        p.add_argument("--out", type=Path, default=OUT, help="directory of episodes.jsonl (resumable)")
        p.set_defaults(fn=fn)
    args = ap.parse_args()
    globals()["OUT"] = args.out  # every command reads and writes there
    args.fn(args)


if __name__ == "__main__":
    main()
