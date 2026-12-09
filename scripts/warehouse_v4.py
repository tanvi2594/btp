"""v4: the repair core on a second domain (warehouse, families W1 to W4).

    uv run python scripts/warehouse_v4.py                  # every arm, seeds 20-49
    uv run python scripts/warehouse_v4.py --seeds 3 --arms v3

Results: runs/v4/warehouse.jsonl (one line per episode) and a summary table.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from nshtn.domains.warehouse.generator import load
from nshtn.domains.warehouse.repair import ARMS, FAMILIES, build_domain_v4, run_episode

OUT = Path("runs/v4")


def _job(family: str, seed: int, arm: str) -> dict[str, Any]:
    cfg = load().cfg
    try:
        ep = run_episode(cfg, family, seed, arm, build_domain_v4(cfg), build_domain_v4(cfg, guards=False))
        return ep.row()
    except Exception as exc:  # recorded, the batch goes on
        return {"family": family, "seed": seed, "arm": arm, "status": "error", "reason": repr(exc)[:300]}


def summarise(rows: list[dict[str, Any]]) -> str:
    table: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for r in rows:
        table[(r["family"], r["arm"])][r["status"]] += 1
    lines = [
        f"{'family':6} {'arm':13} "
        + " ".join(f"{s:>10}" for s in ("completed", "stopped", "unsafe", "failed", "other"))
    ]
    for (fam, arm), c in sorted(table.items()):
        other = sum(v for k, v in c.items() if k not in ("completed", "stopped", "unsafe", "failed"))
        lines.append(
            f"{fam:6} {arm:13} "
            + " ".join(f"{c[s]:>10}" for s in ("completed", "stopped", "unsafe", "failed"))
            + f" {other:>10}"
        )
    inj = Counter()
    for r in rows:
        for k, v in (r.get("injector") or {}).items():
            inj[k] += v
    lines.append(f"fault injector: {dict(inj)}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--families", nargs="+", default=list(FAMILIES))
    ap.add_argument("--arms", nargs="+", default=list(ARMS))
    ap.add_argument("--first-seed", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=30)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--out", default="warehouse.jsonl")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = [
        (f, s, a)
        for a in args.arms
        for f in args.families
        for s in range(args.first_seed, args.first_seed + args.seeds)
    ]
    rows = []
    with ProcessPoolExecutor(args.workers) as pool, (OUT / args.out).open("w", encoding="utf-8") as fh:
        for row in pool.map(_job, *zip(*jobs, strict=True)):
            rows.append(row)
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            print(row["family"], row["seed"], row["arm"], row["status"], row.get("reason", "")[:120], flush=True)
    summary = summarise(rows)
    (OUT / args.out.replace(".jsonl", "_summary.txt")).write_text(summary + "\n", encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
