# Parley docs

The docs, grouped by what they're for. The repository's [`README.md`](../README.md) covers
running Parley locally, and [`CLAUDE.md`](../CLAUDE.md) holds the coding rules.

## Core guides

These describe the code as it is. When the code changes how something works, the matching
guide changes in the same commit. Code comments cite `data-model.md` and `agent-runtime.md` by
section.

| Doc | What it covers |
|---|---|
| [product-vision.md](product-vision.md) | The product as the recruiter sees it: searches, autonomy levels, Needs you, the screens |
| [data-model.md](data-model.md) | The ten tables and their JSON shapes, the send checks, unsubscribe and never contact, files, retention and account deletion |
| [agent-runtime.md](agent-runtime.md) | The Temporal workflows, chat turns, cards and their routes, the agent roles and tools, models, limits, logs and errors |
| [testing.md](testing.md) | The test tiers and what each costs, the e2e stack, fakes and development routes, the flow map, coverage, workflow histories, the live tier, the eval set and CI |
| [deploy.md](deploy.md) | The Render services in `render.yaml`, their configuration, and the checks before and after a deploy |
| [review-loop.md](review-loop.md) | The playbook for a full review, fix and cleanup pass over the project |

## Decisions and plans

| Doc | What it covers |
|---|---|
| [plan.md](plan.md) | The MVP plan, kept for its settled decisions, the design system, integrations and security, and the launch blockers and open questions in section 15 |
| [neon-auth-plan.md](neon-auth-plan.md) | Sign-in moved to the API on Neon Auth: built, with the Neon settings in its section 5 still to do, and the protocol notes from the `dev` branch |
| [connections.md](connections.md) | Every outside service on Parley's own accounts, so the recruiter connects only their mailbox; partly adopted, with its open questions in order |
| [pdl.md](pdl.md) | People Data Labs as the platform people source: the contract to ask for, plans and prices, the APIs and privacy |
| [apollo.md](apollo.md) | Apollo as a possible second people source, and why it waits until PDL falls short |
| [linkedin.md](linkedin.md) | The checklist for registering with LinkedIn and applying for its partner APIs |
| [testing-plan.md](testing-plan.md) | The plan that built the test tiers, with the results of that round; `testing.md` is the guide now |

## Design

[design/README.md](design/README.md) lists the HTML mockups the web app was built from, the app,
marketing, product and Marlo explorers, and the Wrangle design reference
([design/reference/wrangle/README.md](design/reference/wrangle/README.md)). They're served
locally at http://gallery.parley.localhost.

## Research

Reference material written before or during the build. Each folder's first doc is its summary.

| Doc | What it covers |
|---|---|
| [research/people-data/report.md](research/people-data/report.md) | Why PDL stays Parley's licensed people base. Notes: [vendor-landscape.md](research/people-data/vendor-landscape.md), [incumbent-platforms.md](research/people-data/incumbent-platforms.md), [ai-native-sourcers.md](research/people-data/ai-native-sourcers.md), [wrangle-pin-metaview.md](research/people-data/wrangle-pin-metaview.md), [ai-search.md](research/people-data/ai-search.md), [apollo.md](research/people-data/apollo.md), [apollo-competitor-use.md](research/people-data/apollo-competitor-use.md) |
| [research/competitors/README.md](research/competitors/README.md) | How Pin, Wrangle, Metaview and Juicebox get their data and what users connect, and the vendors behind them |
| [research/email-data/README.md](research/email-data/README.md) | Email finders and verifiers compared, and Clay as a backend |
| [research/agent-architectures/report.md](research/agent-architectures/report.md) | The agent architectures considered; option 3 became `agent-runtime.md`. Notes: [framework-guidance.md](research/agent-architectures/framework-guidance.md), [production-products.md](research/agent-architectures/production-products.md), [recruiting-agents.md](research/agent-architectures/recruiting-agents.md) |
| [research/backend-core-2026-11-30.md](research/backend-core-2026-11-30.md) | Provider terms, compliance, Gmail and LinkedIn, and the pre-Temporal runtime design; its header lists what's superseded |

## Archive

| Doc | Why it's kept |
|---|---|
| [archive/launch-qa-2026-11-m4.md](archive/launch-qa-2026-11-m4.md) | The QA ticket plan written at M4. Out of date, but its ticket format can be reused for a pre-launch checklist |
