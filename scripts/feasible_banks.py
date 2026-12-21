"""Find the first feasible bank of every seed and record it for the generator.

    uv run python scripts/feasible_banks.py --seeds 60 --workers 8

Writes configs/domains/apron/v0/banks.json: the draw used for each seed, and why earlier
draws were refused (``nshtn.domains.apron.feasibility``). Run it again after any change to the
apron configuration that affects the undisturbed bank.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from apron_families import FAMILIES, _setup

from nshtn.domains.apron.feasibility import MAX_NOMINAL_DELAY_S, first_feasible
from nshtn.families import load_families

OUT = FAMILIES.parent / "banks.json"


def work(seed: int) -> tuple[int, int, list[str], int]:
    cfg, domain = _setup()
    families = [f for f in load_families(FAMILIES).values() if f.id != "T0"]
    draw, tried = first_feasible(cfg, domain, seed, families)
    return seed, draw, [t.reason for t in tried if not t.ok], tried[-1].worst_delay_s


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=60)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    draws: dict[str, int] = {}
    refused: Counter[str] = Counter()
    with ProcessPoolExecutor(args.workers) as pool:
        for seed, draw, why, worst in pool.map(work, range(args.seeds)):
            draws[str(seed)] = draw
            refused.update(why)
            print(seed, "draw", draw, "worst nominal delay", worst, "s; refused:", why, flush=True)
    looked_at = sum(draws.values()) + len(draws)
    data = {
        "what": "draw of each seed used by generator.generate: the first feasible one (scripts/feasible_banks.py)",
        "max_nominal_delay_s": MAX_NOMINAL_DELAY_S,
        "banks_looked_at": looked_at,
        "accepted_share": round(len(draws) / looked_at, 3),
        "refused": dict(refused),
        "draws": draws,
    }
    OUT.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"{len(draws)} seeds, {looked_at} draws looked at; refused {dict(refused)}")


if __name__ == "__main__":
    main()
