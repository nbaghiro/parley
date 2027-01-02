# Parley docs

One file per area of the platform. The repository's [`README.md`](../README.md) covers running
Parley locally, and [`CLAUDE.md`](../CLAUDE.md) holds the coding rules. When the code changes
how something works, the matching doc changes in the same commit. Code comments cite these files
by section, so keep section numbers stable or update the citations.

| Doc | What it covers |
|---|---|
| [product.md](product.md) | How the product works for the recruiter: autonomy, Needs you, the screens, a search's life, cards, privacy, the design system and the product decisions |
| [plan.md](plan.md) | What's still ahead: the launch checklist, open work, risks and open questions |
| [data-model.md](data-model.md) | The ten tables and their JSON shapes, the send checks, unsubscribe and never contact, files, retention and account deletion |
| [agents.md](agents.md) | The Temporal workflows, chat turns, cards and their routes, the agent roles and tools, models, limits, logs and errors |
| [auth.md](auth.md) | Sign-in on Neon Auth through the API: the flows, routes, session, CSRF and limits, the Neon settings still to do, and the protocol notes |
| [integrations.md](integrations.md) | Every outside service and whose account it runs on, the recruiter's mailbox, email finding, the sources we won't use, and why Apollo isn't used |
| [pdl.md](pdl.md) | People Data Labs: its terms and what they require of Parley, plans and prices, the APIs, how Parley spends credits, and privacy |
| [linkedin.md](linkedin.md) | LinkedIn in Parley today (manual notes and InMails) and the checklist for its partner APIs |
| [billing.md](billing.md) | The trial, plans through Stripe Checkout and the Customer Portal, the webhooks and the state machine, the fake Stripe, and setting Stripe up in a sandbox |
| [deploy.md](deploy.md) | The Render services in `render.yaml`, their configuration, the checks around a deploy, and recovery |
| [testing.md](testing.md) | The test tiers and what each costs, the e2e stack and fakes, the flow map, coverage, workflow histories, the live tier, CI, the rules for tests and review rounds |

## Design and research

- [design/README.md](design/README.md) lists the HTML mockups the web app was built from and the
  later explorers, served locally at http://gallery.parley.localhost.
- [research/](research/) holds the background written before or during the build. Each folder's
  first doc is its summary: [people-data/report.md](research/people-data/report.md) (why PDL is
  the people base), [competitors/README.md](research/competitors/README.md),
  [email-data/README.md](research/email-data/README.md),
  [agent-architectures/report.md](research/agent-architectures/report.md) (option 3 became
  `agents.md`) and [backend-core-2026-11-30.md](research/backend-core-2026-11-30.md), whose
  header lists what's superseded.
