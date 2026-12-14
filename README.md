# nshtn: neuro-symbolic HTN repair for airport turnarounds

A hierarchical task network (HTN) planner, a CP-SAT scheduler and a discrete-event
simulator for a hub airport's morning departure bank (Domain C, "apron"), with a repair
loop that patches the plan when something goes wrong: first with the encoded library,
then rescheduling and bounded search, and only then, with a failure certificate, a
proposer (an LLM through any OpenAI-compatible endpoint; Groq is configured).
Every repair passes a 10-check validator before it is used.

- `PLAN.md`: the design, milestones and every decision taken where the spec was open.
- `REPORTS.md`: one report per milestone, with test counts and measured results.
- `docs/PROJECT_REPORT.md`: the whole project so far, including a plain-language summary.

## Setup

Python 3.11 and [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run pytest            # full suite (about 10 minutes; integration tests run whole banks)
uv run pytest tests/unit # quick checks (about 20 s)
uv run ruff check src tests
uv run mypy src/nshtn
```

Tests never use the network (they block non-loopback connections). Only the LLM
proposer calls out, to the endpoint in `configs/llm.yaml`. Its key is read from the
environment variable named there (`GROQ_API_KEY`) or from a git-ignored `.env` file, and
is never written to logs or reports. Every Domain C number is in `configs/domains/apron/v0/*.yaml`; numbers the spec
does not give are `{value, todo}` placeholders, reported by the loader.

## Running

```
# T0 (nothing goes wrong) statistics over seeds
uv run python scripts/apron_t0_stats.py --seeds 20

# disruption families T1..T10 with the reference proposer (the M4 gate)
uv run python scripts/apron_families.py --seeds 20 --workers 8 --out runs/m4_gate.jsonl
uv run python scripts/apron_families.py --families T3 T5 --seeds 2

# the same with the LLM as the last rung (one worker: the key allows 8,000 tokens per minute)
uv run python scripts/apron_families.py --proposer llm --seeds 5 --workers 1 --out runs/llm_trial.jsonl
uv run python scripts/summarize_runs.py runs/llm_trial.jsonl --kind llm

# retrieval, learned methods and RL-1 (see scripts/final_experiments.sh for the whole chain)
uv run python scripts/apron_families.py --first-seed 5 --seeds 15 --record runs/cases_train --out runs/collect_train.jsonl
uv run python scripts/build_memory.py
uv run python scripts/rl.py offline && uv run python scripts/rl.py grpo --epochs 3 && uv run python scripts/rl.py eval
uv run python scripts/apron_families.py --proposer llm --rag rerank,memory,procedures --learned runs/memory/learned_methods.pkl --seeds 5

# v3.1: the paired M8 campaign (baselines, ablation, statistics) on seeds 20-39, resumable
uv run python scripts/m8.py run --workers 9
uv run python scripts/m8_analyse.py                 # runs/m8/analysis.{json,md}
uv run python scripts/m8.py run --workers 12 --arms tp_cpsat tp_fcfs tp_planner   # scheduler comparison
uv run python scripts/throughput_analyse.py         # runs/m8/throughput_sched.json
uv run python scripts/planner_compare.py plan      # other planners: a bank from scratch (A*, GBFS vs HTN)
uv run python scripts/planner_compare.py prefix    # one aircraft, growing goals
uv run python scripts/planner_compare.py repair    # the 48 held-out gaps
uv run python scripts/planner_compare.py analyse   # runs/planners/summary.json
python scripts/build_paper.py                      # journal paper draft: docs/paper (PDF preview + Springer LaTeX)

# v3.2: RL-1 trained without the family it is tested on; v4: the warehouse families W1-W4
uv run python scripts/rl.py lofo
uv run python scripts/warehouse_v4.py

# the reports (system Python with matplotlib and pypdf; Microsoft Edge prints the PDF)
python scripts/make_figures.py && python scripts/build_final_report.py   # docs/report/I16_Final_Report.pdf
python scripts/build_report.py                                            # the shorter status report
```

## Layout

| Path | What it is |
|---|---|
| `src/nshtn/core/` | State, actions, tasks, methods, rules registry, HTN planner, STRIPS regression |
| `src/nshtn/schedule/` | CP-SAT scheduler, STNU dynamic-controllability check |
| `src/nshtn/sim/` | SimPy engine (truth vs belief, hidden values, faults, scripted events) |
| `src/nshtn/llm/` | OpenAI-compatible client (Groq or a local server), local prompt builder |
| `src/nshtn/retrieval/` | Relevance closure C(t), BM25/TF-IDF/RRF, WL graph kernel, procedure corpus (RAG-1/2/3) |
| `src/nshtn/rl/` | RL-1 repair policy: features, policy, SFT/DPO/GRPO, proposer |
| `src/nshtn/repair/` | Monitor, validator (10 checks), ladder, search, proposers, certificate, splice, controller |
| `src/nshtn/domains/apron/` | Domain C: config models, rules C1–C10, domain, generator, scheduler spec, families |
| `src/nshtn/domains/warehouse/` | Domain B: the core's test stub (W0) and the v4 repair families W1-W4 (`repair.py`) |
| `src/nshtn/analysis/` | Statistics for the campaign: Wilson, exact McNemar, Holm, Wilcoxon signed-rank |
| `configs/` | YAML for the apron profile v0, the families and the repair settings |
| `scripts/` | Gate and campaign runners (`apron_families.py`, `m8.py`), analysis, RL, warehouse v4, figures, PDF report builder |
| `docs/` | Project report, end-term report (PDF), result tables |
| `tests/` | Unit, property (hypothesis) and integration tests |
