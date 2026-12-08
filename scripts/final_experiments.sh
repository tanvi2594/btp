#!/usr/bin/env bash
# Experiments of the final report after the recording run (runs/cases_train).
#   bash scripts/final_experiments.sh cpu    # memory, learned methods, RL-1 (7 workers)
#   bash scripts/final_experiments.sh llm    # LLM with and without retrieval (1 worker; needs the API key in the env)
# Test seeds 0-4 throughout; everything learned comes from training seeds 5-19.
set -u
cd "$(dirname "$0")/.."
W=${WORKERS:-7}
case "${1:-}" in
  cpu)
    uv run python scripts/build_memory.py --cases runs/cases_train --out runs/memory
    uv run python scripts/rl.py offline
    if [ "$(wc -l < runs/eval_none.jsonl 2>/dev/null || echo 0)" -lt 50 ]; then
      uv run python scripts/apron_families.py --proposer none --seeds 5 --workers "$W" --out runs/eval_none.jsonl
    fi
    uv run python scripts/apron_families.py --proposer none --seeds 5 --workers "$W" \
      --learned runs/memory/learned_methods.pkl --out runs/eval_learned_none.jsonl
    uv run python scripts/rl.py grpo --epochs 3 --first-seed 5 --seeds 7 --workers "$W"
    uv run python scripts/rl.py grpo --init sft --tag grpo_sft --epochs 3 --first-seed 5 --seeds 7 --workers "$W"
    uv run python scripts/rl.py eval --workers "$W"
    uv run python scripts/apron_families.py --proposer rl --weights runs/rl/grpo.npz --seeds 5 --workers "$W" \
      --out runs/eval_rl.jsonl
    uv run python scripts/apron_families.py --proposer rl --weights runs/rl/grpo_sft.npz --seeds 5 --workers "$W"       --out runs/eval_rl_sft.jsonl
    ;;
  llm)
    # same model (qwen3.8-27b), with and without RAG-1/2/3, capped at 3 calls per gap (one level) so both arms fit the quota
    uv run python scripts/apron_families.py --proposer llm --model qwen/qwen3.8-27b --families T5 T6 --seeds 5 \
      --workers 1 --attempts 3 --levels 1 --rag rerank,memory,procedures --log-dir runs/llm_logs_rag_qwen \
      --out runs/rag_qwen_rag.jsonl
    uv run python scripts/apron_families.py --proposer llm --model qwen/qwen3.8-27b --families T5 T6 --seeds 5 \
      --workers 1 --attempts 3 --levels 1 --log-dir runs/llm_logs_norag_qwen --out runs/rag_qwen_none.jsonl
    # the model that failed T6 without retrieval, now with it (default ladder, as in the live run)
    uv run python scripts/apron_families.py --proposer llm --model openai/gpt-oss-20b --families T6 --seeds 5 \
      --workers 1 --rag rerank,memory,procedures --log-dir runs/llm_logs_rag_20b --out runs/rag_20b_T6.jsonl
    # the complete system: learned methods at rung 2, search, the LLM with RAG-1/2/3 on the last rung
    uv run python scripts/apron_families.py --proposer llm --model qwen/qwen3.8-27b --seeds 5 --workers 1       --learned runs/memory/learned_methods.pkl --rag rerank,memory,procedures --log-dir runs/llm_logs_full_qwen       --out runs/full_system_qwen.jsonl
    ;;
  *) echo "usage: $0 cpu|llm"; exit 2 ;;
esac
