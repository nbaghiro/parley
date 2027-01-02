# Parley

Parley is a recruiting assistant for one recruiter working alone. The recruiter pastes a job
description, and Parley turns it into a search plan, sources and scores candidates against it,
writes outreach from the recruiter's Gmail and handles replies. The recruiter chooses how much
it does alone: approve every send, approve only the first message to each person, or autopilot.
Everything that needs them collects in Needs you.

This file covers running Parley locally. [`CLAUDE.md`](CLAUDE.md) holds the coding rules and how
they're enforced, and [`.docs/README.md`](.docs/README.md) lists the product and architecture
docs.

## Layout

- `api/` is the FastAPI app and the Temporal worker (Python, managed with uv).
- `web/` is the React app (Vite, TypeScript, Tailwind, managed with npm).
- `docker-compose.yml` runs Postgres 18 and the Temporal dev server for local development.
- `scripts/` holds the scripts behind `make dev`, `make doctor`, `make e2e` and
  `make image-check`, the structure check (`check_structure.py`) and the pre-commit hook
  (`hooks/pre-commit`).
- `.docs/` holds the product and architecture docs, the design references and research.

## Prerequisites

You need Docker, [uv](https://docs.astral.sh/uv/) and Node 22 or later. `make lint` runs
shellcheck and actionlint from `PATH` when they're installed (`brew install shellcheck
actionlint`), and from their pinned Docker images when they aren't.

If `~/.cache/uv` isn't writable on your machine, prefix uv commands with
`UV_CACHE_DIR=/tmp/uv-cache`.

## Running it locally

```sh
make install      # dependencies, Chromium for the browser tests, and the pre-commit hook
make doctor       # checks Docker, Postgres, Temporal, ports, tools and keys, and says what to fix
make dev          # Postgres and Temporal, migrations, then the API, worker and web app
```

`make dev` prefixes each line of output with the process it came from (`api`, `worker`, `web`),
and Ctrl-C stops all three. The containers keep running until `make down`. It refuses to start
when 8030 or 8031 is taken.

To run only some of the pieces, start the containers with `make up`, which also applies the
migrations, then name the servers you want, such as `make api web` or `make api worker web`.
They run side by side in one terminal, and one Ctrl-C stops them all.

`make doctor` prints ok, warn or fail for each check, with the command that fixes each failure.
A failure blocks the free test tiers (Docker down, a port held by another program, Chromium
missing). A warning is something only an optional tier needs, such as a live key, a Gmail OAuth
client or the dev proxy behind http://parley.localhost. Keys are named, never shown.

The web app proxies `/api` to the API, and `GET /api/health` reports whether the API can reach
Postgres. Background work runs on [Temporal](https://temporal.io): the API changes Postgres and
then starts or signals a workflow, and the worker runs the workflows and the activities that do
the work. Locally Temporal is the dev server from `docker-compose.yml`, in the `default`
namespace on the `parley` task queue. It keeps its state in memory, so after restarting the
container, restart the worker too: as it starts, it sets each recruiter's daily schedule and
starts any workflow that should be running. Without a worker the API still works, but nothing
is sourced, drafted or sent. [`.docs/agent-runtime.md`](.docs/agent-runtime.md) describes each
workflow.

### Ports

| Service | Address |
|---|---|
| Web app | http://localhost:8030 |
| Web app through the dev proxy, the origin Neon sign-in trusts | http://parley.localhost |
| API | http://localhost:8031 |
| Postgres (user, password and database `parley`) | localhost:8032 |
| API for `make e2e` | localhost:8033 |
| Web app with the demo accounts, for `make e2e` | localhost:8034 |
| Web app with the production sign-in screens, for `make e2e` | localhost:8035 |
| Temporal dev server (gRPC) | localhost:8036 |
| Temporal UI | http://localhost:8037/temporal, or http://parley.localhost/temporal |

## Settings

Every setting has a local default, so a `.env` is optional. To override something, copy
`.env.example` to `.env` at the repository root. `.env.example` lists every variable with a
comment on what it does. Production refuses to start on the development defaults, such as the
local `SECRET_KEY`, plain http URLs, `LLM=fake` or `FAKE_PROVIDERS`.

The switches that matter most locally:

- `LLM` picks the model provider for every agent role: `anthropic`, `gemini` or `fake` (the
  scripted FakeLLM, which needs no key). `.docs/agent-runtime.md` section 5 covers the per-role
  overrides and the model names.
- `FAKE_PROVIDERS=true` swaps Gmail, People Data Labs, Findymail and MillionVerifier for
  in-process fakes. `.docs/testing.md` ("The fakes") lists their modes.
- `PDL_API_KEY` is the People Data Labs key every search runs on. Without it, sourcing only
  scores the people a recruiter imports.

## Signing in locally

Accounts live in Neon Auth, and the web app signs in through the API's own `/api/auth` routes,
never Neon directly. There are three ways to sign in locally.

**The demo accounts, without Neon.** Turn on the development issuer. The API then also trusts
tokens signed by a local key, and the web app shows a "Sign in as" list of the demo accounts:

```sh
make seed                                          # seven demo accounts, one per stage
AUTH_DEV_ISSUER=true make api                      # in one terminal
VITE_AUTH_PROVIDER=dev make web                    # in another
```

**The production sign-in screens, without Neon.** Start the API with `AUTH_STAND_IN=true`. It
swaps Neon for an in-memory stand-in: any address works, every code is `000000`, and Continue
with Google opens a page the API serves. Accounts disappear when the API restarts.

**Neon's `dev` branch.** This is the default (`NEON_AUTH_URL`), and it works from
http://parley.localhost, the origin the `dev` branch trusts. App data still stays in the Docker
Postgres. Deleting an account, and clearing a password set before an address was proven, also
need `NEON_AUTH_DATABASE_URL` set to the `dev` branch's connection string; the comment above it
in `.env.example` says how to get one. It carries a password, so it goes in `.env` only.

`.docs/neon-auth-plan.md` has the sign-in design and the protocol notes.

## Tests

The checks come in tiers. Each has one make target, and CI runs the free ones on every pull
request and every push to `main`.

| Tier | Target | What it runs |
|---|---|---|
| 0 | `make doctor` | The local stack, in seconds |
| 1 | `make check` | Lint, types, the generated API schema and the structure check; also the pre-commit hook |
| 2 | `make test` | pytest against Postgres (needs `make up`), the workflow tests included, then Vitest, with coverage floors |
| 3 | `make test-workflows` | The workflow tests, the resilience cases and the history replay, on their own |
| 4 | `make test-migrations` | `alembic check`, a round trip and upgrades over seeded data |
| 5 | `make image-check` | Builds and boots the production image, and checks the web bundle |
| 6 | `make e2e` | Playwright against the real API, worker, Temporal and Postgres, on fakes |
| 7 | `make e2e-live`, `make smoke-llm`, `make eval`, `make neon-check` | Real models, People Data Labs or Neon, by hand: these cost tokens and credits |
| 8 | `make hosted-check URL=...` | The deployed app through its own screens |

Run `make confirm` before calling something done. It runs tiers 0 to 6 in order (tier 3 inside
`make test`), then `make coverage-web`, which holds the web's coverage floors on Vitest and the
e2e specs together, and stops at the first failure.

Other targets you'll use:

```sh
make lint         # ruff check and format check, ESLint, shellcheck and actionlint
make typecheck    # mypy strict, tsc
make format       # ruff check --fix, ruff format and Prettier
make gen-api      # regenerate web/src/lib/api/schema.d.ts from the API's OpenAPI schema
make schema-check # fail if web/src/lib/api/schema.d.ts is stale, without rewriting it
make structure    # refuse loosened lint, type or coverage config and any suppression comment
```

[`.docs/testing.md`](.docs/testing.md) is the guide to testing: what each tier covers and costs,
the fakes and the development routes, the flow map with the spec that proves each recruiter
flow, coverage, the workflow histories, the live tier and CI.

### End-to-end tests

`make e2e` rebuilds a `parley_e2e_test` database, seeds the demo accounts, and starts its own
API on 8033 and a worker in Temporal's `e2e` namespace, with FakeLLM and the fake providers.
Then Playwright serves the web app on 8034 and 8035 and runs the specs in `web/e2e/`. Server
logs go to `.e2e/`. The web ports are fixed, so stop `make web` first.

`make e2e ARGS="e2e/shell.spec.ts"` runs one spec, and `make e2e-stack` starts only the API and
the worker, for `npx playwright test --ui`.

## Database migrations

```sh
make migrate                 # alembic upgrade head
make revision m="add table"  # autogenerate a migration from app/tables.py
```

## Docs

[`.docs/README.md`](.docs/README.md) indexes the docs. Before changing behaviour, read
[`data-model.md`](.docs/data-model.md) (the tables and the send checks),
[`agent-runtime.md`](.docs/agent-runtime.md) (workflows, agents, cards and tools) and
[`testing.md`](.docs/testing.md) (the test tiers).
