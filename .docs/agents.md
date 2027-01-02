# Parley: agent runtime

How Parley's agents run in the final product, written 2026-12-01. It builds on
`product.md` (what the recruiter sees) and `data-model.md` (the tables). It's built: the
Temporal worker in `api/app/worker.py` replaced the MVP's polling worker in commit `b26fb07`.

Agents run on Temporal, in Python, with Postgres as the product's source of truth. Each agent
talks to a model through one interface with three implementations: Claude, Gemini and the
scripted fake used by tests.

## 1. The parts

| Part | Runs in | Does |
|---|---|---|
| API | FastAPI process | Serves the web app, runs chat turns (streaming), applies the recruiter's actions, signals workflows |
| Temporal | Temporal Cloud in production; the Temporal dev server locally | Holds timers, waits, retries and schedules |
| Worker | `python -m app.worker` | Hosts the workflows and activities. Every model call, provider call and database write a workflow makes happens in an activity here |
| Postgres | Neon in production; Docker locally | Everything the product shows |
| R2 | Cloudflare | Uploaded files |

The rules that keep this simple:

- **Workflows decide, activities act.** Workflow code is deterministic: it reads its inputs,
  waits, and chooses the next activity. Activities do the I/O: database writes, Gmail, people
  providers, and model calls.
- **Every activity is idempotent.** Writes are keyed (`message.key`, `decision (workflow_id,
  key)`, `candidate (search_id, person_id)`), so a retried activity finds its earlier result.
- **Postgres is the truth.** A workflow that wakes on a signal re-reads the row it's about. A
  duplicate or late signal finds nothing new to do.
- **The web app reads only Postgres.** It never queries Temporal. What a workflow is waiting for
  is mirrored into `candidate.next_step` and the search status line.
- **One voice, one write path.** Parley is the only agent that speaks in a thread. Every `turn`
  row is written through one function that takes the thread's lock (section 3.4). Workers never
  write turns.

The agent architecture is option 3 of
[`research/agent-architectures/report.md`](research/agent-architectures/report.md): one
conversational agent, workflows in code deciding what runs next, narrow workers in clean
contexts, and a Guard that checks outbound text.

## 2. Workflows

| Workflow | Id | Started by | Lives |
|---|---|---|---|
| `SearchWorkflow` | `search:{id}` | Start on the plan card | Until the search closes |
| `CandidateWorkflow` | `candidate:{id}` | Approving a person | Until a final stage |
| `MailboxWorkflow` | `mailbox:{connection_id}` | Connecting Gmail | While the connection is healthy |
| `DayWorkflow` | `user:{id}:day` | A Temporal schedule at `brief_at`, in the recruiter's time zone | One run per day |

Long-lived workflows call `continue_as_new` after a bounded number of iterations, so their
history stays small. Signals that carry meaning (`send_now`, a send held by the limits,
`rubric_changed`, `find_more`) are kept in the workflow's input, so they survive it.

A start or signal the API couldn't deliver (Temporal briefly unreachable) is logged and dropped.
A waiting workflow also re-reads Postgres every six hours (`recheck` in
`app/workflows/shared.py`), so a lost signal delays it rather than stranding it. To recover
workflows that never started or work a lost signal left behind, the worker reconciles as it
starts and hourly (`app/reconcile.py`, in batches of 500, every start with Temporal's use-existing
policy, so a duplicate is harmless):
- a `SearchWorkflow` for every running or paused search;
- a `CandidateWorkflow` for every working candidate whose workflow hasn't finished (`next_step`
  isn't `none`), for a paused candidate whose workflow ended, and for approved people with nothing
  written yet in a search whose credits were raised in the last three hours;
- `reply_received` for every reply that has gone five minutes unread with no reply decision, in
  any search, closed ones included, so an opt-out is always applied;
- a start for every approved closing note or opt-out confirmation, in any search;
- `pipeline_changed` for every running search with a Find more from the last day that no round
  has searched for since. The request is its `search.find_more` activity row, written with the
  request, and `search.look` reports it, so the workflow runs the round even when the
  `find_more` signal was lost. The workflow keeps the time of the last request it acted on
  (`SearchInput.more_seen`), so a delivered signal and the stored request run one round;
- a `MailboxWorkflow` for every Gmail connection.

Each pass also syncs every recruiter's daily schedule and removes the schedules of recruiters
who are gone. Passes come hourly, sooner under `TIME_SCALE` (no more often than once a minute).
Outside production, recruiters the demo seed marked `demo.seeded` are left out, since no
workflow ever drove their seeded history; `make e2e` runs reconcile on that basis. That matters locally: the Temporal dev server keeps
its state in memory, so a restart of its container drops every workflow and schedule until the
worker starts again. A schedule Temporal refuses is logged and the rest are still set. Before
any of this the worker waits for the database to reach the migrations' head, and on SIGTERM it
gives running activities 290 seconds to finish (`.docs/deploy.md`, Deploy order).

### 2.1 `SearchWorkflow`

Keeps the pipeline at its target.

1. **Source a round.** If fewer than `target` people are in outreach or awaiting approval,
   run the Sourcer (an activity) for one round: query providers, merge into `person` rows,
   create `candidate` rows, find and verify emails, score.
2. **Ask or approve.** For each new candidate at or above the fit line:
   - under Review everything or Approve intros, create a `person` decision;
   - under Autopilot, approve them directly while fewer than `target` people are in outreach or
     awaiting approval. The rest stay `new`, and the workflow approves the best of them when
     the pipeline has room again.

   Approval starts that candidate's `CandidateWorkflow`.
3. **Report.** If the round found people above the fit line, call `post_update` (section 3.4)
   with a people card.
4. **Wait** until any of these:
   - the next sourcing time (daily by default);
   - a `pipeline_changed` signal (someone declined, was skipped, or finished);
   - a `rules_changed` signal;
   - `find_more` from chat;
   - `pause` or `close`.

**Other signals:**

- `rubric_changed`: recompute every candidate's fit from their stored verdicts and the new
  rubric and line (`search.rescore`, no model call), propose those who now reach the line, then
  continue. Fit and proposed are derived from the verdicts (`api/app/scoring.py`): a rubric line
  with no verdict counts as missed, and a verdict for a line the rubric no longer has is
  ignored, so editing the rubric or the bar changes them without scoring anyone again.
- `pause`: stop sourcing until `resume`.
- `close`: signal every running candidate workflow to stop (the search's messages that haven't
  gone are cancelled with the reason "Search closed", and their decisions withdrawn; the closing
  notes and opt-out confirmations aren't), create a `proposal` decision for a
  closing note to people mid-conversation who replied, set the retention clock, and finish.
  Accepting the proposal writes a fixed closing note (keyed `closing`) to each of them by
  email, approved by that answer, and starts their candidate workflows again to send it.
  Someone who never wrote back gets none: their sequence just stops. A person the recruiter
  paused gets none either, since a closed search can't be resumed.

### 2.2 `CandidateWorkflow`

Runs one person's sequence in one search: the steps in the effective `rules.sequence`.

For each step:

1. **Draft.** The Writer drafts the message (`candidate.write_step`), keyed `step:{n}`. When
   the person has no address it finds one with Findymail, and it verifies the address (work or
   personal) with MillionVerifier, and with no usable address it writes a LinkedIn note instead. When it
   produces no draft, the workflow tries again ten minutes later (`AFTER_FAILURE`), and after
   three empty attempts in a row it stops and shows "Parley couldn't write to" the person as
   their next step.
2. **Gate.** If the autonomy level requires approval for this step, create a `message` decision
   and wait for `decided`. While waiting, `next_step` reads "Waiting for you". Under Review
   everything every step waits; under Approve intros the intro waits and follow-ups are
   approved for their day; under Autopilot every step is approved (`api/app/drafts.py`). A
   LinkedIn step always waits, because Parley never sends on LinkedIn: the recruiter copies it,
   sends it and marks it sent. The Writer's tools re-read the recruiter's rules and the search
   before each call, and `draft_message` holds the search row while it gates, so a change to
   the autonomy made while a run is going applies to the draft it writes.

   When the autonomy or `answers` tighten, for one search (`searches.set_rules`) or for every
   search that inherits the account default (`PUT /api/settings`), the same gate
   (`drafts.would_ask`) runs again over the emails it already approved that haven't gone,
   including ones held by quiet hours or the daily limit. One it would now ask about goes back
   to a draft with a `message` decision, and its workflow gets an `edit` signal, so it stops
   waiting to send and waits for the recruiter instead. Emails the recruiter approved
   themselves stay approved, and so do the two fixed notes. When they loosen (Approve intros to
   Autopilot, say), the drafts waiting on a `message` decision that the gate would now approve
   alone are approved as it would have: the decision is withdrawn, the workflow gets an `edit`
   signal, and the Guard reads the draft before it goes. The send checks still hold it (pause,
   never contact, quiet hours, the daily limit). A draft the Guard stopped stays with the
   recruiter.
3. **Guard.** Before any message that would send without the recruiter approving it, the Guard
   checks it (section 4.4). A failed check turns the send into a `message` decision, with the
   Guard's reason in its payload. This also runs on answers to replies. It's the activity
   `candidate.guard`, run when an approved email has no resolved decision of the recruiter's
   and no pass for its current text (a `message.guarded` activity row with a digest of the
   subject and body). A model that can't be reached counts as a fail, so nothing unchecked
   goes. The two fixed notes (an opt-out confirmation and a closing note) skip it.
4. **Wait for the send time.** That's the step's day offset, then the send window: outside quiet
   hours and under the daily limit. `next_step` shows the time. A `send_now` signal skips the
   wait; `pause` holds it. Send now is refused, and the person sheet doesn't offer it, when
   nothing is waiting or due, or while quiet hours or the day's limit would hold the email
   anyway (the next step already says when it goes). On a "not now" check-in it carries on to
   the step the check-in drafts, so that goes at once too. The workflow drops it once nothing
   is left to send early, or once the step it drafted waits for the recruiter (what they
   approve then goes at its own time, after its grace period). A send held
   by a pause (the person's, the search's or the whole account's) shows `Paused` on the person
   sheet and in the People list, rather than the time Parley looks again. Changing the sequence
   wakes everyone whose sequence is still running, so a step they wait for moves to its new
   day; a sequence that already finished isn't started again. A step that hasn't gone is
   cancelled (its decision withdrawn) when its place in the sequence is gone or the step there
   now goes on another channel, and the step now in its place is written afresh; a new label
   alone keeps a draft or an approved message as it is. An email approved while quiet hours or
   the day's limit hold it is due when they end, so the card and the person sheet name that
   time, and changing the limits times it again. The daily limit holds it until midnight, or
   until quiet hours end when midnight falls inside them. A `rules_changed` signal
   (the limits changed, or Gmail was connected again) or a `resume` retries a send the limits,
   Gmail or a pause held, without a second grace period, since the grace period ran before it
   was held, and only while that message stays approved: one cancelled and approved again
   waits for its time and grace period like any other. Text edited while it was held hasn't had
   a grace period, so it gets one first.
5. **Grace period.** Wait a short grace period (configurable, a few minutes in production),
   during which `cancel` stops the send. It runs from when the workflow first sees the email
   approved (an edit starts it again), so an email approved for a later time (its day, quiet
   hours, the day's limit) goes at that time: the grace period is over by then, and `cancel`
   stops it until it goes. A pause doesn't stop the grace period either, so an email approved
   while paused goes as soon as Resume is pressed once its grace period is up.
6. **Send** (an activity), with the checks in `data-model.md` section 4.3 and the two-phase send.
7. **Wait for a reply** until the next step's day, or a `reply_received` signal.

A step that was cancelled (discarded, or stopped by a send check) ends the sequence there. One
cancelled before the person was last approved or picked up again is drafted afresh instead: a
person approved again after being skipped, or resumed from the card a removed exclusion opens
(the `candidate.restarted` activity row marks that), gets their sequence back.

When a reply arrives:

1. **Classify.** The Writer classifies it (an activity, structured output) and the follow-ups
   stop.
2. **Decide what to do with it:**
   - `opt_out`: record `do_not_contact`, send the short confirmation if the rules allow, finish.
     The rules allow it when `opt_out` is in `answers` and autonomy isn't Review everything.
     The confirmation is fixed text keyed `confirm:{reply id}`, the one message the send checks
     let through the never-contact list.
   - `interested`, or anything matching a hand-off trigger: create a `handoff` decision, call
     `post_update` with a card for that decision in the search's thread, email the recruiter
     (two-phase, like outreach: a retry looks in Sent before sending again),
     and set stage `handed_off` once they mark it handled.
   - `not_now`: if the rules allow, draft and send (or gate) a short answer, then set a check-in
     timer and `next_step` to `check_in`. The check-in is due 90 days after the reply at the same
     wall-clock time in the recruiter's zone, so a clock change in between doesn't move it. It's
     the sequence's next step written as a check-in, so a not-now after the last step gets no check-in, and the Writer is told not to
     offer one. A not-now the recruiter closes with Not now on the reply card gets none either.
   - `question`: draft an answer (keyed `answer:{reply id}`). Send it alone if `question` is in
     the rules' `answers` and the Writer marked its confidence high. Otherwise create a `reply`
     decision.
   - `decline`: set stage `declined` and finish.

   An answer goes alone only to a reply that came by email: Parley doesn't send on LinkedIn, so
   an answer there is always a `reply` decision.
3. **Continue.** The conversation goes on: each further reply repeats this. Only the newest
   reply is answered: when the person writes again, the earlier reply's decision is withdrawn
   and its answer is cancelled if it hasn't gone, even one approved and in its grace period. An
   earlier reply read late still counts as an opt-out, a decline or a hand-off.

A reply that arrives after Parley stopped working with the person (handed off, taken over,
declined, or the search closed) is still classified before the workflow finishes, but quietly:
an opt-out or a decline is recorded, and nothing is drafted or asked. The same holds while a
hand-off waits for the recruiter: a reply goes on the person's timeline, with no answer, no
second hand-off and no second email. A quiet reply the model can't read is retried rather than
asked about, three times at most: then Parley leaves it to the recruiter with a line in the
search's thread.

Until a reply is read, its card says Parley is reading it and offers no actions. The reading is
stored with the reply and the candidate held: if the recruiter settled the reply (or took the
person over, or they were declined) while it was being read, it counts as quiet, and the answer
the Writer drafted is cancelled rather than approved.

Reading a reply is `candidate.read_reply`, a structured call at effort `low`
(`api/app/agents/classify.py`). When the model can't read it, the reply becomes a `reply`
decision with no reading, so it waits in Needs you. A read that never finished (the worker
restarted mid-run) is retried by Temporal's activity retries, and the workflow looks again ten
minutes after the retries give up.

Parley can't read LinkedIn, so the recruiter pastes a LinkedIn reply in from the candidate's
conversation (the person card's `log_reply`). It's handled like an email reply: the follow-ups
stop, the person moves to `replied`, and any answer is drafted for LinkedIn, so it always waits
for the recruiter to copy, send and mark sent.

A message left `sending` by a send Gmail never confirmed is settled first on every turn, even at
a final stage. The send activity never sends it again: it looks in the Sent folder of the mailbox
that made the attempt and records what it finds. A miss is looked at again a few minutes later,
and a second miss fails the message for the recruiter to check Sent; a check the person or
search now fails cancels it at once (`data-model.md` section 2.6).

**Other signals:**

- `edit`: the recruiter edited the draft. Re-read it.
- `take_over`: stop drafting for this person; the recruiter writes from now on.
- `stop`: the search closed or the person was removed.

### 2.3 `MailboxWorkflow`

Watches one Gmail account.

Every `MAIL_POLL_SECONDS` (120 by default, divided by `TIME_SCALE` with a floor of 3 seconds),
the `mailbox.sync` activity reads Gmail's history since the last history id. It records each
reply on a Parley thread as an inbound `message`, then signals that candidate's workflow with
`reply_received`.

A message is a reply when it's on the Gmail thread of an email Parley sent from this mailbox,
or names one of Parley's Message-IDs in `In-Reply-To` or `References` (`api/app/mail.py`), and
it came from one of the person's addresses (any of them) or one Parley wrote to them at. It's
recorded once: Gmail's id is its `external_id`, unique per recruiter. An automatic answer, such
as an out of office, is noted but isn't a reply. A message on the thread from anyone else (a
colleague answering, the person forwarding the thread on) isn't read as theirs: the follow-ups
stop and a `handoff` decision tells the recruiter who wrote and what, once per message. Other
mail is left alone.

Each email keeps the mailbox it was sent from or arrived in (`message.mailbox`), since a Gmail
thread id means something only in its own mailbox. The first sync (after connecting, or
reconnecting after a disconnect), one after Gmail's history has expired, and one after Gmail
was reconnected as another address, catch up by reading each thread Parley wrote on from this
mailbox in the last 90 days (`users/me/threads/{id}`, the newest 500), however long ago a reply
on it came. After a reconnect as another address, a follow-up starts a new thread from the new
mailbox, and Settings names the old mailbox: replies to emails sent from it arrive there, and
Parley can't read them until it's connected again. When Postgres can't be reached while a
message is recorded, the sync stops without moving the history id on, so the next one reads it
again; only a message that can't be parsed or stored is set aside.

A bounce marks the address invalid; a complaint, or a bounce from the person's last usable
address, sets `person.do_not_contact` and signals `stop`. While another address is usable the
workflow isn't signalled and the next step goes to that address. Either counts only when the
report names an email Parley sent or arrives on its thread, and only for addresses Parley
wrote to. A
failed token marks the connection `failed`, which shows in Needs you, and the workflow waits
for `reconnected`.

**Connecting Gmail** (`api/app/routes/connections.py`). Settings sends the browser to Google's
consent screen with the `gmail.send` and `gmail.readonly` scopes, from the URL
`GET /api/connections/gmail/start` answers. Google sends it back to the web app's
`/connect/gmail`, which posts the code and the signed `state` to
`POST /api/connections/gmail/callback` with the recruiter's session. The API refuses the
callback unless the signed-in recruiter is the one who started the flow, so a consent link
someone else started can't attach their Gmail to another account. It seals the refresh token,
saves the connection and starts its mailbox workflow, and the page returns with
`?gmail=connected`, `denied` or `failed`. `{APP_URL}/connect/gmail` has to be registered as an
authorised redirect URI on the OAuth client. Connecting again after a failure sets the
connection back to `ok` and signals `reconnected`, and every candidate workflow with an approved
email held for later gets `rules_changed`, so one Gmail held goes now.

Push notifications through Pub/Sub can replace the timer later. The workflow's shape stays the
same.

### 2.4 `DayWorkflow`

Runs once a day per recruiter, from a Temporal schedule at their `brief_at` (07:00 by default)
in their time zone. It runs five activities (`api/app/activities/day.py`) one after another, so
one failing doesn't stop the rest, and each is safe to run twice on the same day:

- `day.brief` writes the morning brief to the Today conversation, through the one turn writer
  (section 3.4);
- `day.digest` sends the daily digest email from the recruiter's own Gmail;
- `day.quiet_searches` checks each running search for silence, no replies in 7 days, and
  creates a `proposal` decision when it finds one, posted to that search's thread;
- `day.skip_patterns` looks at the recruiter's recent person decisions per search, and proposes
  raising the fit line when at least three in four of its last twelve (and at least eight) were
  skips, posted the same way;
- `day.sweep` runs the retention sweep for the recruiter's expired people and files.

**The morning brief.** A recruiter gets one when they have a search that's running or paused;
drafts and closed searches don't count. It's written once per local date: the activity records
a `brief.requested` row with the date before it writes, and a `brief.sent` row marks the turn as
the day's brief, so a retry or a second run that day writes nothing more. The Planner writes it
at effort `high` from the facts of the morning (`api/app/morning.py`): what's waiting on the
recruiter, yesterday's sends and replies, the funnel and each open search. It's two sentences,
with the `needs` card and, when there's anything to count, the `stats` card. When the model
can't be used (an error, a limit, or the Today conversation's allowance is spent), the brief is
written from the facts alone, so Today always has one.

## 3. Chat

Chat turns run in the API process, not in a workflow. The recruiter is watching, the run is short
(at most 90 seconds), and streaming text back over the open request is simpler there. Anything a
chat turn starts that has to outlive it goes to a workflow through a signal or a start.

### 3.1 One turn, step by step

1. **Save the message.** `POST /api/chat` saves the recruiter's turn (`speaker = 'you'`) and
   takes a per-thread lock, so one thread runs one turn at a time.
2. **Build the context** (section 3.2).
3. **Run the Planner** with streaming. Text streams to the browser as it arrives. Each tool call
   runs in its own transaction, and a `show_*` tool attaches a card that renders as soon as the
   tool finishes.
4. **Save Parley's turn** (`speaker = 'parley'`, with the cards), and the run's outcome as one
   activity row with its token count.
5. **Signal any workflows** whose state the turn changed. Signals are sent only after the
   transaction commits.

If the connection drops mid-turn, the run still finishes and saves its turn: it lives in its own
task, and the reply is saved as it streams. The web app shows it on the next load.

The response is a stream of server-sent events (`api/app/agents/reply.py`): `message` with the
turn's id, `status` lines while a tool works, `text` as it's written, `card` as a tool shows one,
`error` when the run fails or hits a limit, and `done`, always last. When a run fails or hits a
limit, a sentence saying what happened also ends the turn's text, and the recruiter can send the
message again.

### 3.2 The context Parley sees

Each chat turn is built in the same order, so the stable parts stay cached between turns:

1. **System prompt**: Parley's base prompt and the Planner's role prompt.
2. **Tools**: the Planner's tool list, sorted.
3. **The recruiter**: name, effective rules, connections and their status.
4. **The thread's subject.**
   - In a search thread: the brief, the effective rules, the pipeline by stage with fit
     counts, the next steps due soonest, the open decisions for this search, and the activity
     since Parley's last turn.
   - On Today: every running search's status line, all open decisions in summary, and activity
     since the last turn.
5. **The conversation.** Turns in this thread, oldest first, and Parley's cards written as short
   text references, such as `[people card: 6 strong fits for Staff ML Engineer]`. Update turns
   are marked as automated events (`[update, 03:12] Priya replied and is interested`), so the
   model never reads them as something the recruiter said. The conversation stops before any
   message the recruiter sent after the one being answered, so when two messages arrive at
   once, the reply to the first doesn't act on the second.

When the conversation passes a token threshold (`FOLD_TOKENS`) or a turn count (60), the oldest
turns are folded into a summary, keeping the newest `FOLD_KEEP`. Every turn after the latest
summary is read, so none drops out of the context unfolded:

- the summary is saved as a turn with `kind = 'summary'`;
- only the turns after it are sent from then on;
- the web app doesn't show summary turns.

Parts 1 and 2 never change within a thread. Parts 3 and 4 change only when the data does. Claude
gets a cache breakpoint after parts 2 and 4. Gemini uses its implicit caching, which matches on
the same prefix.

### 3.3 What chat can do

The Planner acts for the recruiter: what they ask for in chat has the same effect as the button.

| Request | What happens |
|---|---|
| "Hiring a staff ML engineer, here's the JD" | Parse the brief (a structured call), save it, show the plan card |
| "Make the rubric weight payments more" | Edit the brief; `rubric_changed` signal to the search |
| "Find more people like Priya" | Add criteria hints; `find_more` signal |
| "Send the follow-up to Chloé now" | The person card's `send_now`; a `send_now` signal to their workflow, whose send checks still run |
| "Approve the top five" | Resolve those `person` decisions; each starts a candidate workflow |
| "Make the reply to Fatima shorter" | Writer sub-run rewrites the draft in place; the decision stays open |
| "Pause the design search" | `search.status = 'paused'`; `pause` signal |
| "Switch this search to autopilot" | Update `search.rules`; `rules_changed` signal |
| "What happened with Daniel?" | Read the person's timeline and answer, with the person card |
| "Never mention the salary range" | Add it to the brief's `guidance` section, which the Writer and the Guard read |

When a request in the Today conversation changes a search (pausing it, approving its people,
changing its rules), that search's thread also gets one update line saying what changed and
that it was asked from Today. The search thread stays a complete history of the search.

### 3.4 The thread: one writer

Every search has one thread, and Today has one. Whatever worked on a search, its history reads
as one conversation with Parley.

- **One function writes turns.** `write_turn(thread, speaker, kind, body, cards, key)` takes a
  Postgres advisory lock on the thread, the same lock a chat turn holds while it runs. An update
  that arrives during a chat turn waits for the turn to finish, then lands after it.
- **`post_update` is its activity form.** Workflows call it with an idempotency key (for example
  `handoff:{decision_id}` or `round:{search_id}:{n}`), so a retried activity posts once.
- **Update turns** have `speaker = 'parley'` and `kind = 'update'`. Their text is a short
  templated line and their cards point at live rows, so a hand-off card in the thread and the
  same decision in Needs you always agree. The morning brief is the one update whose text the
  model writes.
- **What gets posted.** Only what changes what the recruiter would do:
  - a sourcing round with people above the fit line;
  - a hand-off;
  - a proposal;
  - a search that has gone quiet;
  - a failure that stops the search, such as a provider key rejected;
  - a change made from Today.

  Routine events, such as a send or a scheduled follow-up, go only to `activity` and the brief.
- **Workers never write turns.** The Sourcer, the Writer, the single calls and the Guard return
  results to the activity that called them. The activity decides whether to call `post_update`.

### 3.5 Cards and the screens around them

A card in a turn is `{type, ref}`, such as `{"type": "plan", "ref": "search:<id>"}`, and the API
addresses one by its key, `type:ref`. `GET /api/cards?ref=plan:search:<id>` returns its current
data, and `POST /api/act {verb, ref, args}` runs one of its actions and returns the refreshed
card. Each type is one module in `api/app/cards/`, and `product.md` (Cards) says what each shows.
A key naming a type Parley doesn't know loads as an `unavailable` card.

| Card | Ref | Actions |
|---|---|---|
| `plan` | `search:<id>` | `edit_section`, `set_rules`, `start` |
| `file` | `file:<key>`, the key `POST /api/files` returned | `open` |
| `people` | `search:<id>[:<filter>[:<limit>]]`, filters `proposed`, `new`, `approved`, `skipped`, `contacted`, `declined` and `all` | `approve`, `skip`, `undo` and `open`, for one person or several |
| `person` | `candidate:<id>` | `approve`, `skip`, `undo`, `resolve`, `log_reply`, `pause`, `resume`, `send_now`, `cancel`, `take_over` |
| `draft` | `message:<id>` | `approve`, `edit`, `discard` (discarding the intro to someone approved also skips them, so their place in the pipeline is free again), `cancel` (an approved email that hasn't gone goes back for review), and for LinkedIn `copy_open` and `mark_sent` |
| `reply` | `message:<id>`, the candidate's message | `send_answer` (with optional new text, sent on the reply's thread after the send checks), `edit_answer`, `take_over` (the person moves to `handed_off` and Parley stops answering), `not_now` (closed without an answer) |
| `proposal` | `decision:<id>` | `accept`, `dismiss` |
| `resume` | `decision:<id>`, a `resume` decision | `resume` (everyone it lists is picked up where they stopped, under their search's rules: a review is asked again, a sequence restarts, and a reply the exclusion left unanswered is back in Needs you for the recruiter to answer), `dismiss` |
| `connection` | `connection:<provider>` | `reconnect` |
| `needs` | `user:<id>[:<search id>]` | `open`, which checks ownership and leaves navigation to the web app |
| `stats` | `search:<id>` or `user:<id>` | none |

The `people` card lists people best fit first, with counts for every filter. The `draft` card's
`problem` says why a message couldn't go as things stand. The `needs` card counts the six groups
of Needs you with one line each ("For Priya, Marcus and Elena") and the key of each group's
first item. The `stats` card shows the funnel (sourced, qualified, contacted, replied,
interested, handed off), the reply rate, and replies and sends per day for the last 12 days; the
recruiter's card adds a row per open search. Every decision on a person goes through `set_stage`
and writes a `candidate.<stage>` activity row (`data-model.md` section 4.1).

The routes behind the screens that aren't cards:

- **Needs you.** `GET /api/needs[?search=<id>]` groups the open decisions (hand-offs, replies,
  messages to approve, people to review and suggestions) and the connections that stopped
  working, each with its card data. `GET /api/needs/count` answers the total. Answers go
  through the decision routes, which take several decisions at once.
- **Today.** `GET /api/today` answers what the start page needs: the recruiter's first name,
  this morning's brief (or null before it's written), how much is waiting, the keys of the
  `needs` and `stats` cards, whether they have searches, and `started`, which turns true once
  they've written in the Today conversation today. Asking "what needs me?" or "how's it going?"
  in any conversation shows the `needs` or `stats` card.
- **Ground rules.** `GET` and `PUT /api/settings` are the rules. `GET /api/settings/usage` adds
  emails sent today against the daily limit and when quiet hours end, if it's quiet now.
  `GET /api/activity?decisions=true` lists the recent decisions (`app.activity.DECISION_VERBS`),
  and every activity row carries `who` and `text` in plain words, with `why` when one was
  recorded.

## 4. Agents and tools

One conversational agent, Parley, runs as the Planner role. Two workers, the Sourcer and the
Writer, run tool loops in clean contexts. Single structured calls, including the Guard, handle
the rest. All of them share one runtime loop. A role is a prompt and an allow-list of tools from
one registry.

What each one sees:

| Agent | Sees | Never sees |
|---|---|---|
| Parley (Planner) | The context in section 3.2 | Nothing is hidden; it reads more through tools |
| Sourcer | Criteria, rubric, exclusions, guidance, and the reasons behind recent skips | The thread |
| Writer | The brief including `guidance`, the effective rules, the person's profile and their message timeline | The search thread |
| Guard | The outbound text, the rules, the brief including `guidance`, and the person's last inbound message | The drafting history |

Every tool declares:

- **its input**, as a Pydantic model sent as a strict schema;
- **its effects**: `read`, `write`, `signal`, `external` (calls a provider) or `spend` (uses
  provider credits);
- **what it needs in scope**: a recruiter, a search or a candidate.

Tools check ownership against the run's recruiter before they do anything. No tool sends a
message. Sending happens only in `CandidateWorkflow` after its checks.

The shared loop is split in two. `api/app/agents/engine.py` is a pure state machine with no
I/O: `step(state, input, limits)` takes what just happened (the run started, the model replied,
a tool ran, a step ended, the deadline passed, a call failed) and returns the next state and one
command, `CallModel`, `RunTool`, `EndStep` or `Finish`. It decides when a run stops: the step
limit, the token budget, a refusal, an answer with no tool calls, or a reply cut off at
`max_tokens`. A cut-off is an error even when the reply was text only, so a chat answer that
stops mid-sentence ends with the line saying the reply couldn't finish. `run_agent` in `api/app/agents/runtime.py` is the driver. It carries out each
command (streaming the model call and retrying one that fails before it streams anything,
running a tool with its scope, ownership and credit checks, logging and committing a step with
the run's ledger row) and keeps the wall-clock deadline, then feeds the outcome back to `step`.

### 4.1 Planner

The voice of Parley in chat, and the author of the morning brief.

| Tool | Effects | Does |
|---|---|---|
| `read_search`, `read_pipeline`, `read_person`, `read_activity`, `read_decisions`, `read_stats` | read | Look things up beyond what the context holds |
| `write_brief` | write | Draft every section of the brief from a job description, creating the search if there's none |
| `set_brief_section` | write, signal | Edit the role, criteria, rubric, fit line or standing guidance |
| `set_rules` | write, signal | Change autonomy, target, sequence, answers or hand-off triggers for a search |
| `start_search`, `pause`, `resume`, `close_search` | write, signal | Control a search |
| `send_now` | write, signal | Send one person's next message now, the person sheet's Send now: refused, with when it goes, while quiet hours or the daily limit hold it |
| `decide` | write, signal | Resolve open decisions the recruiter named |
| `find_more` | signal | Ask the search to source another round now |
| `import_people` | write | Turn pasted text, a LinkedIn PDF or an export into people |
| `rewrite_draft` | write | Run the Writer inline on one draft, with a narrowed tool set |
| `propose` | write | Create a `proposal` decision |
| `show_plan`, `show_people`, `show_person`, `show_draft`, `show_reply`, `show_stats`, `show_needs` | none | Attach a card to the turn |

`write_brief` sends the job description (pasted, or extracted from a PDF or text file the
recruiter attached through `POST /api/files`) in one structured call and saves every section,
keeping the sections the recruiter set themselves (`api/app/agents/brief.py`).

`import_people` reads the latest message and its files (`api/app/imports.py`): a profile copied
from LinkedIn, LinkedIn profile URLs one per line, the PDF LinkedIn generates ("Save to PDF"),
or a CSV export from LinkedIn Recruiter, Sales Navigator or the connections export, with columns
matched by name. Anyone already in the search (the same LinkedIn URL, email or provider id) is
skipped. Every email address a profile or row gives is kept, personal and work, and someone
found again gains any address Parley didn't have (`product.md`, Privacy and compliance). Parley
writes to a personal address first. When the parser can't read a pasted profile or a PDF, the
model reads it once with structured output (`api/app/agents/profiles.py`). A CSV is
shown to the model as a preview, and the tool reads the whole file.

### 4.2 Sourcer

Runs inside `SearchWorkflow` activities. It has no chat of its own. A round scores anyone
waiting, searches People Data Labs with the brief's titles, locations and must-haves, scores who
it found and posts the proposed people in the search's conversation. Each score is one
structured call that returns `met`, `partial` or `missed` with evidence for every rubric line
(`api/app/agents/scorer.py`). Without `PDL_API_KEY` a round only scores imported people.

A round scores a large import a batch at a time for up to 10 minutes, re-reading the search and
the recruiter's rules before each batch, and stops when the search is paused or closed or
everything is paused. If people are still waiting after that, it asks for another round, which
only scores. Scoring people already in the search isn't asking for more: a round searches People
Data Labs only after the recruiter's Find more, or when the pipeline is below its target and no
full batch of 25 is waiting to be scored.

| Tool | Effects | Does |
|---|---|---|
| `search_people` | external, spend | Query People Data Labs on Parley's key (`PDL_API_KEY`), stopping once it has enough people. A refused key is logged as an error, not shown to the recruiter |
| `import_people` | write | Turn pasted text, a LinkedIn PDF or an export into people |
| `enrich_profile` | external, spend | Fill in a profile |
| `find_email`, `verify_email` | external, spend | Findymail, then MillionVerifier |
| `score` | write | Score people against every rubric line, up to 25 at a time (a structured call), and propose those who reach the line |
| `add_candidates` | write | Merge people and create candidates |

### 4.3 Writer

Runs inside `CandidateWorkflow` activities. For a rewrite asked for in chat, the Planner runs a
narrower `rewrite` role inline, with the Writer's prompt and only `read_thread`,
`draft_message`, `draft_answer`, `show_draft` and `show_reply` (`api/app/agents/roles.py`).

| Tool | Effects | Does |
|---|---|---|
| `read_thread` | read | Everything sent and received with this person |
| `find_email`, `verify_email` | external, spend | Find an address when there's none, and check them in order (personal first) until one passes |
| `draft_message` | write | Write the draft for step `n` |
| `draft_answer` | write | Write an answer to a reply, with a confidence |
| `classify_reply` | none | Intent, a one-line summary and whether a hand-off trigger matched (a structured call) |
| `show_draft`, `show_reply` | none | Cards, in the inline `rewrite` role only |

### 4.4 Single calls

Some model work isn't a tool loop but a single structured call:

- **Parse a brief**: role, criteria and rubric from a job description.
- **Score**: verdicts per rubric line, with evidence.
- **Classify a reply.**
- **Summarise a conversation** for the context fold.
- **Guard**: check one outbound message before it sends without approval. It returns pass or
  fail with a reason, checking that:
  - every claim about the role comes from the brief (no invented pay, perks or remote policy);
  - the message follows the rules, the exclusions and the brief's `guidance`;
  - no hand-off trigger is being answered instead of handed off;
  - the tone and length suit the step;
  - it's consistent with the person's last message.

These run as activities, and they're where a faster model pays off most. `LLM_CALLS` selects
their model.

### 4.5 Limits per run

- At most 12 steps, 50,000 tokens and 90 seconds per chat turn. Activities get their own limits:
  a sourcing round can take several minutes, so its start-to-close timeout is 15 minutes.
  Activities don't heartbeat, so a worker that dies mid-round is noticed when that timeout
  passes.
- A daily token allowance per recruiter, `DAILY_TOKENS` (2,000,000 by default) per day in their
  time zone, summed from the tokens on today's `run.finished` activity rows and the Guard's
  `message.guarded` rows.
- Provider credits per search: `rules.credits`, 500 by default and overridable per search. A
  sourcing round leaves a fifth of what's left for finding and verifying the addresses of the
  people approved from it. The check of an address just before a send spends one too, recorded
  on its own `email.verified` row. Once the allowance is spent, the next `spend` tool is
  refused, a send whose address needs checking waits, and a `proposal` asks to raise it. A tool
  that pays per person (filling in imported profiles, verifying each of someone's addresses)
  checks before each one and stops at 0. An import costs nothing itself, so a file or a paste is
  always added; only the fill-in waits. Raising the allowance restarts the sequence of anyone
  approved who is still waiting for their intro.

## 5. Models

`AgentLLM` is the one interface: a stream of a turn with tool calls, and a structured call
against a schema. It has three implementations:

| Setting | Implementation | Notes |
|---|---|---|
| `LLM=anthropic` | `ClaudeLLM` on the Anthropic SDK | Adaptive thinking, effort per role, cache breakpoints, strict tools, refusal fallback |
| `LLM=gemini` | `GeminiLLM` on the `google-genai` SDK | Function calling, `response_schema` for structured calls, thinking budget per role, implicit caching |
| `LLM=fake` | `FakeLLM` | Scripted; used by unit, integration and e2e tests |

The model can be chosen per use, so the comparison is easy to run and to change later:

- `LLM` sets the default.
- `LLM_CHAT`, `LLM_SOURCE`, `LLM_WRITE` and `LLM_CALLS` override it per role. A role's tool
  loop runs on that role's provider, and every structured call (brief parsing, scoring, reply
  classification, the Guard, summaries) runs on the `LLM_CALLS` provider, whichever role makes
  it (`api/app/agents/llm.py`).
- `ANTHROPIC_MODEL` (`claude-opus-5-5` by default) and `GEMINI_MODEL`
  (`gemini-3.5-flash-lite`) pick the models. Keys come from `ANTHROPIC_API_KEY` and
  `GEMINI_API_KEY`.
- `LLM=fake` makes every role fake, whatever the overrides say, so tests and `make e2e` never
  reach a real model. Production refuses it.

For example, `LLM=anthropic LLM_CALLS=gemini` keeps chat and drafting on Claude and runs
scoring and classification on Gemini.

Model calls run inside activities, so a 429 or 5xx is retried by Temporal with backoff, on top of
each SDK's own retries. Chat turns retry once in the API.

`make eval` runs against either provider (`ARGS="--llm gemini"`) so the two can be compared on
the same set: brief quality, scoring agreement, draft quality and reply classification.

## 6. Testing

| Layer | Runs | Covers |
|---|---|---|
| Unit | pytest | Shapes, rules merging, checks, context building, each model adapter against recorded responses, and the agent loop's rules on the pure engine (`api/tests/agents/test_engine.py`) |
| Workflow | pytest with Temporal's time-skipping test environment and `FakeLLM` | Every workflow's paths: approval gates, autopilot, the Guard passing and failing, reply intents, pause, close, the daily limit, quiet hours, duplicate signals, activity retries, `post_update` posting once under retry and waiting for a running chat turn |
| Integration | pytest against Postgres | API routes, decisions end to end with a test workflow client, isolation between recruiters |
| E2E | Playwright against the real API, worker, Temporal dev server and Postgres, with `FakeLLM` and fake providers | The product loop through the browser |
| Live | `make smoke-llm`, opt-in | One chat turn, one score, one classification and one Guard check against real Claude and real Gemini |

E2E runs sequences in seconds through `TIME_SCALE`: a sequence day lasts `86400 / TIME_SCALE`
seconds, and grace periods, polls and the gap between sourcing rounds scale the same way
(`app/workflows/shared.py`). `make e2e` uses 14400, so a sequence day is six seconds, and the
live suite uses 60. Times an activity returns, such as the end of quiet hours, are on the real
clock, so quiet hours and the daily limit still follow it. Production refuses to start with a
`TIME_SCALE` other than 1. `testing.md` covers the tiers in full.

## 7. Logs and errors

The API and the worker log to stdout (`api/app/observability.py`). With `LOG_FORMAT=json` (the
default in production) each line is one JSON object with the time, level, logger, message,
process, the request's id and the signed-in recruiter's id, and any extra fields; locally the
default is plain text. Every model turn is logged on the `parley.agents` logger with the tools
it called and the tokens it used, under the run's `run_id`.

Every API request gets an id (the caller's `X-Request-ID` when it's a sensible value) that comes
back in the `X-Request-ID` header and appears on each log line for that request, and one
`request` line records the route, status and duration. Paths and messages that carry a secret,
such as an unsubscribe token, a signed file link or an email address, are redacted before
they're written. An unhandled error answers 500 with the usual `{code, message}` body and the
`request_id`, so the recruiter can quote it.

With `SENTRY_DSN` set, errors and uncaught exceptions also go to Sentry, without request bodies,
cookies, query strings, user details, local variables or the model's inputs and outputs. Without
it nothing leaves the process, and production warns at startup.
