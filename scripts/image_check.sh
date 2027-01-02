#!/usr/bin/env bash
# `make image-check`: build the production image and boot it the way Render does, then build the
# web app the way Render does and check the bundle (.docs/testing.md, "The production image").
#
#   1. Build api/Dockerfile.
#   2. Start the API and the worker with ENVIRONMENT=production and nothing else: both must exit
#      with refuse_unsafe's message rather than serve on development defaults.
#   3. With production-shaped placeholders (https URLs, a placeholder R2 bucket and keys, a
#      Temporal address and API key, non-empty provider keys) against a throwaway database on the
#      compose Postgres: run the pre-deploy `alembic upgrade head`, start the API, and check
#      /api/health answers 200 and the process isn't root. Start the worker with the same
#      settings and check it gets past the startup checks to connecting to Temporal (the
#      placeholder key turns on TLS, which the local dev server doesn't speak, so it stops there).
#   4. Start the worker against the local Temporal dev server, on a task queue of its own in the
#      `e2e` namespace, and check it starts, then stops cleanly on SIGTERM as Render stops it.
#   5. Build web/ with Render's environment from an empty env folder (not the repository's .env)
#      and check the bundle holds no dev issuer (the dev adapter, /api/dev routes, the demo
#      accounts) and no localhost URL.
#
# Every value here is a placeholder, so nothing reaches a real service: no keys are read from
# .env. The containers join docker compose's network to reach Postgres and Temporal by name, so
# `make up` (or CI's `docker compose up postgres temporal`) has to be running. Everything the
# script starts is removed when it ends, pass or fail.
#
# Written for the bash 3.2 that macOS ships.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

IMAGE="parley-api:image-check"
RUN="image-check-$$"
DATABASE="parley_image$$_test"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/parley-image-check.XXXXXX")"
CONTAINERS=()

say() { printf '\n==> %s\n' "$1"; }
pass() { printf '  ok    %s\n' "$1"; }
die() {
  printf '  fail  %s\n' "$1" >&2
  exit 1
}

psql_admin() { docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -q -U parley -d postgres "$@"; }

cleanup() {
  local status=$?
  for c in ${CONTAINERS[@]+"${CONTAINERS[@]}"}; do
    docker rm -f "$c" >/dev/null 2>&1 || true
  done
  psql_admin -c "drop database if exists \"$DATABASE\" with (force)" >/dev/null 2>&1 || true
  rm -rf "$WORK"
  exit "$status"
}
trap cleanup EXIT

postgres_id="$(docker compose ps -q postgres 2>/dev/null || true)"
temporal_id="$(docker compose ps -q temporal 2>/dev/null || true)"
[[ -n "$postgres_id" && -n "$temporal_id" ]] || die "Postgres and Temporal aren't running: make up"
NETWORK="$(docker inspect -f '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}' "$postgres_id" | awk '{print $1}')"
[[ -n "$NETWORK" ]] || die "couldn't find docker compose's network"

say "Building api/Dockerfile as $IMAGE"
docker build --quiet -t "$IMAGE" api >/dev/null
pass "built"
csp="$(grep -F "script-src" render.yaml)"
while IFS= read -r hash; do
  [[ -n "$hash" ]] || continue
  grep -qF "'sha256-$hash'" <<<"$csp" ||
    die "index.html's inline script hashes to sha256-$hash, which render.yaml's Content-Security-Policy doesn't allow"
done < <(python3 - "$WORK/dist/index.html" <<'PY'
import base64, hashlib, re, sys
html = open(sys.argv[1], encoding="utf-8").read()
for body in re.findall(r"<script>(.*?)</script>", html, re.S):
    print(base64.b64encode(hashlib.sha256(body.encode()).digest()).decode())
PY
)
pass "render.yaml's Content-Security-Policy allows the built index.html's inline script"

say "ENVIRONMENT=production with no settings"
for process in API worker; do
  if [[ "$process" == API ]]; then
    command=()
  else
    command=(python -m app.worker)
  fi
  set +e
  out="$(docker run --rm -e ENVIRONMENT=production "$IMAGE" ${command[@]+"${command[@]}"} 2>&1)"
  code=$?
  set -e
  [[ $code -ne 0 ]] || die "the $process started in production on development defaults"
  grep -qF "Parley's $process can't start in production with these settings" <<<"$out" ||
    die "the $process exited ($code) without refuse_unsafe's message: $(tail -3 <<<"$out")"
  grep -qF "SECRET_KEY must be set" <<<"$out" || die "the $process didn't list SECRET_KEY"
  pass "the $process refuses to start and says why"
done

psql_admin -c "create database \"$DATABASE\"" >/dev/null
SECRET="$(LC_ALL=C tr -dc 'a-f0-9' </dev/urandom | head -c 64 || true)"
ENV_FILE="$WORK/production.env"
cat >"$ENV_FILE" <<EOF
ENVIRONMENT=production
SECRET_KEY=$SECRET
APP_URL=https://parley.example
API_URL=https://api.parley.example
NEON_AUTH_URL=https://auth.parley.example/neondb/auth
DATABASE_URL=postgresql://parley:parley@postgres:5432/$DATABASE?sslmode=disable&channel_binding=disable
TEMPORAL_ADDRESS=temporal:7233
TEMPORAL_NAMESPACE=e2e
TEMPORAL_API_KEY=placeholder-temporal-key
TEMPORAL_TASK_QUEUE=$RUN
ANTHROPIC_API_KEY=placeholder-anthropic-key
PDL_API_KEY=placeholder-pdl-key
MILLIONVERIFIER_API_KEY=placeholder-millionverifier-key
GOOGLE_CLIENT_ID=placeholder-client-id
GOOGLE_CLIENT_SECRET=placeholder-client-secret
STORAGE_URL=r2://parley-image-check
R2_ENDPOINT=https://r2.parley.example
R2_ACCESS_KEY_ID=placeholder-r2-key
R2_SECRET_ACCESS_KEY=placeholder-r2-secret
LOG_FORMAT=text
EOF

say "Production-shaped settings on a throwaway database ($DATABASE)"
docker run --rm --network "$NETWORK" --env-file "$ENV_FILE" "$IMAGE" alembic upgrade head \
  >"$WORK/migrate.log" 2>&1 || die "alembic upgrade head failed: $(tail -5 "$WORK/migrate.log")"
current="$(docker run --rm --network "$NETWORK" --env-file "$ENV_FILE" "$IMAGE" alembic current 2>/dev/null)"
grep -q "(head)" <<<"$current" || die "the database isn't at head after the migration: $current"
pass "alembic upgrade head (Render's pre-deploy command), from Neon's postgresql://...?sslmode= form"

out="$(docker run --rm --network "$NETWORK" --env-file "$ENV_FILE" "$IMAGE" \
  uvicorn app.main:app --port 8000 2>&1 || true)"
grep -qF 'neon_auth."account" doesn'"'"'t exist' <<<"$out" ||
  die "the API started without the neon_auth tables: $(tail -3 <<<"$out")"
pass "the API refuses to start when DATABASE_URL has no neon_auth tables"
# The part of Neon Auth's tables the API edits (as in tests/integration/test_sign_in.py).
docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -q -U parley -d "$DATABASE" -c '
  create schema neon_auth;
  create table neon_auth."user" (id uuid primary key, email text, name text);
  create table neon_auth.account (id uuid primary key, "userId" uuid, "providerId" text);
  create table neon_auth.session (id uuid primary key, "userId" uuid, token text);' >/dev/null

api="$RUN-api"
CONTAINERS+=("$api")
docker run -d --name "$api" --network "$NETWORK" --env-file "$ENV_FILE" -e PORT=8000 \
  -p 127.0.0.1::8000 "$IMAGE" >/dev/null
port="$(docker port "$api" 8000/tcp | head -1 | awk -F: '{print $NF}')"
status=""
for _ in $(seq 1 60); do
  status="$(curl -s -o "$WORK/health.json" -w '%{http_code}' "http://127.0.0.1:$port/api/health" || true)"
  [[ "$status" == 200 ]] && break
  [[ "$(docker inspect -f '{{.State.Running}}' "$api")" == true ]] || break
  sleep 1
done
[[ "$status" == 200 ]] || die "/api/health answered '$status': $(docker logs "$api" 2>&1 | tail -5)"
grep -q '"database":"ok"' "$WORK/health.json" || die "/api/health: $(cat "$WORK/health.json")"
pass "the API serves /api/health with 200 and reaches Postgres"
uid="$(docker exec "$api" id -u)"
[[ "$uid" != 0 ]] || die "the API runs as root"
pass "the API runs as $(docker exec "$api" id -un) (uid $uid), not root"
if docker logs "$api" 2>&1 | grep -q "can't start in production"; then
  die "the API logged refuse_unsafe's message"
fi

worker="$RUN-worker-production"
CONTAINERS+=("$worker")
docker run -d --name "$worker" --network "$NETWORK" --env-file "$ENV_FILE" "$IMAGE" \
  python -m app.worker >/dev/null
reached=""
for _ in $(seq 1 30); do
  logs="$(docker logs "$worker" 2>&1)"
  grep -q "can't start in production" <<<"$logs" && die "the worker refused production-shaped settings"
  if grep -qF "Failed client connect" <<<"$logs"; then
    reached=1
    break
  fi
  [[ "$(docker inspect -f '{{.State.Running}}' "$worker")" == true ]] || break
  sleep 1
done
[[ -n "$reached" ]] ||
  die "the worker stopped before connecting to Temporal: $(docker logs "$worker" 2>&1 | tail -5)"
pass "the worker passes the production checks and gets as far as connecting to Temporal"
uid="$(docker inspect -f '{{.Config.User}}' "$IMAGE")"
[[ -n "$uid" && "$uid" != root && "$uid" != 0 ]] || die "the image's user is '$uid'"

say "The worker against the local Temporal dev server (queue $RUN)"
worker="$RUN-worker"
CONTAINERS+=("$worker")
docker run -d --name "$worker" --network "$NETWORK" \
  -e DATABASE_URL="postgresql+asyncpg://parley:parley@postgres:5432/$DATABASE" \
  -e TEMPORAL_ADDRESS=temporal:7233 -e TEMPORAL_NAMESPACE=e2e -e TEMPORAL_TASK_QUEUE="$RUN" \
  -e RECONCILE_WORKFLOWS=false -e LOG_FORMAT=text \
  "$IMAGE" python -m app.worker >/dev/null
started=""
for _ in $(seq 1 60); do
  if docker logs "$worker" 2>&1 | grep -q "worker started on $RUN"; then
    started=1
    break
  fi
  [[ "$(docker inspect -f '{{.State.Running}}' "$worker")" == true ]] || break
  sleep 1
done
[[ -n "$started" ]] || die "the worker didn't start: $(docker logs "$worker" 2>&1 | tail -5)"
pass "the worker connects and polls its task queue"
docker stop -t 30 "$worker" >/dev/null
code="$(docker inspect -f '{{.State.ExitCode}}' "$worker")"
docker logs "$worker" 2>&1 | grep -q "worker stopped" ||
  die "the worker didn't stop cleanly on SIGTERM (exit $code): $(docker logs "$worker" 2>&1 | tail -5)"
pass "the worker stops cleanly on SIGTERM (exit $code)"

say "Building web/ as Render does"
mkdir -p "$WORK/env" "$WORK/dist"
(
  cd web
  PARLEY_ENV_DIR="$WORK/env" VITE_SUPPORT_EMAIL=support@galleo.app \
    VITE_PRIVACY_EMAIL=privacy@galleo.app \
    npx vite build --outDir "$WORK/dist" --emptyOutDir --logLevel error
)
pass "built"
for marker in "/api/dev/" "parley.dev.session" "demo.new@example.com" "http://localhost" \
  "https://localhost" "127.0.0.1"; do
  if grep -rlF "$marker" "$WORK/dist" >/dev/null; then
    die "the production bundle holds '$marker': $(grep -rlF "$marker" "$WORK/dist" | head -3)"
  fi
done
pass "no dev issuer, demo accounts or localhost URL in the bundle"
grep -rqF "support@galleo.app" "$WORK/dist" || die "the bundle is missing Render's VITE_SUPPORT_EMAIL"
pass "Render's VITE_* settings are in the bundle"

printf '\nimage-check passed\n'
