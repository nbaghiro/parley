# Parley development commands. Ports: web 8030, API 8031, Postgres 8032, and for e2e the API on
# 8033, the web app on 8034 and the production sign-in screens on 8035. Temporal's dev server
# listens on 8036 (gRPC) with its web UI on 8037.
#
# `make up api web` starts Postgres, then runs the API and the web app side by side in this
# terminal. Ctrl-C stops both. Any of api, worker and web can be combined this way.

UV ?= uv
NPM ?= npm

.PHONY: help up down install api worker web run-api run-worker run-web \
	test test-api test-web lint lint-api lint-web fmt typecheck typecheck-api typecheck-web \
	gen-api migrate revision e2e e2e-live e2e-stack neon-check check seed eval smoke-llm

help:
	@echo "up          start Postgres 18 and the Temporal dev server (docker compose), then apply"
	@echo "            migrations; Temporal's UI is on http://parley.localhost/temporal"
	@echo "down        stop it"
	@echo "install     install backend (uv) and frontend (npm) dependencies, and Chromium for e2e"
	@echo "api         run the API on :8031 with reload"
	@echo "worker      run the Temporal worker: the search, candidate, mailbox and day workflows"
	@echo "web         run the web app on :8030"
	@echo "test        backend tests (needs 'make up') and frontend unit tests"
	@echo "lint        ruff check and format check, ESLint"
	@echo "fmt         ruff format and fix"
	@echo "typecheck   mypy strict, tsc --noEmit"
	@echo "gen-api     regenerate web/src/lib/api/schema.d.ts from the API's OpenAPI schema"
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
	@echo "check       lint, typecheck and test"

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

# --- Checks ---------------------------------------------------------------------------------

test: test-api test-web

test-api:
	cd api && $(UV) run pytest -q

test-web:
	cd web && $(NPM) test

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

check: lint typecheck test

# Offline: the schema comes from the app factory, so no server has to be running.
gen-api:
	cd api && $(UV) run python -m app.openapi_export ../web/openapi.json
	cd web && npx openapi-typescript openapi.json -o src/lib/api/schema.d.ts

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
