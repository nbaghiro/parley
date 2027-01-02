# Apollo.io on one platform account (research notes, 6 December 2026)

Scope: whether Parley could use Apollo on its own key and contract, so recruiters never need an
Apollo account. Official integrations only, no scraping. These notes feed `.docs/integrations.md` section 7.

Labels: **[Confirmed]** is a primary source (Apollo's docs, terms or pages, a court or regulator,
a government registry). **[Vendor claim]** is Apollo's marketing. **[Third party]** is a review
site, competitor or blog. **[Inference]** is my reading, not a source. Apollo's docs carry an
`updatedAt` stamp in their markdown front matter; I give it where I read it.

About 30 fetches and searches. The Apollo knowledge base (knowledge.apollo.io) returned 403 to
the fetch tool, and apollo.io/pricing didn't render its plan grid.

---

## 1. Data reseller, licensing and embedded data

### Takeaway

Apollo has a documented **Data Reseller Program** for exactly Parley's case: embedding Apollo
data in your product. Apollo's API key screen has a "Reseller" integration type described as
providing Apollo data "to end users without requiring each end user to connect their own Apollo
account". Pricing, minimums and the reseller agreement's terms are not public. The one reseller
contract I could read (Firecrawl's Apollo schedule) passes Apollo's own Terms of Service through
to each end customer, who accepts them directly and may use the data only inside their own
organisation. Clay is not a reseller: its Apollo actions need the user's own account.

### Findings

- [Confirmed] The reseller page is titled "Apollo Data Reseller Program" and invites companies to
  "Embed industry-leading B2B data into your product". Endpoints offered: people enrichment,
  organization enrichment, organization and people search, job postings and news article search.
  Steps: talk to the partnership team, get a trial key, "Sign the API Reseller agreement" (the
  page says most partners finish within a week), launch. No prices, minimums, caching or
  retention terms, and no named partners. Undated. [Apollo Data Reseller Program](https://www.apollo.io/partners/api-reseller)
- [Confirmed] When creating an API key, the integration type can be **Private** ("Custom-built
  and used by one Apollo customer"), **Public** ("Available to any Apollo customer to connect and
  use") or **Reseller** ("Provides Apollo data to end users without requiring each end user to
  connect their own Apollo account"). Docs `updatedAt` 2026-11-06. [Create an API key](https://docs.apollo.io/docs/create-api-key)
- [Vendor claim] An Apollo insights article dated 14 September 2026: "Any integration that exposes
  or resells Apollo data to non-Apollo users requires a separate custom contract. Do not assume
  standard partner terms cover this." [Apollo insights](https://www.apollo.io/insights/evaluate-apollos-interfaceintegration-with-salesforce-for-a-reseller-offering-to-customers)
- [Third party] An Apollo job posting describes a role onboarding API reseller partnerships (from
  a search summary, not opened). [Greenhouse posting](https://job-boards.greenhouse.io/apolloio/jobs/5534863004)
- [Confirmed] **Firecrawl is an Apollo data reseller.** Its "Schedule F: Business Contact and
  Company Data (Apollo.io)", version F-1.0.2, effective 2026-10-07:
  - "Apollo requires everyone who receives Apollo Data through Firecrawl to accept the Apollo
    Terms of Service ... Those terms are a contract between you and Apollo: Apollo may enforce
    them against you directly";
  - Approved Use: "Your own internal business purposes, including sales, marketing, and
    recruiting outreach to your own prospects and customers. For those purposes you may display,
    use, copy, cache, store, and make derivative works of Apollo Data, and combine it with your
    own records";
  - Restrictions: no making Apollo Data available "to anyone outside your organization, including
    through a product feature, a dataset, an API, an export, or the output of an Automated Agent";
    no training models; no competing with Apollo; no "purpose governed by the Fair Credit
    Reporting Act";
  - the customer is "an independent controller of Apollo Data" and must delete a person's data
    when an opt-out or deletion request is passed on;
  - at end of access the customer "may keep and continue to use Apollo Data already delivered".
  [Firecrawl Apollo schedule](https://www.firecrawl.dev/terms/third-party-data/apollo/F-1.0.2).
  An earlier Firecrawl post (1 Oct 2026) names Apollo among its people-data providers. [Firecrawl blog](https://www.firecrawl.dev/blog/alexandria-people-enrichment)
- [Confirmed] Clay's Apollo actions are labelled "Bring Your Own Account Required", and Clay staff
  say Apollo enrichment uses the user's Apollo credits, not Clay's. [Clay integration page](https://www.clay.com/integrations/data-provider/apollo-io); [Clay community](https://community.clay.com/x/support/lzoohplucq2i/apolloio-enrichment-using-clay-credits-faq)
- Zapier and Persana: nothing found showing either resells Apollo data. Zapier's Apollo app is a
  connector on the user's account. [Zapier](https://zapier.com/apps/apollo/integrations/people-data-labs)
- No recruiting product was found that names Apollo as an embedded data source.

### Inference

- Firecrawl's schedule is probably the shape of Apollo's reseller terms in general: the reseller
  passes the data through, but the end customer is bound by Apollo's ToS and the data stays in
  the customer's organisation. For Parley that maps well, since each recruiting firm uses the
  data for its own recruiting. It would mean every Parley customer accepts Apollo's ToS at
  sign-up, including the FCRA exclusion. This is a reading of one reseller's contract, not of
  Apollo's agreement.

## 2. OAuth partner and marketplace

### Takeaway

The OAuth route is for **mutual customers**: each recruiter would need their own Apollo account,
with admin-level permission to authorise. It does not solve the platform-account problem.

### Findings

- [Confirmed] "By using this flow, your app's users can enter their Apollo account credentials and
  grant you permission to retrieve data via Apollo's APIs." The authorising user needs the "Can
  authorize third-party apps/integrations via OAuth" permission, or the Admin or Billing and Seat
  Manager profile. Only endpoints in the public API docs are supported. Docs `updatedAt`
  2026-08-21. [OAuth 2.0 (Partners)](https://docs.apollo.io/docs/use-oauth-20-authorization-flow-to-access-apollo-user-information-partners)
- [Confirmed] The People API Search page: "Apollo partners building integrations on behalf of
  mutual users authenticate with the OAuth 2.0 authorization flow"; OAuth scope
  `mixed_people_api_search`. Docs `updatedAt` 2026-12-01. [People API Search](https://docs.apollo.io/reference/people-api-search)
- [Confirmed] Integration Partner Agreement, last updated 1 December 2025. "Customer" means "a
  customer that has contracted for services from both Apollo and Partner via separate
  agreements". The partner may not "incorporate any portion of the Platform or Contributor
  Database into Customer's own products or services", may not "access the APIs via a third
  party's API credentials or integrate the Apollo APIs with Customer's own product or service",
  and "will exclusively use OAuth 2.0". It also bars FCRA purposes. [Integration Partner Agreement](https://www.apollo.io/terms/technology-partner-program)
- [Confirmed] Marketplace listing requires OAuth as "the sole authorization method" and "at least 3
  unique Apollo teams connected". Referral programme pays 15% (monthly) or 20% (annual) for 12
  months. Docs `updatedAt` 2026-06-08. [Feature your integration](https://docs.apollo.io/docs/add-your-integration-to-apollos-marketplace)

## 3. The data

### Findings

- [Vendor claim] "more than 240 million contacts and 30 million companies", "98 % email accuracy",
  over 600,000 companies using it, more than 100,000 paying customers. $150M ARR in May 2025; Matt
  Curl became CEO in February 2026, Tim Zheng is Chairman. Undated page, read 6 Dec 2026. [Apollo LLM info](https://apollo.io/llm-info).
  The People API Search sample response shows `total_entries: 232764882`.
- [Confirmed] Sourcing, privacy policy last updated 10 August 2026: "We obtain business contact
  and company information from publicly accessible websites, professional directories, public
  regulatory and government sources, and vetted third-party data providers." Customer data:
  "When Customers submit data through the Service, they acknowledge that Apollo may use it to
  grow, enrich, and verify its Contributor Database, which is made available to other Customers."
  With authorisation it reads email headers and calendar data. Apollo describes itself as "a
  registered business-to-business data broker" whose data is for "sales, marketing, recruiting"
  and related uses. LinkedIn is not named as a source. [Apollo privacy policy](https://www.apollo.io/privacy-policy)
- [Confirmed] ToS (10 Aug 2026): "Apollo may also use Customer Data to grow, enrich, and verify the
  Contributor Database." So Parley's own inputs (emails or LinkedIn URLs sent to enrichment)
  would feed Apollo's database. Firecrawl's schedule says the same. [Apollo ToS](https://www.apollo.io/terms)
- [Third party] LinkedIn removed Apollo's and Seamless.ai's company pages around 6 to 7 March 2025;
  commentators tied it to their LinkedIn-overlay Chrome extensions; LinkedIn gave no public
  reason. Apollo's CEO said "We are actively working with LinkedIn to understand the nature of our
  brand page restriction". A July 2026 LeadGenius piece and an August 2026 Salesmotion piece say the
  page is live again; no restoration date or explanation from either company. [MarTech](https://martech.org/a-pair-of-lead-gen-providers-have-disappeared-from-linkedin/); [LeadGenius](https://www.leadgenius.com/resources/linkedins-b2b-data-crackdown-what-changed-by-2026); [Salesmotion](https://salesmotion.io/blog/linkedin-removed-apollo-brand-page-2025-alternatives).
  Apollo's own LLM-info page links its LinkedIn company page.
- [Confirmed] Apollo's ToS now forbids "using any API with LinkedIn automations". [Apollo ToS](https://www.apollo.io/terms)
- [Confirmed, 2018] TechCrunch, 1 October 2018: Apollo said its database of "more than 200 million
  contact records" across about 10 million companies was stolen; "the majority of exposed
  information came from our publicly gathered prospect database", and "Some client-imported data
  was also accessed". [TechCrunch](https://techcrunch.com/?p=1723890); New Relic's notice of the same incident. [New Relic](https://docs.newrelic.com/docs/security/new-relic-security/security-bulletins/notification-apolloio-security-incident.md)
- [Confirmed] *Hartz et al. v. Zenleads, Inc.*, filed 25 May 2023 (2023CH05114), alleging use of
  Illinois residents' identities to market subscriptions without consent under the Illinois Right
  of Publicity Act. Outcome not found. [ClassAction.org](https://classaction.org/news/apollo.io-profited-from-illinois-residents-personal-data-without-consent-class-action-says)
- [Third party] A Colorado suit under the Prevention of Telemarketing Fraud Act (search summary,
  not opened, undated). [Legal Newsline](https://legalnewsline.com/northern-california-record/plaintiff-alleges-data-broker-violated-telemarketing-fraud-act/article_c74d74fd-19b5-51c8-8ee5-61e22da1c34d.html)
- [Unverified] noyb published a document (created January 2021) that a search summary describes as
  a 2020 complaint to Luxembourg's CNPD over an access request to Apollo. The PDF didn't render
  as text, so I couldn't confirm. [noyb PDF](https://noyb.eu/sites/default/files/2021-01/PR%20-%20%20REDACTED%20APOLLO%20EN.pdf)
- [Confirmed] California registry: ID 1088 "Zenleads, Inc." DBA Apollo.io (CPPA CSV downloaded
  5 Dec 2026, see `incumbent_platforms.md`). [CPPA registry CSV](https://cppa.ca.gov/data_broker_registry/registry.csv).
  [Third party] A search snippet of an Apollo page says it is also registered in Oregon, Texas
  and Vermont; not opened.
- [Third party] Quality: G2 and Capterra reviews call accuracy uneven, with mobile numbers the
  weakest area. Nothing found on coverage of software engineers or of Canada specifically.
  [ZoomInfo on Apollo reviews](https://pipeline.zoominfo.com/sales/apollo-reviews) (a competitor).

### Inference

- Apollo is built and sold for B2B sales. Its people are those whom sales teams prospect, and its
  contributor network is fed by sales teams' inboxes. Coverage of individual-contributor engineers
  may be thinner than of buyers (directors, VPs, ops). Unverified; only a bake-off can say.

## 4. Pricing, credits and rate limits

### Findings

- [Confirmed] People API Search: "Credit usage: `0 credits`"; "This endpoint doesn't return email
  addresses or phone numbers"; "display limit of 50,000 records (100 records per page, up to 500
  pages)"; key access "`api/v1/mixed_people/api_search` or `Master API key`" (so a scoped key with
  that endpoint is enough; the older claim that it needs a master key is out of date); free
  accounts need a work-email registration. The sample response holds only `id`, `first_name`,
  `last_name_obfuscated` (e.g. "Hu***n"), `title`, `last_refreshed_at`, `has_email`,
  `has_city`, `has_state`, `has_country`, `has_direct_phone` and `organization.name` with `has_*`
  flags. No LinkedIn URL, location or employment history. Docs `updatedAt` 2026-12-01. [People API Search](https://docs.apollo.io/reference/people-api-search)
- [Confirmed] The documented search filters include `person_titles[]`, `include_similar_titles`,
  `person_not_titles[]`, `person_seniorities[]`, `person_locations[]`, `person_not_locations[]`,
  `organization_locations[]`, `q_organization_domains_list[]`, `organization_ids[]`,
  `not_organization_websites_list[]`, `q_keywords`, `contact_email_status[]`, `page`,
  `per_page`. `q_organization_name` and `organization_not_names` are not in the list. Same page.
- [Confirmed] API pricing, `updatedAt` 2026-11-17: people enrichment "1-9 credits per person,
  charged only if credit-consuming data is found: 1 credit for demographics/email; +8 credits if
  mobile phone is returned"; no charge when `match_confidence` is `none`. Bulk enrichment takes up
  to 10 people per request. Waterfall email "typically uses 1-4 credits" and can reach 20+.
  [API pricing](https://docs.apollo.io/docs/api-pricing)
- [Confirmed] Enrichment returns no personal emails or phones by default; `reveal_personal_emails`
  and `reveal_phone_number` (with a `webhook_url` or `poll_only`) turn them on. [People enrichment](https://docs.apollo.io/reference/people-enrichment)
- [Confirmed] Rate limits, `updatedAt` 2026-11-18. Limits are "Per team, not per API key or per
  user", per endpoint, in minute, hour and day windows at once.
  - General per-endpoint default: Free 50/min, 200/h, 600/day; Basic and Professional 200/min,
    400/h, 2,000/day; Organization 200/min, **600/h**, 6,000/day.
  - Search endpoints (people search included): Free 50/min, 200/h, 600/day; all paid plans
    200/min, **6,000/h**, 50,000/day.
  - Enrichment: Free 50/min (20 bulk), 200/h, 600/day; paid plans 1,000/min, no hourly or daily
    limit.
  - So "600 an hour" is the Organization plan's general default, and Free's daily cap. It is not
    the people-search limit on a paid plan. 429s carry `retry-after`; there's also a
    platform-wide `PLATFORM_RATE_LIMIT` code that retries after 60 seconds.
  [Rate limits](https://docs.apollo.io/reference/rate-limits)
- [Confirmed] Apollo's pricing FAQ: "For more advanced or custom integrations, API access is
  available on Custom plans." The plan grid did not render. [Apollo pricing](https://www.apollo.io/pricing)
- [Third party] FullEnrich, updated 28 Sept 2026: Free $0 (900 credits a year); Basic $49 a seat a
  month annual or $65 monthly, 30,000 credits a seat a year; Professional $79 or $99, 48,000;
  Organization $119 annual only, 3-seat minimum, 72,000. Extra credit prices are not published.
  Notes the conflict between plan cards (API from Free) and the FAQ (API on Custom).
  [FullEnrich](https://fullenrich.com/content/apollo-pricing); similar figures in [ZoomInfo](https://pipeline.zoominfo.com/sales/apollo-pricing).

### Inference (cost per round)

- On a standard plan's included credits (Organization: $119 x 12 / 72,000, about $0.02 a credit)
  a round that searches 50 people and enriches the 20 above the line costs about 20 credits,
  roughly $0.40, against about $17.50 on PDL at $0.25 a credit. But standard plans are internal
  use only. Reseller pricing is unknown and is the number that matters.
- Limits are per team, so on a platform account every Parley customer shares one set of
  counters: 200 searches a minute and 50,000 a day on a paid plan.

## 5. Recruiting and the FCRA

### Findings

- [Confirmed] Apollo ToS, last updated 10 August 2026. The licence is "solely for your internal
  business purposes" to, among others, "communicate with a person in a manner that relates to such
  person's profession, business, or employment" and analyse the database for "business-to-business
  sales, marketing, recruiting, and business development activities". Recruiting is named as an
  allowed use. [Apollo ToS](https://www.apollo.io/terms)
- [Confirmed] Same ToS: you may not "use the Services for any purpose governed by the Fair Credit
  Reporting Act"; may not "resell, distribute, disclose, sublicense ... or make available any of
  the Contributor Database ... to any third party"; may not "access the Platform on behalf of any
  person or entity other than you"; may not "combine Business Contact Information with other data
  sources in a manner that would circumvent the usage restrictions"; may not use it to train
  models "except ... for your own internal models"; API prohibited uses include "selling,
  sublicensing, or otherwise providing access to any API to any third party", "using any API with
  LinkedIn automations", and use that "allows any third party to use Apollo data to train"
  models. "Disclose the results of any Platform or program benchmark tests to any third parties"
  needs Apollo's consent. A "Perpetual License" lets you keep Business Contact Information
  already incorporated into your own systems, for internal purposes, after the term. Customers'
  B2C use is prohibited (privacy policy).
- [Confirmed] API Terms, last updated 13 August 2024, still live: licence "solely for your
  internal business purposes (unless otherwise agreed in an Apollo Agreement)"; no integrating
  "the APIs with your product or services, unless Apollo has authorized or approved such access or
  integration"; no sublicensing or use "by a third party". No caching, retention, deletion,
  attribution or FCRA clauses. [Apollo API Terms](https://www.apollo.io/terms/api)

### Inference

- Sourcing and outreach are allowed. Scoring candidates is where the FCRA clause bites: if AI fit
  scores were held to be consumer reports (the Eightfold suit), Parley's use would be "a purpose
  governed by the FCRA" and outside Apollo's licence. PDL's reseller schedule has the same
  exclusion, so this is a question for counsel whichever vendor Parley uses.

## 6. Options

| Option | Allowed? | Recruiter needs Apollo? | Notes |
|---|---|---|---|
| (a) Data Reseller agreement, platform key | Yes, if signed | No | Documented programme and key type; price, retention and pass-through terms unknown |
| (b) OAuth partner | Yes | Yes, with admin permission | Brings back the per-recruiter setup; useful later for customers who already pay for Apollo |
| (c) Free search, enrich elsewhere | No, on standard terms | No | Showing Apollo results to customers is distribution; and the search hit (first name, masked last name, title, company) is too thin to key a PDL match reliably |
| (d) Don't use | n/a | n/a | Matches `integrations.md`; PDL stays the only platform source |

Recommendation: (d) for launch, with one call to Apollo's reseller team so that (a) has a real
price and terms if a bake-off later shows PDL gaps. Details in `.docs/integrations.md` section 7.

## Gaps

- Reseller agreement text, pricing, minimums, retention and deletion rules: not public.
- Any named Apollo reseller besides Firecrawl, and any recruiting product using Apollo data.
- Coverage of engineers and of Canada.
- Whether `/mixed_people/api_search` honours `q_organization_name` and `organization_not_names`
  (the adapter sends them; the docs don't list them).
- The noyb/CNPD complaint and the outcomes of the Illinois and Colorado suits.
