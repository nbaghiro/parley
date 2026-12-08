#!/usr/bin/env bash
# `make doctor`: checks the local stack before a test run and says what to fix
# (.docs/testing-plan.md, tier 0).
#
# Each check prints ok, warn or fail. A fail blocks the free tiers (make check, test, e2e and the
# rest of make confirm) and prints the one command that fixes it. A warn is something only an
# optional tier needs: a live key, Neon's `dev` database URL, a Gmail OAuth client, the dev
# proxy. Keys are named, never printed: the script reads whether a value is set and nothing else.
#
# The exit status is 1 when any check fails, so `make confirm` stops here first.
#
# Written for the bash 3.2 that macOS ships, so no associative arrays or mapfile.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT" || exit 1

FAILS=0
WARNS=0

if [[ -t 1 ]]; then
  GREEN=$'\033[32m' YELLOW=$'\033[33m' RED=$'\033[31m' DIM=$'\033[2m' RESET=$'\033[0m'
else
  GREEN="" YELLOW="" RED="" DIM="" RESET=""
fi

ok() { printf '  %sok%s    %s\n' "$GREEN" "$RESET" "$1"; }
warn() {
  WARNS=$((WARNS + 1))
  printf '  %swarn%s  %s\n' "$YELLOW" "$RESET" "$1"
  [[ -n "${2:-}" ]] && printf '        %sfix:%s %s\n' "$DIM" "$RESET" "$2"
  return 0
}
fail() {
  FAILS=$((FAILS + 1))
  printf '  %sfail%s  %s\n' "$RED" "$RESET" "$1"
  [[ -n "${2:-}" ]] && printf '        %sfix:%s %s\n' "$DIM" "$RESET" "$2"
  return 0
}
section() { printf '\n%s\n' "$1"; }

# Whether a setting has a non-empty value in the environment or in .env. Only the answer leaves
# this function; the value is never echoed.
has_key() {
  local name="$1" value
  value="${!name:-}"
  if [[ -z "$value" && -f "$ROOT/.env" ]]; then
    value="$(grep -E "^${name}=" "$ROOT/.env" | tail -1 | cut -d= -f2- | tr -d "\"' \r")"
  fi
  [[ -n "$value" ]]
}

# A public setting's value (a URL, not a secret), from the environment or .env.
public_value() {
  local name="$1" value
  value="${!name:-}"
  if [[ -z "$value" && -f "$ROOT/.env" ]]; then
    value="$(grep -E "^${name}=" "$ROOT/.env" | tail -1 | cut -d= -f2- | tr -d "\"' \r")"
  fi
  printf '%s' "$value"
}

listening_pid() { lsof -nP -iTCP:"$1" -sTCP:LISTEN -t 2>/dev/null | head -1; }

# --- Tools ----------------------------------------------------------------------------------

section "Tools"

DOCKER_UP=0
if ! command -v docker >/dev/null 2>&1; then
  fail "Docker isn't installed" "install Docker Desktop from https://docs.docker.com/get-docker/"
elif ! docker info >/dev/null 2>&1; then
  fail "Docker isn't running" "open -a Docker"
else
  DOCKER_UP=1
  ok "Docker is running"
fi

if command -v uv >/dev/null 2>&1; then
  ok "uv $(uv --version | awk '{print $2}')"
else
  fail "uv isn't installed" "curl -LsSf https://astral.sh/uv/install.sh | sh"
fi

if command -v node >/dev/null 2>&1; then
  node_version="$(node --version | tr -d v)"
  if [[ "${node_version%%.*}" -ge 22 ]]; then
    ok "Node $node_version"
  else
    fail "Node $node_version is older than the 22 web/package.json asks for" "install Node 22 or later"
  fi
else
  fail "Node isn't installed" "install Node 22 or later from https://nodejs.org"
fi

if [[ -x "$ROOT/api/.venv/bin/python" ]]; then
  ok "the API's virtualenv is installed (api/.venv)"
else
  fail "the API's dependencies aren't installed" "make install"
fi

CHROMIUM=""
if [[ -d "$ROOT/web/node_modules/@playwright/test" ]]; then
  ok "the web app's dependencies are installed (web/node_modules)"
  CHROMIUM="$(cd "$ROOT/web" && node -e \
    "import('@playwright/test').then((m) => console.log(m.chromium.executablePath()))" 2>/dev/null)"
  if [[ -n "$CHROMIUM" && -x "$CHROMIUM" ]]; then
    ok "Playwright's Chromium is installed"
  else
    fail "Playwright's Chromium isn't installed for this Playwright version" \
      "cd web && npx playwright install chromium"
  fi
else
  fail "the web app's dependencies aren't installed" "make install"
fi

# --- Services -------------------------------------------------------------------------------

section "Services (docker compose)"

POSTGRES_UP=0
if [[ "$DOCKER_UP" == 1 ]]; then
  if docker compose exec -T postgres pg_isready -U parley -d parley >/dev/null 2>&1; then
    POSTGRES_UP=1
    ok "Postgres is up on :8032"
  else
    fail "Postgres isn't up" "make up"
  fi

  if docker compose ps --status running --services 2>/dev/null | grep -qx temporal; then
    for namespace in default e2e; do
      if docker compose exec -T temporal temporal operator namespace describe \
        --namespace "$namespace" --address localhost:7233 >/dev/null 2>&1; then
        ok "Temporal is up on :8036 with the $namespace namespace"
      else
        fail "Temporal has no $namespace namespace" "docker compose up -d --force-recreate --wait temporal"
      fi
    done
  else
    fail "Temporal isn't up" "make up"
  fi

  if [[ "$POSTGRES_UP" == 1 ]]; then
    if (cd "$ROOT/api" && "$ROOT/api/.venv/bin/alembic" current 2>/dev/null | grep -q '(head)'); then
      ok "the dev database is at the latest migration"
    else
      fail "the dev database isn't at the latest migration" "make migrate"
    fi
  fi
else
  fail "Postgres and Temporal can't be checked without Docker" "open -a Docker, then make up"
fi

# --- Ports ----------------------------------------------------------------------------------

section "Ports"

# Who holds a port, judged by the listening process's working directory: our dev and e2e
# servers run from api/ or web/.
port_owner_is_ours() {
  local pid="$1" cwd
  cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -1)"
  [[ "$cwd" == "$ROOT" || "$cwd" == "$ROOT"/* ]]
}

check_app_port() {
  local port="$1" label="$2" pid
  pid="$(listening_pid "$port")"
  if [[ -z "$pid" ]]; then
    ok ":$port is free ($label)"
  elif port_owner_is_ours "$pid"; then
    ok ":$port is held by Parley's own $label"
  else
    fail ":$port ($label) is held by another program, $(ps -o comm= -p "$pid" | xargs basename) (pid $pid)" \
      "kill $pid"
  fi
}

check_e2e_port() {
  local port="$1" label="$2" pid
  pid="$(listening_pid "$port")"
  if [[ -z "$pid" ]]; then
    ok ":$port is free ($label)"
  elif port_owner_is_ours "$pid"; then
    warn ":$port ($label) is held by Parley, so an e2e run is going or one was left behind; make e2e refuses to start until it's free" \
      "kill $pid"
  else
    fail ":$port ($label) is held by another program, $(ps -o comm= -p "$pid" | xargs basename) (pid $pid)" \
      "kill $pid"
  fi
}

check_compose_port() {
  local port="$1" service="$2" container_port="$3" pid
  pid="$(listening_pid "$port")"
  if [[ -z "$pid" ]]; then
    ok ":$port is free ($service isn't running yet)"
  elif [[ "$DOCKER_UP" == 1 ]] &&
    docker compose port "$service" "$container_port" 2>/dev/null | grep -q ":$port\$"; then
    ok ":$port is held by Parley's $service container"
  else
    fail ":$port is held by something other than Parley's $service container (pid $pid)" \
      "docker ps, then stop the container publishing :$port"
  fi
}

check_app_port 8030 "web app"
check_app_port 8031 "API"
check_compose_port 8032 postgres 5432
check_e2e_port 8033 "e2e API"
check_e2e_port 8034 "e2e web app"
check_e2e_port 8035 "e2e sign-in screens"
check_compose_port 8036 temporal 7233

# --- Settings -------------------------------------------------------------------------------

section "Settings (.env, values never shown)"

if [[ -f "$ROOT/.env" ]]; then
  ok ".env is present"
else
  warn "there's no .env; every setting has a local default, but the live tiers need keys" \
    "cp .env.example .env"
fi

if has_key NEON_AUTH_DATABASE_URL; then
  # Only the shape is checked, and only these verdicts are printed.
  neon_db="$(public_value NEON_AUTH_DATABASE_URL)"
  if [[ "$neon_db" != postgresql+asyncpg://* ]]; then
    warn "NEON_AUTH_DATABASE_URL is set but doesn't start with postgresql+asyncpg://, so the API can't use it" \
      "edit .env: change the scheme to postgresql+asyncpg://"
  elif [[ "$neon_db" == *sslmode=* || "$neon_db" == *channel_binding=* ]]; then
    warn "NEON_AUTH_DATABASE_URL has sslmode or channel_binding, which the API's asyncpg driver doesn't accept" \
      "edit .env: replace them with ?ssl=require"
  else
    ok "NEON_AUTH_DATABASE_URL is set, so deleting an account also removes its Neon user on dev"
  fi
  unset neon_db
else
  warn "NEON_AUTH_DATABASE_URL isn't set: signing in through Neon dev works, but deleting an account leaves its Neon user behind" \
    "add dev's connection string to .env by hand (see .env.example; neon connection-string dev, as postgresql+asyncpg://...?ssl=require)"
fi

if has_key GOOGLE_CLIENT_ID && has_key GOOGLE_CLIENT_SECRET; then
  ok "a Google OAuth client is set, so real Gmail can be connected"
else
  warn "no Google OAuth client (GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET): local runs use the fake Gmail" \
    "create a Web application OAuth client with {APP_URL}/connect/gmail as a redirect URI"
fi

live_missing=""
has_key PDL_API_KEY || live_missing="$live_missing PDL_API_KEY"
has_key ANTHROPIC_API_KEY || live_missing="$live_missing ANTHROPIC_API_KEY"
if [[ -z "$live_missing" ]]; then
  ok "make e2e-live and make eval have their keys (PDL_API_KEY, ANTHROPIC_API_KEY)"
else
  warn "make e2e-live and make eval need${live_missing}" "add them to .env"
fi

gmail_missing=""
for key in LIVE_TEST_INBOX GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET LIVE_GMAIL_REFRESH_TOKEN; do
  has_key "$key" || gmail_missing="$gmail_missing $key"
done
if [[ -z "$gmail_missing" ]]; then
  ok "make e2e-live ends with the live Gmail step, to LIVE_TEST_INBOX only"
else
  warn "make e2e-live skips its live Gmail step: it needs${gmail_missing}" \
    "see README, The live suite, once you have a Google OAuth client and an inbox to test with"
fi

if has_key ANTHROPIC_API_KEY && has_key GEMINI_API_KEY; then
  ok "make smoke-llm has its keys (ANTHROPIC_API_KEY, GEMINI_API_KEY)"
else
  warn "make smoke-llm needs both ANTHROPIC_API_KEY and GEMINI_API_KEY (ARGS=\"--providers ...\" runs one)" \
    "add them to .env"
fi

if command -v neon >/dev/null 2>&1 || command -v neonctl >/dev/null 2>&1; then
  ok "the neon CLI is on PATH for make neon-check (whether it's signed in isn't checked here)"
else
  warn "make neon-check needs the neon CLI" "npm install -g neonctl && neon auth"
fi

# --- Network --------------------------------------------------------------------------------

section "Network"

NEON_AUTH_URL_VALUE="$(public_value NEON_AUTH_URL)"
if [[ -z "$NEON_AUTH_URL_VALUE" ]]; then
  # The API's default, the `dev` branch (NEON_DEV_AUTH_URL in api/app/settings.py).
  NEON_AUTH_URL_VALUE="$(grep -A2 '^NEON_DEV_AUTH_URL' "$ROOT/api/app/settings.py" |
    grep -o 'https://[^"]*' | head -1)"
fi
if [[ -z "$NEON_AUTH_URL_VALUE" ]]; then
  warn "couldn't find the Neon Auth URL to check" ""
else
  code="$(curl -s -o /dev/null -m 5 -w '%{http_code}' "${NEON_AUTH_URL_VALUE%/}/.well-known/jwks.json" || true)"
  if [[ "$code" == 200 ]]; then
    ok "Neon Auth answers at NEON_AUTH_URL (its signing keys load)"
  else
    warn "Neon Auth at NEON_AUTH_URL didn't answer (HTTP ${code:-none}); signing in through Neon won't work, the dev issuer and make e2e still will" \
      "check the network, then curl ${NEON_AUTH_URL_VALUE%/}/.well-known/jwks.json"
  fi
fi

# The dev proxy (~/Documents/code/dev-proxy, Caddy on :80) serves http://parley.localhost, the
# origin Neon's dev branch trusts for sign-in.
proxy_body="$(curl -s -m 3 http://parley.localhost/ 2>/dev/null)"
proxy_status=$?
proxy_code="$(curl -s -o /dev/null -m 3 -w '%{http_code}' http://parley.localhost/ 2>/dev/null || true)"
if [[ "$proxy_status" != 0 && "$proxy_code" == 000 ]]; then
  warn "http://parley.localhost doesn't answer: the dev proxy isn't running, and Neon sign-in needs that origin" \
    "node ~/Documents/code/dev-proxy/sync.mjs"
elif [[ "$proxy_body" == *'<div id="root">'* ]]; then
  ok "http://parley.localhost reaches the web app through the dev proxy"
elif [[ -z "$(listening_pid 8030)" ]]; then
  warn "the dev proxy answers on http://parley.localhost (HTTP $proxy_code), but the web app isn't running on :8030" \
    "make web"
else
  warn "http://parley.localhost answers (HTTP $proxy_code) but not with the web app; the proxy may not know local.yaml" \
    "node ~/Documents/code/dev-proxy/sync.mjs"
fi

# --- Summary --------------------------------------------------------------------------------

printf '\n'
if [[ "$FAILS" -gt 0 ]]; then
  printf '%s%d failed%s, %d warnings. Fix the failures, then run make doctor again.\n' \
    "$RED" "$FAILS" "$RESET" "$WARNS"
  exit 1
fi
printf '%sReady%s for make confirm (%d warnings, for the optional tiers).\n' "$GREEN" "$RESET" "$WARNS"
