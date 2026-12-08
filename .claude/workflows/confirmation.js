export const meta = {
  name: 'confirmation',
  description: 'Build Parley\'s confirmation layer per .docs/testing-plan.md: local stack, every test tier, CI',
  whenToUse: 'Only after Naib has approved .docs/testing-plan.md and said go',
  phases: [
    { title: 'Audit', detail: 'flow map, workflow gaps, CI failure, coverage baseline (read-only)' },
    { title: 'CI and local', detail: 'fix CI, split jobs, live.yml, make doctor and make dev' },
    { title: 'Backend', detail: 'coverage gates, migration checks, image check' },
    { title: 'Workflows', detail: 'replay histories and resilience tests' },
    { title: 'Flows', detail: 'flow map specs and the hosted check' },
    { title: 'Live', detail: 'live guards, the opt-in Gmail step, one live run' },
    { title: 'Confirm', detail: 'make confirm and the flake runs' },
    { title: 'Review', detail: 'tests that prove nothing, safety, then fixes' },
    { title: 'Docs', detail: 'testing.md, README, results' },
  ],
}

const REPO = '/Users/naib/Documents/code/parley'
const PLAN = `${REPO}/.docs/testing-plan.md`

const COMMON = `
You are working in the Parley repository at ${REPO} (FastAPI and Temporal in api/, React 19 and
Vite in web/, Playwright in web/e2e). The approved plan is ${PLAN}: read it in full first and
follow it, especially section 4's rules. Where the plan and the code disagree, follow the plan's
intent and report the disagreement.

Rules for every phase:
- Work only inside ${REPO}. Never commit, push, change git history, or change GitHub, Render or
  Neon settings. Leave changes in the working tree.
- Never print, log or write secrets. Keys live in ${REPO}/.env and .env.staging; read them
  without echoing. Never write a connection string into .env.
- No test may email a real person. Fake providers everywhere except the opt-in live Gmail step,
  which can only reach LIVE_TEST_INBOX.
- Neon: project patient-mode-21167986, org org-square-breeze-14805789, the dev branch only.
- The local dev servers (make web on 8030, make api on 8031) may be running for Naib; don't
  stop them. The e2e suite uses 8033 to 8035, Postgres is 8032, Temporal 8036.
- Match the codebase's conventions: module docstrings that explain the why, ruff and mypy
  strict in api/, ESLint and tsc in web/, tests next to the existing ones. Docs and comments
  follow /Users/naib/.claude/writing-voice.md (no em dashes).
- When a new test finds a bug, fix the code under test, not the test, and list the bug in
  bugs_found. Change a test only when it encodes behaviour we meant to change, and say so.
- Run the checks the phase names and report them honestly. If a check fails and you can't fix
  it, set ok=false and say so rather than weakening, skipping or deleting a test.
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
    bugs_found: { type: 'array', items: { type: 'string' }, description: 'bugs in the product the new tests found, and the fix' },
    deviations: { type: 'array', items: { type: 'string' }, description: 'where the work differs from the plan, and why' },
    needs_naib: { type: 'array', items: { type: 'string' }, description: 'anything only Naib can do (billing, secrets, accounts)' },
  },
  required: ['ok', 'summary', 'files', 'checks', 'bugs_found', 'deviations', 'needs_naib'],
}

const GAPS = {
  type: 'object',
  properties: {
    area: { type: 'string' },
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          item: { type: 'string', description: 'the flow, module, workflow path or CI problem' },
          covered_by: { type: 'string', description: 'the test that proves it today, or "none"' },
          gap: { type: 'string' },
          priority: { type: 'string', enum: ['high', 'medium', 'low'] },
        },
        required: ['item', 'covered_by', 'gap', 'priority'],
      },
    },
    notes: { type: 'string' },
  },
  required: ['area', 'findings', 'notes'],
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
          scenario: { type: 'string', description: 'the concrete bug or regression this would let through' },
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
  return r.ok
}
const stopped = (at, extra = {}) => ({ stopped_at: at, phases: done, ...extra })

// 1. Audit: read-only, in parallel.
phase('Audit')
const audits = [
  {
    key: 'flows',
    prompt: `Map every product flow a recruiter goes through (plan section 3.7 lists the minimum;
add any the code has beyond it: read web/src/screens, web/src/App.tsx routes, api/app/routes and
.docs/product-vision.md). For each, name the test that proves it end to end today (web/e2e specs,
by file and test title) and the lower-tier tests that cover its logic, or "none". A flow counts
as covered only if a spec drives it through the UI and asserts the outcome the recruiter sees.`,
  },
  {
    key: 'workflows',
    prompt: `Read api/app/workflows, api/app/activities, api/app/signals.py and
api/tests/workflows. List each workflow path (start, each signal, each timer, each activity and
its retry policy, failure and cancel paths) and the test that covers it, against plan section
3.4. Note whether anything replays histories and whether activities that write are idempotent
under retry.`,
  },
  {
    key: 'ci',
    prompt: `Find why the first CI run on github.com/nbaghiro/parley ended in startup_failure
(run 47900696253: use gh run view, gh api for the run and its check suites, and actionlint
through docker run --rm -v ${REPO}:/repo -w /repo rhysd/actionlint:latest if Docker is up). Say
whether the cause is in the repo or the account (billing, minutes, Actions settings). Also run
the API suite with coverage once (uv run --with pytest-cov pytest -q --cov=app --cov-branch
--cov-report=term-missing:skip-covered, Postgres up via make up) and Vitest with coverage
(npx vitest run --coverage, installing @vitest/coverage-v8 only into a scratch copy if it isn't
a dependency; don't change package.json in this phase). Report the totals and the 15 least
covered modules on each side. Change nothing in the repo.`,
  },
]
const gapResults = (await parallel(audits.map((a) => () =>
  agent(`${COMMON}\nYou are auditing and change nothing in the repository.\n${a.prompt}`,
    { label: `audit:${a.key}`, phase: 'Audit', schema: GAPS })
    .then((r) => (r ? { key: a.key, ...r } : null))))).filter(Boolean)
const gap = (key) => JSON.stringify(gapResults.find((g) => g.key === key) ?? 'the auditor returned nothing; audit this area yourself first', null, 2)
if (gapResults.length < audits.length) log(`Audit: ${audits.length - gapResults.length} auditor(s) returned nothing`)

// 2. CI and local.
if (!(await step('CI and local', `
Plan sections 3.1 and 3.2. The audit found:
${gap('ci')}

Fix the startup_failure if its cause is in the repo; if it's the account, put it in needs_naib
and carry on. Restructure .github/workflows/ci.yml into the tier jobs of section 2 (add the make targets for tiers
later phases build as stubs that exit 1 with "not built yet", so nothing passes by accident;
those phases replace them). Add live.yml and the nightly flake job as
section 3.1 says. Validate every workflow file with actionlint (Docker image
rhysd/actionlint). Add make doctor, make dev and make confirm, and the .env.example and README
notes for NEON_AUTH_DATABASE_URL. Checks: actionlint clean, make doctor runs and reports
honestly on this machine, make check passes.`))) return stopped('CI and local', { audit: gapResults })

// 3. Backend tiers.
if (!(await step('Backend', `
Plan sections 3.3, 3.5 and 3.6. Coverage baseline from the audit:
${gap('ci')}

Add pytest-cov and @vitest/coverage-v8 as dev dependencies with branch coverage and floors one
point below today's totals, wired into make test and CI. Build make test-migrations (alembic
check, the round trip, upgrades from each earlier revision with demo data) and make image-check
(section 3.6, including the web bundle check). Add tests for the highest-priority uncovered code
that sends mail, spends credits or crosses recruiters. Checks: cd api && uv run ruff check . &&
uv run ruff format --check . && uv run mypy app tests migrations && uv run pytest -q, make test,
make test-migrations, make image-check, make check.`))) return stopped('Backend')

// 4. Workflows.
if (!(await step('Workflows', `
Plan section 3.4. The workflow audit found:
${gap('workflows')}

Build the history recording, the replay test and make record-histories, then the resilience
tests the plan lists plus any high-priority gap from the audit. Activities that turn out not to
be idempotent under retry are bugs: fix them. Add make test-workflows. Checks: make
test-workflows three times in a row, all green; the full pytest suite; ruff and mypy as in the
Backend phase.`))) return stopped('Workflows')

// 5. Product flows.
if (!(await step('Flows', `
Plan sections 3.7 and 3.9. The flow audit found:
${gap('flows')}

Write the flow map into a new ${REPO}/.docs/testing.md (the tier table from plan section 2, then
the map: flow, spec and test title, lower-tier tests, tier). Add a spec for every high and
medium priority flow without one, on the fake tier. Write the hosted check (a Playwright
project and make hosted-check URL=...) without running it against Render; run it once against
the local production build if that is possible without Neon main. Checks: make e2e passes, then
make e2e ARGS="--repeat-each=3" on the new specs passes, and make check.`))) return stopped('Flows')

// 6. Live tier.
if (!(await step('Live', `
Plan section 3.8. Add the PDL credit guard and the opt-in live Gmail step (refusing any
recipient but LIVE_TEST_INBOX in code, skipped with a clear message when it or the Google client
is missing). Wire neon-check, smoke-llm and eval into live.yml. Then run the live tier once:
make neon-check, make smoke-llm, and make e2e-live (this spends Claude tokens and up to 10 PDL
credits; run it once, and a second time only to confirm a fix). Don't run make eval in full;
run it with the smallest option it offers, if it has one. Report each result and what it cost
where the output says.`))) return stopped('Live')

// 7. Confirm, including flakes.
if (!(await step('Confirm', `
Run make confirm from the repo root and fix anything it finds. Run each long command in the
foreground with the Bash tool's maximum timeout (600000 ms), splitting make confirm into its
tiers (make doctor, make check, make test, make test-workflows, make test-migrations, make
image-check, make e2e) if one call would run longer than that. Don't background a command and
return before it finishes: this phase only counts once every command has an exit status. Then the flake runs: make e2e
ARGS="--repeat-each=3" and make test-workflows three times. A test that fails once and passes
once is a bug in the test or the product: find which and fix it. Report the totals for every
tier, the coverage numbers, and the flaky tests found and their causes.`))) return stopped('Confirm')

// 8. Review.
phase('Review')
const lenses = [
  {
    key: 'tests-that-prove-nothing',
    prompt: `Review the uncommitted changes in ${REPO} (git diff and new files) for tests that would
pass with the feature broken: assertions on mocks instead of outcomes, waits without assertions,
catch-alls, skips and xfails, the replay test replaying nothing, coverage floors set so low they
never bind, CI jobs that swallow failures (continue-on-error, || true), and make targets that
exit 0 on failure. For each finding, name the regression it would let through.`,
  },
  {
    key: 'safety',
    prompt: `Review the uncommitted changes in ${REPO} for safety: any path where a test or CI job
could email a real person or a recipient other than LIVE_TEST_INBOX, spend PDL credits or model
tokens on an ordinary push, print or upload a secret (logs, Playwright traces and reports, CI
artifacts), touch Neon main or another project, or reach production Render.`,
  },
]
const reviews = await parallel(lenses.map((l) => () =>
  agent(`${COMMON}\nYou are a reviewer and change nothing.\n${l.prompt}\nReport only findings you
have confirmed in the code, each with a concrete scenario. An empty list is a fine answer.`,
    { label: `review:${l.key}`, phase: 'Review', schema: FINDINGS })))
const findings = reviews.filter(Boolean).flatMap((r) => r.findings)
log(`Review: ${findings.length} findings (${findings.filter((f) => f.severity === 'blocker').length} blockers)`)
if (findings.length) {
  if (!(await step('Review', `
Fix these review findings in ${REPO}, then re-run make confirm. If you judge a finding wrong
after reading the code, leave it and say why in deviations.

${JSON.stringify(findings, null, 2)}`))) return stopped('Review', { findings })
}

// 9. Docs.
await step('Docs', `
Finish ${REPO}/.docs/testing.md (the tiers, how to run each, what each costs, the flow map, how
to refresh workflow histories and when a change needs workflow.patched, how the live tier stays
away from real people). Update README.md's testing section to point at it and at make doctor,
make dev and make confirm. Fill in section 6 of ${PLAN} with the results from these phases:
${JSON.stringify(done.map((d) => ({ phase: d.phase, ok: d.ok, checks: d.checks, bugs_found: d.bugs_found })), null, 2)}
Set the plan's status line to "built, waiting for the CI run on GitHub". Add testing.md to
.docs/README.md's Current table and the plan to Proposals. Checks: make lint.`)

return {
  phases: done,
  findings,
  needs_naib: done.flatMap((d) => d.needs_naib ?? []),
  bugs_found: done.flatMap((d) => d.bugs_found ?? []),
}
