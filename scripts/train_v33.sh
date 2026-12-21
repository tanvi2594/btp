#!/bin/bash
# Everything learned, from the training seeds 5-19: recorded gaps -> repair memory and learned
# methods -> SFT, DPO and GRPO policies, compared per gap on the development seeds 0-4.
set -e
cd "$(dirname "$0")/.."
export PYTHONIOENCODING=utf-8
W=${WORKERS:-10}
py() { uv run --offline python "$@"; }
py scripts/campaign.py record --workers "$W"
py scripts/build_memory.py
py scripts/rl.py offline
py scripts/rl.py grpo --init sft --temperature 1 --group 8  --epochs 2 --tag grpo_t1g8   --workers "$W"
py scripts/rl.py grpo --init sft --temperature 2 --group 8  --epochs 2 --tag grpo_t2g8   --workers "$W"
py scripts/rl.py grpo --init sft --temperature 1 --group 16 --epochs 2 --tag grpo_t1g16  --workers "$W"
py scripts/rl.py grpo --init sft --temperature 2 --group 16 --epochs 2 --tag grpo_t2g16  --workers "$W"
py scripts/rl.py eval --policies sft dpo grpo_t1g8 grpo_t2g8 grpo_t1g16 grpo_t2g16 --workers "$W"
date
