# Testing

How Parley is tested: the tiers, how to run each and what each costs, the product flows and the
spec that proves each one, the workflow histories, how the live tier stays away from real
people, and how review rounds are run.

## The tiers

Each tier has one make target, and CI runs the free ones on every pull request and every push
to `main`, split into parallel jobs (CI, below). `make confirm`
runs tiers 0 to 6 in order, then that gate, and stops at the first failure; run it before
calling something done.

| Tier | Make target | CI | Cost | Local run, 2026-12-07 |
|---|---|---|---|---|
| 0. Doctor | `make doctor` | n/a | Free | A few seconds |
| 1. Static | `make check` (lint, types, schema, structure) | every push and every commit | Free | About 9 s |
| 2. Unit and integration | `make test` with coverage | every push | Free | 88 s for pytest, then Vitest |
| 3. Workflows | `make test-workflows`, including replay | every push, as the API's `workflows` tier | Free | 33 to 43 s |
| 4. Migrations | `make test-migrations` | every push | Free | 2 s |
| 5. Image | `make image-check` | every push | Free | A few minutes, mostly the image build |
| 6. End to end on fakes | `make e2e`, then `make coverage-web` | every push, in five `e2e` jobs | Free | 3.5 min |
| 7. Live | `make e2e-live`, `neon-check`, `smoke-llm`, `eval` | by hand, and nightly | Claude and Gemini tokens, up to 10 PDL credits a run | 2.4 min for the journey |
| 8. Hosted smoke | `make hosted-check URL=...` | by hand after a Render deploy; no workflow runs it | One throwaway sign-up and a drafted search, no outreach | Not yet run on Render |

The times are from one MacBook with the compose containers already up. CI runners are slower
and start cold, so expect more there.

## Running the tiers

### The local stack

```sh
make install   # dependencies, Chromium for the browser tests, and the pre-commit hook
make doctor    # checks the stack and says what to fix
make dev       # Postgres and Temporal, migrations, then the API, worker and web app
make confirm   # tiers 0 to 6 and the web coverage gate, stopping at the first failure
```

`make doctor` (`scripts/doctor.sh`) prints ok, warn or fail for each check, and each failure
comes with the command that fixes it. It checks Docker, uv, Node, the API's virtualenv, the web
app's `node_modules`, Playwright's Chromium, Postgres, Temporal with the `default` and `e2e`
namespaces, the dev database's migration head, and ports 8030 to 8036 (free, or held by our own
processes). It names the keys each tier needs without printing them. A fail blocks the free
tiers and makes it exit 1. A warn is something only an optional tier needs: a live key, the
Neon `dev` branch's `NEON_AUTH_DATABASE_URL` for signing in through Neon locally, a Google OAuth
client (without one, local runs use the fake Gmail), the live Gmail values, or the dev proxy
behind http://parley.localhost.

`make dev` (`scripts/dev.sh`) runs `make up` and the migrations, then the API, worker and web app
together with each line prefixed by the process it came from. Ctrl-C stops all three, and the
containers keep running until `make down`. It refuses to start when 8030 or 8031 is already
taken.

### Each tier

- **Static, `make check`**: ruff check (with `--ignore-noqa`) and format check over `api/`,
  the root `scripts/` and `web/scripts/ridge.py`; mypy strict with `warn_unreachable` on `app`,
  `tests`, `migrations` and the root scripts; type-aware ESLint with `--max-warnings 0`, then
  `scripts/check-e2e-mocks.mjs`, which fails a spec that makes up a successful API answer;
  `tsc`; shellcheck and actionlint; `make schema-check`, which fails when
  `web/src/lib/api/schema.d.ts` no longer matches the API; and `make structure`
  (`scripts/check_structure.py`), which fails on any loosened lint, type, pytest or coverage
  setting and any suppression comment in the source. `make format` and `make gen-api` fix the
  formatting and the schema. The pre-commit hook that `make install` sets up runs
  `make check`, so a commit goes through only when it passes.
- **Unit and integration, `make test`**: pytest against the compose Postgres, with FakeLLM and
  the fake providers, then Vitest. Both measure coverage (below). Each pytest run builds a
  database of its own from the migrations (`parley_run{pid}_test`) and drops it at the end, so
  two runs at once don't share tables. The migration tests are marked `migrations` and left
  out. Pytest runs with `--strict-markers`, `xfail_strict` and every warning raised as an error.
  Tests sign in with tokens from the development issuer, so none of them call Neon, and the
  provider and model keys are blanked in the test setup, so a local `.env` can't reach a live
  service. `integration/test_isolation.py` covers every route outside `/api/dev/`: each one
  that takes an id must answer 404 for another recruiter's ids, lists must leave their rows
  out, and a new route fails `test_every_route_is_checked` until it's listed there.
- **Workflows, `make test-workflows`**: `api/tests/workflows` on Temporal's time-skipping test
  server, which the first run downloads. `make test` runs these too; this target runs them on
  their own.
- **Migrations, `make test-migrations`**: needs Postgres. Each test makes and drops databases of
  its own.
- **Image, `make image-check`**: needs Docker, Postgres and Temporal (`make up`).
- **End to end, `make e2e`**: builds its own database and starts its own API, worker and web
  servers on 8033 to 8035, so stop anything else on those ports first. `make doctor` says if
  one is taken. `make e2e ARGS="e2e/shell.spec.ts"` runs one spec, and `make e2e-stack` starts
  only the API and worker for `npx playwright test --ui`. Server logs go to `.e2e/`.
  `E2E_COVERAGE=web make e2e` also records the web app's coverage in Chromium for
  `make coverage-web` (Coverage, below).
- **Live and hosted**: see those sections below. Both reach real services, so neither is part of
  `make confirm`.

## The e2e stack and the fakes

`make e2e` (`scripts/e2e.sh`) rebuilds a `parley_e2e_test` database from the migrations and
seeds the demo accounts. It starts the API on 8033 with the development issuer, the sign-in
stand-in, FakeLLM and the fake providers, and the worker in Temporal's `e2e` namespace on its own
`parley-e2e` task queue, so a dev worker never picks up its workflows. The worker is restarted
whenever it exits, and its process id is in `.e2e/worker.pid`, so a spec can kill it and watch
the restart (`e2e/restart/`). Those specs are their own Playwright project, `restart`, which
runs after the rest and is skipped when anything before it failed; run one alone with
`./scripts/e2e.sh --no-deps e2e/restart/worker.spec.ts`. Reconciling is on, as in production:
the worker reconciles as it starts and then every minute (the hourly pass shrinks with
`TIME_SCALE`, to no less than a minute). The demo seed marks each account it gives an open
search with a `demo.seeded` activity, and reconcile leaves those accounts out, so their made-up
history stays still while accounts built through real flows are recovered like anyone's. Playwright then serves the web app on 8034 with `VITE_AUTH_PROVIDER=dev`,
and a second copy on 8035 with the production sign-in screens. Those screens sign up, sign in,
reset a password and continue with Google through the API's real `/api/auth` routes against the
stand-in; `TRUSTED_ORIGINS` names the 8035 origin, because it isn't `APP_URL`'s. The provider
and model keys are blanked, so nothing reaches a live service. `E2E_COVERAGE=1` runs the API and
the worker under coverage.py and prints what the specs reached, and records the web app's
coverage in the browser as `E2E_COVERAGE=web` does (Coverage, below). Measure it with
`--project=chromium --project=neon`: the `restart` specs SIGKILL the worker, and a killed
process writes no coverage. On 2026-12-28 the specs reached 75.1% of the API's statements (71%
with branches).

`TIME_SCALE=14400` makes a sequence day last six seconds, so the default follow-ups go 18 and 42
seconds after the intro and the grace period before a send is four seconds. Times an activity
returns, such as the end of quiet hours or a follow-up's day, are on the real clock, so quiet
hours and the daily limit still hold as they would in production.

Specs can ask `POST /api/dev/accounts {stage}` for a fresh account at any demo stage, so specs
running in parallel never share rows.

### The demo accounts

`make seed` (and the e2e seed) creates seven accounts, one per stage a recruiter passes through
(`api/app/demo.py`):

- `new`: first sign-in, nothing set up;
- `drafting`: a search drafted, not started;
- `started`: a search live, nothing sourced yet;
- `active`: a few weeks in, with work waiting;
- `outreach`: Gmail connected and drafts waiting, with no quiet hours so sends never wait on the
  clock;
- `replies`: replies coming in, with an answer drafted to send, a person handed over by the
  hand-off rules, an opt-out, an answered reply, and two people still waiting on the intro;
- `wrapped`: between roles, nothing waiting.

Every account with an open search is seeded with this morning's brief, written from the facts
without a model, so Today looks the same whatever time the seed runs.

### The fakes

- **FakeLLM** (`LLM=fake`, `api/app/agents/fake.py`) plays the Planner, the Sourcer and the
  Writer for the cases the specs drive. It reads job descriptions with simple patterns and scores
  a profile by checking each rubric line against its words, years, seniority and location.
  `LLM=fake` makes every role fake, whatever the per-role overrides say. Four phrases in a
  message reach states that are otherwise hard to produce: "simulate an error", "simulate a long
  run" (over the run's token budget), "simulate the daily limit" and "simulate a slow reply".
- **People Data Labs** (`FAKE_PROVIDERS`, `api/app/providers/fake_people.py`) answers from a
  pool of invented people on `.example` domains. It's switched per account with
  `PUT /api/dev/people-search {mode}`: `off` (the default, as when `PDL_API_KEY` isn't set),
  `on`, `refused` (as if PDL revoked the key), `unreachable`, `empty` or `slow`. The demo seed
  turns it on for the accounts that search. It matches a search as the real query does
  (`pdl.md`, section 5a): a title needs each of its core words, so a spec that should find
  someone gives them a title that has them.
- **Gmail** (`api/app/providers/fake_outreach.py`) skips the consent screen: the start route
  points straight at the callback with the code `fake-gmail-ok`, and the mailbox is the
  recruiter's own address. A code containing `bad` is refused at the exchange, `noscope` lacks
  the send permission, `revoked` connects a grant that every send then refuses (with `on-send`,
  only sends fail), `unreachable` fails as if Gmail were down, `timeout` times out waiting for
  Gmail's answer (nothing reaches Sent, so the send fails for the recruiter to check), and
  `lost-answer` reaches Sent but loses the answer (the retry finds it and records it). With
  either of those two, `sent-lags` makes the look in Sent miss each message the first time,
  `lookup-fails` makes every look in Sent fail as if Gmail were down, and `lookup-fails-once`
  only the first. A recipient whose address contains `rejected` is refused outright. Each mailbox is a JSON file under the storage folder,
  so the API and the worker see the same one.
- **Findymail** finds `first.last@<company>.example`, except at a company whose name contains
  `Stealth` (nothing found) or `Unreachable` (as if Findymail were down).
- **MillionVerifier** calls an address containing `invalid` invalid, `catchall` risky and
  `unverifiable` a failure, and everything else verified.
- **Stripe** (`api/app/providers/fake_stripe.py`) is a real `StripeClient` whose HTTP client
  answers in process, so the SDK sends and parses what it would with Stripe. Its Checkout page
  (under `/api/dev/stripe/`) has "Pay with test card", which posts signed webhooks to the API
  and returns to Settings; its portal page cancels, undoes a cancel and switches plans, and its
  test helpers fail a renewal, pay it or end the period ([`billing.md`](billing.md)).

`FAKE_PROVIDERS=true` fakes all five; a comma-separated list such as
`gmail,findymail,millionverifier,stripe` fakes only those, which is how the live suite keeps
mail and payments fake.

`api/tests/fixtures/job-description.pdf` is a sample description for upload tests, and
`api/tests/fixtures/imports/` holds invented people in LinkedIn's layouts for the import tests.

### The development routes

Every route under `/api/dev/` answers 404 unless `AUTH_DEV_ISSUER=true`, which production
refuses (`api/app/routes/dev.py`). Besides minting tokens and listing the demo accounts:

- `POST /api/dev/accounts {stage, brief?}` creates a fresh account at a demo stage and returns a
  token for it.
- `GET /api/dev/gmail/sent` (with `FAKE_PROVIDERS`) lists what the fake Gmail took from the
  recruiter's mailbox, newest first, as Gmail got it, so a spec can count sends and follow the
  unsubscribe link.
- `POST /api/dev/gmail/inbox {kind, candidate_id?, body?, sync?}` (with
  `FAKE_PROVIDERS`) delivers a candidate's `reply` or `auto_reply`, a `bounce` or `complaint`
  about the last email sent to them, or an `unrelated` email. With `sync` (the default) it reads
  the mailbox straight away, so the reply is recorded before the call returns, and the
  candidate's workflow then reads and answers it.
- `GET /api/dev/gmail/expired-state` answers an expired Gmail consent `state`, so a spec can
  try a stale link without waiting ten minutes.
- `POST /api/dev/brief {allowance_spent?}` writes the recruiter's morning brief now, whatever
  the time. With `allowance_spent` the Today conversation's allowance is used up first, so the
  brief is written from the facts without the model.
- `POST /api/dev/day` sets the recruiter's daily schedule in Temporal and triggers it now, so
  the worker runs their whole `DayWorkflow`.
- `PUT /api/dev/people-search {mode}` sets the fake People Data Labs mode above.
- `PUT /api/dev/trial {ends_in_days}` moves the recruiter's trial end; at zero or less the trial
  ends straight away and everything pauses for billing, as the worker's hourly pass would do.
- `PUT /api/dev/temporal {reachable, slow}` makes every start and signal the API sends to the
  recruiter's workflows fail as if Temporal couldn't be reached, until it's set back, and then
  answers what it refused. The API logs and drops them, as it does in a real outage, and the
  worker's reconcile is what starts a workflow whose start was lost
  (`e2e/restart/worker.spec.ts`). With `slow` each one hangs for 30 seconds first, as an RPC
  to an overloaded Temporal does: the request answers after the API's two-second deadline and
  the send hangs on in the background (`e2e/temporal.spec.ts`). The worker itself is untouched.

## CI

`.github/workflows/ci.yml` runs the free tiers on every pull request and every push to `main`
(a pull request's branch runs once, as the pull request). Each job ends in a make target, so a
red job reproduces locally with the command in its last step, and Postgres and Temporal come
from `docker-compose.yml` as they do locally. `live.yml` runs tier 7 by hand and nightly, and
`flake.yml` hunts for flaky tests nightly. `make check` runs actionlint over all three files, so
CI and the pre-commit hook both check them.

- **`ci.yml`.** The jobs, by the name GitHub shows:
  - `Setup` installs the API's and the web app's locked dependencies and Playwright's Chromium,
    and caches the installed trees (`api/.venv` with its Python, `web/node_modules`, the
    browsers), keyed by the lockfiles (`.github/actions/setup`). On a hit it only looks the keys
    up. Every other job needs it and restores from those caches.
  - `Lint` runs `make lint structure` and `Typecheck` runs `make typecheck schema-check`, in
    parallel: together they're `make check`. `Lint` installs shellcheck v0.10.0 from its
    release, checked against a SHA-256, the same version `make lint-shell` falls back to in
    Docker.
  - `Migrations` runs `make test-migrations`.
  - `API (unit)`, `API (integration)`, `API (agents)` and `API (workflows)` each run
    `make test-api-tier TIER=...`: one directory under `api/tests` under coverage, with no floor.
    `API coverage` combines the four data files with `make coverage-api` and holds the 86% floor
    on the whole, as `make test-api` does locally. `scripts/check_structure.py` refuses a test
    directory missing from the Makefile's `API_TIERS` or from the job's matrix, so no test falls
    out of CI. The `workflows` tier caches Temporal's time-skipping test server.
  - `Web` runs Vitest with coverage (`make test-web`).
  - `E2E (1/4)` to `E2E (4/4)` run the `chromium` and `neon` projects with Playwright's
    `--shard`, and `E2E (restart)` runs the restart specs with `--no-deps`. Each starts its own
    stack with `make e2e`, so the restart specs, which kill the worker, have one to themselves
    rather than waiting for the other projects as they do locally. The shards record the web
    app's coverage (`E2E_COVERAGE=web`) and write a blob report.
  - `Web coverage` puts Vitest's coverage and every shard's browser coverage together and runs
    `make coverage-web`, so the web floors hold on the whole suite.
  - `E2E report` merges the shards' blob reports into one HTML report with the traces of any
    failed spec, uploaded as `playwright-report`. A failed shard also uploads its server logs
    and test results as `e2e-logs-<shard>`.
  - `Image` runs `make image-check`.
  - `Lint Complete` (`Lint`, `Typecheck`), `Tests Complete` (`Migrations`, the API tiers,
    `API coverage`, `Web`, the e2e shards, `Web coverage`) and `Docker Complete` (`Image`) pass
    only when every job they cover passed; a failed, cancelled or skipped job fails them. These
    three are the required checks on `main`, so jobs can be added or split without changing
    the branch protection.

  A newer push to the same pull request (or to `main`) cancels the run it replaces. No job
  reaches a live service.
- **`live.yml`** is tier 7: the live journey, `smoke-llm`, `eval` and `neon-check`, started by
  hand (all of them or one) or nightly. It reads `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`,
  `PDL_API_KEY` and `NEON_API_KEY` from the repository's Actions secrets. A job whose secrets
  are missing is skipped with a notice when the run was started by hand, and fails on the
  nightly schedule so a lost secret is seen. Gmail, Findymail and MillionVerifier stay fake. The
  live journey spends up to 10 PDL credits a run, so the nightly run includes it only when the
  repository variable `LIVE_E2E_NIGHTLY` is `true`. Each secret is set only on the steps that use
  it, so the dependency installs, which run third-party code, can't read them.
- **`flake.yml`** runs nightly (Flakiness, below).

## Coverage

Both sides measure branch coverage and fail below a floor, so the suite can't quietly lose
ground. Raise a floor when the total has moved up for good; don't lower one to get a change
through. `scripts/check_structure.py` refuses a floor below the ones here.

| Side | When the gate went in | At the last full gate | Floor | Where it's set |
|---|---|---|---|---|
| API (pytest-cov, branch) | 87.7% of statements and branches, 727 tests | 90.7%, 1,162 tests | 86% | `api/pyproject.toml`, `[tool.coverage.report]` |
| Web (Vitest and the e2e specs in Chromium, v8) | statements 86.6%, branches 81.9%, functions 81.4%, lines 90.3%, 475 tests | statements 93.1%, branches 91.7%, functions 88.4%, lines 96.1%: 429 Vitest tests and 268 e2e tests that opened a page (Vitest alone 83.4%, 79.0%, 76.7%, 86.6%) | 85, 80, 80, 89 | `web/scripts/coverage.mjs`, `FLOORS` |

Since that gate the component tests that repeated a spec's path were cut again, to 401 Vitest
tests, which leaves Vitest alone at 76.5%, 71.3%, 67.1% and 79.4%. The floors hold the merged
totals, so that's expected.

The API's floor holds in `make test`. The web's floors count what the e2e specs run in the
browser as well as Vitest, because a screen a recruiter goes through end to end shouldn't also
need a component test that repeats the same path to keep the total up. `make test-web` reports
Vitest's coverage without a gate and writes `web/coverage/coverage-final.json`;
`E2E_COVERAGE=web make e2e` has each spec record Chromium's coverage of the app's modules under
`/src` in `.e2e/cov/web/` (the fixture in `web/e2e/helpers.ts`, which every spec takes `test`
from); and `make coverage-web` (`web/scripts/coverage.mjs`) adds the two together and fails
below the floors. `make confirm` runs all three in that order, and CI runs them as the `web`, `e2e` and
`web-coverage` jobs.

The browser's counts are taken from Chromium's precise coverage as each navigation starts and
when a test ends, summed per module across tests, and mapped through Vite's inline source maps with
the converter Vitest's v8 provider uses, so a statement means the same on both sides. Vitest's
map lists every file under `src/` and decides what counts: a browser hit adds to a statement,
function or branch that starts where one of Vitest's does, and anything only the browser sees
(Vite's import rewriting, for one) is left out, so the browser can't add to the totals. Only the
`chromium` and `neon` projects record: the `restart` specs kill the worker mid-test. Three
things go uncounted, which can only lower the totals: a page a test closes itself, a new tab from
`browser.newPage()`, and a document replaced before its counts are taken (a reload the page
starts itself, as the offline page's Reload does).

To reproduce it locally:

```sh
make test-web                                                # Vitest, unit-only report
E2E_COVERAGE=web make e2e ARGS="--project=chromium --project=neon"
make coverage-web                                            # the merged totals and the gate
```

On 2026-12-29, on one heavily loaded MacBook, the merged totals were statements 91.8%, branches
89.3%, functions 87.3% and lines 95.1%, from Vitest's 411 tests and the 232 tests of the
`chromium` and `neon` projects (210 of them opened a page). 31 of those e2e tests timed out on
that run, with the machine's load average above 60, so a clean run counts more. Recording costs
time: `people.spec.ts` and `links.spec.ts` took 1.6 minutes with it and 42 seconds without, both
passing, on the same machine an hour later. Vitest alone
stood at 82.6%, 79.1%, 75.8% and 85.8%, after 24 component tests that repeated an e2e spec's
path were deleted; before that it was 85.8%, 81.5%, 80.3% and 89.1% with 435 tests. Merging
costs about 15 seconds.

The API measures everything under `app/` except three entry points the unit tier can't reach:
`app/smoke_llm.py` (live only, `make smoke-llm`), and `app/worker.py` and `app/openapi_export.py`,
which `make image-check` and `make gen-api` run. SQLAlchemy runs queries in greenlets, so
coverage is told to follow them. The web measures every file under `src/`, loaded by a test or
not, so a module no test imports counts as 0% rather than dropping out of the total.

### Least covered

The ten least covered modules on each side at the measurement above, by statements.

API:

| Module | Cover | Note |
|---|---|---|
| `app/agents/profiles.py` | 52% | the model reading a pasted profile when the parser can't |
| `app/e2e.py` | 60% | prepares the e2e database; run by `make e2e` |
| `app/temporal.py` | 64% | the Temporal client and the signal path (Workflows, below) |
| `app/routes/dev.py` | 65% | development-only routes, refused in production |
| `app/agents/tools/planner.py` | 70% | the largest uncovered block by count |
| `app/cards/reply.py` | 73% | the reply card's actions |
| `app/agents/tools/sourcer.py` | 75% | up from 58%; the import and profile-reading paths remain |
| `app/cards/needs.py` | 75% | Needs you |
| `app/workflows/mailbox.py` | 78% | the mailbox workflow's error paths |
| `app/evals.py` | 79% | the eval runner, run by hand |

Web, Vitest and the e2e specs together, at the last full gate (268 e2e tests):

| File | Statements | Note |
|---|---|---|
| `src/screens/Offline.tsx` | 40% | the offline page; its specs end with its Reload, which drops the page's counts |
| `src/screens/marketing/ControlArt.tsx` | 64% | public site |
| `src/lib/storage.ts` | 67% | the fallback when the browser withholds localStorage (measured before `lib/prefs.ts` moved into it) |
| `src/screens/marketing/autoStep.ts` | 74% | the product demo's steps |
| `src/cards/PersonCard.tsx` | 74% | the person card's less common actions |
| `src/ui/Link.tsx` and `src/ui/Sheet.tsx` | 75% | modifier clicks and the sheet's close paths |
| `src/cards/ResumeCard.tsx` | 78% | picking up people an exclusion stopped |
| `src/cards/ReplyCard.tsx` | 79% | the reply card's keyboard and failure paths |
| `src/cards/FileCard.tsx` | 81% | a file card's failure states |

Most of the functions still uncovered (107 of 192 at that gate) are the `() => undefined` a card
passes to `.catch` after an action whose own handler already shows the error. They run only when
that promise fails, so a click the specs make still leaves them at 0.

### Where coverage matters most

New tests start with code that sends mail, spends credits or touches another recruiter's data.
These suites cover it:

- `api/tests/integration/test_sending.py`: every way Gmail can refuse a send (daily and rate
  limits, an outage, a revoked grant, no answer, a rejected message), a grant that can't be
  unsealed, a retry that can't look in Sent, a lost answer looked for twice and failed for the
  recruiter (or found on the second look), a retry after Gmail was reconnected as another
  address, a retry the recruiter paused or the person opted out of while it was in flight, final
  notes that never wait on credits, production refusing to send unverified, and an answer that names
  another recruiter's reply never threading under it. `app/sending.py` went from 76% to 97%.
- `api/tests/agents/test_sourcer.py`: what People Data Labs searches and enrichments charge, how
  the allowance caps a search after the outreach reserve, that failures and empty lookups charge
  nothing, and that a run can't enrich another recruiter's candidate or one in another search.
- `api/tests/agents/test_writer_tools.py`: finding and verifying addresses (and what they
  charge), rewrites refused for another candidate's draft or a sent one, and answers refused for
  another recruiter's reply or someone who declined. `writer.py` went from 68% to 85%.
- `web/src/cards/proposal.test.ts`: the lines a recruiter reads before accepting a credit raise or
  an autonomy change.

## Workflows

`make test-workflows` runs `api/tests/workflows` on Temporal's time-skipping test server with
the real activities, against Postgres, FakeLLM and the fake providers: 208 tests on
2027-01-01 (91 workflow tests, 29 resilience tests and 88 replay checks).

- **The workflows** (`test_search.py`, `test_candidate.py`, `test_day.py`, `test_mailbox.py`):
  the journeys, timers and signals of each.
- **Replay** (`test_replay.py`): 22 histories in `histories/`, recorded from those journeys and
  from the continue-as-new tests, and 21 in `histories/kept/`, recorded from earlier code, are
  replayed against the current code. `make record-histories` rewrites only the first folder. A second check fails
  when a recorded input has a field the input model no longer has. Refreshing them, and when a
  change needs `workflow.patched`, are covered below.
- **Resilience** (`test_resilience.py`): a worker stopped mid-round and a new one started; a
  round and a draft retried after a partial write; a send, a round and a mailbox sync that
  exhaust their retries and are tried again after `AFTER_FAILURE`; a check-in whose draft
  failed; one failing job in the daily run; a pause, an approval and Find more arriving while an
  activity runs; pausing across a follow-up's timer and pausing the whole account; Temporal
  unreachable when the API signals; a candidate, a search and a Gmail connection deleted under a
  running workflow, and a deleted account; state carried across continue-as-new by the
  candidate, search and mailbox workflows.

What the tests hold the code to:

- **A signal Temporal can't take is dropped, not delivered later.** `TemporalClient.send` tries
  three times on UNAVAILABLE, DEADLINE_EXCEEDED or RESOURCE_EXHAUSTED, then `signals.deliver`
  logs the failure and the request still commits. In the API a request waits at most two
  seconds in total for its sends (`temporal.Bounded`); the rest carry on in the background,
  retries included, each workflow's signals in the order they were queued, and a send still
  going after a minute is logged and dropped. A waiting workflow finds a dropped change at its
  next re-read of Postgres (`RECHECK`, six hours), and reconcile, hourly in the worker, starts a
  workflow whose start was dropped and wakes a search whose Find more was dropped (the request
  is stored with the search, so the round still runs, once). A dropped `send_now` or
  `rules_changed` loses its meaning: the send goes at its usual time.
- **A raised credit allowance isn't a workflow signal.** `searches.set_rules` restarts approved
  people's sequences and signals `rules_changed` to the search.
- **Activities have no heartbeats.** A worker that dies is noticed when the activity's
  start-to-close timeout passes (30 seconds, 5 minutes, or 15 minutes for a sourcing round). A
  round that outlives its timeout could still overlap its retry. The tests stop the worker
  cleanly, which fails the activity at once.
- **A round's credits are on the ledger from the step that spent them.** A step that spends and
  then dies before it commits leaves its credits off the ledger, and the retry searches again.

### Workflow histories and `workflow.patched`

A search, a sequence or a mailbox watch runs for weeks, and whichever worker picks one up
rebuilds it by replaying its history. If the workflow code now makes different calls from the
ones in that history (another activity, a timer moved, a signal handled differently), the run
can't continue. The replay test is there so that break fails in `make test-workflows` rather
than in production.

When replay fails, the change would break runs already in flight. If that's intended, keep the
old behaviour for them with `workflow.patched`:

```python
if workflow.patched("check-in-before-follow-up"):
    ...  # the new code
else:
    ...  # what the recorded histories did
```

With the patch in, the recorded histories replay again, down the old branch. Changes that don't
alter the sequence of commands, such as a different activity body, new wording or a new
optional input field with a default, don't need a patch, and replay passes on its own.

`make record-histories` deletes the histories in `histories/`, re-runs the workflow tests with
`RECORD_HISTORIES=1` so each test that calls `await flow.keep("name", workflow_id)` saves its
workflow's history, then runs the replay test over the new set. Refresh them:

- after a change that needed `workflow.patched`, once the runs started before it have finished
  in production, or sooner if the old history is first moved into `histories/kept/`, which
  re-recording leaves alone, so the old branch stays tested;
- when a new test adds a journey worth keeping with `flow.keep`.

Don't re-record to make a failing replay pass without the patch. The test would go green while
the deployed workflows still fail. The replay test also checks that each recorded input still
has every field the code reads, because a field renamed in `app/workflows/shared.py` parses
without an error and silently drops the state it carried across continue-as-new.

### Flakiness

`.github/workflows/flake.yml` runs nightly: the e2e suite with `--repeat-each=3 --retries=0`,
and the workflow tests three times. `scripts/flake_report.py` reads Playwright's JSON report and
the three JUnit files, lists any test that failed in one run and passed in another (or failed
every time) in the job summary, and fails the job. It also fails when Playwright stopped before
running a test, such as a web server that didn't start or a spec that didn't load. Playwright
never retries, in CI or locally, so a test that passes only on a second try fails the run.

Two rules in the workflow tests keep Temporal's time-skipping server steady. When a signal and
a time skip overlap, the server can log "invalid history builder state" and the skip times out,
so `Flow.skip` (`api/tests/workflows/conftest.py`) first settles every workflow the test started
or signalled, waiting until each has handled what it was sent (the client notes each one). And
a worker's shutdown can wait forever on a poll the test server never answers, so the fixture's
teardown stops the test server when the worker hasn't stopped within 30 s.
`faulthandler_timeout` in `api/pyproject.toml` prints every thread's stack for a test still
running after five minutes, so a hang in CI says where.

## Migrations

`make test-migrations` runs `api/tests/migrations/`, marked `migrations` and left out of
`make test`. Each test makes databases of its own on the compose Postgres and drops them after.

- **The models match the migrations.** `alembic check` on a database migrated to head fails when
  `app/tables.py` and the migrations disagree.
- **Round trip.** From head, each revision is downgraded and upgraded again and its schema
  compared with what it was (columns, keys, constraints, indexes), then everything is downgraded
  to base, which must leave no tables, and upgraded to head again.
- **Upgrades over data.** For each revision before head, a database is migrated to that revision
  and filled with the demo accounts (`app/demo.py`, every stage a recruiter passes through),
  copied from a database seeded at head with each table taking the columns it had then. Rows
  only the older schema could hold are added by `AT_REVISION` in the test: before 0002, People
  Data Labs and Apollo connections, which 0002 removes. Then it's upgraded to head and checked:
  `alembic check` passes, every row is still there less what the migration meant to remove, and
  the app's models can read all of it.

When a migration needs rows the head schema can't express, or adds a column the copy can't fill,
add an entry to `AT_REVISION` under the revision before it.

## The production image

`make image-check` (`scripts/image_check.sh`) needs Docker and `make up`. It builds
`api/Dockerfile` and checks:

1. The API and the worker, started with `ENVIRONMENT=production` and nothing else, exit with
   refuse_unsafe's message.
2. With production-shaped placeholders against a throwaway database: `alembic upgrade head`
   (Render's pre-deploy command) reaches head, the API answers `/api/health` with 200 and runs as
   the `parley` user, and the worker passes the startup checks and gets as far as connecting to
   Temporal. Its placeholder API key turns on TLS, which the local dev server doesn't speak, so
   the connection is where it stops.
3. The worker against the local Temporal dev server, on a task queue of its own in the `e2e`
   namespace, starts and stops cleanly on SIGTERM.
4. `web/` built as Render builds it, from an empty env folder with Render's `VITE_*` values,
   holds no dev issuer (the dev adapter, `/api/dev/` routes, the demo accounts) and no localhost
   URL, and `render.yaml`'s Content-Security-Policy allows every inline script in its
   `index.html` and every font in its CSS (`scripts/csp_check.py`).

Every value is a placeholder, so nothing reaches a real service.

## Product flows

Every flow a recruiter goes through, the spec that proves it through the page, and the tests
below it. A flow counts as covered at tier 6 only when a spec drives it in the browser and checks
what the recruiter sees; a spec that only calls the API doesn't count. Specs are in `web/e2e/`,
pytest files in `api/tests/`.

Most specs start from a seeded state (`newAccount`, `readyRecruiter`, `sourced` and
`contactedCandidate` in `helpers.ts`), so each step is proven on its own. `journey.spec.ts`
joins them: one new recruiter from Gmail and quiet hours, through a pasted description, the plan,
Start, the proposed people, the footer gate and the intro, to a hand-off. The only steps it takes
through the API are the ones a recruiter can't: switching the fake People Data Labs on, and the
person's reply arriving.

The `neon` project (`e2e/neon/`) runs the production sign-in screens against the API's stand-in
for Neon Auth (every code is 000000), not Neon itself. Real Neon Auth is checked by
`make neon-check` on `dev` and by the hosted check on `main`.

### Accounts and sign-in

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| Sign-up and verify | `neon/signin.spec.ts` "a new recruiter signs up with a password and the emailed code, and lands on Today", "signing up with an address that has an account goes to sign in, with the address kept"; `auth.spec.ts` "a new address signs up and lands on Today" | `integration/test_sign_in.py` test_sign_up_verify_and_use_the_session | 6 (stand-in), 7 (`neon-check`), 8 |
| Password sign-in, a wrong password | `neon/signin.spec.ts` "a recruiter signs in with their password and returns to the page they asked for", "a wrong password and an unknown address get the same answer, and the right password still works" | `test_sign_in.py` test_sign_in_with_a_password, test_a_wrong_password_and_an_unknown_address_answer_alike; the per-IP and per-address limits are integration only | 6 |
| Code sign-in | `neon/signin.spec.ts` "a recruiter signs in with an emailed code instead, after a wrong one" and the two tests after it | `test_sign_in.py` test_sign_in_with_a_code | 6 |
| Password reset | `neon/signin.spec.ts` "Forgot password sets a new one with a code and signs in, and the old password stops working" | `test_sign_in.py` test_a_reset_signs_in_and_ends_the_other_sessions (a second browser signed out is integration only) | 6 |
| Google | `neon/signin.spec.ts` "Continue with Google leaves the page and comes back signed in to the page asked for", "cancelling Google comes back to sign in and says so" | `test_sign_in.py` Google tests; real Google is never exercised | 6 |
| A new account's time zone | `neon/signin.spec.ts` "a new account starts in the browser's time zone, and signing in from another zone keeps it", "an account Continue with Google creates starts in the browser's time zone" | `test_sign_in.py` test_a_new_account_takes_the_browsers_time_zone_and_keeps_it (an unknown zone falls back), test_google_brings_the_browsers_time_zone_through_the_redirects; `lib/auth/neon.test.ts` (a zone Ground rules doesn't offer isn't sent) | 6 |
| A stranger's sign-up name after the owner's reset | No screen shows Neon's copy of the name, so this is API only | `test_sign_in.py` test_a_strangers_sign_up_name_doesnt_survive_the_owners_password_reset (stand-in), test_neon_renames_a_strangers_sign_up_after_the_owners_reset (Better Auth's `update-user` on the Neon fake) | 2 |
| Sign-out and sessions | `neon/signin.spec.ts` "signing out ends the session, so a reload stays signed out"; `auth.spec.ts` "a session survives a reload, and signing out ends it"; `settings.spec.ts` "signing out from Settings returns to sign in"; `session.spec.ts` | `test_sign_in.py` | 6 |
| The trial, choosing a plan and the renewal date | `billing.spec.ts` "a new account sees its trial in Settings, and choosing monthly keeps the rest of it", "a recruiter pays monthly near the trial's end, sees the renewal date, then cancels in the portal" (the trial note in the shell, the fake Checkout, "Monthly, renews", then "Cancels" and the plan ending) | `integration/test_billing.py` (Checkout keeps or skips the trial, the customer is reused, a second Checkout is refused); `unit/test_fake_stripe.py`; `lib/api/billing.test.ts` | 6 (fake Stripe) |
| A trial that ended pauses everything, and a plan lifts it | `billing.spec.ts` "a trial that ended pauses the searches and says so, and choosing a plan lifts it" | `test_billing.py` test_a_trial_that_ran_out_pauses_everything_and_choosing_a_plan_lifts_it, test_a_pause_of_your_own_stays_after_choosing_a_plan, test_reading_the_account_records_a_trial_that_ran_out | 6 |
| Stripe's webhooks: signatures, redelivery, order, a failed payment | A failed renewal's note is `lib/api/billing.test.ts`; no spec drives the portal's "Renewal payment fails" yet | `test_billing.py` test_a_webhook_with_a_bad_or_stale_signature_is_refused, test_the_same_event_twice_is_handled_once, test_events_out_of_order_leave_the_account_as_stripe_has_it, test_a_subscription_that_ended_before_its_events_arrived_grants_no_plan, test_a_failed_renewal_shows_a_note_and_keeps_the_plan_until_it_is_paid | 2 |
| Delete account | `neon/signin.spec.ts` "deleting the account from Settings signs out, and the password no longer signs in"; `hosted/smoke.spec.ts` | `integration/test_me.py` test_deleting_the_account_removes_everything_and_stops_its_workflows; `test_billing.py` test_deleting_the_account_cancels_the_subscription_first; `workflows/test_resilience.py` (a deleted account) | 6, 8 |

### First run

Today greets a new recruiter with a setup checklist under the composer: Connect Gmail, Add a
postal address and Start a search. Each step links to where it's done (Settings' Email and Email
footer sections, New search, or the plan of a drafted search), ticks off once it's done, and the
checklist goes once all three are. Quiet hours and the daily limit are on Ground rules.

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| The setup checklist on Today | `today.spec.ts` "a new account's Today lists what's left to set up, ticks each step off, and goes once they're all done" | | 6 |
| Postal address in the footer, and the send gate without one | `journey.spec.ts` "a new recruiter goes from a pasted description to a sent intro and a hand-off" (the intro can't be approved and says to add the address in Settings; adding it there lets it go, with the address in the email); `settings.spec.ts` "the footer and the summary time save, and Ground rules' fields are left as they were" | `integration/test_outreach.py` test_an_email_waits_for_a_postal_address_in_the_footer | 6 |
| Gmail: connect, disconnect, reconnect | `gmail.spec.ts` (18 tests, including "a new recruiter connects Gmail and comes back to Settings with it connected"); `rules.spec.ts` "Gmail that stops working shows in Needs you with Reconnect, which connects it again"; `journey.spec.ts` | `integration/test_gmail.py`; `workflows/test_mailbox.py` | 6 (fake Gmail) |

### A search, from the brief to sending

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| Plan from a pasted or attached description, edited in chat and on the card | `plan.spec.ts` (14 tests); `conversation.spec.ts` "Find more people like someone adds their title to the criteria and runs another round" | agents and chat tests | 6 |
| Start, sourcing and scoring, under Approve intros | `journey.spec.ts` (Start on the plan card, then the round's update in the thread lists each proposed person with their fit and the reason) | `workflows/test_search.py` test_starting_a_search_sources_a_round_and_proposes | 6 |
| Review: approve, skip, approve a batch, the keyboard | `needs.spec.ts` "a sourcing round asks about people; one is approved, one skipped, and the rest approved together", "Needs you works from the keyboard: J and K move, A approves, S skips, O and Enter open the person; a skip is moved back from the sheet"; `responsive.spec.ts` | `integration/test_needs.py`, `test_decisions_api.py` | 6 |
| Drafting, editing, approving, the grace period, sending, discarding | `outreach.spec.ts` "an intro is edited, approved, cancelled in its grace period, approved again and sent; the follow-up goes on schedule", "a discarded intro sends nothing and skips the person"; `needs.spec.ts` "E edits the message in focus in Needs you, and Ctrl+Enter saves it"; `conversation.spec.ts` "Make the intro shorter rewrites the waiting draft, which still waits for approval" | `integration/test_outreach.py`, `test_sending.py`; `workflows/test_candidate.py` | 6 |
| The Guard holding a draft | `conversation.spec.ts` "a guidance line from chat is kept, and the Guard holds an Autopilot intro that breaks it" | `workflows/test_candidate.py` test_the_guard_holds_a_message_that_breaks_the_guidance, test_an_answer_sent_alone_is_checked_by_the_guard (an answer held is workflow only) | 6 |
| Follow-ups on their timers, and Send now | `outreach.spec.ts` first test, "Send now brings a follow-up days away forward and sends it straight away" | `workflows/test_candidate.py` test_send_now_skips_the_wait_for_the_follow_up; `test_outreach.py` test_a_follow_up_waits_for_its_day | 6 |
| Leave out: excluded companies and email domains | `exclusions.spec.ts` "companies and email domains left out in Ground rules are never proposed, and a drafted intro to one can't be sent" | `agents/test_sourcer.py` test_a_search_leaves_out_the_companies_and_domains_in_ground_rules; `test_outreach.py` test_checks_that_wait_and_checks_that_cancel | 6 |
| Credits running out | `sourcing.spec.ts` "a search out of provider credits stops and suggests raising them; Accept raises them"; `imports.spec.ts` "pasted profile URLs without a people search come in by name, to be filled in later" | `agents/test_sourcer.py` | 6 |

### Replies

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| Interested, and the hand-over (take over, mark handled) | `replies.spec.ts` "interest becomes a hand-off: Needs you, an update in the thread, an email to the recruiter, then Mark handled"; `handover.spec.ts` "Take over on the person sheet hands them to the recruiter and stops Parley", "Take over on a reply card hands the conversation over and sends no answer"; `journey.spec.ts` | `workflows/test_candidate.py` test_interest_is_handed_off_posted_and_emailed; `integration/test_replies.py` test_taking_over_and_marking_a_hand_off_handled | 6 |
| Not interested | `replies.spec.ts` "a decline ends the sequence with nothing more sent, and the person sheet says Declined" | `workflows/test_candidate.py` test_a_decline_ends_the_sequence; `test_replies.py` test_reading_acts_on_the_intent | 6 |
| Out of office | `replies.spec.ts` "an out-of-office answer isn't a reply: the stage stays, nothing waits on the recruiter, and the follow-up still goes" | `unit/test_mail.py` test_an_out_of_office_answer_is_automatic | 6 |
| Questions, not now, check-ins | `replies.spec.ts` "a question the brief answers, found by the mailbox poll, is answered alone once, and the follow-up never goes", "any other question waits as a reply decision; Send answer sends it", "not now is answered alone and a check-in is scheduled while a step is left" (Send now sends the check-in), "not now after the last step is answered alone and nothing is promised later" | `workflows/test_candidate.py` test_not_now_is_answered_alone_and_checked_in_on_later, test_send_now_on_a_check_in_sends_it_at_once, test_a_late_reply_starts_the_finished_workflow_again (the check-in going out on its own timer is workflow only) | 6 |
| Editing a drafted answer before it goes | `autonomy.spec.ts` (the answer is edited on its reply card, and the edited text is what's sent) | `integration/test_replies.py` | 6 |
| Follow-ups stop on a reply | `replies.spec.ts` "a question the brief answers, found by the mailbox poll, is answered alone once, and the follow-up never goes" (it watches well past the follow-up's day); `bounces.spec.ts` for a bounce or a complaint | `workflows/test_candidate.py` test_a_reply_stops_the_follow_ups_and_an_opt_out_ends_it; `test_replies.py` test_a_reply_stops_the_follow_ups | 6 |
| Unsubscribe: an opt-out reply, the link and the public page | `replies.spec.ts` "an opt-out puts the person on the never-contact list, confirms it once, and nothing more goes to them"; `unsubscribe.spec.ts` (all four) | `unit/test_checks.py` test_unsubscribe_tokens_are_signed | 6 |
| A bounce or a spam complaint (a bounce ends them as Bounced, a complaint as Declined, each under its own People tab) | `bounces.spec.ts` "a bounce puts the person on Never contact as Bounced, and the follow-up never goes", "a complaint puts the person on Never contact as Marked as spam, and the follow-up never goes" | `workflows/test_mailbox.py` test_a_bounce_stops_contact; `test_replies.py` test_the_mailbox_records_a_reply_once_and_a_bounce; `unit/test_mail.py` | 6 |
| LinkedIn steps and replies | `handover.spec.ts` "a LinkedIn step waits for the recruiter: Copy and open puts the note on the clipboard and opens the profile, I sent it records it, and a LinkedIn reply is answered and marked sent there" | `workflows/test_candidate.py` test_a_linkedin_step_always_waits_for_the_recruiter; `test_replies.py` test_a_linkedin_reply_is_pasted_in | 6 |
| LinkedIn InMail steps | `handover.spec.ts` "an InMail chosen for a step on the plan card is drafted with a subject, refused past LinkedIn's limit, copied a part at a time from the person sheet and marked sent onto the timeline"; `rules.spec.ts` chooses one in Ground rules | `test_outreach.py` test_an_inmail_step_is_drafted_with_a_subject_and_edited_within_linkedin_limits; `unit/test_checks.py` test_check_text_holds_an_inmail_to_linkedin_limits | 6 |

### Every day

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| Today: the morning brief, the digest and fit-line suggestions | `today.spec.ts` (eight tests); `shell.spec.ts` "Today greets a new recruiter with nothing waiting", "Today and the sidebar show an active recruiter's searches and what needs them" | `workflows/test_day.py`; `integration/test_today.py`; the schedule is a unit test | 6 (the day run is started through `/api/dev/day`) |
| Limits: quiet hours, the daily limit | `limits.spec.ts` (six tests) | `workflows/test_candidate.py`; `test_settings.py` | 6 |
| Pause and resume (a person, a search, everything), and closing a search (Activity says why it closed; the closing note goes only to people who replied) | `pause.spec.ts` (twelve tests, "accepting the closing note sends it once to each person who replied, leaving out a person you paused and people who never wrote back" among them); `temporal.spec.ts` (Disconnect, Pause and a plan edit while Temporal is slow); `chat.spec.ts` "from Today, pausing the design search pauses it and says so in its own thread" | `workflows/test_candidate.py`, `test_search.py`, `test_resilience.py` | 6 |
| Imports: CSV, PDF, pasted profiles and URLs | `imports.spec.ts` (21 tests) | `unit/test_imports.py`, `test_extract.py`; `integration/test_files.py` | 6 |
| People, the person sheet, Activity | `people.spec.ts` (eight tests); `rules.spec.ts` "recent decisions list what the recruiter approved and skipped" | `integration/test_people.py`, `test_decisions_api.py` | 6 |
| Chat with the agent | `chat.spec.ts`, `conversation.spec.ts`; `responsive.spec.ts` "Today on a phone: the question fits, and the composer sends" | `integration/test_chat*.py`, `test_turns.py`; `api/tests/agents` | 6 |
| Send now from chat | `chat.spec.ts` "asking chat to send the follow-up now sends it, as Send now on the sheet does", "asking chat to send now at the daily limit says when it goes and sends nothing" | `unit/test_registry.py` | 6 |
| Contacted and Handed off mean the same on Today, People and a search's pipeline | `handover.spec.ts` "a waiting hand-off counts as Handed off on Today, People and the search, and someone who replied still counts as Contacted"; `people.spec.ts` and `search.spec.ts` for the Contacted tab and strip | `integration/test_people.py` test_contacted_counts_everyone_emailed_and_handed_off_counts_a_waiting_hand_off | 6 |

### Settings and rules

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| Settings and the theme | `settings.spec.ts` (15 tests) | `integration/test_settings.py` | 6 |
| Ground rules edits | `rules.spec.ts` "Ground rules edits save: autonomy, target, answers and hand-off" | `test_settings.py` | 6 |
| Approve intros | `outreach.spec.ts`, `needs.spec.ts`, `journey.spec.ts` | `test_outreach.py` test_the_gate_by_autonomy | 6 |
| Review everything | `autonomy.spec.ts` "under Review everything the intro, the follow-up and the answer to a reply each wait for the recruiter; an edited answer is what goes" | `workflows/test_candidate.py` test_review_everything_asks_before_each_step, test_an_opt_out_isnt_confirmed_when_you_review_everything | 6 |
| Autopilot | `autopilot.spec.ts` "Autopilot sources, approves and writes on its own, and asks only about the hand-off" | `test_outreach.py` test_the_gate_by_autonomy | 6 |
| Switching to Autopilot lets the intros waiting for approval go, still held by a pause | `autonomy.spec.ts` "switching a search to Autopilot sends the intros waiting for approval, and a pause still holds one" | | 6 |
| One search at a time, then 90 days (someone another search is writing to isn't proposed, approved or sent to; two intros at once send only the first) | None yet: a second search with the same people needs a second drafted plan in e2e | `workflows/test_search.py` test_two_autopilot_searches_after_the_same_people_write_to_each_from_one_only; `integration/test_sending.py` test_two_searches_sending_one_person_an_intro_at_once_send_only_the_first; `integration/test_people.py` test_a_person_another_search_is_writing_to_isnt_asked_about_or_approved_here, test_after_a_search_ends_with_someone_no_other_search_writes_to_them_for_90_days, test_approving_someone_in_one_search_withdraws_the_other_searches_asks | 3 |
| Never contact: add by hand and lift | `rules.spec.ts` "the never-contact list takes an address and gives it back"; an opt-out listed without Remove is `unsubscribe.spec.ts` | `integration/test_people.py` | 6 |

### Across the app

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| Isolation between two recruiters | `isolation.spec.ts` "a second recruiter sees none of the first one's data, and the first's links don't open" | `integration/test_isolation.py` (every route) | 6 |
| The public site, legal pages, videos and links | `marketing.spec.ts` (12 tests); `links.spec.ts` "no public page has a broken link"; `videos.spec.ts`; `hosted/smoke.spec.ts` | none needed | 6, 8 |
| The app shell: sidebar, shortcuts, not found, offline, API down | `shell.spec.ts` (31 tests); `auth.spec.ts` offline and unavailable tests | none needed | 6 |
| The expired-people sweep | none; the recruiter doesn't see it directly | `workflows/test_day.py` test_the_sweep_deletes_expired_people | 3 |

### What isn't covered through the page

- The real Neon Auth flow through the UI runs only in the hosted check; locally the `neon`
  project uses the stand-in.
- A second open browser signed out by a password reset, the sign-in rate limits, and a check-in
  going out on its own timer (rather than with Send now) are proven at the integration or
  workflow tier only.
- A rejected People Data Labs key isn't shown to the recruiter, by design: it's Parley's key, so
  it's logged (`sourcing.spec.ts` says so).

## Live

Tier 7 reaches real services on purpose, so it runs by hand and from `.github/workflows/live.yml`
(on demand, and nightly once its secrets are in), never on a push.

- **`make e2e-live`**: one recruiter's first search (`web/e2e/live/journey.spec.ts`) on the real
  model and People Data Labs, with Gmail, Findymail and MillionVerifier fake. The people it
  finds are real, with real addresses on a paid or trial key, and only the fake Gmail keeps the
  journey's emails from them (Keeping the live tier away from real people, below). It reads
  `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` and `PDL_API_KEY` from `.env` and uses `LLM=anthropic`
  unless `LLM` names another provider. Waits are scaled by 60 rather than 14400, so a running
  search doesn't start a new sourcing round every few seconds. The spec walks one new recruiter
  through their first search in order: connecting Gmail and setting the footer, pasting a job
  description, changing the plan in chat, a sourcing round on PDL with the scores and evidence
  on the person sheet, approving someone, the Writer's intro and a rewrite from chat, sending
  it, a question and then interest in reply, the morning brief, People, Activity and Ground
  rules, and pausing, resuming and closing the search from chat. The model words things
  differently on every run, so the checks are on what it did (the plan's fields, the rules it
  set, the drafts, decisions and stages), not on its sentences. `ARGS="--headed"` shows the
  browser.
  - **The credit guard.** Before the stack starts, `api/app/pdl_credits.py` asks PDL what the key
    has left this month in the search and enrichment pools (a bare `HEAD` on each endpoint, which
    PDL answers with `x-call-credits-spent: 0`) and refuses to run below 20 in either. It also
    refuses if that check is ever billed, so a change at PDL can't make it quietly cost money.
  - **The live Gmail step** (`api/app/live_gmail.py`), opt-in. After a whole journey passes, it
    sends the intro the journey approved through real Gmail to `LIVE_TEST_INBOX` and reads the
    reply back with Parley's own mail reader. Every send goes through `InboxOnly`, which parses
    the finished message's To, Cc, Bcc and Resent- headers and refuses anything but that one
    address before Gmail is called. It needs four values in `.env` (or the Actions secrets):
    `LIVE_TEST_INBOX`, an address you own other than the sending mailbox; `GOOGLE_CLIENT_ID` and
    `GOOGLE_CLIENT_SECRET`, the Google OAuth client; and `LIVE_GMAIL_REFRESH_TOKEN`, a refresh
    token from that client for the sending mailbox with the `gmail.send` and `gmail.readonly`
    scopes. It waits up to ten minutes (`LIVE_GMAIL_REPLY_SECONDS`) for the reply: answer the
    email by hand, or turn on a vacation responder on the inbox (an automatic reply counts, and
    the step says it was one). Without the four values it prints that it's skipped and which are
    missing, and the run still passes. `api/tests/unit/test_live_tier.py` covers both guards
    without reaching anyone.
- **`make neon-check`**: the API's Neon Auth provider against Neon's `dev` branch, on a
  throwaway address it removes. It needs the neon CLI signed in and network access.
- **`make smoke-llm`**: the model adapters against the real Claude and Gemini with the keys in
  `.env`: one streamed tool turn, one structured score, one reply classification and one Guard
  check per provider, with latency and tokens. It prints pass or fail and never the keys.
  `ARGS="--providers gemini"` runs one provider, and `--gemini-model` or `--anthropic-model`
  tries another model.
- **`make eval`**: the eval set (below); `ARGS="--limit 1"` is the smallest real run (every
  brief, one profile per job, one reply).

### The eval set

`make eval` runs the set in `api/evals/` against Claude, by hand, before any change to a prompt,
the model or an effort level; `ARGS="--llm gemini"` runs it against Gemini, so the two compare
on the same set. It has ten job descriptions, fifty profiles with a recruiter's yes, no or
maybe, and twenty replies with the intent and hand-off rule they should get. It reports four
things through the same code the app runs:

- whether each parsed brief has the title, location, terms, rubric, bar and salary it should;
- how often proposed (fit at or above the bar) agrees with the recruiter, with Cohen's kappa;
- whether the Writer's intros are short, name the person, mention something specific, stay off
  pay when the brief has no salary, avoid em dashes and ask a question;
- how many replies get the right intent and hand-off.

Drafting runs in a throwaway `parley_eval_test` database with the email providers faked. The
summary is printed and the full results go to `api/evals/results/`, which isn't committed.
`ARGS="--llm fake"` runs the harness without calling a model, which is what the backend tests
do. The profiles, replies and judgements are invented stand-ins, so scoring agreement and kappa
measure the model against our guess for now (`plan.md`, Open work).

### Keeping the live tier away from real people

The live journey sources real people from People Data Labs, so what keeps them from being
contacted has to hold in code, not only in configuration.

- **Every tier below 7 reaches nothing.** The pytest setup blanks the provider and model keys, so
  a local `.env` can't reach a live service, and `make e2e` runs with `FAKE_PROVIDERS=true` and
  FakeLLM.
- **The live journey keeps mail and payments fake.** On a paid or trial PDL key the people the journey finds
  come with their real addresses, so the fake Gmail is what stops a send reaching them.
  `scripts/e2e.sh` sets `FAKE_PROVIDERS=gmail,findymail,millionverifier,stripe` for `make e2e-live`,
  which is also what `live.yml` runs, and refuses to start the live stack if that list doesn't
  fake Gmail. The fake Gmail keeps every message in its own mailbox, so a person PDL returns is
  scored and drafted to but never sent anything. The journey checks this: the intro it sends is
  the only email to a candidate in the fake mailbox, which answers only when Gmail is the fake.
- **Real people's details are cleared after the run.** A live run stores the names, titles and
  contact details PDL returns in the e2e database and the fake mailboxes. When the run ends,
  `scripts/e2e.sh` stops the stack, deletes the storage folder (the fake mailboxes) and rebuilds
  and reseeds the e2e database, so none of it stays. A run cut short keeps them until the next
  `make e2e` or `make e2e-live`, which starts by rebuilding the database. The logs in `.e2e/` can
  still mention them until the next run.
- **The one real send can only reach `LIVE_TEST_INBOX`.** The live Gmail step readdresses the
  approved intro to that inbox, and `InboxOnly` refuses the send unless the finished message is
  addressed to that one address and nobody else. `test_live_tier.py` checks that it refuses other
  To, Cc, Bcc and Resent-To values, a message with no recipient, and an invalid inbox.
- **Sign-up checks use reserved addresses.** `make neon-check` signs up fresh addresses on
  example.com on Neon's `dev` branch and removes them. The hosted check does the same on `main`,
  and `scripts/hosted_code.py` refuses any address that isn't a `hosted-check.` one on
  example.com.
- **Spending is capped.** The journey sets the search's allowance to 10 credits, and
  `api/app/pdl_credits.py` refuses to start below 20 credits left in either PDL pool.

What a run cost on 2026-12-07, on one MacBook:

| Check | Result | Cost |
|---|---|---|
| `make neon-check` | 35 of 35 passed | Free (Neon `dev`, throwaway users removed) |
| `make smoke-llm` | 8 of 8 passed, Claude Opus 5.5 and Gemini 3.5 Flash Lite | 3,511 Claude and 1,645 Gemini tokens |
| `make e2e-live` | 11 of 11 passed in 2.4 minutes; Gmail step skipped (not set up) | 8 PDL search credits; 326,307 tokens across the 13 agent runs |
| `make eval ARGS="--limit 1"` | briefs 10/10, scoring 10/10, drafts 10/10, replies 1/1 | Not printed by the eval |

The live spec turns quiet hours off in its first step, as the fake journey does, so a run in the
evening doesn't hold the approved intro until morning. The PDL plan and its credits are in `pdl.md`
(Log).

## Local subscriptions bridge

`scripts/model_bridge.py` serves the Anthropic Messages API on `127.0.0.1:8787` from the Claude
Code or Codex CLI, signed in with my own subscription. Parley's Claude adapter talks to it
unchanged through `ANTHROPIC_BASE_URL`, so the smoke test, the eval and the live journey can run
locally without spending API tokens. It's for my own testing on my own subscriptions, not for
serving users. It only listens on localhost and isn't in the image, `render.yaml` or any deploy.
CI lints and type-checks it and runs its unit tests like the other scripts, but never runs it.

```sh
make bridge                 # Claude Code (BRIDGE=claude)
make bridge BRIDGE=codex    # Codex
```

In another terminal, point Parley at it. The SDK reads `ANTHROPIC_BASE_URL` from the process
environment, not from `.env`, so export it or put it before the command:

```sh
export LLM=anthropic ANTHROPIC_BASE_URL=http://127.0.0.1:8787 ANTHROPIC_API_KEY=local-bridge
make smoke-llm ARGS="--providers anthropic"
make eval ARGS="--llm anthropic --limit 1"
make e2e-live
make dev
```

`make eval` and `make e2e-live` clear the per-role overrides, so every role goes through the
bridge there. With `make dev` (or `make api worker`) the overrides still apply: `LLM_CALLS=gemini`
keeps chat, sourcing and drafting on the bridge and sends the structured calls to Gemini. Going
back to the real API is only environment: unset `ANTHROPIC_BASE_URL` and set the real key.

`BRIDGE_CONCURRENCY` (2) caps how many CLI runs generate at once; a conversation waiting for its
tool results doesn't hold a slot. `BRIDGE_TIMEOUT` (300 s) bounds each call and
`BRIDGE_TOOL_WAIT` (600 s) how long a conversation waits for its tool results. `BRIDGE_PORT`,
`BRIDGE_CODEX_MODEL`, `BRIDGE_CODEX_HOME` and `BRIDGE_DEBUG` (logs the MCP methods) are the rest.
It logs one line per call with the backend, the kind of call, seconds and tokens, never the
prompt.

### What's the same and what differs

Parley sends the request it would send the API and reads the answer through the same SDK and
adapter: streamed text, `tool_use` blocks ending in `stop_reason: tool_use`, the stop reason and
usage. The system prompt goes to the CLI verbatim, with its blocks joined by a blank line. Each
run happens in a throwaway empty directory with the CLI's own tools off, no saved session and no
user settings, MCP servers or `CLAUDE.md`, so the model can only answer. When a structured
answer or a Codex turn doesn't parse, the bridge retries once and then answers with an
Anthropic-style error (500, or 504 on a timeout), which Parley handles like any API error.
Prompt caching, fallbacks, betas, `max_tokens`, strict tool schemas and eager input streaming
are accepted and have no effect.

With `BRIDGE=claude`:

- The request's model and effort go to `--model` and `--effort`, and `--system-prompt-file`
  replaces Claude Code's own system prompt.
- Text streams token by token: Claude Code's `stream-json` partial messages become the API's
  stream events. Thinking runs as usual, but no thinking blocks come back; Parley doesn't read
  them.
- Tool calls are native. The bridge serves the request's tools to Claude Code over MCP
  (`/mcp/<session>`). When the model calls one, the bridge streams the `tool_use` block and
  ends the turn while Claude Code waits on the MCP call. Parley's next request, carrying the
  results for those call ids after the same conversation, answers that call, and the same
  process streams on. With nothing to continue (the bridge restarted, the wait ran out, or a
  recruiter message arrived alongside the results), it starts a fresh run with the whole
  history flattened into a transcript.
- Structured calls pass their schema to `--json-schema`.
- Claude Code puts one identity line before the system prompt and attaches a short note with
  the signed-in account's email to the first message. Neither can be turned off from the CLI.
  Usage is what Claude Code reports for the call.

With `BRIDGE=codex`:

- The system prompt replaces Codex's base instructions (`model_instructions_file`), in a
  read-only sandbox with the shell and Codex's other tools off. The model is Codex's default or
  `BRIDGE_CODEX_MODEL`, and effort maps to `model_reasoning_effort` (`max` becomes `xhigh`).
- Codex streams whole items, not tokens, so each answer arrives as one text delta and one input
  delta per tool call.
- Tools are emulated. Every request is a fresh run whose answer follows an output schema of
  `{text, tool_calls}`, with the tools and their schemas listed in the prompt, and the bridge
  makes up the call ids (`toolu_bridge_...`).
- Structured calls pass their schema to `--output-schema`, converted to the form OpenAI's strict
  mode takes (every property required, the optional ones nullable), and the nulls that adds are
  taken out of the answer before Parley reads it.
- Codex always loads the global `AGENTS.md` from its home and adds about 4,500 tokens of its
  own context to each call. To keep `AGENTS.md` out, sign in a separate home once
  (`CODEX_HOME=~/.codex-bridge codex login`) and set `BRIDGE_CODEX_HOME` to it.

`make smoke-llm ARGS="--providers anthropic"` through the bridge on 2027-01-02, on one MacBook:

| Backend | Tool turn | Score | Classify | Guard |
|---|---|---|---|---|
| `claude` (Opus 5.5) | pass, 6.7 s | pass, 4.2 s | pass, 2.5 s | pass, 4.1 s |
| `codex` (its default model) | pass, 10.6 s | pass, 5.9 s | pass, 5.6 s | pass, 5.3 s |

## Hosted smoke

`make hosted-check URL=https://parley-web-ne1w.onrender.com` runs `web/e2e/hosted/smoke.spec.ts`
in its own Playwright project, against the deployed app and nothing local. It loads the public
site and `/api/health` through the web origin, signs up `hosted-check.<random>@example.com`
through the production screens, has Parley draft a plan from a pasted description, then deletes
the account from Settings and checks the password no longer signs in.

- **The code.** example.com is reserved, so the emailed code reaches nobody.
  `scripts/hosted_code.py plant` overwrites the newest code stored for the address on Neon's
  `main` branch with the hash of one the spec picked, the way `make neon-check` does on `dev`.
  It needs the neon CLI signed in, and it refuses any address that isn't a `hosted-check.` one on
  example.com.
- **Cleanup.** Delete account removes the user from Neon Auth and Parley's database. If the spec
  stops before that, `afterAll` runs `hosted_code.py cleanup`, which removes the address's auth
  user and codes on `main`. Parley's own rows for that account stay on the hosted database in that
  case, and have to be removed there.
- **What it doesn't do.** The search is drafted but never started, because starting it spends
  People Data Labs credits. Nothing is approved and nothing is sent. The plan comes from the
  hosted API's real model, so the project has the live suite's timeouts.

It hasn't run against Render yet: the services need their secrets and to be resumed first. On
2026-12-07 it ran once, green, against a local production build: `web/` built with
`VITE_AUTH_PROVIDER=neon` from an empty env folder, served by `vite preview` on :8035 with its
`/api` proxied to the e2e API (`make e2e-stack`), which runs the sign-in stand-in. To repeat that:

```sh
make e2e-stack                                    # the API on :8033, in another terminal
mkdir -p /tmp/prodenv && echo VITE_AUTH_PROVIDER=neon > /tmp/prodenv/.env
cd web && PARLEY_ENV_DIR=/tmp/prodenv npx vite build --outDir /tmp/parley-dist --emptyOutDir
API_URL=http://localhost:8033 PARLEY_ENV_DIR=/tmp/prodenv npx vite preview --outDir /tmp/parley-dist --port 8035
make hosted-check URL=http://localhost:8035 HOSTED_AUTH=stand-in
```

## Rules

- **No test emails a real person.** Every tier uses fake providers except the opt-in live Gmail
  step, which can only reach `LIVE_TEST_INBOX`.
- **No secret in a log**, a file under version control, a CI log or a test report.
- **Every product surface has Playwright coverage against the real API and Postgres**: the
  public site, every sign-in path, every screen, every card type and each of its actions, the
  candidate sheet, Settings and Ground rules, keyboard shortcuts, empty, loading and error
  states, and both themes where the screen follows the theme. A change isn't done until the
  surfaces it adds or changes are covered (Product flows, above).
- **`page.route` only injects failures**, holds a request back to show a loading state, or stubs
  a third-party page. `scripts/check-e2e-mocks.mjs` fails a `route.fulfill` that answers 2xx with
  a JSON body made up in a spec; a deliberate exception says `e2e-mocks: allow` and why.
- **Fix the code under test when a test finds a bug.** Change a test only when it encodes
  behaviour we meant to change, and say so in the commit.
- **Neon: the `dev` branch only**, except the hosted check, which uses `main` for its own
  throwaway user. Never another project in the Galleo org.

## Review rounds

A full review of the project runs at least two rounds of review, fixes and verification, then a
cleanup pass and the final checks, against the tiers above.

1. **Baseline.** Read `CLAUDE.md`, `product.md`, `plan.md` and the doc for each area, run
   `make confirm`, and note existing failures and timings.
2. **Round one: normal use.** Walk the product as a new recruiter, a returning one and an
   operator supporting a failed job. Start from a job description: review the plan, source and
   score candidates, inspect a draft, approve it, deliver through the fake mailbox and process a
   reply, under each autonomy level. Check the person's timeline, Needs you, the mailbox records
   and the scheduled follow-ups agree.
3. **Round two: challenge the repaired system.** Race two approvals, disconnect Gmail before a
   send, lose a send's answer, restart the worker, and deliver a duplicate reply. Check that a
   reply or opt-out stops the right follow-ups, a second recruiter can't see the first one's
   data, quiet hours and the daily limit survive retries, and an upgrade mid-workflow still
   replays. Use the product's own rules to decide what should happen.
4. **Each finding** is reproduced through the product where possible and confirmed in code,
   stored rows or workflow history; gets the smallest realistic regression test, shown to fail
   first; and is fixed where the rule lives, with a neighbouring success case and a negative
   case run after. Data loss, cross-account exposure, duplicate or unauthorised sends and
   blocked journeys come first.
5. **Cleanup** follows `CLAUDE.md`'s coding rules and keeps behaviour the same. The final run is
   `make confirm`, with coverage compared before and after and the floors kept or raised.

The report leads with release blockers, then what each round found and fixed by user impact,
the checks run with their pass, fail and skip counts, and what remains unverified.
