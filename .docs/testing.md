# Testing

How Parley is tested: the tiers, how to run each and what each costs, the product flows and the
spec that proves each one, the workflow histories, and how the live tier stays away from real
people. The plan these tiers come from, and the results of the round that built them, are in
`testing-plan.md`.

## The tiers

Each tier has one make target and, for the free ones, one CI job. `make confirm` runs tiers 0
to 6 in order and stops at the first failure; run it before calling something done.

| Tier | Make target | CI | Cost | Local run, 2026-12-07 |
|---|---|---|---|---|
| 0. Doctor | `make doctor` | n/a | Free | A few seconds |
| 1. Static | `make check` (lint, types, schema) | every push | Free | About 9 s |
| 2. Unit and integration | `make test` with coverage | every push | Free | 88 s for pytest, then Vitest |
| 3. Workflows | `make test-workflows`, including replay | every push | Free | 33 to 43 s |
| 4. Migrations | `make test-migrations` | every push | Free | 2 s |
| 5. Image | `make image-check` | every push | Free | A few minutes, mostly the image build |
| 6. End to end on fakes | `make e2e` | every push | Free | 3.5 min |
| 7. Live | `make e2e-live`, `neon-check`, `smoke-llm`, `eval` | by hand, and nightly | Claude and Gemini tokens, up to 10 PDL credits a run | 2.4 min for the journey |
| 8. Hosted smoke | `make hosted-check URL=...` | after each Render deploy, once the secrets are in | One throwaway sign-up and a drafted search, no outreach | Not yet run on Render |

The times are from one MacBook with the compose containers already up. CI runners are slower
and start cold, so expect more there.

## Running the tiers

### The local stack

```sh
make install   # backend and frontend dependencies, and Chromium for the browser tests
make doctor    # checks the stack and says what to fix
make dev       # Postgres and Temporal, migrations, then the API, worker and web app
make confirm   # tiers 0 to 6, stopping at the first failure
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

- **Static, `make check`**: ruff check and format check, mypy strict on `app`, `tests` and
  `migrations`, ESLint (with `check-e2e-mocks`, which fails a spec that makes up a successful API answer),
  `tsc --noEmit`, and `make schema-check`, which fails when `web/src/lib/api/schema.d.ts` no
  longer matches the API. `make fmt` and `make gen-api` fix the last two.
- **Unit and integration, `make test`**: pytest against the compose Postgres, in a database of
  its own for each run, with FakeLLM and the fake providers, then Vitest. Both measure coverage
  (below). The migration tests are marked `migrations` and left out.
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
- **Live and hosted**: see those sections below. Both reach real services, so neither is part of
  `make confirm`.

## CI

`.github/workflows/ci.yml` runs one job per free tier on every push and pull request, each
ending in the make target above, with Postgres and Temporal from `docker-compose.yml`.
`live.yml` runs tier 7 by hand and nightly, and `flake.yml` hunts for flaky tests nightly. The
README's CI section describes the jobs, caches and secrets. All three files pass actionlint.

The first push ended in `startup_failure` during a GitHub Actions incident that afternoon. The
first real run, on 2026-12-08, passed six of nine jobs. The other three found a schema whose
enum order depended on the Python version, a workflow test whose count could trail a send in
flight, and an e2e wait too short for CI's runners. All three are fixed.

## Coverage

`make test` measures branch coverage on both sides and fails below a floor set one point under
the totals measured when the gate went in, so the suite can't quietly lose ground. Raise a floor
when the total has moved up for good; don't lower one to get a change through.

| Side | When the gate went in | At the end of the round | Floor | Where it's set |
|---|---|---|---|---|
| API (pytest-cov, branch) | 87.7% of statements and branches, 727 tests | 87.9%, 802 tests | 86% | `api/pyproject.toml`, `[tool.coverage.report]` |
| Web (Vitest, v8) | statements 86.6%, branches 81.9%, functions 81.4%, lines 90.3%, 475 tests | the same, 475 tests | 85, 80, 80, 89 | `web/vite.config.ts`, `test.coverage.thresholds` |

Before the new tests in this round the API stood at 86.8% and the web at 86.2% of statements.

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
| `app/temporal.py` | 64% | the Temporal client and the signal path; plan section 3.4 |
| `app/routes/dev.py` | 65% | development-only routes, refused in production |
| `app/agents/tools/planner.py` | 70% | the largest uncovered block by count |
| `app/cards/reply.py` | 73% | the reply card's actions |
| `app/agents/tools/sourcer.py` | 75% | up from 58%; the import and profile-reading paths remain |
| `app/cards/needs.py` | 75% | Needs you |
| `app/workflows/mailbox.py` | 78% | the mailbox workflow's error paths |
| `app/evals.py` | 79% | the eval runner, run by hand |

Web:

| File | Statements | Note |
|---|---|---|
| `src/main.tsx` | 0% | the bootstrap |
| `src/screens/videos/` (four files) | 0% | the unlinked /videos page |
| `src/screens/marketing/HowItWorks.tsx` | 12% | public site |
| `src/screens/marketing/Contact.tsx` | 33% | public site |
| `src/screens/marketing/ProductDemo.tsx` | 67% | public site |
| `src/thread/Prose.tsx` | 70% | message text rendering |
| `src/screens/Activity.tsx` | 70% | the activity log |
| `src/thread/useConversation.ts` | 70% | chat with the agent; about half its branches |

### What this round added

The plan says to start with code that sends mail, spends credits or touches another
recruiter's data:

- `api/tests/integration/test_sending.py`: every way Gmail can refuse a send (daily and rate
  limits, an outage, a revoked grant, no answer, a rejected message), a grant that can't be
  unsealed, a retry that can't look in Sent, a retry the recruiter paused or the person opted out
  of while it was in flight, production refusing to send unverified, and an answer that names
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
the real activities, against Postgres, FakeLLM and the fake providers: 103 tests on
2026-12-07 (47 workflow tests, 22 resilience tests and 34 replay checks), green in six runs in a
row that day.

- **The workflows** (`test_search.py`, `test_candidate.py`, `test_day.py`, `test_mailbox.py`):
  the journeys, timers and signals of each.
- **Replay** (`test_replay.py`): 16 histories in `histories/`, recorded from those journeys and
  from the continue-as-new tests, are replayed against the current code. A second check fails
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

What the tests hold the code to, and where it differs from the plan:

- **A signal Temporal can't take is dropped, not delivered later.** `TemporalClient.send` tries
  three times on UNAVAILABLE, DEADLINE_EXCEEDED or RESOURCE_EXHAUSTED, then `signals.deliver`
  logs the failure and the request still commits. A waiting workflow finds the change at its
  next re-read of Postgres (`RECHECK`, six hours), and reconcile, hourly in the worker, starts a
  workflow whose start was dropped. A dropped `send_now` or `rules_changed` loses its meaning:
  the send goes at its usual time. The plan expected delivery once Temporal is back; the test
  asserts what the code does.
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
retries once in CI and never locally, so a flake in a local run shows as a failure.

On 2026-12-07 the e2e suite ran three times over (543 passed, 0 failed) and the workflow tests
three times (103 passed each time), with no flaky test. Earlier that day one full workflow run in
about eight failed: when a signal and a time skip overlapped, Temporal's time-skipping server
logged "invalid history builder state" and the skip timed out. The tests now wait until the
workflow has handled what it was sent (`Flow.settle` in `api/tests/workflows/conftest.py`)
before skipping time.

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
   URL.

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
| Password sign-in, a wrong password | `neon/signin.spec.ts` "a recruiter signs in with their password and returns to the page they asked for", "a wrong password and an unknown address get the same answer, and the right password still works" | `test_sign_in.py` test_sign_in_with_a_password, test_a_wrong_password_and_an_unknown_address_answer_alike; lockout and the per-address limit are integration only | 6 |
| Code sign-in | `neon/signin.spec.ts` "a recruiter signs in with an emailed code instead, after a wrong one" and the two tests after it | `test_sign_in.py` test_sign_in_with_a_code | 6 |
| Password reset | `neon/signin.spec.ts` "Forgot password sets a new one with a code and signs in, and the old password stops working" | `test_sign_in.py` test_a_reset_signs_in_and_ends_the_other_sessions (a second browser signed out is integration only) | 6 |
| Google | `neon/signin.spec.ts` "Continue with Google leaves the page and comes back signed in to the page asked for", "cancelling Google comes back to sign in and says so" | `test_sign_in.py` Google tests; real Google is never exercised | 6 |
| Sign-out and sessions | `neon/signin.spec.ts` "signing out ends the session, so a reload stays signed out"; `auth.spec.ts` "a session survives a reload, and signing out ends it"; `settings.spec.ts` "signing out from Settings returns to sign in"; `session.spec.ts` | `test_sign_in.py` | 6 |
| Delete account | `neon/signin.spec.ts` "deleting the account from Settings signs out, and the password no longer signs in"; `hosted/smoke.spec.ts` | `integration/test_me.py` test_deleting_the_account_removes_everything_and_stops_its_workflows; `workflows/test_resilience.py` (a deleted account) | 6, 8 |

### First run

There is no guided first run. The postal address and Gmail are on Settings, quiet hours and the
daily limit on Ground rules, and Today greets a new recruiter with nothing waiting.

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| Postal address in the footer, and the send gate without one | `journey.spec.ts` "a new recruiter goes from a pasted description to a sent intro and a hand-off" (the intro can't be approved and says to add the address in Settings; adding it there lets it go, with the address in the email); `settings.spec.ts` "the footer and the summary time save, and Ground rules' fields are left as they were" | `integration/test_outreach.py` test_an_email_waits_for_a_postal_address_in_the_footer | 6 |
| Gmail: connect, disconnect, reconnect | `gmail.spec.ts` (13 tests, including "a new recruiter connects Gmail and comes back to Settings with it connected"); `rules.spec.ts` "Gmail that stops working shows in Needs you with Reconnect, which connects it again"; `journey.spec.ts` | `integration/test_gmail.py`, `test_connections.py`; `workflows/test_mailbox.py` | 6 (fake Gmail) |

### A search, from the brief to sending

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| Plan from a pasted or attached description, edited in chat and on the card | `plan.spec.ts` (three tests); `conversation.spec.ts` "Find more people like someone adds their title to the criteria and runs another round" | agents and chat tests | 6 |
| Start, sourcing and scoring, under Approve intros | `journey.spec.ts` (Start on the plan card, then the round's update in the thread lists each proposed person with their fit and the reason) | `workflows/test_search.py` test_starting_a_search_sources_a_round_and_proposes | 6 |
| Review: approve, skip, approve a batch, the keyboard | `needs.spec.ts` "a sourcing round asks about people; one is approved, one skipped, and the rest approved together", "Needs you works from the keyboard: J and K move, A approves and S skips"; `responsive.spec.ts` | `integration/test_needs.py`, `test_decisions_api.py` | 6 |
| Drafting, editing, approving, the grace period, sending, discarding | `outreach.spec.ts` "an intro is edited, approved, cancelled in its grace period, approved again and sent; the follow-up goes on schedule", "a discarded intro sends nothing and the person stops there"; `needs.spec.ts` "E edits the message in focus in Needs you, and Ctrl+Enter saves it"; `conversation.spec.ts` "Make the intro shorter rewrites the waiting draft, which still waits for approval" | `integration/test_outreach.py`, `test_sending.py`; `workflows/test_candidate.py` | 6 |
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
| Questions, not now, check-ins | `replies.spec.ts` "a question the brief answers is answered alone, and the follow-ups stop", "any other question waits as a reply decision; Send answer sends it", "not now is answered alone and a check-in is scheduled" | `workflows/test_candidate.py` test_not_now_is_answered_alone_and_checked_in_on_later, test_a_late_reply_starts_the_finished_workflow_again (the check-in going out is workflow only) | 6 |
| Editing a drafted answer before it goes | `autonomy.spec.ts` (the answer is edited on its reply card, and the edited text is what's sent) | `integration/test_replies.py` | 6 |
| Follow-ups stop on a reply | `replies.spec.ts` "after a reply the follow-up never goes, even once its day has passed" | `workflows/test_candidate.py` test_a_reply_stops_the_follow_ups_and_an_opt_out_ends_it; `test_replies.py` test_a_reply_stops_the_follow_ups | 6 |
| Unsubscribe: an opt-out reply, the link and the public page | `replies.spec.ts` "an opt-out puts the person on the never-contact list, confirms it once, and nothing more goes to them"; `unsubscribe.spec.ts` (all four) | `unit/test_checks.py` test_unsubscribe_tokens_are_signed | 6 |
| A bounce or a spam complaint | `bounces.spec.ts` "a bounce puts the person on Never contact as Bounced, and the follow-up never goes", "a complaint puts the person on Never contact as Marked as spam, and the follow-up never goes" | `workflows/test_mailbox.py` test_a_bounce_stops_contact; `test_replies.py` test_the_mailbox_records_a_reply_once_and_a_bounce; `unit/test_mail.py` | 6 |
| LinkedIn steps and replies | `handover.spec.ts` "a LinkedIn step waits for the recruiter, I sent it records it, and a LinkedIn reply is read" | `workflows/test_candidate.py` test_a_linkedin_step_always_waits_for_the_recruiter; `test_replies.py` test_a_linkedin_reply_is_pasted_in | 6 |

### Every day

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| Today: the morning brief, the digest and fit-line suggestions | `today.spec.ts` (four tests); `shell.spec.ts` "Today greets a new recruiter with nothing waiting", "Today and the sidebar show an active recruiter's searches and what needs them" | `workflows/test_day.py`; `integration/test_today.py`; the schedule is a unit test | 6 (the day run is started through `/api/dev/day`) |
| Limits: quiet hours, the daily limit | `limits.spec.ts` (two tests) | `workflows/test_candidate.py`; `test_settings.py` | 6 |
| Pause and resume (a person, a search, everything), and closing a search | `pause.spec.ts` (four tests); `chat.spec.ts` "from Today, pausing the design search pauses it and says so in its own thread" | `workflows/test_candidate.py`, `test_search.py`, `test_resilience.py` | 6 |
| Imports: CSV, PDF, pasted profiles and URLs | `imports.spec.ts` (14 tests) | `unit/test_imports.py`, `test_extract.py`; `integration/test_files.py` | 6 |
| People, the person sheet, Activity | `people.spec.ts` (three tests); `rules.spec.ts` "recent decisions list what the recruiter approved and skipped" | `integration/test_people_api.py`, `test_decisions_api.py` | 6 |
| Chat with the agent | `chat.spec.ts`, `conversation.spec.ts`; `responsive.spec.ts` "Today on a phone: the question fits, and the composer sends" | `integration/test_chat*.py`, `test_turns.py`; `api/tests/agents` | 6 |

### Settings and rules

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| Settings and the theme | `settings.spec.ts` (11 tests) | `integration/test_settings.py` | 6 |
| Ground rules edits | `rules.spec.ts` "Ground rules edits save: autonomy, target, answers and hand-off" | `test_settings.py` | 6 |
| Approve intros | `outreach.spec.ts`, `needs.spec.ts`, `journey.spec.ts` | `test_outreach.py` test_the_gate_by_autonomy | 6 |
| Review everything | `autonomy.spec.ts` "under Review everything the intro, the follow-up and the answer to a reply each wait for the recruiter; an edited answer is what goes" | `workflows/test_candidate.py` test_review_everything_asks_before_each_step, test_an_opt_out_isnt_confirmed_when_you_review_everything | 6 |
| Autopilot | `autopilot.spec.ts` "Autopilot sources, approves and writes on its own, and asks only about the hand-off" | `test_outreach.py` test_the_gate_by_autonomy | 6 |
| Never contact: add by hand and lift | `rules.spec.ts` "the never-contact list takes an address, shows opt-outs, and gives an address back" | `integration/test_people_api.py` | 6 |

### Across the app

| Flow | Spec and test | Lower tiers | Tier |
|---|---|---|---|
| Isolation between two recruiters | `isolation.spec.ts` "a second recruiter sees none of the first one's data, and the first's links don't open" | `integration/test_isolation.py` (every route) | 6 |
| The public site, legal pages, videos and links | `marketing.spec.ts` (10 tests); `links.spec.ts` "no public page has a broken link"; `videos.spec.ts`; `hosted/smoke.spec.ts` | none needed | 6, 8 |
| The app shell: sidebar, shortcuts, not found, offline, API down | `shell.spec.ts` (16 tests); `auth.spec.ts` offline and unavailable tests | none needed | 6 |
| The expired-people sweep | none; the recruiter doesn't see it directly | `workflows/test_day.py` test_the_sweep_deletes_expired_people | 3 |

### What isn't covered through the page

- The real Neon Auth flow through the UI runs only in the hosted check; locally the `neon`
  project uses the stand-in.
- A second open browser signed out by a password reset, per-account lockout, and a scheduled
  check-in going out are proven at the integration or workflow tier only.
- A rejected People Data Labs key isn't shown to the recruiter, by design: it's Parley's key, so
  it's logged (`sourcing.spec.ts` says so).
- `POST /api/people/{person_id}/never-contact` has no caller in `web/src`: the person sheet has
  no never-contact action. The list is managed from Ground rules.

## Live

Tier 7 reaches real services on purpose, so it runs by hand and from `.github/workflows/live.yml`
(on demand, and nightly once its secrets are in), never on a push.

- **`make e2e-live`**: one recruiter's first search (`web/e2e/live/journey.spec.ts`) on the real
  model and People Data Labs, with Gmail, Findymail and MillionVerifier fake.
  - **The credit guard.** Before the stack starts, `api/app/pdl_credits.py` asks PDL what the key
    has left this month in the search and enrichment pools (a bare `HEAD` on each endpoint, which
    PDL answers with `x-call-credits-spent: 0`) and refuses to run below 20 in either. It also
    refuses if that check is ever billed, so a change at PDL can't make it quietly cost money.
  - **The live Gmail step** (`api/app/live_gmail.py`), opt-in. After a whole journey passes, it
    sends the intro the journey approved through real Gmail to `LIVE_TEST_INBOX` and reads the
    reply back with Parley's own mail reader. Every send goes through `InboxOnly`, which parses
    the finished message's To, Cc, Bcc and Resent- headers and refuses anything but that one
    address before Gmail is called. It needs `LIVE_TEST_INBOX`, the Google OAuth client and
    `LIVE_GMAIL_REFRESH_TOKEN`; without them it prints that it's skipped and which are missing.
    `api/tests/unit/test_live_tier.py` covers both guards without reaching anyone.
- **`make neon-check`**: the API's Neon Auth provider against Neon's `dev` branch.
- **`make smoke-llm`**: the model adapters against Claude and Gemini.
- **`make eval`**: the eval set against Claude; `ARGS="--limit 1"` is the smallest real run
  (every brief, one profile per job, one reply).

### Keeping the live tier away from real people

The live journey sources real people from People Data Labs, so what keeps them from being
contacted has to hold in code, not only in configuration.

- **Every tier below 7 reaches nothing.** The pytest setup blanks the provider and model keys, so
  a local `.env` can't reach a live service, and `make e2e` runs with `FAKE_PROVIDERS=true` and
  FakeLLM.
- **The live journey keeps mail fake.** `scripts/e2e.sh` sets
  `FAKE_PROVIDERS=gmail,findymail,millionverifier` for `make e2e-live`, which is also what
  `live.yml` runs. The fake Findymail makes up each address on the reserved `.example` domain,
  and the fake Gmail keeps every message in its own mailbox, so a person PDL returns is scored
  and drafted to but never sent anything.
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

On 2026-12-07:

| Check | Result | Cost |
|---|---|---|
| `make neon-check` | 35 of 35 passed | Free (Neon `dev`, throwaway users removed) |
| `make smoke-llm` | 8 of 8 passed, Claude Opus 5.5 and Gemini 3.5 Flash Lite | 3,511 Claude and 1,645 Gemini tokens |
| `make e2e-live`, first run | 6 passed, then "Approve and send" timed out | 8 PDL search credits |
| `make e2e-live`, after the fix | 11 of 11 passed in 2.4 minutes; Gmail step skipped (not set up) | 8 PDL search credits; 326,307 tokens across the 13 agent runs |
| `make eval ARGS="--limit 1"` | briefs 10/10, scoring 10/10, drafts 10/10, replies 1/1 | Not printed by the eval |

The first live run failed because the spec never turned off quiet hours. The default is 19:00 to
08:00 Toronto time and the run was in the evening there, so the approved intro was held until
08:00 and the send step timed out. The fake-tier journey already turns quiet hours off; the live
spec now does the same in its first step. PDL went from 36 search credits to 20 over the two
runs, so the next run is the last the guard allows this month.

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
