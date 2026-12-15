#!/bin/bash
# Langfuse on this computer: every question becomes a trace with its steps, times and tokens (docs/LANGFUSE.md).
#   bash scripts/langfuse.sh start    create passwords (first time), start Langfuse, switch tracing on in the app
#   bash scripts/langfuse.sh stop     switch tracing off and stop Langfuse; saved traces are kept
#   bash scripts/langfuse.sh login    show the address and the login
cd "$(dirname "$0")/.." || exit 1
SERVER=.env.langfuse        # passwords of the Langfuse containers and the login
APP=.env.langfuse.app       # the only lines the app's backend gets to see
LF=(docker compose --env-file "$SERVER" -f docker/langfuse.compose.yml)
hex() { openssl rand -hex "$1"; }

# scripts/demo_clinical.sh starts the app in demo mode (role switcher). Restarting the backend must keep that mode.
keep_mode() {
  local now
  now=$(docker exec text2sql-backend printenv DEMO_MODE 2>/dev/null)
  if [ -n "$now" ]; then export DEMO_MODE="${DEMO_MODE:-$now}"; fi
}

login() { echo "Open http://localhost:3100"; grep LF_LOGIN "$SERVER" | sed 's/^LF_LOGIN_//; s/=/: /'; }

case "$1" in
  start)
    keep_mode
    umask 077
    if [ ! -f "$SERVER" ]; then
      cat > "$SERVER" <<EOF
LF_DB_PASSWORD=$(hex 16)
LF_SALT=$(hex 16)
LF_ENCRYPTION_KEY=$(hex 32)
LF_LOGIN_EMAIL=demo@example.com
LF_LOGIN_PASSWORD=$(hex 8)
LANGFUSE_PUBLIC_KEY=pk-lf-$(hex 12)
LANGFUSE_SECRET_KEY=sk-lf-$(hex 12)
EOF
    fi
    "${LF[@]}" up -d || exit 1
    echo "Waiting for Langfuse (the first start takes a few minutes) ..."
    for _ in $(seq 120); do curl -fsS -o /dev/null http://localhost:3100/api/public/health 2>/dev/null && ready=1 && break; sleep 3; done
    [ -n "$ready" ] || { echo "Langfuse did not answer. See: docker logs text2sql-langfuse-web-1"; exit 1; }
    { grep "^LANGFUSE_" "$SERVER"; echo "LANGFUSE_TRACING=true"; echo "LANGFUSE_BASE_URL=http://host.docker.internal:3100"; } > "$APP"
    docker compose up -d --build backend || exit 1
    echo; login ;;
  stop)
    keep_mode
    rm -f "$APP"
    docker compose up -d backend
    "${LF[@]}" stop ;;
  login) login ;;
  *) sed -n 2,5p "$0"; exit 1 ;;
esac
