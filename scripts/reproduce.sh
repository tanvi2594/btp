#!/bin/bash
# Everything behind the paper's numbers, in order. Each step is resumable: run the script again
# after an interruption and it goes on. On a 12-thread laptop the whole takes about a day
# without the language model.
#
#   bash scripts/reproduce.sh                 # all steps that need no network
#   bash scripts/reproduce.sh check           # two seeds again, compared with the shipped results
#   bash scripts/reproduce.sh llm             # the LLM arms: stored answers are replayed; new
#                                             # questions need GROQ_API_KEY (see README)
set -e
cd "$(dirname "$0")/.."
export PYTHONIOENCODING=utf-8
W=${WORKERS:-10}
py() { uv run python "$@"; }

case "${1:-all}" in
check)
  py scripts/campaign.py repeat --arms v3 replan --seeds 2 --workers "$W" ;;
llm)
  py scripts/campaign.py llm
  py scripts/analyse.py ;;
all)
  uv sync --frozen                                  # the exact versions of uv.lock
  uv run pytest -q tests/unit tests/property
  py scripts/feasible_banks.py                      # banks.json: one feasible draw per seed
  WORKERS=$W bash scripts/train_v33.sh              # seeds 5-19: memory, learned methods, policies
  py scripts/pick_policy.py                         # the policy of the campaign, chosen on seeds 0-4
  py scripts/campaign.py run --workers "$W"         # seeds 20-39: every arm
  py scripts/campaign.py repeat --workers "$W" --seeds 2
  py scripts/analyse.py
  py scripts/transfer.py record --workers "$W"      # laboratory and warehouse
  py scripts/transfer.py train
  py scripts/transfer.py gaps --workers "$W"
  py scripts/transfer.py episodes --workers "$W"
  py scripts/sensitivity.py run --workers "$W"
  py scripts/sensitivity.py table
  py scripts/sensitivity.py parameters
  # wall times matter here: run nothing else at the same time
  for c in plan prefix repair analyse; do py scripts/planner_compare.py $c; done
  py scripts/external_planners.py export-plan
  py scripts/external_planners.py export-repair
  echo "Fast Downward and PANDA run on Linux: see docs/REPRODUCE.md, then external_planners.py check" ;;
*) echo "usage: reproduce.sh [all|check|llm]"; exit 2 ;;
esac
