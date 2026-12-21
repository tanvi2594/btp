"""The paper's charts, from the v3.3 results (system Python with matplotlib).

    python scripts/paper_figures.py        # -> docs/paper/figures/*.svg

Style and palette are make_figures.py's: series colours in their fixed order, one blue for a
single magnitude, text never in a series colour. A chart without data is skipped with a message.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import make_figures as mf
import matplotlib.pyplot as plt
from make_figures import BASE, INK, INK2, MUTED, NEUTRAL, SERIES, style

ROOT = Path(__file__).resolve().parents[1]
V33 = ROOT / "runs" / "v33"
mf.OUT = ROOT / "docs" / "paper" / "figures"
FAMILIES = [f"T{i}" for i in range(1, 11)]

ARMS = [
    ("static", "Static HTN execution"),
    ("replan", "Full replanning"),
    ("rl_naive", "Learned policy, no validation"),
    ("v3_none", "Symbolic ladder only"),
    ("search", "Ladder + library search"),
    ("v32", "System without the wider remedies"),
    ("v3", "Complete system"),
    ("oracle", "Ladder + exhaustive reference"),
]


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _bars(ax: Any, rows: list[tuple[str, dict[str, Any], str]]) -> None:
    """Horizontal bars of shares with Wilson intervals."""
    for i, (_, d, color) in enumerate(rows):
        low, high = d["ci"]
        ax.barh(i, d["pct"], height=0.58, color=color, edgecolor="white")
        ax.plot([low, high], [i, i], color=INK, linewidth=1.0)
        for x in (low, high):
            ax.plot([x, x], [i - 0.12, i + 0.12], color=INK, linewidth=1.0)
        ax.text(max(high, d["pct"]) + 1.5, i, f"{d['pct']:.0f}", va="center", fontsize=7.5, color=INK2)
    ax.set_yticks(range(len(rows)), [r[0] for r in rows])
    ax.set_xlim(0, 112)
    ax.set_xticks(range(0, 101, 25))
    style(ax, "x")


def fig_arms() -> None:
    res = read(V33 / "test" / "analysis.json")
    if not res:
        return print("skipped arms: no campaign analysis")
    data = res["all_seeds"]
    names = [(a, label) for a, label in ARMS if a in data]
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(7.2, 0.33 * len(names) + 0.9), sharey=True)
    _bars(ax, [(label, data[a]["flights_in_time"], SERIES[0]) for a, label in names])
    _bars(bx, [(label, data[a]["completed"], SERIES[0]) for a, label in names])
    ax.invert_yaxis()
    ax.set_title("Flights out within the delay limit", fontsize=9)
    bx.set_title("Banks completed", fontsize=9)
    flights, banks = data["v3"]["flights_in_time"]["n"], data["v3"]["completed"]["n"]
    ax.set_xlabel(f"% of {flights} scheduled departures")
    bx.set_xlabel(f"% of {banks} disrupted banks")
    fig.tight_layout()
    mf.save(fig, "arms")


def fig_families() -> None:
    """Banks completed by family and arm, as a labelled grid."""
    res = read(V33 / "test" / "analysis.json")
    if not res:
        return print("skipped families: no campaign analysis")
    names = [(a, label) for a, label in ARMS if a in res["all_seeds"]]
    fig, ax = plt.subplots(figsize=(7.2, 0.33 * len(names) + 0.8))
    for i, (a, _) in enumerate(names):
        for j, f in enumerate(FAMILIES):
            d = res["families"].get(f, {}).get(a)
            if d is None:
                continue
            step = min(7, int(d["k"] / max(1, d["n"]) * 7.999))
            face = mf.BLUE_RAMP[step] if d["k"] else "white"
            ax.add_patch(plt.Rectangle((j - 0.48, i - 0.46), 0.96, 0.92, facecolor=face, edgecolor=BASE, linewidth=0.5))
            ink = "white" if d["k"] and step >= 3 else INK
            ax.text(j, i, str(d["k"]), ha="center", va="center", fontsize=8, color=ink)
    ax.set_xlim(-0.5, len(FAMILIES) - 0.5)
    ax.set_ylim(len(names) - 0.5, -0.5)
    ax.set_xticks(range(len(FAMILIES)), FAMILIES)
    ax.set_yticks(range(len(names)), [label for _, label in names])
    ax.xaxis.tick_top()
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    n = max(d["n"] for x in res["families"].values() for d in x.values())
    fewer = {f: x["v3"]["n"] for f, x in res["families"].items() if x["v3"]["n"] < n}
    note = "".join(f"; {f}: {k}" for f, k in fewer.items())
    ax.set_xlabel(f"banks completed, of {n} per family{note}")
    mf.save(fig, "families")


def fig_unvalidated() -> None:
    """What the validator says about the proposals the unvalidated arms executed."""
    checks: dict[str, dict[str, int]] = {}
    for arm, label in (
        ("rl_naive", "Learned policy"),
        ("uniform_naive", "Untrained policy"),
        ("llm_naive", "LLM with retrieval (qwen4-35b-a3b)"),
        ("qwen_naive", "LLM with retrieval (qwen3.8-27b)"),
    ):
        path = V33 / "test" / f"{arm}.jsonl"
        for r in mf.load(path):
            for x in r.get("repairs", []):
                if x.get("gated"):
                    c = checks.setdefault(label, {})
                    key = "admissible" if x.get("shadow") is None else f"check {x['shadow']}"
                    c[key] = c.get(key, 0) + 1
    if not checks:
        return print("skipped unvalidated: no episodes")
    meaning = {
        "admissible": "would be admitted",
        "check 4": "4 not executable",
        "check 5": "5 breaks a rule",
        "check 6": "6 goal not reached",
        "check 7": "7 undoes protected work",
        "check 8": "8 misses a deadline",
        "check 9": "9 against a procedure",
        "check 10": "10 breaks the rest of the plan",
    }
    keys = [k for k in meaning if any(k in c for c in checks.values())]
    fig, ax = plt.subplots(figsize=(7.0, 0.5 * len(keys) * len(checks) / 1.6 + 0.9))
    h = 0.8 / len(checks)
    for k, (label, c) in enumerate(checks.items()):
        total = sum(c.values())
        for i, key in enumerate(keys):
            v = 100 * c.get(key, 0) / total
            y = i + (k - (len(checks) - 1) / 2) * h
            ax.barh(y, v, height=h * 0.92, color=SERIES[k], edgecolor="white", label=label if i == 0 else None)
            ax.text(v + 0.8, y, f"{c.get(key, 0)}", va="center", fontsize=7.5, color=INK2)
    ax.set_yticks(range(len(keys)), [meaning[k] for k in keys])
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xlabel("% of the repairs executed without validation (count at the bar)")
    style(ax, "x")
    if len(checks) > 1:
        ax.legend(loc="lower right")
    mf.save(fig, "unvalidated")


def fig_policies() -> None:
    """Policies per gap on the development seeds: first proposal, and any of eight."""
    names = [
        ("uniform", "untrained"),
        ("sft", "SFT"),
        ("dpo", "SFT + DPO"),
        ("grpo_t1g8", "GRPO, T = 1, G = 8"),
        ("grpo_t2g8", "GRPO, T = 2, G = 8"),
        ("grpo_t1g16", "GRPO, T = 1, G = 16"),
        ("grpo_t2g16", "GRPO, T = 2, G = 16"),
    ]
    data = mf.load(V33 / "rl" / "eval_gaps.jsonl")
    if not data:
        return print("skipped policies: no evaluation")
    shown = [(k, label) for k, label in names if k in data[0]]
    fig, ax = plt.subplots(figsize=(6.8, 0.36 * len(shown) + 1.0))
    for i, (k, _) in enumerate(shown):
        first = 100 * sum(r[k]["first"] for r in data) / len(data)
        any_ = 100 * sum(r[k]["any"] for r in data) / len(data)
        ax.plot([first, any_], [i, i], color=BASE, linewidth=2, zorder=1)
        ax.plot(first, i, "o", ms=7, color=SERIES[0], label="first proposal" if i == 0 else None, zorder=3)
        ax.plot(any_, i, "o", ms=7, color=SERIES[1], label="any of eight" if i == 0 else None, zorder=2)
        ax.text(max(first, any_) + 2, i, f"{first:.0f} / {any_:.0f}", va="center", fontsize=7.5, color=INK2)
    ax.set_yticks(range(len(shown)), [label for _, label in shown])
    ax.invert_yaxis()
    ax.set_xlim(0, 112)
    ax.set_xlabel(f"% of the {len(data)} gaps where the proposal is admitted")
    style(ax, "x")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.16), ncol=2)
    mf.save(fig, "policies")


def fig_schedulers() -> None:
    res = read(V33 / "test" / "analysis.json")
    if not res or len(res["schedulers"]["arms"]) < 2:
        return print("skipped schedulers: no episodes")
    data = res["schedulers"]["arms"]
    names = [
        ("v3", "CP-SAT"),
        ("s_short", "CP-SAT, an eighth of the limit"),
        ("s_jit", "TOBT-ordered, just in time"),
        ("s_fcfs", "First come, first served"),
        ("s_planner", "Planner's units, at once"),
    ]
    names = [(a, label) for a, label in names if a in data]
    fig, axes = plt.subplots(1, 3, figsize=(7.4, 0.34 * len(names) + 0.95), sharey=True)
    for ax, (key, title) in zip(
        axes[:2], (("flights_in_time", "Flights out in time (%)"), ("completed", "Banks completed (%)")), strict=True
    ):
        _bars(ax, [(label, data[a][key], SERIES[0]) for a, label in names])
        ax.set_title(title, fontsize=9)
    axes[0].invert_yaxis()
    ax = axes[2]
    top = max(data[a]["offblock_delay_mean_min"] or 0 for a, _ in names)
    for i, (a, _) in enumerate(names):
        v = data[a]["offblock_delay_mean_min"]
        if v is not None:
            ax.barh(i, v, height=0.58, color=SERIES[0], edgecolor="white")
            ax.text(v + 0.02 * top, i, f"{v:.1f}", va="center", fontsize=7.5, color=INK2)
    ax.set_xlim(0, 1.2 * top)
    ax.set_title("Mean off-block delay (min)", fontsize=9)
    style(ax, "x")
    fig.tight_layout()
    mf.save(fig, "schedulers")


EXTERNAL = {
    "lama-first": "Fast Downward: LAMA, first plan",
    "gbfs-ff": "Fast Downward: greedy, h_FF",
    "astar-lmcut": "Fast Downward: A*, LM-cut",
    "panda-gbfs (partial order)": "PANDA: greedy, partial order",
    "panda-gbfs (total order)": "PANDA: greedy, total order",
    "panda-astar (partial order)": "PANDA: A*, partial order",
    "panda-astar (total order)": "PANDA: A*, total order",
}


def fig_external() -> None:
    """Mature planners: banks planned by size."""
    res = read(ROOT / "runs" / "planners" / "ext" / "summary.json")
    if not res or "plan" not in res:
        return print("skipped external: no summary")
    sizes = (1, 2, 4, 15)
    names = [m for m in EXTERNAL if any(f"{t}/{m}" in res["plan"] for t in sizes)]
    fig, ax = plt.subplots(figsize=(7.0, 0.36 * (len(names) + 1) + 0.9))
    labels = ["This work: HTN planner", *(EXTERNAL[m] for m in names)]
    for j, t in enumerate(sizes):
        for i, m in enumerate([None, *names]):
            d = None if m is None else res["plan"].get(f"{t}/{m}")
            n = 5 if d is None else d["n"]
            k = 5 if m is None else (d["valid"] if d else 0)
            face = mf.BLUE_RAMP[min(7, int(k / n * 7.999))] if k else "white"
            ax.add_patch(plt.Rectangle((j - 0.48, i - 0.46), 0.96, 0.92, facecolor=face, edgecolor=BASE, linewidth=0.5))
            took = "" if d is None or not k else f"  ({d['wall_s_median']:.{0 if d['wall_s_median'] >= 10 else 1}f} s)"
            if m is not None and d is None:  # never run on this size: not the same as 0 of 5
                ax.text(j, i, "not run", ha="center", va="center", fontsize=7.5, color=MUTED)
                continue
            ink = "white" if k / n > 0.4 else INK
            ax.text(j, i, f"{k}/{n}{took}", ha="center", va="center", fontsize=7.5, color=ink)
    ax.set_xlim(-0.5, len(sizes) - 0.5)
    ax.set_ylim(len(labels) - 0.5, -0.5)
    ax.set_xticks(range(len(sizes)), [f"{t} aircraft" if t > 1 else "1 aircraft" for t in sizes])
    ax.set_yticks(range(len(labels)), labels)
    ax.xaxis.tick_top()
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    ax.set_xlabel("banks planned with a valid plan, of 5 (median wall time)")
    mf.save(fig, "external")


def fig_transfer() -> None:
    """A repair policy in a domain it has never seen (H8)."""
    data = mf.load(V33 / "transfer" / "gaps.jsonl")
    if not data:
        return print("skipped transfer: no evaluation")
    domains = [("apron", "Airport apron"), ("lab", "Laboratory"), ("warehouse", "Warehouse")]
    policies = [
        ("uniform", "untrained", NEUTRAL),
        ("other", "trained on the other two domains", SERIES[0]),
        ("own", "trained on this domain", SERIES[1]),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.7), sharey=True)
    for ax, (key, title) in zip(axes, (("first", "First proposal"), ("any", "Any of eight proposals")), strict=True):
        for i, (d, _) in enumerate(domains):
            mine = [r for r in data if r["domain"] == d]
            for k, (p, label, color) in enumerate(policies):
                v = 100 * sum(r[p][key] for r in mine) / max(1, len(mine))
                y = i + (k - 1) * 0.27
                ax.barh(y, v, height=0.25, color=color, edgecolor="white", label=label if i == 0 else None)
                ax.text(v + 1.2, y, f"{v:.0f}", va="center", fontsize=7.5, color=INK2)
        ax.set_xlim(0, 112)
        ax.set_xticks(range(0, 101, 25))
        ax.set_title(title, fontsize=9)
        ax.set_xlabel("% of gaps with an admitted repair")
        style(ax, "x")
    counts = {d: sum(r["domain"] == d for r in data) for d, _ in domains}
    axes[0].set_yticks(range(len(domains)), [f"{label}\n({counts[d]} gaps)" for d, label in domains])
    axes[0].invert_yaxis()
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=3, fontsize=7.5, bbox_to_anchor=(0.5, 1.08))
    fig.tight_layout()
    mf.save(fig, "transfer")


def fig_sensitivity() -> None:
    """Flights out in time when the assumed values are scaled down and up."""
    # the rerun with the resources sweep scaled once (A74) where it exists, else the v3.3 run
    revised = ROOT / "runs" / "v33_review" / "sensitivity" / "summary.json"
    res = read(revised if revised.exists() else V33 / "sensitivity" / "summary.json")
    if not res:
        return print("skipped sensitivity: no summary")
    label = {
        "atr": "ATR 72 ground times",
        "other": "Times and shares not on the charts",
        "sigma": "Spread of activity times",
        "repairs": "Repair action times",
        "stand_buffer": "Stand buffer",
        "inbound_delay": "Arrival delay",
        "runway": "Runway rate",
        "deadline": "Delay limit",
        "resources": "Vehicles and staff",
    }

    def pct(x: dict[str, Any]) -> float:  # banks completed barely move; the flights show the effect
        return 100 * x["in_time"] / max(1, x["scheduled"])

    base = next(x for x in res if x["sweep"] == "base")
    fig, ax = plt.subplots(figsize=(6.8, 0.36 * len(label) + 1.0))
    for k, (arm, name) in enumerate((("v3", "complete system"), ("replan", "full replanning"))):
        ax.axvline(pct(base[arm]), color=SERIES[k], linewidth=1, linestyle="--", zorder=1)
        for i, sweep in enumerate(label):
            at = {x["level"]: x[arm] for x in res if x["sweep"] == sweep}
            values = [pct(at["low"]), pct(at["high"])]
            ax.plot(values, [i, i], color=BASE, linewidth=2, zorder=2)
            for v, fill in zip(values, ("white", SERIES[k]), strict=True):
                ax.plot(v, i, "o", ms=6.5, color=fill, mec=SERIES[k], mew=1.5, zorder=3)
        ax.plot([], [], "o", ms=6.5, color=SERIES[k], label=name)
    ax.plot([], [], "o", ms=6.5, color="white", mec=MUTED, mew=1.5, label="hollow: values scaled down")
    ax.plot([], [], color=MUTED, linewidth=1, linestyle="--", label="reference values")
    factor = {x["sweep"]: x.get("factor") for x in res if x["level"] == "high"}
    ax.set_yticks(range(len(label)), [f"{v} (±{round(100 * (factor[k] - 1))} %)" for k, v in label.items()])
    ax.invert_yaxis()
    ax.set_xlim(0, 103)
    ax.set_xlabel("% of scheduled flights out in time")
    style(ax, "x")
    ax.legend(loc="upper center", bbox_to_anchor=(0.45, 1.16), ncol=4, fontsize=7.5)
    mf.save(fig, "sensitivity")


FIGURES = {
    "arms": fig_arms,
    "families": fig_families,
    "unvalidated": fig_unvalidated,
    "policies": fig_policies,
    "schedulers": fig_schedulers,
    "external": fig_external,
    "transfer": fig_transfer,
    "sensitivity": fig_sensitivity,
}


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*", help="figures to draw (default: all)")
    ap.add_argument("--report", action="store_true", help="write into the final report's figures, not the paper's")
    args = ap.parse_args()
    if args.report:
        mf.OUT = ROOT / "docs" / "final_report" / "figures"
    for name, make in FIGURES.items():
        if not args.names or name in args.names:
            make()


if __name__ == "__main__":
    main()
