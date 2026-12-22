"""Fill the numbers of the technical revision that change while runs finish (``@@NAME@@`` in
docs/final_report/report.md): CPU episodes reproduced, passing tests, and the coverage of the
main model's run on all families. Run after ``runs/v33_review/assemble.sh``.

    uv run python scripts/fill_report_numbers.py [--tests N]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs" / "final_report" / "report.md"
FINAL = ROOT / "runs" / "v33_review" / "final"
FACTORIAL = ("llm_rag", "llm_plain", "llm_naive", "llm_plain_naive")
FAMILIES = [f"T{i}" for i in range(1, 11)]


def rows(arm: str) -> list[dict]:
    path = FINAL / f"{arm}.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def leading_seeds(arm: str) -> int:
    """Seeds 20, 21, ... that every family has run, in a row."""
    have = {(r["family"], r["seed"]) for r in rows(arm)}
    n = 0
    while all((f, 20 + n) in have for f in FAMILIES):
        n += 1
    return n


def values(tests: int | None) -> dict[str, str]:
    repro = json.loads((FINAL / "reproduction.json").read_text(encoding="utf-8"))
    same = repro["compared"].get("cpu same", 0)
    if repro["cpu_differences"]:
        raise SystemExit(f"CPU traces differ: {repro['cpu_differences'][:5]}")
    lead = [leading_seeds(a) for a in FACTORIAL]
    lo, hi = min(lead), max(lead)
    seeds = f"20-{19 + lo}" if lo == hi else f"20-{19 + lo} to 20-{19 + hi}"
    rag = rows("llm_rag")
    asked = sum(1 for r in rag if r.get("llm_calls"))
    done = sum(len(rows(a)) for a in (*FACTORIAL, "chathtn"))
    out = {
        "CPU_SAME": f"{same:,}",
        "LLM_SEEDS": seeds,
        "LLM_ASKED": f"{asked} of {len(rag)}",
        "LLM_DONE": f"{done:,}",
        "CHAT_DONE": str(sum(1 for r in rows("chathtn") if "initial plan failed" not in (r.get("reason") or ""))),
    }
    out |= second_model() | combined() | main_model() | v33_agreement() | natural_counts() | natural_details()
    if tests is not None:
        out["TESTS"] = str(tests)
    return out


def _p(p: float) -> str:
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import paper_tables

    return paper_tables.pval(p)


def _cmp(c: dict) -> str:
    low, high = c.get("seed_ci_pp") or c["ci_pp"]
    return (
        f"{c['difference_pp']:+.1f} points (95% CI {low:+.1f} to {high:+.1f} over seeds; Holm p = "
        f"{_p(c.get('p_seed_holm', c.get('p_holm', c['p'])))})"
    )


def main_model() -> dict[str, str]:
    """The LLM arms on all families: outcomes, requests and the paired comparisons of analysis.json."""
    res = json.loads((FINAL / "analysis.json").read_text(encoding="utf-8")).get("llm_all_families") or {}
    arms, comps = res.get("arms") or {}, res.get("comparisons") or {}
    out: dict[str, str] = {}
    run = [len(rows(a)) for a in FACTORIAL]
    out["LLM_RUN"] = "all 200 slots" if min(run) >= 200 else f"{min(run)} to {max(run)} of the 200 slots"
    left = 1000 - sum(len(rows(a)) for a in (*FACTORIAL, "chathtn"))
    out["LLM_LEFT"] = f"{left:,}"
    q_arms = ("qwen_rag", "qwen_naive", "qwen_plain", "qwen_plain_naive")
    q_left = sum(max(0, 200 - len(rows(a))) for a in q_arms)
    out["Q_LEFT"] = f"{q_left} of 800"
    rate = (
        "The providers' rate limits (HTTP 429 for hours at a time from the main model's; 200,000 tokens a day per "
        "account on Groq's free tier for the second model)"
    )
    if left <= 0 and q_left <= 0:
        out["LLM_LIMIT_TITLE"] = "The LLM ran under rate limits."
        out["LLM_LIMIT_BODY"] = (
            f"{rate} spread the runs over two days, but every arm ran every bank, and an answer is replayed from the "
            "exact answer store whenever it was asked. The second model's T5 and T6 banks with retrieval come from "
            "the version 3.3 run."
        )
    else:
        unrun = []
        if left > 0:
            unrun.append(f"{left:,} of the main model's 1,000 episodes")
        if q_left > 0:
            unrun.append(f"{q_left} of the second model's 800")
        out["LLM_LIMIT_TITLE"] = "The LLM on all families is not complete in every arm."
        out["LLM_LIMIT_BODY"] = (
            f"{rate} left {' and '.join(unrun)} unrun at the time of this report, nearly all of them banks where "
            "the model is asked. Comparisons use only the banks both arms ran. The second model's T5 and T6 banks with "
            "retrieval come from the version 3.3 run."
        )
    for arm, tag in (("llm_rag", "MA_RAG"), ("llm_plain", "MA_PLAIN"), ("chathtn", "CH")):
        if arm in arms:
            x = arms[arm]
            valid = [r for r in rows(arm) if r.get("status") in ("completed", "stopped")]
            out[tag] = f"{x['completed']['k']} of {x['completed']['n']}"
            out[f"{tag}_FLIGHTS"] = f"{x['flights_in_time']['pct']:.0f}%"
            out[f"{tag}_ASKED"] = f"{sum(1 for r in valid if r.get('llm_calls'))} of {len(valid)}"
            out[f"{tag}_REQUESTS"] = str(sum(r.get("llm_calls") or 0 for r in valid))
            out[f"{tag}_OUTSIDE"] = str(sum(1 for r in valid if r.get("llm_calls") and r["family"] not in ("T5", "T6")))
    rag = [r for r in rows("llm_rag") if r.get("llm_calls")]
    if rag:
        tokens = sum(sum(t) if isinstance(t := r.get("llm_tokens") or 0, list) else t for r in rag)
        calls = sum(r["llm_calls"] for r in rag)
        per = sorted((r.get("llm_latency_s") or 0) / r["llm_calls"] for r in rag)
        out["MA_TOKENS"] = f"{tokens:,}"
        out["MA_TOK_PER_REQ"] = f"{round(tokens / calls):,}"
        out["MA_LAT"] = f"{per[len(per) // 2]:.0f} s"
    for arm, tag in (("llm_naive", "MA_NAIVE_INVALID"), ("llm_plain_naive", "MA_PN_INVALID")):
        if arm in arms:
            out[tag] = str(arms[arm]["executed_but_invalid"])
    factorial = [
        "llm_rag vs llm_plain",
        "llm_rag vs llm_naive",
        "llm_plain vs llm_plain_naive",
        "llm_naive vs llm_plain_naive",
    ]
    present = [comps[k] for k in factorial if k in comps]
    if present:
        out["MA_MAXDISC"] = str(max(c["only_a"] + c["only_b"] for c in present))
    for key, tag in (
        ("llm_rag vs v3_none", "MA_VS_NONE"),
        ("qwen_rag vs v3_none", "Q_VS_NONE"),
        ("llm_rag vs chathtn", "CH_DIFF"),
    ):
        if key in comps:
            out[tag] = _cmp(comps[key])
    if "llm_rag vs chathtn" in comps:
        c = comps["llm_rag vs chathtn"]
        out["CH_ONLY_A"], out["CH_ONLY_B"], out["CH_SEEDS"] = (
            str(c["only_a"]),
            str(c["only_b"]),
            str(c["seed_clusters"]),
        )
        holm = c.get("p_seed_holm", c.get("p_holm", c["p"]))
        out["CH_SIG"] = (
            "With the seeds as the units the difference holds after the Holm adjustment."
            if holm < 0.05
            else "The difference sits in a few seeds, so it does not survive the adjustment."
        )
    plain, neither = arms.get("qwen_plain"), arms.get("qwen_plain_naive")
    whole = [x for x in (plain, neither) if x and x["completed"]["n"] >= 190]
    out["Q_EXP_FAMILIES"] = "T1-T4, T7-T10 (T5, T6 from v3.3)" + ("; T1-T10 without retrieval" if whole else "")
    out["Q_EXP_ARMS"] = (
        "qwen3.8-27b: the four factorial arms (with retrieval, with and without validation; without retrieval, "
        "with and without validation)"
        if len(whole) == 2
        else "qwen3.8-27b with retrieval, with and without validation; without retrieval as far as the allowance went"
    )
    if plain and plain["completed"]["n"] >= 190:
        out["Q_PLAIN_SENTENCE"] = (
            "Its arms without retrieval were run on all ten families. Without retrieval it completes "
            f"{plain['completed']['k']} of {plain['completed']['n']} banks"
            + (
                f", and with neither retrieval nor validation {neither['completed']['k']} of "
                f"{neither['completed']['n']}, executing {neither['executed_but_invalid']} repairs the validator "
                "would have refused."
                if neither and neither["completed"]["n"] >= 190
                else "."
            )
        )
        qpairs = [
            comps[k]
            for k in ("qwen_rag vs qwen_plain", "qwen_rag vs qwen_naive", "qwen_plain vs qwen_plain_naive")
            if k in comps
        ]
        if qpairs:
            out["Q_PLAIN_SENTENCE"] += (
                " As with the main model, retrieval and validation change the outcome of at most "
                f"{max(c['only_a'] + c['only_b'] for c in qpairs)} banks in any of these comparisons "
                "({tab:r_llmtests})."
            )
    elif plain:

        def t56(arm: str) -> int:
            return sum(1 for r in rows(arm) if r["family"] in ("T5", "T6") and r.get("status") != "error")

        out["Q_PLAIN_SENTENCE"] = (
            f"Without retrieval it has run {plain['completed']['n']} banks so far, {t56('qwen_plain')} of the 39 "
            "in T5 and T6, where the model is asked; the rest were still waiting for the allowance, so that arm "
            "is not compared."
        )
        if neither and neither["completed"]["n"] >= 190:
            ran = (
                f"ran all {neither['completed']['n']} banks"
                if neither["completed"]["n"] >= 199
                else f"has run {neither['completed']['n']} banks ({t56('qwen_plain_naive')} of the 39 in T5 and T6)"
            )
            out["Q_PLAIN_SENTENCE"] += (
                f" With neither retrieval nor validation it {ran} and completes {neither['completed']['k']}, "
                f"executing {neither['executed_but_invalid']} repairs the validator would have refused."
            )
        if "qwen_rag vs qwen_naive" in comps:
            c = comps["qwen_rag vs qwen_naive"]
            out["Q_PLAIN_SENTENCE"] += (
                f" With retrieval, validation changes the outcome of {c['only_a'] + c['only_b']} banks "
                "({tab:r_llmtests})."
            )
    return out


def combined() -> dict[str, str]:
    """The main model with the version 3.3 run's T5 and T6 banks added ({tab:r_llmcombined})."""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import paper_tables

    out: dict[str, str] = {}
    for row in (paper_tables.llmcombined(FINAL) or [])[1:]:
        tag = {
            "with retrieval": "M_RAG",
            "ChatHTN": "M_CHAT",
            "without retrieval": "M_PLAIN",
            "no validation": "M_NAIVE",
        }
        key = next(
            (v for k, v in tag.items() if k in row[0] and not (k == "with retrieval" and "no validation" in row[0])),
            None,
        )
        m = re.match(r"(\d+)/(\d+) \((\d+)%", row[2])
        if key and m:
            out[key] = f"{m.group(1)} of {m.group(2)}"
            out[f"{key}_PCT"] = f"{m.group(3)}%"
    return out


def v33_agreement() -> dict[str, str]:
    """How often the revision repeats the version 3.3 outcome on the T5 and T6 banks both runs contain."""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import paper_tables

    def ledger(path: Path) -> dict:
        return {(r["family"], r["seed"]): r for r in paper_tables._ledger(path)}

    parts = []
    for arm, label in (
        ("llm_rag", "with retrieval"),
        ("llm_plain", "without retrieval"),
        ("llm_naive", "without validation"),
        ("chathtn", "for the ChatHTN-style baseline"),
    ):
        old = ledger(paper_tables.V33 / "test" / f"{arm}.jsonl")
        new = ledger(paper_tables.REVIEW / "test" / f"{arm}.jsonl")
        ok = ("completed", "stopped")
        keys = [
            k
            for k in old
            if k[0] in ("T5", "T6") and k in new and old[k].get("status") in ok and new[k].get("status") in ok
        ]
        if keys:
            same = sum(old[k]["status"] == new[k]["status"] for k in keys)
            parts.append(f"{same} of {len(keys)} {label}")
    if not parts:
        return {}
    listed = ", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0]
    return {
        "M_AGREE": "On the T5 and T6 banks both runs contain, the revision repeats the version 3.3 outcome on "
        f"{listed}."
    }


def natural_counts() -> dict[str, str]:
    """Refusals labelled harmless with the unchanged validator ({tab:r_natural}), in all and by check."""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import paper_tables

    by: dict[str, int] = {}
    for res in (
        paper_tables._tables() or {},
        paper_tables.read(paper_tables.REVIEW / "tables_fresh" / "review_tables.json") or {},
    ):
        for arm, d in (res.get("validator") or {}).items():
            if arm.endswith("_fix"):
                continue
            for k, v in d["rejections_by_check"].items():
                if k.endswith("(harmless)"):
                    by[k.split()[1]] = by.get(k.split()[1], 0) + v
    if not by:
        return {}
    words = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven", 8: "Eight", 9: "Nine"}
    c7 = by.get("7", 0)
    return {
        "NAT_HARMLESS": str(sum(by.values())),
        "NAT_C8": str(by.get("8", 0)),
        "NAT_C7_CAP": words.get(c7, str(c7)),
        "NAT_C10": str(by.get("10", 0)),
    }


WORDS = {0: "no", 1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}


def natural_details() -> dict[str, str]:
    """The LLMs' own refused repairs on the test seeds, from the arms without validation: the refuelling error,
    the standby-crew calls of T7 seed 34, and the steps the lookahead caught ({tab:r_natural})."""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import paper_tables

    def refused(arm: str, word: str, shadow: str | None = None) -> dict[tuple, int]:
        out: dict[tuple, int] = {}
        for r in rows(arm):
            n = sum(
                1
                for x in r.get("repairs", [])
                if x.get("gated")
                and x.get("shadow") is not None
                and word in str(x.get("repair"))
                and (shadow is None or str(x["shadow"]) == shadow)
            )
            if n:
                out[(r["family"], r["seed"])] = n
        return out

    arms = {"main": ("llm_naive", "llm_plain_naive"), "second": ("qwen_naive", "qwen_plain_naive")}
    out: dict[str, str] = {}
    parts = []
    for model, (with_rag, without) in arms.items():
        a, b = len(refused(with_rag, "finish_fuelling", "5")), len(refused(without, "finish_fuelling", "5"))
        text = f"{WORDS.get(a, a)} banks with retrieval"
        if len(rows(without)) >= 190:
            text += f" and in {WORDS.get(b, b)} without"
        parts.append(("The main model made this error in " if model == "main" else "the second model in ") + text)
    out["NAT_REFUEL"] = ", and ".join(parts).replace("one banks", "one bank") + "."
    # T7 seed 34: arms that proposed the uncallable standby crew at least ten times; "in a row" when every
    # refused repair of the bank was that call.
    label = {
        "llm_naive": ("the main model", "with"),
        "llm_plain_naive": ("the main model", "without"),
        "qwen_naive": ("the second model", "with"),
        "qwen_plain_naive": ("the second model", "without"),
    }
    in_row, other = [], []
    for pair in arms.values():
        for arm in pair:
            r = [x for x in rows(arm) if (x["family"], x["seed"]) == ("T7", 34)]
            calls = refused(arm, "call_standby").get(("T7", 34), 0)
            if not r or calls < 10:
                continue
            gated = sum(1 for x in r[0].get("repairs", []) if x.get("gated") and x.get("shadow") is not None)
            (in_row if calls == gated else other).append((arm, calls, gated))

    def who(group: list) -> str:
        names = [label[a] for a, _, _ in group]
        if len(names) == 1:
            return f"{names[0][0]} {names[0][1]} retrieval"
        if len({m for m, _ in names}) == 1:
            return f"{names[0][0]}, with and without retrieval,"
        if len(names) == 2 and len({w for _, w in names}) == 1:
            return f"{names[0][0]} and {names[1][0]}, both {names[0][1]} retrieval,"
        return ", ".join(f"{m} {w} retrieval" for m, w in names[:-1]) + f" and {names[-1][0]} {names[-1][1]} retrieval"

    out["NAT_T7_WHO"] = who(in_row) if in_row else "no arm"
    out["NAT_T7_CALLS"] = str(max(c for _, c, _ in in_row)) if in_row else "0"
    out["NAT_T7_OTHER"] = "".join(
        f", and {label[a][0]} {label[a][1]} retrieval {c} times among {g} refused repairs" for a, c, g in other
    )
    test = (paper_tables._tables() or {}).get("validator") or {}
    fresh = (paper_tables.read(paper_tables.REVIEW / "tables_fresh" / "review_tables.json") or {}).get(
        "validator"
    ) or {}

    def look(res: dict, *names: str) -> int:
        return sum(res.get(n, {}).get("repair_steps_caught_by_lookahead", 0) for n in names)

    bits = [
        f"{look(test, 'uniform_naive')} steps of the untrained policy",
        f"{look(test, *arms['main'])} of the main model",
    ]
    if look(test, *arms["second"]):
        bits.append(f"{look(test, *arms['second'])} of the second model")
    learned = look(fresh, "rl_naive")
    out["NAT_LOOK"] = (
        ", ".join(bits[:-1])
        + f" and {bits[-1]} on the test seeds"
        + (f", and {WORDS.get(learned, learned)} of the learned policy on the fresh seeds" if learned else "")
    )
    return out


def second_model() -> dict[str, str]:
    """The second model (qwen3.8-27b on Groq) on all ten families: T5 and T6 from the version 3.3 run, the
    other families from the revision (runs/v33_review/qwen_all*)."""
    res = json.loads((FINAL / "analysis.json").read_text(encoding="utf-8")).get("llm_all_families") or {}
    arms = res.get("arms") or {}
    out: dict[str, str] = {}
    for arm, tag in (("qwen_rag", "Q_RAG"), ("qwen_naive", "Q_NAIVE"), ("qwen_plain", "Q_PLAIN")):
        if arm not in arms:
            continue
        x = arms[arm]
        done = rows(arm)
        valid = [r for r in done if r.get("status") in ("completed", "stopped")]
        out[tag] = f"{x['completed']['k']} of {x['completed']['n']}"
        out[f"{tag}_N"] = str(x["completed"]["n"])
        out[f"{tag}_FLIGHTS"] = f"{x['flights_in_time']['pct']:.0f}%"
        out[f"{tag}_ASKED"] = f"{sum(1 for r in valid if r.get('llm_calls'))} of {len(valid)}"
        out[f"{tag}_REQUESTS"] = str(sum(r.get("llm_calls") or 0 for r in valid))
        out[f"{tag}_INVALID"] = str(x["executed_but_invalid"])
        out[f"{tag}_OUTSIDE"] = str(sum(1 for r in valid if r.get("llm_calls") and r["family"] not in ("T5", "T6")))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tests", type=int, help="passing tests of the full suite")
    args = ap.parse_args()
    text = REPORT.read_text(encoding="utf-8")
    for name, value in values(args.tests).items():
        text = text.replace(f"@@{name}@@", value)
        print(name, value)
    left = sorted(set(re.findall(r"@@([A-Z_]+)@@", text)))
    REPORT.write_text(text, encoding="utf-8", newline="\n")
    if left:
        print("not filled:", left)


if __name__ == "__main__":
    main()
