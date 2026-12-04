# Parley docs

Each doc is marked **current** (describes the code or the product as it is now), **reference**
(research or design input that still informs decisions) or **historical** (kept for the
record, superseded in parts). Updated 2026-12-04.

## Current

| Doc | What it covers |
|---|---|
| [product-vision.md](product-vision.md) | The product as the recruiter sees it: searches, autonomy levels, Needs you, the screens |
| [data-model.md](data-model.md) | The nine tables, their JSON shapes, files in R2, retention and account deletion |
| [agent-runtime.md](agent-runtime.md) | The Temporal workflows, chat turns, the agent roles and tools, models, the Guard and limits |
| [plan.md](plan.md) | Settled decisions, the design system, integrations, security, testing, milestones, and the launch blockers and open questions in section 15 |

When the code changes how something works, the matching current doc changes in the same
commit. Code comments cite `data-model.md` and `agent-runtime.md` by section.

## Design

[design/](design/README.md): the two HTML mockups the web app was built from, for layout and for
colour and type. Served locally at http://gallery.parley.localhost.

## Research

| Doc | Status | What it covers |
|---|---|---|
| [research/competitors/](research/competitors/README.md) | Reference, 2026-12-02 | How Pin, Wrangle, Metaview and Juicebox get their data and what users connect, and which vendors sit behind them |
| [research/email-data/](research/email-data/README.md) | Reference, 2026-12-02 | Email finders and verifiers compared, why Findymail and MillionVerifier are under review, and Clay as a backend |
| [research/agent-architectures/](research/agent-architectures/report.md) | Historical, 2026-12-01 | The six agent architectures considered; option 3 was adopted in `agent-runtime.md` |
| [research/backend-core-2026-11-30.md](research/backend-core-2026-11-30.md) | Historical, 2026-11-30 | Provider terms, compliance, Gmail and LinkedIn, and the pre-Temporal runtime design. Its header lists what's superseded |

## Archive

| Doc | Why it's kept |
|---|---|
| [archive/launch-qa-2026-11-m4.md](archive/launch-qa-2026-11-m4.md) | The QA ticket plan written at M4. Out of date, but its ticket format can be reused for the pre-launch checklist |
