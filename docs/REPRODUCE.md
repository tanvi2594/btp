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
