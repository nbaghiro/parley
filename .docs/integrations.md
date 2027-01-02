# Parley: integrations

Every outside service Parley uses, whose account each one runs on, and the terms that decide how
it can be used. The recruiter connects one thing, the mailbox they send from; everything else
runs on Parley's own accounts and is included in the plan. Every connection is native, directly
with the provider and under Parley's own app, with no unified middle layer.

People Data Labs has its own doc (`pdl.md`), and so does LinkedIn (`linkedin.md`). This one was
first written as a proposal on 2026-12-02 and updated on 2026-12-05 after the competitor research
in `research/people-data/report.md`. Section 1 says what's built; section 8 lists what's still a
proposal.

## 1. The services

| Service | What it's for | Account | Recruiter setup | Today |
|---|---|---|---|---|
| Claude (Anthropic) | Chat, sourcing, writing, scoring, the Guard | Parley (`ANTHROPIC_API_KEY`) | None | Built |
| Google Gemini | The same roles, chosen per role by the `LLM_*` settings | Parley (`GEMINI_API_KEY`) | None | Built |
| People Data Labs | Finding and enriching people | Parley (`PDL_API_KEY`) | None | Built; the terms to settle are in `pdl.md` section 2 |
| Findymail | Finding an email address Parley doesn't have | Parley (`FINDYMAIL_API_KEY`) | None | Built; terms under review (section 3) |
| MillionVerifier | Checking an address before anything is sent to it | Parley (`MILLIONVERIFIER_API_KEY`) | None | Built; terms under review |
| Temporal | Running the workflows | Parley | None | The dev server in `docker-compose.yml` locally, Temporal Cloud with an API key in production |
| Cloudflare R2 | Uploaded files | Parley | None | A local folder in development, R2 in production (`data-model.md` section 5) |
| Neon Auth | Sign-up, sign-in, codes, Google sign-in and their mail | Parley | Signs in with Google or email | Built (`auth.md`) |
| Gmail | Sending as the recruiter and reading replies | The recruiter's mailbox | One consent screen | Built; Google's verification still to do (section 4) |
| Outlook | The same, for Microsoft mailboxes | The recruiter's mailbox | One consent screen | Later (section 4) |
| LinkedIn | Connection notes and InMails | The recruiter's own LinkedIn | None; they send by hand | Manual (`linkedin.md`) |
| Web search API (Exa or similar) | Evidence of a person's work: sites, talks, papers, GitHub | Parley (terms to confirm) | None | Proposal (section 3) |
| ATS (Greenhouse, Ashby, Lever) | Finding past candidates again | The recruiter's ATS, through its own API | Optional | Later |
| Calendar | Booking calls after a hand-off | The recruiter's calendar | Optional | Later (section 6) |

`.env.example` lists every environment variable, with a comment on each. The `connection` table
holds only what the recruiter connects (`data-model.md` section 2.2), which is Gmail today.
People Data Labs and Apollo connections were removed with migration `0002`, and Settings
doesn't ask for provider keys. A platform key a provider refuses is logged as an error for the
operator and isn't shown to the recruiter.

## 2. The first ten minutes

1. The recruiter signs up with Google or email. No connection is requested.
2. They paste a role. Parley drafts the plan, they press Start, and sourcing runs straight away
   on Parley's PDL account. People appear and get scored within the first minute or two.
3. Connecting Gmail is one step of Today's setup checklist, and an approved email waits until
   the mailbox is connected, with the reason in one line.
4. LinkedIn steps need nothing connected. Calendar is offered once booking exists.

This order lets the recruiter see the product working before they grant mailbox access.

## 3. Platform accounts

### People Data Labs

PDL is the one people source, on Parley's key, and the base record for every person: current
title and company, work history, skills, location, LinkedIn URL and, on paid plans, contact
fields. `pdl.md` covers the contract, prices, APIs, limits and credit rules.

**Layers on top of PDL.** Native data is added only where it's the recruiter's own and adds
something PDL doesn't have:

- LinkedIn profile PDFs, pasted profiles and Recruiter exports the recruiter brings, which work
  today;
- replies and the thread itself, from Gmail and pasted LinkedIn replies;
- later, people exported from LinkedIn Recruiter through Recruiter System Connect, with their
  InMail history (`linkedin.md`), and past candidates in the recruiter's ATS (Greenhouse,
  Ashby, Lever), connected directly rather than through Kombo or Merge. Metaview, Wrangle and
  Juicebox all offer this rediscovery.

When two sources describe the same person, they merge on the existing keys (LinkedIn URL, then
email, then provider id). The recruiter's own sources win over PDL for the fields they cover, and
`person.origin` records where each person came from.

**Web evidence** (proposal). The Sourcer could also search the open web for a person's work:
personal sites, talks, papers, GitHub and press. Metaview's sourcing works this way. It adds
evidence to people PDL found and, later, could find people PDL lacks for niche roles, without
buying a second index. The search API is Exa or similar (`research/people-data/report.md` has
the comparison), run on the personal site, publication and news categories with `linkedin.com`
excluded, and never used for contact details. Its terms need the same review as PDL's: Exa's
forbid resale and sublicensing without consent, so we need written confirmation that results can
be shown to our customers. GitHub's policy forbids using its data for "selling personal
information, such as to recruiters", so public repository work would be shown as evidence and
emails never taken from commit data.

### Finding and checking emails

Every competitor that says anything about contact data buys it per lookup, at the moment of
outreach, and most use more than one vendor. In Pin's audit of 1.3M recruiting lookups the best
single vendor found an email 55% of the time, and on lookups sent to four vendors, the four
together found 53% against 35% for the best one alone.

Today the Writer uses an address Parley already has (from PDL's enrichment or an import), then
asks Findymail, and MillionVerifier checks every address before anything is sent to it. Each
lookup charges the search's credits. The proposal is a measured waterfall:

1. PDL's `work_email` and personal addresses, from enrichment with `required` set;
2. one second finder, chosen by a bake-off on real searches that measures find rate and actual
   bounces;
3. MillionVerifier before any send, as now.

Findymail is a question to settle before launch. Its pricing page allows embedding, but its
acceptable use policy bans use for a third party's benefit, and one third-party comparison says
its terms don't allow embedding or resale, which would rule it out on a platform key. Ask
Findymail directly (`research/email-data/README.md`). Other candidates for the second finder:

- **Hunter:** the cleanest sourcing (domains on the public web, not LinkedIn), but its content
  policy bars resale without written authorisation, so it needs an agreement.
- **Wiza:** the best find rate in Pin's audit; its sourcing and terms are still unchecked.

### Sources we won't use

- **Bright Data's LinkedIn dataset, and Proxycurl's successors.** Scraped LinkedIn data by their
  own description. Proxycurl shut down in July 2025 under an injunction it had to send to its
  customers.
- **Live LinkedIn fetching** from people-search APIs (Clado, Crustdata's Sales Navigator search,
  Fiber AI's live fetch). Their own docs describe it.
- **ContactOut.** Its core product reads LinkedIn profiles in the browser, the model France's
  CNIL fined KASPR €240,000 for.
- **Coresignal, Crustdata, Aviato or Forager as a second index.** At their scale the data is
  very likely LinkedIn-derived, though none says so. Only if a bake-off shows a real coverage
  gap, and only with a written sourcing warranty.
- **Firecrawl's PDL resale.** Its schedule allows internal use only, with no employment use.
- **Exa's contact enrichment and its Fiber AI resale.** Exa would be for web evidence only.
- **Apollo** (section 7).

### Models, storage, workflows and sign-in

Claude and Gemini, R2, Temporal Cloud and Neon Auth are Parley's own infrastructure and were
never recruiter connections. Model spend is tracked per run, so it can sit under the same plan
limits.

## 4. The recruiter's mailbox

Sending from the recruiter's own address is the one connection that can't be avoided.
Candidates reply to a person they can look up, and a shared Parley sending domain would read as
bulk outreach and hurt deliverability.

Parley requests `gmail.send` and `gmail.readonly`. Google classifies `gmail.send` as sensitive,
which needs an OAuth verification but no security assessment. `gmail.readonly` is restricted.
An app that keeps restricted data on its servers needs a CASA security assessment by an approved
lab, repeated every 12 months. Until then the app runs in testing mode, which allows up to 100
named test users, and Google expires a testing app's refresh tokens after 7 days, so each tester
reconnects Gmail weekly (`deploy.md`, Gmail while the Google app is in Testing).

| Option | How it works | Cost and risk |
|---|---|---|
| **A. Our own Google app, verified** (chosen) | Keep the direct integration and go through Google's verification and CASA. Beta runs as a test app with up to 100 named test users. | One assessment a year. The price depends on the tier: a 2024 report quotes about $540 a year for Tier 2, and older reports quote far more. The consent screen says Parley. |
| B. Send-only scope | Request only `gmail.send`. Replies go to a Parley address through Reply-To and are forwarded on. | No CASA, but candidates see a different reply address, and replies don't arrive in the recruiter's own Gmail thread. It weakens the main trust point of sending as yourself. |
| C. A unified provider (Unipile or Nylas) | Their pre-certified Google app connects the mailbox; we call their API. | No CASA for us at first. Unipile charges about €5 per connected account per month. The consent screen names the vendor, and every customer of theirs shares one Google app. |
| D. A Parley sending domain | Send from a Parley-owned address for each recruiter. | No mailbox access at all, but it reads as bulk mail and isn't the recruiter. Ruled out. |

A is built and tested, keeps Parley's name on the consent screen, and the 100-user testing
limit covers the beta. C stays listed only as the fallback if verification stalls badly.

**Outlook** would go through Microsoft Graph (`Mail.Send`, `Mail.Read`). Microsoft has no CASA
equivalent for this; it asks for publisher verification of the app. It can follow Gmail after
launch, behind the same mailbox interface.

## 5. LinkedIn

LinkedIn is manual today, and the recruiter sends every LinkedIn message themselves.
`linkedin.md` covers why, the limits Parley drafts to, and the partner APIs that would come
later.

## 6. Calendar

Booking calls after a hand-off needs the recruiter's Google or Microsoft calendar. The Google
Calendar scopes are sensitive, not restricted, so verification is lighter than Gmail's. It's
planned after launch; the `calendar` connection provider is reserved for it.

## 7. Apollo: why it isn't used

Apollo was a people source on the recruiter's own key until 2026-12-05, when commit `663dc48`
removed it with the move to Parley's PDL key. It stays out for launch:

- **Its standard terms don't allow Parley's use.** The API terms limit use to "your internal
  business purposes" and forbid integrating the APIs into your product without Apollo's
  approval, and an Apollo article says any integration that exposes Apollo data to non-Apollo
  users needs a separate custom contract.
- **Approval means the Data Reseller Program.** It's the only route to a platform account: a
  call with the partnership team, a trial key, then the API Reseller agreement. Prices,
  minimums and the agreement aren't public. Going by Firecrawl's Apollo schedule, each Parley
  customer would likely have to accept Apollo's Terms of Service, the data couldn't be used for
  any FCRA purpose, and opt-outs would have to be applied as they arrive. Apollo's OAuth partner
  route only works for recruiters who already pay for Apollo.
- **It overlaps with PDL.** A second vendor means a second contract, a second deletion feed and
  a second FCRA question. Apollo's data is built for B2B sales, partly from its customers'
  inboxes and calendars, and its free search returns masked last names with no LinkedIn URL, so
  each hit would need paid enrichment before it could be shown or matched.
- **No recruiting product we checked uses Apollo on its own account.** Where recruiting tools
  connect to Apollo at all, it's on the recruiter's own Apollo account.

If a bake-off on real searches shows PDL short of people in a market we care about, the next
step is one call with Apollo's reseller team for a price and terms, and then the reseller
agreement. The code that called Apollo is in git history before `663dc48`. The full notes are in
`research/people-data/apollo.md` and `research/people-data/apollo-competitor-use.md`.

## 8. What's still a proposal

- The second email finder, chosen by a bake-off (section 3).
- The Sourcer's web-evidence step through a search-API adapter, with evidence stored against the
  rubric line it supports and its source URL kept for access requests.
- ATS adapters (Greenhouse, Ashby, Lever) for rediscovery, after launch.
- A monthly people allowance per plan, read from activity rows, with a proposal to raise it
  when it runs out (`pdl.md` section 6).
- Dropping the unused `findymail` and `millionverifier` values from `connection.provider` and
  `Origin.key_owner` from the origin shape, since every key is now Parley's.

## 9. Open questions, in order

1. **PDL contract** (`pdl.md` section 2).
2. **Findymail and MillionVerifier terms** for use inside a product. Findymail's is a launch
   blocker; if it's no, the bake-off picks the replacement.
3. **Counsel.** Whether Parley counts as a California data broker (and so owes Delete Act
   deletions every 45 days), and whether fit scores could count as consumer reports under the
   FCRA, which a pending class action against Eightfold argues.
4. **Plan pricing.** How many people a month the plan includes, given the PDL price.
5. **Google verification.** Submit early so CASA is done before the 100-user limit matters.
6. **Web search terms.** Written confirmation from Exa (or the chosen API) that results can be
   shown to our customers, plus its DPA and zero data retention.

## Sources

The competitor and vendor evidence is in `research/people-data/report.md`.

- [Gmail API scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) and
  [restricted scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)
- [Google security assessment](https://support.google.com/cloud/answer/13465431?hl=en) and
  [CASA cost discussion, 2024](https://groups.google.com/g/google-apps-script-community/c/XgsHT2Fr7u8)
- [Unipile pricing](https://www.unipile.com/pricing-api/) and
  [Nylas shared Google app](https://developer.nylas.com/docs/provider-guides/google/shared-gcp-app/)
- [Apollo API terms](https://www.apollo.io/terms/api) (13 August 2024) and
  [Apollo Terms of Service](https://www.apollo.io/terms) (10 August 2026)
- [Apollo on using its API in your own application](https://www.apollo.io/insights/how-can-i-use-the-apollo-api-as-a-data-source-for-my-own-application)
  and [on reseller contracts](https://www.apollo.io/insights/evaluate-apollos-interfaceintegration-with-salesforce-for-a-reseller-offering-to-customers)
- [Apollo Data Reseller Program](https://www.apollo.io/partners/api-reseller) and
  [Firecrawl's Apollo data terms](https://www.firecrawl.dev/terms/third-party-data/apollo/F-1.0.2)
