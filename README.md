# Parley

Parley is a recruiting assistant for one recruiter working alone. The recruiter pastes a job
description, Parley turns it into a search plan, sources and scores candidates against it,
writes outreach from the recruiter's Gmail and handles replies. The recruiter chooses how much
it does alone: approve every send, approve only the first message to each person, or autopilot.
Everything that needs them collects in Needs you.

The MVP milestones M0 to M6 are built, and the agents now run on Temporal: a workflow per
search, per candidate in outreach, per Gmail mailbox, and a daily schedule per recruiter. The
database has nine tables, sign-in runs through Neon Auth, and each agent role can run on Claude
or Gemini. [`.docs/README.md`](.docs/README.md) lists the docs; the main ones are the product
vision, the data model, the agent runtime and the plan, which keeps the decisions and launch
blockers.

## Layout

- `api/` is the FastAPI app and the Temporal worker (Python, managed with uv).
- `web/` is the React app (Vite, TypeScript, Tailwind, managed with npm).
- `docker-compose.yml` runs Postgres 18 and the Temporal dev server for local development.
- `scripts/e2e.sh` runs the end-to-end stack behind `make e2e`.
- `.docs/` holds the product and architecture docs, the design references and research
  ([`.docs/README.md`](.docs/README.md)).

## Running it locally

You need Docker, [uv](https://docs.astral.sh/uv/) and Node 22 or later.

```sh
make install      # backend and frontend dependencies, and Chromium for the browser tests
make doctor       # checks Docker, Postgres, Temporal, ports, tools and keys, and says what to fix
make dev          # Postgres and Temporal, migrations, then the API, worker and web app
```

`make dev` prefixes each line of output with the process it came from (`api`, `worker`, `web`),
and Ctrl-C stops all three; the containers keep running until `make down`. It refuses to start
when 8030 or 8031 is taken. `make up api web` still works when you want only some of them.

`make doctor` prints ok, warn or fail for each check, with the command that fixes each failure.
A failure blocks the free test tiers (Docker down, a port held by another program, Chromium
missing). A warning is something only an optional tier needs: a live key, the `dev` branch's
database URL, a Gmail OAuth client, or the dev proxy behind http://parley.localhost. Keys are
named, never shown.

`make up` also applies the database migrations. The web app is on http://localhost:8030 and
proxies `/api` to the API on http://localhost:8031. `GET /api/health` reports whether the API can
reach Postgres.

| Service | Port |
|---|---|
| Web app | 8030 |
| API | 8031 |
| Postgres | 8032 |
| API for `make e2e` | 8033 |
| Web app with the demo accounts, for `make e2e` | 8034 |
| Web app with the production sign-in screens against the API's stand-in, for `make e2e` | 8035 |

Every setting has a local default, so a `.env` is optional. To override something, copy
`.env.example` to `.env` at the repository root. Production refuses to start without a real
`SECRET_KEY` and https URLs.

## Running it

Parley's background work runs on [Temporal](https://temporal.io). The API changes Postgres and
then signals or starts a workflow; the worker hosts the workflows and the activities that do the
work. `.docs/agent-runtime.md` describes each one.

```sh
make up                 # Postgres on 8032 and the Temporal dev server (gRPC 8036, UI 8037)
make api worker web     # the API, the Temporal worker and the web app; Ctrl-C stops all three
```

- **Temporal.** Locally it's the dev server from `docker-compose.yml`, in the `default`
  namespace on the `parley` task queue. Its UI on http://parley.localhost/temporal shows every running
  search, candidate, mailbox and day workflow and its history. Production needs
  `TEMPORAL_ADDRESS` pointed at Temporal Cloud and `TEMPORAL_API_KEY`.
- **The worker.** `make worker` runs `python -m app.worker`. As it starts it sets each
  recruiter's daily schedule (the morning brief and digest at `brief_at`), and as it starts and
  hourly it starts any workflow that should be running and isn't, which recovers a start the API
  couldn't deliver. Without a worker, the API still works, but nothing is sourced, drafted or
  sent.
- **TIME_SCALE.** Every wait a workflow makes is divided by it: a sequence day lasts
  `86400 / TIME_SCALE` seconds, and the grace period, polls and sourcing rounds shrink the same
  way. `make e2e` uses 14400, so a sequence day is six seconds. Quiet hours and the daily limit
  still follow the real clock. Production refuses anything but 1.
- **Choosing the model.** `LLM` picks the provider for every role: `anthropic`, `gemini` or
  `fake` (the scripted FakeLLM, which needs no key). `LLM_CHAT`, `LLM_SOURCE`, `LLM_WRITE` and
  `LLM_CALLS` override one role each; `LLM_CALLS` covers the single structured calls (scoring,
  reply classification, the Guard, summaries). For example, `LLM=anthropic LLM_CALLS=gemini`
  keeps chat on Claude and runs scoring and classification on Gemini. Keys come from
  `ANTHROPIC_API_KEY` and `GEMINI_API_KEY`, and `GEMINI_MODEL` defaults to
  `gemini-3.5-flash-lite`. `LLM=fake` wins over every override, so tests and `make e2e` never
  reach a real model.
- **The live smoke.** `make smoke-llm` checks both adapters against the real models with the
  keys in `.env`: one streamed tool turn, one structured score, one reply classification and one
  Guard check per provider, with latency and tokens. It prints pass or fail and never the keys.
  `make smoke-llm ARGS="--providers gemini"` runs one provider, and `--gemini-model` or
  `--anthropic-model` tries another model.

## Signing in

Accounts live in Neon Auth, in the `parley` Neon project, and the browser never talks to Neon
directly. The web app calls the API's own routes under `/api/auth` on its own origin: sign up
with a name, email and password, verify the address with a six-digit code, sign in with the
password or an emailed code, reset a forgotten password, or continue with Google. The API
makes the matching calls to Neon and keeps Neon's session in a first-party `parley_session`
cookie (`HttpOnly`, `SameSite=Lax`, `Secure` on https). On each request it asks Neon for the
session's short-lived JWT, checks it against Neon's published keys, and creates the recruiter's
row on their first verified sign-in. `.docs/neon-auth-plan.md` has the design and the protocol
notes.

Because the session is a cookie, a POST, PUT, PATCH or DELETE that carries it must come from
APP_URL's origin or one listed in `TRUSTED_ORIGINS`. The sign-in routes are rate limited per IP
and per address. Settings has a Delete account control, which removes the Parley account and
the Neon user.

Local development uses the `dev` branch by default (`NEON_AUTH_URL`), and app data stays in the
Docker Postgres. Signing up and signing in through Neon work with nothing else set, from
http://parley.localhost (the origin the `dev` branch trusts). Deleting an account also deletes
its Neon user, which is a row in the `dev` branch's database, and a first sign-in by code or
Google clears a password set before the address was proven, which needs the same database. For
both, set `NEON_AUTH_DATABASE_URL` in `.env` to the `dev` branch's connection string:

```sh
neon connection-string dev --project-id patient-mode-21167986 --org-id org-square-breeze-14805789
```

Change the scheme to `postgresql+asyncpg://` and replace `?sslmode=require&channel_binding=require`
with `?ssl=require`. The string carries a password, so it goes in `.env` only, by hand, and only
for `dev`. Without it the Neon user stays behind and the API logs it. `make doctor` says whether
it's set and well formed, without showing it. `make neon-check` runs the
API's Neon provider against the `dev` branch on a throwaway address (it needs the neon CLI
signed in and network access).

To try the production sign-in screens without Neon, start the API with `AUTH_STAND_IN=true`. It
swaps Neon for an in-memory stand-in: any address works, every code is `000000`, and Continue
with Google opens a page the API serves with Approve and Cancel. Accounts disappear when the API
restarts. Production refuses to start with it on.

To sign in without Neon, turn on the development issuer. The API then also trusts tokens signed
by a local key and serves `/api/dev/*` to mint them, and the web app shows a "Sign in as" list
of the demo accounts:

```sh
make seed                                          # seven demo accounts, one per stage
AUTH_DEV_ISSUER=true make api                      # in one terminal
VITE_AUTH_PROVIDER=dev make web                    # in another
```

The demo accounts are `new` (first sign-in, nothing set up), `drafting` (a search drafted, not
started), `started` (a search live, nothing sourced yet), `active` (a few weeks in, with work
waiting), `outreach` (Gmail connected and drafts waiting, with no quiet hours so sends never
wait on the clock), `replies` (replies coming in: an answer drafted to send, a person handed over
by the hand-off rules, an opt-out, an answered reply, and two people still waiting on the intro)
and `wrapped` (between roles, nothing waiting). Production refuses to start with the
development issuer on.

If `~/.cache/uv` isn't writable on your machine, prefix uv commands with
`UV_CACHE_DIR=/tmp/uv-cache`.

## The public site

Signed-out visitors get the home page at `/`, and anyone can open `/how-it-works`, `/pricing`,
`/security`, `/privacy`, `/terms` and `/contact` (`web/src/screens/marketing/`). They render
without waiting on the session and stay in the light theme. The company, the plan's price and
trial, and the date the legal pages last changed live in `web/src/lib/site.ts`; the contact
addresses come from `VITE_SUPPORT_EMAIL` and `VITE_PRIVACY_EMAIL` at build time.

The pricing page and the Terms describe billing as it works at launch ($99 per recruiter per
month or $990 a year, a 14-day trial from sign-up). Billing isn't built yet; plan section 15
lists it with the other launch blockers. The Privacy Policy and Terms were drafted from what the
product does and should be reviewed by a lawyer before launch.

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
  its fix: `retry`, or `open_settings` from M3). A key naming a card type Parley doesn't know
  loads as `unavailable`.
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
- **People search.** Every search runs on Parley's own People Data Labs key (`PDL_API_KEY`),
  charged to the search's credit allowance, so there's no key for the recruiter to enter. A key
  PDL refuses is logged as an error for us to fix; the recruiter isn't asked to do anything.
- **Scoring.** Each person is scored in one structured-output request that returns `met`,
  `partial` or `missed` with evidence for every rubric line (`api/app/agents/scorer.py`). The
  fit score, whether someone is proposed (still new and at or above the bar) and the one-line
  reason are derived from those verdicts and the brief (`api/app/scoring.py`), so editing the
  rubric or the bar changes them without rescoring.
- **The Sourcer.** Each running search's `SearchWorkflow` runs a sourcing round when it starts,
  when the recruiter asks for more people, and then daily while the pipeline is under its
  target. The Sourcer scores anyone waiting, searches People Data Labs with the brief's titles,
  locations and must-haves, scores who it found and posts the proposed people in the search's
  conversation. Without `PDL_API_KEY` it only scores imported people.
- **Cards.** The `people` card (`people:search:<id>[:<filter>[:<limit>]]`, filters `proposed`,
  `new`, `approved`, `skipped`, `contacted`, `declined` and `all`) lists people best fit first,
  with counts for every filter, and takes `approve`, `skip`, `undo` and `open` for one person or
  several. The `person` card (`person:candidate:<id>`) is the candidate's sheet: profile,
  career, every rubric line with its weight, verdict and evidence, and where they came from.
  Every decision goes through `set_stage` and writes a `candidate.<stage>` activity row, which
  the Activity screen shows with the rest of the search's activity.

Tests and `make e2e` use `FakeLLM` (`LLM=fake`), which plays the Planner and the Sourcer for
the cases the specs drive, reads job descriptions with simple patterns, and scores a profile by
checking each rubric line against its words, years, seniority and location. With
`FAKE_PROVIDERS=true` People Data Labs answers from a pool of invented people
(`api/app/providers/fake_people.py`), switched per account with `PUT /api/dev/people-search
{mode}`: `on`, `off`, `refused`, `unreachable`, `empty` or `slow`. Neither
fake calls Anthropic or a provider. Four phrases in a message reach the states that are
otherwise hard to produce: "simulate an error", "simulate a long run", "simulate the daily
limit" and "simulate a slow reply".
`api/tests/fixtures/job-description.pdf` is a sample description for upload tests, and
`api/tests/fixtures/imports/` holds invented people in LinkedIn's layouts for the import tests.

## Outreach

- **Gmail.** Settings connects the recruiter's own Gmail through Google's consent screen, with
  the `gmail.send` and `gmail.readonly` scopes. `GET /api/connections/gmail/start` answers the
  consent URL; Google sends the browser back to the web app's `/connect/gmail`, which posts the
  code and state to `POST /api/connections/gmail/callback` with the recruiter's sign-in. The API
  checks that the signed-in recruiter started the flow (so a consent link someone else started
  can't attach their Gmail to another account), seals the refresh token, and the page goes back
  with `?gmail=connected`, `denied` or `failed`. Register `{APP_URL}/connect/gmail` as an
  authorised redirect URI on the OAuth client. When Google stops honouring the grant, the connection is marked `failed`
  and a notice with Reconnect Gmail appears; connecting again resolves it and sends what was
  waiting. The read scope is restricted, so until Google verifies the app it works for up to
  100 named test users.
- **The Writer and the write job.** Approving a candidate is all it takes: the worker's write
  job picks them up on its next tick and runs the Writer, which finds a work email with
  Findymail when there's none, verifies it with MillionVerifier, and drafts the intro for the
  first step of the brief's sequence. With no usable address it writes a LinkedIn note instead.
  When the intro has gone, the next step is drafted for its day (approved straight away under
  `intro_only`). A draft that couldn't be written posts a notice with Draft again.
- **The draft card.** `draft:message:<id>` shows the message, its step, where it goes from and
  to, and `problem`: why it couldn't go as things stand. It takes `approve`, `edit` and
  `discard`, and for LinkedIn `copy_open` and `mark_sent`: Parley never sends on LinkedIn.
- **The send job.** The worker claims approved emails whose `due_at` has passed and runs the
  send checks (`api/app/checks.py`): the candidate's stage still allows it, the address and the
  LinkedIn URL aren't blocked, the person wasn't contacted from another search in the last 90
  days, today's emails are under the daily limit, it isn't quiet hours, and Gmail is connected.
  A failing check either fails the message with the reason or moves it to when it can go. The
  address is verified again when it hasn't been checked in 30 days. Every email carries the
  footer with the recruiter's postal address and an unsubscribe link.
- **Unsubscribe and the block list.** `GET /u/{token}` (and `POST`, for mail clients'
  one-click unsubscribe) blocks the address and the LinkedIn profile, declines the person in
  every search and stops anything still waiting to go to them. `GET`, `POST` and `DELETE
  /api/blocks` manage the list; rows from an unsubscribe or a bounce can't be removed.

With `FAKE_PROVIDERS=true`, Gmail, Findymail and MillionVerifier are in-process fakes too
(`api/app/providers/fake_outreach.py`). The Gmail start route points straight at the callback
with the code `fake-gmail-ok`, and the mailbox is the recruiter's own address; changing the code
to one containing `revoked` connects a grant that every send then refuses, `unreachable` one
that fails as if Gmail were down, `bad` one the exchange refuses, and `noscope` one missing the
send permission. Findymail finds `first.last@<company>.example` except at a company whose name
contains `Stealth`, and MillionVerifier calls an address containing `invalid` invalid and one
containing `catchall` risky. `GET /api/dev/outbox` (signed in, development issuer only) lists
what was sent for the recruiter, rendered as Gmail got it, so a spec can read the unsubscribe
link and follow it.

## Replies and What needs you

- **The mail job.** Every two minutes (`MAIL_POLL_SECONDS`) the worker reads each connected
  Gmail from where it last stopped, through Gmail's history (`api/app/mail.py`). A message on
  the thread of an email Parley sent, or naming one of Parley's Message-IDs, is a reply: it's
  recorded once (Gmail's id is the message's `external_id`, unique per recruiter), the
  follow-ups still waiting are discarded, and the candidate moves to `replied`. An automatic
  answer (out of office) is noted but isn't a reply. A delivery-status bounce or a spam
  complaint blocks the address, declines the person, fails what's still waiting to them and
  posts a notice, but only when it names an email Parley sent or arrives on that email's
  thread, and only for addresses Parley wrote to. Other mail is left alone. The first sync, and one after Gmail's history has
  expired, catches up on the last week of Parley's own threads.
- **The reply job.** Each recorded reply is read once (`api/app/agents/answer.py`): a structured
  request at effort `low` classifies it (interested, a question, not now, a decline, an
  opt-out) and checks it against the hand-off rules from Settings and the brief. An opt-out
  blocks and declines like an unsubscribe, a decline declines, a hand-off rule hands the person
  to the recruiter, and interest moves them to `interested`. For the rest, the Writer drafts an
  answer and posts it on a reply card in the search's conversation. Nothing is sent: the answer
  waits for the recruiter. A reply that can't be read gets a notice with Read again, and so does
  one whose run fails for any other reason. A read that never finished (the worker restarted
  mid-run) is tried again after 15 minutes. Replies are taken in turns across recruiters, and a
  search out of today's token allowance leaves its replies until midnight in the recruiter's
  time zone.
- **LinkedIn replies.** Parley can't read LinkedIn, so the recruiter pastes a reply in from the
  candidate's conversation ("Add a reply from LinkedIn", the person card's `log_reply`). It's
  handled like an email reply: the follow-ups stop, the person moves to `replied`, and the reply
  job drafts a LinkedIn answer, which the recruiter copies, sends on LinkedIn and marks sent.
- **The reply card.** `reply:message:<id>` (the candidate's message) shows the reply, what
  Parley read in it, the hand-off rule it matched and the answer. It takes `send_answer` (with
  optional new text; the worker sends it on the reply's thread after the send checks),
  `edit_answer`, `take_over` (the person moves to `handed_off` and Parley stops answering) and
  `not_now` (closed without an answer).
- **What needs you.** `GET /api/needs[?search=]` groups replies to answer, proposed people,
  drafts to approve, people handed over and unresolved notices, each with its card data. The
  sidebar's count per search is the same total.

With `FAKE_PROVIDERS=true`, each connected address has a fake mailbox in the storage folder.
`POST /api/dev/gmail/inbox {kind, candidate_id?, catch_up?}` (signed in, development issuer
only) delivers a candidate's `reply` (or `auto_reply`), a `bounce` or a `complaint` about the
last email sent to them, or an `unrelated` email, and reads the mailbox straight away; the worker
reads the reply and drafts the answer on its next tick. With `catch_up` that read catches up on
the last week instead, as after Gmail's history expired, so a spec can check that what's listed
again isn't recorded twice.

## Today and Ground rules

- **The morning summary.** Once a recruiter's `brief_at` (07:00 by default) has passed in their
  time zone, the worker's brief job runs the Planner at effort `high` on the facts of the
  morning (`api/app/morning.py`): what's waiting on them, yesterday's sends and replies, the
  funnel and each open search. It writes two sentences into the Today conversation with the
  `needs` card and the `stats` card. A recruiter is due only when they have a search still open
  that existed before this morning's time, so someone who signs up at noon gets their first
  summary the next morning. When the model can't be used (an error, a limit, or the Today
  conversation's allowance is spent), the summary is written from the facts alone, so Today
  always has one.
- **Today.** `GET /api/today` answers what the start page needs: the recruiter's first name,
  this morning's summary (or null before it's written), how much is waiting, the keys of the
  needs and stats cards, whether they have open searches, and `started`, which turns true once
  they've written in the Today conversation today. Asking "what needs me?" or "how's it going?"
  in any conversation shows the needs or stats card.
- **Cards.** `needs:user:<id>[:<search id>]` counts the five groups of What needs you with one
  line each ("For Priya, Marcus and Elena") and the key of each group's first item; its `open`
  action checks ownership and leaves navigation to the web app. `stats:search:<id>` and
  `stats:user:<id>` show the funnel (sourced, qualified, contacted, replied, interested, handed
  off), the reply rate and replies and sends per day for the last 12 days; the recruiter's card
  adds a row per open search. Every card type in the plan is now built.
- **Ground rules.** The rules themselves are `GET` and `PUT /api/settings`, the block list is
  `/api/blocks` and Gmail is `/api/connections`. `GET /api/settings/usage` adds emails sent
  today against the daily limit and when quiet hours end, if it's quiet now. `GET
  /api/log?decisions=true` lists the recent decisions (approvals, skips, sends, discards, plan
  and rule changes, the block list, connections, sends held back or moved, opt-outs and
  bounces), and every log entry now carries `who` and `text` in plain words, with `why` when
  one was recorded.

`POST /api/dev/brief` (signed in, development issuer only) writes the signed-in recruiter's
summary now, whatever the time, so a spec can see it without waiting for the morning. The demo
accounts with an open search are seeded with this morning's summary already written, so Today
looks the same whatever time `make seed` or `make e2e` runs.

## The eval set

`make eval` runs the eval set in `api/evals/` against Claude, by hand, before any change to a
prompt, the model or an effort level. It has ten job descriptions, fifty profiles with a
recruiter's yes, no or maybe, and twenty replies with the intent and hand-off rule they should
get. It reports four things through the same code the app runs: whether each parsed brief has
the title, location, terms, rubric, bar and salary it should; how often proposed (fit at or
above the bar) agrees with the recruiter, with Cohen's kappa; whether the Writer's intros are
short, name the person, mention something specific, stay off pay when the brief has no salary,
avoid em dashes and ask a question; and how many replies get the right intent and hand-off.
Drafting runs in a throwaway `parley_eval_test` database with the email providers faked. The
summary is printed and the full results go to `api/evals/results/`.

The profiles, replies and judgements in the set are invented stand-ins, so for now scoring
agreement and kappa measure Claude against our guess, not a recruiter's. They should be replaced
with a pilot recruiter's own judgements, each entry marked `"judged_by": "recruiter"`; until every
entry is, the summary ends with a line saying how many are stand-ins. `make eval ARGS="--llm fake"` runs
the harness without calling Claude, which is what the backend tests do.

## Logs and errors

The API and the worker log to stdout. With `LOG_FORMAT=json` (the default in production) each
line is one JSON object with the time, level, logger, message, process, the request's id and the
signed-in recruiter's id, and any extra fields. Every API request gets an id (the caller's
`X-Request-ID` when it's a sensible value) that comes back in the `X-Request-ID` header and
appears on each log line for that request, and one `request` line records the route, status and
duration. An unhandled error answers 500 with `{"detail": {"code": "internal_error", ...},
"request_id": ...}` so the recruiter can quote the id. With `SENTRY_DSN` set, errors and
uncaught exceptions also go to Sentry, without request bodies, cookies, user details or local
variables; without it nothing leaves the process, and production warns at startup.

## Checks

[`.docs/testing.md`](.docs/testing.md) is the guide to testing Parley: the tiers, how to run each
and what each costs, the flow map with the spec that proves each recruiter flow, coverage, the
workflow histories, and how the live tier stays away from real people. Start with `make doctor`
to check the local stack, `make dev` to run it, and `make confirm` before calling something done.

The checks come in tiers. Each has one make target and, for the free ones, one CI job:

```sh
make doctor           # 0. the local stack, in seconds
make check            # 1. lint, typecheck and the generated API schema on both sides
make test             # 2. pytest against Postgres (needs make up), then Vitest, with coverage
make test-workflows   # 3. the workflow tests, the resilience cases and the history replay
make test-migrations  # 4. alembic check, a round trip and upgrades over seeded data
make image-check      # 5. build and boot the production image, and check the web bundle
make e2e              # 6. Playwright against the real API, worker and Postgres, on fakes
make confirm          # 0 to 6 in order, stopping at the first failure
```

Run `make confirm` before calling something done. `make test` also runs the workflow tests,
with everything else; `make test-workflows` runs them on their own.

`make hosted-check URL=https://parley-web-ne1w.onrender.com` (tier 8) smokes the deployed app
through its own screens: the public site, a throwaway sign-up on Neon Auth's `main` branch, a
search's plan drafted but never started, then Delete account. It needs the neon CLI signed in.
`.docs/testing.md` says how to run it against a local production build instead.

`make test` measures branch coverage on both sides and fails below a floor a point under the
measured totals (`api/pyproject.toml` and `web/vite.config.ts`).

```sh
make lint         # ruff check and format check, ESLint
make typecheck    # mypy strict, tsc --noEmit
make schema-check # fail if web/src/lib/api/schema.d.ts is stale, without rewriting it
make gen-api      # regenerate web/src/lib/api/schema.d.ts from the API's OpenAPI schema
make e2e-live     # one recruiter's journey on the real model and People Data Labs, by hand
make eval         # the eval set against Claude, by hand (ARGS="--llm fake" for a dry run)
```

The backend tests run against a real Postgres, in a database of their own for each run
(`parley_run{pid}_test`), built from the migrations at the start and dropped at the end, so two
runs at once don't share tables. The workflow tests run on Temporal's time-skipping test server,
which the first run downloads. A test also checks that
`app/tables.py` still matches the migrations, and a recruiter isolation harness walks every API
route: each private route must refuse a request without a valid token, and each route that takes
an id must answer 404 for another recruiter's ids. Tests sign in with tokens from the development
issuer, so none of them call Neon. They never call Anthropic, Google or any other external
service either: provider keys are blanked in the test setup, so a local `.env` can't reach a live
service.

### Workflow histories

`make test-workflows` replays the histories in `api/tests/workflows/histories/` against the
current workflow code, so a change that would break a search, sequence or mailbox watch already
running fails there first. When that break is intended, guard the change with
`workflow.patched` before running `make record-histories`. `.docs/testing.md` (Workflows) says
when a change needs a patch and when to refresh the histories.

## End-to-end tests

`make e2e` runs the Playwright specs in `web/e2e/` against the real stack. It rebuilds a
`parley_e2e_test` database from the migrations and seeds the demo accounts, starts the API on
port 8033 with the development issuer, the scripted FakeLLM and fake providers, starts the
Temporal worker in its own `e2e` namespace with `TIME_SCALE=14400`, and then runs Playwright,
which serves the web app on 8034 with `VITE_AUTH_PROVIDER=dev` and a second copy on 8035 with
the production sign-in screens. The API runs with `AUTH_STAND_IN=true`, so those screens sign up,
sign in with a password or a code, reset a password and continue with Google against the API's
real `/api/auth` routes, backed by an in-memory stand-in for Neon Auth: every code is `000000`,
and Google is a page the API serves with Approve and Cancel. `scripts/e2e.sh` sets
`TRUSTED_ORIGINS` to the 8035 origin, because it isn't APP_URL's. The specs for it are in
`web/e2e/neon/`; nothing calls Neon.
Specs can ask `POST /api/dev/accounts {stage}` for a fresh account at any demo stage, so specs
running in parallel never share rows. Server logs go to `.e2e/`.

The web ports are fixed, so stop `make web` before running it. `make e2e ARGS="e2e/shell.spec.ts"`
runs one spec, and `make e2e-stack` starts only the API and the worker, for
`npx playwright test --ui`.

### The live suite

`make e2e-live` runs `web/e2e/live/` on the same stack, but with the real model and the real
People Data Labs. It reads `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` and `PDL_API_KEY` from `.env`,
uses `LLM=anthropic` unless `LLM` names another provider, and keeps Gmail, Findymail and
MillionVerifier fake (`FAKE_PROVIDERS=gmail,findymail,millionverifier`), so every address is
invented and every email lands in the fake mailbox. Waits are scaled by 60 rather than 14400, so
a running search doesn't start a new sourcing round every few seconds.

The spec walks one new recruiter through their first search, in order: connecting Gmail and
setting the footer in Settings, pasting a job description, changing the plan in chat, a sourcing
round on PDL with the scores and evidence on the person sheet, approving someone, the Writer's
intro and a rewrite from chat, sending it, a question and then interest in reply, the morning
brief, People, Activity and Ground rules, and pausing, resuming and closing the search from chat.
The model words things differently on every run, so the checks are on what it did (the plan's
fields, the rules it set, the drafts, decisions and stages), not on its sentences.

A run takes about three minutes and costs model tokens and up to 10 PDL credits (the free plan
has 100 a month), so it isn't part of `make e2e` or the push CI; `.github/workflows/live.yml`
runs it on demand and, when the `LIVE_E2E_NIGHTLY` variable is `true`, nightly. Before it starts
anything it asks PDL what's left this month (`api/app/pdl_credits.py`, a check PDL doesn't bill)
and refuses to run on fewer than 20 credits in the search or enrichment pool.
`make e2e-live ARGS="--headed"` shows the browser.

**The live Gmail step** is opt-in. After a whole journey passes, `api/app/live_gmail.py` takes
the intro the journey approved and sent on the fake Gmail, renders it the way a real send does,
addresses it to `LIVE_TEST_INBOX` instead of the person, sends it through real Gmail, and waits
up to ten minutes for the reply on that thread. Every send goes through `InboxOnly`, which reads
the finished message's To, Cc and Bcc headers and refuses anything but that one address before
Gmail is called. It needs four values in `.env` (or the Actions secrets):

- `LIVE_TEST_INBOX`: an address you own, other than the sending mailbox;
- `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`: the Google OAuth client;
- `LIVE_GMAIL_REFRESH_TOKEN`: a refresh token from that client for the sending mailbox, with the
  `gmail.send` and `gmail.readonly` scopes.

Reply to the email by hand while the step waits, or turn on a vacation responder on the inbox
(an automatic reply counts, and the step says it was one). Without the four values the step
prints that it's skipped and which are missing, and the run still passes.

## CI

Three workflows in `.github/workflows/`, all checked with
[actionlint](https://github.com/rhysd/actionlint)
(`docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:latest`):

- **`ci.yml`** runs on every push and pull request, one job per free tier: `static-api`,
  `static-web` (with a production build), `schema`, `unit-api`, `unit-web`, `workflows`,
  `migrations`, `image` and `e2e`. Each job's last step is the make target you'd run locally.
  Postgres and Temporal come from `docker-compose.yml`, as they do locally. A newer push to the
  same branch cancels the run it replaces. uv, npm and Playwright's browsers are cached, and a
  failed `e2e` job uploads the Playwright report, traces and server logs. No job reaches a live
  service.
- **`live.yml`** is tier 7, started by hand or nightly: the live journey, `smoke-llm`, `eval`
  and `neon-check`. It reads `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `PDL_API_KEY` and
  `NEON_API_KEY` from the repository's Actions secrets, and a job whose secrets are missing is
  skipped with a notice rather than failing. Gmail, Findymail and MillionVerifier stay fake. The
  live journey spends up to 10 PDL credits a run against a free plan of 100 a month, so the
  nightly run includes it only when the repository variable `LIVE_E2E_NIGHTLY` is `true`.
- **`flake.yml`** runs nightly: the e2e suite with `--repeat-each=3 --retries=0`, and the
  workflow tests three times. `scripts/flake_report.py` lists any test that both passed and
  failed (or failed every time) in the job summary and fails the job.

## Database migrations

```sh
make migrate                 # alembic upgrade head
make revision m="add table"  # autogenerate a migration from app/tables.py
```
