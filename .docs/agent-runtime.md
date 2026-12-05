# Parley: agent runtime

How Parley's agents run in the final product, written 2026-12-01. It builds on
`product-vision.md` (what the recruiter sees) and `data-model.md` (the tables). It's built: the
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
workflows that never started, the worker reconciles as it starts and hourly: it starts a `SearchWorkflow` for every
running or paused search, a `CandidateWorkflow` for every working candidate whose workflow hasn't
finished (`next_step` isn't `none`), and a `MailboxWorkflow` for every Gmail connection, all with
Temporal's use-existing policy (`app/reconcile.py`). `make e2e` turns this off
(`RECONCILE_WORKFLOWS=false`) so the seeded demo accounts stay still.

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

- `rubric_changed`: rescore every candidate (an activity), then continue.
- `pause`: stop sourcing until `resume`.
- `close`: signal every running candidate workflow to stop, create a `proposal` decision for a
  closing note to people mid-conversation, set the retention clock, and finish. Accepting the
  proposal writes a fixed closing note (keyed `closing`) to each of them by email, approved by
  that answer, and starts their candidate workflows again to send it.

### 2.2 `CandidateWorkflow`

Runs one person's sequence in one search: the steps in the effective `rules.sequence`.

For each step:

1. **Draft.** The Writer drafts the message (an activity), keyed `step:{n}`.
2. **Gate.** If the autonomy level requires approval for this step, create a `message` decision
   and wait for `decided`. While waiting, `next_step` reads "Waiting for you".
3. **Guard.** Before any message that would send without the recruiter approving it, the Guard
   checks it (section 4.4). A failed check turns the send into a `message` decision, with the
   Guard's reason in its payload. This also runs on answers to replies. It's the activity
   `candidate.guard`, run when an approved email has no resolved decision of the recruiter's
   and no pass for its current text (a `message.guarded` activity row with a digest of the
   subject and body). A model that can't be reached counts as a fail, so nothing unchecked
   goes. The two fixed notes (an opt-out confirmation and a closing note) skip it.
4. **Wait for the send time.** That's the step's day offset, then the send window: outside quiet
   hours and under the daily limit. `next_step` shows the time. A `send_now` signal skips the
   wait; `pause` holds it. Send now is refused when nothing is waiting or due, and the workflow
   drops it once nothing is left to send early. A `rules_changed` signal (the limits changed)
   retries only a send the limits held, without a second grace period.
5. **Grace period.** Wait a short grace period (configurable, a few minutes in production),
   during which `cancel` stops the send.
6. **Send** (an activity), with the checks in `data-model.md` section 4.3 and the two-phase send.
7. **Wait for a reply** until the next step's day, or a `reply_received` signal.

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
     timer and `next_step` to `check_in`.
   - `question`: draft an answer (keyed `answer:{reply id}`). Send it alone if `question` is in
     the rules' `answers` and the Writer marked its confidence high. Otherwise create a `reply`
     decision.
   - `decline`: set stage `declined` and finish.
3. **Continue.** The conversation goes on: each further reply repeats this.

A reply that arrives after Parley stopped working with the person (handed off, taken over,
declined, or the search closed) is still classified before the workflow finishes, but quietly:
an opt-out or a decline is recorded, and nothing is drafted or asked.

A message left `sending` by a send Gmail never confirmed is settled first on every turn, even at
a final stage: the send activity looks in Sent and records it, or cancels or holds it when the
checks no longer pass (`data-model.md` section 2.6).

**Other signals:**

- `edit`: the recruiter edited the draft. Re-read it.
- `take_over`: stop drafting for this person; the recruiter writes from now on.
- `stop`: the search closed or the person was removed.

### 2.3 `MailboxWorkflow`

Watches one Gmail account.

Every two minutes, an activity reads Gmail's history since the last history id. It records each
reply on a Parley thread as an inbound `message`, then signals that candidate's workflow with
`reply_received`.

Bounces and complaints set `person.do_not_contact` and signal `stop`. A failed token marks the
connection `failed`, which shows in Needs you, and the workflow waits for `reconnected`.

Push notifications through Pub/Sub can replace the timer later. The workflow's shape stays the
same.

### 2.4 `DayWorkflow`

Runs once a day per recruiter, from a schedule at `brief_at`:

- writes the morning brief to the Today conversation through `post_update`, built from activity
  since the last brief and the open decisions;
- sends the daily digest email;
- checks each running search for silence, for example no replies in 7 days, and creates a
  `proposal` decision when it finds one, posted to that search's thread;
- looks at the recruiter's recent person decisions per search, and proposes a rubric change when
  the skips show a clear pattern, posted the same way;
- runs the retention sweep for the recruiter's expired people and files.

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

If the connection drops mid-turn, the run still finishes and saves its turn. The web app shows it
on the next load.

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
   model never reads them as something the recruiter said.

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

### 4.1 Planner

The voice of Parley in chat, and the author of the morning brief.

| Tool | Effects | Does |
|---|---|---|
| `read_search`, `read_pipeline`, `read_person`, `read_activity`, `read_decisions`, `read_stats` | read | Look things up beyond what the context holds |
| `write_brief` | write | Draft every section of the brief from a job description, creating the search if there's none |
| `set_brief_section` | write, signal | Edit the role, criteria, rubric, fit line or standing guidance |
| `set_rules` | write, signal | Change autonomy, target, sequence, answers or hand-off triggers for a search |
| `start_search`, `pause`, `resume`, `close_search` | write, signal | Control a search |
| `decide` | write, signal | Resolve open decisions the recruiter named |
| `find_more` | signal | Ask the search to source another round now |
| `import_people` | write | Turn pasted text, a LinkedIn PDF or an export into people |
| `rewrite_draft` | write | Run the Writer inline on one draft, with a narrowed tool set |
| `propose` | write | Create a `proposal` decision |
| `show_plan`, `show_people`, `show_person`, `show_draft`, `show_reply`, `show_stats`, `show_needs` | none | Attach a card to the turn |

### 4.2 Sourcer

Runs inside `SearchWorkflow` activities. It has no chat of its own.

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
| `find_email`, `verify_email` | external, spend | Find and check the address when the Sourcer didn't |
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
  a sourcing round can take several minutes, and Temporal's heartbeat timeout covers it.
- A daily token allowance per recruiter, summed from `activity.data`.
- Provider credits per search: `rules.credits`, 500 by default and overridable per search. A
  sourcing round leaves a fifth of what's left for finding and verifying the addresses of the
  people approved from it. Once the allowance is spent, the next `spend` tool is refused and a
  `proposal` asks to raise it. Raising it restarts the sequence of anyone approved who is still
  waiting for their intro.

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
- `LLM_CHAT`, `LLM_SOURCE`, `LLM_WRITE` and `LLM_CALLS` override it per role.
- `ANTHROPIC_MODEL` and `GEMINI_MODEL` pick the models.

For example, chat on Claude with scoring and classification on Gemini.

Model calls run inside activities, so a 429 or 5xx is retried by Temporal with backoff, on top of
each SDK's own retries. Chat turns retry once in the API.

`make eval` runs against either provider (`ARGS="--llm gemini"`) so the two can be compared on
the same set: brief quality, scoring agreement, draft quality and reply classification.

## 6. Testing

| Layer | Runs | Covers |
|---|---|---|
| Unit | pytest | Shapes, rules merging, checks, context building, each model adapter against recorded responses |
| Workflow | pytest with Temporal's time-skipping test environment and `FakeLLM` | Every workflow's paths: approval gates, autopilot, the Guard passing and failing, reply intents, pause, close, the daily limit, quiet hours, duplicate signals, activity retries, `post_update` posting once under retry and waiting for a running chat turn |
| Integration | pytest against Postgres | API routes, decisions end to end with a test workflow client, isolation between recruiters |
| E2E | Playwright against the real API, worker, Temporal dev server and Postgres, with `FakeLLM` and fake providers | The product loop through the browser |
| Live | `make smoke-llm`, opt-in | One chat turn, one score, one classification and one Guard check against real Claude and real Gemini |

E2E runs sequences in seconds through `TIME_SCALE`: a sequence day lasts `86400 / TIME_SCALE`
seconds, and grace periods and polling intervals scale the same way. Production refuses to start
with a `TIME_SCALE` other than 1.
