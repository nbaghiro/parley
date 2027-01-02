# Parley: data model

The data model for the final product, written 2026-12-01. It assumes the product described in
our discussion of the same date: Parley runs each search end to end, the recruiter chooses how
much it does alone, and everything that needs the recruiter collects in Needs you. Agents run on
Temporal, in Python.

It's built: the baseline migration `api/migrations/versions/20261201_0001_baseline.py` created
these tables and later migrations changed them (`person_email` came with 0006), and
`api/app/tables.py` and `api/app/shapes.py` match this doc. Section 8 lists what changed from the
MVP's schema.

## 1. Where things live

Three stores, each with one job:

- **Postgres** holds what the product shows: searches, people, messages, the conversation with
  Parley, decisions and activity. The web app reads only Postgres.
- **Temporal** holds what's in motion: timers, the position in a sequence, retries, waits for a
  decision, and the schedules for sourcing, the morning brief and the digest. No table of ours
  repeats it.
- **Cloudflare R2** holds uploaded files: job descriptions, LinkedIn profile PDFs and Recruiter
  exports. Rows keep the object key, never the bytes.

Workflows change Postgres only through activities, and each activity's write is idempotent, so
a retried activity leaves the same rows behind. Workflow ids are derived from row ids, so no
column stores them:

| Workflow | Id | Runs |
|---|---|---|
| Search | `search:{search_id}` | From Start to Close: keeps the pipeline at its target, rescores when the rubric changes, pauses and closes |
| Candidate | `candidate:{candidate_id}` | From approval to a final stage: the sequence, replies, answers and the hand-off |
| Mailbox | `mailbox:{connection_id}` | While a Gmail connection exists: reads new mail for replies, bounces and complaints |
| Day | `user:{user_id}:day` | On a schedule: the morning brief, the digest, checks for searches that have gone quiet |

## 2. Tables

Ten tables, and `stripe_event`, which records the Stripe webhooks already handled. Every row of
the ten belongs to one recruiter, through `user_id` directly or through its search. Postgres 18 with `citext`; ids are `uuidv7()`.

| # | Table | Holds |
|---|---|---|
| 1 | `user` | The recruiter, their rules and billing |
| 2 | `connection` | Gmail, LinkedIn, calendar and provider keys |
| 3 | `search` | A role being filled |
| 4 | `person` | Someone the recruiter might contact, once per recruiter |
| 4a | `person_email` | A person's email addresses, each with its own verification |
| 5 | `candidate` | A person in a search |
| 6 | `message` | Email and LinkedIn with a person |
| 7 | `turn` | The conversation with Parley |
| 8 | `decision` | Needs you, and the record of what the recruiter decided |
| 9 | `activity` | What happened, in a form a person reads |

```mermaid
erDiagram
  user ||--o{ connection : has
  user ||--o{ search : runs
  user ||--o{ person : knows
  person ||--o{ person_email : "is written to at"
  search ||--o{ candidate : contains
  person ||--o{ candidate : "appears as"
  candidate ||--o{ message : "corresponds through"
  search ||--o{ turn : "talked about in"
  user ||--o{ decision : "is asked"
  user ||--o{ activity : "sees"
```

### 2.1 `user`

```sql
create table "user" (
  id                 uuid primary key default uuidv7(),
  auth_id            text not null unique,      -- the Neon Auth user id
  email              citext not null,
  name               text not null,
  image              text,                      -- profile photo URL (Neon Auth's, or a demo's)
  rules              jsonb not null default '{}',
  paused_at          timestamptz,               -- "Pause everything": no sends, no new work
  paused_by          text check (paused_by in ('you','billing')),
  plan               text not null default 'trial' check (plan in ('trial','monthly','annual','ended')),
  trial_ends_at      timestamptz not null default now() + interval '14 days',
  paid_until         timestamptz,               -- the paid period's end, or a kept trial's
  stripe_customer_id text unique,
  stripe_subscription_id text unique,           -- the subscription the plan comes from
  subscription_status text,                     -- Stripe's status of it: active, past_due, ...
  cancels_at         timestamptz,               -- when a cancelled plan stops
  created_at         timestamptz not null default now()
);

create table stripe_event (
  id         text primary key,                  -- Stripe's event id
  type       text not null,
  created_at timestamptz not null default now()
);
```

`rules` holds the recruiter's defaults for every search, and a few settings that only make sense
for the whole account (section 3.1). Billing is a few columns because there is one plan; Stripe
holds invoices and payment methods ([`billing.md`](billing.md)). Stripe's webhooks set `plan`,
`paid_until`, `subscription_status` and `cancels_at` from the subscription as Stripe has it,
and each event handled is a row in `stripe_event`, written in the same transaction, so a
redelivery changes nothing. When the trial or plan ends, `plan` is `ended` and "Pause
everything" goes on with `paused_by = 'billing'`; choosing a plan again lifts only that pause. A
pause the recruiter turns on is `paused_by = 'you'`. `image` is copied from the sign-in token when it carries a
photo (a Google sign-in); without one the app shows initials.

Parley has no table for passwords or sessions. Neon Auth keeps them in the `neon_auth` schema of
the branch `NEON_AUTH_URL` points at, and `auth_id` is the id of the account there. The browser
holds Neon's session token in the API's first-party `parley_session` cookie; the API exchanges it
with Neon for a short-lived JWT, which it verifies and caches in memory until a minute before it
expires ([`auth.md`](auth.md) section 4). A session lasts seven days and
renews while it's used. The first verified sign-in creates the `user` row, and later requests copy
the email from the JWT onto it.

Parley writes to `neon_auth` in two cases, through `NEON_AUTH_DATABASE_URL` (or `DATABASE_URL`
when that's the branch Neon Auth runs on). Deleting an account deletes its row in
`neon_auth."user"`, which takes its sessions and linked accounts with it, because Neon's own
`delete-user` isn't enabled. And the first sign-in by code or Google on an address with no
`user` row yet removes any password set before the address was proven: the `credential` row in
`neon_auth.account`, every other session in `neon_auth.session`, and the name sign-up chose.

### 2.2 `connection`

```sql
create table connection (
  id          uuid primary key default uuidv7(),
  user_id     uuid not null references "user" on delete cascade,
  provider    text not null check (provider in
              ('gmail','linkedin','calendar','findymail','millionverifier')),
  handle      text not null,                    -- the address or profile shown in Settings
  secret      bytea not null,                   -- sealed token or key
  status      text not null default 'ok' check (status in ('ok','failed')),
  failure     text,                             -- why it failed, in words for the recruiter
  checked_at  timestamptz,
  created_at  timestamptz not null default now(),
  unique (user_id, provider)
);
```

A failed connection shows in Needs you directly from this table, with its fix (reconnect). It
needs no decision row. `calendar` arrives with call booking, after launch.

### 2.3 `search`

```sql
create table search (
  id            uuid primary key default uuidv7(),
  user_id       uuid not null references "user" on delete cascade,
  title         text not null,
  status        text not null default 'draft' check (status in ('draft','running','paused','closed')),
  brief         jsonb not null default '{}',     -- what the role is
  rules         jsonb not null default '{}',     -- how Parley runs it; overrides user.rules
  closed_reason text check (closed_reason in ('filled','cancelled')),
  started_at    timestamptz,
  closed_at     timestamptz,
  created_at    timestamptz not null default now(),
  check ((status = 'closed') = (closed_reason is not null))
);
create index on search (user_id, status);
```

`brief` describes the role: the job, the criteria, the rubric and the fit line. `rules` describes
how Parley works on it: autonomy, the pipeline target, the sequence and the hand-off triggers.
Splitting them keeps "edit the role" and "change how Parley works" as separate actions.

### 2.4 `person`

```sql
create table person (
  id                 uuid primary key default uuidv7(),
  user_id            uuid not null references "user" on delete cascade,
  name               text not null,
  linkedin           text,                      -- normalised profile URL
  profile            jsonb not null default '{}',
  origin             jsonb not null,            -- where we first learned of them
  do_not_contact     text check (do_not_contact in ('opted_out','bounced','complained','by_you')),
  do_not_contact_at  timestamptz,
  last_contacted_at  timestamptz,
  delete_after       timestamptz,               -- the retention clock; null once they engage
  created_at         timestamptz not null default now(),
  unique (user_id, linkedin),
  check ((do_not_contact is null) = (do_not_contact_at is null))
);
create index on person (delete_after) where delete_after is not null;
```

One row per human per recruiter. Nothing is shared between recruiters, which People Data Labs'
terms require.

Finding someone again, by any of their email addresses or LinkedIn, matches the existing row
through the unique keys. So an opt-out holds in every search, and a verified email is checked
once.

```sql
create table person_email (
  id          uuid primary key default uuidv7(),
  user_id     uuid not null references "user" on delete cascade,
  person_id   uuid not null references person on delete cascade,
  email       citext not null,
  kind        text not null check (kind in ('personal','work')),
  source      text not null check (source in ('paste','pdf','export','pdl','findymail','you')),
  status      text not null default 'unknown' check (status in
              ('unknown','verified','risky','invalid')),
  checked_at  timestamptz,
  created_at  timestamptz not null default now(),
  unique (user_id, email)
);
create index on person_email (person_id);
```

A person can have several addresses: a personal one and a work one from People Data Labs, a
second one from a later import, one Findymail found. An address found later is added beside the
others, never in place of one, and an address another of the recruiter's people already holds
isn't taken from them. `kind` is `personal` for a free-mail domain (gmail.com, outlook.com and
the like, `api/app/imports.py`) and `work` otherwise; `source` says where it came from. Each
address is verified on its own (`status`, `checked_at`), and a bounce marks the one it bounced
from `invalid`.

Parley writes to a personal address first: the first one that's verified, or passes
verification, in the order personal then work (section 4.3). Once an intro has gone to an
address, the rest of that conversation (follow-ups and answers) stays on it. If that address
bounces, the conversation moves to the next usable one, on a new email thread; the person goes
on the never-contact list only once every address they have has bounced or failed
verification (section 4.4).

### 2.5 `candidate`

```sql
create table candidate (
  id          uuid primary key default uuidv7(),
  user_id     uuid not null references "user" on delete cascade,
  search_id   uuid not null references search on delete cascade,
  person_id   uuid not null references person on delete cascade,
  verdicts    jsonb not null default '[]',
  fit         smallint check (fit between 0 and 100),   -- null until scored
  stage       text not null default 'new' check (stage in
              ('new','approved','skipped','contacted','replied','interested','declined','bounced',
               'handed_off')),
  next_step   jsonb,                            -- mirror of the candidate workflow's current wait
  paused_at   timestamptz,
  created_at  timestamptz not null default now(),
  unique (search_id, person_id)
);
create index on candidate (search_id, stage, fit desc);
create index on candidate (person_id);
```

`user_id` repeats the search's owner so every query can scope by it without a join.

`fit` is stored so the pipeline sorts and filters on an index. It's computed from `verdicts` and
the rubric, and the search workflow recomputes it when the rubric changes.

`next_step` is written by the candidate workflow at each transition, for the "what happens next"
line (section 3.5). It's a display copy: when it and Temporal disagree, Temporal is right and
the next transition corrects it.

### 2.6 `message`

```sql
create table message (
  id            uuid primary key default uuidv7(),
  user_id       uuid not null references "user" on delete cascade,
  candidate_id  uuid not null references candidate on delete cascade,
  channel       text not null check (channel in ('email','linkedin')),
  direction     text not null check (direction in ('out','in')),
  key           text,                           -- the message's place in the conversation
  author        text check (author in ('parley','you')),   -- outbound only
  status        text not null check (status in
                ('draft','approved','sending','sent','failed','cancelled','received')),
  intent        text check (intent in ('interested','question','not_now','decline','opt_out')),
  subject       text,
  body          text not null default '',
  address       citext,                         -- the address an email went to, set as it starts sending
  external_id   text,                           -- our Message-ID before sending; Gmail's id after
  thread_id     text,
  mailbox       citext,                         -- email: the Gmail mailbox it was sent from or arrived in
  due_at        timestamptz,
  sent_at       timestamptz,                    -- or received
  rfc_id        text,                           -- inbound email: its own Message-ID
  created_at    timestamptz not null default now(),
  unique (candidate_id, key),
  check ((direction = 'in') = (status = 'received')),
  check (direction = 'in' or intent is null)
);
create unique index on message (user_id, external_id) where external_id is not null;
create index on message (user_id, thread_id) where thread_id is not null;
create index on message (candidate_id, created_at);
create index on message (user_id, sent_at) where direction = 'out' and status = 'sent';
```

A LinkedIn message with a `subject` is an InMail, drafted for an InMail step and held to its
limits when it's edited; a connection note and an answer on LinkedIn have no subject. Changing a
step between a note and an InMail cancels its draft that hasn't gone, as changing its channel
does, so the step is written afresh.

`key` makes every outbound message exactly-once, whatever retries happen:
`step:0` is the intro, `step:2` the second follow-up, and `answer:{inbound id}` the answer to a
reply. A retried activity that drafts `step:2` finds the existing row. Two fixed notes have keys
of their own: `confirm:{inbound id}` confirms an opt-out, and `closing` is the note sent when the
recruiter accepts a closed search's closing-note suggestion. That suggestion is made only for
people who replied and are still in conversation; someone who never wrote back gets no note.

Sending is two-phase:

1. Set `status = 'sending'` and store our own Message-ID in `external_id`, followed by the
   address of the mailbox sending it.
2. Call Gmail.
3. Mark the row `sent`, and replace `external_id` with Gmail's id.

If the activity dies between steps 1 and 3, or Gmail doesn't answer, the row stays `sending`
and the email is never sent again by Parley. The retry searches the Sent folder of the mailbox
that made the attempt for our Message-ID, and a hit marks the row `sent` at the attempt's time.
Gmail's search can lag behind a send, so a miss is looked at again at least three minutes
later; when that misses too, the row is `failed` (check `unconfirmed`) and the recruiter is
asked to look in Sent before approving it again. If the search itself fails, the row stays
`sending` and the retry looks again later. If that mailbox isn't connected any more (Gmail was
removed, or reconnected as another address), Parley can't look, and the row fails the same
way. A row left `sending` is checked again before each retry, so an opt-out or a closed search
that lands in between cancels it on the first miss. Step 1 also stamps `due_at` with the
attempt's time, so an attempt Gmail never confirmed counts against that day's limit only.

The person's full timeline across searches is their candidates' messages, joined through
`candidate.person_id`.

### 2.7 `turn`

```sql
create table turn (
  id           uuid primary key default uuidv7(),
  user_id      uuid not null references "user" on delete cascade,
  search_id    uuid references search on delete cascade,   -- null: the Today conversation
  speaker      text not null check (speaker in ('you','parley')),
  kind         text not null default 'message' check (kind in ('message','update','summary')),
  body         text not null default '',
  cards        jsonb not null default '[]',
  attachments  jsonb not null default '[]',     -- R2 objects (section 5)
  run_id       uuid,                            -- the agent run that wrote it, for tracing
  key          text,                            -- idempotency key for updates
  created_at   timestamptz not null default now()
);
create index on turn (user_id, search_id, created_at);
create unique index on turn (user_id, key) where key is not null;
```

A `summary` turn folds the older turns of a long conversation into a few paragraphs for the
model's context (`agents.md` section 3.2). The web app doesn't show it.

An `update` turn is something Parley posts on its own, such as "Found 14 people overnight, 5
above your line" or a hand-off card. Every turn, whatever its kind, is written through one
function that takes the thread's lock, and background workflows reach it through the
`post_update` activity (`agents.md` section 3.4). Each update has an idempotency key, kept
in `key`, unique per recruiter.

The web app styles updates apart from replies to the recruiter, and the model's context marks
them as automated events.

### 2.8 `decision`

```sql
create table decision (
  id            uuid primary key default uuidv7(),
  user_id       uuid not null references "user" on delete cascade,
  search_id     uuid references search on delete cascade,
  candidate_id  uuid references candidate on delete cascade,
  message_id    uuid references message on delete cascade,
  kind          text not null check (kind in ('person','message','reply','handoff','proposal')),
  status        text not null default 'open' check (status in ('open','resolved','withdrawn')),
  payload       jsonb not null default '{}',    -- what's being decided (section 3.6)
  answer        jsonb,                          -- what was decided
  workflow_id   text not null,                  -- who is waiting
  key           text not null,                  -- unique per workflow, so a retry can't ask twice
  created_at    timestamptz not null default now(),
  resolved_at   timestamptz,
  unique (workflow_id, key),
  check ((status = 'open') = (resolved_at is null))
);
create index on decision (user_id, created_at) where status = 'open';
create index on decision (user_id, resolved_at) where status = 'resolved';
```

The kinds:

| Kind | Asked by | Points at | The recruiter can |
|---|---|---|---|
| `person` | Search workflow | `candidate_id` | Approve or skip |
| `message` | Candidate workflow | `message_id` (the draft) | Approve, edit or discard (discarding the intro also skips the person) |
| `reply` | Candidate workflow | `message_id` (the drafted answer); the reply is in `payload` | Send the answer, edit it, or take over |
| `handoff` | Candidate workflow | `candidate_id` | Mark it handled, or reply themselves |
| `proposal` | Search or day workflow | `search_id`; the change is in `payload` | Accept or dismiss |
| `resume` | Ground rules, when an exclusion is removed | the candidates it had stopped, in `payload` | Resume them all, or dismiss |

Needs you is the open rows. The Ground rules page's "recent decisions" is the resolved rows. A
row is `withdrawn` when the workflow moved on without it, for example when a candidate replies
while their follow-up is waiting for approval.

Approving several people at once resolves several `person` rows in one request.

Raising the fit line (or changing the rubric), on the plan card, in chat or by reading a new job
description, withdraws the open `person` rows about people the rescore leaves below the line, in
the same transaction; anyone already approved stays approved.
Removing a company or domain from the exclusions opens one `resume` row listing the people it
had stopped who could be picked up now: in an open search, waiting for review at or above the
line, approved or contacted, or with a reply whose decision the exclusion withdrew; not on the
never-contact list or ruled out by what's still excluded, and with nothing else going on for
them. While it's open, a later change adds to the
same row and drops anyone ruled out again, and it's withdrawn once nobody is left. Resume
proposes again the people who were waiting for review (on Autopilot with the pipeline full,
when a place frees up: the withdrawn ask no longer counts as proposed), reopens the reply of
those who had replied as a fresh `reply` row with no answer attached (the cancelled answer
stays cancelled, so nothing goes without the recruiter), and starts the sequence of the others,
whose cancelled step is drafted afresh. `candidate.restarted` marks each of them, so the
workflow doesn't read that step as discarded.

### 2.9 `activity`

```sql
create table activity (
  id            uuid primary key default uuidv7(),
  user_id       uuid not null references "user" on delete cascade,
  search_id     uuid references search on delete cascade,
  candidate_id  uuid references candidate on delete cascade,
  actor         text not null check (actor in ('you','parley','system')),
  verb          text not null,                  -- e.g. 'message.sent', 'candidate.skipped', 'rubric.changed'
  data          jsonb not null default '{}',    -- details, including tokens and provider credits spent
  run_id        uuid,
  created_at    timestamptz not null default now()
);
create index on activity (user_id, created_at);
create index on activity (search_id, created_at) where search_id is not null;
create index on activity (candidate_id, created_at) where candidate_id is not null;
```

Rows are things a person reads on the Activity screen: "Sent the intro to Priya", "Skipped 4
agency profiles", "Changed the rubric". The agent's individual steps don't go here. They're in
Temporal's event history and the traces, linked by `run_id`.

An agent run ends with one row describing its outcome, and that row carries the run's tokens and
provider credits in `data`. Budgets are sums over those rows.

A few rows double as idempotency records for side effects outside Postgres, keyed in `data`:
`message.guarded` (the Guard passed or held a message, with a digest of the text it checked),
`recruiter.emailing` and `recruiter.emailed` (the two phases of a note to the recruiter, so a
retry looks in Sent before sending again), and `search.files_removed`. Those without wording
(`recruiter.emailing`, `search.files_removed`) don't show on the Activity screen.

## 3. JSON shapes

Pydantic models in `api/app/shapes.py`, validated on write and read back as those models
through the `Shaped` column type in `api/app/tables.py`. Unknown keys are refused.

### 3.1 `user.rules`

The recruiter's defaults, plus settings that only exist at account level:

```json
{
  "autonomy": "intros",
  "target": 20,
  "sequence": [
    {"day": 0, "channel": "email", "label": "Intro"},
    {"day": 3, "channel": "email", "label": "Follow-up"},
    {"day": 7, "channel": "linkedin", "label": "Note", "inmail": false}
  ],
  "answers": ["not_now", "question", "opt_out"],
  "handoff": ["asks about pay", "asks about visas or terms", "asks to speak to a person"],
  "daily_limit": 40,
  "quiet_hours": {"from": "19:00", "to": "08:00", "tz": "America/Toronto"},
  "exclude": {"companies": ["Acme"], "domains": ["acme.com"]},
  "footer": {"name": "Avery Chen", "address": "100 King St W, Toronto ON"},
  "brief_at": "07:00",
  "credits": 500
}
```

- `autonomy`:
  - `everything`: the recruiter approves every person, message and answer;
  - `intros`: they approve each person and the first message;
  - `autopilot`: they approve only exceptions.
- `target` is how many people Parley keeps in outreach for a search.
- `sequence` is the outreach steps, day 0 first. A `linkedin` step is a connection note (200
  characters, no subject) unless `inmail` is true, when it's an InMail: a subject of up to 200
  characters and a message of up to 1,900, LinkedIn's own limits. Only a LinkedIn step can be an
  InMail, and a step stored before the field existed reads as a note. Parley never sends on
  LinkedIn: the recruiter copies the note or InMail, sends it there and marks it sent. InMail
  credits are the recruiter's own on LinkedIn, and Parley doesn't track them.
- `answers` lists the reply intents Parley may answer alone under `intros` and `autopilot`.
  Interest always becomes a hand-off, and so does anything that matches `handoff`.
- `credits` is how many provider credits a search may spend (people searched, enriched, emails
  found and verified). A sourcing round that reaches it stops and proposes raising it.
- Account-level only: `daily_limit`, `quiet_hours`, `exclude`, `footer` and `brief_at`. The daily
  limit and quiet hours belong to the mailbox, so a search can't raise them.
- `quiet_hours.tz` is also the zone of `brief_at` and of the dates Parley shows. A new account
  starts in the browser's zone: the web app names it on every request (`X-Time-Zone`, and a
  `zone` parameter through Google's redirects), and the API uses it only when it creates the
  `user` row. A zone the web app doesn't offer on Ground rules (Canada and the US), or one Python
  doesn't know, starts the account on `America/Toronto`. After that only the recruiter changes it.

### 3.2 `search.rules`

Any of `autonomy`, `target`, `sequence`, `answers`, `handoff` and `credits`. A key that's absent uses the
recruiter's default. The effective rules are `user.rules` merged with `search.rules`, computed
in one function.

### 3.3 `search.brief`

The MVP's brief without `sequence` and `handoff`, which moved to `rules`, and with a `guidance`
section: standing instructions from the recruiter ("never mention the salary range", "lead with
the remote policy") that the Writer and the Guard read. Each section records who
last changed it:

```json
{
  "role":      {"value": {"title": "", "company": "", "location": "", "level": "", "salary": ""}, "by": "you", "at": "..."},
  "objective": {"value": "Hire one senior engineer who has built payments systems."},
  "criteria":  {"value": {"must": [], "nice": [], "titles": [], "companies": [], "locations": [], "exclude": []}},
  "rubric":    {"value": [{"line": "Payments domain", "detail": "", "weight": 30}]},
  "line":      {"value": 80},
  "guidance":  {"value": ["Never mention the salary range."]},
  "source":    {"value": {"kind": "file", "text": "", "file": {"key": "u/.../jd.pdf", "name": "Staff ML Engineer.pdf"}}}
}
```

### 3.4 `person.profile` and `person.origin`

`profile`: `{title, company, location, years, summary, skills[], career: [{from, to, title,
company, detail}]}`.

`origin` records where the person first came from:

```json
{
  "kind": "pdl",
  "provider_id": "...",
  "key_owner": "parley",
  "fetched_at": "...",
  "file": null,
  "basis": "legitimate_interest"
}
```

- `kind` is one of `paste`, `pdf`, `export` or `pdl`.
- `key_owner` is `recruiter` or `parley`: whose provider key fetched the person. New people
  from PDL are `parley`; `recruiter` remains on people found before migration `0002`, when
  recruiters entered their own keys.
- `file` holds the R2 object for `pdf` and `export`.

### 3.5 `candidate.next_step`

```json
{"kind": "send", "label": "Follow-up 2 to Priya", "at": "2026-12-04T14:00:00Z", "message_id": "...", "until_reply": true}
```

The kinds:

| Kind | Meaning |
|---|---|
| `send` | A message is scheduled |
| `wait_reply` | Waiting for a reply until `at` |
| `wait_you` | Waiting on a decision, with its `decision_id` |
| `check_in` | A "not now" reply asked to be contacted again on `at` |
| `none` | Nothing is planned |

The interface turns it into a line such as "Follow-up 2 to Priya sends Thu 9:00 AM unless Priya
replies". `until_reply` is false for a send a reply doesn't stop (an answer, an opt-out
confirmation, a closing note), whose line has no "unless"; it defaults to true, so a step stored
before the field existed reads as a sequence step.

### 3.6 `decision.payload` and `decision.answer`

| Kind | `payload` | `answer` |
|---|---|---|
| `person` | `{}` | `{"approve": true}` |
| `message` | `{}`, or `{"guard": "Says the role is remote; the brief says hybrid"}` when the Guard stopped an automatic send | `{"approve": true}`; edits are saved on the message itself |
| `reply` | `{"reply_id": "...", "intent": "question", "summary": "..."}` | `{"send": true}` or `{"take_over": true}` |
| `handoff` | `{"why": "Interested, asked for a call next week", "rule": ""}`, with `rule` the hand-off rule a reply matched (`"asks about pay"`) | `{"handled": true}` |
| `proposal` | `{"change": {"rubric": [...]}, "why": "You skipped 9 of 12 agency profiles"}` | `{"accept": true}` |

### 3.7 Other shapes

- `candidate.verdicts`: `[{line, result: "met" | "partial" | "missed", evidence}]`.
- `turn.cards`: `[{type, ref}]`.
- `turn.attachments`: `[{key, name, type, pages}]`.

## 4. How state moves

### 4.1 Candidate stages

`stage` changes only through `set_stage(candidate, new, actor, why)`, which writes the activity
row in the same transaction. The allowed moves:

| From | To |
|---|---|
| new | approved, skipped, declined, bounced |
| approved | new, skipped, contacted, declined, bounced |
| skipped | new, approved, declined, bounced |
| contacted | replied, interested, handed_off, declined, bounced |
| replied | contacted, interested, handed_off, declined, bounced |
| interested | handed_off, declined, bounced |
| handed_off | declined, bounced |
| declined | none (final) |
| bounced | none (final) |

`declined` is someone who said no or opted out (or the recruiter put on the never-contact
list). `bounced` is someone every address of whose bounced or failed verification, so Parley
can't reach them: it's final like `declined`, but it's its own stage and no count takes it for a
decline (`api/app/stage.py`, migration `0008`).

Pause is never a stage. It's `candidate.paused_at`, `search.status = 'paused'` or
`user.paused_at`, and a workflow checks all three before it sends anything.

### 4.2 A decision, end to end

1. A workflow reaches a gate. An activity inserts the decision row, keyed by
   `(workflow_id, key)`, and sets `candidate.next_step` to `wait_you`. The workflow waits for the
   `decided` signal.
2. The recruiter acts. The API runs one transaction:
   - resolve the row;
   - apply the change (for example, mark the message `approved`);
   - write the activity row.
3. After the commit, the API signals the workflow with the decision id. Signal delivery is
   retried.
4. On the signal, the workflow reads the decision from Postgres and continues. The database is
   the truth: if a signal arrives twice, the second one finds nothing new.

If the workflow moves on first (a reply arrives while a follow-up waits for approval), it marks
the open decision `withdrawn` and cancels the draft.

Two answers at once (two tabs, or a tab and chat) take turns. Each action first locks the row it
acts on: the candidate for a person's card, the message for a draft (the candidate then the
message when it's the intro, since discarding it skips the person; a send takes the same
order, so a Discard pressed while Gmail is taking the email waits and is refused), the reply
for a reply, the
search then the decision for a suggestion, and everyone listed then the decision for a
`resume` card. It checks the state only after that lock, then
resolves the decision, and a decision that turns out to be closed already refuses the second
answer with 409 ("This has already been answered.") and nothing of it is kept. An answer to
several decisions at once locks every row it will touch first, in one order (people, messages,
searches, then the decisions, each by id), so two batches over the same decisions queue rather
than deadlock. If Postgres still finds a deadlock or a serialization failure, the request
answers 409 `try_again` and changed nothing.

### 4.3 Sending

The candidate workflow sends only when all of these hold, checked in this order
(`api/app/checks.py`):

- the message is `approved`, the search isn't closed, and the candidate's stage still allows
  it (`approved` or `contacted` for a sequence step, and also `replied` or `interested` for an
  answer to their reply), and a sequence step is still in the sequence (one taken out is
  cancelled, Send now included);
- the recruiter, search and candidate are not paused;
- the person has no `do_not_contact`;
- their company and none of their email domains are in `exclude`;
- for a step of a sequence this search hasn't started with them, no other of the recruiter's
  searches is writing to them (`contacted`, `replied`, `interested` or `handed_off` in a search
  that isn't closed) or wrote to them in the last 90 days (an email sent or under way, or a
  reply received). This is `people.elsewhere`, and it runs under the same lock on the
  recruiter's `user` row as the daily limit, so of two searches sending the same person an
  intro at once only the first goes; the other's intro is cancelled and the person goes back
  to `new` in that search (check `elsewhere`);
- for an email, there's an address that didn't fail verification, and the footer has the
  recruiter's postal address;
- a follow-up's day in the sequence has come (Send now skips this one);
- the mailbox is under its daily limit;
- it's outside quiet hours;
- the recruiter's Gmail is connected and working.

The last three apply to email only. The address is chosen in `api/app/addresses.py`: if an
email has already gone to the person in this conversation, the one it went to (the first of
those that hasn't bounced since); otherwise their personal addresses, then their work ones,
leaving out any marked invalid. A follow-up threads under the last email sent to the same
address, so one that moved to a new address after a bounce starts a new thread. An answer goes
on the person's reply's Gmail thread and names their email's Message-ID (`rfc_id`) in
`In-Reply-To` and `References`, so their mail client threads it under what they wrote. Just
before an email goes, Parley walks that list: an address that hasn't been checked, or was last checked more than
30 days ago, is verified again, and the first that's verified is used. If none is, a risky one
is used; if every one comes back invalid, the message is cancelled. Each check spends one of the
search's provider credits; when the allowance is spent the email waits, unchecked and unsent,
and a `proposal` asks to raise it. The address chosen is stored on the message (`address`).
The opt-out confirmation and the closing note go to someone Parley has already written to, so
they skip this check and never wait on credits.

The exclusions also hold before a send: nobody they rule out is proposed, approved (by the
recruiter or Autopilot) or drafted for, and adding a company or domain withdraws the open
decisions about the people it rules out in open searches and cancels their messages that
haven't gone. Their stage stays, their replies aren't answered, and their sequence ends: the
workflow treats them like someone on the never-contact list. Removing it again doesn't restart anyone by
itself: it opens a `resume` decision listing them (section 2.8), and Resume picks them up.

When a check fails because of time (paused, the follow-up's day, the daily limit, quiet hours,
or Gmail needing a reconnect), the workflow waits until the moment the check names and tries
again. Changing the limits or quiet hours, or connecting Gmail again, wakes a send held this way
so it's tried straight away. When it fails because of the person (never contact, the exclusions, the address or the
footer), the workflow cancels the message and stops.

The opt-out confirmation (`confirm:{inbound id}`) skips the stage, `do_not_contact` and
`exclude` checks: it's the one message that goes to someone on the never-contact list. The
closing note skips only the closed-search check.

One search at a time holds before the send too: a person another search is writing to, has
approved or wrote to in the last 90 days isn't proposed or approved by Autopilot in this one,
approving them by hand is refused with the reason ("Maya is in your Payments search, so Parley
won't write to them from this one."), and the People list, the people card and the person sheet
show that reason in place of their next step. Approving someone in one search withdraws the
open `person` decisions about them in the others.

The daily limit counts `message` rows sent today in the recruiter's time zone. Two candidate
workflows could pass the check at the same moment, so the count and the move to `sending` happen
in one transaction that locks the recruiter's `user` row.

In code, the candidate workflow waits until an approved email's `due_at`, then for what's left
of the grace period, counted from the approval, in which Cancel can still stop it, then runs the
`candidate.send` activity:
`sending.prepare` runs these checks and `sending.deliver` hands the email to Gmail
(`api/app/sending.py`). A send the checks hold returns when it can go (`retry_at`), and the
workflow waits until then. An attempt whose answer from Gmail was lost is never sent again:
section 2.6 says how it's settled. Every email carries the footer with the recruiter's postal address
and an unsubscribe link.

### 4.4 Unsubscribe and never contact

`GET /u/{token}` is public and linked from every email (`api/app/routes/unsubscribe.py`). The
token is signed and names the recruiter, the candidate and the address. Following it marks the
person `opted_out` (the person, so every address they have is covered), declines them in every search and cancels anything still waiting to go to
them, with no confirmation step; following it again changes nothing. `POST /u/{token}` does the
same for mail clients' one-click unsubscribe (the `List-Unsubscribe-Post` header every email
carries).

The never-contact list is the recruiter's people with `do_not_contact` set
(`api/app/routes/never_contact.py`). `GET /api/never-contact` lists them with the reason,
`POST /api/never-contact {value}` adds an email address or a LinkedIn profile URL as `by_you`
(someone Parley hasn't met yet is added as a person, so finding them later still matches; any
of a person's addresses finds them), and
`DELETE /api/never-contact/{person_id}` lifts an entry the recruiter added. An entry from an
opt-out, a bounce or a complaint can't be lifted: the route answers 409.

A bounce (`mail.record_bounce`) marks the address it bounced from `invalid`. If the person has
another address that isn't invalid, that's all: they stay contactable, their workflow carries on
and the next email goes to that address (the activity row `person.address_bounced` says so).
The email that bounced stays as it was. Once every address they have is invalid, the bounce
puts them on the list as `bounced` and moves them to the `bounced` stage in every search
(section 4.1), not `declined`. A complaint puts them on the list at once, whatever
addresses they have.

## 5. Files in R2

Files are private: CVs and job descriptions are personal data. They're served through short-lived
signed URLs, not cached on a public CDN.

Keys follow the owner, so deleting an account is one prefix delete:

```
u/{user_id}/s/{search_id}/{uuid}-{name}     job descriptions, exports and chat attachments for a search
u/{user_id}/p/{person_id}/{uuid}-{name}     a person's LinkedIn profile PDF
u/{user_id}/t/{uuid}-{name}                 attachments in the Today conversation
```

A row holds the key and the name: `search.brief.source.file`, `person.origin.file` and
`turn.attachments`. No table lists files, because no screen does. A brief's source is the job
description: the attached description file, or the pasted message when there is none. A CSV of
people sent in the same message is imported as people and never becomes the source.

`POST /api/files` takes a PDF, a text file or a CSV export, extracts its text (`app.extract`)
and stores the original and the text under the recruiter's prefix in `STORAGE_URL`: the
search's folder when `search_id` is given, the Today folder otherwise. The web app doesn't
send `search_id`, so its uploads start in the Today folder. The key it returns goes in the chat
message's `files`. Locally `STORAGE_URL` is a folder (`.storage`). The file card's `open`
action answers a short-lived signed URL to read the original in either backend.

A Today file moves into a search's folder when it becomes that search's file: when it's sent
in the search's thread (`POST /api/chat` with `search_id`), or when the Planner makes it a
brief's source (`write_brief`, for a description attached on Today). The move copies the file
and its text into `u/{user_id}/s/{search_id}/` under the same `{uuid}-{name}` and points every
row that names it at the copy: the brief's source, the chat's attachments and file cards, and
the people imported from it. The original is deleted by the next sweep once no row names it,
so a turn that fails after the copy never loses the file.

The day workflow's retention sweep (the `sweep` activity) deletes files instead of an R2
lifecycle rule, so the rules live in code with the rest of retention:

- **A search's files** (its job description, files sent in its thread and the CSVs and PDFs
  people were imported from) go 30 days after the search closed, as one prefix delete,
  recorded once as a `search.files_removed` activity row. Files are kept per search, not per
  person: when one person imported from a file is reduced or deleted, the file keeps their
  data until that sweep.
- **Today files** go 30 days after upload. A Today file a search still uses, stored before
  files moved, is moved into that search at the sweep instead of deleted.
- **A person's prefix** goes when the sweep deletes or reduces the person.

Production refuses to start unless `STORAGE_URL` is `r2://{bucket}` (or another S3-compatible
`s3://` bucket) with its credentials set.

## 6. Retention and deletion

The numbers are the ones proposed in
[`research/backend-core-2026-11-30.md`](research/backend-core-2026-11-30.md) section 1.3, still
to be confirmed (decision 4 in its section 6).

- **Unengaged people.** A person sourced from a provider gets `delete_after` set to 90 days
  ahead. The day workflow's sweep deletes them, their addresses and their R2 prefix, when it
  passes. Approving
  them in any search, sending to them or hearing back from them clears it, unless they opted
  out, bounced or complained (the opt-out confirmation doesn't stop the clock).
- **Closed searches.** Closing a search sets `delete_after` to 30 days ahead on its people who
  were never contacted, unless they're in another open search.
- **Never contact.** A person with `do_not_contact` is never deleted outright. They're reduced
  to name, email addresses (all of them) and LinkedIn: their profile and files go, and the evidence their candidates'
  verdicts quoted is blanked (the line and result stay, so the fit does), so finding them again
  still matches and stays blocked. When that happens depends on the reason:
  - a bounce is reduced the moment it puts them on the list, in the same transaction (the
    `person.do_not_contact` activity row stays). That's the bounce from their last usable
    address; one from an address while another still works reduces nothing (section 4.4);
  - an opt-out or a complaint is reduced by the next sweep;
  - an entry the recruiter added (`by_you`) is reduced 90 days after they added it
    (`do_not_contact_at`), whatever clock the person had before. Lifting it before then puts
    the person back on their usual clocks.
- **The chat.** Deleting or reducing someone also replaces their name (the whole name, in any
  case), every email address they have and LinkedIn URL with "someone" in every stored turn of the recruiter's,
  so neither the recruiter nor the Planner reads them again. A partial match, such as a longer
  name or an address on another domain, is left alone.

| What | Kept until |
| --- | --- |
| A sourced person never engaged | 90 days after they were found |
| A search's people never contacted | 30 days after it closed, unless they're in another open search |
| Someone whose every address bounced | Reduced at once |
| An opt-out or a complaint | Reduced by the next daily sweep |
| A `by_you` entry | Reduced 90 days after it was added |
| A search's files | 30 days after it closed |
| Today files | 30 days after upload, unless they moved into a search |
- **Account deletion.** `DELETE /api/me` deletes an account:
  - deletes the `user` row, which cascades to everything else;
  - deletes the `u/{user_id}/` prefix in R2;
  - terminates the recruiter's search, candidate and mailbox workflows and deletes their daily
    schedule;
  - revokes the Gmail grant with Google;
  - deletes the Neon Auth account and its sessions (section 2.1), and clears the
    `parley_session` cookie.

  From the moment the deletion starts until an hour after it, the API refuses the account's
  sessions, so a request in another tab can't make the row again while it goes. If the
  deletion fails before it commits, the account works again at once.

  If Neon Auth's database can't be reached, the Parley account is still deleted and the API logs
  that the Neon account is left behind. Signing in again with that account after the hour starts
  a new, empty one. The refusal is held by the API instance that ran the deletion; another
  instance can still serve a session it has cached until its 15-minute token runs out.

## 7. Derived, not stored

| Value | From |
|---|---|
| Effective rules for a search | `user.rules` merged with `search.rules` |
| Proposed | `stage = 'new'` and `fit` at or above `brief.line` |
| Needs you | Open decisions, plus connections with `status = 'failed'` |
| The search status line | Counts of candidates by stage, and the earliest `next_step.at` |
| Funnel, reply rate, trends | Counts over `candidate` and `message` |
| Contacted | At least one sequence message sent to the candidate (`app.stats.contacted`). Today's funnel, the People tabs, a search's pipeline strip and the people card count it the same way, so it includes people who replied or declined since |
| Handed off | `stage = 'handed_off'`, or an open `handoff` decision while the hand-off waits in Needs you (`app.stats.handed_off`). The decision stays open until the recruiter takes over or marks it handled |
| Sends today | Sent outbound emails for the recruiter since local midnight, plus attempts under way that started today |
| The morning brief's facts | Activity since the last brief, and open decisions |
| Spend against budget | Sums over `activity.data` |
| A person's timeline | Their candidates' messages across searches |

## 8. Changes from the MVP's schema

The MVP had seven tables (`user`, `connection`, `search`, `candidate`, `message`, `log`,
`block`). The baseline migration replaced them with nine tables, and 0006 added `person_email`
for the tenth:

| MVP | Now |
|---|---|
| `candidate` is the human and their place in a search | Split into `person` and `candidate` |
| `message` holds chat and correspondence | Chat moves to `turn`; `message` is correspondence only, with `direction` and `key` |
| Needs you is derived from five tables | `decision` rows |
| `log` holds everything, including agent steps | `activity` holds readable events; steps go to Temporal history and traces |
| `block` table, including a global list | `person.do_not_contact` and `user.rules.exclude`; the global list goes |
| Uploads referenced by key in JSON, stored locally | The same keys, in R2 |
| `search.status` live | `running` |
| `search.next_source_at` | The search workflow's schedule |
| `user.rules.approval` | `autonomy`, with the new `autopilot` level |
| `brief.sequence`, `brief.handoff` | Move to `rules` |
| Email status from the latest log row | `person_email.status` and `checked_at`, per address |
| Fit derived on read | `candidate.fit`, stored and recomputed |

There was no production data, so this landed as a fresh baseline migration rather than a chain
of changes.

## 9. Open points

- **Retention periods.** 30 and 90 days, as proposed in the research doc, until confirmed.
- **Calendar connection.** The `calendar` provider is reserved for call booking, which follows
  launch.
- **Provider-side work not built yet.** No cache of provider responses, and PDL's
  subject-request opt-outs aren't acted on (`pdl.md` section 8).
- **Teams.** Everything is scoped by `user_id`. Teams would add an organisation to `user` and
  change the scoping, which this model doesn't do yet.
