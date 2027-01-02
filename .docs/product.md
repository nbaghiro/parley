# Parley: the product

How Parley works for the recruiter, and the product decisions behind it. `data-model.md` holds
the tables behind it and `agents.md` the agents and workflows that run it.

Parley runs each search end to end. The recruiter sets the direction and the limits, and Parley
does the work: it finds people, scores them, writes to them, follows up, answers routine replies
and hands over the people who are interested. It asks the recruiter at the points they've chosen,
and whenever it isn't sure.

## Principles

1. **Everything running shows its next step.** Every search and every candidate has one line
   saying what happens next and when, for example "Follow-up 2 to Priya sends Thu 9:00 AM unless
   Priya replies", with Pause, Send now and Edit beside it.
2. **One place for everything that needs the recruiter.** Every decision from every search lands
   in Needs you as a card. Acting on the card lets the waiting work continue.
3. **Parley reports, the recruiter doesn't watch.** Work done within the rules appears in the
   morning brief, the search's thread and Activity. Anything outside the rules becomes a
   decision.
4. **Nothing acts on a timeout.** If a decision isn't answered, Parley holds and mentions it once
   in the brief. It never sends because time ran out.

## Autonomy

Each search has an autonomy level, with a default in Ground rules.

| Level | The recruiter approves | Parley does alone |
|---|---|---|
| Review everything (`everything`) | Each person, message and answer | Sourcing, scoring and drafting |
| Approve intros (`intros`, the default) | Each person and their first message | Follow-ups on schedule and routine answers |
| Autopilot (`autopilot`) | Only exceptions | Sourcing, contacting, follow-ups and routine answers |

At every level:

- the daily limit, quiet hours and the never-contact list apply;
- interest, pay, visas, terms and anything Parley rates as low confidence go to the recruiter;
- every send has a short grace period with Cancel;
- Pause works on everything, one search or one person;
- a LinkedIn step waits for the recruiter, because they send it themselves.

Parley may answer these reply intents alone under Approve intros and Autopilot: "not now" (it
schedules a check-in), questions the brief answers, and opt-outs. Interest becomes a hand-off.
Hand-offs stop at "interested" at launch; booking calls through a connected calendar comes next.

## What needs the recruiter

| Decision | The recruiter can |
|---|---|
| A person Parley found | Approve or skip |
| A message | Approve, edit or discard. Discarding an intro also skips the person |
| A reply with a drafted answer | Send it, edit it or take over |
| A hand-off | Mark it handled or reply themselves |
| A proposal, such as a rubric change | Accept or dismiss |
| The people an exclusion had stopped, after it's removed | Resume them all or dismiss |

Raising a search's fit line takes the people now below it out of Needs you, and anyone already
approved stays approved. Removing an exclusion puts the people it had stopped on one card, and
Resume picks each of them up where they stopped.

A Gmail connection that stopped working also shows in Needs you, with Reconnect. A People Data
Labs key PDL refuses doesn't: it's Parley's key, so it's logged for the operator. Needs you is
ordered by urgency, hand-offs first, and supports the keyboard (J and K to move, A approve, E
edit, S skip, O or Enter to open the person) and approving a batch at once.

## Screens

The Focus layout stays: a sidebar, one 720px column and cards.

- **Today**: greeting, a two-sentence brief of what happened, the top of Needs you, and the
  composer. Sending anything turns it into the Today conversation. A new recruiter sees a setup
  checklist under the composer (Connect Gmail, Add a postal address, Start a search), each step
  linking to where it's done; it goes once all three are done.
- **Needs you**: every open decision.
- **Searches**: each search has a header with its status line ("Running · 18 in outreach · next
  send tomorrow 9:00 AM"), a pipeline strip (Found, Approved, Contacted, Replied, Interested,
  Handed off) and its autonomy level. Below is the thread with Parley about the role, where
  Parley also posts on its own when something is worth knowing. Two more views sit behind a small
  switch: Pipeline (people by stage) and Plan (brief, rubric, sequence and the search's rules).
- **People**: everyone across searches, filtered by stage.
- **The person sheet**: profile and fit reasons, one timeline of everything sent, received and
  scheduled, and the next-step line with its controls at the top.
- **Activity**: what Parley and the recruiter did, across searches.
- **Ground rules**: limits, quiet hours, exclusions, the default autonomy level, which replies
  Parley may answer alone, the never-contact list and recent decisions.
- **Settings**: the Gmail connection, the email footer with the postal address, the brief's
  time, the theme, and Delete account.

## A search over its life

1. **Plan.** The recruiter pastes or attaches a role. Parley drafts the plan card, the recruiter
   adjusts it in chat or on the card and presses Start.
2. **Running.** Parley keeps about the target number of people in outreach (20 by default),
   sourcing more from People Data Labs when the pipeline thins. The recruiter can also add people
   from LinkedIn (pasted profiles or URLs, the profile PDF, a Recruiter export). Each person is
   scored against the rubric with reasons, and each approved person gets their own sequence.
3. **Replies.** A reply stops that person's follow-ups. Routine replies are answered within the
   rules, and interest becomes a hand-off.
4. **Pause.** Everything stops where it is and resumes from the same point.
5. **Close.** Filled or cancelled. Parley stops every sequence and proposes a short closing note
   to the people who replied and are still in conversation.

A person is written to from one search at a time. While another search is writing to them, or
for 90 days after it last did, they aren't proposed or sent to from this one
(`data-model.md` section 4.3).

Proactive work: the morning brief, topping up a thin pipeline, follow-ups on time, noticing a
search that has gone quiet, proposing rubric changes from what the recruiter approves and skips,
a daily email digest, and an immediate email for each hand-off.

## Channels

- **Email** goes from the recruiter's own Gmail, after the send checks (`data-model.md` section
  4.3), so candidates reply to a person they can look up. Outlook comes later
  (`integrations.md`).
- **LinkedIn** is manual. A sequence's LinkedIn step is a connection note or an InMail. Parley
  drafts it, the recruiter copies it, sends it from LinkedIn and marks it sent, and pastes
  replies into the person's sheet. Connecting a LinkedIn account, and Parley sending and reading
  LinkedIn messages, wait for LinkedIn's permission and a legal review (`linkedin.md`).

## Cards

Cards are how Parley shows things in the thread, on Today, in Needs you and on the person sheet;
the same components appear in each. Each card type has a Pydantic model
(`api/app/cards/<type>.py`) whose docstring is the reference for its data and actions, and one
React component (`web/src/cards/<Type>Card.tsx`). `agents.md` section 3.5 lists each card's ref
and actions and how the API loads and acts on them.

| Card | Shows |
|---|---|
| `plan` | The brief section by section, with who set each part; edit and start |
| `people` | A shortlist with fit, a one-line reason and reach; approve, skip, open |
| `person` | Profile, fit, stage, verdicts, career and reach |
| `draft` | An outbound message to approve, edit or discard; for LinkedIn, copy and open, then mark sent |
| `reply` | A reply with its intent, a summary and the answer draft; send, edit, take over, not now |
| `needs` | Counts and one line each for what's waiting |
| `stats` | Funnel, reply rate and trend |
| `proposal` | A change Parley suggests, such as a rubric change or a closing note; accept or dismiss |
| `resume` | The people an exclusion had stopped, once it's lifted; resume or dismiss |
| `connection` | A connection that stopped working, with its fix |
| `file` | Name, pages and first lines |

A `show_*` agent tool adds `{type, ref}` to the turn's cards, after checking the ref belongs to
the recruiter. The web app renders cards from a registry keyed on `type`. Card fixtures
(`web/src/cards/fixtures.ts`) cover every card type in the states worth showing, and the
component tests render them.

## Privacy and compliance

- Every query is scoped by `user_id`, through the search where a row has no column of its own.
  `api/tests/integration/test_isolation.py` walks every route with a second recruiter's ids and
  expects 404.
- Every candidate records where they came from (`person.origin`). One never-contact list covers
  every channel, every email carries an unsubscribe link, and the footer carries the recruiter's
  postal address (CAN-SPAM).
- **Personal and work addresses.** Decided 2026-12-28: Parley may email candidates at personal
  addresses as well as work ones. A person can have several addresses and all of them are kept:
  imports, People Data Labs and Findymail add every address they give beside the ones already
  stored. Every address is verified before anything is sent to it. Parley writes to a verified
  personal address first and to a work one when no personal address passes, and a conversation
  stays on the address its intro went to. A bounce marks only that address invalid and Parley
  carries on at the next usable one; the person goes on never contact (Bounced) once every
  address they have is invalid. CASL needs express or implied consent to email a personal
  address, so the recruiter is responsible for having a lawful basis for each person they
  contact.
- Scores use job-related evidence only and are presented as a priority for outreach, with the
  recruiter approving.
- Provider keys and OAuth tokens are sealed at rest; only the provider and status are ever
  returned.
- Deleting the account deletes every row, the uploaded files, the workflows and the Neon Auth
  account, and revokes the Gmail grant (`DELETE /api/me`, Settings' Delete account,
  `data-model.md` section 6).

Sign-in, sessions and CSRF are in `auth.md`, and the terms each data provider sets are in
`pdl.md` and `integrations.md`.

## Design system

The layout comes from Parley Focus (`design/d2-parley-focus.html`) and the colour and type from
Iteration A (`design/d8-parley-topbar.html`); `design/README.md` says which parts of each still
apply.

### Tokens

Defined as CSS variables on `[data-theme]` in `web/src/ui/tokens.css` and mapped into Tailwind's
theme.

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

### Type and layout

- **Fonts:** Newsreader (400, 500, 600, italic) for Parley's messages and headings, Geist
  (400 to 700) for the interface, Geist Mono for numbers and times. Self-hosted through
  `@fontsource` packages rather than loaded from Google at runtime.
- **Sizes:** interface 14px, Parley's prose 17px with 1.6 line height, the Today question 44px.
- **Layout:** sidebar 232px (collapsible to a 60px rail), conversation column 720px centered,
  composer floating at the bottom of the column, side panels 384px, the candidate sheet 560px
  from the right, and a phone layout. The sizes are in `web/src/index.css`.
- **Motion:** new messages fade up over 200ms; nothing else animates. Respect
  `prefers-reduced-motion`.

### Components

The shared parts are in `web/src/ui`, with Radix primitives where behaviour is involved
(dialog, popover, dropdown, tooltip); the thread and composer are in `web/src/thread`, and the
shell, candidate sheet and command panel in `web/src/app`.

| Component | Notes |
|---|---|
| `Sidebar` | Logo, New search (N), Today, Needs you and People, the searches with a status dot, then Activity, Ground rules, Settings and the recruiter with sign-out. Collapses to a 60px rail |
| `TopBar` | A context chip saying what the page is about, and actions on the right |
| `Thread` | Day dividers, the recruiter's bubbles on the right, and Parley's turns with the mark, the time, prose and cards. Updates Parley posts on its own are marked as updates |
| `Composer` | Auto-growing textarea, attach button, the autonomy line, send; suggestion chips above |
| `Sheet` | The candidate sheet, a modal panel over the thread; on a phone it covers the page |
| `CommandPalette` | ⌘K: jump to a page, open a search, find a person or start a new search |
| `Card` and its parts | Header, rows, footer, and the `need` variant with an amber edge |
| Small parts | `Avatar`, `FitScore` (bar and number), `Pill`, `Button` (primary, default, ghost; sm), `Checkbox`, `Kbd`, `Spark` (inline trend), `Field`, `EmptyState`, `ThemeSwitch` |

## Decisions

Settled product decisions. Sign-in is in `auth.md` and hosting in `deploy.md`.

| Area | Decision |
|---|---|
| Name | Parley. The public pages and `deploy.md` use the `parleyhq.ai` domain |
| User | One recruiter per sign-up. No organizations, teams or roles yet |
| Pilot users | Solo recruiters and hiring managers. Hiring managers may want different wording on some screens; the data model doesn't change |
| Market | Canada and the US, in English. People search is limited to those two countries |
| Start page | Today opens on a centered prompt ("What should we work on, Avery?") with a two-sentence morning summary and what needs the recruiter |
| Agents | One assistant called Parley. The Planner talks to the recruiter, and the other roles work for it. Each role runs on Claude or Gemini, set by the `LLM_*` settings (`agents.md` section 5) |
| People data | Included in the plan, on Parley's own People Data Labs key (`pdl.md`). Apollo was dropped on 2026-12-05 (`integrations.md`) |
| Stack | FastAPI, SQLAlchemy, Postgres 18, Temporal, React, Vite, Tailwind. One API process, one Temporal worker, one database |
| Pricing | Decided 2026-11-29. One plan: $99 per recruiter per month, or $990 a year, in USD, without sales tax (Parley doesn't collect it yet). A 14-day trial starts at sign-up and includes everything. When it ends without a plan chosen, searches pause and nothing more is sent; data stays until the account is deleted. A plan chosen during the trial is first charged when the trial ends. Cancelling keeps access to the end of the paid period (`billing.md`) |
| Company | Parley is operated by GalleoApp, Inc. (Vancouver, BC). The Privacy Policy and Terms name it, with British Columbia law. The company, contact addresses, price, trial and the legal pages' date live in `web/src/lib/site.ts` |

The public pages (home, how it works, pricing, security, privacy, terms, contact) are in
`web/src/screens/marketing/`. Signed-out visitors get the home page at `/`, and anyone can open
the others. They render without waiting on the session, stay in the light theme, and describe
Parley as it will work at launch, so the launch checklist in `plan.md` lists what has to be true
before they go live.
