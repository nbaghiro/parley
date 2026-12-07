# Apollo: a second people source on a platform account

Notes on whether Parley could use Apollo on its own key and contract, so recruiters never need
an Apollo account, written 2026-12-06. `connections.md` section 3 dropped Apollo because its API
terms forbid building it into a product without approval. This doc checks what that approval
would take, what it would cost, and how it would fit beside PDL. Facts come from Apollo's docs
and terms as of this date unless marked otherwise; the research notes are in
`research/people-data/apollo.md`.

## 1. What Apollo would be for in Parley

PDL stays the base record for every person (`pdl.md`). Apollo could add two things:

- **A second index for search.** Apollo's People API Search costs no credits, so it could widen
  a round cheaply where PDL returns too few people.
- **A second enrichment and email source.** Apollo enrichment returns a work email and
  employment history for 1 credit, which could serve as a step in the contact waterfall
  (`connections.md` section 3).

Apollo says it holds more than 240 million contacts and 30 million companies. It's built for
B2B sales, and much of its data comes from customers' inboxes and calendars through its
contributor network. I found nothing on how well it covers software engineers or Canada. My
guess is that it's stronger on the buyers sales teams prospect than on individual engineers, but
only a bake-off on real searches can settle that.

## 2. The contract and programmes

Apollo has three ways in. Only one gives Parley a platform account.

**Data Reseller Program (the platform route).** Apollo's reseller page invites companies to
"embed industry-leading B2B data into your product", covering people search, people and company
enrichment, job postings and news. The steps are a call with the partnership team, a trial key,
then the API Reseller agreement, which the page says most partners sign within a week. Apollo's
key screen has a matching "Reseller" integration type, described as one that "provides Apollo
data to end users without requiring each end user to connect their own Apollo account". That is
Parley's case. Prices, minimums and the agreement itself are not public.

The one reseller contract I could read is Firecrawl's Apollo schedule (effective 2026-10-07).
It shows how Apollo passes its terms through:

- every customer who receives Apollo data accepts Apollo's Terms of Service, which "are a
  contract between you and Apollo";
- the customer may "display, use, copy, cache, store, and make derivative works of Apollo Data"
  for its own purposes, recruiting included, and keep what it already has when access ends;
- it may not make the data available outside its organisation, train models with it, or use it
  for any FCRA purpose;
- it must delete a person's Apollo data when an opt-out or deletion request is passed on.

If Apollo's reseller agreement works the same way, each Parley customer would accept Apollo's
ToS at sign-up. That's an inference from one reseller's contract, so ask.

**OAuth partner (only for mutual customers).** Apollo's OAuth flow lets "your app's users"
grant access to their own Apollo account, and the authorising user must be an admin or hold an
OAuth permission. The Integration Partner Agreement (1 December 2025) defines a customer as one
"that has contracted for services from both Apollo and Partner", and forbids incorporating
Apollo data "into Customer's own products or services". This is the bring-your-own-account
model we're moving away from. It could be useful later for customers who already pay for Apollo.

**Standard API terms (not usable).** The API terms (13 August 2024, still live) limit use to
"your internal business purposes (unless otherwise agreed in an Apollo Agreement)" and forbid
integrating "the APIs with your product or services, unless Apollo has authorized or approved".
The main ToS (10 August 2026) adds "selling, sublicensing, or otherwise providing access to any
API to any third party". An Apollo article (14 September 2026) says "any integration that exposes
or resells Apollo data to non-Apollo users requires a separate custom contract."

**What to ask Apollo's reseller team:**

- Parley shows people from Apollo to its own customers, scores them and contacts them on their
  behalf. Is that covered by the reseller agreement, and at what price per search, per enriched
  record and per month?
- Must each Parley customer accept Apollo's ToS, as Firecrawl's customers do?
- May one customer's results be reused for another, or must each recruiter's people stay
  separate (Parley keeps them separate today)?
- How long may we keep records, and what happens to them, and to fit scores and evidence built
  from them, when the agreement ends? The ToS has a perpetual licence for data already in your
  systems; does it carry over?
- Does sending Apollo records to an LLM provider for scoring (Anthropic, Google, on no-training
  terms) count as letting "any third party ... use Apollo data to train"?
- How opt-outs and deletion requests reach us, and in what form.
- Apollo's position on the FCRA for candidate scoring (section 6).
- Which rate limits apply to a reseller key, since the standard ones are per team (section 3).
- Whether we may share bake-off results internally and with counsel, since the ToS needs
  consent to disclose benchmark results to third parties.
- The same supply-chain terms as PDL (`pdl.md` section 2): a lawful-collection warranty with
  indemnity, notice of any suit or injunction that affects the data, and a source category per
  record.

## 3. Plans and prices

Standard plans are for internal use only, so they don't apply to Parley. They're listed because
reseller pricing isn't public and they're the only reference.

| Plan | Price per seat per month | Credits per seat | Notes |
|---|---|---|---|
| Free | $0 | 900 a year | Search needs a work-email account |
| Basic | $49 annual, $65 monthly | 30,000 a year | Third-party figures |
| Professional | $79 annual, $99 monthly | 48,000 a year | Third-party figures |
| Organization | $119, annual only, 3 seats minimum | 72,000 a year | Third-party figures |
| Reseller | Not published | Not published | The one we'd need |

Apollo's pricing FAQ says API access for "advanced or custom integrations" is on Custom plans,
while the plan cards show API access from Free. Extra credit prices aren't published.

**How credits are charged:**

- People API Search: 0 credits. It returns no emails or phones, and at most 50,000 results per
  query (100 a page, 500 pages).
- People enrichment: 1 credit for demographics and email, 8 more if a mobile number comes back.
  No charge when there's no match. Bulk enrichment takes 10 people per request.
- Waterfall email through Apollo's partners: usually 1 to 4 credits, sometimes 20 or more. We
  wouldn't turn it on.

**Rate limits** are per team, not per key, per endpoint, in minute, hour and day windows at once:

| Endpoint group | Free | Paid plans |
|---|---|---|
| People search | 50 a minute, 200 an hour, 600 a day | 200 a minute, 6,000 an hour, 50,000 a day |
| Enrichment | 50 a minute, 200 an hour, 600 a day | 1,000 a minute, no hourly or daily limit |
| Other endpoints | 50 a minute, 200 an hour, 600 a day | 200 a minute; 400 an hour on Basic and Professional, 600 on Organization |

The 600-an-hour figure is the Organization plan's general default, not the search limit. On a
platform account every Parley customer shares one set of counters, so these limits need raising
in the reseller agreement. A 429 carries `retry-after`.

**Rough cost per round.** At the standard plans' included rate (about $0.02 a credit on
Organization), a round that searches 50 people and enriches the 20 above the line costs about 20
credits, roughly $0.40, against about $17.50 on PDL at $0.25 a credit. That gap is why the
reseller price is worth getting, but reseller terms will cost more than internal-use plans and
I have no figure for them.

## 4. The APIs

| API | Endpoint | Used for |
|---|---|---|
| People API Search | `POST /api/v1/mixed_people/api_search` | Finding people for a round, free |
| People enrichment | `POST /api/v1/people/match` | Filling in one person by Apollo id, LinkedIn URL, email, or name and company |
| Bulk people enrichment | `POST /api/v1/people/bulk_match` | Up to 10 people per request |
| Auth health | `GET /api/v1/auth/health` | Checking the key |

**People API Search.** A search hit carries only the Apollo `id`, first name, a masked last name
(`last_name_obfuscated`, such as "Hu***n"), title, company name, `last_refreshed_at` and flags
such as `has_email`. There is no LinkedIn URL, location or work history. A scoped key with this
endpoint is enough; a master key isn't required. The documented filters include
`person_titles[]`, `include_similar_titles`, `person_seniorities[]`, `person_locations[]`,
`person_not_locations[]`, `q_organization_domains_list[]`, `organization_ids[]`,
`not_organization_websites_list[]` and `q_keywords`.

**People enrichment.** Matches on the Apollo id from a search hit, which is the reliable path,
or on LinkedIn URL, email, or name and company. Personal emails and phones are off by default,
and phone results arrive by webhook.

**What `apollo.py` did before it was removed** (commit `663dc48` took Apollo out of the code
with the move to Parley's PDL key; the file is in git history):

- searched with titles, locations (Canada and the United States by default) and keywords, 100 a
  page at most, paging by page number;
- sent `q_organization_name` for target companies and `organization_not_names` for excluded
  ones. Neither is in the current API Search docs, which use domains and organization ids, so
  they may be ignored. The sourcer's own `excluded()` check still drops excluded companies by
  name;
- mapped a hit with the masked last name, so a search-only name reads like "Andrew Hu***n", with no
  LinkedIn URL or location;
- enriched by id, LinkedIn URL, email, or name and company, keeping only a work email;
- checked a key with `/auth/health`;
- ran on the recruiter's own key through `providers_for`, after PDL.

## 5. How platform-level use would work in code

If a reseller agreement is signed, restore `apollo.py` from git history and change it as below:

- **Key in settings.** Add `apollo_api_key` to `app/settings.py`, next to `pdl_api_key`, with a
  production warning when it's empty, the same way PDL now runs on Parley's key.
- **`people_search`.** `app/providers/people.py` now returns one provider, PDL on Parley's key.
  It would return PDL first, then Apollo when its key is set, and a refused platform key stays
  an operator alert, not something the recruiter fixes.
- **Search hits need enrichment before use.** Treat an Apollo hit as a lead, not a person: keep
  its id, title and company, score it on those, and enrich by Apollo id only when it clears the
  line. Never show a masked last name to the recruiter. Before enriching, skip a hit whose first
  name, title and company match someone PDL already returned in the round.
- **Search filters.** Move company include and exclude to `q_organization_domains_list[]` and
  `not_organization_websites_list[]`, resolving names to domains first, and add
  `include_similar_titles`. Check with one live call whether JSON bodies and query parameters
  both work, since the docs show query parameters.
- **Merging.** `people.find` already matches on LinkedIn URL, then email, then provider id, then
  name and company. After enrichment an Apollo person has a LinkedIn URL and often a work email,
  so the same order works. Search hits, with neither, should not be merged on name, because the
  last name is masked.
- **Credit metering.** Tools with the `spend` effect charge the run (`app/agents/credits.py`),
  in units that assume PDL's pricing. Apollo search is free and enrichment is free on no match,
  so record provider credits per provider on the `run.finished` row (for example
  `data.credits_by_provider = {"pdl": 50, "apollo": 20}`), and charge the search's allowance in
  Parley units set from each provider's real price.
- **Rate limits.** Read `retry-after` on 429 and let the Temporal activity retry. Because limits
  are shared across all customers, add a small platform-wide limiter for Apollo calls.
- **Opt-outs.** Apply Apollo's deletion requests the same way as PDL's: set
  `person.do_not_contact` and reduce the record.

## 6. Compliance

- **Recruiting is allowed.** Apollo's ToS names "recruiting" among the uses of its database, and
  allows communicating with people about their "profession, business, or employment".
- **FCRA is excluded.** The ToS, the partner agreement and Firecrawl's schedule all forbid any
  "purpose governed by the Fair Credit Reporting Act". If AI fit scores were held to be consumer
  reports (the pending Eightfold suit), scoring with Apollo data would fall outside the licence.
  PDL's terms through resellers carry the same exclusion, so this is one question for counsel
  covering both.
- **Data broker.** Apollo is on California's registry as Zenleads, Inc. (ID 1088), so it's bound
  by the Delete Act like PDL (`pdl.md` section 7).
- **Contributor data.** Apollo builds part of its database from customers' email and calendar
  data, and the ToS lets it use what customers send to enrich its database. Parley's lookups
  (emails, LinkedIn URLs) would feed it too. Candidates may find that harder to accept than
  PDL's sourcing, and the CNIL has criticised vague source answers to access requests.
- **History.** In March 2025 LinkedIn removed Apollo's company page, reportedly over its
  LinkedIn Chrome extension; third-party sources say it was restored by July 2026, with no
  explanation from either side. Apollo's 2018 breach exposed more than 200 million contact
  records. A 2023 Illinois class action (*Hartz v. Zenleads*) alleges misuse of people's
  identities to sell subscriptions; I found no outcome.
- **LinkedIn automations.** The ToS bars using the API "with LinkedIn automations". Parley
  doesn't automate LinkedIn, so this holds as long as that stays true.

## 7. How competitors use Apollo

I checked 20 recruiting products and 11 enrichment and outreach tools (7 December 2026). No
recruiting product names Apollo as a data source on its own account. Where they connect at all,
it's on the recruiter's own Apollo account. The embedded arrangements I found are all outside
recruiting and all negotiated. Notes and quotes are in
`research/people-data/apollo-competitor-use.md`.

| Product | How it uses Apollo | Evidence |
|---|---|---|
| Recruitly | Marketplace app on the recruiter's Apollo account | Listed in Apollo's marketplace; "You need an active Apollo.io subscription" |
| iSmartRecruit | Connects the recruiter's Apollo account | "you'll need to connect your Apollo account" |
| Paraform | Partnership; recruiters buy their own Apollo | "25% off Apollo.io's annual plans" |
| Greenhouse | Apollo's own connector pushes candidates into Apollo sequences | Apollo help article; needs a Harvest key and certain Apollo plans |
| Ashby, Lever, Gem, hireEZ, Recruit CRM, Crelate, Manatal | Zapier, Relay or Pipedream recipes only | Automation directory listings |
| Juicebox (with Fetcher), Pin, Wrangle, Metaview, SeekOut, Findem, Loxo, Weekday, Kula, Bullhorn | None found | Not in integration lists or subprocessors; Metaview's contact data comes from FullEnrich |
| Clay | Bring your own Apollo key | All 14 actions "Bring Your Own Account Required" |
| Zapier, HubSpot, Salesforce | Sync on the user's Apollo account | Apollo marketplace pages ("Built by Apollo" for Salesforce) |
| Persana, Lemlist, Instantly, Smartlead | Push contacts into Apollo sequences or pull Apollo lists into campaigns | Integration pages |
| BetterContact | None | Not on its provider list (20 September 2026) |
| FullEnrich | Possibly a step in its own waterfall | Snippets of its own pages say so; not on any page I could read |
| Wiza, ContactOut | The reverse: providers inside Apollo's waterfall | Apollo's Wiza listing |
| Salesforce Hunter | Embedded: Apollo data "without a separate Apollo subscription" | Apollo announcement, 15 September 2026 |
| Popl (event leads) | Embedded: "a key data source for Popl's enrichment engine" | Popl announcement, 13 October 2026 |
| Firecrawl | Reseller, Apollo ToS passed to each customer | Section 2 |

For Parley this means two things. First, the recruiting products closest to us either leave
Apollo out or make the recruiter bring an Apollo account, which is option (b) below. None of them
has shown that a recruiting product can get the reseller terms. Second, the reseller route is
real: Firecrawl and Salesforce give customers Apollo data without an Apollo account, Popl runs
Apollo as a step in its own enrichment waterfall, and Apollo's November 2026 guide says such use needs a "Custom contract" and to
"Contact Apollo before building". Clay keeps Apollo bring-your-own and BetterContact leaves it out,
which may mean Apollo's reseller terms don't suit high-volume resale, but I have no source for
the reason. None of this changes the recommendation. It does make two questions for the call
sharper: whether Apollo signs reseller deals with recruiting products at all, and what a
Popl-style waterfall step would cost.

## 8. Recommendation and order of work

The four options:

| Option | Works? | Why |
|---|---|---|
| (a) Reseller agreement, platform key | Yes, if signed | The documented route for Parley's case; price and terms unknown |
| (b) OAuth with the recruiter's Apollo | Yes | Needs every recruiter to have an Apollo account with admin rights |
| (c) Free Apollo search, enrich with PDL | No | Showing Apollo results to customers is distribution under the standard terms, and a hit with a masked last name and no LinkedIn URL can't key a PDL match reliably |
| (d) Don't use Apollo | Yes | PDL stays the only platform source, as `connections.md` says |

I'd go with **(d) for launch**, and make one call to Apollo's reseller team now so that (a) has
a real price and real terms. PDL already covers search and enrichment on one contract, and a
second vendor means a second contract, a second deletion feed and a second FCRA question. If a
bake-off shows PDL short of people in a market we care about, (a) is the only Apollo route that
fits the platform model, and the reseller page suggests it can be signed quickly.

1. Done: commit `663dc48` removed Apollo and the recruiter's provider keys from the code.
2. One call with Apollo's reseller team: the questions in section 2, a price, and whether it
   has signed recruiting products or prices a waterfall step like Popl's (section 7).
3. Run the PDL bake-off on real searches (engineers, Canada). Add Apollo to it only under a trial
   key whose terms allow evaluation.
4. If PDL falls short and the price works, sign the reseller agreement and make the code changes
   in section 5.
5. Counsel on the FCRA, once, for both vendors.

## Log

| Date | Step | Outcome |
|---|---|---|
| | | |

## Sources

- [Apollo Data Reseller Program](https://www.apollo.io/partners/api-reseller)
- [Create an API key](https://docs.apollo.io/docs/create-api-key) (integration types)
- [People API Search](https://docs.apollo.io/reference/people-api-search)
- [People enrichment](https://docs.apollo.io/reference/people-enrichment)
- [API pricing and credits](https://docs.apollo.io/docs/api-pricing)
- [Rate limits](https://docs.apollo.io/reference/rate-limits)
- [OAuth 2.0 (Partners)](https://docs.apollo.io/docs/use-oauth-20-authorization-flow-to-access-apollo-user-information-partners)
- [Feature your integration (Marketplace)](https://docs.apollo.io/docs/add-your-integration-to-apollos-marketplace)
- [Apollo Terms of Service](https://www.apollo.io/terms) (10 August 2026)
- [Apollo API Terms](https://www.apollo.io/terms/api) (13 August 2024)
- [Integration Partner Agreement](https://www.apollo.io/terms/technology-partner-program) (1 December 2025)
- [Apollo privacy policy](https://www.apollo.io/privacy-policy) (10 August 2026)
- [Apollo on reseller contracts](https://www.apollo.io/insights/evaluate-apollos-interfaceintegration-with-salesforce-for-a-reseller-offering-to-customers) (14 September 2026)
- [Apollo company facts](https://apollo.io/llm-info)
- [Apollo pricing](https://www.apollo.io/pricing) and [FullEnrich on Apollo pricing (third party)](https://fullenrich.com/content/apollo-pricing)
- [Firecrawl's Apollo data terms](https://www.firecrawl.dev/terms/third-party-data/apollo/F-1.0.2)
- [Clay's Apollo integration](https://www.clay.com/integrations/data-provider/apollo-io)
- [CPPA data broker registry](https://cppa.ca.gov/data_broker_registry/registry.csv)
- [MarTech on the LinkedIn page removal](https://martech.org/a-pair-of-lead-gen-providers-have-disappeared-from-linkedin/) and [LeadGenius, 2026 update](https://www.leadgenius.com/resources/linkedins-b2b-data-crackdown-what-changed-by-2026)
- [TechCrunch on the 2018 breach](https://techcrunch.com/?p=1723890)
- [ClassAction.org on Hartz v. Zenleads](https://classaction.org/news/apollo.io-profited-from-illinois-residents-personal-data-without-consent-class-action-says)
- [Apollo technology partners](https://apollo.io/partners/technology) (Data Licensing Partners)
- [Apollo on using its API in your own application](https://www.apollo.io/insights/how-can-i-use-the-apollo-api-as-a-data-source-for-my-own-application) (13 November 2026)
- [Apollo and Salesforce Hunter](https://www.apollo.io/newsroom/announcements/apollo-named-flagship-data-partner-for-hunter-salesforces-new-outbound-sales-agent) (15 September 2026)
- [Popl and Apollo](https://popl.co/blogs/all/popl-and-apollo-io-join-forces-to-power-the-data-layer-of-in-person-events) (13 October 2026)
- [Apollo marketplace: Recruitly](https://www.apollo.io/product/integrations/partner/recruitly), [Recruitly's Apollo page](https://recruitly.io/features/apollo-integration) and [setup](https://help.recruitly.io/kb/article/36/install--activate-apollo)
- [iSmartRecruit's Apollo integration](https://help.ismartrecruit.com/integration-with-ismartrecruit/apollo-integration)
- [Paraform's Apollo partner page](https://www.paraform.com/partners/apollo)
- [Integrate Greenhouse with Apollo](https://knowledge.apollo.io/hc/en-us/articles/13396898202765-Integrate-Greenhouse-with-Apollo)
- [Juicebox integrations](https://docs.juicebox.ai/integrations)
- [Apollo marketplace: Salesforce](https://www.apollo.io/product/integrations/partner/salesforce), [Zapier](https://www.apollo.io/product/integrations/partner/zapier) and [Wiza](https://www.apollo.io/product/integrations/partner/wiza)
- [Persana integrations](https://www.persana.ai/integrations)
- [BetterContact's data providers](https://bettercontact.rocks/trusted-data-providers/) (20 September 2026)
- [FullEnrich on Apollo's waterfall](https://fullenrich.com/content/apollo-waterfall-enrichment) (23 September 2026)
- [Clay waterfall enrichment](https://www.clay.com/waterfall-enrichment)
- [Apollo on personal email tools](https://www.apollo.io/insights/best-software-for-discovering-personal-email-addresses) (22 June 2026)
