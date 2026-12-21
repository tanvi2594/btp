# nshtn: neuro-symbolic HTN repair for airport turnarounds

A hierarchical task network (HTN) planner, a CP-SAT scheduler and a discrete-event
simulator for a hub airport's morning departure bank (Domain C, "apron"), with a repair
loop that patches the plan when something goes wrong: first with the encoded library,
then rescheduling and bounded search, and only then, with a failure certificate, a
proposer (an LLM through any OpenAI-compatible endpoint; `configs/llm_nvidia.yaml` and `configs/llm.yaml` are the two used in the v3.3 campaign).
Every repair passes a 10-check validator before it is used.

- `PLAN.md`: the design, milestones and every decision taken where the spec was open.
- `REPORTS.md`: one report per milestone, with test counts and measured results.
- `docs/paper/`: the journal paper (PDF and LaTeX), with the current results.
- `docs/PROJECT_REPORT.md` and `docs/final_report/`: the end-term reports. Their numbers come from the version before v3.3.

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
is never written to logs or reports. Every number of a domain is in `configs/domains/`, each with its
basis beside it: a source, a design reason, or a note that it is assumed (`docs/PARAMETERS.md`).

## Running

`docs/REPRODUCE.md` lists every result with the command that makes it. The short version:

```
bash scripts/reproduce.sh check    # two test seeds again, trace hashes compared
bash scripts/reproduce.sh          # everything that needs no network (about a day)
bash scripts/reproduce.sh llm      # the language-model arms
```

Step by step (v3.3; every campaign command resumes where it stopped):

```
bash scripts/train_v33.sh                          # seeds 5-19: cases, memory, learned methods, policies
uv run python scripts/campaign.py run --workers 10 # seeds 20-39: every arm that needs no network
uv run python scripts/campaign.py llm              # two open models, with and without retrieval and validation, and ChatHTN
uv run python scripts/analyse.py                   # runs/v33/test/analysis.{json,md}
uv run python scripts/transfer.py episodes         # laboratory and warehouse
uv run python scripts/sensitivity.py run           # the values without a public source, scaled down and up
uv run python scripts/planner_compare.py repair    # A* and greedy search against the ladder
uv run python scripts/external_planners.py export-plan   # PDDL and HDDL for Fast Downward and PANDA
python scripts/paper_figures.py && python scripts/build_paper.py   # the paper: PDF and LaTeX
uv run python scripts/make_release.py              # dist/nshtn-artifact.zip, checked for keys and addresses
```

The scripts of earlier milestones (`m8.py`, `m8_analyse.py`, `throughput_analyse.py`, `final_experiments.sh`,
`warehouse_v4.py`) are kept for the record. Their results were produced with four defects
that v3.3 fixes (`PLAN.md` A53, A55, A61 and A64) and are replaced by the campaign above.

## Layout

| Path | What it is |
|---|---|
| `src/nshtn/core/` | State, actions, tasks, methods, rules registry, HTN planner, STRIPS regression |
| `src/nshtn/schedule/` | CP-SAT scheduler, STNU dynamic-controllability check |
| `src/nshtn/sim/` | SimPy engine (truth vs belief, hidden values, faults, scripted events) |
| `src/nshtn/llm/` | OpenAI-compatible client (a hosted service or a local server), answer store, local prompt builder |
| `src/nshtn/retrieval/` | Relevance closure C(t), BM25/TF-IDF/RRF, WL graph kernel, procedure corpus (RAG-1/2/3) |
| `src/nshtn/rl/` | RL-1 repair policy: features (also name-free ones for transfer), policy, SFT/DPO/GRPO, proposer |
| `src/nshtn/repair/` | Monitor, validator (10 checks), ladder, search, proposers, certificate, splice, controller |
| `src/nshtn/domains/apron/` | Domain C: config models, rules C1–C10, domain, generator, scheduler spec, families |
| `src/nshtn/domains/lab/` | Domain A: the RT-PCR laboratory shift, families L1-L10 |
| `src/nshtn/domains/warehouse/` | Domain B: the core's test stub (W0) and the families W1-W4, untimed (`repair.py`) and timed (`timed.py`) |
| `src/nshtn/domains/timed.py` | Episodes with random durations and deadlines for the laboratory and the warehouse |
| `src/nshtn/analysis/` | Statistics for the campaign: Wilson, exact McNemar, Holm, Wilcoxon signed-rank |
| `configs/` | YAML for the apron profile v0, the families and the repair settings |
| `scripts/` | Gate and campaign runners (`apron_families.py`, `m8.py`), analysis, RL, warehouse v4, figures, PDF report builder |
| `docs/` | Project report, end-term report (PDF), result tables |
| `tests/` | Unit, property (hypothesis) and integration tests |
