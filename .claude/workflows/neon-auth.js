export const meta = {
  name: 'neon-auth',
  description: 'Move Parley sign-in to server-side Neon Auth per .docs/neon-auth-plan.md',
  whenToUse: 'Only after Naib has approved .docs/neon-auth-plan.md and said go',
  phases: [
    { title: 'Protocol', detail: 'check every Neon Auth endpoint against the dev branch' },
    { title: 'API', detail: 'provider, routes, cookie sessions, CSRF, limits, deletion' },
    { title: 'Web', detail: 'client, screens, Settings, e2e sign-in on the stand-in' },
    { title: 'End to end', detail: 'make e2e and make neon-check' },
    { title: 'Review', detail: 'security and correctness reviews, then fixes' },
    { title: 'Docs', detail: 'README, env example, data model, plan' },
  ],
}

const REPO = '/Users/naib/Documents/code/parley'
const PLAN = `${REPO}/.docs/neon-auth-plan.md`

const COMMON = `
You are working in the Parley repository at ${REPO} (FastAPI and Temporal in api/, React 19 and
Vite in web/). The approved plan is ${PLAN}: read it in full first and follow it. Where the plan
and the code disagree, the plan's design wins, but report the disagreement.

Rules for every phase:
- Work only inside ${REPO}. Never commit, push, or change git history; leave changes in the
  working tree.
- Never print, log or write secrets. Keys live in ${REPO}/.env; read them without echoing.
- Neon: project patient-mode-21167986, org org-square-breeze-14805789. Use only the dev branch
  (br-bitter-firefly-bewql31h). Never change main, never touch another Neon project, and never
  change Neon Auth settings (Claude does that after the workflow). Neon calls need the sandbox
  off.
- Match the codebase's conventions: module docstrings that explain the why, ruff and mypy
  strict in api/, ESLint and tsc in web/, tests next to the existing ones. Interface copy and
  docs follow /Users/naib/.claude/writing-voice.md (no em dashes).
- Another session's uncommitted work is in the tree: .docs/apollo.md,
  .docs/research/people-data/apollo.md, .docs/research/people-data/apollo-competitor-use.md and
  the Apollo lines in .docs/README.md. Never edit, revert or delete them; add to
  .docs/README.md around them.
- The local dev servers (make web on 8030, make api on 8031) may be running for Naib; don't
  stop them. The e2e suite uses 8033 to 8035.
- Run the checks the phase names and report them honestly. If a check fails and you can't fix
  it, stop and say so rather than weakening the test.
`

const RESULT = {
  type: 'object',
  properties: {
    ok: { type: 'boolean', description: 'true only if every check this phase names passed' },
    summary: { type: 'string', description: 'what changed, in a few sentences' },
    files: { type: 'array', items: { type: 'string' } },
    checks: {
      type: 'array',
      items: {
        type: 'object',
        properties: { name: { type: 'string' }, passed: { type: 'boolean' }, detail: { type: 'string' } },
        required: ['name', 'passed', 'detail'],
      },
    },
    deviations: { type: 'array', items: { type: 'string' }, description: 'where the work differs from the plan, and why' },
  },
  required: ['ok', 'summary', 'files', 'checks', 'deviations'],
}

const FINDINGS = {
  type: 'object',
  properties: {
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          file: { type: 'string' },
          line: { type: 'integer' },
          severity: { type: 'string', enum: ['blocker', 'major', 'minor'] },
          problem: { type: 'string' },
          scenario: { type: 'string', description: 'concrete request or state that goes wrong' },
          fix: { type: 'string' },
        },
        required: ['file', 'severity', 'problem', 'scenario', 'fix'],
      },
    },
  },
  required: ['findings'],
}

const done = []
async function step(title, prompt) {
  phase(title)
  const r = await agent(`${COMMON}\n${prompt}`, { label: title, phase: title, schema: RESULT })
  if (!r) throw new Error(`${title}: the agent didn't finish`)
  done.push({ phase: title, ...r })
  log(`${title}: ${r.ok ? 'passed' : 'FAILED'}. ${r.summary}`)
  if (!r.ok) return false
  return true
}

const stopped = (at) => ({ stopped_at: at, phases: done })

// 1. Protocol
if (!(await step('Protocol', `
Phase 1 of the plan (section 7): the protocol check against the dev branch.

Write ${REPO}/scripts/neon_auth_check.py, runnable as \`cd api && uv run python ../scripts/neon_auth_check.py\`,
that uses httpx to call the dev branch's Neon Auth (base URL: \`neon neon-auth status --branch dev\`
with the project and org ids, field base_url) with Origin http://parley.localhost.

Codes are read by rewriting them: after Neon emails a code, find its row in
neon_auth.verification on the dev branch's database (connection string from
\`neon connection-string dev --project-id ... --org-id ...\`, used through asyncpg or psycopg,
never printed) and replace the hash with base64url(sha256(code)) unpadded for a known code,
keeping the ":<attempts>" suffix. Record each identifier's format (sign-in, email-verification,
forget-password).

With a fresh throwaway address on example.com, walk: sign-up/email with a name and password,
and the code it sends; email-otp/verify-email with that code, confirming it opens a session;
sign-out; sign-in/email with the password, and with a wrong password (the error shape);
sign-up/email again on the same address, before and after verification (what each answers);
an unverified account's sign-in/email (the email_not_confirmed answer); a sign-in code
(email-otp/send-verification-otp type sign-in, then sign-in/email-otp); a password reset
(type forget-password, email-otp/reset-password, then sign-in with the new password) and
whether a session opened before the reset still answers get-session; get-session with the
session's expiry and whether it renews; GET token and verify the JWT with api/app/auth.py's
verify_token (NEON_AUTH_URL set to the dev base URL); sign-in/social for google with a
callbackURL on http://parley.localhost, capturing the URL and the challenge cookie; sign-out,
confirming get-session no longer answers with a user; finally delete the user (delete-user
with a fresh session, else delete from neon_auth."user" on the dev branch) and confirm.

Run it. Then fill in section 9 of ${PLAN} with what each call needs (path, method, headers,
cookies sent) and returns (status, body fields used, cookies set, their names and lifetimes),
and anything that differs from section 4. Set ok=false if any call behaves in a way the design
in section 4 can't work with.`))) return stopped('Protocol')

// 2. API
if (!(await step('API', `
Phase 2 of the plan: the API side, following sections 4 and 9 of ${PLAN} exactly.

Build app/identity.py (the Neon provider over httpx and the in-memory stand-in behind one
interface), the routes in app/routes/auth.py (sign-up, verify, password sign-in, code and
code sign-in, reset in both forms, session, sign-out, Google start and callback), cookie
sessions in current_user with the JWT cache over the existing verify_token, the Origin check
for unsafe methods that carry the cookie, the per-IP and per-address limits on every sign-in
route, DELETE /api/me removing the Neon user with the neon_auth fallback, and the settings:
AUTH_STAND_IN (refused in production), the cookie flags, and the production checks in
settings.py. Keep AUTH_DEV_ISSUER bearer tokens working for tests. Remove acceptance of Neon
JWTs as bearer tokens.

Tests: the provider against a faked Neon (respx), every route on the stand-in, sign-up on a
new, an unverified and a verified address, a wrong password and an unknown address answering
alike, an unverified sign-in getting a fresh code, code and reset routes answering the same for
unknown addresses, a reset ending other sessions, no password in any log line, the cookie
flags, a dead cookie cleared, Neon down answering 503, the Origin check (allowed, refused, no
cookie), the limits, return-path validation, Google state mismatch and cancel, deletion with
and without Neon's refusal, and the recruiter isolation harness still passing for the new
routes. Regenerate web types with make gen-api. Checks: cd api && uv run ruff check . && uv run
ruff format --check . && uv run mypy app && uv run pytest -q (Postgres must be up: make up).`))) return stopped('API')

// 3. Web
if (!(await step('Web', `
Phase 3 of the plan: the web side, following section 4 ("Signing in", "The web app" and
"Settings") of ${PLAN}.

Replace web/src/lib/auth/neon.ts with a client for /api/auth/*. Sign-up takes name, email and
password, then the code. Sign-in takes email and password, with "Email me a code instead",
"Forgot password" and Google; an unverified address goes to the code screen. Add the reset
screen (code and new password). Keep the screens' layout and existing copy where it still
applies, and write new copy in Naib's voice. Use autocomplete attributes (email,
current-password, new-password, one-time-code) so password managers work. Map the API's
problem responses to messages, add Delete account to Settings with a typed confirmation, remove
@neondatabase/neon-js, VITE_NEON_AUTH_URL, the fake-neon client and build, and the
web/e2e/neon-sdk suite. Point web/e2e/neon at the API's stand-in (scripts/e2e.sh starts the API
with AUTH_STAND_IN=true for that project; code 000000; the stand-in Google page), covering
sign-up, password sign-in, a wrong password, code sign-in, reset, Google approve and cancel,
sign-out and delete account. Keep the dev adapter and demo accounts. Update component tests.
Checks: make check from the repo root.`))) return stopped('Web')

// 4. End to end
if (!(await step('End to end', `
Phase 4 of the plan. Add a make target neon-check that runs scripts/neon_auth_check.py, now
driving app/identity.py's Neon provider instead of raw httpx where the provider covers the
call. Run make e2e and make neon-check. Fix what fails in the code under test, not in the
specs, unless the spec encodes the old SDK design. Report the Playwright totals and the
neon-check output, without secrets.`))) return stopped('End to end')

// 5. Review
phase('Review')
const lenses = [
  {
    key: 'security',
    prompt: `Review the uncommitted changes in ${REPO} (git diff and new files) for security only:
session cookie flags and lifetime, CSRF (the Origin check, which methods, which routes are
exempt and whether that's safe), open redirects in return paths and the Google callback, state
and challenge handling, timing-safe compares, user enumeration through sign-up, sign-in, code
and reset, password handling (never logged, never stored, length limits), rate limits and how
the client address is read, error responses leaking Neon's details, the stand-in and the dev
issuer being reachable in production, and deletion leaving a usable identity.`,
  },
  {
    key: 'correctness',
    prompt: `Review the uncommitted changes in ${REPO} (git diff and new files) against
${PLAN}: every route, behaviour and setting in section 4 is implemented as written, section 9's
protocol notes are what the provider does, the tests cover what phase 2 lists, and nothing from
the old SDK design is left wired (imports, env vars, docs, specs).`,
  },
]
const reviews = await parallel(lenses.map((l) => () =>
  agent(`${COMMON}\nYou are a reviewer and change nothing.\n${l.prompt}\nReport only findings you
have confirmed in the code, each with a concrete failing scenario. An empty list is a fine
answer.`, { label: `review:${l.key}`, phase: 'Review', schema: FINDINGS })))
const findings = reviews.filter(Boolean).flatMap((r) => r.findings)
log(`Review: ${findings.length} findings (${findings.filter((f) => f.severity === 'blocker').length} blockers)`)
if (findings.length) {
  if (!(await step('Review', `
Fix these review findings in ${REPO}, each with a test where one makes sense, then re-run
make check and make e2e. If you judge a finding wrong after reading the code, leave it and say
why in deviations.

${JSON.stringify(findings, null, 2)}`))) return { ...stopped('Review'), findings }
}

// 6. Docs
await step('Docs', `
Phase 6 of the plan: update README.md's Signing in section, .env.example (AUTH_STAND_IN, no
VITE_NEON_AUTH_URL), .docs/data-model.md where it describes sessions, .docs/plan.md decision 2
(the server-side design with password sign-in, dated 2026-12-07), .docs/README.md's index
entry for neon-auth-plan.md, and set the plan's status line to "built, waiting for the Neon
settings in section 5". Keep Naib's voice. No checks beyond make lint.`)

return { phases: done, findings }
