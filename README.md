# Parley

Parley is a recruiting assistant for one recruiter working alone. The recruiter pastes a job
description, Parley turns it into a search plan, scores candidates against it, drafts outreach
from the recruiter's Gmail and handles replies, and the recruiter approves each step. The
implementation plan is in `.docs/plan.md`.

This repository is at milestone M0: the API serves a health check, the web app serves an empty
page in light and dark themes, and CI runs both sides. Nothing else is built yet.

## Layout

- `api/` is the FastAPI app and the worker (Python, managed with uv).
- `web/` is the React app (Vite, TypeScript, Tailwind, managed with npm).
- `docker-compose.yml` runs Postgres 18 and Mailpit for local development.
- `.docs/` holds the plan and the design references.

## Running it locally

You need Docker, [uv](https://docs.astral.sh/uv/) and Node 22 or later.

```sh
make install      # backend and frontend dependencies
make up api web   # Postgres and Mailpit, then the API and the web app; Ctrl-C stops both
```

The web app is on http://localhost:8300 and proxies `/api` to the API on http://localhost:8301.
`GET /api/health` reports whether the API can reach Postgres.

| Service | Port |
|---|---|
| Web app | 8300 |
| API | 8301 |
| Postgres | 8302 |
| Mailpit (web) | 8304 |
| Mailpit (SMTP) | 8305 |

Every setting has a local default, so a `.env` is optional. To override something, copy
`.env.example` to `.env` at the repository root. Production refuses to start without a real
`SECRET_KEY` and https URLs.

If `~/.cache/uv` isn't writable on your machine, prefix uv commands with
`UV_CACHE_DIR=/tmp/uv-cache`.

## Checks

```sh
make check        # lint, typecheck and test on both sides
make test         # pytest against Postgres (needs make up), then Vitest
make lint         # ruff check and format check, ESLint
make typecheck    # mypy strict, tsc --noEmit
make gen-api      # regenerate web/src/lib/api/schema.d.ts from the API's OpenAPI schema
```

The backend tests run against a real Postgres, in a `parley_test` database they create on first
use. They never call Anthropic, Google or any other external service: provider keys are blanked
in the test setup, so a local `.env` can't reach a live service.

CI runs the same checks on every push, with Postgres as a service, and fails if the generated
API types in `web/` are out of date.

## Database migrations

```sh
make migrate                 # alembic upgrade head
make revision m="add table"  # autogenerate a migration from app/tables.py
```
