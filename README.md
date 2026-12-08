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

# the PDF report (system Python with pypdf; uses Microsoft Edge to print)
python scripts/build_report.py
```

## Layout

| Path | What it is |
|---|---|
| `src/nshtn/core/` | State, actions, tasks, methods, rules registry, HTN planner, STRIPS regression |
| `src/nshtn/schedule/` | CP-SAT scheduler, STNU dynamic-controllability check |
| `src/nshtn/sim/` | SimPy engine (truth vs belief, hidden values, faults, scripted events) |
| `src/nshtn/llm/` | OpenAI-compatible client (Groq or a local server), local prompt builder |
| `src/nshtn/repair/` | Monitor, validator (10 checks), ladder, search, proposers, certificate, splice, controller |
| `src/nshtn/retrieval/` | Relevance closure C(t) |
| `src/nshtn/domains/apron/` | Domain C: config models, rules C1–C10, domain, generator, scheduler spec, families |
| `src/nshtn/domains/warehouse/` | Domain B stub (the core's test domain) |
| `configs/` | YAML for the apron profile v0, the families and the repair settings |
| `scripts/` | Statistics, gate runners, run summaries, PDF report builder |
| `docs/` | Project report, end-term report (PDF), result tables |
| `tests/` | Unit, property (hypothesis) and integration tests |
