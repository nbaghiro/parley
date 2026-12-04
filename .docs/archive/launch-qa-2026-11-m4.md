# Launch QA

> **Archived 2026-12-04.** A QA pass written at M4 against the MVP's polling worker, seven-table
> schema and approval modes. Most of its "Not built yet" items were built in M5, M6 and the
> Temporal move, and several of the test files it cites no longer exist. Kept for its ticket
> format and walk structure, which a fresh pre-launch checklist can reuse.

The launch QA plan for Parley: a pass across every product surface of the recruiter's web app, its sign-in, the API and the worker, as 9 areas and 31 tickets. Parley is part way through its MVP. Milestones M0 to M4 of `plan.md` are built: the schema and the shell (M1), sign-in through Neon Auth (M1a), the conversation, the Planner and the plan card (M2), candidate imports, People Data Labs and Apollo, scoring and the people and person cards (M3), and outreach from the recruiter's Gmail with the send checks, unsubscribe and the never-contact list (M4). M4 is in the code and the README but wasn't committed when this plan was written. Replies, hand-offs and Needs you (M5) and Today's conversation, the morning summary, Ground rules, the eval set and error reporting (M6) are still to build, and nothing is deployed. Each ticket is one outcome a recruiter can rely on, and it passes when its QA steps pass locally and on production. Each lists the tests that prove it, the tests still to write and what only a person can check.

This file is the ticket plan. The facts behind it are in `plan.md` (the decisions, the data model, the cards, the worker, the integrations and the milestones; its section 15 wins over the sections above it) and the repository's `README.md`, which describes what each milestone built. The layout and copy follow `design/d2-parley-focus.html`, with colour and type from `design/d8-parley-topbar.html`. Where this file and one of those disagree about how something works, that document wins and this file is corrected.

Linear tracks status. Each area is a project, each ticket an issue whose description is the ticket's text below, and each dependency a `blocks` relation from the prerequisite to the ticket that waits on it. None of these exist yet, so the Linear column reads TBD until they're created. The board's columns are the dev flow: Backlog, Selected for dev, In progress, Ready for review, In production and Done. Its rows are the areas in the order below, which is the order a recruiter meets them. The first eight areas are the product, each a group of functionality that can be walked end to end; the last, Platform and launch, covers the API and the worker, Parley on the live Claude API, phones and accessibility, production and a full day of real use.

## How tickets work

- **This file and Linear are the plan.** Don't create a ticket for every piece of work. Work on a capability belongs to the ticket that already covers it: update that ticket's steps, Automated by or To automate lines rather than opening a new one.
- **A new ticket is a new user outcome** that no ticket covers and that can be tested on its own in one QA session. Small fixes, follow-ups and new test cases go on the ticket they serve. Agree a new ticket with Naib before creating it.
- **A ticket moves through the dev flow.** Selected for dev, then In progress (run its steps locally and fix what comes up), Ready for review (the pull request with the fixes), In production (merged and deployed; run its steps on production) and Done once they pass there. A ticket with nothing to fix skips Ready for review.
- **Nothing is deployed yet.** Section 15 of the plan puts the API and the worker on Render and the database on Neon; the domain and file storage aren't chosen, and the deploy is listed as manual and later in M6. Until then every ticket's production line waits, and a ticket can reach In production only after "Production: hosting, storage, monitoring and backups" is Done. Production steps then use throwaway accounts that you delete afterwards, and made-up job descriptions and candidates, never a real person's profile.
- **Gmail is limited to named test users.** Sending needs the restricted `gmail.readonly` scope alongside `gmail.send`. Until Google verifies the app, a Gmail connection works only for up to 100 test users added to the OAuth client, and their grant lasts seven days. Add every Gmail address you test with to that list.
- **Not built yet** marks something the docs plan for the MVP that the code doesn't do. Each one names the milestone that builds it. Build it under that ticket, or agree with Naib to move it after launch and mark that line Not doing. Billing, teams and organizations, Outlook, ATS import, an official LinkedIn integration and agent activity with undo are planned for after the MVP and have no tickets here.
- **A failure stays on its ticket.** Record what failed on the ticket and move it back to In progress. Only open a separate issue for a bug that blocks other tickets.
- **An area is done when its tickets are Done and its walk passes.** Each area opens with its outcome and a walk: one pass through the area as a real recruiter would use it. Run it once its tickets are Done, then mark the Linear project Completed. A failure goes back on the ticket that covers it.
- **This file comes first.** Change a ticket's text here, then copy it to the Linear description so the two match word for word. Status lives only in Linear (and Not doing for anything dropped).
- **Dependencies are rare.** `make seed` creates six demo accounts, one per stage a recruiter passes through: `new` (nothing set up), `drafting` (a search drafted, not started), `started` (a search live, nothing sourced), `active` (a few weeks in, with work waiting), `outreach` (Gmail connected and drafts waiting, no quiet hours) and `wrapped` (between roles). With the development issuer on, the sign-in page lists them under "Sign in as", so most tickets start from one of them. A ticket depends on another only when it needs something that ticket's flow creates, such as a connected Gmail or a sent intro.
- **Two ways to run it locally.** The *fake stack* is what the tests use: `make up`, `make seed`, then `AUTH_DEV_ISSUER=true VITE_AUTH_PROVIDER=dev LLM=fake FAKE_PROVIDERS=true make api worker web`, and open http://localhost:8030. FakeLLM plays the Planner, the Sourcer and the Writer, and Gmail, People Data Labs, Apollo, Findymail and MillionVerifier are in-process fakes whose magic keys and codes are listed in the README (a key starting with `bad` is refused, a phrase like "simulate an error" in a message reaches a failure). The *live stack* is the same without those four settings: Neon's `dev` branch for sign-in, `ANTHROPIC_API_KEY`, a Google OAuth client, `FINDYMAIL_API_KEY` and `MILLIONVERIFIER_API_KEY` in `.env`, and your own People Data Labs or Apollo key in Settings. Run each ticket on the fake stack first, then the steps that touch a real service on the live stack.
- **Done stays done through automation.** CI runs on every push: the API job (ruff, mypy strict and pytest against a real Postgres, including the recruiter isolation harness), the web job (ESLint, `tsc`, Vitest and the production build), `make e2e` (Playwright on Chromium against the real API, worker and a fresh `parley_e2e_test` database, with the fake stack and three copies of the web app: the dev sign-in, a stand-in for Neon behind the production sign-in screens, and the real Neon SDK against Neon-shaped answers) and a check that the generated API types are current. No job calls Neon, Anthropic, Google or a provider. A change that breaks a Done ticket fails CI before it merges. Retest a Done ticket by hand only when a change touches its By hand only steps.
- **Every ticket uses one layout:** Covers, Before you start, Where to test (one line each for local and production), QA steps (each with its expected result), Done when, By hand only (when needed), Automated by, To automate and Depends on. Each carries an Automation label, in the table below and in Linear, that follows from those lists: Automated when its tests cover every step and it has no By hand only or To automate lines, Partly automated when it has a test and still has one of those lines, and Manual when it has no test yet.
- **Test names** are written as `e2e: <spec in web/e2e> › <test>` for Playwright, `api: <file in api/tests>` for pytest and `web: <file in web/src>` for Vitest. A spec, file or folder named without a test means every test in it.
- **Ports.** Parley owns the 803x block: the web app on 8030 (http://parley.localhost through the dev proxy in `local.yaml`), the API on 8031 (http://api.parley.localhost, with `/docs`), Postgres on 8032, and for `make e2e` the API on 8033, the fake-Neon web app on 8034 and the Neon SDK web app on 8035. `make e2e` serves its main web app on 8030 too, so stop `make web` before running it. The design references are at http://gallery.parley.localhost.

| Area                                | Ticket                                                                | Linear | Automation       |
| ----------------------------------- | --------------------------------------------------------------------- | ------ | ---------------- |
| 1. Get started and accounts         | The marketing page                                                    | TBD    | Partly automated |
| 1. Get started and accounts         | Sign-up and sign-in with an email code or Google                      | TBD    | Partly automated |
| 1. Get started and accounts         | Staying signed in, signing out and returning to the page              | TBD    | Partly automated |
| 1. Get started and accounts         | The account and deleting it                                           | TBD    | Partly automated |
| 2. The shell and Today              | The shell: sidebar, top bar, routes, shortcuts and themes             | TBD    | Partly automated |
| 2. The shell and Today              | Today: the prompt, what needs you and starting a search               | TBD    | Partly automated |
| 2. The shell and Today              | The morning summary and the Today conversation                        | TBD    | Manual           |
| 3. The search conversation and plan | New search: pasting or attaching a job description                    | TBD    | Partly automated |
| 3. The search conversation and plan | The conversation: replies, cards, limits and About this search        | TBD    | Partly automated |
| 3. The search conversation and plan | The plan card: editing, starting, pausing and closing a search        | TBD    | Partly automated |
| 4. Candidates and sourcing          | Importing people from LinkedIn                                        | TBD    | Partly automated |
| 4. Candidates and sourcing          | People search keys: People Data Labs and Apollo                       | TBD    | Partly automated |
| 4. Candidates and sourcing          | The Sourcer: daily sourcing and finding more people                   | TBD    | Partly automated |
| 5. Scoring and review               | Fit scores and their reasons                                          | TBD    | Partly automated |
| 5. Scoring and review               | The people card: approve, skip, undo and the keyboard                 | TBD    | Partly automated |
| 5. Scoring and review               | The candidate sheet                                                   | TBD    | Partly automated |
| 6. Outreach and sending             | Connecting Gmail                                                      | TBD    | Partly automated |
| 6. Outreach and sending             | Finding and verifying a work email, and the Writer's drafts           | TBD    | Partly automated |
| 6. Outreach and sending             | The draft card: approve, edit, discard and LinkedIn notes             | TBD    | Partly automated |
| 6. Outreach and sending             | Sending: the send checks, quiet hours, the daily limit and follow-ups | TBD    | Partly automated |
| 6. Outreach and sending             | Unsubscribe, the never-contact list and bounces                       | TBD    | Partly automated |
| 7. Replies and Needs you            | Replies: reading Gmail, stopping follow-ups and the reply card        | TBD    | Manual           |
| 7. Replies and Needs you            | Hand-offs and taking over a conversation                              | TBD    | Manual           |
| 7. Replies and Needs you            | Needs you: reviewing every search in one place                        | TBD    | Manual           |
| 8. Rules and settings               | Settings: approval, limits, quiet hours, footer and hand-off rules    | TBD    | Partly automated |
| 8. Rules and settings               | The Ground rules screen                                               | TBD    | Manual           |
| 9. Platform and launch              | The API, the worker and the app when something is down                | TBD    | Partly automated |
| 9. Platform and launch              | Parley on the live Claude API: limits, cost and the eval set          | TBD    | Partly automated |
| 9. Platform and launch              | Phones, keyboard, screen readers and other browsers                   | TBD    | Partly automated |
| 9. Platform and launch              | Production: hosting, storage, monitoring and backups                  | TBD    | Partly automated |
| 9. Platform and launch              | A full day of real use on production                                  | TBD    | Manual           |

---

## 1. Get started and accounts

A recruiter reads what Parley does on the marketing page, creates an account with an email code or Google, stays signed in while they work, and can see and remove their account.

**Walk:** In a fresh browser, open the marketing page, watch the product demo through once, press Create an account and sign up with an email you can read. Confirm the code and land on Today. Reload, close the tab and come back, then sign out from Settings and sign in again with Google on the same address.

### The marketing page

**Covers:** The page at `/` for signed-out visitors: the header with Sign in and Create an account, the hero, the looping product demo with its pause button and chapters, the "Parley does the legwork" section and its four controls, the closing section, the footer, the light theme whatever the system prefers, and the links into sign-up and sign-in
**Before you start:** A desktop browser and a phone, both signed out

**Where to test**

- **Local:** The fake stack (see How tickets work). Open http://localhost:8030 signed out.
- **Production:** Not deployed yet. Once it is, the production domain signed out.

**Not built yet:** a privacy policy and terms of service, which Google's verification of the Gmail scopes asks the home page to link to (M4), and anything the page doesn't yet describe truthfully. Today the copy says approval can be loosened "per search" (approval is one rule for every search), that hand-offs stop Parley when a candidate asks about pay and that replies come back into the conversation (both M5), and that rules can be changed from the conversation (no agent tool changes rules). Build those or change the copy before launch.

**QA steps**

1. Open `/` signed out on a computer.
   **Expect:** the page title and header name Parley; the hero reads "Paste a job description. Approve who Parley finds and what it sends." with Create an account and Sign in under it.
2. Watch the product demo, then press its pause button and press it again.
   **Expect:** it runs plan, review and approve with three invented people and loops; pause holds it and the chapters below follow the same step.
3. Read the controls section and the footer.
   **Expect:** Approval, Your mailbox, Where people came from and Hand-offs, each matching what the product does at launch; the footer names recruiters and hiring managers in Canada and the US.
4. Press Create an account, go back, press Sign in, then press the logo on the sign-in page.
   **Expect:** `/signup`, then `/signin`, then the marketing page again.
5. Set the system to dark and reload.
   **Expect:** the page and the sign-in screens stay light.
6. Open the page on a phone.
   **Expect:** the header, hero and demo fit at 16px gutters with no sideways scroll, and both buttons are easy to press.
7. Sign in, then open `/`.
   **Expect:** Today, not the marketing page.
8. Look for the privacy policy and terms from the footer.
   **Expect:** both exist and describe Gmail access, candidate data and its sources, and deletion as built.

**Done when:** A visitor understands what Parley does and how the recruiter stays in control, every claim on the page is true of the launch build, and the legal pages Google's verification needs are linked from it.

**By hand only**

- Reading the copy against the product as built, and the legal pages against what the code stores.

**Automated by**

- `e2e: marketing.spec.ts`
- `web: lib/landing.test.ts`

**To automate**

- A check that the footer links to the privacy policy and terms, once they exist.
- The page at phone width with no sideways scroll.

**Depends on:** Nothing

### Sign-up and sign-in with an email code or Google

**Covers:** `/signup` (name and email, then a one-time code) and `/signin` (email, then a code), Continue with Google, a wrong or expired code, sending a new code with its countdown, Neon's refusals, rate limits and outages, the API refusing a session Neon accepted, the token from Neon sent to the API as a bearer header, the recruiter's row made on the first request, and the development "Sign in as" list
**Before you start:** Two email addresses you can read, a Google account on one of them, and Chrome plus a second browser

**Where to test**

- **Local:** For the real screens, `make up`, then `make api web` with Neon's `dev` branch (the default `NEON_AUTH_URL` and `VITE_NEON_AUTH_URL`). Open http://localhost:8030/signup. For the demo accounts, the fake stack, where `/signin` shows "Sign in as".
- **Production:** Not deployed yet. Once it is, the production domain against Neon's `main` branch, with throwaway accounts.

**QA steps**

1. On `/signup`, press Send code with the name empty, then with a malformed email.
   **Expect:** each field says what's missing, and no code is requested.
2. Sign up with a new address and enter a wrong code, then the right one.
   **Expect:** the wrong code is refused with Neon's reason, not an outage message; the right one lands on Today with the name you gave.
3. Ask for a new code straight away.
   **Expect:** the button counts down the cooldown and then sends; a code that can't be sent shows Neon's reason and keeps you on the code step.
4. Sign out, then sign in on `/signin` with the same address and a code.
   **Expect:** no name is asked for, and you land on Today with the same searches.
5. Press Continue with Google and approve, once with a new address and once with the address that already has an account.
   **Expect:** Google's page opens and returns you signed in; the second opens the same account, not a new one.
6. With the API stopped, enter a valid code.
   **Expect:** the code step says the API can't check sign-in, and trying again once it's back goes on.
7. On the fake stack, open `/signin` and pick each demo account.
   **Expect:** each lands on its screen (`new` on an empty Today, `drafting` and the others with their searches in the sidebar), and each shows its stage in the list.
8. Read the code email and its headers.
   **Expect:** it comes from the sender set up on the Neon project, names Parley, and passes SPF and DKIM.

**Done when:** A recruiter can sign up and sign in with a code or Google without a workaround, every refusal says why, and production sign-in runs on Neon's `main` branch with Parley's own sender and Google client.

**By hand only**

- Reading real code emails from Neon and checking their headers.
- Google's real consent screen, which shows Neon's shared client unless the Neon project is given Parley's own.

**Automated by**

- `e2e: neon/signin.spec.ts`
- `e2e: neon-sdk/signin.spec.ts › signing up sends Neon the code request and the name, and the API gets the JWT from set-auth-jwt`, `› signing in to an existing account sends no name and returns to the page asked for`, `› a wrong or expired code shows Better Auth's reason, not an outage, and the right code works`, `› Neon's rate limit and an outage each get their own line`, `› Continue with Google posts the callback URL, leaves the page and comes back signed in`
- `e2e: auth.spec.ts › each demo account signs in and lands on the right screen`, `› the Sign in as list shows each account's stage`, `› a new address signs up and lands on Today`, `› any other address signs in from the sign-in page`, `› the forms say what's missing before anything is sent`
- `web: lib/auth/neon.test.ts`, `web: lib/auth/dev.test.ts`, `web: lib/auth/index.test.ts`
- `api: unit/test_tokens.py`, `api: integration/test_me.py`, `api: integration/test_dev.py`

**To automate**

- Nothing that can run without Neon. The real email and Google screen stay by hand.

**Depends on:** Nothing

### Staying signed in, signing out and returning to the page

**Covers:** The session surviving a reload, the 15-minute token refreshed before it expires, a token the API stops accepting mid-session, an unconfirmed address treated as signed out, signing out (Neon's session cleared so a reload stays signed out), a signed-out visit to a private page sent to sign in and back, `?next=` limited to Parley's own pages, and a signed-in visit to sign-in or sign-up sent to Today
**Before you start:** An account from "Sign-up and sign-in with an email code or Google"; two tabs

**Where to test**

- **Local:** The fake stack for the redirects; `make api web` against Neon's `dev` branch for refresh and sign-out against the real SDK.
- **Production:** Not deployed yet. Once it is, a throwaway account on the production domain.

**QA steps**

1. Sign in, reload, then close the browser and reopen it.
   **Expect:** still signed in on the same page.
2. Leave a signed-in tab open for 20 minutes, then open a search.
   **Expect:** it loads without a sign-in prompt; the request carries a fresh token.
3. Signed out, open a search's address, then `/settings`.
   **Expect:** each sends you to `/signin?next=...` and, after signing in, back to that page.
4. Open `/signin?next=//evil.example`, `?next=https://evil.example` and `?next=/signin`, then sign in.
   **Expect:** each lands on Today.
5. Signed in, open `/signin` and `/signup`.
   **Expect:** both send you to Today.
6. Sign out from Settings, then reload and press Back.
   **Expect:** you're on sign-in; the reload and Back stay signed out.
7. Sign in in two tabs and sign out in one, then act in the other.
   **Expect:** the other tab goes to sign in at its next request and comes back to its page after signing in.
8. On the fake stack, mint a token for an unconfirmed address and use it.
   **Expect:** the app treats it as signed out.

**Done when:** A recruiter stays signed in across a working day without interruptions, signing out ends the session everywhere, and no link can send them off Parley after sign-in.

**By hand only**

- A full day signed in against Neon's `main` branch on production, including a laptop waking from sleep.

**Automated by**

- `e2e: auth.spec.ts › a signed-out visitor is sent to sign in and back to the page they asked for`, the parameterised `a signed-out visit to ... returns there after sign-in` and `?next=... lands on Today after sign-in` tests, `› a session survives a reload, and signing out ends it`, `› a signed-in recruiter who opens sign-in or sign-up goes to Today`, `› a token the API refuses counts as signed out`, `› a token for an unconfirmed address counts as signed out`, `› sign-in shows a loading state while the session is checked`
- `e2e: session.spec.ts`
- `e2e: neon-sdk/signin.spec.ts › signing out calls Neon's sign-out, so a reload stays signed out`, `› a token close to expiry is replaced through the SDK before the next API call`
- `web: lib/router.test.ts`, `web: lib/auth/token.test.ts`

**To automate**

- Signing out in one tab sending the other tab to sign in.

**Depends on:** Sign-up and sign-in with an email code or Google

### The account and deleting it

**Covers:** The Account section of Settings (name, the email from sign-in, the line that there's no password, Sign out), and deleting an account with everything it owns: searches, candidates, messages, the log, connections and their sealed tokens, the never-contact list, uploaded files and the Neon sign-in
**Before you start:** A throwaway account with a search, an import, an uploaded file, a connected Gmail and a People Data Labs key

**Where to test**

- **Local:** The fake stack. Open http://localhost:8030/settings and use `psql` on port 8032 to look for rows afterwards.
- **Production:** Not deployed yet. Once it is, a throwaway account, then Neon's console for the sign-in.

**Not built yet:** deleting an account. Section 10 of the plan says deleting the user deletes every row (the foreign keys cascade) and the uploaded files, and `storage.delete_user` exists, but there's no route or button for it, and nothing removes the Neon Auth user or revokes the Gmail grant with Google.

**QA steps**

1. Open Settings and read Account.
   **Expect:** the name and the address you sign in with, a line saying you sign in with a code or Google so there's no password, and Sign out.
2. Press Sign out.
   **Expect:** you're on sign-in, signed out.
3. Delete the account and cancel, then delete it and confirm.
   **Expect:** cancelling changes nothing; confirming signs you out and says the account is gone.
4. Look for the account's rows and files.
   **Expect:** no `user`, `search`, `candidate`, `message`, `log`, `connection` or `block` row and no folder under `STORAGE_URL` for it remain.
5. Check Google's third-party access page for the Gmail address.
   **Expect:** Parley's access is revoked.
6. Sign up again with the same address.
   **Expect:** a new, empty account.

**Done when:** A recruiter can see who they're signed in as, sign out, and delete their account with nothing left behind that the privacy policy says goes.

**By hand only**

- Checking Neon on production for the deleted sign-in, and Google for the revoked grant.

**Automated by**

- `e2e: settings.spec.ts › the account shows the address from sign-in and no password`, `› signing out from Settings returns to sign in`
- `api: integration/test_me.py`

**To automate**

- Deleting an account end to end, with a check that every table and the storage folder are empty for it.

**Depends on:** Sign-up and sign-in with an email code or Google

## 2. The shell and Today

A recruiter finds their way round: the sidebar with every search and what needs them, the top bar, Today's prompt, and the keyboard and theme they prefer.

**Walk:** Sign in as `active`, read Today and press a search that needs you, then press N for a new search and Escape back. Collapse the sidebar, reload, switch to dark in Settings, and open Needs you and Ground rules from the sidebar. On a phone, open the sidebar as a drawer and close it.

### The shell: sidebar, top bar, routes, shortcuts and themes

**Covers:** The sidebar (logo, New search with N, Today, Needs you with its count, the searches list with counts, Ground rules, the recruiter footer), collapsing it and remembering that, the phone drawer, the top bar's context chip and need count, the routes `/`, `/new`, `/searches/:id`, `/settings`, `/rules`, `/needs` and the not-found page, N and its exceptions, the light and dark themes following the system with the Settings switch overriding it, and `/dev/cards` in development only
**Before you start:** The fake stack; the `active` and `new` demo accounts

**Where to test**

- **Local:** The fake stack. Open http://localhost:8030. For the production build, `cd web && npm run build && npx vite preview`.
- **Production:** Not deployed yet. Once it is, the production app.

**QA steps**

1. Sign in as `active` and read the sidebar.
   **Expect:** New search with its N hint, Today, Needs you with a count, each search with its count, Ground rules and the recruiter's name at the foot.
2. Press each sidebar link.
   **Expect:** each opens its screen with a matching top bar; Needs you and Ground rules show their not-yet pages until area 7 and 8 build them.
3. Press N on Today and on a search; then press it with Cmd or Ctrl held, inside a Settings field and on the signed-out marketing page.
   **Expect:** N opens New search; with a modifier, in a field and on public pages it does nothing.
4. Collapse the sidebar and reload.
   **Expect:** it stays collapsed at 60px.
5. Open another recruiter's search id, then `/nothing-here`.
   **Expect:** "Search not found" for the first and "Page not found" with a link back to Today for the second.
6. Make the searches list fail (block `/api/searches` in developer tools).
   **Expect:** the sidebar and Today say the list couldn't load, and a search still opens from its address.
7. Switch the system between light and dark, then choose a theme in Settings and reload.
   **Expect:** the shell follows the system until you choose; your choice wins and is remembered.
8. On a phone width, open the sidebar and press Escape.
   **Expect:** it opens as a drawer over the page and closes.
9. Open `/dev/cards` in development, then in the production build.
   **Expect:** the card gallery in development; "Page not found" in the build.

**Done when:** Every screen is reachable from the sidebar and by its address, the shell behaves the same in both themes and at phone width, and N never fires while typing.

**By hand only**

- Comparing the shell against `design/d2-parley-focus.html` by eye in both themes.

**Automated by**

- `e2e: shell.spec.ts › N opens New search from anywhere except a text field`, `› N with a modifier leaves the page alone`, `› N does nothing in Settings' fields`, `› N does nothing on the public pages`, `› the sidebar links open each screen`, `› a search that isn't the recruiter's, and an unknown address, say so`, `› when the search list fails, the sidebar and Today say so, and a search still opens`, `› the card gallery route is reachable`, `› the sidebar collapses and stays collapsed after a reload`, `› on a phone the sidebar opens as a drawer and closes with Escape`, the parameterised `the shell follows a ... system theme` tests
- `e2e: settings.spec.ts › the theme switch overrides the system and is remembered`
- `web: App.test.tsx`, `web: ui/theme.test.ts`, `web: ui/ThemeSwitch.test.tsx`, `web: ui/tokens.test.ts`, `web: lib/keys.test.ts`

**To automate**

- A check that `/dev/cards` isn't in the production build.

**Depends on:** Nothing

### Today: the prompt, what needs you and starting a search

**Covers:** Today at `/` when signed in: the date line, "What should we work on, <name>?", the large composer with its approval line, the list of searches waiting on you with their counts, sending a message (which offers to start a search with it), Attach pointing to New search, and the empty state for a new recruiter
**Before you start:** The fake stack; the `new` and `active` demo accounts

**Where to test**

- **Local:** The fake stack. Open http://localhost:8030.
- **Production:** Not deployed yet. Once it is, a throwaway account.

**Not built yet:** Parley answering on Today (M6). The API already answers a message with no search (`GET /api/messages?today=1` reads that thread), but the Today screen doesn't send there: it says "Parley answers inside a search for now" and offers to start a search with the message. The `needs` and `stats` cards that Today is planned to show are M6 too.

**QA steps**

1. Sign in as `new`.
   **Expect:** today's date, "What should we work on" with your first name, the composer and nothing waiting.
2. Sign in as `active`.
   **Expect:** the searches that need you, each with its count, and the total in the top bar; pressing one opens it.
3. Type a job description and press Enter.
   **Expect:** a note says Parley answers inside a search for now, with a button to start a search with the message.
4. Press that button.
   **Expect:** a new search opens with your message sent and Parley's plan arriving.
5. Use Shift+Enter, send an empty box, and press Attach.
   **Expect:** Shift+Enter adds a line; the empty box sends nothing; Attach says to attach a job description from New search.
6. Once M6 lands, send a question about a search from Today.
   **Expect:** Parley answers in the Today conversation, with cards where they help, and the page turns into that thread.

**Done when:** Today shows a recruiter what needs them across every search, and anything they type there gets an answer from Parley.

**Automated by**

- `e2e: shell.spec.ts › Today greets a new recruiter with nothing waiting`, `› Today and the sidebar show an active recruiter's searches and what needs them`, `› sending from Today offers to start a search with the message`, `› the Today composer: Send, Shift+Enter, the empty box and Attach`
- `web: lib/searches.test.ts`, `web: lib/format.test.ts`

**To automate**

- The Today conversation and its cards, with M6.

**Depends on:** Nothing

### The morning summary and the Today conversation

**Covers:** The brief job in the worker, which runs the Planner's morning summary at `brief_at` in the recruiter's time zone; the two-sentence summary and what needs you on Today; the `needs` card (counts and a line each for people, drafts, replies, changes and checks) and the `stats` card (funnel, reply rate and a 12-day trend); Today turning into the Today conversation after the first message
**Before you start:** A recruiter with two live searches, some proposed people, waiting drafts and a reply

**Where to test**

- **Local:** The live stack for the summary's wording, the fake stack for timing. Set "Write my summary of the day at" in Settings to a minute from now.
- **Production:** Not deployed yet. Once it is, a throwaway account over two mornings.

**Not built yet:** all of it (M6). Settings already saves the summary time (`rules.brief_at`), but the worker runs only the write, send and source jobs, and the `needs` and `stats` cards load as unavailable.

**QA steps**

1. Set the summary time a minute ahead and wait.
   **Expect:** one summary appears on Today: two sentences on what changed overnight and what needs you.
2. Reload and wait past the next tick.
   **Expect:** no second summary that day.
3. Read the needs card and press each line.
   **Expect:** counts for people, drafts, replies, changes and checks that match the searches; each line opens what it names.
4. Read the stats card for a search and for the account.
   **Expect:** the funnel, reply rate and 12-day trend agree with the candidates and messages.
5. Change the time zone in the quiet hours and the summary time, then wait for the next day.
   **Expect:** the summary follows the new time in the new zone.
6. Reach the daily token limit on the Today conversation, then wait for the summary.
   **Expect:** a notice explains the summary was skipped, rather than nothing appearing.

**Done when:** Each morning a recruiter opens Today to a short, accurate summary and the cards that let them act on it.

**By hand only**

- Reading summaries on real searches for accuracy and tone.

**Automated by**

- None yet.

**To automate**

- The brief job: once a day per recruiter, at `brief_at` in their zone, with FakeLLM.
- The `needs` and `stats` cards in the gallery and on Today.

**Depends on:** Today: the prompt, what needs you and starting a search

## 3. The search conversation and plan

A recruiter pastes or attaches a job description, gets a plan they can change in chat or on the card, and starts, pauses and closes the search from one conversation.

**Walk:** Press N, attach `job-description.pdf` and send. Read the plan, ask Parley in chat to change the location, change the bar on the card, open About this search, then start the search. Pause it, resume it, reload the page and scroll back to the first message.

### New search: pasting or attaching a job description

**Covers:** `/new`: the composer for a job description, attaching a PDF or text file (`POST /api/files` extracts the text and stores both under the recruiter's folder), refusing other file types, removing an attachment, Uploading and Send waiting for it, creating the search, the first message sent, the plan arriving, and the description staying put when something fails
**Before you start:** The fake stack; `web/e2e/fixtures/job-description.pdf` and a PNG to refuse

**Where to test**

- **Local:** The fake stack, then the live stack to see the Planner read a real description. Open http://localhost:8030/new.
- **Production:** Not deployed yet. Once it is, a throwaway account and a made-up description.

**QA steps**

1. Paste a job description and press Send.
   **Expect:** a search is created and opens, your message shows, and Parley replies with a plan card.
2. On a new search, attach `job-description.pdf` with no text and send.
   **Expect:** the file goes with the message as a file card, both pages are read, and the plan comes from its text.
3. Attach a PNG, then attach a PDF and remove it.
   **Expect:** the PNG is refused with the types allowed; the removed file doesn't go.
4. Attach a large PDF and press Send and Enter while it uploads.
   **Expect:** it says Uploading, and Send waits until it's done.
5. Attach a file the API can't read (an encrypted or empty PDF).
   **Expect:** a message says why it couldn't be read.
6. Make search creation fail (block `POST /api/searches`), then press Enter twice quickly once it works.
   **Expect:** the description stays in the box with the reason; the double Enter makes one search.
7. Open About this search while the new search loads.
   **Expect:** it says it's loading until the search arrives.
8. Switch to dark and repeat step 1.
   **Expect:** New search, the thread and its cards follow the theme.

**Done when:** A recruiter can start a search from a pasted or attached description every time, and never loses what they typed.

**By hand only**

- Real job descriptions from a few employers (long, bulleted, two-column PDFs) through the live Planner.

**Automated by**

- `e2e: new-search.spec.ts`
- `api: integration/test_files.py`, `api: unit/test_extract.py`
- `web: lib/api/conversation.test.ts`

**To automate**

- Nothing beyond the live-description check, which stays by hand.

**Depends on:** Nothing

### The conversation: replies, cards, limits and About this search

**Covers:** The search thread at `/searches/:id`: day dividers, the recruiter's bubbles and Parley's messages with the role in small type, replies streamed as server-sent events (status lines, text, cards, done) and saved as they stream, the composer (Enter, Shift+Enter, `/` to focus, waiting while Parley works), cards loading with a placeholder and failing with Try again, a card whose item is gone, unknown card types as a link, `notice` cards for a failed run, a run that needs too much work and the daily token limit, a broken stream, older pages on request, and the About this search panel
**Before you start:** The fake stack; a `drafting` or `started` demo account

**Where to test**

- **Local:** The fake stack. The phrases "simulate an error", "simulate a long run", "simulate the daily limit" and "simulate a slow reply" reach the failure states.
- **Production:** Not deployed yet. Once it is, a throwaway account on the live Claude API.

**QA steps**

1. Open a search with a plan.
   **Expect:** the description, Parley's reply and the plan card, with day dividers and times.
2. Send a message with Enter; add a line with Shift+Enter; press `/` from elsewhere on the page.
   **Expect:** Enter sends, Shift+Enter adds a line, `/` focuses the composer.
3. Send "simulate a slow reply".
   **Expect:** a status line shows what Parley is doing, the composer waits, and the text streams in.
4. Send "simulate an error", then press Try again on the notice.
   **Expect:** a notice says the reply couldn't finish and the message is saved; Try again resends it, with any files it carried.
5. Send "simulate the daily limit", then "simulate a long run".
   **Expect:** each ends in a warning without a retry; Dismiss resolves it, and a failed Dismiss says so and stays.
6. Start a reply and close the tab, then reopen the search.
   **Expect:** the finished reply is in the thread.
7. Make the thread, then one card, fail to load, and press Try again.
   **Expect:** each says it couldn't load and recovers.
8. Open a search with a long history.
   **Expect:** it opens on the newest page, and earlier messages load when asked for.
9. Open About this search from the context chip, then close it with its button and with Escape; open it on a new search and with the search failing to load.
   **Expect:** it shows the brief sections; on a new search it says what's missing; a failure offers Try again.

**Done when:** Every message to Parley gets a streamed reply or a plain explanation of why not, nothing a recruiter sends is lost, and the thread reads the same after a reload.

**By hand only**

- Reading real Planner replies on the live API for tone and for restating what a card already shows.

**Automated by**

- `e2e: conversation.spec.ts`
- `e2e: cards.spec.ts › the gallery shows every card in the light and dark themes`, `› each card's actions work in the gallery`
- `api: integration/test_messages.py`, `api: integration/test_cards.py`, `api: agents/test_runtime.py`
- `web: thread/stream.test.ts`, `web: thread/thread.test.ts`, `web: cards/cards.test.tsx`, `web: lib/cards.test.ts`, `web: screens/Search.test.tsx`

**To automate**

- Nothing beyond the live replies, which stay by hand.

**Depends on:** New search: pasting or attaching a job description

### The plan card: editing, starting, pausing and closing a search

**Covers:** The `plan` card: every brief section (role, objective, criteria, rubric with weights, the bar, the sequence, hand-off rules and the source) with who set it and when, editing a section on the card with checks before saving, Escape and Ctrl+Enter, changes from chat updating every plan card in the thread, sections the recruiter set kept when Parley rewrites the brief, Start (which waits for a title and a rubric) from the card or from chat, Pause and Resume in the top bar, a paused search's stored notice, and a closed search that can't change
**Before you start:** The fake stack; the `drafting` demo account

**Where to test**

- **Local:** The fake stack. Close a search with `PATCH /api/searches/{id} {"status": "closed"}` through http://localhost:8031/docs until the app has a control for it.
- **Production:** Not deployed yet. Once it is, a throwaway account.

**Not built yet:** closing a search from the app. The API closes one (`PATCH /api/searches/{id}`) and the app shows a closed search correctly, but there's no Close button in the top bar or on the card, and no Planner tool for it.

**QA steps**

1. Edit each section on the card and save, then reload.
   **Expect:** each keeps its change and is marked as set by you, with the time.
2. Enter a rubric weight of 0, an empty title and a bar of 120; press Escape in one editor and Ctrl+Enter in another.
   **Expect:** each invalid value is refused under the field before saving; Escape cancels and Ctrl+Enter saves.
3. Ask in chat to change the location and add a must-have, then ask Parley to rewrite the brief.
   **Expect:** every plan card in the thread updates; the sections you set yourself are kept, and Parley says so.
4. Make a save fail, then save again.
   **Expect:** the editor stays open with your change and the reason; the second save works.
5. Press Start on a plan with no rubric, then add one and press Start.
   **Expect:** it says what's missing; then the search goes live, the top bar and sidebar show it, and sourcing begins.
6. On another draft, ask Parley to start the search in chat.
   **Expect:** it goes live the same way.
7. Press Pause, make Pause fail once, then press Resume.
   **Expect:** a failed Pause says so and the search stays live; Pause stops sourcing and sending; Resume takes it live.
8. Close a search.
   **Expect:** no Pause, Resume, edits, Start or suggestions; imports are refused; waiting drafts can't be approved and say the search is closed.

**Done when:** A recruiter can shape the plan in chat or on the card without losing their own edits, and start, pause, resume and close a search with the app always showing its real state.

**Automated by**

- `e2e: plan.spec.ts`
- `e2e: conversation.spec.ts › changing the plan from chat updates every plan card in the thread`, `› when Pause fails the top bar says so and the search stays live`, `› a closed search reads as closed: no Pause or Resume, no edits, no Start and no suggestions`
- `api: integration/test_searches.py`, `api: agents/test_brief.py`, `api: unit/test_shapes.py`
- `web: cards/plan.test.ts`, `web: lib/validate.test.ts`

**To automate**

- Closing a search from the app, once the control exists.

**Depends on:** New search: pasting or attaching a job description

## 4. Candidates and sourcing

A recruiter brings people in from LinkedIn in whatever form they have, connects People Data Labs or Apollo if they use them, and Parley finds and scores new people every morning.

**Walk:** In a live search, paste one LinkedIn profile, attach a profile PDF and a Recruiter CSV, and paste three profile URLs. Add a People Data Labs key in Settings, ask Parley to find more people, and check that nobody appears twice and everyone has a score.

### Importing people from LinkedIn

**Covers:** The Sourcer's `import_candidates` on the latest message and its files: a profile copied from LinkedIn, profile URLs one per line (filled in from People Data Labs or Apollo when a key is connected, by name otherwise), the PDF LinkedIn makes with "Save to PDF", and CSV exports from LinkedIn Recruiter, Sales Navigator and the connections export; columns matched by name; anyone already in the search skipped; only work email addresses kept; formats the parser doesn't know read once by the model; text that isn't a profile; and a closed search refusing
**Before you start:** The fake stack; the fixtures in `web/e2e/fixtures` and `api/tests/fixtures/imports`; a live search

**Where to test**

- **Local:** The fake stack, then the live stack with your own LinkedIn exports of made-up or consenting people.
- **Production:** Not deployed yet. Once it is, a throwaway account and the same files.

**QA steps**

1. Paste a LinkedIn profile, then paste it again.
   **Expect:** one person on the people card with a score; the second paste adds no one and Parley says so.
2. Attach `linkedin-profile.pdf`.
   **Expect:** the person is read, scored and labelled as from a PDF.
3. Attach `recruiter-export.csv`, `sales-navigator.csv` and `connections.csv` in turn.
   **Expect:** everyone in each file is on the card, scored; the connections export drops personal addresses and Parley says it did.
4. With no people search connected, paste three profile URLs; then connect People Data Labs and paste three more.
   **Expect:** the first three come in by name, to be filled in later; the next three are filled in from People Data Labs, and the reply says whose profile it's reading.
5. Paste a profile without its URL, then paste its URL.
   **Expect:** still one person, now with the URL.
6. Paste a profile in a layout the parser doesn't know, then a paragraph that isn't a profile.
   **Expect:** Parley reads the first itself; the second adds no one and says no profile was found.
7. Attach `unknown-headers.csv`.
   **Expect:** no one is added, and Parley names the columns it needs.
8. Import into a closed search.
   **Expect:** it's refused.
9. Open a person from each source in the sheet.
   **Expect:** where they came from shows the kind and when, matching `candidate.origin`.

**Done when:** A recruiter can bring in people from every LinkedIn format they're likely to have, without duplicates or personal addresses, and every person arrives scored with their source recorded.

**By hand only**

- Real exports from current LinkedIn Recruiter, Sales Navigator and "Save to PDF", whose layouts change without notice.

**Automated by**

- `e2e: imports.spec.ts`
- `api: unit/test_imports.py`, `api: agents/test_sourcer.py`

**To automate**

- A sample from each LinkedIn format, refreshed when a pilot recruiter's real file fails to parse.

**Depends on:** The plan card: editing, starting, pausing and closing a search

### People search keys: People Data Labs and Apollo

**Covers:** The People search section of Settings: adding a People Data Labs or Apollo key (`PUT /api/connections/{provider}`), the key checked with the provider before saving, sealed in the database and never returned, the provider, status and last four characters shown, replacing and removing a key, Escape cancelling the editor, a key refused later marked as stopped working with a notice and Open Settings, and a failed load with Try again
**Before you start:** The fake stack; a real People Data Labs or Apollo key for the live check

**Where to test**

- **Local:** The fake stack (any key of 8 or more characters works, one starting with `bad` is refused), then the live stack with a real key. Open http://localhost:8030/settings.
- **Production:** Not deployed yet. Once it is, a throwaway account and a real key you can revoke.

**QA steps**

1. As `new`, add a People Data Labs key starting with `bad`, then a good one.
   **Expect:** the bad key is refused with the provider's reason; the good one shows as connected with its last four characters.
2. Reload and read `GET /api/connections` in the network tab.
   **Expect:** the provider, status and last four only; the key never appears in any response.
3. Replace the key, cancel a second edit with Escape, then remove it.
   **Expect:** each works; after removal the section offers to add one.
4. Add an Apollo key on its own.
   **Expect:** it connects independently of People Data Labs.
5. Make the provider refuse the key during a search (on the fake stack, a key the provider later refuses).
   **Expect:** Settings shows it stopped working, and the search thread has a notice with Open Settings.
6. Make the section's load fail.
   **Expect:** it says so with Try again.
7. Look at the `connection` row in Postgres.
   **Expect:** `secret` is sealed bytes, not the key.

**Done when:** A recruiter can connect, replace and remove their own keys, always knows whether a key works, and Parley never shows a key back to anyone.

**By hand only**

- A real key from each provider, checked and then revoked at the provider.

**Automated by**

- `e2e: provider-keys.spec.ts`
- `api: integration/test_connections.py`, `api: unit/test_people_providers.py`, `api: unit/test_crypto.py`
- `web: lib/api/connections.test.ts`

**To automate**

- Nothing beyond the real-key check, which stays by hand.

**Depends on:** Nothing

### The Sourcer: daily sourcing and finding more people

**Covers:** The source job in the worker: a live search claimed right after it starts, then each day at 05:00 in the recruiter's time zone, or when the recruiter asks Parley to find more people; scoring anyone waiting first, then searching People Data Labs (first) and Apollo with the brief's titles, locations and must-haves; nobody added twice; the proposed people posted in the conversation; a large import scored a batch at a time; the notice when no people search is connected (once, with Open Settings, and no model call); a refused key; a provider out of reach; nobody clearing the bar; and the daily token limit
**Before you start:** The fake stack; a `started` demo account; keys as each step says

**Where to test**

- **Local:** The fake stack (keys containing `unreachable` or `empty` reach those states; `WORKER_TICK_SECONDS=1` speeds it up), then the live stack with a real key.
- **Production:** Not deployed yet. Once it is, a throwaway account with a real key over two mornings.

**QA steps**

1. With no key, start a search.
   **Expect:** one Sourcer notice says no people search is connected, with Open Settings, which opens Settings; no second notice next morning.
2. Connect People Data Labs and start another search.
   **Expect:** a scored shortlist arrives in the thread on the next tick, and people on it can be approved from there.
3. Connect both keys and start a search.
   **Expect:** People Data Labs is searched first, then Apollo, and nobody appears twice.
4. With only Apollo, start a search.
   **Expect:** the shortlist comes from Apollo.
5. Use a key the provider refuses when searching, then one that can't be reached.
   **Expect:** the refused key stops the search with a notice and shows in Settings as stopped working; the unreachable one gets a notice without a fix, and its key stays connected.
6. Start the data-engineering sample description.
   **Expect:** the shortlist card says nobody clears the bar yet.
7. Ask Parley to find more people, with and without a key.
   **Expect:** with a key, a new shortlist comes in; without one, Parley says it can only score and the Sourcer's notice follows.
8. Import 200 people from a CSV.
   **Expect:** they're scored over the next ticks a batch at a time, without a new provider search, until all are scored.
9. Read `search.next_source_at` after a run.
   **Expect:** 05:00 the next morning in the recruiter's time zone.

**Done when:** Every live search gets new, scored people each morning from the recruiter's providers, and every reason it can't is shown with what to do.

**By hand only**

- Real People Data Labs and Apollo searches for a few real roles, checking the people found match the brief's titles and locations.

**Automated by**

- `e2e: sourcing.spec.ts`
- `api: agents/test_sourcer.py`, `api: integration/test_worker.py`, `api: unit/test_worker.py`

**To automate**

- The 05:00 schedule across a time zone change.

**Depends on:** The plan card: editing, starting, pausing and closing a search

## 5. Scoring and review

A recruiter sees every person scored against their rubric with evidence for each line, approves or skips from the card or the sheet, and can undo any decision.

**Walk:** In the `active` account, read the people card, move with J and K, select two with X and approve them, undo, then open one person with Enter, read every rubric line and skip them with S. Change a rubric weight on the plan and check the scores move.

### Fit scores and their reasons

**Covers:** The Scorer's one structured-output request per person, returning `met`, `partial` or `missed` with evidence for every rubric line; the fit score (met 1, partial 0.5, missed 0, weighted, 0 to 100), proposed (still new and at or above the bar) and the one-line reason derived from those verdicts, so editing the rubric or the bar changes them without rescoring; job-related evidence only; and the eval set that checks scores against a recruiter's own judgements
**Before you start:** The fake stack, then the live stack; a search with scored people

**Where to test**

- **Local:** The fake stack for the arithmetic, the live stack for real verdicts.
- **Production:** Not deployed yet. Once it is, a throwaway account with made-up profiles.

**Not built yet:** the eval set and `make eval` (M6): ten job descriptions and 50 anonymised profiles with a recruiter's judgements, run by hand before any prompt, model or effort change. Until it exists, scoring quality is checked only by reading.

**QA steps**

1. Open a scored person and add up their verdicts against the rubric weights.
   **Expect:** the fit score matches the formula.
2. Change a rubric weight on the plan card, then the bar.
   **Expect:** scores and who's proposed change at once, with no new model call in the log.
3. Read the reason on the people card for five people.
   **Expect:** each names the strongest evidence and any missing must-have in one line.
4. Score a profile with no evidence for a line.
   **Expect:** that line is `missed` with evidence saying what's absent, not invented.
5. Score two otherwise identical profiles that differ only in a name, age or photo cue.
   **Expect:** the same verdicts; nothing about protected characteristics appears in any evidence.
6. Run `make eval` once it exists.
   **Expect:** scoring agreement with the recruiter's judgements at or above the bar Naib sets.

**Done when:** Every score can be traced to evidence in the profile, it moves when the recruiter changes the rubric, and scores agree with a recruiter often enough to trust as an outreach priority.

**By hand only**

- Reading scores on real roles with a pilot recruiter, and the protected-characteristics check.

**Automated by**

- `api: unit/test_scoring.py`, `api: agents/test_scorer.py`

**To automate**

- `make eval` and its data set.

**Depends on:** Importing people from LinkedIn

### The people card: approve, skip, undo and the keyboard

**Covers:** The `people` card (`people:search:<id>[:<filter>[:<limit>]]`): people best fit first with name, title, company, years, location, fit and reason, counts for every filter (proposed, new, approved, skipped, contacted, declined, all), select and select all, approve and skip for one or several, Undo on the status line, J, K and X to move and select, Enter to open, the empty state, loading and failure with Try again, refused actions, and both themes
**Before you start:** The fake stack; the `active` demo account

**Where to test**

- **Local:** The fake stack. Open a live search in the `active` account.
- **Production:** Not deployed yet. Once it is, a throwaway account.

**QA steps**

1. Read the card.
   **Expect:** each proposed person with a fit bar and number and a one-line reason, best fit first, and counts per filter.
2. Approve one person.
   **Expect:** their stage changes, they leave the card and the count drops; the log has a `stage.changed` row.
3. Approve two, then press Undo on the status line.
   **Expect:** both come back onto the card as new.
4. Select all and Skip.
   **Expect:** the card empties and says so.
5. Use J and K to move, X to select and Enter to open.
   **Expect:** focus moves, X toggles the row, Enter opens the candidate sheet.
6. Make an action fail (the search closed in another tab).
   **Expect:** the card says it was refused and nothing changes.
7. Make the card fail to load, then press Try again; switch to dark.
   **Expect:** a placeholder, then the failure with Try again, then the card; it follows the theme.

**Done when:** A recruiter can review a shortlist quickly by mouse or keyboard, and every decision is recorded and can be undone.

**By hand only**

- Reviewing a 50-person card with the keyboard only, for speed and focus visibility.

**Automated by**

- `e2e: people.spec.ts`
- `e2e: cards.spec.ts › the people and person cards' actions work in the gallery, and a name opens the sheet`
- `api: integration/test_people.py`, `api: integration/test_stage.py`, `api: integration/test_log.py`
- `web: cards/people.test.ts`

**To automate**

- Nothing beyond the keyboard-only review, which stays by hand.

**Depends on:** Importing people from LinkedIn

### The candidate sheet

**Covers:** The `person` card in the 560px sheet over any page, opened by a name, Enter or `?candidate=<id>`: profile, career, every rubric line with its weight, verdict and evidence, reach (email, email status, LinkedIn), where they came from, the stage, A to approve and S to skip, Move back to waiting, Escape and Back to close, a person who can't be found, load failures, another recruiter's person reading as not found, and the dark theme
**Before you start:** The fake stack; the `active` demo account and a second account for the isolation step

**Where to test**

- **Local:** The fake stack.
- **Production:** Not deployed yet. Once it is, a throwaway account.

**QA steps**

1. Press a name on the people card.
   **Expect:** the sheet opens with the profile, career, every rubric line with weight, verdict and evidence, reach and origin; Escape closes it.
2. Approve from the sheet.
   **Expect:** the stage changes and the person leaves the card behind it.
3. Press A on one person and S on another, then Back.
   **Expect:** approved, skipped, and Back closes the sheet.
4. Press Move back to waiting on an approved and a skipped person; then try it in a closed search.
   **Expect:** each goes back on the card as new; the closed search refuses.
5. Copy the address with `?candidate=<id>` and open it in a new tab; change the id to a made-up one.
   **Expect:** the sheet opens on that page; a made-up id says the person can't be found.
6. As another recruiter, open the first recruiter's `?candidate=<id>` and post `approve` for it.
   **Expect:** not found, and nothing changes.
7. Open the sheet over Settings and in dark.
   **Expect:** it works over any page and follows the theme.

**Done when:** A recruiter can see exactly why a person scored as they did and act on them from the sheet, and no one else can see or change that person.

**Automated by**

- `e2e: candidate-sheet.spec.ts`
- `api: integration/test_isolation.py`
- `web: app/CandidateSheet.test.tsx`, `web: lib/candidate.test.ts`

**To automate**

- Nothing.

**Depends on:** The people card: approve, skip, undo and the keyboard

## 6. Outreach and sending

A recruiter connects their Gmail, approves a person and gets an intro drafted to a verified work address, approves it, and the worker sends it within their limits, with an unsubscribe link that works.

**Walk:** As `active`, connect Gmail in Settings, approve a proposed person and wait for the intro draft. Edit it, approve it, and watch it send from your Gmail. Read the email in the inbox you sent it to, follow its unsubscribe link, and check the person is declined and on the never-contact list.

### Connecting Gmail

**Covers:** The Email section of Settings: Connect Gmail (`GET /api/connections/gmail/start`), Google's consent screen with `gmail.send` and `gmail.readonly`, the callback sealing the refresh token and returning to Settings with `?gmail=connected`, `denied` or `failed`, an expired link, the connected address, disconnecting after a confirmation, a draft saying Gmail isn't connected and holding Approve, a grant Google stops honouring (the connection marked failed, a notice with Reconnect Gmail, and reconnecting sending what was waiting), and Gmail not set up on the server
**Before you start:** The fake stack; for the live check, a Google OAuth client with `{API_URL}/api/connections/gmail/callback` registered and your Gmail address on its test-user list

**Where to test**

- **Local:** The fake stack (codes containing `revoked`, `unreachable`, `bad` or `noscope` reach the failure states), then the live stack with `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Open http://localhost:8030/settings.
- **Production:** Not deployed yet. Once it is, a throwaway account and a Gmail address on the test-user list.

**Not built yet:** Google's verification and security assessment of the restricted `gmail.readonly` scope (M4, a manual task for Naib). Until Google approves it, only test users can connect, and their grant lasts seven days.

**QA steps**

1. As `new`, press Connect Gmail and approve on Google's screen.
   **Expect:** you return to Settings with Gmail connected and your address shown.
2. Disconnect, cancel, then disconnect and confirm.
   **Expect:** cancelling keeps it; confirming removes it and drafts start saying Gmail isn't connected.
3. With no Gmail, open a draft.
   **Expect:** it says Gmail isn't connected and holds Approve until it is.
4. Press Deny on Google's screen; then return from a failed exchange and from a link that's expired.
   **Expect:** each says what happened and connects nothing.
5. Make the start fail (no Google client set on the server).
   **Expect:** Settings says Gmail can't be connected on this server, and Gmail stays as it was.
6. Connect a grant every send refuses (`revoked` on the fake stack, or revoke Parley's access in your Google account), approve a draft and wait.
   **Expect:** the connection is marked failed, a notice with Reconnect Gmail appears in the thread, and reconnecting sends what was waiting.
7. On the live stack, wait eight days without reconnecting.
   **Expect:** the test-user grant expires and the same notice asks to reconnect.

**Done when:** A recruiter can connect and disconnect their Gmail, always knows when it needs reconnecting, and nothing waits silently when it can't send.

**By hand only**

- Google's real consent screen and its unverified-app warning, and the seven-day expiry of test-user grants.
- Submitting the app for Google's verification and the security assessment.

**Automated by**

- `e2e: gmail.spec.ts`
- `e2e: cards.spec.ts › the Gmail notice's fix goes through the real connect flow and comes back to the page`
- `api: integration/test_gmail.py`
- `web: app/GmailReturn.test.tsx`, `web: lib/api/gmail.test.ts`

**To automate**

- Nothing that can run without Google.

**Depends on:** Nothing

### Finding and verifying a work email, and the Writer's drafts

**Covers:** The write job: an approved candidate picked up on the worker's next tick; the Writer finding a work email with Findymail when there's none and verifying it with MillionVerifier; drafting the intro for the first step of the brief's sequence in the recruiter's voice with one specific reason; a LinkedIn note instead when there's no usable address; a risky address drafted to as risky; a notice with Draft again when a draft can't be written; asking in the conversation for a rewrite; and the daily token limit
**Before you start:** The fake stack; the `active` demo account with Gmail connected

**Where to test**

- **Local:** The fake stack (Findymail finds `first.last@<company>.example` except at a company with "Stealth" in its name; MillionVerifier calls addresses with `invalid` invalid and `catchall` risky), then the live stack with `FINDYMAIL_API_KEY` and `MILLIONVERIFIER_API_KEY`.
- **Production:** Not deployed yet. Once it is, a throwaway account and made-up candidates at your own domain.

**QA steps**

1. Approve a proposed person with no email.
   **Expect:** on the next tick an intro draft appears in the thread and the sheet, to a found and verified address, for the sequence's first step.
2. Approve someone at a "Stealth" company, and someone whose found address is invalid.
   **Expect:** each gets a LinkedIn note instead of an email.
3. Approve someone whose address is at a catch-all domain.
   **Expect:** the draft goes to it and shows the address as risky.
4. Make the Writer fail, then press Draft again.
   **Expect:** a notice says Parley couldn't draft the intro; Draft again drafts it.
5. Ask in the conversation for a shorter intro to that person.
   **Expect:** the Writer redrafts it and the card updates.
6. Read five intros on the live stack.
   **Expect:** each is short, names one specific reason from the profile, makes no claim the brief doesn't support and sounds like the recruiter.
7. Reach the daily token limit, then approve someone.
   **Expect:** a notice says the next messages will be written tomorrow.

**Done when:** Every approved person gets a draft to the best channel Parley can verify, or a notice saying why not, and the drafts are good enough to send with light edits.

**By hand only**

- Reading real drafts for quality, and real Findymail and MillionVerifier answers on known addresses.

**Automated by**

- `e2e: outreach.spec.ts › approving someone has the Writer find and verify their work address and draft an intro`, `› the Writer writes on LinkedIn when there's no address to find or the address fails verification`, `› when the Writer can't draft, a notice offers Draft again, and asking again drafts the email`, `› an address at a domain that accepts anything is drafted to as risky`, `› asking in the conversation for a shorter intro has the Writer redraft it`
- `e2e: drafts.spec.ts › approving a proposed person has the Writer draft their intro`
- `api: agents/test_writer.py`, `api: unit/test_outreach_providers.py`

**To automate**

- Draft quality in the eval set, with M6.

**Depends on:** The people card: approve, skip, undo and the keyboard, Connecting Gmail

### The draft card: approve, edit, discard and LinkedIn notes

**Covers:** The `draft` card (`draft:message:<id>`) in the thread and the sheet: the message, its step, from and to, status and due time, and `problem` (why it couldn't go as things stand); Approve and send, Edit (E, Escape, Ctrl+Enter) and Discard with a confirmation; A approving the draft that has focus; editing or discarding an approved follow-up before it goes; LinkedIn notes with Copy and open profile and Mark sent, held to LinkedIn's 300 characters; failed actions; and the sheet's history of what was sent and replied
**Before you start:** The fake stack; the `outreach` demo account

**Where to test**

- **Local:** The fake stack. `GET /api/dev/outbox` lists what was sent.
- **Production:** Not deployed yet. Once it is, a throwaway account.

**QA steps**

1. Open the `outreach` search.
   **Expect:** each waiting message as a draft card in its own state: waiting, approved with its time, sent, failed with its reason.
2. Open a person with an intro waiting in the sheet, then press Approve and send.
   **Expect:** the sender and subject show; the draft is handed to the worker, which sends it or holds it for quiet hours and says until when.
3. Focus a draft, press E, change it, press Escape; press E again and Ctrl+Enter; reload.
   **Expect:** Escape cancels, Ctrl+Enter saves, and the change stays after the reload.
4. Press Discard and confirm.
   **Expect:** it asks first, then the draft leaves and stops counting as needing you.
5. Approve a follow-up, then edit it and discard another before they're due.
   **Expect:** both work while they wait.
6. On a LinkedIn note, press Copy and open, then Mark sent; edit one past 300 characters.
   **Expect:** the text is on the clipboard and the profile opens in a new tab; Mark sent records it as sent by you; the editor holds the note to 300 characters.
7. Make an action fail.
   **Expect:** the card says so and nothing changes.
8. Open the sheet for someone with no draft, for someone with history, and with messages failing to load.
   **Expect:** it says nothing is drafted yet; it shows what was sent and what they replied; it says the messages couldn't load.

**Done when:** A recruiter can approve, change or drop every message before it goes, send LinkedIn notes by hand in two clicks, and always sees each message's real state.

**Automated by**

- `e2e: drafts.spec.ts`
- `e2e: outreach.spec.ts › the thread shows each waiting message as a draft card in its own state`, `› a LinkedIn note is copied, its profile opened, then marked sent by the recruiter`, `› a LinkedIn note is held to LinkedIn's 300 characters when edited`, `› an approved follow-up can still be edited before it goes, and discarded`
- `e2e: cards.spec.ts › the draft cards' actions work in the gallery`
- `api: integration/test_drafts.py`
- `web: cards/DraftCard.test.tsx`, `web: cards/draft.test.ts`, `web: lib/outreach.test.ts`

**To automate**

- Nothing.

**Depends on:** Finding and verifying a work email, and the Writer's drafts

### Sending: the send checks, quiet hours, the daily limit and follow-ups

**Covers:** The send job: approved emails whose `due_at` has passed, the send checks in order (the stage still allows it, the address and LinkedIn URL aren't blocked, not contacted from another search in the last 90 days, under the daily limit, outside quiet hours, Gmail connected), a failed check failing the message with its reason or moving it to when it can go, the address verified again after 30 days, the footer with the postal address and an unsubscribe link, the candidate moved to contacted, the next follow-up drafted for its day (approved straight away under Intros only), Gmail errors retried and then failed, and approving again
**Before you start:** The fake stack; the `outreach` demo account; for the live check, a connected Gmail and a second inbox you can read

**Where to test**

- **Local:** The fake stack (`SEND_RETRY_SECONDS=1` speeds up retries), then the live stack sending to your own second inbox.
- **Production:** Not deployed yet. Once it is, a throwaway account sending to inboxes you own.

**QA steps**

1. Approve an intro outside quiet hours.
   **Expect:** it sends from your Gmail, the person moves to contacted, and the Writer drafts the follow-up for its day.
2. Under Intros only, send an intro.
   **Expect:** the follow-up is approved for its day without asking.
3. Approve an email during quiet hours.
   **Expect:** it waits and sends when they end; a block added while it waits fails it with the reason.
4. Set the daily limit to 1 and approve two.
   **Expect:** the first sends; the second waits until tomorrow and says so.
5. Approve someone on the never-contact list, and someone written to from another search in the last 90 days.
   **Expect:** neither can be approved, and each draft says why.
6. Clear the postal address in the footer, then try to approve.
   **Expect:** nothing can be approved until it's back.
7. Approve a draft, then close its search before it's due.
   **Expect:** it's refused and then says the search is closed.
8. Make Gmail keep failing for one send, then approve it again once Gmail works.
   **Expect:** it's marked failed with Gmail's reason, and goes once approved again.
9. Read the sent email in the receiving inbox.
   **Expect:** from your address, with your footer and postal address, an unsubscribe link and `List-Unsubscribe` and `List-Unsubscribe-Post` headers; the reply lands in your Gmail thread.

**Done when:** Nothing goes out without passing every check, every held or failed message says why, and what arrives looks like a personal email from the recruiter with a working unsubscribe.

**By hand only**

- Real sends from Gmail to Gmail and Outlook inboxes, checking headers, threading and spam placement.

**Automated by**

- `e2e: send-checks.spec.ts`
- `e2e: outreach.spec.ts › approving an intro sends it from Gmail, moves the person to contacted, and the Writer drafts the follow-up`, `› under Intros only, the follow-up after a sent intro is approved for its day`
- `api: integration/test_sending.py`, `api: unit/test_checks.py`, `api: integration/test_commit_order.py`

**To automate**

- Nothing that can run without Gmail.

**Depends on:** The draft card: approve, edit, discard and LinkedIn notes

### Unsubscribe, the never-contact list and bounces

**Covers:** `GET /u/{token}` (a short page) and `POST /u/{token}` (one-click from mail clients): the address and LinkedIn profile added to the block list, the person declined in every search, anything still waiting to them stopped; a broken link; the Never contact section of Settings (`GET`, `POST` and `DELETE /api/blocks`), adding an address by hand and removing it, unsubscribes and bounces that can't be removed; and bounces and complaints read from Gmail
**Before you start:** The fake stack; a sent intro from "Sending: the send checks, quiet hours, the daily limit and follow-ups"

**Where to test**

- **Local:** The fake stack; `GET /api/dev/outbox` shows the sent email with its unsubscribe link. On the live stack, follow the link in the received email.
- **Production:** Not deployed yet. Once it is, a throwaway account sending to an inbox you own.

**Not built yet:** bounces and complaints (M5). Gmail accepts a message before it can bounce, so the send path can't see one; the mail job that reads delivery-status messages, adds a `bounce` or `complaint` block and declines the person doesn't exist yet.

**QA steps**

1. Send an intro, then follow its unsubscribe link.
   **Expect:** a short page says it's done; the person is declined in every search, the address and LinkedIn URL are on the never-contact list, and their waiting messages fail with the reason.
2. Follow the link again, then send a one-click unsubscribe from a mail client.
   **Expect:** nothing more changes, and each says the same.
3. Open a link with its token changed.
   **Expect:** a page says the link is broken, and nothing changes.
4. Open Never contact in Settings, add an address by hand, then remove it.
   **Expect:** it's listed and removable.
5. Try to remove the unsubscribed address.
   **Expect:** it can't be removed.
6. As `new`, open Never contact, then make the list fail to load.
   **Expect:** it's empty; a failure offers Try again.
7. Once M5 lands, send to an address that doesn't exist.
   **Expect:** the bounce adds a block, the person is declined and anything still waiting to them fails.

**Done when:** Anyone who unsubscribes, or whose address bounces, is never contacted again on any channel, and the recruiter can see and add to the list.

**By hand only**

- Unsubscribing from the Gmail and Outlook one-click buttons on real received mail.

**Automated by**

- `e2e: unsubscribe.spec.ts`
- `e2e: never-contact.spec.ts`
- `api: integration/test_blocks.py`, `api: unit/test_checks.py`
- `web: lib/api/blocks.test.ts`

**To automate**

- Bounces and complaints from Gmail history with fake delivery-status messages, with M5.

**Depends on:** Sending: the send checks, quiet hours, the daily limit and follow-ups

## 7. Replies and Needs you

A candidate's reply arrives in the conversation, stops the follow-ups and comes with a drafted answer, Parley hands the thread over when the rules say to, and every search's waiting cards can be reviewed in one place.

**Walk:** Reply from a second inbox to an intro, wait for the reply card, send Parley's answer, then reply asking about pay and check the thread is handed to you. Open Needs you and clear it with J, K and A.

### Replies: reading Gmail, stopping follow-ups and the reply card

**Covers:** The mail job: each Gmail connection read every 2 minutes from the last seen history id, replies matched to their thread, duplicates ignored, the candidate moved to replied, follow-ups stopped, the Writer classifying the reply (interested, question, not now, decline, opt out) and drafting an answer; the `reply` card (candidate, channel, received at, body, intent, a one-line summary, the answer draft) with Send answer, Edit answer, Take over and Not now; and the candidate conversation view with the email and LinkedIn history beside the person
**Before you start:** A connected Gmail and a second inbox; a sent intro and a scheduled follow-up

**Where to test**

- **Local:** The live stack, replying from your second inbox; the fake stack once it gains a fake Gmail history.
- **Production:** Not deployed yet. Once it is, a throwaway account and inboxes you own.

**Not built yet:** all of it (M5). The worker has no mail job, the `reply` card loads as unavailable, and nothing reads Gmail. The candidate sheet already shows email and LinkedIn history from `GET /api/messages?candidate=<id>`, which seeded demo data fills.

**QA steps**

1. Reply to an intro from the second inbox.
   **Expect:** within a few minutes a reply card shows the reply, its intent and summary, and a drafted answer; the person is replied.
2. Check the follow-up that was scheduled.
   **Expect:** it's stopped and won't send.
3. Press Edit answer, change it and Send answer.
   **Expect:** it goes in the same Gmail thread, from the recruiter.
4. Reply "not now" from another person, and "please remove me" from a third.
   **Expect:** Not now is classified as such with a polite answer drafted; the opt-out blocks the address like an unsubscribe and declines them.
5. Press Not now on a card, and Take over on another.
   **Expect:** Not now clears it from what needs you; Take over hands the person off and stops Parley drafting for them.
6. Restart the worker and let it read the same history again.
   **Expect:** no duplicate replies.
7. Open the person's conversation.
   **Expect:** every email and LinkedIn message in order, beside the person panel.

**Done when:** Every reply reaches the recruiter within minutes with follow-ups stopped and an answer ready, and nothing is answered without their approval.

**By hand only**

- Real replies from Gmail and Outlook, including forwarded and out-of-office replies.

**Automated by**

- None yet.

**To automate**

- The mail job against a fake Gmail history: matching, dedupe, stopping follow-ups and classification with FakeLLM.
- The reply card's actions in the gallery and in the thread.

**Depends on:** Sending: the send checks, quiet hours, the daily limit and follow-ups

### Hand-offs and taking over a conversation

**Covers:** The hand-off rules in `user.rules` and the brief (by default: asks about pay, asks to speak to a person, wants to reschedule), the Writer's `hand_off` tool moving the candidate to `handed_off` and stopping its drafting, the recruiter taking over from a reply card, and the thread showing who has it
**Before you start:** A connected Gmail, a second inbox and a sent intro

**Where to test**

- **Local:** The live stack, replying from your second inbox.
- **Production:** Not deployed yet. Once it is, a throwaway account.

**Not built yet:** all of it (M5). Settings already saves hand-off rules, and the brief has a hand-off section, but nothing reads them.

**QA steps**

1. Reply asking about the salary.
   **Expect:** Parley drafts nothing to the candidate, hands the thread to you with a line saying why, and the person is handed off.
2. Add a rule "asks about visa sponsorship" in Settings and reply with that question.
   **Expect:** it hands off the same way.
3. Add a search-specific hand-off rule on the plan card, and trigger it.
   **Expect:** that search hands off; other searches don't.
4. Take over a conversation that no rule caught.
   **Expect:** the person is handed off and no more drafts are written for them.
5. Reply again after a hand-off.
   **Expect:** the reply shows for you to answer, with no draft.

**Done when:** Whenever a candidate needs a person, Parley stops and the recruiter has the thread, and the recruiter can take any thread over at any time.

**By hand only**

- Borderline replies (pay mentioned in passing, a question about the team's budget) read with a pilot recruiter.

**Automated by**

- None yet.

**To automate**

- Hand-off on each default rule, a custom rule and a search rule, with FakeLLM.

**Depends on:** Replies: reading Gmail, stopping follow-ups and the reply card

### Needs you: reviewing every search in one place

**Covers:** The Needs you screen at `/needs`: proposed people, drafts, replies with an answer waiting, handed-off people and unresolved notices from every search, grouped, with J and K to move and A to approve; the count in the sidebar and the top bar; and the empty state
**Before you start:** A recruiter with work waiting in two searches

**Where to test**

- **Local:** The fake stack with the `active` and `outreach` demo accounts.
- **Production:** Not deployed yet. Once it is, a throwaway account.

**Not built yet:** the screen (M5). `/needs` renders a not-yet page (whose copy says searches aren't available yet, which is no longer true), there's no `GET /api/needs`, and the sidebar count comes from each search's `needs` in the search list.

**QA steps**

1. Open Needs you.
   **Expect:** cards from every search, grouped by kind, oldest first, with the same total as the sidebar.
2. Move with J and K and press A on a person, a draft and a reply answer.
   **Expect:** each is approved and leaves the list, and the counts drop everywhere.
3. Open a person from the list.
   **Expect:** the candidate sheet opens over Needs you.
4. Dismiss a notice.
   **Expect:** it leaves and stays gone after a reload.
5. Clear everything.
   **Expect:** an empty state that says nothing needs you.

**Done when:** A recruiter can clear everything waiting across all their searches from one screen with the keyboard.

**Automated by**

- None yet. `e2e: shell.spec.ts › the sidebar links open each screen` only checks the placeholder opens.

**To automate**

- The screen, its counts and its keyboard review against the demo accounts.

**Depends on:** Replies: reading Gmail, stopping follow-ups and the reply card

## 8. Rules and settings

A recruiter sets how Parley works for them once: what they approve, how much it sends and when, what goes in the footer and when it hands over, and sees those rules and recent decisions together.

**Walk:** Open Settings, switch to Intros only, set the daily limit to 25 and quiet hours from 18:00 to 09:00 in your time zone, add a hand-off rule and your postal address, save and reload. Then open Ground rules and check it shows the same rules and the last few decisions.

### Settings: approval, limits, quiet hours, footer and hand-off rules

**Covers:** Settings at `/settings` (`GET` and `PUT /api/settings`): What you approve (Every message or Intros only), Limits (the daily limit from 1 to 200, and quiet hours with their time zone), the hand-off rules, the Email footer (name and postal address), the Morning summary time, validation in the browser and on the API, quiet hours that start and end at the same time meaning none, duplicate and empty hand-off rules, a failed save keeping the changes, and unsaved-changes warnings; plus the Email, Never contact, People search, Appearance and Account sections, each covered by its own ticket
**Before you start:** The fake stack; the `new` demo account

**Where to test**

- **Local:** The fake stack. Open http://localhost:8030/settings.
- **Production:** Not deployed yet. Once it is, a throwaway account.

**QA steps**

1. Change every rule, save and reload.
   **Expect:** each is still there.
2. Enter a daily limit of 0 and 201, a quiet hour of 25:00, an empty footer address and a summary time of 7am.
   **Expect:** each is refused under its field with the reason, and Save waits.
3. Set quiet hours from 09:00 to 09:00 and save.
   **Expect:** saved, meaning no quiet hours.
4. Add a hand-off rule twice and empty another, then save.
   **Expect:** the duplicate is saved once and the empty one dropped.
5. Send a rule the browser lets through but the API refuses (a 201-character rule through the network tab).
   **Expect:** the page shows the API's reason under the field.
6. Make the save fail.
   **Expect:** it says so and your changes stay to try again.
7. Change a rule and look at the foot of the page.
   **Expect:** "You have unsaved changes." beside Save.
8. Switch to Intros only and send an intro.
   **Expect:** its follow-up is approved for its day, as "Sending" checks.

**Done when:** A recruiter can set every rule that governs sending and have it stick, and no invalid rule can be saved.

**By hand only**

- Quiet hours across a daylight saving change in the recruiter's zone.

**Automated by**

- `e2e: settings.spec.ts › rules save and are still there after a reload`, `› invalid rules are refused in the browser with the reason under each field`, `› quiet hours that start and end at the same time mean none, and save`, `› a duplicate hand-off rule is saved once, and an emptied one is dropped`, `› the API refuses a rule that gets past the browser, and the page shows its reason`, `› a save the server fails says so, and the changes stay to try again`
- `api: integration/test_settings.py`, `api: unit/test_shapes.py`, `api: unit/test_checks.py › test_quiet_hours_follow_daylight_saving`
- `web: screens/Settings.test.tsx`, `web: lib/rules.test.ts`

**To automate**

- Nothing beyond the daylight saving check on a real device clock.

**Depends on:** Nothing

### The Ground rules screen

**Covers:** The Ground rules screen at `/rules`: approval mode, daily limit, quiet hours, hand-off rules, the never-contact list, the Gmail connection and recent decisions from the log, in one place
**Before you start:** The `active` demo account

**Where to test**

- **Local:** The fake stack. Open http://localhost:8030/rules.
- **Production:** Not deployed yet. Once it is, a throwaway account.

**Not built yet:** the screen (M6). `/rules` renders a not-yet page that points to Settings, where the rules live today.

**QA steps**

1. Open Ground rules.
   **Expect:** the approval mode, daily limit with today's sends, quiet hours, hand-off rules, never-contact count and Gmail status, matching Settings.
2. Change a rule from Ground rules (or follow its link to Settings) and come back.
   **Expect:** both screens agree.
3. Approve, skip and send a few things, then reload.
   **Expect:** recent decisions list them with who made each and when.
4. Open it as `new`.
   **Expect:** the defaults and an empty decisions list that says so.

**Done when:** A recruiter can see every rule Parley follows and what it's recently done on one screen.

**Automated by**

- None yet.

**To automate**

- The screen against the demo accounts, with a decision appearing after an approval.

**Depends on:** Settings: approval, limits, quiet hours, footer and hand-off rules

## 9. Platform and launch

The surfaces around the product: the API and the worker and how the app behaves when either is down, Parley's agents on the live Claude API, phones and accessibility, the production setup a one-person launch needs, and a full day of real use. Parley is web only, so there's no store release and nothing waits on an Apple developer account.

**Walk:** No walk of its own: "A full day of real use on production" runs once the product areas are done.

### The API, the worker and the app when something is down

**Covers:** `GET /api/health` with its database check, `GET /api/me` answering 503 rather than 500 with the database down, every private route refusing a request without a valid token, every route answering 404 for another recruiter's ids, CORS for the web origin only, error shapes, the worker claiming rows with `FOR UPDATE SKIP LOCKED` so two workers never take the same row, one failing row not stopping the rest, the API refusing to start in production on development settings, and in the app the "Parley can't reach its server" page, a database that's down, an unexpected 500, "Sign-in is unavailable right now", and recovery when the API is back
**Before you start:** `curl` or an HTTP client; Docker for Postgres

**Where to test**

- **Local:** The fake stack. The API answers at http://localhost:8031, with its schema at `/docs`. Stop the Postgres container to take the database down.
- **Production:** Not deployed yet. Once it is, the production API's `/api/health` and the app with requests blocked in the browser's developer tools.

**QA steps**

1. Call `/api/health` with the database up, then with Postgres stopped.
   **Expect:** 200 reporting the database up, then 503 reporting it down.
2. Call `/api/me` with no token, a malformed token and, with Postgres stopped, a valid one.
   **Expect:** 401, 401, then 503.
3. Call a search, a card and a candidate's messages with another recruiter's ids.
   **Expect:** 404 each time, never their data.
4. Send a request from another origin.
   **Expect:** no CORS headers for it.
5. Stop the API while signed in, then start it again.
   **Expect:** "Parley can't reach its server", and the app recovers on its own when the API answers.
6. Stop Postgres while signed in, then make the API answer one unexpected 500.
   **Expect:** the offline page names the database; the 500 shows the offline page, not sign-in.
7. Make the API unable to check sign-in.
   **Expect:** "Sign-in is unavailable right now" with Try again, which goes on once it can.
8. Run two workers at once against a search and a queue of approved emails.
   **Expect:** each row is handled once.
9. Start the API with `ENVIRONMENT=production` and, in turn, the development secret, `http` URLs, Neon's `dev` branch, the development issuer and the fakes.
   **Expect:** it refuses to start each time and says why.

**Done when:** The API refuses what it should and keeps each recruiter's data to themselves, the worker never acts twice, and the app tells the recruiter plainly when it can't reach Parley and recovers without a reload.

**By hand only**

- Reading the API and worker logs on production for personal data that shouldn't be there.

**Automated by**

- `e2e: auth.spec.ts › the app says so when the API can't be reached, and recovers when it's back`, `› the offline page names a database that's down, and says when the API answers again`, `› an unexpected 500 from the API shows the offline page, not sign in`, `› when the API can't check sign-in, the page says so and Try again goes on`, `› a dev token that can't be minted is explained, and trying again signs in`, `› a session the API won't open is explained on the sign-in page`, `› a session the API refuses outright says so on the sign-in page`
- `api: integration/test_health.py`, `api: integration/test_isolation.py`, `api: integration/test_worker.py`, `api: unit/test_worker.py`, `api: unit/test_app.py`, `api: unit/test_settings.py`, `api: integration/test_schema.py`, `api: integration/test_database.py`
- `web: lib/api/http.test.ts`, `web: lib/api/client.test.ts`, `web: lib/api/endpoints.test.ts`

**To automate**

- Rate limits on the API's own routes, if launch adds them; Neon Auth throttles sign-in today and nothing limits the rest.

**Depends on:** Nothing

### Parley on the live Claude API: limits, cost and the eval set

**Covers:** The agent loop over the Claude Messages API with `claude-opus-5-5`: adaptive thinking and effort by task, streaming with tools validated before they run, structured output for briefs, scoring and classification, prompt caching (tools and the role prompt first, then the brief, then the thread), refusal fallbacks, the per-run limits (12 model turns, 50,000 tokens, 90 seconds), the daily token budget per search (`SEARCH_DAILY_TOKENS`), every step logged as `run.step` with its tokens, the cost per search, and the eval set that guards prompt and model changes
**Before you start:** `ANTHROPIC_API_KEY` with a spend limit; three real job descriptions and 20 made-up profiles

**Where to test**

- **Local:** The live stack, with `LLM` unset.
- **Production:** Not deployed yet. Once it is, a throwaway account on the production key.

**Not built yet:** the eval set and `make eval` (M6), which check brief quality, scoring agreement, draft quality and reply classification before any prompt, model or effort change.

**QA steps**

1. Paste a job description and send two follow-up messages.
   **Expect:** a plan card from the brief, then answers; the second request's usage shows `cache_read_input_tokens` above zero.
2. Read the `run.step` rows for that search.
   **Expect:** one per model turn, with the tools called and the tokens used.
3. Import 50 profiles and let them score.
   **Expect:** every person has verdicts on every line; the day's tokens for the search are recorded.
4. Ask for something that needs more than 12 turns.
   **Expect:** the run stops with a warning that it needed more steps than one reply allows.
5. Set `SEARCH_DAILY_TOKENS` low and keep working.
   **Expect:** agent work pauses with a notice that the allowance is used, and resumes the next day in the recruiter's zone.
6. Send a request Claude declines.
   **Expect:** a notice that Parley can't help with that request, and no tool runs.
7. Add up the tokens for a search from description to 30 drafts.
   **Expect:** a cost per search Naib accepts for the launch price, written down here.
8. Run `make eval` once it exists.
   **Expect:** brief, scoring, draft and classification scores at or above the bars Naib sets.

**Done when:** The agents behave on the live API as they do against FakeLLM, every run is bounded and logged, the cost per search is known, and prompt changes are checked against the eval set before they ship.

**By hand only**

- Every step: CI never calls the live API.

**Automated by**

- `api: agents/test_claude.py`, `api: agents/test_runtime.py`, `api: agents/test_brief.py`

**To automate**

- `make eval` and its data set.

**Depends on:** Nothing

### Phones, keyboard, screen readers and other browsers

**Covers:** The app at phone width (the sidebar as a drawer, the thread and composer fitting, About this search and the sheet covering the page, no sideways scroll), keyboard-only use with the shortcuts (N, `/`, J, K, X, Enter, A, S, E, Escape, Ctrl+Enter), focus that's always visible and returns after dialogs and sheets, screen reader labels on cards, the composer and streamed replies, contrast in both themes, reduced motion, 200% zoom, and Safari and Firefox
**Before you start:** VoiceOver on a Mac; an iPhone and an Android phone; Safari and Firefox

**Where to test**

- **Local:** The fake stack. Open http://localhost:8030 on the computer, and on a phone at the Mac's LAN address with `APP_URL` and the Vite host set to match.
- **Production:** Not deployed yet. Once it is, the production app on the same devices.

**QA steps**

1. On a phone, sign in, open Today, a search, the plan card, the people card, the sheet, a draft and Settings.
   **Expect:** everything fits at 16px gutters with no sideways scroll; About this search and the sheet cover the page; the keyboard doesn't hide the composer.
2. Using only the keyboard, start a search, edit the plan, approve two people, open one, approve a draft and change a setting.
   **Expect:** possible end to end with focus always visible; Escape closes the sheet and panel and returns focus to where it was.
3. With VoiceOver, send a message and listen to the reply arrive; move through a people card and a draft.
   **Expect:** the reply is announced once it's done, not word by word; cards, rows, fit scores and buttons are labelled.
4. Run axe on each screen in both themes.
   **Expect:** no WCAG 2.2 AA violations.
5. Measure contrast of muted and faint text, amber need markers and fit bars in both themes.
   **Expect:** 4.5:1 for text, 3:1 for large text and shapes that carry meaning.
6. Turn on reduced motion.
   **Expect:** new messages appear without the fade, and the marketing demo is still.
7. Zoom to 200%.
   **Expect:** no lost content and no sideways scroll.
8. Repeat steps 1 and 2 in Safari and Firefox on a computer.
   **Expect:** the same behaviour as Chrome.

**Done when:** Every screen can be used on a phone, with a keyboard and with a screen reader, meets WCAG 2.2 AA, and works in the supported browsers.

**By hand only**

- Screen reader passes with VoiceOver, by a person.
- Real phones, including the on-screen keyboard.
- Safari and Firefox, since `make e2e` runs Chromium only.

**Automated by**

- `e2e: conversation.spec.ts › on a phone the thread and composer fit, and About this search covers the page`
- `e2e: shell.spec.ts › on a phone the sidebar opens as a drawer and closes with Escape`
- `e2e: people.spec.ts › J, K and X move and select, and Enter opens the person`

**To automate**

- axe on every screen in both themes.
- WebKit and Firefox projects in Playwright.
- The people card, sheet and drafts at phone width.

**Depends on:** Nothing

### Production: hosting, storage, monitoring and backups

**Covers:** The API (web service) and the worker (background worker) on Render, the web app's hosting, the database on Neon with Neon Auth on its `main` branch, the domain and HTTPS, uploaded files in object storage, `SECRET_KEY` and the provider keys, the Google OAuth client's production redirect, deploys gated on CI, error reporting and structured logs, uptime and spend alerts, and database backups and a test restore
**Before you start:** Access to Render, Neon, Anthropic, Google Cloud, Findymail, MillionVerifier and the domain's DNS

**Where to test**

- **Local:** `cd web && npm run build` for the production build; `ENVIRONMENT=production` for the API's start-up checks.
- **Production:** Not deployed yet. Create it, then run every step there.

**Not built yet:** almost all of it. Section 15 of the plan chooses Render and Neon, and M6 lists error reporting and structured logs, with the deploy marked manual and later. There are no Render services, no domain, no production storage (the code stores files in a local folder; an `s3://` bucket is planned and file storage is still open between a Render disk, S3 and R2), no error reporting, no alerts and no backups. Built today: the API refusing to start on development settings, CI on every push, and production web builds without the card gallery.

**QA steps**

1. Deploy the API, the worker and the web app, then open the domain.
   **Expect:** the marketing page over HTTPS; `/api/health` reports the database up.
2. Sign up on production.
   **Expect:** it runs against Neon's `main` branch, and a production build pointed at the `dev` branch refuses sign-in.
3. Upload a job description, then redeploy and open its file card.
   **Expect:** the file is still there after the redeploy.
4. Connect Gmail on production.
   **Expect:** Google returns to the production callback URL and the connection works.
5. Push a commit that fails CI.
   **Expect:** it doesn't deploy.
6. Throw an error in an API route, the worker and a web screen.
   **Expect:** each reaches error reporting with the release and route, and none holds a token, an email body or a candidate's profile.
7. Stop the worker for ten minutes, and the database for one.
   **Expect:** an alert for each.
8. Restore last night's backup into a new Neon branch.
   **Expect:** it restores, and a known recruiter's searches are there.
9. Check spend limits and alerts on Anthropic, Findymail, MillionVerifier, Render and Neon.
   **Expect:** each is set.

**Done when:** Naib hears about an outage or error before a recruiter does, uploaded files survive deploys, the database can be restored from last night, and a failing build never reaches production.

**By hand only**

- Every step on live infrastructure: deploys, alerts, backups and restores.

**Automated by**

- `api: unit/test_settings.py`
- `e2e: shell.spec.ts › the card gallery route is reachable`

**To automate**

- A smoke run after every production deploy: health, sign-in with a test account, and a search opening.
- An uptime check every minute on `/api/health` and the web app.
- A monthly test restore.

**Depends on:** Nothing

### A full day of real use on production

**Covers:** Every area, end to end, as a pilot recruiter would use Parley on a real role
**Before you start:** Every other ticket Done; the real domain; a pilot recruiter's Gmail on the test-user list; a People Data Labs or Apollo key; a second inbox you own to play the candidate

**Where to test**

- **Local:** not used.
- **Production:** The production app with a throwaway account and a made-up role.

**QA steps**

1. On a phone, read the marketing page and create an account with an email code.
   **Expect:** Today greets you by name.
2. On a computer, paste a job description, change the plan in chat and on the card, and start the search.
   **Expect:** a scored shortlist arrives, with reasons for every person.
3. Import a Recruiter CSV and a profile PDF.
   **Expect:** everyone is scored and nobody appears twice.
4. Connect Gmail, approve three people and approve their intros.
   **Expect:** each intro sends within your limits and quiet hours, from your Gmail, with your footer.
5. Reply from the second inbox, once with a question and once asking about pay.
   **Expect:** the question gets a reply card with an answer you send; the pay question is handed to you.
6. Unsubscribe from one email.
   **Expect:** that person is declined and on the never-contact list.
7. The next morning, open Today.
   **Expect:** a short summary, new people sourced at 05:00, and the follow-ups due that day waiting for approval or sent under Intros only.
8. At the end, delete the account.
   **Expect:** nothing of it is left in Parley, Neon or Gmail's third-party access beyond what the policy keeps.

**Done when:** A day of real use finds nothing that would embarrass Parley in front of a pilot recruiter, and the loop in section 2 of the plan runs without leaving Parley except to send LinkedIn notes.

**By hand only**

- Every step.

**Depends on:** Hand-offs and taking over a conversation, The morning summary and the Today conversation, The account and deleting it, Production: hosting, storage, monitoring and backups
