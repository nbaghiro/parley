#!/usr/bin/env bash
# The end-to-end stack (agents.md section 6): `make e2e` runs the Playwright specs against
# it, and `make e2e-stack` starts it and waits, for `npx playwright test --ui` or poking at it by
# hand.
#
#   1. Postgres and the Temporal dev server from docker compose (on CI the job starts them before
#      calling this, so it doesn't). The stack runs its workflows in Temporal's `e2e` namespace on
#      its own task queue, so a dev worker never picks them up.
#   2. A fresh `parley_e2e_test` database: created if missing, rebuilt from the migrations and
#      seeded with the demo accounts (python -m app.e2e).
#   3. The API on :8033 with the development issuer, the sign-in stand-in (AUTH_STAND_IN: every
#      code is 000000, and Google is a page the API serves), FakeLLM and fake providers (People Data
#      Labs answers from an invented pool, see api/app/providers/fake_people.py; Gmail, Findymail
#      and MillionVerifier are in api/app/providers/fake_outreach.py), and the Temporal worker,
#      both against that database. The worker is restarted whenever it exits, and its process id
#      is kept in .e2e/worker.pid, so a spec can kill it and see what a restart does
#      (e2e/restart/); while .e2e/worker.hold exists it isn't started again. TIME_SCALE makes a
#      sequence day last six seconds, and grace periods, rechecks, mailbox polls and the worker's
#      reconcile pass shrink the same way. The fake Gmail's consent
#      link points at the web app's /connect/gmail on :8034, which posts the code to this API's
#      callback. Its mailboxes live in the storage folder, so a spec can have a candidate reply
#      (or an address bounce) with POST /api/dev/gmail/inbox.
#   4. Playwright (web/playwright.config.ts) starts the web app on :8034 with
#      VITE_AUTH_PROVIDER=dev for the product specs, and on :8035 with the production sign-in
#      screens, whose /api/auth calls reach the stand-in (e2e/neon/).
#
# Every port is the e2e one, so a dev stack (web :8030, API :8031, its worker) keeps running.
# Only the processes this script starts are stopped.
#
# Usage: scripts/e2e.sh [--stack] [--live] [playwright args...].
#
# E2E_COVERAGE=1 runs the API and the worker under coverage.py, writes its data to .e2e/cov/
# (apart from the unit tests' .coverage), and prints the report for the API code the specs
# reached once Playwright is done, with a JSON copy in .e2e/cov/api-e2e.json. The report never
# fails the run. It also has the specs record Chromium's coverage of the web app in
# .e2e/cov/web/ (web/e2e/helpers.ts), which `make coverage-web` adds to Vitest's and holds to the
# web floors. E2E_COVERAGE=web records only the web app's, as CI does.
#
# --live (`make e2e-live`) runs the live suite instead (web/e2e/live/): the same stack, but with
# the real model (LLM from the environment, else anthropic) and the real People Data Labs, on
# the ANTHROPIC_API_KEY, GEMINI_API_KEY and PDL_API_KEY from the environment or the repository's
# .env. Gmail, Findymail and MillionVerifier stay fake, so nothing is sent outside the fake
# mailboxes, though on a paid or trial PDL key the people found have their real addresses. When
# the run ends it rebuilds the e2e database and clears the fake mailboxes, so those don't stay. It costs model tokens and PDL credits on every run, so it's
# run by hand or from .github/workflows/live.yml (on demand and nightly), never on a push. Waits
# are scaled by 60 rather than 14400, so a search doesn't run a new (paid) sourcing round every
# 42 seconds. Before anything starts, it refuses to run when PDL has fewer than 20 credits left
# this month (api/app/pdl_credits.py). After a whole journey passes, the opt-in Gmail step
# (api/app/live_gmail.py) sends the approved intro through real Gmail to LIVE_TEST_INBOX alone
# and reads the reply back; without LIVE_TEST_INBOX, the Google client and a grant it says it's
# skipped.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
API_PORT="${E2E_API_PORT:-8033}"
WEB_PORT=8034
NEON_WEB_PORT=8035
DATABASE="${E2E_DATABASE_URL:-postgresql+asyncpg://parley:parley@localhost:8032/parley_e2e_test}"
LOGS="$ROOT/.e2e"
PY="$ROOT/api/.venv/bin/python"

STACK_ONLY=0
LIVE=0
while [[ "${1:-}" == "--stack" || "${1:-}" == "--live" ]]; do
  [[ "$1" == "--stack" ]] && STACK_ONLY=1
  [[ "$1" == "--live" ]] && LIVE=1
  shift
done

# The live suite's keys, from the environment (CI's live.yml passes its secrets that way) or
# else the repository's .env, read without printing them.
# A name .env doesn't hold reads as empty (grep's miss would otherwise end the script under -e).
env_value() { { grep -E "^$1=" "$ROOT/.env" 2>/dev/null || true; } | tail -1 | cut -d= -f2- | tr -d "\"' \r"; }
if [[ "$LIVE" == 1 ]]; then
  LIVE_ANTHROPIC_API_KEY="${ANTHROPIC_API_KEY:-$(env_value ANTHROPIC_API_KEY)}"
  LIVE_GEMINI_API_KEY="${GEMINI_API_KEY:-$(env_value GEMINI_API_KEY)}"
  LIVE_PDL_API_KEY="${PDL_API_KEY:-$(env_value PDL_API_KEY)}"
  LIVE_LLM="${LLM:-anthropic}"
  [[ "$LIVE_LLM" == "fake" ]] && LIVE_LLM=anthropic
  if [[ -z "$LIVE_PDL_API_KEY" ]]; then
    echo "The live suite needs PDL_API_KEY in .env." >&2
    exit 1
  fi
  if [[ "$LIVE_LLM" == "anthropic" && -z "$LIVE_ANTHROPIC_API_KEY" ]] || [[ "$LIVE_LLM" == "gemini" && -z "$LIVE_GEMINI_API_KEY" ]]; then
    echo "The live suite needs the $LIVE_LLM key in .env." >&2
    exit 1
  fi
  # The opt-in Gmail step (api/app/live_gmail.py), read now because the stack's own Google
  # client is blanked below. It runs only when all four are set.
  LIVE_TEST_INBOX="${LIVE_TEST_INBOX:-$(env_value LIVE_TEST_INBOX)}"
  LIVE_GMAIL_REFRESH_TOKEN="${LIVE_GMAIL_REFRESH_TOKEN:-$(env_value LIVE_GMAIL_REFRESH_TOKEN)}"
  LIVE_GMAIL_REPLY_SECONDS="${LIVE_GMAIL_REPLY_SECONDS:-$(env_value LIVE_GMAIL_REPLY_SECONDS)}"
  LIVE_GOOGLE_CLIENT_ID="${GOOGLE_CLIENT_ID:-$(env_value GOOGLE_CLIENT_ID)}"
  LIVE_GOOGLE_CLIENT_SECRET="${GOOGLE_CLIENT_SECRET:-$(env_value GOOGLE_CLIENT_SECRET)}"
  # PDL's free plan has 100 search credits a month and a run spends up to 10: refuse to start
  # on fewer than 20 left (api/app/pdl_credits.py). The check itself bills nothing.
  (cd "$ROOT/api" && PDL_API_KEY="$LIVE_PDL_API_KEY" "${UV:-uv}" run --quiet python -m app.pdl_credits) || exit 1
fi

listening() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

for port in "$API_PORT" "$WEB_PORT" "$NEON_WEB_PORT"; do
  if listening "$port"; then
    echo "Port $port is already in use. Stop whatever is on it (an earlier make e2e or e2e-stack) and run this again." >&2
    exit 1
  fi
done

if [[ -z "${CI:-}" ]]; then
  (cd "$ROOT" && docker compose up -d --wait postgres temporal)
fi

mkdir -p "$LOGS"
rm -rf "$LOGS/storage"

# Everything the API and the worker read. The environment wins over a developer's .env, and the
# provider keys are blanked so nothing can reach a live service.
export ENVIRONMENT=local
export DATABASE_URL="$DATABASE"
export AUTH_DEV_ISSUER=true
# Sign-in through /api/auth runs against an in-memory stand-in for Neon Auth, so nothing calls
# Neon. The production screens on :8035 are another origin than APP_URL (:8034), so the session
# cookie's Origin check has to trust it.
export AUTH_STAND_IN=true
export TRUSTED_ORIGINS="http://localhost:$NEON_WEB_PORT"
export LLM=fake
export FAKE_PROVIDERS=true
# Temporal: the dev server from docker compose, in a namespace and task queue of the stack's own.
export TEMPORAL_ADDRESS="${E2E_TEMPORAL_ADDRESS:-localhost:8036}"
export TEMPORAL_NAMESPACE=e2e
export TEMPORAL_TASK_QUEUE=parley-e2e
export TEMPORAL_API_KEY=
# A sequence day lasts 86400 / 14400 = 6 seconds, so the default follow-ups (days 3 and 7) go
# 18 and 42 seconds after the intro. The grace period before a send is 57600 / 14400 = 4 seconds,
# long enough to press Cancel. Sourcing rounds come every 168 / 14400 hours (42 seconds) unless
# a spec asks for more.
export TIME_SCALE=14400
export SEND_GRACE_SECONDS=57600
export SOURCE_EVERY_HOURS=168
# A send Gmail answers with an error worth retrying is tried again after a second rather than
# five minutes, so a spec sees the retries run out and the draft fail.
export SEND_RETRY_SECONDS=1
# Each connected Gmail is read every three seconds (the shortest poll). Specs deliver replies
# through POST /api/dev/gmail/inbox, which reads the mailbox straight away, so they don't wait on
# the poll; it's what notices a grant Google stopped honouring.
export MAIL_POLL_SECONDS=1
# The worker reconciles as it starts and then every minute (its hour under TIME_SCALE, floored),
# as production does hourly. Demo accounts seeded with open searches are marked, so it leaves
# their history alone (api/app/reconcile.py).
export RECONCILE_WORKFLOWS=true
export APP_URL="http://localhost:$WEB_PORT"
export API_URL="http://localhost:$API_PORT"
export STORAGE_URL="$LOGS/storage"
export ANTHROPIC_API_KEY='' GEMINI_API_KEY='' GOOGLE_CLIENT_ID='' GOOGLE_CLIENT_SECRET='' FINDYMAIL_API_KEY='' MILLIONVERIFIER_API_KEY='' PDL_API_KEY=''
export LLM_CHAT='' LLM_SOURCE='' LLM_WRITE='' LLM_CALLS=''
# A developer's .env may redirect every send to one address or report errors to Sentry; neither
# belongs in a run of fakes.
export SEND_REDIRECT='' SENTRY_DSN=''
if [[ "$LIVE" == 1 ]]; then
  export LLM="$LIVE_LLM" FAKE_PROVIDERS=gmail,findymail,millionverifier,stripe
  export ANTHROPIC_API_KEY="$LIVE_ANTHROPIC_API_KEY" GEMINI_API_KEY="$LIVE_GEMINI_API_KEY" PDL_API_KEY="$LIVE_PDL_API_KEY"
  # A day lasts 24 minutes, a send's grace period two seconds, a mailbox poll three seconds (two,
  # raised to the mailbox workflow's minimum), and a running search tops itself up every 2.8
  # hours, so only Start and Find more run a round.
  export TIME_SCALE=60 SEND_GRACE_SECONDS=120 SEND_RETRY_SECONDS=60 MAIL_POLL_SECONDS=120 SOURCE_EVERY_HOURS=168
  # The people PDL finds have real addresses, and only the fake Gmail keeps the journey's emails
  # from reaching them. The Gmail step's InboxOnly is the one real sender.
  if [[ ",$FAKE_PROVIDERS," != *,gmail,* ]]; then
    echo "The live suite runs only with the fake Gmail (FAKE_PROVIDERS=$FAKE_PROVIDERS)." >&2
    exit 1
  fi
fi

UV="${UV:-uv}"
(cd "$ROOT/api" && "$UV" sync --locked --quiet && "$UV" run --no-sync python -m app.e2e)

# What runs the API and the worker: plain Python, or coverage.py in parallel mode, one data file
# per process. The settings are the unit tests' (api/pyproject.toml), except that the worker
# counts and the data is saved on SIGTERM: uvicorn re-raises the signal once it has shut down,
# so without that the API would exit before coverage wrote anything.
RUN=("$PY")
COVERAGE="$LOGS/cov"
if [[ "${E2E_COVERAGE:-}" == 1 || "${E2E_COVERAGE:-}" == web ]]; then
  rm -rf "$COVERAGE/web"
  mkdir -p "$COVERAGE/web"
  export E2E_WEB_COVERAGE="$COVERAGE/web"
fi
if [[ "${E2E_COVERAGE:-}" == 1 ]]; then
  find "$COVERAGE" -mindepth 1 -maxdepth 1 ! -name web -exec rm -rf {} +
  cat >"$COVERAGE/coveragerc" <<EOF
[run]
branch = true
source = app
concurrency = greenlet,thread
omit = app/smoke_llm.py,app/openapi_export.py
parallel = true
sigterm = true
data_file = $COVERAGE/.coverage
EOF
  RUN=("$PY" -m coverage run --rcfile="$COVERAGE/coveragerc")
fi

PIDS=()
# Workflows a run leaves running (mailbox polls, day runs, people waiting on a step) keep firing
# timers on the test clock with no worker to take them, until the dev server falls over. They
# end with the run.
end_workflows() {
  (cd "$ROOT" && docker compose exec -T temporal temporal workflow terminate \
    --namespace "$TEMPORAL_NAMESPACE" --query 'ExecutionStatus="Running"' \
    --reason "e2e run ended" --yes --address localhost:7233) >/dev/null 2>&1 || true
}
cleanup() {
  for pid in "${PIDS[@]:-}"; do
    if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; fi
  done
  wait 2>/dev/null || true
  if [[ ${#PIDS[@]} -gt 0 ]]; then end_workflows; fi
  PIDS=()
}
trap cleanup EXIT INT TERM

# Playwright's request context and the web app's proxy keep connections open between calls; a
# keep-alive longer than theirs stops uvicorn closing one just as it's reused (ECONNRESET).
(cd "$ROOT/api" && exec "${RUN[@]}" -m uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" \
  --timeout-keep-alive 75) \
  >"$LOGS/api.log" 2>&1 &
PIDS+=($!)
# The worker, started again whenever it exits until this script stops it. While the hold file
# exists it stays down, so a spec can act during an outage and then end it (e2e/restart/).
export E2E_WORKER_PID="$LOGS/worker.pid"
export E2E_WORKER_HOLD="$LOGS/worker.hold"
rm -f "$E2E_WORKER_HOLD"
: >"$LOGS/worker.log"
(
  worker=""
  trap '[[ -n "$worker" ]] && kill "$worker" 2>/dev/null; wait; exit 0' TERM INT
  while true; do
    while [[ -e "$E2E_WORKER_HOLD" ]]; do sleep 0.2; done
    (cd "$ROOT/api" && exec "${RUN[@]}" -m app.worker) >>"$LOGS/worker.log" 2>&1 &
    worker=$!
    echo "$worker" >"$E2E_WORKER_PID"
    wait "$worker" 2>/dev/null || true
    echo "e2e.sh: the worker ($worker) exited; starting it again" >>"$LOGS/worker.log"
    sleep 0.5
  done
) &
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
echo "e2e API on :$API_PORT, worker on Temporal ($TEMPORAL_NAMESPACE), LLM=$LLM, FAKE_PROVIDERS=$FAKE_PROVIDERS, logs in .e2e/"

# What the web app and the specs read.
export VITE_AUTH_PROVIDER=dev
export E2E_API_URL="http://localhost:$API_PORT"
# API_URL (above) is also the Vite proxy's target, so the web app's /api reaches the e2e API.

if [[ "$STACK_ONLY" == 1 ]]; then
  echo "Start the web app with: cd web && API_URL=$API_URL VITE_AUTH_PROVIDER=dev npm run dev -- --port $WEB_PORT --bypass-lock"
  echo "Ctrl-C stops the API and the worker."
  wait
  exit 0
fi

cd "$ROOT/web"
if [[ "$LIVE" == 1 ]]; then
  status=0
  E2E_SUITE=live npx playwright test "$@" || status=$?
  # The Gmail step copies the journey's sent intro, so it follows a whole journey that passed.
  if [[ "$status" == 0 && $# == 0 ]]; then
    (cd "$ROOT/api" && LIVE_TEST_INBOX="$LIVE_TEST_INBOX" \
      LIVE_GMAIL_REFRESH_TOKEN="$LIVE_GMAIL_REFRESH_TOKEN" \
      LIVE_GMAIL_REPLY_SECONDS="$LIVE_GMAIL_REPLY_SECONDS" \
      GOOGLE_CLIENT_ID="$LIVE_GOOGLE_CLIENT_ID" GOOGLE_CLIENT_SECRET="$LIVE_GOOGLE_CLIENT_SECRET" \
      "$PY" -m app.live_gmail) || status=$?
  elif [[ "$status" == 0 ]]; then
    echo "Live Gmail step skipped: it runs after the whole journey, not a chosen spec."
  fi
  # The run stored real people's names and contact details from PDL in the e2e database and the
  # fake mailboxes. Both go now, and the database is seeded again as a fake run leaves it.
  cleanup
  rm -rf "$LOGS/storage"
  (cd "$ROOT/api" && LLM=fake FAKE_PROVIDERS=true PDL_API_KEY='' "$PY" -m app.e2e >/dev/null) ||
    echo "e2e.sh: couldn't clear the live run's people from the e2e database; the next run's setup does." >&2
  exit "$status"
fi
status=0
npx playwright test "$@" || status=$?
# A Temporal dev server that degrades mid-run loses the namespace, and every spec after that
# times out waiting on a workflow that never started. Say so, rather than leave it to the timeouts.
if grep -q "Namespace $TEMPORAL_NAMESPACE is not found" "$LOGS/worker.log"; then
  echo "e2e.sh: Temporal lost the $TEMPORAL_NAMESPACE namespace during the run (.e2e/worker.log)," \
    "so workflow timeouts above are from that; restart it with docker compose restart temporal." >&2
  status=1
fi
if [[ "${E2E_COVERAGE:-}" == 1 ]]; then
  # Stopped first, so each process writes its data before it's combined.
  cleanup
  (cd "$ROOT/api" && "$PY" -m coverage combine --rcfile=pyproject.toml --quiet \
    --data-file="$COVERAGE/.coverage" "$COVERAGE" &&
    "$PY" -m coverage report --rcfile=pyproject.toml --data-file="$COVERAGE/.coverage" \
      --fail-under=0 &&
    "$PY" -m coverage json --rcfile=pyproject.toml --data-file="$COVERAGE/.coverage" \
      --fail-under=0 -q -o "$COVERAGE/api-e2e.json") || true
fi
exit "$status"
