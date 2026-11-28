# Parley

Parley is a recruiting assistant for one recruiter working alone. The recruiter pastes a job
description, Parley turns it into a search plan, scores candidates against it, drafts outreach
from the recruiter's Gmail and handles replies, and the recruiter approves each step. The
implementation plan is in `.docs/plan.md`.

This repository is at milestone M3. The database has the seven tables from the plan, sign-in
runs through Neon Auth, and a recruiter can edit their rules. M2 added the conversation: the
recruiter pastes or attaches a job description, the Planner drafts a plan from it, and the
recruiter changes the plan in chat or on its card and starts the search. M3 adds candidates:
people come in from LinkedIn (a pasted profile, profile URLs, the profile PDF or a Recruiter or
Sales Navigator CSV) or from People Data Labs and Apollo on the recruiter's own key, each person
is scored against the rubric with reasons, and the recruiter approves or skips them on the
people card or the candidate's sheet. Outreach and replies arrive in M4 and M5.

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

## The assistant

Parley's agents run on our own loop over the Claude Messages API (`api/app/agents/`), with
`claude-opus-5-5`. M2 builds the Planner. A recruiter's message goes to `POST /api/messages`,
which saves it and streams Parley's reply as server-sent events: the reply's id, progress
lines, text as it's written, cards as tools show them, and `done`. The reply is saved as it
streams, so it's complete in the thread even if the page closes mid-reply.

- **Runtime.** Each run is limited to 12 model turns, 50,000 tokens and 90 seconds, and each
  search (or the Today conversation) to `SEARCH_DAILY_TOKENS` per day. Every model turn is a
  `run.step` row in `log`, with the tools it called and the tokens it used. When a run fails or
  hits a limit, the reply carries a `notice` card that says what happened and, where it helps,
  offers Try again.
- **Brief parsing.** The Planner's `write_brief` tool sends the job description (pasted, or
  extracted from an attached PDF or text file) in one structured-output request and saves every
  section. Sections the recruiter set themselves are kept.
- **Cards.** A card in a message is `{type, ref}`, such as `{"type": "plan", "ref":
  "search:<id>"}`. The API addresses one by its key, `type:ref`: `GET
  /api/cards?ref=plan:search:<id>` returns its current data, and `POST /api/act {verb, ref,
  args}` runs one of its actions and returns the refreshed card. M2 builds the `plan` card
  (`edit_section`, `start`), the `file` card (`open`) and the `notice` card (`dismiss`, and
  its fix: `retry`, or `open_settings` from M3); card types not built yet load as
  `unavailable` until their milestone.
- **Files.** `POST /api/files` takes a PDF, a text file or a CSV, extracts its text and stores both
  under the recruiter's folder in `STORAGE_URL`. The key it returns goes in the message's
  `files`.

## Candidates and sourcing

- **Imports.** A recruiter adds people in a search's conversation. The Planner's
  `import_candidates` tool reads the latest message and its files (`api/app/imports.py`): a
  profile copied from LinkedIn, LinkedIn profile URLs one per line, the PDF LinkedIn generates
  ("Save to PDF"), or a CSV export from LinkedIn Recruiter, Sales Navigator or the connections
  export. Columns are matched by name. Anyone already in the search (same LinkedIn URL, email
  or provider id) is skipped, and only work email addresses are kept. When the parser can't
  read a pasted profile or a PDF, the model reads it once with structured output. A CSV is
  shown to the model as a preview; the tool reads the whole file.
- **People search keys.** Settings saves the recruiter's own People Data Labs or Apollo key
  with `PUT /api/connections/{provider} {key}`. The key is checked with the provider, sealed in
  the database and never returned; Settings sees the provider, its status and the key's last
  four characters. A key a provider later refuses is marked `failed` and a notice with Open
  Settings explains it.
- **Scoring.** Each person is scored in one structured-output request that returns `met`,
  `partial` or `missed` with evidence for every rubric line (`api/app/agents/scorer.py`). The
  fit score, whether someone is proposed (still new and at or above the bar) and the one-line
  reason are derived from those verdicts and the brief (`api/app/scoring.py`), so editing the
  rubric or the bar changes them without rescoring.
- **The Sourcer and the source job.** The worker claims each live search once a day (and right
  after it starts, or when the recruiter asks Parley to find more people), moves it to 05:00
  the next morning in the recruiter's time zone, and runs the Sourcer: it scores anyone waiting,
  searches People Data Labs or Apollo with the brief's titles, locations and must-haves, scores
  who it found and posts the proposed people in the search's conversation. Without a people
  search connected it says so once, with Open Settings, and makes no model call.
- **Cards.** The `people` card (`people:search:<id>[:<filter>[:<limit>]]`, filters `proposed`,
  `new`, `approved`, `skipped`, `contacted`, `declined` and `all`) lists people best fit first,
  with counts for every filter, and takes `approve`, `skip`, `undo` and `open` for one person or
  several. The `person` card (`person:candidate:<id>`) is the candidate's sheet: profile,
  career, every rubric line with its weight, verdict and evidence, and where they came from.
  Every decision goes through `set_stage` and writes a `stage.changed` log row, which `GET
  /api/log?search=<id>` returns with the rest of the search's activity.

Tests and `make e2e` use `FakeLLM` (`LLM=fake`), which plays the Planner and the Sourcer for
the cases the specs drive, reads job descriptions with simple patterns, and scores a profile by
checking each rubric line against its words, years, seniority and location. With
`FAKE_PROVIDERS=true` People Data Labs and Apollo answer from a pool of invented people
(`api/app/providers/fake_people.py`): any key is accepted except one starting with `bad`, a key
containing `unreachable` fails every search, and one containing `empty` finds nobody. Neither
fake calls Anthropic or a provider. Four phrases in a message reach the states that are
otherwise hard to produce: "simulate an error", "simulate a long run", "simulate the daily
limit" and "simulate a slow reply".
`api/tests/fixtures/job-description.pdf` is a sample description for upload tests, and
`api/tests/fixtures/imports/` holds invented people in LinkedIn's layouts for the import tests.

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
worker on a one-second tick, and then runs Playwright, which serves the web app on 8030 with `VITE_AUTH_PROVIDER=dev`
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
