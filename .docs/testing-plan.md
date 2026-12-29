# Testing plan: a confirmation layer we can trust

Status: built, and running in CI since 2026-12-08. Built on 2026-12-07 by
`.claude/workflows/confirmation.js`; `testing.md` describes the tiers as they now stand.

The goal is one answer to "does Parley work?" that holds locally and in CI. Today's test
suite is already broad, so this plan builds on it rather than replacing it. It closes the
gaps between the tiers, makes the local stack one command to bring up and check, and gives
CI a fast gate for every push plus a slower live gate that touches the real model and
providers on purpose.

## 1. What exists today

| Tier | What runs | Where |
|---|---|---|
| Static | ruff, ruff format, mypy strict (app, tests, migrations), ESLint, tsc, the OpenAPI schema check | `make check`, CI `api`, `web`, `schema` |
| Unit and integration | 667 pytest tests against a real Postgres (FakeLLM, fake providers), 467 Vitest tests | `make test`, CI `api`, `web` |
| Workflows | 47 tests on Temporal's time-skipping server with the real activities: search (8), candidate (30), day (6), mailbox (3) | part of pytest |
| End to end | 174 Playwright tests on the real API, worker, Temporal dev server and a fresh database, with the dev issuer or the auth stand-in, FakeLLM and fake providers | `make e2e`, CI `e2e` |
| Live | The live journey (real Claude and PDL, fake Gmail, Findymail, MillionVerifier), the Neon Auth check against `dev`, the model smoke test, the eval set | `make e2e-live`, `make neon-check`, `make smoke-llm`, `make eval`, local only |

### Gaps

1. **CI hasn't run on GitHub yet.** The first push to `nbaghiro/parley` ended in
   `startup_failure` before any job started. The cause could be the workflow file or the
   account's Actions minutes for private repos, and it's the first thing to settle.
2. **Workflow upgrades aren't checked.** Nothing replays recorded workflow histories against
   the current code. A change that breaks determinism would only show up when a running
   search in production fails to replay.
3. **Workflow resilience is mostly untested.** The tests cover the happy paths and timers
   well. They say less about a worker restarting mid-activity, an activity retried after a
   partial write, a signal arriving during an activity, or Temporal being down when the API
   tries to signal.
4. **Migrations are tested only by being run.** Nothing checks that the models and the
   migrations agree (`alembic check`), that a downgrade then upgrade round-trips, or that
   migrations run on a database already holding data.
5. **The production image is never booted in CI.** The Docker image, `refuse_unsafe`, the
   pre-deploy migration and `/api/health` were first exercised on Render.
6. **No coverage numbers.** We can't see which modules the suite leaves dark, so we can't hold
   the line.
7. **No product-flow map.** The e2e specs grew screen by screen. There's no list of the flows
   a recruiter goes through with the test that proves each one, so gaps are invisible.
8. **The live tier isn't in CI.** It needs keys and costs money, so it should run on demand
   and nightly, never on every push.
9. **Local setup is a series of steps someone has to know.** Sign-in through Neon `dev` needs
   `NEON_AUTH_DATABASE_URL`; Gmail needs an OAuth client; nothing checks the stack before a
   test run and says what's missing.
10. **Flakiness is unmeasured.** A test that fails one run in twenty erodes trust in the
    gate. Nothing runs the suite repeatedly to find it.

## 2. The tiers we end up with

Each tier has one make target, one CI job, and a clear cost.

| Tier | Make target | CI | Cost and time |
|---|---|---|---|
| 0. Doctor | `make doctor` | n/a | Free, seconds. Checks the local stack and says what to fix |
| 1. Static | `make check` (lint, types, schema) | every push | Free, ~2 min |
| 2. Unit and integration | `make test` with coverage | every push | Free, ~3 min |
| 3. Workflows | `make test-workflows`, including replay | every push | Free, ~2 min |
| 4. Migrations | `make test-migrations` | every push | Free, ~1 min |
| 5. Image | `make image-check` | every push | Free, ~3 min |
| 6. End to end on fakes | `make e2e` | every push | Free, ~8 min |
| 7. Live | `make e2e-live`, `neon-check`, `smoke-llm`, `eval` | manual and nightly | Real money: Claude tokens, up to 10 PDL credits a run |
| 8. Hosted smoke | `make hosted-check URL=...` | after each Render deploy, once the secrets are in | Small: one throwaway sign-up and a search, no outreach |

`make confirm` runs tiers 0 to 6 locally in order and stops at the first failure. That is the
command to run before calling something done.

## 3. The work

### 3.1 CI on GitHub

- Find why the run ended in `startup_failure` (`gh run view`, the workflow file through
  `actionlint`, and the account's Actions settings and minutes). Fix what's in the repo; if
  it's billing or the minutes cap, stop and tell Naib.
- Split `ci.yml` into the tiers above, with `concurrency` cancelling superseded runs on the
  same branch, caches for uv, npm and the Playwright browsers, and the Playwright report and
  traces uploaded on failure.
- Add `live.yml`: `workflow_dispatch` and a nightly schedule, reading the keys from GitHub
  Actions secrets (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `PDL_API_KEY`, the Neon API key for
  the `dev` branch check). The jobs skip with a notice, not a failure, when a secret is
  missing. Naib adds the secrets; the workflow never does.
- Add a nightly flake job: the e2e suite with `--repeat-each=3` and pytest's workflow tests
  three times, reporting any test that failed once and passed once.

### 3.2 Local stack

- `make doctor`: Docker running, Postgres and Temporal up with the namespaces the stack and e2e use,
  ports 8030 to 8036 free or held by our own processes, `.env` present with the keys each
  tier needs (named, never printed), Node and uv versions, Playwright's Chromium installed,
  the Neon `dev` auth URL reachable, `parley.localhost` resolving through the dev proxy.
  Each failed check prints the one command that fixes it.
- `make dev`: `up`, `migrate`, then the API, worker and web together with prefixed logs,
  stopped together with Ctrl-C.
- Sign-in through Neon `dev` locally: document `NEON_AUTH_DATABASE_URL` for the `dev` branch
  in `.env.example` and the README, and have `doctor` say when it's missing. Naib puts the
  value in `.env` (the classifier stops an agent writing a connection string there).
- Gmail locally needs a Google OAuth client. Until Naib makes one, local runs keep fake
  Gmail, and `doctor` says so.

### 3.3 Unit and integration

- Coverage with `pytest-cov` (branch coverage) and Vitest's v8 coverage. Record today's
  numbers, set the floor a point below them so the gate holds the line without blocking on
  noise, and list the ten least-covered modules in the testing doc.
- Fill the gaps the coverage report and the flow map point to, starting with code that sends
  mail, spends credits, or touches another recruiter's data.

### 3.4 Workflows

- **Replay.** A fixture records the histories of real runs from the workflow tests (a search
  from brief to approved intros, a candidate through draft, send, reply and follow-up, a day
  and a mailbox cycle) into `api/tests/workflows/histories/`. A test replays every recorded
  history with `temporalio.worker.Replayer` against the current workflows. `make
  record-histories` refreshes them on purpose when a change is meant to be incompatible, and
  that change then has to use `workflow.patched`. `testing.md` (Workflows) says how.
- **Resilience**, each on the time-skipping server:
  - a worker stopped mid-activity and a new one started: the workflow finishes, and the
    activity's writes happen once;
  - an activity that fails after a partial write and is retried: no duplicate message, no
    double credit charge;
  - a signal (approve, pause, a raised allowance) arriving while an activity runs;
  - pause and resume across a timer;
  - Temporal down when the API signals: the request still commits, and the signal is
    delivered when Temporal is back (or the API answers with the error the code promises);
  - a candidate workflow for a deleted account ending cleanly.
- `make test-workflows` runs the workflow tests and the replay test on their own.

### 3.5 Migrations

- `alembic check` against a fresh database, failing when the models and migrations differ.
- A round trip: upgrade to head, downgrade to base, upgrade again, on a fresh database.
- Upgrade from each earlier revision with the demo seed loaded at that revision, so a
  migration that breaks on real rows fails here.

### 3.6 The production image

- `make image-check`: build `api/Dockerfile`, then:
  - start it with `ENVIRONMENT=production` and no keys, and assert it exits with the
    `refuse_unsafe` message;
  - start it with production-shaped placeholder values (an https app URL, a placeholder R2
    bucket and keys, a Temporal address pointing at the local dev server, non-empty provider
    keys) against a throwaway Postgres, run `alembic upgrade head`, and assert `/api/health`
    answers 200 and the process runs as a non-root user;
  - start the worker command and assert it gets as far as connecting to Temporal.
- Also build `web` with the production env and check the bundle holds no dev issuer and no
  `localhost` API URL.

### 3.7 Product flows end to end

- Write the flow map in `.docs/testing.md`: every flow a recruiter goes through, the spec and
  test that proves it, and the tier. At least:
  - sign-up, verify, password sign-in, a wrong password, code sign-in, reset, Google,
    sign-out, delete account;
  - first-run setup (postal address, mailbox connection);
  - a search from the brief to a plan, sourcing, scoring, review, approve and reject;
  - drafting, the Guard holding a draft, editing, approving and sending;
  - replies: interested, not interested, out of office, unsubscribe, and the hand-over;
  - follow-ups on their timers, and stopping them on a reply;
  - the daily brief (Today), Needs you, limits and credits running out;
  - imports (CSV and PDF), people, chat with the agent, pause and resume a search;
  - settings, rules and autonomy levels;
  - isolation between two recruiters;
  - the public site and unsubscribe page.
- Add a spec for each flow without one, on the fake tier. Prefer a long journey spec where
  the steps depend on each other, and keep each test independent where they don't.
- Make the e2e suite runnable with `--repeat-each=3` cleanly before calling it done.

### 3.8 Live tier

- `e2e-live` stays as it is (real Claude and PDL, fake Gmail, Findymail and MillionVerifier,
  `CREDITS=10`) and gains a guard: it refuses to run when PDL reports fewer than 20 credits
  left this month.
- A new opt-in step in the live journey sends one approved email through real Gmail, only to
  an address in `LIVE_TEST_INBOX` (an address Naib owns), only when that variable and a
  Google OAuth client are set, and reads the reply back. It refuses any other recipient in
  code, not just in config. Until Naib sets it up, the step is skipped and says so.
- `neon-check`, `smoke-llm` and `eval` run in `live.yml` too.

### 3.9 Hosted smoke

- `make hosted-check URL=https://parley-web-ne1w.onrender.com`: a Playwright project that
  loads the public site, signs up a throwaway address (the code read the same way
  `neon-check` reads it, on `main` this time, then the user deleted), creates a search
  without approving any outreach, and deletes the account. Written now; run once the Render
  services have their secrets and are resumed.

## 4. Rules for the run

- No test emails a real person. Fake providers on every tier but the opt-in live Gmail step,
  which can only reach `LIVE_TEST_INBOX`.
- No secret in a log, a file under version control, a CI log or a test report.
- Fix the code under test when a test finds a bug; only change a test when it encodes
  behaviour we meant to change, and say so.
- Neon: the `dev` branch only, except the hosted check which uses `main` for its own
  throwaway user. Never another project in the Galleo org.
- Render and GitHub settings aren't changed by the workflow. Claude commits and pushes after
  the workflow and Naib's review, then watches CI.

## 5. What Naib does

- Say go.
- After the run: add the GitHub Actions secrets for `live.yml`, put the `dev`
  `NEON_AUTH_DATABASE_URL` in `.env`, and, when ready, create the Gmail OAuth client and pick
  the `LIVE_TEST_INBOX` address.

## 6. Results

Run on 2026-12-07, in seven phases, on Naib's MacBook. Every phase's checks passed. Nothing has
run on GitHub yet, so the CI jobs are checked by actionlint and by running their make targets
locally, not by a green run. `testing.md` describes the tiers as built; this section records the
run.

### What each tier ran

The totals are from the final `make confirm` and the Confirm phase before it.

| Tier | Result |
|---|---|
| 0. Doctor | Exit 0, "Ready for make confirm", with three warnings, all for optional tiers: no `NEON_AUTH_DATABASE_URL`, no Google OAuth client (so local runs use the fake Gmail), and the live Gmail values unset. Its failure paths were tried too: a foreign listener on 8034 fails with the command to free it and exit 1, and a malformed `NEON_AUTH_DATABASE_URL` warns without printing the value |
| 1. Static | ruff and ruff format (215 files), mypy strict (205 files), ESLint with the e2e mock check, tsc and the schema check, in about 9 s. The schema check was shown to fail on a stale file |
| 2. Unit and integration | 804 pytest tests (3 migration tests deselected for their own tier) and 475 Vitest tests in 53 files. Coverage below |
| 3. Workflows | 103 tests: 47 workflow tests, 22 resilience tests and 34 replay checks over 16 recorded histories, in 33 to 43 s |
| 4. Migrations | 3 tests in 2 s: `alembic check`, the step-by-step round trip, and upgrades from each earlier revision over the demo data. Removing the data change in 0002 made it fail |
| 5. Image | All 12 checks: the image builds, the API and worker refuse production with no settings, the migration reaches head, `/api/health` answers 200 as uid 1000, the production worker gets as far as Temporal, the local worker stops cleanly on SIGTERM, and the web bundle holds no dev issuer or localhost URL |
| 6. End to end | 181 Playwright tests in 3.5 minutes (the `chromium` and `neon` projects), 7 more than the 174 at the start |
| 7. Live | `neon-check` 35 of 35 on `dev`, free; `smoke-llm` 8 of 8 (3,511 Claude and 1,645 Gemini tokens); `e2e-live` 11 of 11 in 2.4 minutes on the second run (8 PDL search credits a run, 326,307 tokens over 13 agent runs), with the Gmail step skipped because it isn't set up; `eval --limit 1` all passing (briefs 10/10, scoring 10/10, drafts 10/10, replies 1/1), with no token total printed |
| 8. Hosted smoke | Passed once against a local production build served by `vite preview`, with the API's sign-in stand-in. Not run against Render or Neon `main` |

`make confirm` stopped at the first failure as intended while tier 3 was still unbuilt, and ran
end to end with exit 0 at the end of the run.

### Coverage

| Side | At the start | When the gate went in | At the end | Floor |
|---|---|---|---|---|
| API, branch | 86.8% | 87.7% (727 tests) | 87.9% (802 tests, before the last 2) | 86% |
| Web, statements | 86.2% | 86.6% (475 tests) | 86.6% | 85% (branches 80, functions 80, lines 89) |

The least covered modules on each side are listed in `testing.md`.

### Flaky tests

None at the end. The e2e suite ran three times over in two shards (543 passed, 0 failed, with
retries off), and the workflow tests three times (103 passed each time). Before the fix, about
one full workflow run in eight failed: Temporal's time-skipping server logged "invalid history
builder state" when a signal and a time skip overlapped, and the skip timed out. `Flow.settle`
in the workflow tests' conftest now waits until a workflow has handled what it was sent before
time is skipped, and six runs in a row passed after it.

### Bugs the new tests found

Each was fixed in the code under test. Two tests were changed, and both are noted.

**Workflows and credits**

1. A sourcing round could spend People Data Labs credits that never reached the ledger, then
   search and pay again on retry. Credits were held in memory until the run's `run.finished`
   row at the end. A worker that died, or a round that hit its 15-minute timeout (a
   `CancelledError`, which the runtime's `except Exception` doesn't catch), lost them, and the
   retried Sourcer searched again. Now a run that commits its steps writes its `run.finished`
   row with the first step and updates it with each later one, in the step's transaction. A
   round's row carries its key, whether it searched, who it scored and any credit proposals, and
   `work.source_round` reads earlier attempts of the same round: it doesn't search again, it
   scores whoever was left unscored, and the update counts everyone the round proposed.
2. `write_step` retried after its draft had committed returned None, which the workflow read as
   an empty draft, so it waited 10 minutes. It now returns the draft that already exists. The
   test in `tests/agents/test_work.py` expected None on a second call; that was the behaviour
   being fixed, so it now expects the same id with nothing new written.
3. A check-in whose draft failed on every attempt was later written as an ordinary follow-up,
   without the check-in instructions. The `write_step` activity now passes them when a check-in
   was recorded and nothing has been written to the person since.
4. Deleting an account while its workflows were mid-activity could deadlock in Postgres and
   answer 500. The account delete now takes its locks in the order the account's own work
   takes them (its searches, then its candidates and people, then the user row), so a Writer
   step under way finishes first instead of deadlocking with it. A send, which holds the user
   row first, can still collide; then the delete waits a moment and runs again, up to five
   times, with nothing written earlier in the transaction and the queued terminate signals
   kept on the session.

**Product flows**

5. Ground rules' Leave out (excluded companies and email domains) wasn't applied when sourcing.
   The Sourcer only passed it to the model as context, so `exclusions.spec.ts` saw a person from
   an excluded company proposed, though the UI promises Parley never sources or contacts them.
   `search_people` now adds the excluded companies to the provider query (the first 25) and
   checks every hit against the full list, and drops hits on an excluded email domain or a
   subdomain of one.
6. The send gate for a missing postal address told the recruiter to add it "in Ground rules",
   but the field is on Settings. It now says "Add your postal address to the email footer in
   Settings. Every email needs one." and is tested at the integration tier and in
   `journey.spec.ts`.

**The production build**

7. The production web bundle included the whole dev sign-in adapter (`/api/dev/token`, the demo
   accounts, the dev session key), because the adapter was chosen at runtime, and the API
   clients carried an `http://localhost:8030` fallback. Neither could be switched on in
   production, since the API refuses its dev issuer there, but both shipped development code. A
   build-time constant, `__DEV_AUTH__`, now lets the bundler drop the adapter, and the
   fallbacks are relative paths.
8. `vite.config.ts` read the repository's `.env`, so a production build on a developer machine
   picked up `VITE_AUTH_PROVIDER=dev`. `PARLEY_ENV_DIR` now points the build at another folder,
   and `image-check` builds from an empty one, as Render does.

**The test tooling and CI**

9. `scripts/e2e.sh` stopped without a message whenever `.env` lacked a name it read, under
   `set -e` and `pipefail`. It surfaced when the live run read `LIVE_TEST_INBOX`. A missing name
   now reads as empty.
10. The live journey depended on the time of day: it never turned quiet hours off, so an evening
    run held the approved intro until morning and the send step timed out. That was a test
    defect, so the spec changed: its first step sets quiet hours to 00:00 to 00:00, as the fake
    journey does.
11. The nightly flake job stayed green when Playwright stopped before any test ran, because the
    report had no results and `flake_report.py` counted that as nothing flaky. Run-level errors
    and reports with no results now fail the job.
12. `live.yml` set the API keys, the Google client secret, the Gmail refresh token and the Neon
    key on whole jobs, so the dependency installs, which run third-party code, could read them.
    Each secret is now set only on the steps that use it.

### Where the result differs from the plan

- **A signal Temporal can't take is dropped, not delivered later** (3.4). The API retries it three
  times and the request still commits; the workflow finds the change at its next re-read of
  Postgres, and hourly reconcile starts a workflow whose start was dropped. The test asserts what
  the code does. `testing.md` (Workflows) has the details, with the other notes on raised
  allowances and heartbeats.
- **`make dev` was run only as far as its refusal**, because Naib's dev servers held 8030 and
  8031. Its port check now uses `lsof`, since a connect to 127.0.0.1 missed Vite listening on
  `::1`. The full start and Ctrl-C haven't been run.
- **The flake check was run as two shards** so each fit the session's 10-minute limit. Together
  they are the full suite three times over.
- **CI's `startup_failure`** (3.1) came from a GitHub Actions incident, not the files or the
  account: the next push ran normally. That first run failed three jobs, each fixed: the
  OpenAPI enum order differed between Python 3.13 and 3.14 (equal `Literal`s written in two
  orders), the closing-note test's count could trail a send already past its gate, and the
  sourcing wait in the e2e helpers was too short for CI's runners.

### What's left for Naib

- Add the Actions secrets for `live.yml` (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `PDL_API_KEY`,
  `NEON_API_KEY`), and set `LIVE_E2E_NIGHTLY` to `true` if the live journey should run nightly.
- Put the `dev` branch's `NEON_AUTH_DATABASE_URL` in `.env`.
- When ready, create the Google OAuth client and pick the `LIVE_TEST_INBOX` address, with a
  `LIVE_GMAIL_REFRESH_TOKEN` for the sending mailbox.
- Give the Render services their secrets and resume them, then run the hosted check against
  them.
- PDL had 20 search credits left this month after the live runs, so the next `e2e-live` is the
  last the guard allows until the plan resets.
