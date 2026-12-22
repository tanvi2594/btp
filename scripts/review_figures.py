"""Figures for the review of the paper draft, from the final results, with plain labels
(no version, milestone or hypothesis names). System Python with matplotlib.

    python scripts/review_figures.py        # -> docs/paper_review/figures/*.svg and *.png
    python scripts/review_figures.py --report checks   # the same chart for the final report

Intervals are 95% percentile bootstraps over the 20 test seeds (10,000 resamples), as in the
final report's tables. The paper draft's own figures (docs/paper/figures) are not touched.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import make_figures as mf
import matplotlib.pyplot as plt
from make_figures import BASE, INK, INK2, SERIES, style

ROOT = Path(__file__).resolve().parents[1]
FINAL = ROOT / "runs" / "v33_review" / "final"
A79 = ROOT / "runs" / "v33_review" / "review_a79"
TABLES = ROOT / "runs" / "v33_review" / "tables" / "review_tables.json"
OUT = ROOT / "docs" / "paper_review" / "figures"
mf.OUT = OUT
FAMILIES = [f"T{i}" for i in range(1, 11)]
SEEDS = list(range(20, 40))

ARMS = [
    ("static", "Static HTN execution"),
    ("replan", "Full replanning"),
    ("v3_none", "Symbolic ladder only"),
    ("search", "Ladder + library search"),
    ("rl_naive", "Learned policy, no validation"),
    ("v3_rl", "Ladder + learned policy"),
    ("llm_rag", "Ladder + LLM (qwen4-35b-a3b)"),
    ("qwen_rag", "Ladder + LLM (qwen3.8-27b)"),
    ("v3", "Complete system"),
    ("oracle", "Ladder + exhaustive reference"),
]


def rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r.get("family") in FAMILIES and not (
                r.get("status") == "error" and "initial plan" in str(r.get("reason"))
            ):
                out.append(r)
    return out


def metric(r: dict[str, Any], name: str) -> Any:
    return (r.get("metrics") or {}).get(name)


def completed(r: dict[str, Any]) -> bool:
    return (
        r.get("status") == "completed"
        and metric(r, "departures") is not None
        and (metric(r, "departed") == metric(r, "departures"))
    )


def seed_share(
    rs: list[dict[str, Any]], num: Any, den: Any, reps: int = 10_000
) -> tuple[float, float, float, int, int]:
    """Share with a 95% bootstrap interval that resamples whole seeds."""
    per = {s: [0, 0] for s in SEEDS}
    for r in rs:
        if r["seed"] in per:
            per[r["seed"]][0] += num(r)
            per[r["seed"]][1] += den(r)
    k = np.array([per[s][0] for s in SEEDS], float)
    n = np.array([per[s][1] for s in SEEDS], float)
    rng = np.random.default_rng(0)
    idx = rng.integers(0, len(SEEDS), size=(reps, len(SEEDS)))
    boot = 100 * k[idx].sum(1) / np.maximum(1, n[idx].sum(1))
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return 100 * k.sum() / max(1, n.sum()), lo, hi, int(k.sum()), int(n.sum())


def save(fig: Any, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    if OUT.parent.name == "paper_review":  # a PNG to view beside the SVG; the report takes the SVG only
        fig.savefig(OUT / f"{name}.png", dpi=200, bbox_inches="tight", facecolor="white")
    mf.save(fig, name)


def _bars(ax: Any, data: list[tuple[str, tuple[float, float, float, int, int]]], color: str) -> None:
    for i, (_, (pct, lo, hi, _k, _n)) in enumerate(data):
        ax.barh(i, pct, height=0.58, color=color, edgecolor="white")
        ax.plot([lo, hi], [i, i], color=INK, linewidth=1.0)
        for x in (lo, hi):
            ax.plot([x, x], [i - 0.12, i + 0.12], color=INK, linewidth=1.0)
        ax.text(max(hi, pct) + 1.5, i, f"{pct:.0f}", va="center", fontsize=7.5, color=INK2)
    ax.set_yticks(range(len(data)), [d[0] for d in data])
    ax.set_xlim(0, 112)
    ax.set_xticks(range(0, 101, 25))
    style(ax, "x")


def fig_arms() -> None:
    """Replaces the draft's Fig. 3: every arm on the same 199 disrupted banks."""
    shown = [(a, label, rows(FINAL / f"{a}.jsonl")) for a, label in ARMS]
    shown = [(a, label, rs) for a, label, rs in shown if len(rs) >= 190]
    flights = [
        (label, seed_share(rs, lambda r: metric(r, "departed_in_time") or 0, lambda r: metric(r, "departures") or 0))
        for _, label, rs in shown
    ]
    banks = [(label, seed_share(rs, lambda r: int(completed(r)), lambda r: 1)) for _, label, rs in shown]
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(7.4, 0.33 * len(shown) + 0.9), sharey=True)
    _bars(ax, flights, SERIES[0])
    _bars(bx, banks, SERIES[0])
    ax.invert_yaxis()
    ax.set_title("Flights out within the delay limit", fontsize=9)
    bx.set_title("Banks completed", fontsize=9)
    ax.set_xlabel(f"% of {flights[0][1][4]} scheduled departures")
    bx.set_xlabel(f"% of {banks[0][1][4]} disrupted banks")
    fig.tight_layout()
    save(fig, "arms")


def fig_families() -> None:
    """Banks completed by family and arm (item 7)."""
    shown = [(label, rows(FINAL / f"{a}.jsonl")) for a, label in ARMS]
    shown = [(label, rs) for label, rs in shown if len(rs) >= 190]
    fig, ax = plt.subplots(figsize=(7.4, 0.33 * len(shown) + 0.8))
    for i, (_, rs) in enumerate(shown):
        for j, f in enumerate(FAMILIES):
            fr = [r for r in rs if r["family"] == f]
            k, n = sum(completed(r) for r in fr), len(fr)
            step = min(7, int(k / max(1, n) * 7.999))
            face = mf.BLUE_RAMP[step] if k else "white"
            ax.add_patch(plt.Rectangle((j - 0.48, i - 0.46), 0.96, 0.92, facecolor=face, edgecolor=BASE, linewidth=0.5))
            ax.text(j, i, str(k), ha="center", va="center", fontsize=8, color="white" if k and step >= 3 else INK)
    ax.set_xlim(-0.5, len(FAMILIES) - 0.5)
    ax.set_ylim(len(shown) - 0.5, -0.5)
    ax.set_xticks(range(len(FAMILIES)), FAMILIES)
    ax.set_yticks(range(len(shown)), [label for label, _ in shown])
    ax.xaxis.tick_top()
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    ax.set_xlabel("banks completed, of 20 per family (19 in T6)")
    save(fig, "families")


MEANING = {
    None: "would be admitted",
    4: "4 not executable",
    5: "5 breaks a rule",
    6: "6 goal not reached",
    7: "7 undoes protected work",
    8: "8 misses a deadline",
    9: "9 against a procedure",
    10: "10 breaks the rest of the plan",
}


def _shadow(path: Path) -> dict[int | None, int]:
    out: dict[int | None, int] = {}
    for r in rows(path):
        for x in r.get("repairs", []):
            if x.get("gated"):
                k = None if x.get("shadow") is None else int(x["shadow"])
                out[k] = out.get(k, 0) + 1
    return out


def _check_bars(groups: list[tuple[str, dict[int | None, int]]], name: str, xlabel: str) -> None:
    keys = [k for k in MEANING if any(k in c for _, c in groups)]
    fig, ax = plt.subplots(figsize=(7.0, 0.32 * len(keys) * len(groups) + 1.0))
    h = 0.8 / len(groups)
    for g, (label, c) in enumerate(groups):
        total = max(1, sum(c.values()))
        for i, key in enumerate(keys):
            v = 100 * c.get(key, 0) / total
            y = i + (g - (len(groups) - 1) / 2) * h
            ax.barh(
                y,
                v,
                height=h * 0.92,
                color=SERIES[g],
                edgecolor="white",
                label=f"{label} ({total})" if i == 0 else None,
            )
            ax.text(v + 0.8, y, f"{c.get(key, 0)}", va="center", fontsize=7.5, color=INK2)
    ax.set_yticks(range(len(keys)), [MEANING[k] for k in keys])
    ax.invert_yaxis()
    ax.set_xlim(0, 105)
    ax.set_xlabel(xlabel)
    style(ax, "x")
    ax.legend(loc="lower right", fontsize=7.5)
    save(fig, name)


def fig_unvalidated() -> None:
    """Replaces the draft's Fig. 4: the full validator's verdict on repairs executed unchecked."""
    groups = [
        ("Learned policy", _shadow(FINAL / "rl_naive.jsonl")),
        ("Untrained policy (T5, T6)", _shadow(FINAL / "uniform_naive.jsonl")),
        ("LLM qwen4-35b-a3b", _shadow(FINAL / "llm_naive.jsonl")),
        ("LLM qwen3.8-27b", _shadow(FINAL / "qwen_naive.jsonl")),
    ]
    groups = [g for g in groups if g[1]]
    _check_bars(
        groups, "unvalidated", "% of the repairs executed without validation (count at the bar; total in the legend)"
    )


def fig_churn() -> None:
    """Replaces the draft's Fig. 5: share of the remaining plan changed by the first repair."""

    def first(r: dict[str, Any]) -> float | None:
        for x in r.get("repairs", []):
            if x.get("outcome") != "deadline_waived" and x.get("churn") is not None and x.get("remaining"):
                return 100 * float(x["churn"]) / float(x["remaining"])
        return None

    v3 = {(r["family"], r["seed"]): r for r in rows(FINAL / "v3.jsonl")}
    rp = {(r["family"], r["seed"]): r for r in rows(FINAL / "replan.jsonl")}
    pairs = [(first(v3[k]), first(rp[k])) for k in sorted(v3) if k in rp]
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    if not pairs:
        return print("skipped churn")
    fig, ax = plt.subplots(figsize=(6.8, 2.1))
    rng = np.random.default_rng(1)
    for i, vals in enumerate(([a for a, _ in pairs], [b for _, b in pairs])):
        y = i + rng.uniform(-0.15, 0.15, len(vals))
        ax.plot(vals, y, "o", ms=4.5, mfc="none", mec=SERIES[i], mew=1.2)
        med = float(np.median(vals))
        ax.plot([med, med], [i - 0.3, i + 0.3], color=INK, linewidth=2)
        ax.text(med, i - 0.38, f"median {med:.0f}%", ha="center", fontsize=7.5, color=INK2)
    ax.set_yticks([0, 1], ["Local repair (complete system)", "Full replanning"])
    ax.set_ylim(1.6, -0.7)
    ax.set_xlim(0, 100)
    ax.set_xlabel(f"% of the remaining plan changed by the first repair ({len(pairs)} paired episodes, all T2)")
    style(ax, "x")
    save(fig, "churn")


def fig_unseen() -> None:
    """Replaces the draft's Fig. 6: gaps of a family repaired when that family was seen or left out."""
    tab = json.loads(TABLES.read_text(encoding="utf-8")).get("lofo_llm", {}).get("families", {})
    if not tab:
        return print("skipped unseen")
    # the policies and search from the unseen-family evaluation (up to eight proposals; the
    # numbers of the report's Section 4.7), the LLM from the later run on the same gaps
    counts: dict[str, dict[str, int]] = {}
    for line in (ROOT / "runs" / "v33" / "rl" / "lofo_eval.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            c = counts.setdefault(r["family"], {})
            for key, who in (
                ("policy_seen", "sft"),
                ("policy_held_out", "sft_lofo"),
                ("search", "search"),
                ("untrained", "uniform"),
            ):
                c[key] = c.get(key, 0) + int(bool(r[who]["any"]))
    for f, c in counts.items():
        c["llm_within_4"] = tab[f]["llm_within_4"]
        c["gaps"] = tab[f]["gaps"]
    tab = counts
    series = [
        ("Learned policy, family seen (8 proposals)", "policy_seen"),
        ("Learned policy, family left out (8 proposals)", "policy_held_out"),
        ("Bounded search", "search"),
        ("LLM, family removed from memory (4 proposals)", "llm_within_4"),
    ]
    fams = [f for f in FAMILIES if f in tab]
    fig, ax = plt.subplots(figsize=(7.0, 0.62 * len(fams) + 1.0))
    h = 0.8 / (len(series) + 1)
    for s, (label, key) in enumerate([*series, ("Untrained policy (8 proposals)", "untrained")]):
        for i, f in enumerate(fams):
            n = tab[f]["gaps"]
            k = tab[f][key]
            v = 100 * k / n
            y = i + (s - len(series) / 2) * h
            ax.barh(y, v, height=h * 0.92, color=SERIES[s], edgecolor="white", label=label if i == 0 else None)
            ax.text(v + 0.8, y, str(k), va="center", fontsize=6.5, color=INK2)
    ax.set_yticks(range(len(fams)), [f"{f} ({tab[f]['gaps']} gaps)" for f in fams])
    ax.invert_yaxis()
    ax.set_xlim(0, 110)
    ax.set_xlabel("% of the family's gaps on development seeds 0-4 repaired (count at the bar)")
    style(ax, "x")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.0 + 0.9 / (0.62 * len(fams) + 1.0)), ncol=2, fontsize=7)
    save(fig, "unseen")


def fig_checks() -> None:
    """Item 9: the same proposers behind a validator with 6, 8 or 10 checks."""
    have = [p for p in ("uniform_c6", "uniform_c8", "rl_c6", "rl_c8") if (A79 / f"{p}.jsonl").exists()]
    if not have:
        return print("skipped checks: no runs")
    rowsets = [
        (
            "Untrained policy",
            [
                ("format gate", FINAL / "uniform_naive.jsonl"),
                ("6 checks", A79 / "uniform_c6.jsonl"),
                ("8 checks", A79 / "uniform_c8.jsonl"),
                ("10 checks", FINAL / "uniform.jsonl"),
            ],
        ),
        (
            "Learned policy",
            [
                ("format gate", FINAL / "rl_naive.jsonl"),
                ("6 checks", A79 / "rl_c6.jsonl"),
                ("8 checks", A79 / "rl_c8.jsonl"),
                ("10 checks", FINAL / "v3_rl.jsonl"),
            ],
        ),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(8.2, 2.3), sharey=True)
    for ax, (title, arms) in zip(axes, rowsets, strict=True):
        labels, vals, bad = [], [], []
        for label, path in arms:
            rs = rows(path)
            if not rs:
                continue
            labels.append(label)
            vals.append(100 * sum(completed(r) for r in rs) / len(rs))
            bad.append(
                sum(1 for r in rs for x in r.get("repairs", []) if x.get("gated") and x.get("shadow") is not None)
            )
        for i, (v, b) in enumerate(zip(vals, bad, strict=True)):
            ax.barh(i, v, height=0.58, color=SERIES[0], edgecolor="white")
            ax.text(v + 1.5, i, f"{v:.0f}%   {b} passed that all ten refuse", va="center", fontsize=6.5, color=INK2)
        ax.set_yticks(range(len(labels)), labels)
        ax.set_title(title, fontsize=9)
        ax.set_xlim(0, 185)
        ax.set_xticks(range(0, 101, 25))
        style(ax, "x")
    axes[0].invert_yaxis()
    axes[0].set_xlabel("% of banks completed (T5, T6)")
    axes[1].set_xlabel("% of banks completed (T1-T10)")
    fig.tight_layout()
    save(fig, "checks")


FIGURES = {
    "arms": fig_arms,
    "families": fig_families,
    "unvalidated": fig_unvalidated,
    "churn": fig_churn,
    "unseen": fig_unseen,
    "checks": fig_checks,
}


def main() -> None:
    global OUT
    names = sys.argv[1:]
    if names[:1] == ["--report"]:  # the final report's copy (docs/final_report/figures)
        OUT = mf.OUT = ROOT / "docs" / "final_report" / "figures"
        names = names[1:]
    for name in names or list(FIGURES):
        FIGURES[name]()


if __name__ == "__main__":
    main()
