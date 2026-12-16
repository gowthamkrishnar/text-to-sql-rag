#!/bin/bash
# Runs the old version of the project (branch main, before LangChain, roles and clinical mode) next to the current one.
#   bash scripts/old_version.sh start    http://localhost:3200 (the first start builds it and takes a few minutes)
#   bash scripts/old_version.sh stop     stops it; its database is kept
# The old code is a separate folder next to this one, ../Text-To-SQL-old. The current app is not touched.
set -e
cd "$(dirname "$0")/.."
HERE="$PWD"
OLD="$(dirname "$HERE")/Text-To-SQL-old"
old() { docker compose -p text2sql-old --project-directory "$OLD" -f "$OLD/docker-compose.yml" -f "$HERE/docker/old-version.yml" "$@"; }

case "$1" in
  start)
    [ -d "$OLD" ] || git worktree add "$OLD" main
    [ -e "$OLD/.env" ] || ln -s "$HERE/.env" "$OLD/.env"    # the same Gemini key, not a second copy of it
    echo "NEXT_PUBLIC_API_URL=http://localhost:8200/api" > "$OLD/frontend/.env.production"    # built into the old dashboard
    if ! old build; then echo "Could not build (no internet?). Starting with the images from the last successful build."; fi
    old up -d --no-build
    echo -n "Waiting for the old backend"
    for _ in $(seq 60); do curl -sf http://localhost:8200/api/health >/dev/null && break; echo -n "."; sleep 2; done; echo
    echo "Old version: http://localhost:3200    Current version: http://localhost:3000" ;;
  stop)
    old down
    echo "Old version stopped." ;;
  *)
    echo "Use: bash scripts/old_version.sh start|stop"; exit 1 ;;
esac
