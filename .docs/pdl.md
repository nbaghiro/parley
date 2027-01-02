# People Data Labs: the platform people source

Notes on running PDL as Parley's base people source, on one platform account, written
2026-12-02. `integrations.md` section 3 explains why PDL is a platform account. This doc covers
the contract to get, the APIs we use, the costs, the limits and how Parley should call them.
Facts come from PDL's docs as of this date unless marked otherwise; confirm prices with PDL
before relying on them. Updated 2026-12-05 with the contract terms and compliance points from
`research/people-data/report.md`.

## 1. What PDL is for in Parley

PDL is the base record for every person Parley finds: their current title and company, work
history, skills, location, LinkedIn URL and, on paid plans, work email. Native data the
recruiter brings (LinkedIn Recruiter exports, uploaded profile PDFs, the Gmail and LinkedIn
threads, their ATS) is layered on top and wins where it covers the same field, and web
evidence adds what people have done in public (`integrations.md` section 3).

Why PDL and not another vendor: no recruiting competitor names its profile vendor, but PDL has
the most public recruiting evidence. It shows hireEZ, SeekOut, Gem, Hunt Club and Phenom on its
HR-tech page, publishes Workable and Hunt Club case studies, and Beamery used it until December
2024. It also has an annual data licence, applies opt-outs immediately in the API, offers a
Subject Request API, and ships monthly releases with a `job_last_changed` field. A logo shows a
relationship, not which product a company licenses or whether it still does.

## 2. The contract

This comes first, because it decides whether the platform model works and what each search
costs.

- **The question for PDL:** Parley shows people from PDL to its own customers inside the
  product, scored and contacted on their behalf. Is that allowed, on which plan, and at what
  price per record?
- **What the terms say (read 2027-01-02).** Self-serve plans are bound by the same Services
  Subscription Agreement as signed deals (SSA, effective 2026-08-06), with the Acceptable Data
  Use Policy (ADUP, 2026-04-02) and the DPA (2026-09-30). There's no app submission or use-case
  approval: sign-up takes a work email and email verification, and Pro is a card purchase in the
  dashboard. Only Enterprise goes through sales. What applies to Parley:
  - SSA 2.2.1(i) lets a customer show PDL data to its own End Users inside its product, but
    2.6.1 forbids reselling or "otherwise providing access" to third parties. The two pull
    against each other, so get PDL's written confirmation that a recruiting SaaS on Pro is fine.
  - 2.6.3: no competing product, and no bulk export or API access to PDL data for our users.
  - 2.6.4: as a solution provider, Parley's customer terms must carry the ADUP and
    no-competing-product clauses, and PDL may review them.
  - 1.3: cached API data is kept no longer than necessary and shown to no more than one End
    User. Parley keeps people per account today; confirm whether "one End User" is one
    recruiter or one customer company.
  - 6.1 and 6.4: cancelling or materially downgrading means deleting all PDL data and signing a
    Data Deletion Agreement.
  - 10.6 and DPA 6.1: read PDL's subject request endpoint (`/v5/person/subjectrequest`) at
    least every 30 days and apply the opt-outs and deletions, and pass on requests Parley gets.
  - 2.8 and 10: a written security program, breach notice within 72 hours, the IPs and domains
    where PDL data is stored, and audits.
  - The ADUP bans any FCRA purpose and using the data "for the purpose of evaluating a consumer
    for employment". Sourcing and outreach look allowed; ranking candidates by fit comes close,
    so this needs counsel and PDL's written view.
  - CAN-SPAM and CASL are Parley's alone (SSA 9.1). No attribution is required, and PDL's marks
    can't be used without consent.
  - The free plan returns emails, phones and addresses as true/false flags, so Parley needs Pro
    or a trial for any search that should find someone to email.
- **Also ask:**
  - whether one customer's results may be reused for another (a shared cache), or each
    recruiter's people must stay separate (Parley keeps them separate today);
  - how long we may keep records, and whether the 90-day retention for unengaged people
    (`data-model.md` section 6) is enough;
  - what must be deleted when the contract ends, and whether fit scores, evidence and
    embeddings built from PDL records count as derived data that goes with them;
  - which fields the plan includes, especially `work_email`, limited to US and Canada records;
  - what we must do with PDL's subject requests (section 7);
  - whether attribution to PDL is required anywhere in the product;
  - whether searches are now free and only enrichment is billed (section 3).
- **Terms to get written in,** because the risk with any people-data vendor is the supply
  chain. LinkedIn's suits against scrapers (hiQ, Proxycurl, ProAPIs) ended in injunctions and
  deletion orders, and Proxycurl had to send its injunction to its customers. PDL doesn't list
  LinkedIn as a source, but its records carry LinkedIn URLs, so it needs the same terms as any
  vendor:
  - a warranty that the data was collected lawfully, with indemnity;
  - notice of any suit or injunction that affects the data, and a transition period;
  - a source category on each record, so Parley can answer access requests specifically. The
    CNIL criticised KASPR for answering with vague "publicly accessible sources";
  - PDL's position on the FCRA, since Parley scores candidates for hiring decisions (section 7).
- **Who to talk to:** PDL sales. Enterprise plans are sold directly, with volumes starting at
  100,000 records a year.

## 3. Plans and prices

| Plan | What it includes | Notes |
|---|---|---|
| Free | 100 Person Search credits a month | Contact fields, including `work_email`, are hidden |
| Pro | Paid credits, full field access | Reported at about $98 to $100 a month minimum, and $0.20 to $0.28 a credit by volume (third-party figures) |
| Enterprise | Custom volume and terms | Needed for product-embedded use, by most accounts |

Key limits per plan: Free 1, Pro 3, Enterprise 5. We need one for production and one for
staging; tests use the fake provider and no key.

**How credits are charged:**

- Person Search: 1 credit per record returned. A page of 50 costs 50 credits.
- Person Enrichment: 1 credit per successful match. No match, no charge.
- Person Identify: charged on every request, match or not. We don't use it.
- A third-party reseller's help page says PDL made searches free in May 2026, charging only
  for enrichment. PDL's own pricing page still says 1 credit per record, so confirm this with
  PDL. If it's true, the cost model in section 6 changes a lot.

**Rough cost per search** at $0.25 a credit: a round that returns 50 people costs about $12.50,
and enriching the 20 above the line costs about $5 more. A search that runs three rounds before
it fills its pipeline costs around $50.

## 4. The APIs we use

| API | Endpoint | Used for |
|---|---|---|
| Person Search | `POST /v5/person/search` | Finding people for a search round |
| Person Enrichment | `GET /v5/person/enrich` | Filling in one person by LinkedIn URL, email, or name and company |
| Autocomplete | `GET /v5/autocomplete` | Checking the key works; normalising titles and skills |

**Person Search.** The request carries either an Elasticsearch query (`query`) or an SQL string
(`sql`); SQL runs through Elasticsearch SQL, with its limits. `size` sets the page; the next
page comes from the `scroll_token` in each response, sent back with the same query. The
response's `total` says how many records match, which is useful for the plan card ("about 1,200
people match"). Several datasets can be searched at once.

**Person Enrichment.** `min_likelihood` sets the match score needed to return a result. PDL
recommends about 6 for accuracy; sparse input such as only a name and a location rarely scores
above 4. `required` names fields a match must have, so we pay only for records that have, for
example, a work email.

**Rate limits** are per key, on a fixed 60-second window, separate for each endpoint.
Enrichment allows 100 a minute on Free and 1,000 on paid plans. Third-party guides give Person
Search a default of 10 requests a minute, and PDL's own search reference says the same. The
errors page documents no `Retry-After` or `x-ratelimit-*` header on a 429. So `search_people`
uses a wait when the answer gives one (`Retry-After`, then `x-ratelimit-reset`) and otherwise
waits until a minute has passed since the first 429, twice at most, before the round records a
failure. The first 429 in a process logs its rate-limit headers, so a live run shows what PDL
really sends.

## 5. What the code does today

`api/app/providers/pdl.py`, ported from Sourcewell:

- builds an Elasticsearch bool query from the brief: titles, locations, current companies,
  keywords matched against skills and summary, excluded companies, limited to Canada and the
  United States;
- pages with `scroll_token`, at most 100 per page. PDL's last page still carries a token, and
  the request after it is a free 404, read as an empty page;
- leaves out, with a `must_not` on `id`, the PDL ids of the people the search already has and
  of those the round has found, so a later round doesn't pay for them again. PDL takes at most
  1,000 elements in an array, so the newest 1,000 go; past that, the oldest can come back, are
  paid for again and are dropped as already in the search;
- enriches by LinkedIn URL, email, or name and company;
- maps every email it gives: the work email (`work_email`), the recommended personal address
  (`recommended_personal_email`) and each of `personal_emails`, once each, and maps no photo.
  Plans that withhold contact fields send `true` in their place, which maps to no address.
  Enriching someone Parley already has adds the addresses it didn't have.

Since 2026-12-05 it runs on Parley's own key (`PDL_API_KEY`, read by `people_search` in
`api/app/providers/people.py`), the `pdl` connection and Apollo are gone (migration `0002`),
and Settings no longer asks for a key. A key PDL refuses is logged as an error, not shown to
the recruiter. Charges follow PDL's billing: one credit per record a search returns, and one per
enrichment that matches.

## 6. How Parley should spend credits

- **Search narrowly.** Build the query from the rubric's must-haves, not just the title, and
  use `total` to warn on the plan card when a query is too broad or too narrow.
- **Small pages.** Request about twice the gap to the pipeline target, not 100 at a time.
- **Never pay twice.** A later round leaves out the people the search has by PDL id (see
  section 5), so it doesn't buy the same first page again. Skip people already in the account
  before enriching.
- **Enrich only above the line.** Score on the search record first; enrich only people who
  clear it, with `min_likelihood` 6 and `required` set to the work email.
- **Meter everything.** Each call records credits in its activity row (`activity.data`), as
  now. Each plan includes a monthly people allowance; when it runs out, sourcing pauses with a
  proposal to raise it, and outreach to people already found carries on.
- **Watch the total.** An operator alert when platform spend for a day passes a threshold.

## 7. Privacy and compliance

- PDL is a registered data broker in California, and takes opt-out and deletion requests from
  people in California, Virginia, Colorado, Connecticut, Utah and the EU.
- PDL offers a **Subject Request API** that lists these requests. Parley should read it on a
  schedule (the DayWorkflow is the natural place) and, for anyone matched in Parley, set
  `person.do_not_contact` and reduce the record, the same way an opt-out is handled now.
- Candidates must be able to opt out of Parley directly as well; the unsubscribe link and the
  never-contact list already do this.
- What PDL requires of customers under GDPR and CCPA wasn't in the public docs I found. Ask
  as part of the contract.
- **California's Delete Act.** Since 1 August 2026, registered data brokers must check the
  state's deletion platform (DROP) at least every 45 days, with penalties of $200 per request
  per day. PDL is on the registry, and so are Juicebox, SeekOut, hireEZ and Findem. Whether
  Parley itself counts as a broker by showing licensed records to its customers is unresolved;
  it's a question for counsel before launch (`plan.md`, Open questions).
- **Buyer's burden.** The CNIL held a buyer of broker data responsible for proving the data was
  collected lawfully (SOLOCAL, 2025). The sourcing warranty in section 2 is how we'd meet that.
- **FCRA.** A pending class action against Eightfold (filed January 2026) argues that AI
  candidate scores are consumer reports. Parley scores candidates too, so ask counsel, and ask
  PDL for its position.
- Searching only Canada and the United States, as the code does now, keeps EU records and
  most GDPR exposure out of scope.

## 8. Order of work

Getting everything working comes first; these are the steps to meet PDL's terms before paying
customers use it.

1. Ask PDL in writing: does Pro cover a multi-tenant recruiting SaaS or do they want an Order
   Form; is "one End User" a recruiter or a customer company; is AI-assisted sourcing
   "evaluating a consumer for employment"; plus the questions above.
2. Counsel on the ADUP's employment clause, the FCRA, California broker status and the Delete
   Act, before launch.
3. Read the subject request endpoint from the DayWorkflow at least every 30 days: match people
   in Parley, set `person.do_not_contact`, reduce the record, and log each request applied.
4. Pass opt-outs and deletion requests Parley receives on to PDL, and publish an opt-out page.
5. Add the ADUP and no-competing-product clauses to Parley's Terms, and make sure no screen or
   export hands PDL data out in bulk.
6. Write down the security program: where PDL data is stored (the IPs and domains for PDL),
   breach notice within 72 hours, and who answers an audit.
7. A deletion runbook for ending or downgrading the PDL plan, including the Data Deletion
   Agreement.
8. Choose the plan, and set the people allowance per Parley plan from the price.
9. Move to the platform key and remove the `pdl` connection and Apollo. Done 2026-12-05.
10. Build the credit rules in section 6, with PDL's `work_email` as the first step of the
    contact waterfall (`integrations.md` section 3).
11. Leave out people already elsewhere in the account, not only in the search, before searching
    and enriching, and cache PDL's responses for a short time (the backend research suggested
    24 hours) once PDL says whether results may be reused (section 2).

## Log

| Date | Step | Outcome |
|---|---|---|
| 2027-01-02 | Read the SSA, ADUP and DPA; started a 30-day trial with 500 search credits | No approval step; Pro or a trial needed for contact fields; steps 1 to 7 added |

## Sources

The competitor, legal and registry sources are cited in `research/people-data/report.md`.

- [PDL HR tech customers](https://peopledatalabs.com/industries/hr-tech)
- [CPPA data broker registry](https://cppa.ca.gov/data_broker_registry/registry.csv) and
  [DROP for data brokers](https://privacy.ca.gov/drop-for-data-brokers/)
- [Pricing details](https://docs.peopledatalabs.com/docs/pricing-detail)
- [Plan tiers](https://docs.peopledatalabs.com/docs/plan-tiers)
- [Usage limits](https://docs.peopledatalabs.com/docs/usage-limits)
- [Person Search input parameters](https://docs.peopledatalabs.com/docs/input-parameters-person-search-api)
- [Person Search reference](https://docs.peopledatalabs.com/docs/reference-person-search-api)
- [Person Enrichment reference](https://docs.peopledatalabs.com/docs/reference-person-enrichment-api)
- [Enrichment API](https://docs.peopledatalabs.com/docs/enrichment-api)
- [Free plan bundle](https://support.peopledatalabs.com/hc/en-us/articles/30910938133147-Free-Plan-Person-Starter-Bundle)
- [Data sources and compliance](https://docs.peopledatalabs.com/docs/data-sources)
- [Subject Request API](https://docs.peopledatalabs.com/docs/subject-request-api)
- [California data broker registration](https://oag.ca.gov/data-broker/registration/190662)
- [Firecrawl's PDL data terms](https://www.firecrawl.dev/terms/third-party-data/people-data-labs/I-1.1.0)
- [ZoomInfo on PDL pricing (third party)](https://pipeline.zoominfo.com/sales/people-data-labs-pricing)
- [Reseller note on free searches (third party)](https://help-accessautomateoutreach.theaccessgroup.com/en/articles/15348149-pdl-credits-and-enrichment-how-billing-works)
- [Services Subscription Agreement, effective 2026-08-06](https://privacy.peopledatalabs.com/policies?name=services-subscription-agreement)
- [Acceptable Data Use Policy, effective 2026-04-02](https://privacy.peopledatalabs.com/policies?name=acceptable-data-use-policy)
- [Create an account](https://docs.peopledatalabs.com/support/account/create-an-account.md)
- [Compare plans](https://docs.peopledatalabs.com/support/billing/compare-plans.md)
- [Data Processing Agreement, effective 2026-09-30](https://privacy.peopledatalabs.com/policies?name=data-processing-agreement)
