# AI search and web-data tools as a source of people data (Exa and peers)

Research date: 2026-12-05. "Confirmed" items quote the company's own docs, terms or files fetched on that date. Inferences are marked as such. Cited Findings use the form "fact. [Source](URL)".

## 1. Exa: what does the people index contain, and where does it come from?

### Takeaway
Exa says plainly that it runs its own crawler and that people search covers "1B+ public profiles ... across the whole web, not just LinkedIn". It never says how LinkedIn profiles get into the index. Its crawler obeys robots.txt, and LinkedIn's robots.txt (fetched 2026-12-05) blocks every crawler not on its whitelist, and ExaSearchBot isn't on it. So either Exa has LinkedIn profile data from somewhere other than its own crawl, or its LinkedIn coverage comes from mirrors and third-party pages. Its privacy policy names "data partners and data enrichment companies" as an input but names none of them.

### Cited Findings
- Changelog, Dec 19 2025, "Introducing Exa People Search": "People search now spans 1B+ public profiles via a hybrid retrieval system. The `linkedin` category is replaced by the new `people` category." It also says: "Broader coverage: profiles across the whole web, not just LinkedIn." The use cases it lists are "sales, recruiting, and market research." [Exa changelog](https://exa.ai/docs/changelog.md)
- The people-search benchmark post (byline Dec 2025) says Exa "indexed 1B+ people" using hybrid retrieval (fine-tuned embeddings plus Exa search), with an ingestion pipeline handling "50M+ updates per week". The post doesn't mention LinkedIn. [Exa blog: people search benchmark](https://exa.ai/blog/people-search-benchmark)
- The current API spec allows category values `company`, `publication`, `news`, `personal site`, `financial report` and `people`. The description reads: "`people` and `company` return higher-quality people profiles and company pages ... `people` also does not support `excludeDomains`." The old `linkedin profile` category is no longer in the enum (other strings are "accepted and used as category hints"). [Exa API spec](https://exa.ai/docs/exa-spec.yaml); [Exa Search reference](https://exa.ai/docs/reference/search)
- The Companies & People docs tell users to "Ask for the source type when it matters, such as company homepages, professional profiles, job postings, or personal websites", and say Exa "can return company pages, professional profiles, hiring pages, and public references in the same result set." [Exa docs: Companies & People](https://exa.ai/docs/search/data/companies-people.md)
- The FAQ describes the crawler: "Exa operates `ExaSearchBot` to discover and refresh pages on the public web ... It respects the Robots Exclusion Protocol, limits request rates per site, and does not attempt to bypass logins, paywalls, or CAPTCHAs." It also says: "As of October 2026, Exa's index tracks over 2 trillion URLs and serves 100 billion pages." [Exa FAQs](https://exa.ai/docs/admin/faqs.md)
- LinkedIn's robots.txt (fetched 2026-12-05) opens with: "The use of robots or other automated means to access LinkedIn without the express permission of LinkedIn is strictly prohibited ... If you would like to apply for permission to crawl LinkedIn, please email whitelist-crawl@linkedin.com." It ends with `User-agent: *` / `Disallow: /`. Named search bots such as Googlebot, Bingbot, Applebot, DuckDuckBot, OAI-SearchBot and Claude-SearchBot get path-level rules. ExaSearchBot isn't named, so it falls under `Disallow: /`. PerplexityBot, CCBot, GPTBot, ClaudeBot and Diffbot are explicitly `Disallow: /`. [LinkedIn robots.txt](https://www.linkedin.com/robots.txt)
- Exa's privacy policy (last updated June 29 2026) lists "Information we receive from data partners and data enrichment companies, including which we use to power our Services". It also lists "Information from publicly accessible sources, including names, job titles, company affiliations and other information that is publicly available online (e.g., from articles, journals, websites, online directories) or from other public sources", which Exa uses for "training and fine-tuning models". [Exa privacy policy](https://exa.ai/privacy-policy)
- A search-engine snippet of Exa's coding-agent reference page said profiles are "aggregated from LinkedIn, company pages, and other sources". The live page I fetched on 2026-12-05 doesn't contain that sentence, so it may come from an older version. Treat it as unverified. [Exa docs: people for coding agents](https://exa.ai/docs/reference/verticals/people-for-coding-agents.md)
- The Websets quickstart example asks for an enrichment described as "LinkedIn profile of VP of Engineering or related role". Websets item schemas carry `linkedinUrl` fields for companies and institutions. [Exa Websets quickstart](https://exa.ai/docs/websets/quickstart.md); [Exa API spec](https://exa.ai/docs/exa-spec.yaml)
- HockeyStack's customer story cites access to 1B+ professional profiles with a weekly refresh. [Exa customer: HockeyStack](https://exa.ai/customers/hockeystack)

### Inferences
- Exa doesn't say that it crawls LinkedIn, and doesn't say that it licenses LinkedIn data. Its own statements (robots-respecting crawler, "not just LinkedIn", the old `linkedin` category) together imply that LinkedIn-derived profiles are part of the index but that the plain ExaSearchBot crawl isn't the source. Possible sources: a licensed people dataset (the privacy policy allows for one), LinkedIn mirrors and aggregator pages, search-engine caches, or a crawl under another user agent. None of these is confirmed.
- "1B+ people" is close to the size of LinkedIn's member base and of the big licensed people datasets (PDL, Coresignal, Bright Data). Personal sites, GitHub and similar pages alone would be unlikely to reach that count. This is inference from scale only.
- Exa is solid evidence for the open-web part (personal sites, publications, company team pages, news, GitHub). Those pages fall under its documented crawler.

### Gaps
- No Exa page names a people-data vendor, or says LinkedIn profile pages are licensed or whitelisted. I found no subprocessor list. The Exa trust and security pages weren't reviewed in depth.
- I didn't find a launch post on X that describes sourcing. The changelog links tweets for Agent and Connect, but I didn't open them.
- I couldn't tell whether `people` results return `linkedin.com/in/...` URLs as the result URL. Documentation examples don't show it, and I ran no API call.

## 2. Exa: emails, phones, and terms for embedding results in a SaaS

### Takeaway
Plain Exa search doesn't return contact data. Websets and the Agent API do: emails and phone numbers are separately priced enrichments, and Exa Connect plugs in Fiber.ai, a third-party B2B people database that sells LinkedIn signals and contact reveals. Exa's ToS grants a non-sublicensable API licence and bars reselling or sublicensing "the Services" without consent. The API also has a documented per-end-user ID for platforms, so customer-facing embedding is clearly expected, but the ToS doesn't spell out the display rules.

### Cited Findings
- Websets pricing: "Contact enrichment adds $0.02 per email found or $0.07 per phone number found, on top of compute and search usage." The Agent pricing table lists "Email contact enrichment $0.02 / email" and "Phone contact enrichment $0.07 / phone number". [Websets pricing](https://exa.ai/docs/websets/pricing.md); [Exa pricing](https://exa.ai/docs/admin/pricing.md)
- The Webset enrichment `format` enum includes `email` and `phone`. Webset cost objects say that "`emails`, `phoneNumbers` and `total` keep growing after the search has finished, as enrichments find contact details for its items." [Exa API spec](https://exa.ai/docs/exa-spec.yaml)
- Exa Connect (June 24 2026) "gives Exa Agent live access to the world's public and private data. It launched with Similarweb, Fiber.ai, Baselayer, Financial Datasets, Affiliate.com, Particle, Jinko, and Additional Partners." [Exa changelog](https://exa.ai/docs/changelog.md)
- The Fiber.ai connector page describes Fiber as "a B2B data platform with fresh data on 40M+ companies, 850M+ people, and 30M+ jobs ... enrich incomplete records with work emails, personal emails, and phone numbers". Its uses include "Tracking real-time LinkedIn signals: job changes, promotions, new jobs" and "Finding relevant posts across LinkedIn, X, Instagram ...". Pricing is $0.02 per credit, and a contact reveal costs "2 (work email) – 5 (phone)" credits. [Exa docs: Fiber.ai](https://exa.ai/docs/agent/connect/fiber.md)
- Exa Connect: "For self-serve providers, Exa handles provider authentication and usage billing, so you do not need to build a separate integration or establish a separate provider account." [Exa FAQs](https://exa.ai/docs/admin/faqs.md)
- ToS §1.1 grants "a non-exclusive, non-transferable, non-sublicensable, worldwide, revocable right and license to use our APIs for the limited purposes set forth in the documentation". Prohibited uses include "resell, lease or sublicense the Services to any third party without our prior consent" and "access, use or exploit the Services (including Output) to develop any competitive product or service". [Exa Terms of Service (PDF, file dated 2025-03-04)](https://exa.ai/terms)
- ToS §1.2(b): "You represent and warrant that your submission of a User Input ... including to generate Output, will not breach any law or any third party's terms and conditions". ToS §7.1.2: "The Company shall have no responsibility or liability to you for the infringement of the rights of any third party in your use of any Output." [Exa Terms of Service](https://exa.ai/terms)
- ToS §5.4 says personal-data processing follows a DPA "available at [LINK]". The link placeholder is unfilled in the published PDF. [Exa Terms of Service](https://exa.ai/terms)
- The API spec defines an end-user ID: "An opaque ID your platform assigns to the end user this request is made for ... Must not contain personal information such as an email address". [Exa API spec](https://exa.ai/docs/exa-spec.yaml)

### Inferences
- If Parley switched on Websets email or phone enrichment, or Fiber via Connect, it would be getting third-party contact data, at least partly from Fiber, through Exa. That brings back the provenance questions Parley avoided by choosing PDL on a platform account.
- The ToS puts the third-party-terms risk on the customer (§1.2(b), §7.1.2). Exa doesn't indemnify customers for the content of Output.
- The ToS doesn't forbid showing results to your own customers. Exa's whole business is powering apps (the end-user ID field, the HockeyStack story). Still, "resell ... or sublicense the Services" without consent is broad enough that Parley should get written confirmation, or an MSA, before exposing Exa-derived people records directly in its UI.

### Gaps
- The ToS PDF has no visible "Last updated" date, and the PDF metadata says 2025-03-04. A newer MSA may apply to paid plans.
- I didn't find a document naming the provider behind Websets' native email and phone enrichment (as opposed to Connect/Fiber).

## 3. Comparable tools: sources, contact data and embedding terms

### Takeaway
The tools fall into three groups. (a) Open-web search engines with their own crawl that don't say where profile data comes from: Exa, Parallel, Tavily, Perplexity, Sixtyfour. (b) People-data APIs that openly fetch or scrape LinkedIn: Clado ("Scrape LinkedIn Profile"), Crustdata ("realtime" search, which a search summary says runs through Sales Navigator; its docs page doesn't say so), Fiber ("Live fetch LinkedIn profile"). (c) Resellers of licensed databases: Firecrawl reselling PDL under a published PDL schedule. None of them claims an official LinkedIn data licence.

### Cited Findings
**Parallel Web Systems (FindAll, Entity Search, Task)**
- FindAll is a "web-scale entity discovery system that turns natural language queries into structured, enriched databases" and supports people entities, for example "engineering leaders at Series B fintech companies headquartered in Berlin". The docs only say it "generates candidates from web data". [Parallel FindAll quickstart](https://docs.parallel.ai/findall-api/findall-quickstart)
- Entity Search (`/v1beta/findall/entity-search`, `entity_type` people or companies) returns only `name`, `url`, `description`, with "No custom match conditions, enrichments, or citations". [Parallel Entity Search](https://docs.parallel.ai/findall-api/entity-search.md)
- The Entity Search launch post doesn't mention LinkedIn, sources or contact data. [Parallel blog](https://parallel.ai/blog/entity-search-company.md)

**Clado (YC)**
- The API intro describes "finding and enriching LinkedIn profiles", "Contact Discovery: Find email addresses and phone numbers", "Profile Scraping: Extract detailed LinkedIn profile data", and "contact information from multiple data sources". [Clado API intro](https://docs.clado.ai/api-reference/introduction.md)
- The endpoint `GET /api/enrich/scrape?linkedin_url=...` is described as: "Scrape comprehensive profile data directly from LinkedIn ... May take longer than database lookups due to real-time scraping." [Clado: Scrape LinkedIn Profile](https://docs.clado.ai/api-reference/endpoint/scrape-linkedin-profile.md)

**Crustdata (YC F24)**
- The API reference has an endpoint titled "search people in real time via LinkedIn Sales Navigator" and another for "fetch realtime person data from LinkedIn when not available in cache". [Crustdata API ref](https://docs.crustdata.com/api-reference/person-apis/search-people-in-real-time-via-linkedin-sales-navigator); [Crustdata realtime fetch](https://docs.crustdata.com/api-reference/person-apis/fetch-realtime-person-data-from-linkedin-when-not-available-in-cache)
- The current People Search page refers to a "professional network" and returns LinkedIn URLs in `professional_network_identifier`. Emails aren't in search results; they come from Contact Enrich. [Crustdata People Search](https://docs.crustdata.com/person-docs/live-search)

**Fiber AI (YC)**
- Its endpoint `POST /v1/linkedin-live-fetch/profile/single` is titled "Live fetch LinkedIn profile". It "does NOT return emails or phone numbers"; those come from `/contact-details/single`. [Fiber API docs](https://api.fiber.ai/ai-docs/profileLiveEnrich.md)
- Exa resells Fiber through Exa Connect (see section 2). [Exa docs: Fiber.ai](https://exa.ai/docs/agent/connect/fiber.md)

**Firecrawl (PDL reseller)**
- The PDL third-party data schedule (effective 2026-10-20, version I-1.1.0, though the body says I-1.0.0) says "You do not contract with People Data Labs". Use is approved "to discover and enrich records for your own internal business purposes". Prohibited: to "Resell, sublicense, distribute, or otherwise provide PDL Data, or information derived from it, to any third party"; use "in connection with any purpose covered by the Fair Credit Reporting Act"; "to evaluate a consumer for employment, promotion, reassignment, or retention"; and building "a product from PDL Data that resembles or competes with a People Data Labs product". [Firecrawl PDL schedule](https://www.firecrawl.dev/terms/third-party-data/people-data-labs/I-1.1.0)
- Firecrawl's Oct 20 2026 relaunch offers "270M+ company and people records in Alexandria", with work emails, and doesn't name the providers on that page. [Firecrawl changelog](https://www.firecrawl.dev/changelog/people-data-relaunch.md). An Oct 1 2026 post names Apollo, FullEnrich and Data Legion, and says PDL is "coming soon". [Firecrawl blog](https://www.firecrawl.dev/blog/alexandria-people-enrichment)

**Tavily**
- Its LinkedIn tutorial finds profiles with `include_domains=["linkedin.com/in"]` and `search_depth = advanced`. It says nothing about how Tavily obtains those pages or about LinkedIn's terms. [Tavily docs](https://docs.tavily.com/examples/quick-tutorials/linkedin-profile-search.md)

**Perplexity Search API**
- The Search Service terms (last updated Sept 22 2025) describe `/search` as returning results "from an index of public content". They also say: "Customer does not own, and Perplexity shall not grant it ownership of, the Search API's Output." And: "Perplexity may retain, copy, distribute and otherwise use Search Data for its lawful business purposes." [Perplexity API Terms: Search](https://www.perplexity.ai/hub/legal/perplexity-api-terms-of-service-search)
- LinkedIn's robots.txt disallows PerplexityBot entirely. [LinkedIn robots.txt](https://www.linkedin.com/robots.txt)

**Happenstance**
- Network-first: connected sources are "Gmail, Outlook, Google Calendar, Google Contacts, LinkedIn, Twitter, Instagram", plus "when you ask, the public web for professional profiles". [Happenstance about](https://happenstance.ai/about); [Happenstance guide](https://happenstance.ai/guides/ai-people-search). It has an async `/v1/search` API. [Happenstance developer quickstart](https://developer.happenstance.ai/quickstart.md)

**Juicebox (PeopleGPT)**
- It claims "800M+ profiles from 30+ data sources including LinkedIn, GitHub" and says it "works with various partners to compile profile data from a variety of compliant sources". The partners aren't named. [Juicebox](https://juicebox.ai/peoplegpt); [Juicebox help](https://info.juicebox.ai/what-is-juicebox). I found no public API docs.

**Sixtyfour (YC)**
- It says it does "real-time web crawling across 100+ sources" and maintains "their own web index with structured data extraction". [Sixtyfour blog](https://www.sixtyfour.ai/blog/workforce-data-enrichment-solutions). The endpoint is `POST /people-intelligence`. [Sixtyfour docs](https://docs.sixtyfour.ai/api-reference/endpoint/people-intelligence.md)

### Inferences
- Crustdata, Clado and Fiber all describe live or real-time LinkedIn retrieval, and none mentions a LinkedIn licence. That is the same pattern that exposed Proxycurl and ProAPIs. These are unofficial LinkedIn data.
- Parallel and Tavily look like open-web engines that happen to surface LinkedIn URLs. Their people-data provenance isn't documented.
- Embedding terms for each tool weren't reviewed in full. Firecrawl's PDL schedule ("internal business purposes", no distribution to third parties, no employment evaluation) is a poor fit for a recruiting SaaS that shows candidates to customers.

### Gaps
- Valyu and Linkup: I found no people-search product or people-data sourcing statement for either. Search results for "Linkup" mostly hit LinkupAPI, an unrelated LinkedIn-automation vendor.
- I didn't fetch the full ToS for Parallel, Clado, Crustdata, Fiber, Tavily or Sixtyfour, so customer-facing redistribution rights for those tools are unverified.
- Coresignal and Bright Data weren't researched here. Other notes in this folder may cover them.

## 4. Legal and ToS angle: does using a crawler-based index of LinkedIn pages expose the API customer?

### Takeaway
I found no LinkedIn action against Exa, Parallel, Perplexity or another AI search engine over profile data. LinkedIn's 2025 and 2026 suits target operators that used fake accounts or logged-in scraping (Proxycurl, ProAPIs). A customer of a public-web search API is a step removed from that conduct. The risk is mostly contractual and reputational (the vendor gets cut off or sued, or LinkedIn-derived data ends up in your product), not direct liability, but none of the vendors indemnifies for it.

### Cited Findings
- LinkedIn's Jan 2025 action against Proxycurl: [LinkedIn newsroom](https://news.linkedin.com/2025/linkedin-takes-legal-action-to-defend-member-privacy). Nubela shut Proxycurl down to comply with the settlement. Its founder: "there is no winning in fighting this." [Nubela: Goodbye Proxycurl](https://nubela.co/blog/goodbye-proxycurl/). Reported terms include deleting LinkedIn data obtained without authorisation. [Social Media Today](https://www.socialmediatoday.com/news/linkedin-wins-legal-case-data-scrapers-proxycurl/756101/)
- In LinkedIn v. ProAPIs, a consent judgment (reported Sept 16-17 2026) permanently bars scraping and selling LinkedIn data and requires destroying the data. [Bloomberg Law](https://news.bloomberglaw.com/artificial-intelligence/startup-banned-from-using-linkedin-data-in-scraping-lawsuit); [Sigma Law Group summary](https://sigmalawgroup.com/blog/2026-09-18-linkedin-proapis-scraping-consent-judgment/)
- A Dec 18 2025 Bloomberg Law article says the ProAPIs suit "was the second this year" against a bot-using startup. The visible text names no AI search engine. [Bloomberg Law](https://news.bloomberglaw.com/artificial-intelligence/linkedins-war-against-bot-scrapers-ramps-up-as-ai-gets-smarter)
- hiQ v. LinkedIn is the background precedent on public-data scraping. It ended in a 2022 judgment for LinkedIn on breach-of-contract grounds. [Wikipedia: hiQ Labs v. LinkedIn](https://en.wikipedia.org/wiki/HiQ_Labs_v._LinkedIn)
- LinkedIn's robots.txt states that automated access without permission is "strictly prohibited" and that permitted crawling is limited to "approved publicly available search engines" under its Crawling Terms. [LinkedIn robots.txt](https://www.linkedin.com/robots.txt)

### Inferences
- In LinkedIn's suits so far, the defendants were the parties who made accounts or ran the scrapers. Their customers weren't named, as far as I can see. A customer like Parley that never touches linkedin.com has much less direct exposure than a scraper.
- The exposure that remains is indirect. (1) Continuity: if a vendor's LinkedIn-derived layer gets enjoined, results vanish, as happened to Proxycurl customers. (2) Data-destruction orders can reach "data obtained" downstream, depending on the terms. (3) Brand and diligence: enterprise recruiting buyers increasingly ask where candidate data comes from. A product that says "no scraping, official integrations only" can't truthfully claim that while showing LinkedIn-derived profile records from an unlicensed source.
- Exa's documented robots compliance makes it the least risky of the group for open-web evidence. Clado, Crustdata and Fiber advertise live LinkedIn fetching, which is the conduct LinkedIn litigates.

### Gaps
- I didn't find the full LinkedIn Crawling Terms text or a list of whitelisted crawlers beyond robots.txt.
- Which downstream customers, if any, were affected by the ProAPIs data-destruction order isn't public in the sources I found.

## 5. What this means for Parley

### Takeaway
Exa-style search is a good fit for a "web evidence" step: finding a known candidate's personal site, GitHub, talks, papers and press, with citations. It is a poor fit as the profile database or the contact source. Keep PDL (platform account) as the system of record. Use Exa search and contents restricted to non-LinkedIn domains, with Websets contact enrichment and Exa Connect/Fiber switched off.

### Cited Findings
- Exa offers a `personal site` category and supports `includeDomains`/`excludeDomains` and path-level domain filters (for example `linkedin.com/company`). The `people` category doesn't support `excludeDomains`. [Exa API spec](https://exa.ai/docs/exa-spec.yaml); [Exa changelog](https://exa.ai/docs/changelog.md)
- Exa's `publication` category returns "scholarly publications such as research papers, preprints, and journal articles, with metadata like authors, venue, and citations". [Exa API spec](https://exa.ai/docs/exa-spec.yaml)
- Exa returns source URLs and page content for grounding, and Zero Data Retention is available on Growth and Enterprise plans. [Exa FAQs](https://exa.ai/docs/admin/faqs.md)
- Pricing: search from $4 to $7 per 1k requests, contents $1 per 1k pages; the Starter plan includes $10 in monthly credits. [Exa pricing](https://exa.ai/docs/admin/pricing.md)
- The PDL schedule under Firecrawl, and PDL terms generally, prohibit FCRA uses and employment-eligibility evaluation. That boundary applies whether PDL data arrives directly or through a reseller. [Firecrawl PDL schedule](https://www.firecrawl.dev/terms/third-party-data/people-data-labs/I-1.1.0)

### Inferences
- A suggested pattern: PDL provides the identity, work history and LinkedIn URL. Exa then runs targeted queries with `category: "personal site"`, `publication`, `news` and plain searches with `includeDomains` (github.com, scholar, conference sites), plus an exclusion or post-filter on `linkedin.com`. The agent cites the URLs it used. This keeps Parley's "no scraping" claim honest: Exa's crawler respects robots, and LinkedIn-derived pages are filtered out.
- Avoid the `people` category for evidence, because it can't exclude domains and its LinkedIn provenance is undisclosed. Also avoid Websets email/phone enrichment and Exa Connect/Fiber, which would add unvetted third-party contact data and LinkedIn-signal data.
- Exa's ToS needs a check before results are shown to customers: either get written confirmation that displaying Output inside a SaaS isn't "resale/sublicensing", or sign an MSA. The search results are also people data about candidates, so the DPA (the link is missing in the published ToS) and ZDR should be in place before launch.
- Same-name collisions are a quality risk with open-web evidence. Matching should anchor on the PDL record (employer, location, known URLs) and keep a human confirmation step before evidence is attached to a candidate.
- Because Parley is recruiting, open-web evidence used to rank or reject candidates raises the same employment-decision questions as the PDL FCRA clause. That needs separate legal review; it isn't settled here.

### Gaps
- No hands-on API test was run to measure how often Exa surfaces personal sites, GitHub or talks for typical North American engineering candidates, or how often `people` results are LinkedIn URLs.
- Parallel's and Tavily's terms on customer-facing display weren't reviewed, so I couldn't compare them with Exa's as alternatives for the evidence step.
