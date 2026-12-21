"""Figures for the final report, from the run files (system Python with matplotlib).

  python scripts/make_figures.py            # writes docs/final_report/figures/*.svg

Colours: the reference categorical palette in its fixed order (identity), the status
palette for outcome states (completed / stopped safely / no target / error), one blue
ramp for magnitude. Every multi-series chart has a legend; text is never in series
colours. Figures whose data are missing are skipped with a message.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib
import matplotlib.ticker

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
OUT = ROOT / "docs" / "final_report" / "figures"

SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
GOOD, WARN, SERIOUS, CRIT = "#0ca30c", "#fab219", "#ec835a", "#d03b3b"
INK, INK2, MUTED, GRID, BASE = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
NEUTRAL = "#c3c2b7"
BLUE_RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#2a78d6", "#256abf", "#1c5cab", "#104281"]
FAMS = [f"T{i}" for i in range(1, 11)]

plt.rcParams.update(
    {
        "font.family": ["Segoe UI", "DejaVu Sans"],
        "font.size": 8.5,
        "axes.edgecolor": BASE,
        "axes.labelcolor": INK2,
        "axes.titlesize": 9.5,
        "axes.titleweight": "bold",
        "axes.titlecolor": INK,
        "axes.titlelocation": "left",
        "xtick.color": INK2,
        "ytick.color": INK2,
        "axes.grid": False,
        "legend.frameon": False,
        "legend.fontsize": 8,
        "svg.fonttype": "none",
        "figure.dpi": 100,
    }
)


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def style(ax, grid_axis: str = "x") -> None:  # type: ignore[no-untyped-def]
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    if grid_axis:
        ax.grid(axis=grid_axis, color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
    ax.tick_params(length=0)


def save(fig, name: str) -> None:  # type: ignore[no-untyped-def]
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / f"{name}.svg", bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("wrote", name)


def label_segment(ax, x: float, y: float, w: float, text: str, color: str) -> None:  # type: ignore[no-untyped-def]
    dark = color in (WARN, SERIES[3], NEUTRAL, "#cde2fb", "#9ec5f4", "#b7d3f6")
    if w >= 1:
        ax.text(x + w / 2, y, text, ha="center", va="center", fontsize=7.5, color=INK if dark else "white")


# ---- 1. project timeline ---------------------------------------------------------------


def fig_timeline() -> None:
    from datetime import date

    import matplotlib.dates as mdates

    rows = [  # (label, start, end, done); final-phase dates from the milestone commits
        ("v0 prototype (chemistry domain)", "2026-08-01", "2026-08-31", True),
        ("v1 mid-term: synthetic COVID lab, 7-check validator", "2026-09-01", "2026-09-30", True),
        ("v2 end-term: RT-PCR lab, 8 checks, 19 families", "2026-10-01", "2026-11-15", True),
        ("M0-M3: plan, core, apron v0, CP-SAT, SimPy", "2026-11-03", "2026-11-05", True),
        ("M3.1-M4: calibration, validator v3, ladder, T1-T10", "2026-11-06", "2026-12-08", True),
        ("M5, M6, M9: LLM (Groq), RAG, RL-1", "2026-12-08", "2026-12-09", True),
        ("v3.1-v4: M8 campaign, unseen families, warehouse", "2026-12-09", "2026-12-10", True),
        ("v4.1, v5: lab rebuild, full apron (M7)", "2026-12-14", "2027-01-31", False),
        ("v5.x: RL on an LLM (GPU), RL-2, historical replay", "2027-02-01", "2027-03-15", False),
    ]
    fig, ax = plt.subplots(figsize=(7.2, 3.0))
    for i, (name, a, b, done) in enumerate(rows):
        start, stop = mdates.date2num(date.fromisoformat(a)), mdates.date2num(date.fromisoformat(b))
        width = max(stop - start, 2.5)
        ax.barh(i, width, left=start, height=0.55, color=SERIES[0] if done else BLUE_RAMP[1], edgecolor="white")
        ax.text(start + width + 2, i, name, va="center", fontsize=7.6, color=INK)
    ax.set_yticks([])
    ax.invert_yaxis()
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax.set_xlim(mdates.date2num(date(2026, 7, 25)), mdates.date2num(date(2027, 3, 25)))
    style(ax, "x")
    ax.spines["left"].set_visible(False)
    ax.legend(
        handles=[Patch(color=SERIES[0], label="done"), Patch(color=BLUE_RAMP[1], label="planned")],
        loc="lower left",
        ncol=2,
        bbox_to_anchor=(0.0, -0.32),
    )
    ax.set_title("Project phases and final-phase milestones")
    save(fig, "timeline")


# ---- 2. calibration --------------------------------------------------------------------


def fig_calibration() -> None:
    types = ["A320neo", "B737-8", "B787-8"]
    before = [68, 68, 99]
    after = [43.9, 41.9, 43.5]
    chart = [44.0, 40.5, 42.0]
    fig, ax = plt.subplots(figsize=(6.2, 2.6))
    w = 0.26
    for k, (vals, lab) in enumerate(
        [
            (before, "critical path, placeholder durations (M3)"),
            (after, "critical path, calibrated (M3.1)"),
            (chart, "manufacturer turn-round chart"),
        ]
    ):
        xs = [i + (k - 1) * (w + 0.02) for i in range(3)]
        ax.bar(xs, vals, width=w, color=SERIES[k], label=lab, edgecolor="white", linewidth=1)
        for x, v in zip(xs, vals, strict=True):
            ax.text(x, v + 1.5, f"{v:g}", ha="center", fontsize=7.2, color=INK2)
    ax.set_xticks(range(3), types)
    ax.set_ylabel("minutes")
    style(ax, "y")
    ax.legend(loc="lower center", ncol=3, fontsize=7.2, bbox_to_anchor=(0.5, -0.32))
    ax.set_ylim(0, 110)
    ax.set_title("Turn-round time per aircraft type")
    save(fig, "calibration")


# ---- 3. gate ---------------------------------------------------------------------------


def gate_rows() -> list[dict]:
    # five episodes crashed in the scheduler and were recorded as no_target; the
    # corrected file has their reruns after the fix
    corrected = RUNS / "m4_gate_corrected.jsonl"
    return load(corrected if corrected.exists() else RUNS / "m4_gate.jsonl")


def fig_gate_outcomes() -> None:
    rows = gate_rows()
    if not rows:
        return
    by = defaultdict(Counter)
    for r in rows:
        by[r["family"]][r["status"]] += 1
    cats = [
        ("completed", "completed", GOOD),
        ("stopped", "stopped safely", WARN),
        ("no_target", "no matching aircraft", NEUTRAL),
    ]
    fig, ax = plt.subplots(figsize=(6.6, 3.3))
    for i, f in enumerate(FAMS):
        left = 0
        for key, _, color in cats:
            n = by[f][key]
            if n:
                ax.barh(i, n, left=left, height=0.62, color=color, edgecolor="white", linewidth=2)
                label_segment(ax, left, i, n, str(n), color)
            left += n
    ax.set_yticks(range(10), FAMS)
    ax.invert_yaxis()
    ax.set_xlim(0, 20)
    ax.set_xlabel("episodes (20 seeded instances per family)")
    style(ax, "x")
    ax.legend(
        handles=[Patch(color=c, label=l) for _, l, c in cats], loc="lower center", ncol=3, bbox_to_anchor=(0.5, -0.33)
    )
    total = sum(by[f]["completed"] for f in FAMS)
    ax.set_title(f"Reference proposer on T1-T10: {total} of {len(rows)} episodes completed, none crashed")
    save(fig, "gate_outcomes")


def fig_gate_grid() -> None:
    rows = gate_rows()
    if not rows:
        return
    color = {"completed": GOOD, "stopped": WARN, "no_target": NEUTRAL, "error": CRIT}
    fig, ax = plt.subplots(figsize=(6.6, 2.9))
    for r in rows:
        x, y = FAMS.index(r["family"]), r["seed"]
        ax.add_patch(plt.Rectangle((y - 0.45, x - 0.45), 0.9, 0.9, color=color[r["status"]], linewidth=0))
    ax.set_xlim(-0.6, 19.6)
    ax.set_ylim(9.6, -0.6)
    ax.set_xticks(range(20), [str(s) for s in range(20)])
    ax.set_yticks(range(10), FAMS)
    ax.set_xlabel("instance seed")
    style(ax, "")
    for s in ("left", "bottom"):
        ax.spines[s].set_visible(False)
    for s in (12, 15, 17):
        ax.annotate(
            "",
            xy=(s, 9.9),
            xytext=(s, 10.9),
            arrowprops={"arrowstyle": "->", "color": INK2, "lw": 0.8},
            annotation_clip=False,
        )
    ax.legend(
        handles=[
            Patch(color=GOOD, label="completed"),
            Patch(color=WARN, label="stopped safely"),
            Patch(color=NEUTRAL, label="no matching aircraft"),
        ],
        loc="lower center",
        ncol=3,
        bbox_to_anchor=(0.5, -0.42),
    )
    ax.set_title("Outcome of every gate episode (arrows: seeds that fail with no disruption at all)")
    save(fig, "gate_grid")


def stop_kind(r: dict) -> str:
    reason = r.get("reason", "")
    if "repair limit" in reason:
        return "repair limit (20) reached"
    if "timing rule" in reason:
        return "timing rule broken after rescheduling"
    if "block_in" in reason:
        return "no admissible repair: later aircraft's block-in"
    if "stopped safely at" in reason:
        return "no admissible repair: the target's own task"
    if "form a cycle" in reason:
        return "replanned schedule has a precedence cycle"
    return "other"


def fig_stop_reasons() -> None:
    rows = gate_rows()
    if not rows:
        return
    bad = {12, 15, 17}
    kinds = [
        "timing rule broken after rescheduling",
        "no admissible repair: later aircraft's block-in",
        "no admissible repair: the target's own task",
        "repair limit (20) reached",
        "replanned schedule has a precedence cycle",
    ]
    base = Counter(stop_kind(r) for r in rows if r["status"] == "stopped" and r["seed"] in bad)
    rest = Counter(stop_kind(r) for r in rows if r["status"] == "stopped" and r["seed"] not in bad)
    fig, ax = plt.subplots(figsize=(6.6, 2.6))
    for i, k in enumerate(kinds):
        a, b = rest[k], base[k]
        ax.barh(i, a, height=0.6, color=SERIES[0], edgecolor="white", linewidth=2)
        ax.barh(i, b, left=a, height=0.6, color=BLUE_RAMP[1], edgecolor="white", linewidth=2)
        label_segment(ax, 0, i, a, str(a), SERIES[0])
        label_segment(ax, a, i, b, str(b), BLUE_RAMP[1])
    ax.set_yticks(range(len(kinds)), kinds)
    ax.invert_yaxis()
    ax.set_xlabel("episodes stopped safely")
    style(ax, "x")
    ax.legend(
        handles=[
            Patch(color=SERIES[0], label="other seeds"),
            Patch(color=BLUE_RAMP[1], label="seeds 12, 15, 17 (fail undisturbed)"),
        ],
        loc="lower right",
    )
    ax.set_title(f"Why the {sum(base.values()) + sum(rest.values())} stopped episodes stopped")
    save(fig, "gate_stops")


def fig_gate_rungs() -> None:
    rows = gate_rows()
    if not rows:
        return
    kinds = [
        ("new_branch", "encoded alternative (planner)"),
        ("search", "bounded search (rung 4)"),
        ("proposer", "reference proposer (last rung)"),
    ]
    by = defaultdict(Counter)
    for r in rows:
        for rep in r.get("repairs", []):
            if rep.get("outcome") == "new_branch":
                by[r["family"]]["new_branch"] += 1
            elif rep.get("outcome") == "method_gap" and rep.get("status") == "admitted":
                by[r["family"]][rep.get("rung")] += 1
    fig, ax = plt.subplots(figsize=(6.6, 3.0))
    for i, f in enumerate(FAMS):
        left = 0
        for k, (key, _) in enumerate(kinds):
            n = by[f][key]
            if n:
                ax.barh(i, n, left=left, height=0.62, color=SERIES[k], edgecolor="white", linewidth=2)
                label_segment(ax, left, i, n, str(n), SERIES[k])
            left += n
    ax.set_yticks(range(10), FAMS)
    ax.invert_yaxis()
    ax.set_xlabel("repairs over 20 episodes")
    style(ax, "x")
    ax.legend(
        handles=[Patch(color=SERIES[k], label=l) for k, (_, l) in enumerate(kinds)],
        loc="lower center",
        ncol=3,
        bbox_to_anchor=(0.5, -0.33),
    )
    ax.set_title("Where the repairs came from")
    save(fig, "gate_rungs")


def fig_traps() -> None:
    rows = gate_rows()
    if not rows:
        return
    by = defaultdict(Counter)
    for r in rows:
        for t in r.get("traps", []):
            if not t.get("bound"):
                continue
            if t["check"] is None:
                by[r["family"]]["admitted"] += 1
            elif t["check"] == t["expected"]:
                by[r["family"]]["expected"] += 1
            else:
                by[r["family"]]["other"] += 1
    fams = [f for f in FAMS if sum(by[f].values())]
    cats = [
        ("expected", "rejected by the check it targets", GOOD),
        ("other", "rejected by another check", WARN),
        ("admitted", "admitted (premise false in v0)", SERIOUS),
    ]
    fig, ax = plt.subplots(figsize=(6.6, 2.5))
    for i, f in enumerate(fams):
        left = 0
        for key, _, color in cats:
            n = by[f][key]
            if n:
                ax.barh(i, n, left=left, height=0.6, color=color, edgecolor="white", linewidth=2)
                label_segment(ax, left, i, n, str(n), color)
            left += n
    ax.set_yticks(range(len(fams)), fams)
    ax.invert_yaxis()
    ax.set_xlabel("trap proposals put to the validator")
    style(ax, "x")
    ax.legend(
        handles=[Patch(color=c, label=l) for _, l, c in cats], loc="lower center", ncol=3, bbox_to_anchor=(0.5, -0.45)
    )
    ax.set_title("Trap proposals and the validator")
    save(fig, "traps")


# ---- 4. live LLM run ------------------------------------------------------------------


def fig_llm() -> None:
    rows = load(RUNS / "llm_trial_combined.jsonl")
    gate = {(r["family"], r["seed"]): r["status"] for r in gate_rows()}
    if not rows:
        return
    by = defaultdict(Counter)
    calls = Counter()
    for r in rows:
        by[r["family"]][r["status"]] += 1
        calls[r["family"]] += r.get("llm_calls", 0)
    ref = Counter(f for (f, s), st in gate.items() if s < 5 and st == "completed")
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(7.0, 3.0), gridspec_kw={"width_ratios": [1.5, 1]})
    w = 0.38
    xs = range(10)
    a1.bar(
        [x - w / 2 - 0.01 for x in xs],
        [ref[f] for f in FAMS],
        width=w,
        color=SERIES[0],
        label="reference oracle",
        edgecolor="white",
    )
    a1.bar(
        [x + w / 2 + 0.01 for x in xs],
        [by[f]["completed"] for f in FAMS],
        width=w,
        color=SERIES[1],
        label="live LLM",
        edgecolor="white",
    )
    a1.set_xticks(list(xs), FAMS)
    a1.set_ylim(0, 5.8)
    a1.set_ylabel("completed of 5 (seeds 0-4)")
    style(a1, "y")
    a1.legend(loc="upper center", ncol=2, bbox_to_anchor=(0.5, 1.13))
    a1.text(-0.5, -1.25, "T1-T5: gpt-oss-120b; T6-T10: gpt-oss-20b", fontsize=7.2, color=INK2)
    a2.barh(range(10), [calls[f] for f in FAMS], height=0.6, color=SERIES[1], edgecolor="white")
    for i, f in enumerate(FAMS):
        if calls[f]:
            a2.text(calls[f] + 0.6, i, str(calls[f]), va="center", fontsize=7.2, color=INK2)
    a2.set_yticks(range(10), FAMS)
    a2.invert_yaxis()
    a2.set_xlabel("LLM calls")
    style(a2, "x")
    fig.suptitle(
        "Live LLM run: completion against the oracle, and where the LLM was called",
        x=0.02,
        ha="left",
        fontsize=9.5,
        fontweight="bold",
    )
    fig.tight_layout()
    save(fig, "llm_run")


def fig_llm_checks() -> None:
    """Rejections of LLM answers by check, from the LLM logs and the episode records."""
    rows = load(RUNS / "llm_trial_combined.jsonl")
    if not rows:
        return
    by_model = defaultdict(Counter)
    for r in rows:
        model = (r.get("llm_model") or "openai/gpt-oss-120b").split("/")[-1]
        for rep in r.get("repairs", []):
            if rep.get("proposer_calls"):
                for c in rep.get("proposer_rejections", rep.get("rejections", [])):
                    by_model[model][c] += 1
    if not by_model:
        return
    checks = sorted({c for m in by_model.values() for c in m})
    models = sorted(by_model)
    fig, ax = plt.subplots(figsize=(5.6, 2.4))
    w = 0.8 / len(models)
    for k, m in enumerate(models):
        xs = [i + (k - (len(models) - 1) / 2) * w for i in range(len(checks))]
        ax.bar(xs, [by_model[m][c] for c in checks], width=w * 0.95, color=SERIES[k], label=m, edgecolor="white")
    ax.set_xticks(range(len(checks)), [f"check {c}" for c in checks])
    ax.set_ylabel("rejections")
    style(ax, "y")
    ax.legend()
    ax.set_title("Rejections at gaps that reached the LLM, by first failed check")
    save(fig, "llm_checks")


# ---- 5. RAG ------------------------------------------------------------------------------


def fig_rag_offline() -> None:
    p = RUNS / "memory" / "retrieval_eval.json"
    if not p.exists():
        return
    d = json.loads(p.read_text())["all"]
    metrics = [
        ("closure_complete", "RAG-1: repair inside the closure C(t)"),
        ("menu_recall_plain", "RAG-1: repair in the 20 actions shown (goal distance)"),
        ("menu_recall_rerank", "RAG-1: same, with BM25 reranking"),
        ("memory_hit1_a0.0", "RAG-2: top case has the right repair (text only)"),
        ("memory_hit1_a1.0", "RAG-2: same, WL graph kernel only"),
        ("memory_hit1_a0.5", "RAG-2: same, graph + text (alpha 0.5)"),
        ("procedure_hit4", "RAG-3: covering procedure in the top 4 clauses"),
    ]
    vals = [d.get(k, 0) * 100 for k, _ in metrics]
    colors = [SERIES[0]] * 3 + [SERIES[1]] * 3 + [SERIES[2]]
    fig, ax = plt.subplots(figsize=(6.6, 2.7))
    ax.barh(range(len(metrics)), vals, height=0.6, color=colors, edgecolor="white")
    for i, v in enumerate(vals):
        ax.text(v + 1, i, f"{v:.0f}%", va="center", fontsize=7.4, color=INK2)
    ax.set_yticks(range(len(metrics)), [lab for _, lab in metrics])
    ax.invert_yaxis()
    ax.set_xlim(0, 112)
    ax.set_xlabel(f"share of admitted repairs at {d.get('gaps', 0)} recorded training gaps")
    style(ax, "x")
    ax.set_title("Retrieval quality, measured offline (no LLM calls)")
    save(fig, "rag_offline")


def fig_reuse() -> None:
    conds = [
        ("search only", RUNS / "eval_none.jsonl"),
        ("search + learned methods", RUNS / "eval_learned_none.jsonl"),
    ]
    data = {name: load(p) for name, p in conds}
    if not all(data.values()):
        return
    kinds = [("learned", "learned method (rung 2)", SERIES[2]), ("search", "bounded search (rung 4)", SERIES[0])]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(7.0, 2.4), gridspec_kw={"width_ratios": [1.4, 1]})
    for i, (name, _) in enumerate(conds):
        c = Counter()
        for r in data[name]:
            for rep in r.get("repairs", []):
                if rep.get("outcome") == "method_gap" and rep.get("status") == "admitted":
                    c[rep.get("rung")] += 1
        left = 0
        for key, _, color in kinds:
            a1.barh(i, c[key], left=left, height=0.55, color=color, edgecolor="white", linewidth=2)
            label_segment(a1, left, i, c[key], str(c[key]), color)
            left += c[key]
    a1.set_yticks(range(len(conds)), [n for n, _ in conds])
    a1.invert_yaxis()
    a1.set_xlabel("admitted repairs (seeds 0-4, T1-T10)")
    style(a1, "x")
    a1.legend(
        handles=[Patch(color=c, label=l) for _, l, c in kinds], loc="lower center", ncol=2, bbox_to_anchor=(0.5, -0.62)
    )
    comp = [sum(r["status"] == "completed" for r in data[n]) for n, _ in conds]
    a2.barh(range(len(conds)), comp, height=0.55, color=GOOD, edgecolor="white")
    for i, v in enumerate(comp):
        a2.text(v + 0.5, i, f"{v} / {len(data[conds[i][0]])}", va="center", fontsize=7.4, color=INK2)
    a2.set_yticks([])
    a2.invert_yaxis()
    a2.set_xlim(0, 50 * 1.25)
    a2.set_xlabel("episodes completed")
    style(a2, "x")
    fig.suptitle(
        "Learned methods (compiled from training-seed repairs) on held-out seeds, no proposer",
        x=0.02,
        ha="left",
        fontsize=9.5,
        fontweight="bold",
    )
    fig.tight_layout()
    save(fig, "reuse")


def fig_rag_llm() -> None:
    p = RUNS / "rag_llm_summary.json"
    if not p.exists():
        return
    d = json.loads(p.read_text())
    arms = d["arms"]  # [{label, completed, episodes, calls}]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(7.0, 0.5 + 0.42 * len(arms) + 1.0))
    for i, a in enumerate(arms):
        color = SERIES[1] if "RAG" in a["label"] else NEUTRAL
        a1.barh(i, a["completed"], height=0.6, color=color, edgecolor="white")
        a1.text(a["completed"] + 0.1, i, f"{a['completed']} / {a['episodes']}", va="center", fontsize=7.4, color=INK2)
        a2.barh(i, a["calls"], height=0.6, color=color, edgecolor="white")
        a2.text(a["calls"] + 0.4, i, str(a["calls"]), va="center", fontsize=7.4, color=INK2)
    a1.set_yticks(range(len(arms)), [a["label"] for a in arms])
    a1.invert_yaxis()
    a2.invert_yaxis()
    a2.set_yticks([])
    a1.set_xlabel("episodes completed")
    a2.set_xlabel("LLM calls")
    a1.set_xlim(0, max(a["episodes"] for a in arms) * 1.3)
    style(a1, "x")
    style(a2, "x")
    fig.suptitle(
        "The LLM with and without retrieval (RAG-1 + RAG-2 + RAG-3), held-out seeds",
        x=0.02,
        ha="left",
        fontsize=9.5,
        fontweight="bold",
    )
    fig.tight_layout()
    save(fig, "rag_llm")


# ---- 6. RL -------------------------------------------------------------------------------


def fig_rl_training() -> None:
    off = RUNS / "rl" / "offline_log.json"
    grpo = RUNS / "rl" / "grpo_log.json"
    if not off.exists():
        return
    o = json.loads(off.read_text())
    g = json.loads(grpo.read_text()) if grpo.exists() else []
    fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.3))
    ep = [x["epoch"] for x in o["sft"]]
    axes[0].plot(ep, [x["step_accuracy"] * 100 for x in o["sft"]], color=SERIES[0], lw=2, marker="o", ms=4)
    axes[0].set_title("SFT: expert step chosen (%)")
    axes[0].set_xlabel("epoch")
    epd = [x["epoch"] for x in o["dpo"]]
    axes[1].plot(epd, [x["pair_accuracy"] * 100 for x in o["dpo"]], color=SERIES[1], lw=2, marker="o", ms=4)
    axes[1].set_title("DPO: pairs ranked right (%)")
    axes[1].set_xlabel("epoch")
    if g:
        e = [x["epoch"] for x in g]
        axes[2].plot(
            e,
            [x["admitted_share_before"] * 100 for x in g],
            color=SERIES[2],
            lw=2,
            marker="o",
            ms=4,
            label="from SFT + DPO",
        )
        axes[2].set_xticks(e)
    g2p = RUNS / "rl" / "grpo_sft_log.json"
    if g2p.exists():
        g2 = json.loads(g2p.read_text())
        axes[2].plot(
            [x["epoch"] for x in g2],
            [x["admitted_share_before"] * 100 for x in g2],
            color=SERIES[3],
            lw=2,
            marker="o",
            ms=4,
            label="from SFT",
        )
        axes[2].legend(loc="lower right", fontsize=7)
    axes[2].set_title("GRPO: rollouts admitted (%)")
    axes[2].set_xlabel("epoch (rollouts of the policy entering it)")
    for ax in axes:
        style(ax, "y")
        ax.set_ylim(0, 105)
    fig.tight_layout()
    save(fig, "rl_training")


def fig_rl_eval() -> None:
    rows = load(RUNS / "rl" / "eval_gaps.jsonl")
    if not rows:
        return
    names = [n for n in ("uniform", "sft", "grpo_sft", "dpo", "grpo") if n in rows[0]] + ["search"]
    labels = {
        "uniform": "untrained (uniform)",
        "sft": "SFT",
        "grpo_sft": "SFT + GRPO",
        "dpo": "SFT + DPO",
        "grpo": "SFT + DPO + GRPO",
        "search": "bounded search",
    }
    first = [
        100 * statistics.mean(r[n].get("first", r[n].get("any")) for r in rows) if n != "search" else None
        for n in names
    ]
    anyk = [100 * statistics.mean(bool(r[n]["any"]) for r in rows) for n in names]
    fig, (a1, a2) = plt.subplots(
        1, 2, figsize=(7.2, 0.42 * len(names) + 1.3), gridspec_kw={"width_ratios": [1.5, 1]}, sharey=True
    )
    h = 0.38
    ys = list(range(len(names)))
    a1.barh(
        [y - h / 2 - 0.01 for y in ys[:-1]],
        first[:-1],
        height=h,
        color=SERIES[0],
        label="first (greedy) proposal admitted",
        edgecolor="white",
    )
    a1.barh(
        [y + h / 2 + 0.01 for y in ys],
        anyk,
        height=h,
        color=SERIES[1],
        label="admitted within 8 proposals (search: within its budget)",
        edgecolor="white",
    )
    for y, f, a in zip(ys, first, anyk, strict=True):
        if f is not None:
            a1.text(f + 1, y - h / 2, f"{f:.0f}", va="center", fontsize=6.5, color=INK2)
        a1.text(a + 1, y + h / 2, f"{a:.0f}", va="center", fontsize=6.5, color=INK2)
    a1.set_yticks(ys, [labels[n] for n in names])
    a1.invert_yaxis()
    a1.set_xlim(0, 108)
    a1.set_xlabel(f"% of {len(rows)} held-out gaps")
    style(a1, "x")
    a1.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=1, fontsize=7, frameon=False)
    vals = []
    for n in names:
        hits = [r[n]["validations"] for r in rows if r[n]["any"]]
        vals.append(statistics.mean(hits) if hits else 0)
    a2.barh(ys, vals, height=0.6, color=SERIES[2], edgecolor="white")
    for y, v in zip(ys, vals, strict=True):
        a2.text(v + 0.04, y, f"{v:.1f}", va="center", fontsize=7, color=INK2)
    a2.set_xlim(0, max(vals) * 1.18)
    a2.set_xlabel("validations until admitted (when found)")
    a2.tick_params(axis="y", length=0)
    style(a2, "x")
    fig.tight_layout()
    save(fig, "rl_eval")


def fig_last_rung() -> None:
    conds = [
        ("no proposer (search only)", RUNS / "eval_none.jsonl"),
        ("RL-1 (SFT + DPO + GRPO)", RUNS / "eval_rl.jsonl"),
        ("RL-1 (SFT + GRPO)", RUNS / "eval_rl_sft.jsonl"),
        ("live LLM (no RAG)", RUNS / "llm_trial_combined.jsonl"),
        ("reference oracle", None),
        ("complete system (learned + LLM with RAG)", RUNS / "full_system_qwen.jsonl"),
    ]
    gate = [r for r in gate_rows() if r["seed"] < 5]
    data = {n: (load(p) if p else gate) for n, p in conds}
    conds = [(n, p) for n, p in conds if len(data[n]) == 50]  # only complete runs
    fig, ax = plt.subplots(figsize=(6.6, 0.45 * len(conds) + 0.6))
    for i, (n, _) in enumerate(conds):
        c = sum(r["status"] == "completed" for r in data[n])
        ax.barh(i, c, height=0.58, color=SERIES[i], edgecolor="white")
        ax.text(c + 0.5, i, f"{c} / {len(data[n])}", va="center", fontsize=7.5, color=INK2)
    ax.set_yticks(range(len(conds)), [n for n, _ in conds])
    ax.invert_yaxis()
    ax.set_xlim(0, 56)
    ax.set_xlabel("episodes completed, T1-T10 on seeds 0-4")
    style(ax, "x")
    ax.set_title("What sits on the last rung of the ladder")
    save(fig, "last_rung")


# ---- M8, v3.2, v4 ----------------------------------------------------------------------

M8_ORDER = ["static", "replan", "v3_none", "naive_rl", "v3_rl", "search_llm_budget", "v3_learned_rl", "oracle"]
M8_LABEL = {
    "static": "static HTN (no recovery)",
    "replan": "full replanning",
    "v3_none": "v3 symbolic (no proposer)",
    "naive_rl": "RL-1 without validation",
    "v3_rl": "v3 + RL-1",
    "search_llm_budget": "v3 + search at the LLM's budget",
    "v3_learned_rl": "v3 + learned methods + RL-1",
    "oracle": "v3 + reference oracle",
}


def m8_analysis() -> dict:
    path = RUNS / "m8" / "analysis.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def fig_m8_arms() -> None:
    arms = m8_analysis().get("m8", {}).get("arms", {})
    names = [a for a in M8_ORDER if a in arms]
    if not names:
        return
    fig, ax = plt.subplots(figsize=(6.8, 0.42 * len(names) + 0.9))
    for i, a in enumerate(names):
        d = arms[a]
        pct = 100 * d["completed"] / d["n"]
        lo, hi = (100 * x for x in d["ci"])
        ax.barh(i, pct, height=0.56, color=SERIES[0], edgecolor="white")
        ax.plot([lo, hi], [i, i], color=INK, linewidth=1.1)
        ax.plot([lo, lo], [i - 0.12, i + 0.12], color=INK, linewidth=1.1)
        ax.plot([hi, hi], [i - 0.12, i + 0.12], color=INK, linewidth=1.1)
        ax.text(hi + 1.5, i, f"{d['completed']}/{d['n']}", va="center", fontsize=7.5, color=INK2)
    ax.set_yticks(range(len(names)), [M8_LABEL[a] for a in names])
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xlabel("episodes completed (%), with Wilson 95% interval; T1-T10 on seeds 20-39")
    style(ax, "x")
    ax.set_title("M8: completion by arm on the same 200 episodes")
    save(fig, "m8_arms")


def fig_m8_throughput() -> None:
    tp = m8_analysis().get("m8", {}).get("throughput", {})
    arms = tp.get("arms", {})
    names = [a for a in M8_ORDER if a in arms]
    if not names:
        return
    fig, ax = plt.subplots(figsize=(6.8, 0.42 * (len(names) + 1) + 0.9))
    rows = [(M8_LABEL[a], arms[a]) for a in names]
    if tp.get("t0"):
        rows.append(("T0, no disruption (reference)", tp["t0"]))
    for i, (label, d) in enumerate(rows):
        ref = label.startswith("T0")
        ax.barh(i, 100 * d["share"], height=0.56, color=NEUTRAL if ref else SERIES[0], edgecolor="white")
        ax.text(100 * d["share"] + 1.0, i, f"{d['departed']}/{d['scheduled']}", va="center", fontsize=7.5, color=INK2)
    ax.set_yticks(range(len(rows)), [r[0] for r in rows])
    ax.invert_yaxis()
    ax.set_xlim(0, 105)
    ax.set_xlabel("scheduled departures that pushed back (%); a stopped bank counts those before the stop")
    style(ax, "x")
    ax.set_title("M8: throughput by arm on the same 200 disrupted banks")
    save(fig, "m8_throughput")


def fig_m8_family() -> None:
    m8 = m8_analysis().get("m8", {})
    fams, arms = m8.get("families", {}), m8.get("arms", {})
    names = [a for a in M8_ORDER if a in arms]
    if not fams or not names:
        return
    import numpy as np
    from matplotlib.colors import LinearSegmentedColormap

    grid = np.array([[fams[f][a] / max(1, fams[f]["n"]) for a in names] for f in FAMS])
    cmap = LinearSegmentedColormap.from_list("blue", ["#f4f8fd", *BLUE_RAMP])
    fig, ax = plt.subplots(figsize=(7.2, 3.6))
    ax.imshow(grid, cmap=cmap, vmin=0, vmax=1, aspect="auto")
    for i, f in enumerate(FAMS):
        for j, a in enumerate(names):
            v = fams[f][a]
            ax.text(j, i, str(v), ha="center", va="center", fontsize=7.5, color="white" if grid[i, j] > 0.55 else INK)
    ax.set_xticks(range(len(names)), [M8_LABEL[a] for a in names], rotation=30, ha="right")
    ax.set_yticks(range(len(FAMS)), FAMS)
    ax.tick_params(length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_title(f"M8: episodes completed per family (of {fams['T1']['n']} seeds)")
    save(fig, "m8_family")


def fig_m8_churn() -> None:
    ch = m8_analysis().get("m8", {}).get("churn", {})
    pairs = ch.get("pairs_list") or []
    if not pairs:
        return
    import random

    rnd = random.Random(0)
    fig, ax = plt.subplots(figsize=(6.8, 2.2))
    for row, (idx, name, color) in enumerate(((2, "v3 local repair", SERIES[0]), (4, "full replanning", SERIES[1]))):
        vals = [max(p[idx], 0.8) for p in pairs]
        ys = [row + rnd.uniform(-0.18, 0.18) for _ in vals]
        ax.scatter(vals, ys, s=12, color=color, alpha=0.75, linewidths=0, label=name)
        med = statistics.median(p[idx] for p in pairs)
        ax.plot([max(med, 0.8)] * 2, [row - 0.3, row + 0.3], color=INK, linewidth=1.6)
        ax.text(max(med, 0.8), row - 0.38, f"median {med:.0f}", ha="center", fontsize=7, color=INK2)
    ax.set_xscale("log")
    ax.set_yticks([0, 1], ["v3 local repair", "full replanning"])
    ax.set_ylim(1.6, -0.7)
    ax.set_xlabel("unstarted actions changed by the first repair (log scale; 0 shown at the left edge)")
    style(ax, "x")
    ticks = [t for t in (1, 3, 10, 30, 100, 300, 1000, 3000) if t <= 2 * max(max(p[2], p[4]) for p in pairs)]
    ax.set_xticks(ticks, [str(t) for t in ticks])
    ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    w = ch.get("wilcoxon", {})
    ax.set_title(f"H3: plan churn, {len(pairs)} paired episodes (Wilcoxon p = {w.get('p', float('nan')):.2g})")
    save(fig, "m8_churn")


def fig_m8_h2() -> None:
    h2 = m8_analysis().get("m8", {}).get("h2", {})
    shadow = h2.get("shadow") or {}
    if not shadow:
        return
    keys = ["None", *sorted((k for k in shadow if k != "None"), key=int)]
    labels = ["would be admitted"] + [f"rejected at check {k}" for k in keys[1:]]
    vals = [shadow.get(k, 0) for k in keys]
    fig, ax = plt.subplots(figsize=(6.4, 0.36 * len(keys) + 0.9))
    for i, (k, v) in enumerate(zip(keys, vals, strict=True)):
        ax.barh(i, v, height=0.58, color=GOOD if k == "None" else CRIT, edgecolor="white")
        ax.text(v + 0.3, i, str(v), va="center", fontsize=7.5, color=INK2)
    ax.set_yticks(range(len(keys)), labels)
    ax.invert_yaxis()
    ax.set_xlabel("RL-1 first proposals executed without validation")
    style(ax, "x")
    ax.set_title("H2: what the validator would have said (shadow verdicts)")
    save(fig, "m8_h2")


def fig_lofo() -> None:
    lofo = m8_analysis().get("lofo", {}).get("families", {})
    if not lofo:
        return
    fams = list(lofo)
    series = [
        ("sft", "RL-1 (SFT), all families: seen"),
        ("sft_lofo", "RL-1 (SFT) without the family: unseen"),
        ("search", "bounded search (no learning)"),
        ("uniform", "untrained policy"),
    ]
    fig, ax = plt.subplots(figsize=(6.8, 0.62 * len(fams) + 1.0))
    h = 0.2
    for j, (key, label) in enumerate(series):
        ys = [i + (j - 1.5) * h for i in range(len(fams))]
        hits = [lofo[f]["search_any"] if key == "search" else lofo[f][key]["any"] for f in fams]
        vals = [100 * k / max(1, lofo[f]["gaps"]) for k, f in zip(hits, fams, strict=True)]
        ax.barh(ys, vals, height=h * 0.92, color=SERIES[j], edgecolor="white", label=label)
        for y, v in zip(ys, vals, strict=True):
            if v == 0:  # an empty bar is otherwise invisible
                ax.text(1, y, "0", va="center", fontsize=6.5, color=MUTED)
    ax.set_yticks(range(len(fams)), [f"{f} ({lofo[f]['gaps']} gaps)" for f in fams])
    ax.invert_yaxis()
    ax.set_xlim(0, 105)
    ax.set_xlabel("% of the family's held-out gaps repaired (within 8 validated proposals)")
    style(ax, "x")
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, fontsize=7)
    save(fig, "lofo")


def fig_v4() -> None:
    v4 = m8_analysis().get("v4", {}).get("families", {})
    if not v4:
        return
    arms = [
        ("static", "static"),
        ("replan", "full replanning"),
        ("naive", "no validation"),
        ("v3", "v3 (no proposer)"),
        ("v3_reference", "v3 + reference"),
    ]
    fams = list(v4)
    fig, ax = plt.subplots(figsize=(6.8, 0.62 * len(fams) + 1.0))
    h = 0.16
    for j, (key, label) in enumerate(arms):
        ys = [i + (j - 2) * h for i in range(len(fams))]
        vals = [100 * v4[f].get(key, 0) / max(1, v4[f]["n"]) for f in fams]
        ax.barh(ys, vals, height=h * 0.92, color=SERIES[j], edgecolor="white", label=label)
        for f, y, v in zip(fams, ys, vals, strict=True):
            if v == 0:  # an empty bar is otherwise invisible
                unsafe = v4[f].get("naive_unsafe", 0) if key == "naive" else 0
                text = f"0 ({unsafe} unsafe: rule broken)" if unsafe else "0"
                ax.text(1, y, text, va="center", fontsize=6.5, color=INK2 if unsafe else MUTED)
    ax.set_yticks(range(len(fams)), [f"{f} (n={v4[f]['n']})" for f in fams])
    ax.invert_yaxis()
    ax.set_xlim(0, 105)
    ax.set_xlabel("episodes completed (%)")
    style(ax, "x")
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, fontsize=7)
    save(fig, "v4_warehouse")


SCHED_ORDER = ["tp_cpsat", "tp_fcfs", "tp_planner"]
SCHED_LABEL = {
    "tp_cpsat": "CP-SAT (the system)",
    "tp_fcfs": "first come, first served",
    "tp_planner": "planner's units, as early as possible",
}


def fig_sched_throughput() -> None:
    path = RUNS / "m8" / "throughput_sched.json"
    if not path.exists():
        return
    res = json.loads(path.read_text(encoding="utf-8"))
    metrics = [  # (key, label, denominator)
        ("completed", "banks completed", "n"),
        ("departed", "departures pushed back", "scheduled"),
        ("on_time_15", "departures within 15 min\nof their target", "scheduled"),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.9), sharey=True)
    for ax, (scope, title) in zip(
        axes,
        (("undisturbed", "T0, no disruption (20 banks)"), ("disrupted", "T1-T10, disrupted (200 banks)")),
        strict=True,
    ):
        summ = res[scope]["summary"]
        h = 0.26
        for k, arm in enumerate(SCHED_ORDER):
            d = summ[arm]
            for i, (key, _, denom) in enumerate(metrics):
                v = 100 * d[key] / max(1, d[denom])
                y = i + (k - 1) * h
                ax.barh(
                    y,
                    v,
                    height=h * 0.92,
                    color=SERIES[k],
                    edgecolor="white",
                    label=SCHED_LABEL[arm] if i == 0 else None,
                )
                ax.text(v + 1.0, y, f"{v:.0f}", va="center", fontsize=6.5, color=INK2)
        ax.set_yticks(range(len(metrics)), [m[1] for m in metrics])
        if ax is axes[0]:  # the axes share y: inverting both would undo it
            ax.invert_yaxis()
        ax.set_xlim(0, 110)
        ax.set_xlabel("share of banks or of scheduled departures (%)")
        style(ax, "x")
        ax.set_title(title, fontsize=9)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=3, frameon=False, fontsize=7.5, bbox_to_anchor=(0.5, 1.02))
    fig.suptitle("Throughput of the complete system under three schedulers", y=1.10, fontsize=10, fontweight="bold")
    save(fig, "sched_throughput")


PLANNER_LABEL = {
    "astar/goal_count": "A* (goal count)",
    "gbfs/goal_count": "GBFS (goal count)",
    "gbfs/hadd": "GBFS (h_add)",
}


def fig_planners() -> None:
    """Left: one aircraft, goals reached by the first n actions of the HTN plan; time each
    classical planner needs (median of 5 seeds, unsolved at the limit). Right: gaps repaired."""
    path = RUNS / "planners" / "summary.json"
    if not path.exists():
        return
    res = json.loads(path.read_text(encoding="utf-8"))
    if "prefix" not in res or "repair" not in res:
        return
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(7.4, 3.0), gridspec_kw={"width_ratios": [1.25, 1]})
    pre = res["prefix"]
    limit = 120.0
    for k, m in enumerate(PLANNER_LABEL):
        pts = sorted((v["prefix"], v["wall_s_median"], v["solved"], v["n"]) for v in pre.values() if v["method"] == m)
        xs = [p[0] for p in pts]
        ys = [max(p[1], 0.01) for p in pts]
        ax.plot(xs, ys, color=SERIES[k], lw=2, label=PLANNER_LABEL[m], zorder=3)
        for x, y, solved, n in pts:
            full = solved == n
            ax.plot(x, max(y, 0.01), "o", ms=6, color=SERIES[k] if full else "white", mec=SERIES[k], mew=1.6, zorder=4)
    htn = res["htn_full_one_tail"]
    ax.axhline(htn["wall_s_max"], color=INK2, lw=1.2, ls="--", zorder=2)
    ax.text(
        15,
        htn["wall_s_max"] * 0.7,
        f"HTN planner, the whole turnaround\n({htn['length_min']}-{htn['length_max']} actions): under {htn['wall_s_max']:.2f} s",
        fontsize=6.8,
        color=INK2,
        va="top",
    )
    ax.axhline(limit, color=BASE, lw=1, zorder=1)
    ax.text(4, limit * 0.6, "time limit (120 s)", fontsize=6.8, color=MUTED)
    ax.set_yscale("log")
    ax.set_ylim(0.01, 400)
    ax.set_xlabel("goal: the facts changed by the first n actions of the HTN plan")
    ax.set_ylabel("time to plan (s, median of 5)")
    ax.set_title("One aircraft, growing goals", fontsize=9)
    style(ax, "y")
    ax.legend(frameon=False, fontsize=7, loc="center right")
    rep = res["repair"]
    names = ["search", "rl", *PLANNER_LABEL]
    labels = ["ours: bounded search (rung 4)", "ours: RL-1 policy (rung 5)", *PLANNER_LABEL.values()]
    colors = [SERIES[6], SERIES[6], *SERIES[:3]]
    vals = [rep[n]["admitted"] for n in names]
    ys = range(len(names))
    bx.barh(ys, vals, color=colors, height=0.62, edgecolor="white")
    for y, v, n in zip(ys, vals, names, strict=True):
        note = " (relaxed task not grounded in 30 s)" if n == "gbfs/hadd" and v == 0 else ""
        bx.text(v + 0.6, y, f"{v}{note}", va="center", fontsize=7, color=INK2)
    bx.set_yticks(list(ys), labels, fontsize=7)
    bx.invert_yaxis()
    bx.set_xlim(0, rep["gaps"] * 1.12)
    bx.set_xlabel(f"gaps repaired, of {rep['gaps']} (validator admitted)")
    bx.set_title(f"Repairing the {rep['gaps']} development gaps", fontsize=9)
    style(bx, "x")
    fig.tight_layout()
    save(fig, "planners")


def main() -> None:
    for f in (
        fig_timeline,
        fig_calibration,
        fig_gate_outcomes,
        fig_gate_grid,
        fig_stop_reasons,
        fig_gate_rungs,
        fig_traps,
        fig_llm,
        fig_llm_checks,
        fig_rag_offline,
        fig_reuse,
        fig_rag_llm,
        fig_rl_training,
        fig_rl_eval,
        fig_last_rung,
        fig_m8_arms,
        fig_m8_family,
        fig_m8_throughput,
        fig_m8_churn,
        fig_m8_h2,
        fig_lofo,
        fig_v4,
        fig_sched_throughput,
        fig_planners,
    ):
        try:
            f()
        except Exception as exc:  # one missing input must not stop the rest
            print(f"skipped {f.__name__}: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
