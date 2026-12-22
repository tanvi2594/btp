# Reproducing the results

## What you need

- Python 3.11 and [uv](https://docs.astral.sh/uv/); `uv.lock` pins every package.
- About 12 CPU threads, 16 GB of memory and 5 GB of disk. No GPU.
- For the language-model arms with new questions: API keys for the two OpenAI-compatible services,
  `NVIDIA_API_KEY` (the four main arms, `configs/llm_nvidia.yaml`) and `GROQ_API_KEY` (the second
  model, `configs/llm.yaml`), in the environment or a git-ignored `.env`. Stored answers
  (`runs/v33/llm_cache_nvidia`, `runs/v33/llm_cache`) are replayed without a key or a network.
- For Fast Downward and PANDA: Linux (or WSL) with a C++ compiler, CMake, Python 3, flex, bison
  and gengetopt.

## Run

```
uv sync --frozen
bash scripts/reproduce.sh check     # minutes: two test seeds again, trace hashes compared
bash scripts/reproduce.sh           # everything that needs no network (about a day)
bash scripts/reproduce.sh llm       # the language-model arms (replay, then new questions)
```

| Result | Command | Output |
|---|---|---|
| Campaign, seeds 20-39 | `scripts/campaign.py run` | `runs/v33/test/*.jsonl` |
| Its tables and tests | `scripts/analyse.py` | `runs/v33/test/analysis.{json,md}` |
| Memory, learned methods, policies | `scripts/train_v33.sh` | `runs/v33/{cases,memory,rl}` |
| Laboratory, warehouse, transfer | `scripts/transfer.py` | `runs/v33/transfer` |
| Sensitivity of assumed values | `scripts/sensitivity.py` | `runs/v33/sensitivity` |
| Every parameter and its basis | `scripts/sensitivity.py parameters` | `docs/PARAMETERS.md` |
| A*, greedy search and our planner | `scripts/planner_compare.py` | `runs/planners` |
| Fast Downward and PANDA | `scripts/external_planners.py`, `scripts/run_planners.py` | `runs/planners/ext` |

## Why a rerun gives the same numbers

- Seeds 0-4 were used for development, 5-19 for training, 20-39 only for the reported tests.
- Nothing in an episode depends on the clock. Searches end on node budgets and CP-SAT on its
  deterministic time limit with one worker, so machine load changes the running time and not
  the result. `campaign.py repeat` runs episodes again without stored schedules and compares
  the hashes of their traces.
- Model answers are stored under a hash of the request and replayed.
- Schedules of identical problems are stored once (`runs/v33/solves`); the solving time of a stored
  schedule is still counted.
- The planner comparison does measure wall time. Run it on an idle machine.

## Planners written by others

```
git clone https://github.com/aibasel/downward            && cd downward && ./build.py
git clone https://github.com/panda-planner-dev/pandaPIparser      # make
git clone https://github.com/panda-planner-dev/pandaPIgrounder    # make, with its cpddl submodule
git clone https://github.com/panda-planner-dev/pandaPIengine      # cmake ../src && make
```

Put them in `/opt/planners` (or pass `--root`), then:

```
python3 scripts/run_planners.py runs/planners/ext/plan.json --limit 300
python3 scripts/run_planners.py runs/planners/ext/repair.json --limit 30
uv run python scripts/external_planners.py check
```

## Publishing the archive

`uv run python scripts/make_release.py` writes `dist/nshtn-artifact.zip` with a manifest of
checksums, and stops if any file holds an API key or an e-mail address. To give it a DOI:

1. Choose a licence (the institute may have a say) and add it as `LICENSE`.
2. Create a public GitHub repository and push this one.
3. On zenodo.org, sign in with GitHub, switch the repository on, and publish a GitHub release.
   Zenodo reads `CITATION.cff` and gives the DOI.
4. Upload `dist/nshtn-artifact.zip` (it adds the raw results) to the same Zenodo record.
5. Put the DOI into `docs/paper/meta.yaml` (data and code availability) and rebuild the paper.

## Technical revision: separate output and full LLM matrix

For the revised code, do not resume
legacy ledgers or treat the word-sorted legacy cache as an exact-request cache.
Obtain the original training artefacts under `runs/v33/{rl,memory}` or explicitly
retrain on seeds 5–19. Do not tune on seeds 20–39. Use a new campaign root:

```bash
uv sync --frozen
uv run --frozen pytest tests/unit tests/property
uv run --frozen python scripts/campaign.py run --out runs/v33_review/test
# NVIDIA_API_KEY must already be set for fresh requests.
uv run --frozen python scripts/campaign.py llm --out runs/v33_review/test \
  --arms llm_rag llm_plain llm_naive llm_plain_naive chathtn
uv run --frozen python scripts/analyse.py --dir runs/v33_review/test
uv run --frozen python scripts/campaign.py repeat --out runs/v33_review/test \
  --arms v3 replan --seeds 2
# Repeat saved LLM replies offline (a missing exact request fails explicitly).
uv run --frozen python scripts/campaign.py repeat --out runs/v33_review/test \
  --arms llm_rag llm_plain llm_naive llm_plain_naive chathtn --seeds 2
```

The primary matrix requests 200 slots per arm across T1–T10, not just T5/T6.
Use `--arms qwen_rag qwen_plain qwen_naive qwen_plain_naive` separately for
the second hosted model, with its own API key; do not pool model effects.
Each arm's manifest fingerprints source, configurations, dependencies and trained
inputs, while versioned exact request caches are isolated by arm and episode.
Use `--stored` on the llm command only to replay available exact responses; it
cannot answer a cache miss. The analysis records missing, invalid and error rows,
and reports paired seed-cluster intervals and tests alongside historical methods.
Do not interpret partial or failed runs as complete journal evidence.

The revision ran these under rate limits as loops (scripts kept with the runs:
`runs/v33_review/llm_per_arm2.sh` for the main model, `qwen_all.sh`, `qwen_all_naive.sh` and
`qwen_all_plain.sh` for the second). Each pass first runs `--stored`, which completes every bank
that asks nothing new without the network, then the same command without it for the banks that
need a new answer; a refused quota ends the pass and the loop waits. Rows that lost their
connection are moved aside with `python -I runs/v33_review/set_aside_infra_errors.py <ledgers>`
and run again by the next pass. On 22 December the remaining banks (the ChatHTN-style baseline and
the second model's arms without retrieval) were run by `runs/v33_review/llm_rotate2.sh`, which
gives each arm its own key and, when a key's daily quota is spent, moves on to the next key of a
list kept outside the repository (keys of several accounts; the user states that Groq and NVIDIA
permitted this). The script reads the keys from files and never prints them. The second model was
run on the eight families it had not run:

```bash
uv run --offline python scripts/campaign.py llm --arms qwen_rag --families T1 T2 T3 T4 T7 T8 T9 T10 \
  --workers 4 --out runs/v33_review/qwen_all --stored   # then again without --stored
```

### The runs of the technical revision (Section 4.13 of the report)

Each run was made from a frozen worktree of the branch (`b1edc5e`: CPU campaign and the main
model on T1-T10; `4020b38`: held-out families with the LLM and the repeats; `239c2b7`: the rest)
so that its manifest matches. Learned inputs are those of v3.3 (`runs/v33/{rl,memory}`).

```bash
# fresh seeds 40-59: main arms, the revised check 10 (A73) and the policies
uv run python scripts/campaign.py run --first-seed 40 --seeds 20 --out runs/v33_review/fresh \
  --arms static replan v3 v3_fix rl_naive rl_naive_fix uniform uniform_naive uniform_naive_fix
# the revised check 10 on the test seeds (post hoc, disclosed)
uv run python scripts/campaign.py run --arms v3_fix v3_rl_fix rl_naive_fix uniform_naive_fix \
  --first-seed 20 --seeds 20 --out runs/v33_review/test
# combined disruptions C1-C4 (configs/domains/apron/v0/combinations, scripts/make_combinations.py)
uv run python scripts/campaign.py run --arms v3 v3_fix v3_nojoint replan static \
  --families C1 C2 C3 C4 --first-seed 40 --seeds 20 --out runs/v33_review/combined
# scaling grid (A75) and its table
uv run python scripts/scaling.py run && uv run python scripts/scaling.py table
# the sensitivity level rerun after A74 (episodes.jsonl seeded with the other levels)
uv run python scripts/sensitivity.py run --out runs/v33_review/sensitivity
uv run python scripts/sensitivity.py table --out runs/v33_review/sensitivity
# held-out families: policy, search and the LLM on the same gaps (A76; needs NVIDIA_API_KEY)
uv run python scripts/rl.py lofo_llm --workers 2 --out-dir runs/v33_review/lofo_llm
# three fresh repeats of the LLM arm with retrieval (each its own empty answer store)
for k in 1 2 3; do
  uv run python scripts/campaign.py llm --arms llm_rag --families T5 T6 --out runs/v33_review/repeat_$k
done
# the review of the paper draft (A79, post hoc, disclosed): the validator with checks 1-6 or 1-8,
# and full replanning that asks RL-1 where the library has no method (checks 1-6 or all ten)
uv run python scripts/campaign.py run --arms uniform_c6 uniform_c8 rl_c6 rl_c8 replan_rl replan_rl_full \
  --out runs/v33_review/review_a79 --workers 10
# their tables are r_checks and r_replanrl (paper_tables.py, below); the figures with plain labels
# for the review of the draft go to docs/paper_review/figures (system Python with matplotlib)
python scripts/review_figures.py
```

Assembling and analysing (from the main checkout):

```bash
bash runs/v33_review/assemble.sh   # final/ = v3.3 CPU ledgers + revision LLM and fix arms;
                                   # reproduction.json compares every rerun trace with v3.3
#   which runs, in order:
uv run python scripts/analyse.py --dir runs/v33_review/final --out runs/v33_review/final
uv run python scripts/analyse.py --dir runs/v33_review/fresh --first-seed 40 --seeds 20
uv run python scripts/review_tables.py --runs runs/v33_review/final --out runs/v33_review/tables
uv run python scripts/review_tables.py --runs runs/v33_review/fresh --out runs/v33_review/tables_fresh \
  --fail-arms v3 v3_fix --repeat-dirs none --lofo none
# the report: numbers that change while runs finish, then every r_ table (the v3.3 LLM and cost
# tables stay those of the v3.3 run), the corrected sensitivity figure, and the PDF
uv run python scripts/fill_report_numbers.py --tests N
uv run python scripts/paper_tables.py --report --test runs/v33_review/final --skip llm cost
python scripts/paper_figures.py --report sensitivity
python scripts/build_final_report.py
```

`runs/v33_review/assemble.sh` is kept with the runs; it copies the v3.3 CPU ledgers (reproduced
exactly by the rerun) and the revision's LLM and revised-check arms into `runs/v33_review/final`.

The report builder also supports Linux/macOS with a separate Python environment
containing `pypdf`, `PyYAML` and `weasyprint` (and its system libraries).
Run `python scripts/build_final_report.py` in that environment.
