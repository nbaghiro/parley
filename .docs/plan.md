# Parley: implementation plan

Final version, 2026-11-27. This plan is for a new repository, `parley`, built for one recruiter
working alone. It replaces the earlier drafts of this file. Section 13 marks what has been built.

## 1. Settled decisions

| Area | Decision |
|---|---|
| User | One recruiter per sign-up. No organizations, teams or roles in the MVP. |
| Layout | Parley Focus (`.docs/design/d2-parley-focus.html`): a 232px sidebar, one 720px conversation column, cards in the thread, and context in a slide-over only when asked for. |
| Colour and type | From Iteration A (`.docs/design/d8-parley-topbar.html`): Newsreader for Parley's prose, Geist for the interface, Geist Mono for figures; light and dark themes (section 3). |
| Start page | Today opens on a centered prompt ("What should we work on, Avery?") with a two-sentence morning summary and what needs you. Sending anything turns the page into the Today conversation, with the composer at the bottom. |
| Channels | Email from the recruiter's Gmail. LinkedIn through the recruiter's own LinkedIn: Parley drafts, the recruiter sends. No automated LinkedIn sending. |
| Market | Canada and the US, English. |
| Data | Seven tables (section 4): `user`, `connection`, `search`, `candidate`, `message`, `log`, `block`. |
| Agents | One assistant called Parley with three roles (Planner, Sourcer, Writer) on our own loop over the Claude Messages API, `claude-opus-5-5`. |
| Stack | FastAPI, SQLAlchemy, Postgres 18, React, Vite, Tailwind. One API process, one worker process, one database. |

## 2. The loop the MVP has to make work

1. **Plan.** The recruiter pastes or attaches a job description. The Planner replies with a
   `plan` card. The recruiter edits it in chat or on the card, then starts the search.
2. **Candidates.** The recruiter adds people from LinkedIn (pasted profile text, the profile PDF
   LinkedIn generates, or a Recruiter export), and the Sourcer can search People Data Labs or
   Apollo on the recruiter's own key. Each candidate is scored against the rubric, with reasons.
3. **Approve and draft.** The recruiter approves people from a `people` card. Parley finds and
   verifies a work email and the Writer drafts the intro.
4. **Send.** The recruiter approves the `draft` card. The worker sends it from Gmail after the
   checks pass, and follow-ups go out on schedule.
5. **Replies.** A reply stops the follow-ups. The Writer classifies it and drafts an answer in a
   `reply` card. The recruiter sends it, edits it, or takes over.

The MVP is done when a recruiter can run that loop on a real role without leaving Parley except
to send LinkedIn notes.

## 3. Design system

### 3.1 Tokens

Defined as CSS variables on `[data-theme]` and mapped into Tailwind's theme.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#ffffff` | `#131416` | Page |
| `--side` | `#f8f8f7` | `#0f1012` | Sidebar |
| `--card` | `#ffffff` | `#1b1c1f` | Cards, composer |
| `--soft` | `#f5f5f4` | `#202125` | Hover, chips |
| `--soft2` | `#ececea` | `#2a2b30` | Tracks, pressed |
| `--ink` | `#1b1b1a` | `#ececee` | Text |
| `--mute` | `#6b6b68` | `#a1a3a9` | Secondary text |
| `--faint` | `#9a9a96` | `#6f7178` | Timestamps, labels |
| `--line` | `#e9e9e6` | `#26272b` | Borders |
| `--line2` | `#dededa` | `#34353b` | Stronger borders |
| `--pri` / `--pri-ink` | `#1b1b1a` / `#ffffff` | `#ececee` / `#131416` | Primary buttons |
| `--acc` / `--acc-soft` | `#4a5d78` / `#eef1f5` | `#a3b3cb` / `#222934` | Scores, links, selection |
| `--hl` / `--hl-line` / `--hl-ink` | `#fbf3dc` / `#efdfae` / `#6b4f00` | `#3a321c` / `#5a4b22` / `#f1d88f` | Anything waiting on the recruiter |
| `--good` / `--warn` / `--bad` | `#2d7a4f` / `#a5660a` / `#b64330` | `#6fcf97` / `#e9b45c` / `#f08a75` | Status |

Amber (`--hl`) is used only for things that need the recruiter. Everything else stays neutral.

### 3.2 Type and layout

- **Fonts:** Newsreader (400, 500, 600, italic) for Parley's messages and headings, Geist
  (400 to 700) for the interface, Geist Mono for numbers and times. Self-hosted through
  `@fontsource` packages rather than loaded from Google at runtime.
- **Sizes:** interface 14px, Parley's prose 17px with 1.6 line height, the Today question 44px.
- **Layout:** sidebar 232px (collapsible to 60px), conversation column 720px centered, composer
  floating at the bottom of the column, context slide-over 384px from the right, candidate sheet
  560px from the right.
- **Motion:** new messages fade up over 200ms; nothing else animates. Respect
  `prefers-reduced-motion`.

### 3.3 Components

Built in `web/src/ui` with Radix primitives where behaviour is involved (dialog, popover,
dropdown, tooltip).

| Component | Notes |
|---|---|
| `Sidebar` | Logo, New search (N), Today, Needs you with count, Searches list with counts, Ground rules, recruiter footer |
| `TopBar` | Context chip (search name, autonomy, "7 need you"), actions on the right |
| `Thread` | Day dividers, `RecruiterBubble`, `ParleyMessage` (mark, role, time, prose, cards) |
| `Composer` | Auto-growing textarea, attach button, autonomy line, send; suggestion chips above |
| `ContextPanel` | Slide-over for "About this search" and a candidate's details |
| `Sheet` | Candidate sheet over the thread |
| `Card` + parts | Header, rows, footer, `need` variant with amber edge |
| `Avatar`, `FitScore` (bar + number), `Pill`, `Button` (primary, default, ghost; sm), `Checkbox`, `Kbd`, `Spark` (inline trend) |

A development-only route, `/dev/cards`, renders every card from fixtures in both themes. It is
the visual test bed and the reference for review.

## 4. Data model

### 4.1 Schema

Postgres 18 (built-in `uuidv7()`), with the `citext` extension. This is the schema after
migration 0002 (M1a): sign-in belongs to Neon Auth, so `user` has no password, verification or
session columns, and a row is found by `auth_id`.

```sql
create extension if not exists citext;

create table "user" (     -- "user" is reserved in Postgres; SQLAlchemy quotes it automatically
  id            uuid primary key default uuidv7(),
  auth_id       text not null unique,   -- the Neon Auth user id (the token's `sub`); no foreign key
  email         citext not null,        -- copied from the token on each request; not unique
  name          text not null,
  rules         jsonb not null default '{}',
  created_at    timestamptz not null default now()
);

create table connection (
  id           uuid primary key default uuidv7(),
  user_id      uuid not null references "user" on delete cascade,
  provider     text not null check (provider in ('gmail','pdl','apollo','findymail','millionverifier')),
  handle       text not null,
  secret       bytea not null,
  status       text not null default 'ok' check (status in ('ok','failed')),
  created_at   timestamptz not null default now(),
  unique (user_id, provider)
);

create table search (
  id             uuid primary key default uuidv7(),
  user_id        uuid not null references "user" on delete cascade,
  title          text not null,
  brief          jsonb not null default '{}',
  status         text not null default 'draft' check (status in ('draft','live','paused','closed')),
  next_source_at timestamptz,
  created_at     timestamptz not null default now()
);
create index on search (next_source_at) where status = 'live';

create table candidate (
  id         uuid primary key default uuidv7(),
  search_id  uuid not null references search on delete cascade,
  name       text not null,
  email      citext,
  linkedin   text,
  profile    jsonb not null default '{}',
  origin     jsonb not null,
  verdicts   jsonb not null default '[]',
  stage      text not null default 'new' check (stage in
             ('new','approved','skipped','contacted','replied','interested','declined','handed_off')),
  created_at timestamptz not null default now(),
  unique (search_id, linkedin),
  unique (search_id, email)
);
create index on candidate (email);
create index on candidate (linkedin);

create table message (
  id           uuid primary key default uuidv7(),
  user_id      uuid not null references "user" on delete cascade,
  search_id    uuid references search on delete cascade,
  candidate_id uuid references candidate on delete cascade,
  channel      text not null check (channel in ('chat','email','linkedin')),
  speaker      text not null check (speaker in ('user','planner','sourcer','writer','candidate')),
  subject      text,
  body         text not null default '',
  cards        jsonb not null default '[]',
  status       text check (status in ('draft','approved','sent','failed')),
  intent       text check (intent in ('interested','question','not_now','decline','opt_out')),
  external_id  text,
  thread_id    text,
  due_at       timestamptz,
  sent_at      timestamptz,
  created_at   timestamptz not null default now()
);
create unique index on message (user_id, external_id) where external_id is not null;
create index on message (due_at) where status = 'approved';
create index on message (search_id, created_at);
create index on message (candidate_id, created_at);
create index on message (user_id, thread_id) where thread_id is not null;

create table log (
  id           uuid primary key default uuidv7(),
  user_id      uuid not null references "user" on delete cascade,
  run_id       uuid,
  actor        text not null,
  verb         text not null,
  subject      text not null,
  data         jsonb not null default '{}',
  created_at   timestamptz not null default now()
);
create index on log (user_id, created_at);
create index on log (subject, created_at);
create index on log (run_id) where run_id is not null;

create table block (
  id           uuid primary key default uuidv7(),
  user_id      uuid references "user" on delete cascade,
  value        citext not null,
  reason       text not null check (reason in ('opt_out','bounce','complaint','manual')),
  created_at   timestamptz not null default now()
);
create unique index on block (user_id, value) where user_id is not null;
create unique index on block (value) where user_id is null;
```

### 4.2 JSON shapes

These are Pydantic models in `api/app/shapes.py`, validated on write.

**`user.rules`**
```json
{
  "approval": "every_message",
  "daily_limit": 40,
  "quiet_hours": {"from": "19:00", "to": "08:00", "tz": "America/Toronto"},
  "handoff": ["asks about pay", "asks to speak to a person", "wants to reschedule"],
  "footer": {"name": "Avery Chen", "address": "100 King St W, Toronto ON"},
  "brief_at": "07:00"
}
```
`approval` is `every_message` (approve every send) or `intro_only` (follow-ups to an approved
candidate send on schedule).

**`search.brief`** (each section is `{"value": ..., "by": "user" | "planner", "at": iso}`)
```json
{
  "role":      {"value": {"title": "", "company": "", "location": "", "level": "", "salary": ""}},
  "objective": {"value": "Hire one senior engineer who has built payments systems..."},
  "criteria":  {"value": {"must": [], "nice": [], "titles": [], "companies": [], "locations": [], "exclude": []}},
  "rubric":    {"value": [{"line": "Payments domain", "detail": "", "weight": 30}]},
  "line":      {"value": 80},
  "sequence":  {"value": [{"day": 0, "channel": "email", "label": "Intro"}, {"day": 3, "channel": "linkedin", "label": "Note"}]},
  "handoff":   {"value": []},
  "source":    {"value": {"kind": "paste", "text": "...", "file": null}}
}
```

**`candidate.profile`**: `{title, company, location, years, summary, skills[], career: [{from, to, title, company, detail}]}`

**`candidate.origin`**: `{kind: "paste" | "pdf" | "export" | "pdl" | "apollo", fetched_at, provider_id?, basis: "legitimate_interest"}`

**`candidate.verdicts`**: `[{line, result: "met" | "partial" | "missed", evidence}]`

**`message.cards`**: `[{type, ref}]`

### 4.3 Derived, not stored

| Value | Computed from |
|---|---|
| Fit score | `verdicts` weighted by `brief.rubric` (met 1, partial 0.5, missed 0), 0 to 100 |
| Proposed | `stage = 'new'` and score at or above `brief.line` |
| Sequence step, next follow-up | sent outbound messages for the candidate against `brief.sequence` |
| Last touch | latest `sent_at` for the candidate |
| Email status (`reach.email_status`) | `missing` without an email, `found` with one; from M4, the latest `email.verified` log row on the candidate (`verified`, `risky` or `invalid`) while it is for the address the candidate still has |
| What needs you | proposed candidates, draft messages, replies with an answer waiting, handed-off candidates, `notice` log rows not yet resolved |
| Funnel, reply rate, trends | counts over `candidate` and `message` |
| Sends today | outbound messages with `sent_at` today in the recruiter's time zone |
| Recently contacted | another candidate of this recruiter with the same email or LinkedIn and an outbound message sent in the last 90 days |

`candidate.stage` changes only through `set_stage(candidate, new, actor, why)`, which writes the
log row in the same transaction. The moves it allows are a table in code (`stage.MOVES`), not a
column:

| From | To |
|---|---|
| new | approved, skipped, declined |
| approved | new, skipped, contacted, declined |
| skipped | new, approved, declined |
| contacted | replied, interested, handed_off, declined |
| replied | contacted, interested, handed_off, declined |
| interested | handed_off, declined |
| handed_off | declined |
| declined | nothing (final) |

## 5. Cards

Each card type has a Pydantic model (`api/app/cards/<type>.py`), a loader that builds it from a
reference, a list of actions, and one React component (`web/src/cards/<Type>Card.tsx`).

| Card | Ref | Data | Actions |
|---|---|---|---|
| `plan` | search | title, status, every brief section with `by` and `at` | `edit_section`, `start` |
| `people` | search + `filter` + `limit` | total, rows: candidate id, name, title, company, years, location, fit, one-line reason, reach | `approve`, `skip`, `undo`, `open` |
| `person` | candidate | profile, fit, stage, verdicts, career, reach (email, `email_status`, LinkedIn), origin | `approve`, `skip`, `undo`; from M5 `resolve` (a hand-off is done) and `log_reply {body}` (a reply they sent on LinkedIn, pasted in by the recruiter) |
| `draft` | message | candidate (id, name, fit), channel, from address, subject, body, status, `due_at` | `approve`, `edit`, `discard`; LinkedIn: `copy_open`, `mark_sent` |
| `reply` | message | candidate, channel, received at, body, intent, a one-line summary, the answer draft | `send_answer`, `edit_answer`, `take_over`, `not_now` |
| `needs` | user | counts and one line each for people, drafts, replies, changes, checks | `open` |
| `stats` | search or user | funnel, reply rate, 12-day trend | none |
| `notice` | log row | level, text, the fix | the fix (for example `reconnect_gmail`) |
| `file` | upload key | name, pages, first lines | `open` |

**Rules:**

- A `show_*` agent tool adds `{type, ref}` to the message's `cards`. The tool checks the ref
  belongs to the recruiter.
- `GET /api/cards?ref=...&ref=...` returns the current data for each ref.
- `POST /api/act` takes `{verb, ref, args}`, runs the action in one transaction, writes a log row
  and returns the refreshed card. Actions are plain functions; agents call the same functions
  through their tools.
- The web app renders cards with a registry keyed on `type`. An unknown type renders as a link.
- The people card's `open` is navigation: the web opens the candidate sheet itself (a name
  click, Enter or O) and the sheet's `GET /api/cards` checks the person belongs to the
  recruiter, so the web never posts `open`. The verb stays in the API for agents and other
  clients, which get the same ownership check without loading the person.
- The same components appear in the thread, on Today, on Needs you and in the sheet.

## 6. API

All routes are under `/api` and need `Authorization: Bearer <jwt>`, a Neon Auth token (section
10), except health, the dev routes and unsubscribe. The Gmail OAuth callback is bearer-authenticated
too: Google returns to the web app, which posts the code with the recruiter's token. There are no auth routes of
our own: sign-up, sign-in, one-time codes, Google and sign-out happen in the web app against Neon
Auth, and the API creates the `user` row on the first request a verified token makes.

```
GET    /api/health                 API and database status (public)
GET    /api/me                     user, rules, connections summary

GET    /api/dev/jwks.json          the dev issuer's public key        (only with AUTH_DEV_ISSUER=true)
POST   /api/dev/token              {email, name, verified?} -> {token} (only with AUTH_DEV_ISSUER=true)
GET    /api/dev/accounts           the demo accounts                  (only with AUTH_DEV_ISSUER=true)
POST   /api/dev/accounts           {stage} -> a new account at that demo stage, with a token

GET    /api/searches               sidebar list: id, title, status, needs count
POST   /api/searches               {title?}  creates a draft
GET    /api/searches/{id}          search with brief
PATCH  /api/searches/{id}          {status}: to live runs the plan card's start checks; pause
                                   only from live; close from any open status; never back to
                                   draft; a closed search stays closed (409 action_refused)

GET    /api/messages?search={id}&before={cursor}     thread page (chat channel)
GET    /api/messages?today=1                         Today thread
GET    /api/today                  what Today opens on: summary, started, brief time, card keys,
                                   all in the recruiter's time zone
GET    /api/messages?candidate={id}                  email and LinkedIn history
POST   /api/messages               {search_id?, body, files?}  -> text/event-stream

GET    /api/cards?ref=type:id[:args]                 card data
POST   /api/act                    {verb, ref, args} -> card
GET    /api/needs                  everything waiting, grouped

POST   /api/files                  multipart; returns {key, name, pages, text}
GET    /api/settings  PUT /api/settings              rules
GET    /api/settings/usage         emails sent today against the daily limit, quiet hours now
GET    /api/connections  PUT /api/connections/{provider}   {key}   DELETE /api/connections/{provider}
GET    /api/connections/gmail/start   POST /api/connections/gmail/callback   {state, code, error}
GET    /api/blocks  POST /api/blocks  DELETE /api/blocks/{id}
GET    /api/log?subject=&before=&decisions=   activity, each row worded (who, text, why)
GET    /u/{token}                  unsubscribe (public)
```

**Chat stream events** (`POST /api/messages`):

```
event: message   data: {"id": "...", "speaker": "planner"}
event: text      data: {"delta": "I read the description"}
event: card      data: {"type": "plan", "ref": "search:..."}
event: status    data: {"text": "Scoring 38 people"}
event: done      data: {"id": "..."}
event: error     data: {"text": "..."}
```

Types for the web app are generated from the OpenAPI schema with `openapi-typescript`.

## 7. Agents

### 7.1 Runtime

`api/app/agents/runtime.py`, ported from Sourcewell's `core/runtime.py`:

- One loop over `client.messages.stream(...)` with our tools. Each turn's tool calls run, their
  results go back in one user message, and the loop continues until the model stops.
- Limits per run: 12 steps, 50k tokens, 90 seconds. A daily token cap per search; when hit, the
  search pauses agent work and a `notice` explains why.
- Every step is written to `log` under one `run_id` (verb `run.step`, with tool name, input
  summary, result summary and token usage).
- `FakeLLM` scripts turns and tool calls for tests. CI never calls the live API.

### 7.2 Claude settings

- Model `claude-opus-5-5` for every role, adaptive thinking, `effort` by task: `low` for reply
  classification and short chat answers, `medium` for scoring and drafting, `high` for writing
  the brief and the morning summary.
- Streaming for chat, with `eager_input_streaming` on tools and each tool input validated against
  its schema before it runs.
- Structured output (`output_config.format`) for brief parsing, scoring and classification.
- `tool_choice: auto` with `strict: true` tools. Opus 5.5 rejects forced tool choice.
- Prompt caching: tools and the role prompt first, unchanged between requests, then the brief,
  then the thread. Tests assert `cache_read_input_tokens` is non-zero on the second turn.
- Refusal fallbacks enabled (`fallbacks: "default"`), and `stop_reason` checked before reading
  content.
- Bulk scoring of a large import can use the Message Batches API at half price.

### 7.3 Roles and tools

| Role | Runs when | Tools |
|---|---|---|
| Planner | The recruiter sends a message; the morning summary | `read_brief`, `set_brief_section`, `start_search`, `read_candidates`, `read_thread`, `read_stats`, `show_plan`, `show_people`, `show_stats`, `show_needs`; from M4 `rewrite_draft`; from M5 `read_replies` and `rewrite_answer` |
| Sourcer | `next_source_at` on a live search; an import | `import_candidates`, `search_people`, `enrich_profile`, `score_candidate`, `show_people` |
| Writer | A candidate is approved; a reply arrives; the recruiter asks for a rewrite | `find_email`, `verify_email`, `draft_message`, `classify_reply`, `draft_answer`, `hand_off`, `show_draft`, `show_reply` |

There is no send tool. Approving a draft sets `status = 'approved'` and `due_at`, and the worker
sends it.

A recruiter's message always goes to the Planner, which can hand work to the other roles through
the same functions they use. The recruiter sees one assistant; the role appears in small type
next to "Parley".

Rewrites asked for in chat (M5): a sequence message goes back to the Writer through the write job
(`rewrite_draft`, a `draft.reset` row). An answer to a reply is rewritten there and then:
`rewrite_answer` runs the Writer inside the Planner's run with only `draft_answer` and
`show_reply`, and the new text goes through `replies.save_answer`, as the reply card's Edit does.
It only works on a reply in the search that's still open, has been read, and whose answer isn't
approved.

### 7.4 Prompts

`api/app/agents/prompts/` holds one file per role plus a shared base:

- **base:** who Parley is, the recruiter's rules, Canada and US only, the compliance rules (work
  email only, no protected characteristics in scoring, fit is an outreach priority and a person
  decides), and how to use cards (show, don't restate).
- **planner:** writing a brief from a job description, asking at most one question at a time,
  never editing a section the recruiter set without saying so.
- **sourcer:** scoring each rubric line from evidence in the profile only, and saying what's
  missing.
- **writer:** the recruiter's voice, short first messages with one specific reason, no claims the
  brief doesn't support, and the hand-off rules.

An eval set (section 12) is run by hand before any prompt or effort change.

## 8. Worker

`api/app/worker.py` runs as its own process. Each tick claims due rows with
`FOR UPDATE SKIP LOCKED`, so two workers never take the same row.

| Job | Picks up | Does |
|---|---|---|
| Send | `message` with `status = 'approved'` and `due_at <= now()` | Runs the send checks, sends through Gmail, sets `sent_at`, `external_id`, `thread_id`, moves the candidate to `contacted`, schedules the next follow-up as a draft (or approved, under `intro_only`) |
| Source | `search` with `status = 'live'` and `next_source_at <= now()` | Runs the Sourcer, then sets `next_source_at` to the next morning. While people from a large import are still unscored, it sets `next_source_at` back to now and the next ticks score them a batch at a time, without searching again, until none are left or the daily cap is hit |
| Mail | Each Gmail connection, every 2 minutes | Reads Gmail history since the last seen id (kept in the latest `mail.synced` log row), records replies on the matching `thread_id`, stops follow-ups, runs the Writer |
| Brief | Recruiters whose `brief_at` has passed today with no brief yet | Runs the Planner's morning summary into the Today thread |

**Send checks**, in order, each failure logged with its reason:

1. The message is approved and the candidate's stage still allows it.
2. The address and LinkedIn URL aren't on the block list (the recruiter's or platform-wide).
3. The candidate wasn't contacted from another search in the last 90 days.
4. Sends today are under `daily_limit`.
5. Now is outside quiet hours in the recruiter's time zone; otherwise `due_at` moves to the end of
   quiet hours.
6. The Gmail connection is `ok`.

Every outbound email gets the footer and an unsubscribe link. A bounce or an unsubscribe adds a
`block` row and moves the candidate to `declined`.

## 9. Integrations

| Service | Use | Key | Notes |
|---|---|---|---|
| Anthropic | All agent work | Platform | `ANTHROPIC_API_KEY` |
| Gmail API | Send and read replies | Recruiter OAuth | Scopes `gmail.send` and `gmail.readonly`. The read scope is restricted: unverified apps work for up to 100 named test users whose sign-in lasts seven days. Start Google's verification and the security assessment during M4. |
| Findymail | Find a work email | Platform | Its plans allow resale and embedding |
| MillionVerifier | Verify before sending | Platform | |
| People Data Labs | Search and profile enrichment | Recruiter's key | Optional |
| Apollo | Search | Recruiter's key | Optional |
| Neon Auth | Sign-up, sign-in, one-time codes, Google sign-in, and their mail | Platform | The `parley` Neon project: the `dev` branch for local work and tests, `main` for production |
| Object storage | Uploaded files | Platform | Local folder in development, S3-compatible bucket in production |

**Environment variables:** `DATABASE_URL`, `SECRET_KEY` (sealing and unsubscribe links),
`NEON_AUTH_URL` (API) and `VITE_NEON_AUTH_URL` (web), both public URLs, `AUTH_DEV_ISSUER` (tests,
e2e and local demos; refused in production), `ANTHROPIC_API_KEY`, `GOOGLE_CLIENT_ID`,
`GOOGLE_CLIENT_SECRET`, `FINDYMAIL_API_KEY`, `MILLIONVERIFIER_API_KEY`, `STORAGE_URL`, `APP_URL`,
`API_URL`. The web app also reads `VITE_AUTH_PROVIDER` (`dev` or `fake-neon` in development and
e2e; unset means Neon Auth).

## 10. Security and compliance

- Sign-in is Neon Auth. The API takes `Authorization: Bearer <jwt>` and verifies it against
  `{NEON_AUTH_URL}/.well-known/jwks.json` (EdDSA; `iss` and `aud` are the auth URL's origin; the
  key set is cached and refetched on an unknown `kid`). It requires `emailVerified`, then finds or
  creates the `user` row by `sub`. Anything else is a 401. No cookies, so no CSRF surface; CORS
  allows the web origin only.
- Passwords, verification, throttling and lockout belong to Neon Auth. With `AUTH_DEV_ISSUER=true`
  the API also trusts tokens signed by a local Ed25519 key, for tests and e2e; production refuses
  to start with it on.
- Provider keys and OAuth tokens sealed at rest; only the provider and status are ever returned.
- Every query is scoped by `user_id`, through the search where a row has no column of its
  own. A test walks every route with a second recruiter's ids and expects 404.
- Provenance on every candidate (`origin`), one block list across channels, work email only,
  unsubscribe in every email, the postal address in the footer (CAN-SPAM), and implied consent
  limited to work addresses (CASL).
- Scores use job-related evidence only and are presented as a priority for outreach, with the
  recruiter approving.
- Deleting the user deletes all rows (cascades) and uploaded files.

## 11. Repository and tooling

```
parley/
  api/
    app/
      main.py  settings.py  db.py  tables.py  shapes.py  auth.py  stage.py  checks.py  worker.py
      demo.py      the demo accounts at each stage (make seed, POST /api/dev/accounts)
      e2e.py       rebuilds and seeds the parley_e2e_test database for make e2e
      routes/      auth (GET /api/me), dev, searches, messages, cards, act, needs, files, settings, connections, blocks, log, unsubscribe
      cards/       plan, people, person, draft, reply, needs, stats, notice, file
      agents/      runtime.py, fake.py, roles.py, tools/, prompts/
      providers/   gmail.py, findymail.py, millionverifier.py, pdl.py, apollo.py, storage.py
      scoring.py   rubric weights, fit, proposed
      imports.py   profile text, LinkedIn PDF, Recruiter CSV
    migrations/
    tests/         unit/, integration/, agents/, fixtures/
    pyproject.toml
  web/
    src/
      app/         Shell (sidebar, top bar, routes), SessionProvider (the signed-in recruiter)
      ui/          tokens.css, components
      cards/       one component per card, registry.ts
      thread/      Thread, ParleyMessage, Composer, stream.ts
      screens/     Today, NewSearch, Search, Conversation, NeedsYou, GroundRules, Settings, auth
      lib/api/     schema.d.ts (generated), client.ts
      dev/         CardsGallery
    e2e/           Playwright against the real stack; neon/ for the production sign-in screens
    package.json
  scripts/e2e.sh       the e2e stack (make e2e, make e2e-stack)
  docker-compose.yml   postgres:18
  Makefile             up, api, worker, web, test, lint, typecheck, gen-api, e2e
  .github/workflows/ci.yml
  .docs/
```

- **Backend checks:** ruff (lint and format), mypy strict, pytest with a real Postgres.
- **Frontend checks:** `tsc --noEmit`, ESLint, Vitest for logic, Playwright for flows.
- **CI:** both sides on every push, Postgres as a service, no live provider or LLM calls.
- **Port from Sourcewell** (adapt to the new schema, keep the tests' intent): the agent runtime and
  `FakeLLM`, the PDL and Apollo adapters, secret sealing, inbound dedupe, the send governor. M1
  also ported the Resend mailer, password hashing, sealed sessions and throttles; M1a removed them
  in favour of Neon Auth, so they aren't ported again.

## 12. Testing

- **Unit:** fit and proposed, sequence step, what needs you, every send check, `set_stage`, each
  card loader and action, import parsers on real samples.
- **Integration:** every route against Postgres, recruiter isolation, provider adapters with
  `respx`, Gmail history parsing and reply matching, worker claiming.
- **Agents:** scripted `FakeLLM` runs per trigger, asserting the rows, log entries and cards they
  produce, and that no path sends without approval.
- **Eval set:** ten job descriptions and 50 anonymised profiles with a recruiter's own judgements.
  It checks brief quality, scoring agreement, draft quality and reply classification. Run by hand
  with `make eval` before changing prompts, models or effort.
- **End to end:** Playwright on a seeded recruiter with Gmail and providers faked: paste a job
  description, edit the plan, start, import, approve, send, receive a reply, answer, take over.
- **End-to-end coverage rule (from M1a on):** every product surface has Playwright coverage
  against the real API and a real Postgres, not route mocks: the marketing page, every auth path
  the dev adapter offers, every screen in the router, every card type and each of its actions, the
  candidate sheet, Settings and Ground rules, keyboard shortcuts, empty, loading and error states,
  and both themes where the screen follows the theme. `make e2e` starts a `parley_e2e_test`
  database, the API with `AUTH_DEV_ISSUER=true`, `FakeLLM` and fake Gmail, PDL, Apollo,
  Findymail and MillionVerifier, the worker, and the web with `VITE_AUTH_PROVIDER=dev`, plus a
  second copy on :8034 with `VITE_AUTH_PROVIDER=fake-neon` (a stand-in for Neon Auth behind the
  production sign-in screens, minting from the dev issuer; specs in `web/e2e/neon/`) and a
  third on :8035 with the real Neon Auth SDK pointed at an address the specs answer with Better
  Auth shaped responses (`page.route` on that origin, JWTs from the dev issuer; specs in
  `web/e2e/neon-sdk/`), then runs the specs; CI runs the same. A milestone isn't done until the surfaces it adds or changes
  are covered. Specs live in `web/e2e/<surface>.spec.ts`. Outside `web/e2e/neon-sdk/`, `page.route` only injects
  failures, holds a request back to show a loading state, or stubs a third-party page;
  `npm run lint` runs `web/scripts/check-e2e-mocks.mjs`, which fails on a `route.fulfill` that
  answers 2xx with a JSON body made up in a spec (a deliberate exception says
  `e2e-mocks: allow` and why).

## 13. Milestones

Each milestone ends with every check passing and a commit. The demo at the end of each is the
acceptance test.

### M0. Repository

- [ ] Create the `parley` repository with the layout in section 11.
- [ ] `docker-compose.yml` with Postgres 18 and Mailpit; `make up`.
- [ ] Backend: uv project, FastAPI app, settings, health route, ruff, mypy, pytest.
- [ ] Frontend: Vite, React, TypeScript, Tailwind with the tokens in 3.1, fonts, ESLint, Vitest.
- [ ] CI workflow for both.

*Demo:* `make up api web` serves an empty page in both themes, and CI is green.

### M1. Foundations

- [ ] Migration with the seven tables and indexes in 4.1; Pydantic shapes in 4.2.
- [ ] Sign-up, email verification through Resend, sign-in, sign-out, password reset, throttles.
- [ ] `log` writer and `set_stage`.
- [ ] Worker process with the claiming loop and an empty job list.
- [ ] App shell: sidebar, top bar, Today with the centered prompt (no agent yet), Settings with
      rules, theme switch.
- [ ] Recruiter isolation test harness.

*Demo:* a recruiter signs up, verifies, signs in and lands on Today.

### M1a. Neon Auth

Replaces M1's own auth with Neon Auth (decision 2 in section 15), before any feature builds on it.
The Neon project is `parley` (`patient-mode-21167986`) in the Galleo org. Local development and
tests use the `dev` branch's auth; production uses `main`. App data stays in the Docker Postgres in
development, so users are linked by `auth_id` with no foreign key to `neon_auth`.

- Dev auth URL: `https://ep-lingering-pine-bewzbzg8.neonauth.c-9.us-east-2.aws.neon.tech/neondb/auth`
- Main auth URL: `https://ep-broad-sound-be9vgz2a.neonauth.c-9.us-east-2.aws.neon.tech/neondb/auth`

- [ ] Migration: `user` gains `auth_id text unique not null`; drop `password_hash`, `verified_at`,
      `session_epoch` and the unique constraint on `email` (email stays, copied from the token).
- [ ] Settings `NEON_AUTH_URL` (API) and `VITE_NEON_AUTH_URL` (web); both default to the dev URL
      in `.env.example`. These are public URLs, not secrets.
- [ ] API: `current_user` reads `Authorization: Bearer <jwt>`, verifies it against
      `{NEON_AUTH_URL}/.well-known/jwks.json` (EdDSA; `iss` and `aud` are the auth URL's origin;
      JWKS cached with refresh on an unknown `kid`), requires `emailVerified`, and finds or creates
      the `user` row by `sub` (auto-provisioning on first request, default rules). 401 otherwise.
- [ ] Remove our auth: the sign-up, verify, sign-in, sign-out, reset and resend routes, password
      hashing, sealed session cookies, throttles, lockout, the auth mailer templates, Mailpit from
      compose, and their tests. Keep CSRF-free bearer auth; CORS allows the web origin only.
- [ ] Dev issuer for tests and e2e: when `AUTH_DEV_ISSUER=true` (refused at startup when
      `ENV=production`) the API also trusts JWTs signed by a local Ed25519 key, serves its JWKS at
      `/api/dev/jwks.json` and mints tokens at `POST /api/dev/token {email, name}`. Backend tests
      use a fixture that signs tokens with a test key; no test calls Neon.
- [ ] Web: `@neondatabase/neon-js` auth client (verify the package's real exports before use);
      sign in and sign up with email and a one-time code, plus Google; the token from the session
      goes on every API call as a bearer header and refreshes before its 15-minute expiry. Keep the
      current light auth layout and copy style. Sign out clears the Neon session.
      With `VITE_AUTH_PROVIDER=dev` the web swaps in a dev adapter that calls `/api/dev/token`, with
      a "Sign in as" list of the demo accounts. This is what Playwright drives.
- [ ] Demo seed (`make seed`): the five accounts become stages a Neon Auth user can be in (new
      without a search, drafting, active, and so on; drop the locked and unverified stages, which
      Neon Auth now owns). Rows get a deterministic dev `auth_id`; the dev adapter signs in as them.
- [ ] Settings screen: drop password change; show the email from the token.

*Demo:* with the dev issuer, sign in as each demo account and land on the right screen; with the
real dev branch, a new address signs up with a one-time code and lands on Today.

### M2. Conversation and plan

- [ ] Agent runtime, `FakeLLM`, prompts base and Planner.
- [ ] `POST /api/messages` with streaming; Thread and Composer on the web.
- [ ] Card registry, `GET /api/cards`, `POST /api/act`, `/dev/cards`.
- [ ] File upload with PDF and text extraction; `file` card.
- [ ] Brief parsing (structured output) and the `plan` card with section editing and Start.
- [ ] New search screen; search thread screen; "About this search" context panel.
- [ ] `notice` card for errors and limits.

*Demo:* paste a job description, get a plan card, change a section in chat and on the card, and
start the search.

### M3. Candidates

- [ ] Imports: pasted profile text, LinkedIn profile PDF, Recruiter and Sales Navigator CSV.
- [ ] PDL and Apollo adapters on the recruiter's key; key entry in Settings.
- [ ] Sourcer role; per-line scoring with structured output; `scoring.py`.
- [ ] `people` card with select, approve and skip; `person` card in the candidate sheet.
- [ ] Source job in the worker.

*Demo:* a live search shows a scored shortlist with reasons; approving and skipping change
stages and appear in the log.

### M4. Outreach

- [ ] Gmail OAuth connect and disconnect; connection status and the `reconnect_gmail` notice.
- [ ] Findymail and MillionVerifier adapters.
- [ ] Writer role: find and verify email, draft the intro and follow-ups.
- [ ] `draft` card: approve, edit, discard; LinkedIn copy-and-open and mark sent.
- [ ] Send job with all send checks, footer, unsubscribe route, block list.
- [ ] Start Google's verification and security assessment. *(Manual, by Naib; not built.)*

*Demo:* an approved candidate gets an intro from the recruiter's Gmail, a follow-up is scheduled,
and an unsubscribe click blocks the address.

### M5. Replies and Needs you

- [ ] Mail job: Gmail history polling, reply matching by thread, dedupe.
- [ ] Bounces: the mail job recognises delivery-status bounces (and complaints) in the Gmail
      history, adds a `bounce` (or `complaint`) block row, moves the candidate to `declined` and
      fails what's still waiting to them. The send path can't see a bounce (Gmail accepts the
      message first), so M4 doesn't handle them.
- [ ] Classification and answer drafting; `reply` card with send, edit, take over, not now.
- [ ] Hand-off rules from `user.rules`.
- [ ] Needs you screen: cards across searches with J/K/A keyboard review.
- [ ] Candidate conversation view: the email and LinkedIn history with the person panel.

*Demo:* a reply arrives, follow-ups stop, and the recruiter answers or takes over from one card.

### M6. Today and pilot

- [ ] Morning summary job; the `needs` and `stats` cards.
- [ ] Today: centered prompt with the summary and what needs you; becomes the Today thread after
      the first message.
- [ ] Ground rules screen: approval mode, daily limit, quiet hours, hand-off rules, never contact,
      Gmail, recent decisions from the log.
- [ ] Eval set and `make eval`. *(The harness, the ten jobs, 50 profiles and 20 replies are
      built. The judgements are stand-ins we wrote, so this stays open until a pilot recruiter
      gives their own; see "Deferred during the build" in section 15.)*
- [ ] Error reporting and structured logs. *(The production deploy on Render is manual and later.)*
- [ ] Onboard the pilot recruiters as Gmail test users. *(Manual, by Naib.)*

*Demo:* a pilot recruiter runs a real role from Today to a booked conversation. Locally: the full
loop in section 12's end-to-end flow passes with every provider faked.

**After the MVP:** suggested brief changes from a daily review, agent activity with undo, Outlook,
ATS import, teams and organizations, billing, an official LinkedIn integration.

## 14. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Google verification takes longer than the pilot | Pilot limited to 100 test users with weekly sign-in | Start in M4; keep the pilot small |
| LinkedIn imports are clumsy | Recruiters don't bring candidates | Test the PDF and CSV flows with pilot recruiters early in M3; PDL enrichment from a URL as a fallback |
| Scores disagree with the recruiter | Trust drops | The eval set; reasons on every score; the recruiter can edit the rubric and the line |
| Drafts sound generic | Low reply rates | Writer prompt grounded in one specific reason from the profile; recruiter edits feed the eval set |
| Email deliverability | Bounces hurt the recruiter's domain | Verification before every send, a conservative daily limit, block on bounce |
| Token cost per search | Margin | Effort per task, caching, batch scoring, daily caps per search |

## 15. Decisions made after the plan

Decided by Naib on 2026-11-27. Decision 2 (sign-in) is built in M1a and sections 4, 6, 9, 10
and 11 above now describe it. The others change parts of the plan that haven't been rewritten yet.

1. **Name.** Parley stays. We'll pick an available domain before launch.
2. **Sign-in.** Email and password plus Google sign-in, both through Neon Auth (Neon's managed
   Better Auth). Its users, sessions and verification records live in the `neon_auth` schema of
   the same Neon database.
   - **What this replaces:** M1 built its own password hashing, verification, reset, lockout,
     throttles and sessions. Most of that moves to Neon Auth. The `user` table keeps the Parley
     fields and points at the Neon Auth user id. `password_hash` and `verified_at` go away.
   - **Still to confirm before the change:** how FastAPI verifies a Neon Auth session (the
     JWKS/JWT flow), how Neon Auth runs against the local Docker Postgres in development, and
     which email sender it uses for verification and reset links (links need custom SMTP; Resend
     can be that SMTP).
   - **Gmail stays separate.** Google sign-in asks only for basic profile scopes. Connecting Gmail
     for sending and reading replies is still its own OAuth grant with the restricted scopes in
     section 9, and still needs Google's verification.
   - Neon Auth's managed SDK can't change a user's email or password through `updateUser()`, and
     password hashes can't be migrated out later.
3. **Hosting.** Render for the API (web service) and the worker (background worker). The database
   is on Neon. File storage is still open (Render disk, S3 or R2).
4. **Pilot users.** Solo recruiters and hiring managers. Hiring managers may want different wording
   on some screens; the data model doesn't change.
5. **Repository.** A public repository on Naib's GitHub profile. Before the first push: check that
   no secrets are in the history and add a licence decision.

6. **Pricing.** One plan: $99 per recruiter per month, or $990 a year, in USD with taxes added.
   A 14-day trial starts at sign-up and includes everything. When it ends without a plan chosen,
   searches pause and nothing more is sent; data stays until the account is deleted. Cancelling
   keeps access to the end of the paid period. People Data Labs and Apollo stay on the
   recruiter's own key and are billed by them. Decided 2026-11-29.
7. **Company.** Parley is operated by GalleoApp, Inc. (Vancouver, BC). The Privacy Policy and Terms
   name it, with British Columbia law.

### Launch blockers from the public site

The public pages (home, how it works, pricing, security, privacy, terms, contact) describe
Parley as it will work at launch. These have to be true before it goes live:

- [ ] Billing with Stripe: the trial clock from sign-up, choosing monthly or annual, pausing
      searches when a trial ends without a plan, cancelling from Settings, renewal and receipts.
- [ ] Deleting an account from Settings, removing the Neon Auth user and revoking the Gmail grant
      with Google (the Privacy Policy promises deletion within 30 days; until then it's done by
      hand from a request to the privacy address).
- [ ] The domain, and `VITE_SUPPORT_EMAIL` and `VITE_PRIVACY_EMAIL` pointing at real mailboxes.
- [ ] A lawyer's review of the Privacy Policy and Terms.
- [ ] The service providers listed in the Privacy Policy match production (file storage and the
      sign-in email sender are still open).
- [ ] Google's verification for the Gmail scopes, which needs the privacy page live on the domain.
- [ ] LinkedIn as an outreach channel. The site, Privacy Policy and Terms say a recruiter connects
      their own LinkedIn account in Settings and Parley sends the connection requests and messages
      they approve from it, then reads the replies. Today Parley only drafts a LinkedIn note to copy
      and send by hand. What the pages promise: Parley never sees or stores the LinkedIn password;
      the connection is sealed like the Gmail grant; only conversations Parley started are read;
      sends respect a daily LinkedIn limit, quiet hours and the never-contact list across both
      channels; disconnecting stops sending and reading at once. Sending from a personal account
      through an unofficial integration (Unipile and similar) breaches LinkedIn's User Agreement
      section 8.2 and puts the recruiter's account at risk (`linkedin-channel.md` in the Sourcewell
      docs), which the Terms now make the recruiter responsible for. Decided by Naib 2026-11-29.

### Deferred during the build

Not decisions by Naib: scope the build left for later, written down so it isn't lost.

- **Changing an answer from the candidate's conversation.** d2's conversation screen has its own
  composer ("Tell Parley how to change the reply"). M5 takes that request in the search's chat
  instead ("make the answer to Fatima shorter", `rewrite_answer`). The composer on the candidate
  conversation screen waits for a later milestone; meanwhile the answer can also be edited by
  hand on the reply card.
- **A recruiter's judgements for the eval set.** `make eval` runs (`api/evals/`, `app/evals.py`),
  but the yes, no and maybe on the 50 profiles and the intents on the 20 replies were written by
  us as a stand-in. Scoring agreement and kappa are measured against our guess, so the eval can't
  yet catch score drift before a prompt or effort change, which is the mitigation section 14
  gives for scores disagreeing with the recruiter. A pilot recruiter judges the 50 profiles;
  each entry they judge is marked `"judged_by": "recruiter"`. Until all are, the summary
  `make eval` prints says how many are stand-ins.

### Still open

- The domain.
- File storage.
- The sign-in email sender.
