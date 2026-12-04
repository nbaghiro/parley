# Wrangle

[wrangle.ai](https://wrangle.ai/) is an AI sourcing tool and talent CRM that sits beside the ATS.
Read 2026-12-02 from its product pages, pricing, `llms.txt` and blog. Its help and docs sites
(`docs.wrangle.ai`, `help.wrangle.ai`) don't exist, and `docs.wrangle.io` belongs to an
unrelated company.

## Data

- **Profiles.** A "talent graph" of 800M+ profiles. Whether it is built in-house or licensed,
  and its coverage by country, aren't stated.
- **One search, several pools.** A search covers the talent graph, the team's own network, the
  connected ATS and uploaded CSVs, all scored against the same criteria. Agents can add web
  research.
- **Team network.** The team's LinkedIn connections are synced in, apparently through its Chrome
  extension. The mechanism isn't described.
- **Company data.** Headcount trend, funding, revenue and open roles are attached to profiles.
- **Contacts.** "Background email enrichment" finds work and personal addresses. Through the API
  it costs five credits per person, refunded when no usable email is found. Phone numbers and
  verification aren't described.

## What the user connects

- Google or Outlook, so sequences send from the recruiter's own domain.
- Optionally an ATS, Slack and CSV uploads.
- No data-provider keys. Wrangle's own API keys and MCP OAuth exist for developers.

## How a search runs

1. The recruiter writes a brief in plain English.
2. Wrangle scores each profile against each requirement and cites the evidence.
3. The recruiter replies to tighten or loosen the bar, and it re-scores.

The agent, "Wrangler", takes a standing brief and searches in rounds until the shortlist reaches
the requested size. It reruns daily or weekly, skips people already seen, asks when the brief is
ambiguous and logs every query, rejection and save. It drafts outreach, but "nothing sends until
a person enables the sequence". The Max plan lists "autonomous recruiting" without saying what
changes.

## Outreach

- Email sequences on every paid plan, personalised from the candidate and the role. Recruiters
  can review drafts first, and follow-ups can be automated.
- LinkedIn steps (connect, message, InMail) are on the Scale plan and above. No page says how
  they are sent or through whose account.
- A reply stops the remaining steps and lands in the recruiter's inbox. With Ashby connected, a
  reply can move the candidate's stage.
- Sending limits and warm-up aren't published.

## ATS

Two-way sync with Ashby and Recruit CRM, pushing to Greenhouse jobs, and keeping Lever
opportunities in step. Gem and Workable appear in one blog table only.

## Pricing

Per seat per month, 20% off annually.

| Plan | Monthly | Annual | Credits a month | Adds |
|---|---|---|---|---|
| Starter | $199 | $159 | 5,000 | Sourcing, ATS sync, email sequences, exports |
| Scale | $499 | $399 | 20,000 | Inbound sourcing, LinkedIn outreach, all agent models |
| Max | $999 | $799 | 50,000 | Autonomous recruiting, custom integrations |
| Enterprise | Custom | | Unlimited past 10 seats | SSO, org-wide controls |

Credits pay for contact enrichment, agent runs and API use. In-app search is free on paid plans,
although one blog post caps it at 500 searches per user a month. When credits run out, search
keeps working and enrichment and agents pause until the reset or a top-up. A 7-day trial comes
with Starter.

## Vendors behind it

Its DPA lists Clay Labs for "contact enrichment where enabled", and "RapidAPI and selected
RapidAPI providers" for profile enrichment. How Wrangle appears to call Clay from its backend is
in [`../email-data/clay.md`](../email-data/clay.md), and the wider vendor picture is in
[`vendors.md`](vendors.md).

## Compliance

A privacy policy, terms and a DPA are linked from every page. Opt-out handling, retention, SOC 2
and its position on LinkedIn's terms aren't described on the pages read.

## Sources

- [Home](https://wrangle.ai/)
- [Sourcing](https://wrangle.ai/sourcing)
- [Outreach](https://wrangle.ai/outreach)
- [Pricing](https://wrangle.ai/pricing)
- [llms.txt](https://wrangle.ai/llms.txt)
- [Wrangle vs LinkedIn Recruiter](https://wrangle.ai/blogs/wrangle-vs-linkedin-recruiter-natural-language-sourcing)
- [LinkedIn Hiring Assistant vs AI sourcing tools](https://wrangle.ai/blogs/linkedin-hiring-assistant-vs-ai-sourcing-tools)
- [Best candidate outreach tools](https://wrangle.ai/blogs/best-candidate-outreach-tools-recruiters-2026)
