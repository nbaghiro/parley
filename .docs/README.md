# Parley docs

Each doc is marked **current** (describes the code or the product as it is now), **reference**
(research or design input that still informs decisions) or **historical** (kept for the
record, superseded in parts). Updated 2026-12-07.

## Current

| Doc | What it covers |
|---|---|
| [product-vision.md](product-vision.md) | The product as the recruiter sees it: searches, autonomy levels, Needs you, the screens |
| [data-model.md](data-model.md) | The nine tables, their JSON shapes, files in R2, retention and account deletion |
| [agent-runtime.md](agent-runtime.md) | The Temporal workflows, chat turns, the agent roles and tools, models, the Guard and limits |
| [plan.md](plan.md) | Settled decisions, the design system, integrations, security, testing, milestones, and the launch blockers and open questions in section 15 |
| [testing.md](testing.md) | The test tiers, how to run each and what each costs, the flow map with the spec that proves each recruiter flow, coverage, workflow histories and `workflow.patched`, and how the live tier stays away from real people |

When the code changes how something works, the matching current doc changes in the same
commit. Code comments cite `data-model.md` and `agent-runtime.md` by section.

## Proposals

Not adopted yet. Each says what would change in the current docs and the code if it is.

| Doc | Status | What it covers |
|---|---|---|
| [connections.md](connections.md) | Proposal, partly adopted 2026-12-05 | Every outside service on Parley's own accounts, so the recruiter connects only their mailbox: PDL as a platform account, Apollo dropped, a two-vendor email waterfall, web evidence and ATS rediscovery, and the open questions in order |
| [pdl.md](pdl.md) | Current for the code, open for the contract, 2026-12-05 | People Data Labs as the platform people source: the contract to ask for, plans and prices, the APIs, how to spend credits, and privacy |
| [apollo.md](apollo.md) | Proposal, 2026-12-07 | Apollo as a second platform source: the reseller programme, prices and limits, how competitors use Apollo, and why it waits until PDL falls short |
| [linkedin.md](linkedin.md) | Checklist, 2026-12-02, revised 2026-12-05 | Registering with LinkedIn and applying for Sign In, the Messages API and Recruiter System Connect, and why LinkedIn-derived vendor data isn't a workaround |
| [neon-auth-plan.md](neon-auth-plan.md) | Built 2026-12-07, waiting for the Neon settings in its section 5 | Sign-in moved from the browser to the API: the first-party `parley_session` cookie, password sign-in alongside codes and Google, the CSRF check and limits, the stand-in for tests, account deletion at Neon, and the protocol notes from the `dev` branch |
| [testing-plan.md](testing-plan.md) | Built 2026-12-07, waiting for the CI run on GitHub | The confirmation layer: the nine test tiers, CI and the local stack, workflow replay and resilience, migrations, the production image, the flow map and the live tier, with the results of the run that built it in section 6 |

## Design

[design/](design/README.md): the two HTML mockups the web app was built from, for layout and for
colour and type, the app explorer, and a Wrangle design reference. Served locally at
http://gallery.parley.localhost.

## Research

| Doc | Status | What it covers |
|---|---|---|
| [research/people-data/](research/people-data/report.md) | Reference, 2026-12-05, Apollo notes 2026-12-07 | Where competitors' people data comes from, why PDL stays the licensed base, how contact data is bought, the LinkedIn and California risks, AI search engines like Exa, and Apollo (apollo.md, apollo-competitor-use.md) |
| [research/competitors/](research/competitors/README.md) | Reference, 2026-12-02 | How Pin, Wrangle, Metaview and Juicebox get their data and what users connect, and which vendors sit behind them |
| [research/email-data/](research/email-data/README.md) | Reference, 2026-12-02 | Email finders and verifiers compared, why Findymail and MillionVerifier are under review, and Clay as a backend |
| [research/agent-architectures/](research/agent-architectures/report.md) | Historical, 2026-12-01 | The six agent architectures considered; option 3 was adopted in `agent-runtime.md` |
| [research/backend-core-2026-11-30.md](research/backend-core-2026-11-30.md) | Historical, 2026-11-30 | Provider terms, compliance, Gmail and LinkedIn, and the pre-Temporal runtime design. Its header lists what's superseded |

## Archive

| Doc | Why it's kept |
|---|---|
| [archive/launch-qa-2026-11-m4.md](archive/launch-qa-2026-11-m4.md) | The QA ticket plan written at M4. Out of date, but its ticket format can be reused for the pre-launch checklist |
