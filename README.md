# Parley

Parley is a recruiting assistant for one recruiter working alone. The recruiter pastes a job
description, Parley turns it into a search plan, scores candidates against it, drafts outreach
from the recruiter's Gmail and handles replies, and the recruiter approves each step. The
implementation plan is in `.docs/plan.md`.

This repository is at milestone M1a. The database has the seven tables from the plan, sign-in
runs through Neon Auth, a recruiter can edit their rules, and the worker runs its claiming loop
with no jobs yet. There's no agent, no candidates and no outreach so far; those arrive in M2 to
M5.

## Layout

- `api/` is the FastAPI app and the worker (Python, managed with uv).
- `web/` is the React app (Vite, TypeScript, Tailwind, managed with npm).
- `docker-compose.yml` runs Postgres 18 for local development.
- `scripts/e2e.sh` runs the end-to-end stack behind `make e2e`.
- `.docs/` holds the plan and the design references.

## Running it locally

You need Docker, [uv](https://docs.astral.sh/uv/) and Node 22 or later.

```sh
make install      # backend and frontend dependencies, and Chromium for the browser tests
make up api web   # Postgres, then the API and the web app; Ctrl-C stops both
```

`make up` also applies the database migrations. The web app is on http://localhost:8030 and
proxies `/api` to the API on http://localhost:8031. `GET /api/health` reports whether the API can
reach Postgres.

| Service | Port |
|---|---|
| Web app | 8030 |
| API | 8031 |
| Postgres | 8032 |
| API for `make e2e` | 8033 |
| Web app with the fake Neon sign-in, for `make e2e` | 8034 |
| Web app with the real Neon SDK against a stand-in for Neon, for `make e2e` | 8035 |

Every setting has a local default, so a `.env` is optional. To override something, copy
`.env.example` to `.env` at the repository root. Production refuses to start without a real
`SECRET_KEY` and https URLs.

## Signing in

Sign-up, sign-in, email codes and password resets are handled by Neon Auth, in the `parley`
Neon project. The web app gets a short-lived token from Neon Auth and sends it to the API as a
bearer header. The API checks it against Neon's published keys and creates the recruiter's row
on the first request. Local development uses the `dev` branch's auth by default
(`NEON_AUTH_URL`), and app data stays in the Docker Postgres.

To sign in without Neon, turn on the development issuer. The API then also trusts tokens signed
by a local key and serves `/api/dev/*` to mint them, and the web app shows a "Sign in as" list
of the demo accounts:

```sh
make seed                                          # five demo accounts, one per stage
AUTH_DEV_ISSUER=true make api                      # in one terminal
VITE_AUTH_PROVIDER=dev make web                    # in another
```

The demo accounts are `new` (first sign-in, nothing set up), `drafting` (a search drafted, not
started), `started` (a search live, nothing sourced yet), `active` (a few weeks in, with work
waiting) and `wrapped` (between roles, nothing waiting). Production refuses to start with the
development issuer on.

If `~/.cache/uv` isn't writable on your machine, prefix uv commands with
`UV_CACHE_DIR=/tmp/uv-cache`.

## Checks

```sh
make check        # lint, typecheck and test on both sides
make test         # pytest against Postgres (needs make up), then Vitest
make lint         # ruff check and format check, ESLint
make typecheck    # mypy strict, tsc --noEmit
make gen-api      # regenerate web/src/lib/api/schema.d.ts from the API's OpenAPI schema
make e2e          # Playwright against the real API, worker and Postgres
```

The backend tests run against a real Postgres, in a `parley_test` database they create on first
use and rebuild from the migrations at the start of each run. A test also checks that
`app/tables.py` still matches the migrations, and a recruiter isolation harness walks every API
route: each private route must refuse a request without a valid token, and each route that takes
an id must answer 404 for another recruiter's ids. Tests sign in with tokens from the development
issuer, so none of them call Neon. They never call Anthropic, Google or any other external
service either: provider keys are blanked in the test setup, so a local `.env` can't reach a live
service.

## End-to-end tests

`make e2e` runs the Playwright specs in `web/e2e/` against the real stack. It rebuilds a
`parley_e2e_test` database from the migrations and seeds the demo accounts, starts the API on
port 8033 with the development issuer, the scripted FakeLLM and fake providers, starts the
worker, and then runs Playwright, which serves the web app on 8030 with `VITE_AUTH_PROVIDER=dev`
and a second copy on 8034 with `VITE_AUTH_PROVIDER=fake-neon`. The second copy renders the
production sign-in screens (email and a one-time code, or Google) over a stand-in for Neon Auth
that mints its tokens from the dev issuer, so the specs in `web/e2e/neon/` cover those screens
without calling Neon. A third copy on 8035 uses the real Neon Auth adapter and SDK, with
`VITE_NEON_AUTH_URL` pointed at an address only the specs answer: `web/e2e/neon-sdk/` serves
Neon's endpoints there with Better Auth shaped answers, so the requests the SDK sends, the JWT it
reads back, its errors, the Google redirect, sign-out and the token refresh are all checked
against the real API, still without calling Neon.
Specs can ask `POST /api/dev/accounts {stage}` for a fresh account at any demo stage, so specs
running in parallel never share rows. Server logs go to `.e2e/`.

The web ports are fixed, so stop `make web` before running it. `make e2e ARGS="e2e/shell.spec.ts"`
runs one spec, and `make e2e-stack` starts only the API and the worker, for
`npx playwright test --ui`.

CI runs the same checks on every push, with Postgres as a service, and fails if the generated
API types in `web/` are out of date.

## Database migrations

```sh
make migrate                 # alembic upgrade head
make revision m="add table"  # autogenerate a migration from app/tables.py
```
