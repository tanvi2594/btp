"""Choose the policy of the campaign on the development seeds (item 10), by a rule fixed in advance.

    uv run python scripts/pick_policy.py        # runs/v33/rl/eval_gaps.jsonl -> policy.npz, policy.json

Candidates are the SFT policy and the GRPO settings trained from it. The winner has the most gaps
whose first proposal is admitted; ties go to the most gaps admitted within eight proposals, then to
the cheaper training: SFT before GRPO, a smaller group, a lower temperature. The test seeds are
never read here.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

RL = Path("runs/v33/rl")
CANDIDATES = ("sft", "grpo_t1g8", "grpo_t2g8", "grpo_t1g16", "grpo_t2g16")  # cheapest training first


def main() -> None:
    gaps = [json.loads(x) for x in (RL / "eval_gaps.jsonl").read_text(encoding="utf-8").splitlines()]
    seeds = {g["seed"] for g in gaps}
    if not gaps or not seeds <= set(range(5)):
        raise SystemExit(f"expected gaps of the development seeds 0-4, found seeds {sorted(seeds)}")
    scores = {}
    for name in ("uniform", "sft", "dpo", *CANDIDATES[1:]):
        if name in gaps[0]:
            scores[name] = {
                "first": sum(bool(g[name]["first"]) for g in gaps),
                "any": sum(bool(g[name]["any"]) for g in gaps),
            }
    ranked = [c for c in CANDIDATES if c in scores]
    best = max(ranked, key=lambda c: (scores[c]["first"], scores[c]["any"], -ranked.index(c)))
    shutil.copy(RL / f"{best}.npz", RL / "policy.npz")
    out = {"chosen": best, "gaps": len(gaps), "seeds": sorted(seeds), "admitted": scores}
    (RL / "policy.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
