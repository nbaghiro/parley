# Parley: external connections

A proposal, 2026-12-02, revised the same day: every connection is native, directly with the
provider and under Parley's own app, with no unified middle layer. It covers every outside service Parley needs and who holds the account
for each, with the goal that a recruiter can sign up and see a search running without setting
anything up. `product-vision.md` and `data-model.md` change where it's adopted (section 6).
Updated 2026-12-05 after the competitor research in `research/people-data/report.md`: the contact
layer becomes a two-vendor waterfall, a web-evidence step and ATS rediscovery are added, and
the sources we won't use are listed.

> **Status, 2026-12-05.** Partly adopted: People Data Labs runs on Parley's own key and Apollo is
> gone (migration `0002`; `pdl.md` section 5). The email waterfall, web evidence, ATS
> rediscovery and the LinkedIn levels are still proposals.

## 1. The short version

The recruiter connects one thing: the mailbox they send from. Everything else runs on Parley's
own accounts and is included in the plan.

| Service | What it's for | Account | Recruiter setup |
|---|---|---|---|
| Claude, Gemini | Chat, sourcing, writing, scoring, the Guard | Parley | None |
| People Data Labs | Finding and enriching people | Parley (needs a platform agreement) | None |
| Email finder (Findymail or the bake-off winner) | Finding work emails PDL doesn't have | Parley (terms to confirm) | None |
| MillionVerifier | Checking an address before sending | Parley | None |
| Web search API (Exa or similar) | Evidence of a person's work: sites, talks, papers, GitHub | Parley (terms to confirm) | None |
| ATS (Greenhouse, Ashby, Lever) | Finding past candidates again | The recruiter's ATS, through its own API | Optional, later |
| Cloudflare R2 | Uploaded files | Parley | None |
| Temporal Cloud | Running the workflows | Parley | None |
| Neon Auth | Sign-in | Parley | Signs in with Google or email |
| Gmail (later Outlook) | Sending as the recruiter and reading replies | The recruiter's mailbox | One consent screen |
| LinkedIn | Sign-in, LinkedIn steps, and later messaging and Recruiter data | The recruiter's account, through LinkedIn's own OAuth | Optional (section 5) |
| Calendar | Booking calls after a hand-off | The recruiter's calendar | Optional, later |

Today the code treats PDL, Apollo, Findymail and MillionVerifier as connections the recruiter
can bring keys for (`PROVIDERS` in `api/app/tables.py`, `providers_for` in
`api/app/providers/people.py`). Findymail and MillionVerifier already have platform keys in
settings. This proposal moves people data to a platform account too, drops Apollo and removes
bring-your-own keys from the product at launch.

## 2. The first ten minutes

1. The recruiter signs up with Google or email. No connection is requested.
2. They paste a role. Parley drafts the plan, they press Start, and sourcing runs straight away
   on Parley's PDL account. People appear and get scored within the first minute or two.
3. The first time something is ready to send (an approved person with a drafted intro), Parley
   asks them to connect their mailbox, with the reason in one line: "Connect Gmail so Parley can
   send this from your address and read the replies." Until then the send waits as a decision.
4. LinkedIn and calendar are offered later, only where they'd be used: a LinkedIn step in a
   sequence, or the first hand-off once booking exists.

This order lets the recruiter see the product working before they grant mailbox access.

## 3. Platform accounts

### People Data Labs

The full notes (contract questions, APIs, limits and credit rules) are in `pdl.md`.

PDL becomes the one people source, on Parley's key. Person Search is billed per record
returned (one credit per match), and Pro credits are reported at roughly $0.20 to $0.28 each
depending on volume. Those figures come from third-party pricing summaries, so confirm them with
PDL. At that rate a round that returns 50 people costs about $10 to $14.

**The contract is the open question.** PDL's standard terms sit in its services subscription
agreement, which I couldn't read. Downstream contracts that pass PDL data to customers (for
example Firecrawl's PDL schedule) forbid giving PDL data, or anything derived from it, to a
third party unless an agreement allows it, and reviews describe "product-embedded" use as an
enterprise contract. So before launch we need written confirmation from PDL that showing
people to our users inside Parley is allowed, on which plan and at what price. This is the
first thing to settle, because it decides the cost of every search.

The competitor research backs PDL as the base. No competitor names its profile vendor, but PDL
shows hireEZ, SeekOut, Gem, Hunt Club and Phenom on its HR-tech page and publishes recruiting
case studies (Workable, Hunt Club), and Beamery used it until December 2024. The research also
adds terms to ask for: a warranty that the data was collected lawfully, with indemnity, and
notice of any suit or injunction that affects it. LinkedIn's suits against scrapers ended with
orders that reached the scrapers' customers, so losing a supplier overnight and being asked to
delete what we hold is the realistic risk. The full list is in `pdl.md` section 2.

What changes in Parley:

- **Spend control.** Each plan includes a monthly people allowance. Activity rows already record
  credits spent (`activity.data`), so the allowance is a sum over those rows. When it runs out,
  sourcing pauses with a proposal to raise it, and outreach to people already found carries on.
- **Spend less per round.** Search narrowly from the rubric and request small pages, and enrich
  only people above the line. Never search the same query twice in one search.
- **No sharing between recruiters.** Each recruiter's people stay their own, as now. Reusing one
  recruiter's PDL results for another may also conflict with the licence; confirm with PDL
  before relying on any cross-account cache.

**Layers on top of PDL.** PDL is the base for every person. Native data is added on top only
where it's the recruiter's own and adds something PDL doesn't have:

- people exported from the recruiter's LinkedIn Recruiter (level 3 in section 5), and their InMail
  history;
- LinkedIn profile PDFs and Recruiter project exports the recruiter uploads, which work today;
- replies and the thread itself, from Gmail and LinkedIn;
- past candidates in the recruiter's ATS (Greenhouse, Ashby, Lever), connected directly rather
  than through Kombo or Merge. Metaview, Wrangle and Juicebox all offer this rediscovery.

**Web evidence.** The Sourcer can also search the open web for a person's work: personal
sites, talks, papers, GitHub and press. Metaview's sourcing works this way. It adds evidence to
people PDL found and, later, can find people PDL lacks for niche roles, without buying a second
index. The search API is Exa or similar (`research/people-data/report.md` has the comparison), run on
the personal site, publication and news categories with `linkedin.com` excluded, and never used
for contact details. Its terms need the same review as PDL's: Exa's forbid resale and
sublicensing without consent, so we need written confirmation that results can be shown to our
customers. GitHub's policy forbids using its data for "selling personal information, such as to
recruiters", so public repository work is shown as evidence and emails are never taken from
commit data.

When two sources describe the same person, they merge on the existing keys (LinkedIn URL, then
email). The recruiter's own sources win over PDL for the fields they cover, and `Origin`
records where each person came from.

### Apollo: drop it

Apollo's API terms forbid integrating its API into your own product, or using it on a third
party's behalf, without Apollo's approval. Apollo's own guide says powering a customer-facing
product needs a separate agreement. A platform Apollo account is therefore a second contract to
negotiate, for a source that overlaps with PDL. A recruiter's own key would avoid that, but it
brings back the setup we're removing. I'd remove Apollo now and reconsider it only if PDL
coverage turns out weak for a market we care about.

### Finding and checking emails

Every competitor that says anything about contact data buys it per lookup, at the moment of
outreach, and most use more than one vendor. In Pin's audit of 1.3M recruiting lookups the best
single vendor found an email 55% of the time, and on lookups sent to four vendors, the four
together found 53% against 35% for the best one alone. So the contact layer becomes a waterfall:

1. PDL's `work_email`, from enrichment with `required` set to it;
2. one second finder, chosen by a bake-off on real searches that measures find rate and actual
   bounces;
3. MillionVerifier before any send, as now.

Findymail and MillionVerifier already run on Parley's keys (`findymail_api_key`,
`millionverifier_api_key`), and their usage counts against the same allowance as PDL.
Findymail is now a question to settle before launch, not after: one third-party comparison says
its terms don't allow embedding or resale, which would rule it out on a platform key. That
source is unconfirmed, so ask Findymail directly. Other candidates for the second finder:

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
- **Exa's contact enrichment and its Fiber AI resale.** Exa is for web evidence only.

### Models, storage, workflows and sign-in

Claude and Gemini, R2, Temporal Cloud and Neon Auth are Parley's own infrastructure and were
never recruiter connections. Model spend is already tracked per run, so it can sit under the
same plan limits.

## 4. The recruiter's mailbox

Sending from the recruiter's own address is the one connection that can't be avoided.
Candidates reply to a person they can look up, and a shared Parley sending domain would read as
bulk outreach and hurt deliverability. So the question is how we get access with the least
friction and cost.

Parley requests `gmail.send` and `gmail.readonly` today. Google classifies `gmail.send` as
sensitive, which needs an OAuth verification but no security assessment. `gmail.readonly` is
restricted. An app that keeps restricted data on its servers needs a CASA security assessment
by an approved lab, repeated every 12 months. Until then the app can only run in testing mode,
which allows up to 100 named test users, and Google expires a testing app's refresh tokens after
7 days, so each tester reconnects Gmail weekly (`.docs/deploy.md`, Gmail while the Google app
is in Testing).

| Option | How it works | Cost and risk |
|---|---|---|
| **A. Our own Google app, verified** (recommended) | Keep the current direct integration and start Google's verification and CASA now. Beta runs as a test app with up to 100 named test users. | One assessment a year. The price depends on the tier: a 2024 report quotes about $540 a year for Tier 2, and older reports quote far more. The consent screen says Parley. |
| B. Send-only scope | Request only `gmail.send`. Replies go to a Parley address through Reply-To and are forwarded on. | No CASA, but candidates see a different reply address, and replies don't arrive in the recruiter's own Gmail thread. It weakens the main trust point of sending as yourself. |
| C. A unified provider (Unipile or Nylas) | Their pre-certified Google app connects the mailbox; we call their API. | No CASA for us at first, and Outlook and LinkedIn come through the same API. Unipile charges about €5 per connected account per month. The consent screen names the vendor, and every customer of theirs shares one Google app. |
| D. A Parley sending domain | Send from a Parley-owned address for each recruiter. | No mailbox access at all, but it reads as bulk mail and isn't the recruiter. I'd rule it out. |

I recommend A. Most of it is built and tested, it keeps Parley's name on the consent screen,
and the 100-user testing limit covers the beta. We don't plan to use C; it stays listed only as
the fallback if verification stalls badly.

**Outlook** goes through Microsoft Graph (`Mail.Send`, `Mail.Read`). Microsoft has no CASA
equivalent for this; it asks for publisher verification of the app. It can follow Gmail shortly
after launch, behind the same mailbox interface.

## 5. Optional connections

**LinkedIn.** (The registration and application checklist is in `linkedin.md`.) The goal is the same as Gmail: the recruiter signs in to LinkedIn through
LinkedIn's own OAuth, and Parley works with their LinkedIn on their behalf. LinkedIn doesn't
license its member data for search to anyone, so "official" here means one of its APIs, each
tied to a narrow job. They come in three levels. None is needed for the core loop: search runs
on PDL and email goes through the recruiter's mailbox.

| Level | What Parley gets | Access |
|---|---|---|
| 1. Sign In with LinkedIn | The recruiter's name, email and photo (OpenID Connect: `openid`, `profile`, `email`) | Self-serve, available now |
| 2. Messages API | Sending a message from the recruiter's account, and the thread it starts | Approved partners only |
| 3. Recruiter System Connect | Exporting people from LinkedIn Recruiter into Parley in one click, InMail history, and LinkedIn's profile widget inside Parley | Talent Solutions partners only, after certification |

There's no self-serve API for searching people. LinkedIn retired open people search years ago,
and Sales Navigator's partner programme (SNAP) says it isn't taking new partners. So
search inside LinkedIn stays with the recruiter's own LinkedIn Recruiter seat, and level 3 is
how its results reach Parley.

The Messages API has consent rules that shape the product. Every send must come from a specific
action by the member; automated or scheduled events don't count. When Parley offers a drafted
message, the member must see the whole draft, be able to edit it and take a separate step to
send it. In Parley that means a LinkedIn step is always a decision: the recruiter reads the
draft and presses Send, and the API sends it. Follow-ups on LinkedIn can't go out on a schedule
by themselves, even under Autopilot. Email follow-ups still can. The code already makes a
LinkedIn step wait for the recruiter, so this matches.

Until partner access is approved, a LinkedIn step works as it does now. Parley drafts it, the
recruiter opens the profile from the card, pastes the copied text, sends it and presses "I sent
it". Replies are added with "Add a reply from LinkedIn".

We won't automate the recruiter's LinkedIn session (Unipile, HeyReach and similar tools work
this way). LinkedIn's user agreement prohibits it, accounts get restricted, and it isn't native.
The same applies to scraping profiles with a browser extension. The cost is real: LinkedIn
removed the company pages of Pin, Gem and Neuroscale in September and October 2026, citing
scraping, and Pin lists Unipile as a subprocessor. The user agreement also forbids using member
data obtained "through third parties (such as search tools or data aggregators or brokers)", so
LinkedIn data bought from a vendor carries the same exposure as scraping it ourselves.

**What to do now:** ship level 1 as an optional sign-in and to link the recruiter's profile.
Start the Talent Solutions partner conversation for level 3, the only route that brings real
LinkedIn data into Parley; it needs a Job Posting API integration first, so it's a longer
project. Apply for the Messages API too, but don't plan around it: it's rarely granted, so
manual LinkedIn steps stay the default.

**Calendar.** Booking calls after a hand-off needs the recruiter's Google or Microsoft calendar.
The Google Calendar scopes are sensitive, not restricted, so verification is lighter than
Gmail's. It's planned after launch, as the product vision says.

## 6. What changes in the docs and code if we adopt this

- `connection.provider` becomes `gmail`, `outlook`, `linkedin` and `calendar`. The rows for
  PDL, Apollo, Findymail and MillionVerifier go, along with key entry in Settings and the
  "provider key rejected" card. A platform provider failing becomes an operator alert plus a
  plain notice to the recruiter that sourcing is delayed.
- `Origin.key_owner` goes, since every source is Parley's. `Origin.kind` loses `apollo`.
- `api/app/providers/apollo.py` is removed, and `providers_for` returns the platform PDL adapter.
- The plan gains a monthly people allowance, read from activity rows, with the proposal to
  raise it when it runs out.
- Contact lookup becomes a waterfall: PDL `work_email`, then the second finder, then
  MillionVerifier. Each step's credits land in its activity row.
- The Sourcer gains a web-evidence step through a search-API adapter, with evidence stored
  against the rubric line it supports and its source URL kept for access requests.
- ATS adapters (Greenhouse, Ashby, Lever) for rediscovery, after launch.
- The mailbox is requested when it's first needed, rather than during setup.
- The product vision's Failed connections line changes to "Gmail disconnected" only.

## 7. Open questions, in order

1. **PDL contract.** Is in-product use allowed, on which plan, at what price per record, and
   with the sourcing warranty and injunction notice in `pdl.md` section 2?
2. **Findymail and MillionVerifier terms** for use inside a product. Findymail's is now a
   launch blocker; if it's no, the bake-off picks the replacement.
3. **Counsel.** Whether Parley counts as a California data broker (and so owes Delete Act
   deletions every 45 days), and whether fit scores could count as consumer reports under the
   FCRA, which a pending class action against Eightfold argues.
4. **Plan pricing.** How many people a month each plan includes, given the PDL price.
5. **Google verification.** Submit now so CASA is done before the 100-user limit matters.
6. **Web search terms.** Written confirmation from Exa (or the chosen API) that results can
   be shown to our customers, plus its DPA and zero data retention.
7. **LinkedIn partner access.** Scope the Talent Solutions route (Job Posting first, then
   Recruiter System Connect); apply for the Messages API without depending on it.

Sources (the competitor and vendor evidence is in `research/people-data/report.md`):

- [Gmail API scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) and
  [restricted scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)
- [Google security assessment](https://support.google.com/cloud/answer/13465431?hl=en) and
  [CASA cost discussion, 2024](https://groups.google.com/g/google-apps-script-community/c/XgsHT2Fr7u8)
- [PDL pricing details](https://docs.peopledatalabs.com/docs/pricing-detail),
  [PDL plan tiers](https://docs.peopledatalabs.com/docs/plan-tiers) and
  [Firecrawl's PDL data terms](https://www.firecrawl.dev/terms/third-party-data/people-data-labs/I-1.1.0)
- [Apollo API terms](https://www.apollo.io/terms/api) and
  [Apollo on using its API in your own application](https://www.apollo.io/insights/how-can-i-use-the-apollo-api-as-a-data-source-for-my-own-application)
- [Unipile pricing](https://www.unipile.com/pricing-api/) and
  [Nylas shared Google app](https://developer.nylas.com/docs/provider-guides/google/shared-gcp-app/)
