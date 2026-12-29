# Parley: implementation plan

Written 2026-11-27 as the plan for the MVP, built for one recruiter working alone. Milestones M0
to M6 are built (section 13), and the runtime has since moved onto Temporal. This file keeps the
product decisions, the design system, integrations, security, testing, the risks and the launch
blockers. How the system works today is in two other docs:

- [`data-model.md`](data-model.md): the ten tables, their JSON shapes, files, retention and
  deletion.
- [`agent-runtime.md`](agent-runtime.md): the Temporal workflows, the agent roles and their
  tools, the models, the Guard and the limits on each run.

Sections 4, 6, 7 and 8 used to describe the MVP's schema, API, agent loop and polling worker.
They're now short pointers to those docs, and the section numbers are kept so references to
sections 12 and 15 still hold.

## 1. Settled decisions

| Area | Decision |
|---|---|
| User | One recruiter per sign-up. No organizations, teams or roles in the MVP. |
| Layout | Parley Focus (`.docs/design/d2-parley-focus.html`): a 232px sidebar, one 720px conversation column, cards in the thread, and context in a slide-over only when asked for. |
| Colour and type | From Iteration A (`.docs/design/d8-parley-topbar.html`): Newsreader for Parley's prose, Geist for the interface, Geist Mono for figures; light and dark themes (section 3). |
| Start page | Today opens on a centered prompt ("What should we work on, Avery?") with a two-sentence morning summary and what needs you. Sending anything turns the page into the Today conversation, with the composer at the bottom. |
| Channels | Email from the recruiter's Gmail. LinkedIn through the recruiter's own LinkedIn: Parley drafts, the recruiter sends. No automated LinkedIn sending. |
| Market | Canada and the US, English. |
| Data | Ten tables: `user`, `connection`, `search`, `person`, `person_email`, `candidate`, `message`, `turn`, `decision`, `activity` ([`data-model.md`](data-model.md)). |
| Agents | One assistant called Parley. The Planner talks to the recruiter, and the other roles work for it. Each role runs on Claude or Gemini, set by the `LLM_*` settings ([`agent-runtime.md`](agent-runtime.md)). |
| Autonomy | A recruiter default, overridable per search: `everything` (approve every send), `intros` (approve the first message to each person) or `autopilot`. |
| Stack | FastAPI, SQLAlchemy, Postgres 18, Temporal, React, Vite, Tailwind. One API process, one Temporal worker, one database. |

## 2. The loop the MVP has to make work

1. **Plan.** The recruiter pastes or attaches a job description. The Planner replies with a
   `plan` card. The recruiter edits it in chat or on the card, then starts the search.
2. **Candidates.** The recruiter adds people from LinkedIn (pasted profile text, the profile PDF
   LinkedIn generates, or a Recruiter export), and the Sourcer searches People Data Labs on
   Parley's own key. Each candidate is scored against the rubric, with reasons.
3. **Approve and draft.** The recruiter approves people from a `people` card. Parley finds and
   verifies an email address (a work one when it can) and the Writer drafts the intro.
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

Card fixtures (`web/src/cards/fixtures.ts`) cover every card type in the states worth showing,
and the component tests render them.

## 4. Data model

The schema, the JSON shapes, what's derived rather than stored, and the stage moves are in
[`data-model.md`](data-model.md). The tables are in `api/app/tables.py`, the shapes in
`api/app/shapes.py` and the stage moves in `api/app/stage.py`.

## 5. Cards

Each card type has a Pydantic model (`api/app/cards/<type>.py`), a loader that builds it from a
reference, a list of actions, and one React component (`web/src/cards/<Type>Card.tsx`). Each
model's docstring is the reference for its data and actions.

| Card | Ref | Shows |
|---|---|---|
| `plan` | search | The brief section by section, with who set each part; edit and start |
| `people` | search + filter | A shortlist with fit, a one-line reason and reach; approve, skip, open |
| `person` | candidate | Profile, fit, stage, verdicts, career and reach |
| `draft` | message | An outbound message to approve, edit or discard; for LinkedIn, copy-and-open and mark sent |
| `reply` | message | A reply with its intent, a summary and the answer draft; send, edit, take over, not now |
| `needs` | user | Counts and one line each for what's waiting |
| `stats` | search or user | Funnel, reply rate and trend |
| `proposal` | decision | A change Parley suggests, such as a rubric change or a closing note; accept or dismiss |
| `connection` | provider | A connection that stopped working, with its fix |
| `file` | upload key | Name, pages and first lines |

**Rules:**

- A `show_*` agent tool adds `{type, ref}` to the turn's cards. The tool checks the ref belongs
  to the recruiter.
- `GET /api/cards?ref=...&ref=...` returns the current data for each ref.
- `POST /api/act` takes `{verb, ref, args}`, runs the action in one transaction, writes an
  activity row and returns the refreshed card. Agents call the same functions through their
  tools.
- The web app renders cards with a registry keyed on `type`. An unknown type renders as a link.
- The same components appear in the thread, on Today, on Needs you and in the candidate sheet.

## 6. API

The API serves its OpenAPI schema at `/docs`, and `make gen-api` generates the web app's types
from it (`web/src/lib/api/schema.d.ts`). All routes are under `/api` and need a Neon Auth bearer
token (section 10), except health, the dev routes and unsubscribe.

## 7. Agents

Roles, tools, prompts, models and limits are in [`agent-runtime.md`](agent-runtime.md) sections
3 to 5. CI never calls a live model; `make smoke-llm` is the opt-in live check.

## 8. Worker

The worker runs the search, candidate, mailbox and day workflows on Temporal
([`agent-runtime.md`](agent-runtime.md) section 2). The send checks are in `api/app/checks.py`:
the candidate's stage still allows the send, nothing is paused, the person isn't on the
never-contact list or the account's exclusions, the address is usable, the step's day has come,
sends today are under the daily limit, it's outside quiet hours, and the Gmail connection works.
A check that a person wasn't contacted from another search in the last 90 days isn't built. Every outbound email gets the
footer and an unsubscribe link.

## 9. Integrations

| Service | Use | Key | Notes |
|---|---|---|---|
| Anthropic | Agent work | Platform | `ANTHROPIC_API_KEY` |
| Google Gemini | Agent work, per role | Platform | Chosen per role by the `LLM_*` settings |
| Temporal | Workflows | Platform | The dev server in `docker-compose.yml` locally, Temporal Cloud with an API key in production |
| Gmail API | Send and read replies | Recruiter OAuth | Scopes `gmail.send` and `gmail.readonly`. The read scope is restricted: unverified apps work for up to 100 named test users whose sign-in lasts seven days. Google's verification and security assessment are still to do. |
| Findymail | Find a work email | Platform | Under review. Its pricing page allows embedding, but its acceptable use policy bans use for a third party's benefit ([`research/email-data/`](research/email-data/README.md)). |
| MillionVerifier | Verify before sending | Platform | Under review ([`research/email-data/`](research/email-data/README.md)) |
| People Data Labs | Search and profile enrichment | Platform (`PDL_API_KEY`) | Every search runs on Parley's key, within the search's credit allowance. Showing PDL people to customers needs a PDL agreement ([`pdl.md`](pdl.md) section 2). Apollo was dropped 2026-12-05. |
| Neon Auth | Sign-up, sign-in, one-time codes, Google sign-in, and their mail | Platform | The `parley` Neon project: the `dev` branch for local work and tests, `main` for production |
| Object storage | Uploaded files | Platform | A local folder in development, Cloudflare R2 in production ([`data-model.md`](data-model.md) section 5) |

`.env.example` lists every environment variable, with a comment on each.

## 10. Security and compliance

- Sign-in is Neon Auth, reached through the API's `/api/auth` routes. The session is the
  `parley_session` cookie (`HttpOnly`, `SameSite=Lax`, `Secure` on https). For each request the
  API gets the session's JWT from Neon and verifies it against
  `{NEON_AUTH_URL}/.well-known/jwks.json` (EdDSA; `iss` and `aud` are the auth URL's origin; the
  key set is cached and refetched on an unknown `kid`). It requires `emailVerified`, then finds or
  creates the `user` row by `sub`. A session Neon no longer knows is a 401; Neon unreachable is a
  503. A Neon JWT sent as a bearer header is refused.
- CSRF: a POST, PUT, PATCH or DELETE carrying the cookie needs an `Origin` of APP_URL or one of
  `TRUSTED_ORIGINS`, or it gets 403. CORS allows the web origin only.
- Passwords and verification belong to Neon Auth; Parley never stores or logs a password. The
  sign-in routes have per-IP and per-address limits in front of Neon's, and wrong passwords and
  unknown addresses get the same answer. With `AUTH_DEV_ISSUER=true` the API also trusts tokens
  signed by a local Ed25519 key, and with `AUTH_STAND_IN=true` it swaps Neon for an in-memory
  stand-in, both for tests and e2e; production refuses to start with either on.
- Provider keys and OAuth tokens sealed at rest; only the provider and status are ever returned.
- Every query is scoped by `user_id`, through the search where a row has no column of its
  own. A test walks every route with a second recruiter's ids and expects 404.
- Provenance on every candidate (`origin`), one never-contact list across channels, unsubscribe
  in every email, and the postal address in the footer (CAN-SPAM).
- Parley emails people at personal and work addresses, and every address is verified before
  anything is sent to it. A person can have several addresses and all of them are kept; Parley
  writes to a verified personal one first and to a work one when no personal address passes.
  CASL needs express or implied consent to email a
  personal address, so the recruiter is responsible for having a lawful basis for each person
  they contact (decision 8 in section 15).
- Scores use job-related evidence only and are presented as a priority for outreach, with the
  recruiter approving.
- Deleting the account deletes every row (cascades), the uploaded files, the workflows and the
  Neon Auth account, and revokes the Gmail grant (`DELETE /api/me`, Settings' Delete account,
  [`data-model.md`](data-model.md) section 6).

## 11. Repository and tooling

The root `README.md` covers the layout, the `make` targets and the local ports.

- **Backend checks:** ruff (lint and format), mypy strict, pytest with a real Postgres.
- **Frontend checks:** `tsc --noEmit`, ESLint, Vitest for logic, Playwright for flows.
- **CI:** both sides on every push, Postgres as a service, no live provider or LLM calls.

## 12. Testing

- **Unit:** fit and proposed, sequence step, what needs you, every send check, `set_stage`, each
  card loader and action, import parsers on real samples.
- **Integration:** every route against Postgres, recruiter isolation, provider adapters with
  `respx`, Gmail history parsing and reply matching, workflows against Temporal's test server.
- **Agents:** scripted `FakeLLM` runs per trigger, asserting the rows, activity entries and cards they
  produce, and that nothing sends beyond what the recruiter's autonomy allows.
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
  database, the API with `AUTH_DEV_ISSUER=true`, `FakeLLM` and fake Gmail, PDL,
  Findymail and MillionVerifier, the worker, and the web on :8034 with
  `VITE_AUTH_PROVIDER=dev`, plus a second copy on :8035 with the production sign-in screens
  against the API's `/api/auth` routes and `AUTH_STAND_IN=true` (an in-memory stand-in for Neon
  Auth: the code is always `000000`, and Google is a page the API serves; `TRUSTED_ORIGINS`
  names :8035; specs in `web/e2e/neon/`), then runs the specs; CI runs the same. A milestone
  isn't done until the surfaces it adds or changes are covered. Specs live in
  `web/e2e/<surface>.spec.ts`. `page.route` only injects failures, holds a request back to show a loading state, or stubs a third-party page;
  `npm run lint` runs `web/scripts/check-e2e-mocks.mjs`, which fails on a `route.fulfill` that
  answers 2xx with a JSON body made up in a spec (a deliberate exception says
  `e2e-mocks: allow` and why).

## 13. Milestones

All built. Each ended with every check passing and a commit.

| Milestone | What it added | Commit |
|---|---|---|
| M0 | Repository, compose, the API and web scaffolds, CI | `40287bd` |
| M1 | Schema, our own sign-in, the log writer, the app shell | `19aeb31`, `dc7fb7a` |
| M1a | Neon Auth in place of our own sign-in, and the dev issuer for tests | `c72a984` |
| M2 | Agent runtime, the Planner, streaming chat, cards, files, the plan card | `14a59dc` |
| M3 | Imports, PDL and Apollo, scoring, the people and person cards | `f0b5d79` |
| M4 | Gmail, email finding and verification, drafts, sending, unsubscribe | `5c7162d` |
| M5 | Replies, bounces, answers, hand-offs, Needs you, the conversation view | `6135965` |
| M6 | Today, the morning summary, Ground rules, the eval set, logs and Sentry | `551e2cd` |

Since then: wider end-to-end coverage (`35076e0`), the public site (`f7a4105`), and the move to
Temporal with the nine-table baseline, autonomy levels, decisions and the Guard (`b26fb07`).

Manual steps still open: Google's verification, onboarding pilot recruiters as Gmail test users,
and the production deploy on Render.

**After the MVP:** agent activity with undo, Outlook, ATS import, teams and organizations,
billing, an official LinkedIn integration, call booking.

## 14. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Google verification takes longer than the pilot | Pilot limited to 100 test users with weekly sign-in | Start in M4; keep the pilot small |
| LinkedIn imports are clumsy | Recruiters don't bring candidates | Test the PDF and CSV flows with pilot recruiters early in M3; PDL enrichment from a URL as a fallback |
| Scores disagree with the recruiter | Trust drops | The eval set; reasons on every score; the recruiter can edit the rubric and the line |
| Drafts sound generic | Low reply rates | Writer prompt grounded in one specific reason from the profile; recruiter edits feed the eval set |
| Email deliverability | Bounces hurt the recruiter's domain | Verification before every send, a conservative daily limit, never reusing an address that bounced |
| Token cost per search | Margin | Effort per task, caching, batch scoring, daily caps per search |

## 15. Decisions made after the plan

Decided by Naib on 2026-11-27, with decisions 6 and 7 added on 2026-11-29. Decision 2 (sign-in)
was built in M1a and revised on 2026-12-07.

1. **Name.** Parley stays. We'll pick an available domain before launch.
2. **Sign-in.** Email and password plus Google sign-in, both through Neon Auth (Neon's managed
   Better Auth), with an emailed code as an option. Its users, sessions and verification records
   live in the `neon_auth` schema of the same Neon database. Revised by Naib on 2026-12-07 and
   built the same day ([`neon-auth-plan.md`](neon-auth-plan.md)).
   - **The API talks to Neon, not the browser.** The web app calls the API's routes under
     `/api/auth`, and the API keeps Neon's session in a first-party `parley_session` cookie. A
     cookie on Neon's own domain would be third-party once Parley has its own domain, and Safari
     and Firefox block or partition those. The `@neondatabase/neon-js` SDK is gone from the web
     app.
   - **How people sign in.** Sign-up takes a name, email and password, and a six-digit code
     verifies the address. After that, sign-in is email and password, an emailed code, or
     Google. "Forgot password" sends a code and sets a new password. The first sign-in by code
     or Google removes any password set before the address was proven, so a stranger who signed
     up with someone else's address can't keep a way in.
   - **What this replaced:** M1 built its own password hashing, verification, reset, lockout,
     throttles and sessions; M1a moved them to Neon Auth with the browser holding Neon's session.
     The `user` table keeps the Parley fields and points at the Neon Auth user id. The API adds
     its own per-IP and per-address limits on the sign-in routes in front of Neon's.
   - **Tests and local work.** `AUTH_STAND_IN=true` swaps Neon for an in-memory stand-in (every
     code is `000000`), which Playwright's sign-in specs run against. The development issuer and
     its demo accounts stay. `make neon-check` checks the real protocol against the `dev` branch.
   - **Still to do:** Neon's settings for each branch (the application name in its emails,
     revoking sessions on a password reset, trusted origins), our own Google OAuth client before
     inviting partners, and Resend as custom SMTP once the domain exists
     ([`neon-auth-plan.md`](neon-auth-plan.md) sections 5 and 6).
   - **Gmail stays separate.** Google sign-in asks only for basic profile scopes. Connecting Gmail
     for sending and reading replies is still its own OAuth grant with the restricted scopes in
     section 9, and still needs Google's verification.
   - Password hashes can't be migrated out of Neon Auth later.
3. **Hosting.** Render for the API (web service) and the worker (background worker). The database
   is on Neon. Workflows run on Temporal Cloud. Files go to Cloudflare R2 (`data-model.md`).
4. **Pilot users.** Solo recruiters and hiring managers. Hiring managers may want different wording
   on some screens; the data model doesn't change.
5. **Repository.** A public repository on Naib's GitHub profile. Before the first push: check that
   no secrets are in the history and add a licence decision.

6. **Pricing.** One plan: $99 per recruiter per month, or $990 a year, in USD with taxes added.
   A 14-day trial starts at sign-up and includes everything. When it ends without a plan chosen,
   searches pause and nothing more is sent; data stays until the account is deleted. Cancelling
   keeps access to the end of the paid period. Decided 2026-11-29. People search is included,
   on Parley's own People Data Labs key, and Apollo is dropped (2026-12-05, `connections.md`).
7. **Company.** Parley is operated by GalleoApp, Inc. (Vancouver, BC). The Privacy Policy and Terms
   name it, with British Columbia law.
8. **Personal email addresses.** Decided by Naib on 2026-12-28. Parley may email candidates at
   personal addresses as well as work ones, which replaces the work-only rule section 10 used to
   set. Personal addresses come first for candidates, and a person can have several addresses:
   imports, People Data Labs and Findymail add every address they give beside the ones already
   stored, Parley writes to a verified personal address before a work one, and a conversation
   stays on the address its intro went to. The same verification and send checks apply to every
   address, and never contact covers the person, so it holds whichever address they use. A
   bounce marks only that address invalid and Parley carries on at the next usable one; the
   person goes on never contact (bounced) once every address they have is invalid (decided
   2026-12-28).

### Launch blockers from the public site

The public pages (home, how it works, pricing, security, privacy, terms, contact) describe
Parley as it will work at launch. Signed-out visitors get the home page at `/`, and anyone can
open `/how-it-works`, `/pricing`, `/security`, `/privacy`, `/terms` and `/contact`
(`web/src/screens/marketing/`). They render without waiting on the session and stay in the
light theme. The company, the plan's price and trial, and the date the legal pages last changed
live in `web/src/lib/site.ts`; the contact addresses come from `VITE_SUPPORT_EMAIL` and
`VITE_PRIVACY_EMAIL` at build time. The Privacy Policy and Terms were drafted from what the
product does. These have to be true before it goes live:

- [ ] Billing with Stripe: the trial clock from sign-up, choosing monthly or annual, pausing
      searches when a trial ends without a plan, cancelling from Settings, renewal and receipts.
- [x] Deleting an account from Settings. Settings has a Delete account control, and
      `DELETE /api/me` deletes the rows, files and workflows, revokes the Gmail grant and removes
      the Neon Auth user and its sessions ([`data-model.md`](data-model.md) section 6).
- [ ] The domain, and `VITE_SUPPORT_EMAIL` and `VITE_PRIVACY_EMAIL` pointing at real mailboxes.
- [ ] A lawyer's review of the Privacy Policy and Terms.
- [ ] The service providers listed in the Privacy Policy match production (Temporal Cloud and R2
      included; the sign-in email sender is still open).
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

### Carried over from the backend research

Points from [`research/backend-core-2026-11-30.md`](research/backend-core-2026-11-30.md) that no
newer doc covers yet:

- **Legal questions to settle in writing.** PDL's acceptable use policy bans "evaluating a
  consumer for employment", which an AI-ranked shortlist may fall under. Apollo's standard terms
  limit it to internal use. CASL implied consent and GDPR Article 14 notices for sourced
  candidates. (Sections 1.2 and 1.8 of the research.)
- **Sourcing work not built.** Excluding people we already
  hold from PDL queries, a 24-hour cache of provider responses, and acting on PDL's
  subject-request opt-outs.
- **Gmail and LinkedIn.** Google's CASA assessment for the restricted read scope, and LinkedIn's
  User Agreement section 8.2 on automation (section 2 of the research).
- **Vendor choice for email finding and verification.** See
  [`research/email-data/`](research/email-data/README.md).

### Still open

- The domain.
- The sign-in email sender.
