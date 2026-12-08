#!/usr/bin/env bash
# `make dev`: the whole local stack in one terminal. Starts Postgres and the Temporal dev server
# (docker compose), applies the migrations, then runs the API (:8031, with reload), the Temporal
# worker and the web app (:8030) side by side. Each line of output is prefixed with the process it
# came from, and Ctrl-C stops all three. The containers keep running; `make down` stops them.
#
# It refuses to start when :8030 or :8031 is already taken, since a second API or web app would
# fail to bind halfway through and leave the others running.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UV="${UV:-uv}"
NPM="${NPM:-npm}"

# lsof rather than a connect to 127.0.0.1, since Vite may listen on ::1 only.
listening() { lsof -nP -iTCP:"$1" -sTCP:LISTEN -t >/dev/null 2>&1; }

for port in 8030 8031; do
  if listening "$port"; then
    echo "Port $port is already in use (an earlier make dev, make api or make web?). Stop it and run this again." >&2
    exit 1
  fi
done

(cd "$ROOT" && docker compose up -d --wait --remove-orphans)
(cd "$ROOT/api" && "$UV" run alembic upgrade head)

if [[ -t 1 ]]; then
  colour() { printf '\033[%sm' "$1"; }
  RESET=$'\033[0m'
else
  colour() { :; }
  RESET=""
fi

# Prefixes every line and flushes it straight away, so the three logs interleave as they happen.
prefix() {
  local label="$1" code="$2"
  awk -v p="$(colour "$code")$label$RESET " '{ print p $0; fflush() }'
}

trap 'trap - INT TERM EXIT; kill 0 2>/dev/null' INT TERM EXIT

export PYTHONUNBUFFERED=1
(cd "$ROOT/api" && "$UV" run uvicorn app.main:app --host 127.0.0.1 --port 8031 --reload 2>&1 |
  prefix "api   " 36) &
(cd "$ROOT/api" && "$UV" run python -m app.worker 2>&1 | prefix "worker" 35) &
(cd "$ROOT/web" && "$NPM" run dev 2>&1 | prefix "web   " 33) &

echo "Web app on http://localhost:8030 (http://parley.localhost through the dev proxy), API on :8031. Ctrl-C stops all three."
wait
