# Parley

Parley is a recruiting assistant for one recruiter working alone. The recruiter pastes a job
description, Parley turns it into a search plan, scores candidates against it, drafts outreach
from the recruiter's Gmail and handles replies, and the recruiter approves each step. The
implementation plan is in `.docs/plan.md`.

This repository is at milestone M1, foundations. The database has the seven tables from the
plan, a recruiter can sign up, confirm their email, sign in, reset a password and edit their
rules, and the worker runs its claiming loop with no jobs yet. There's no agent, no candidates
and no outreach so far; those arrive in M2 to M5.

## Layout

- `api/` is the FastAPI app and the worker (Python, managed with uv).
- `web/` is the React app (Vite, TypeScript, Tailwind, managed with npm).
- `docker-compose.yml` runs Postgres 18 and Mailpit for local development.
- `.docs/` holds the plan and the design references.

## Running it locally

You need Docker, [uv](https://docs.astral.sh/uv/) and Node 22 or later.

```sh
make install      # backend and frontend dependencies, and Chromium for the browser tests
make up api web   # Postgres and Mailpit, then the API and the web app; Ctrl-C stops both
```

`make up` also applies the database migrations. The web app is on http://localhost:8030 and
proxies `/api` to the API on http://localhost:8031. `GET /api/health` reports whether the API can
reach Postgres.

| Service | Port |
|---|---|
| Web app | 8030 |
| API | 8031 |
| Postgres | 8032 |
| Mailpit (web) | 8034 |
| Mailpit (SMTP) | 8035 |

Every setting has a local default, so a `.env` is optional. To override something, copy
`.env.example` to `.env` at the repository root. Production refuses to start without a real
`SECRET_KEY` and https URLs.

## Accounts and mail

Sign-up sends a confirmation link, and the account can't sign in until it's confirmed. Without a
`RESEND_API_KEY`, account mail goes over SMTP to Mailpit, so in development you open
http://localhost:8034 and click the link there. Password reset works the same way.

Five failed sign-ins lock an address for 15 minutes, and the anonymous auth routes are also
throttled per IP and per address. A password reset signs the account out everywhere else.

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
use and rebuild from the migrations at the start of each run. A test also checks that
`app/tables.py` still matches the migrations, and a recruiter isolation harness walks every API
route: each private route must refuse a request without a session, and each route that takes an
id must answer 404 for another recruiter's ids. They never call Anthropic, Google or any other external service: provider keys are blanked
in the test setup, so a local `.env` can't reach a live service.

CI runs the same checks on every push, with Postgres as a service, and fails if the generated
API types in `web/` are out of date.

## Database migrations

```sh
make migrate                 # alembic upgrade head
make revision m="add table"  # autogenerate a migration from app/tables.py
```
