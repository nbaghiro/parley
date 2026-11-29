#!/usr/bin/env bash
# The end-to-end stack (plan section 12): `make e2e` runs the Playwright specs against it, and
# `make e2e-stack` starts it and waits, for `npx playwright test --ui` or poking at it by hand.
#
#   1. Postgres from docker compose (CI provides its own service instead).
#   2. A fresh `parley_e2e_test` database: created if missing, rebuilt from the migrations and
#      seeded with the demo accounts (python -m app.e2e).
#   3. The API on :8033 with the development issuer, FakeLLM and fake providers (People Data
#      Labs and Apollo answer from an invented pool, see api/app/providers/fake_people.py; Gmail,
#      Findymail and MillionVerifier are in api/app/providers/fake_outreach.py), and the worker
#      on a one-second tick (writing, sending, sourcing, reading mail and replies), both against
#      that database. The fake Gmail's consent link points at the web app's /connect/gmail on
#      :8030, which posts the code to this API's callback. Its mailboxes live in the storage
#      folder, so a spec can have a candidate reply (or an address bounce) with
#      POST /api/dev/gmail/inbox and the worker reads it within a second or two.
#   4. Playwright, which starts the web app twice with its /api proxy pointed at :8033: on :8030
#      with VITE_AUTH_PROVIDER=dev, and on :8034 with VITE_AUTH_PROVIDER=fake-neon for the
#      production sign-in screens (e2e/neon/), and on :8035 with the real Neon Auth SDK against a
#      stand-in for Neon's endpoints (e2e/neon-sdk/).
#
# The API gets its own port so a dev API on :8031 (and its database) is never touched. The web
# ports are fixed, so `make web` has to be stopped first; the script says so rather than reuse a
# dev server pointed at the wrong API. Only the processes this script starts are stopped.
#
# Usage: scripts/e2e.sh [--stack] [playwright args...]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
API_PORT="${E2E_API_PORT:-8033}"
WEB_PORT=8030
NEON_WEB_PORT=8034
NEON_SDK_WEB_PORT=8035
DATABASE="${E2E_DATABASE_URL:-postgresql+asyncpg://parley:parley@localhost:8032/parley_e2e_test}"
LOGS="$ROOT/.e2e"
PY="$ROOT/api/.venv/bin/python"

STACK_ONLY=0
if [[ "${1:-}" == "--stack" ]]; then
  STACK_ONLY=1
  shift
fi

listening() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

for port in "$API_PORT" "$WEB_PORT" "$NEON_WEB_PORT" "$NEON_SDK_WEB_PORT"; do
  if listening "$port"; then
    echo "Port $port is already in use. Stop the dev server on it (make api / make web) and run this again." >&2
    exit 1
  fi
done

if [[ -z "${CI:-}" ]]; then
  (cd "$ROOT" && docker compose up -d --wait postgres)
fi

mkdir -p "$LOGS"
rm -rf "$LOGS/storage"

# Everything the API and the worker read. The environment wins over a developer's .env, and the
# provider keys are blanked so nothing can reach a live service.
export ENVIRONMENT=local
export DATABASE_URL="$DATABASE"
export AUTH_DEV_ISSUER=true
export LLM=fake
export FAKE_PROVIDERS=true
# The worker looks for due work every second, so a spec that starts a search or asks for more
# people sees the Sourcer's reply without a long wait.
export WORKER_TICK_SECONDS=1
# A send Gmail answers with an error worth retrying is tried again after a second rather than
# five minutes, so a spec sees the retries run out and the draft fail.
export SEND_RETRY_SECONDS=1
# Each connected Gmail is read every second rather than every two minutes, so a reply a spec
# delivers to the fake inbox is read and answered without a wait.
export MAIL_POLL_SECONDS=1
export APP_URL="http://localhost:$WEB_PORT"
export API_URL="http://localhost:$API_PORT"
export STORAGE_URL="$LOGS/storage"
export ANTHROPIC_API_KEY= GOOGLE_CLIENT_ID= GOOGLE_CLIENT_SECRET= FINDYMAIL_API_KEY= MILLIONVERIFIER_API_KEY=

UV="${UV:-uv}"
(cd "$ROOT/api" && "$UV" sync --quiet && "$UV" run --no-sync python -m app.e2e)

PIDS=()
cleanup() {
  for pid in "${PIDS[@]:-}"; do
    [[ -n "$pid" ]] && kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# Playwright's request context and the web app's proxy keep connections open between calls; a
# keep-alive longer than theirs stops uvicorn closing one just as it's reused (ECONNRESET).
(cd "$ROOT/api" && exec "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" \
  --timeout-keep-alive 75) \
  >"$LOGS/api.log" 2>&1 &
PIDS+=($!)
(cd "$ROOT/api" && exec "$PY" -m app.worker) >"$LOGS/worker.log" 2>&1 &
PIDS+=($!)

for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:$API_PORT/api/health" >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done
if ! curl -fsS "http://127.0.0.1:$API_PORT/api/health" >/dev/null 2>&1; then
  echo "The e2e API didn't come up on :$API_PORT. Its log:" >&2
  tail -n 50 "$LOGS/api.log" >&2
  exit 1
fi
echo "e2e API on :$API_PORT, worker running, logs in .e2e/"

# What the web app and the specs read.
export VITE_AUTH_PROVIDER=dev
export E2E_API_URL="http://localhost:$API_PORT"
# API_URL (above) is also the Vite proxy's target, so the web app's /api reaches the e2e API.

if [[ "$STACK_ONLY" == 1 ]]; then
  echo "Start the web app with: cd web && API_URL=$API_URL VITE_AUTH_PROVIDER=dev npm run dev"
  echo "Ctrl-C stops the API and the worker."
  wait
  exit 0
fi

cd "$ROOT/web"
npx playwright test "$@"
