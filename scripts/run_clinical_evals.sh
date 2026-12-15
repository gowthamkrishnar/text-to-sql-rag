#!/bin/bash
# Runs every clinical evaluation that is still missing and rebuilds the report. Safe to stop and start again: finished model
# answers are cached in results/clinical/llm_cache/, so nothing is asked twice.
#   bash scripts/run_clinical_evals.sh gemini     Gemini parts (free tier: stops at the daily limit, continue the next day)
#   bash scripts/run_clinical_evals.sh local      Llama 3.1 8B and Qwen 2.5 Coder 7B through Ollama (several hours). First:
#                                                 ollama pull llama3.1:8b  and  ollama pull qwen2.5-coder:7b
#                                                 with a 2-minute break after every 20 answers, so the laptop can cool down;
#                                                 other values: EVAL_REST_EVERY=10 EVAL_REST_SECONDS=300 bash scripts/...
#                                                 The laptop stays awake until the script ends; keep the lid open.
#   bash scripts/run_clinical_evals.sh postgres   repeat the Synthea tests on PostgreSQL (docker compose up -d postgres first)
cd "$(dirname "$0")/.." || exit 1
export PYTHONUNBUFFERED=1
PY="backend/venv/bin/python -m evals.clinical"
run() { echo; echo "== $*"; $PY."$@" 2>&1 | grep --line-buffered -v "Warning\|Loading weights\|Hub"; }
DB="${DB:-postgres}"
export POSTGRES_SERVER="${POSTGRES_HOST:-localhost}"   # .env holds the name used inside Docker
case "$1" in
  gemini)
    run retrieval_eval --embeddings gemini
    run scale_eval --part recall
    run ehrsql_eval --model gemini --n 300
    run role_eval --model gemini --db "$DB"
    run security_eval --model gemini --db "$DB"
    run scale_eval --part accuracy --n 30
    run spider2_eval --n 40 ;;
  local)
    caffeinate -i -w $$ &              # macOS: no sleep until this script ends (a closed lid still sleeps)
    export EVAL_REST_EVERY="${EVAL_REST_EVERY:-20}" EVAL_REST_SECONDS="${EVAL_REST_SECONDS:-120}"
    for m in llama qwen; do
      run ehrsql_eval --model $m --n 300
      run role_eval --model $m --db "$DB"
      run security_eval --model $m --db "$DB"
    done ;;
  postgres)
    for m in gemini llama qwen; do
      run role_eval --model $m --db postgres --offline
      run security_eval --model $m --db postgres --offline
    done ;;
  *) sed -n 2,11p "$0"; exit 1 ;;
esac
run report
run facts
