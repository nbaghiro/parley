# Parley development commands. Ports: web 8030, API 8031, Postgres 8032, and for e2e the API on
# 8033, the web app on 8034 and the production sign-in screens on 8035. Temporal's dev server
# listens on 8036 (gRPC) with its web UI on 8037.
#
# `make up api web` starts Postgres, then runs the API and the web app side by side in this
# terminal. Ctrl-C stops both. Any of api, worker and web can be combined this way, and `make dev`
# does all of it: up, migrate, then the API, worker and web app with each log line prefixed.
#
# The test tiers (.docs/testing-plan.md section 2): `make doctor` checks the stack, `make check`
# is lint, types and the generated API schema, then `make test`, `test-workflows`,
# `test-migrations`, `image-check` and `e2e`. `make confirm` runs them all in that order and
# stops at the first failure.

UV ?= uv
NPM ?= npm

.PHONY: help up down install api worker web run-api run-worker run-web dev doctor confirm \
	test test-api test-web lint lint-api lint-web fmt typecheck typecheck-api typecheck-web \
	gen-api schema-check migrate revision e2e e2e-live e2e-stack neon-check check seed eval \
	smoke-llm test-workflows record-histories test-migrations image-check hosted-check

help:
	@echo "up          start Postgres 18 and the Temporal dev server (docker compose), then apply"
	@echo "            migrations; Temporal's UI is on http://parley.localhost/temporal"
	@echo "down        stop it"
	@echo "install     install backend (uv) and frontend (npm) dependencies, and Chromium for e2e"
	@echo "api         run the API on :8031 with reload"
	@echo "worker      run the Temporal worker: the search, candidate, mailbox and day workflows"
	@echo "web         run the web app on :8030"
	@echo "dev         up, migrate, then the API, worker and web app together with prefixed logs;"
	@echo "            Ctrl-C stops all three"
	@echo "doctor      check the local stack (Docker, Postgres, Temporal, ports, keys by name, tools,"
	@echo "            Neon, the dev proxy) and print the command that fixes each failure"
	@echo "confirm     doctor, check, test, test-workflows, test-migrations, image-check and e2e in"
	@echo "            order, stopping at the first failure: run it before calling something done"
	@echo "test        backend tests (needs 'make up') and frontend unit tests, with coverage floors"
	@echo "test-workflows    the workflow tests, the resilience cases and the history replay"
	@echo "record-histories  re-record the workflow histories the replay test checks"
	@echo "test-migrations   alembic check, the round trip and upgrades over seeded data"
	@echo "image-check       build and boot the production image, and check the web bundle"
	@echo "hosted-check      smoke the deployed app at URL=...: the public site, a throwaway"
	@echo "                  sign-up on Neon main, a drafted search, Delete account"
	@echo "lint        ruff check and format check, ESLint"
	@echo "fmt         ruff format and fix"
	@echo "typecheck   mypy strict, tsc --noEmit"
	@echo "gen-api     regenerate web/src/lib/api/schema.d.ts from the API's OpenAPI schema"
	@echo "schema-check  fail if web/src/lib/api/schema.d.ts is stale, without rewriting it"
	@echo "migrate     alembic upgrade head"
	@echo "revision    alembic revision --autogenerate -m \"\$$m\""
	@echo "e2e         Playwright against the real API, worker, Temporal and a fresh parley_e2e_test"
	@echo "            database"
	@echo "            (dev issuer, FakeLLM, fake providers); pass specs with ARGS=\"e2e/shell.spec.ts\""
	@echo "e2e-live    the live suite (web/e2e/live): real model and People Data Labs, fake Gmail;"
	@echo "            costs tokens and PDL credits, so run by hand"
	@echo "e2e-stack   start that API (:8033) and worker and wait, for playwright --ui"
	@echo "neon-check  live check of the API's Neon Auth provider against the dev branch: sign-up,"
	@echo "            codes, sign-in, reset, sessions, Google's start and delete, on a throwaway"
	@echo "            address it removes; needs the neon CLI signed in and network access"
	@echo "seed        recreate the demo accounts, one per recruiter stage (app/demo.py)"
	@echo "eval        run the eval set (api/evals/) against Claude: brief quality, scoring agreement,"
	@echo "            draft quality, reply classification; ARGS=\"--llm gemini\" for Gemini,"
	@echo "            ARGS=\"--llm fake\" for a dry run"
	@echo "smoke-llm   live check of the model adapters against real Claude and Gemini: a tool turn,"
	@echo "            a score, a reply classification and the Guard, with latency;"
	@echo "            ARGS=\"--providers gemini\""
	@echo "check       lint, typecheck and schema-check (tier 1; make test is tier 2)"

up:
	docker compose up -d --wait --remove-orphans
	cd api && $(UV) run alembic upgrade head

down:
	docker compose down

install:
	cd api && $(UV) sync
	cd web && $(NPM) install && npx playwright install chromium

# --- Servers --------------------------------------------------------------------------------

SERVERS := $(filter api worker web,$(MAKECMDGOALS))

# Every named server is started by the last one in the goal list, so they run in parallel even
# on make 3.81 (macOS), and one Ctrl-C stops them all.
api worker web:
	@if [ "$@" = "$(lastword $(SERVERS))" ]; then \
		trap 'kill 0' INT TERM; \
		for s in $(SERVERS); do $(MAKE) --no-print-directory run-$$s & done; \
		wait; \
	fi

run-api:
	cd api && $(UV) run uvicorn app.main:app --host 127.0.0.1 --port 8031 --reload

run-worker:
	cd api && $(UV) run python -m app.worker

run-web:
	cd web && $(NPM) run dev

dev:
	UV=$(UV) NPM=$(NPM) ./scripts/dev.sh

doctor:
	@./scripts/doctor.sh

# --- Checks ---------------------------------------------------------------------------------

test: test-api test-web

# Both with branch coverage, failing below the floors (api/pyproject.toml [tool.coverage.report],
# web/vite.config.ts test.coverage.thresholds), which sit a point under the measured totals.
test-api:
	cd api && $(UV) run pytest -q --cov --cov-report=term

test-web:
	cd web && $(NPM) run coverage

lint: lint-api lint-web

lint-api:
	cd api && $(UV) run ruff check . && $(UV) run ruff format --check .

lint-web:
	cd web && $(NPM) run lint

fmt:
	cd api && $(UV) run ruff check --fix . && $(UV) run ruff format .

typecheck: typecheck-api typecheck-web

typecheck-api:
	cd api && $(UV) run mypy app tests migrations

typecheck-web:
	cd web && $(NPM) run typecheck

# Tier 1, the static checks. Tests are tier 2 (make test); make confirm runs both.
check: lint typecheck schema-check

# Tiers 0 to 6 in order. Each runs in its own make so the first failure stops the rest.
confirm:
	$(MAKE) --no-print-directory doctor
	$(MAKE) --no-print-directory check
	$(MAKE) --no-print-directory test
	$(MAKE) --no-print-directory test-workflows
	$(MAKE) --no-print-directory test-migrations
	$(MAKE) --no-print-directory image-check
	$(MAKE) --no-print-directory e2e

# Tier 3 (api/tests/workflows): every workflow on Temporal's time-skipping test server with the
# real activities, the resilience cases, and the replay of the recorded histories. Needs
# Postgres (make up); the test server is downloaded and started by the tests.
test-workflows:
	cd api && $(UV) run pytest -q tests/workflows

# Re-record the histories test-workflows replays (api/tests/workflows/histories), from the
# tests that call flow.keep. Only after a change meant to behave differently for runs already in
# flight, and that change needs workflow.patched first (.docs/testing.md, Workflows).
HISTORIES = api/tests/workflows/histories
record-histories:
	rm -f $(HISTORIES)/*.json
	cd api && RECORD_HISTORIES=1 $(UV) run pytest -q tests/workflows \
		--ignore=tests/workflows/test_replay.py
	cd api && $(UV) run pytest -q tests/workflows/test_replay.py

# Tier 4 (api/tests/migrations): alembic check, the round trip, and an upgrade from each earlier
# revision over the demo data, each on a database of its own. Needs Postgres (make up).
test-migrations:
	cd api && $(UV) run pytest -q -m migrations tests/migrations

# Tier 5: build the production image and boot it (scripts/image_check.sh), then build the web
# app as Render does and check the bundle. Needs Docker, Postgres and Temporal (make up).
image-check:
	./scripts/image_check.sh

# Tier 8 (web/e2e/hosted): the deployed app through its own screens, the public site, a
# throwaway sign-up on Neon Auth's main branch (scripts/hosted_code.py plants the code; needs the
# neon CLI signed in), a drafted search that's never started, and Delete account. Against a
# local production build whose API runs the sign-in stand-in, add HOSTED_AUTH=stand-in
# (.docs/testing.md, Hosted smoke).
hosted-check:
	@if [ -z "$(URL)" ]; then \
		echo "make hosted-check needs URL=..., such as URL=https://parley-web-ne1w.onrender.com" >&2; \
		exit 1; \
	fi
	cd web && E2E_SUITE=hosted HOSTED_URL="$(URL)" HOSTED_AUTH="$(HOSTED_AUTH)" npx playwright test $(ARGS)

# Offline: the schema comes from the app factory, so no server has to be running.
gen-api:
	cd api && $(UV) run python -m app.openapi_export ../web/openapi.json
	cd web && npx openapi-typescript openapi.json -o src/lib/api/schema.d.ts

# Generates the types into web/node_modules/.cache (ignored, overwritten each run) and compares,
# so a stale schema.d.ts fails without the check rewriting the working tree.
SCHEMA_CHECK = web/node_modules/.cache/parley-schema-check
schema-check:
	@mkdir -p $(SCHEMA_CHECK)
	@cd api && $(UV) run python -m app.openapi_export ../$(SCHEMA_CHECK)/openapi.json
	@cd web && npx openapi-typescript ../$(SCHEMA_CHECK)/openapi.json \
		-o ../$(SCHEMA_CHECK)/schema.d.ts >/dev/null
	@if diff -q $(SCHEMA_CHECK)/schema.d.ts web/src/lib/api/schema.d.ts >/dev/null; then \
		echo "web/src/lib/api/schema.d.ts matches the API"; \
	else \
		echo "web/src/lib/api/schema.d.ts is stale: run make gen-api and commit it" >&2; exit 1; \
	fi

migrate:
	cd api && $(UV) run alembic upgrade head

revision:
	cd api && $(UV) run alembic revision --autogenerate -m "$(m)"

e2e:
	./scripts/e2e.sh $(ARGS)

e2e-live:
	./scripts/e2e.sh --live $(ARGS)

e2e-stack:
	./scripts/e2e.sh --stack

# Opt-in and live: drives app/identity.py's Neon provider against Neon Auth on the dev branch
# (.docs/neon-auth-plan.md section 9). ARGS="--json PATH" writes the checks and notes.
neon-check:
	cd api && $(UV) run python ../scripts/neon_auth_check.py $(ARGS)

seed:
	cd api && $(UV) run python -m app.demo

# By hand, before changing a prompt, the model or an effort level (plan section 12). Needs
# ANTHROPIC_API_KEY (or GEMINI_API_KEY with ARGS="--llm gemini") unless ARGS="--llm fake";
# drafting uses a throwaway parley_eval_test database.
eval:
	cd api && $(UV) run python -m app.evals $(ARGS)

# Opt-in and live: calls the real Claude and Gemini APIs with the keys in .env, never in tests.
smoke-llm:
	cd api && $(UV) run python -m app.smoke_llm $(ARGS)
