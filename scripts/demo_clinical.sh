#!/bin/bash
# Start the whole clinical demo: database, data, backend, dashboard.
#   bash scripts/demo_clinical.sh            Gemini (needs GEMINI_API_KEY in .env)
#   bash scripts/demo_clinical.sh --local    also install the local embedding model, so Llama / Qwen can be selected
# The first run loads about 1.7 million rows and takes a few minutes; later runs start in seconds.
set -e
cd "$(dirname "$0")/.."
export DEMO_MODE=true            # role switcher without keys; ports are bound to this computer only
[ "$1" = "--local" ] && export LOCAL_MODELS=true
[ -f .env ] || { cp .env.example .env; echo "Created .env. Add your GEMINI_API_KEY to it, then run this again."; exit 1; }
PY=backend/venv/bin/python
[ -x "$PY" ] || { python3 -m venv backend/venv && $PY -m pip install -q -r backend/requirements.txt; }

echo "== 1/4 Database"
docker compose up -d --wait postgres

loaded() {
  docker compose exec -T postgres sh -c "psql -tA -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -c \"SELECT to_regclass('$1') IS NOT NULL\"" 2>/dev/null | grep -q t
}
echo "== 2/4 Clinical data"
export POSTGRES_SERVER=localhost
loaded ehrsql.transfers || $PY scripts/load_ehrsql.py --download
if ! loaded synthea.care_team; then
  [ -f datasets/clinical/synthea/cardio/csv/patients.csv ] || bash scripts/generate_synthea.sh
  $PY scripts/load_synthea.py
fi

echo "== 3/4 Backend and dashboard"
# Building checks Docker Hub for the base images, which fails without internet. The images from the last build still work.
if ! docker compose build backend frontend; then
  echo "Could not build (no internet?). Starting with the images from the last successful build."
fi
docker compose up -d --no-build backend frontend
echo -n "Waiting for the backend"
for _ in $(seq 60); do curl -sf http://localhost:8000/clinical/info >/dev/null && break; echo -n "."; sleep 2; done; echo

echo "== 4/4 Ready:  http://localhost:3000"
curl -s http://localhost:8000/health | head -c 400; echo
