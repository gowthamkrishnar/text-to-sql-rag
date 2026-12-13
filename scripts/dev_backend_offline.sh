#!/bin/bash
# Backend for UI work without Docker: clinical mode on the local SQLite copies, demo users on, this computer only.
#   bash scripts/dev_backend_offline.sh      (first: backend/venv/bin/python scripts/load_synthea.py --sqlite)
cd "$(dirname "$0")/.." || exit 1
export DEMO_MODE=true CLINICAL_SQLITE_DIR="$PWD/datasets/clinical" HF_HOME="$PWD/datasets/clinical/hf_cache" HF_HUB_OFFLINE=1
export CLINICAL_EMBEDDING="${CLINICAL_EMBEDDING:-hf:intfloat/e5-base-v2}" POSTGRES_SERVER="${POSTGRES_SERVER:-localhost}"
export PYTHONPATH=backend TOKENIZERS_PARALLELISM=false
exec backend/venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --app-dir backend
