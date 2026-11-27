#!/bin/bash
# Creates the read-only database role in an existing Docker database, then restarts the backend.
#   bash scripts/create_reader_role.sh
set -e
cd "$(dirname "$0")/.."
docker compose up -d --wait postgres
docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < database/reader_role.sql
docker compose restart backend
echo "Done. The backend now runs queries as text2sql_reader."
