# People-data vendor landscape for an embedded recruiting product (as of 5 December 2026)

Scope: vendors Parley could license for candidate search and contact data, shown to Parley's own customers (North American recruiters). Constraints: official integrations only, no LinkedIn scraping, no session automation. Parley currently uses People Data Labs (PDL) on a platform account.

Labels used below: **[Confirmed]** = primary source (vendor docs/terms, court/regulator, government page). **[Vendor claim]** = vendor's own marketing. **[Third party]** = aggregator, competitor blog or review site (often a competing vendor, so treat with caution). Dates are given where the source states them; anything older than 2025 is flagged **(pre-2025)**.

Research note: about 40 searches/fetches were run. Several vendor pricing pages did not render for the fetch tool, and most full licence agreements (PDL, ZoomInfo, Lusha, ContactOut, RocketReach, Findymail, Prospeo, Crustdata, Aviato, Coresignal) are not public; they sit in order forms. Where that's the case it is listed under Gaps rather than guessed.

---

## 1. Per-vendor coverage, sourcing, API shape, pricing and licence (embedding/display rights)

### Takeaway
Only a few vendors have a documented path to showing records to *your* customers: PDL (annual data licence and platform accounts, used by named HR-tech platforms such as Workable and Hunt Club), Apollo (only through a separate Data Reseller Program; its standard API terms forbid it), ZoomInfo (partner-app model plus custom negotiation), Coresignal and Bright Data (bulk datasets; both are web-data collectors whose "professional network" data is widely understood to be LinkedIn-derived), and Forager/Crustdata (which advertise to AI recruiting platforms). Email-finder tools (Hunter, Findymail, Prospeo, Lusha, ContactOut, RocketReach) are built for internal seat-based use; Hunter's policy explicitly bars resale without written permission, and none of the others publish an OEM licence. LinkedIn's own APIs give a startup almost nothing for search: Recruiter System Connect is partner-gated ATS/CRM sync, and Sign In with LinkedIn only returns the consenting user's own name, photo and email.

### Cited Findings

#### People Data Labs (incumbent)
- [Confirmed] Credit rule: 1 Person Enrichment credit = 1 match (record successfully returned); bulk requests can consume up to 100 credits per request. [PDL docs: Pricing Details](https://docs.peopledatalabs.com/docs/pricing-detail)
- [Confirmed] Free accounts get 100 monthly Person Enrichment credits. [PDL docs: Subscription Tiers](https://docs.peopledatalabs.com/docs/plan-tiers) (page returned 404 on direct fetch on 5 Dec 2026; figure from search snippet)
- [Third party] Pro plan about $98/month for 350 person credits (~$0.28/credit); Enterprise not published. [ZoomInfo blog, Mar 2026](https://pipeline.zoominfo.com/sales/people-data-labs-pricing); [FullEnrich, 2025](https://fullenrich.com/content/people-data-labs-pricing). Unverified claim that emails/phones need Person Identify calls at ~$0.40 to $0.55 per match (same third-party sources; not confirmed on PDL pages).
- [Confirmed] Data licences are annual; "the customer has the right to use the data in any way as long as it is compliant with our Acceptable Data Use Policy"; full dataset or custom subsets delivered via S3/GCP/Azure/Delta files. The page says nothing about end-user display, resale, caching or deletion at term end. [PDL docs: Data License](https://docs.peopledatalabs.com/docs/data-license) (undated)
- [Confirmed] Sourcing: "proprietary sources" from HR Tech, Real Estate Tech, Identity/Anti-Fraud and Martech suppliers plus public sources (open datasets, public records); LinkedIn is not mentioned. Opt-outs are applied immediately in the API and at the next delivery for data-licence customers. [PDL docs: Data Sources & Compliance](https://docs.peopledatalabs.com/docs/data-sources) (undated)
- [Confirmed] Release cadence: v31.0 published 15 Jul 2025; monthly minor freshness releases (v31.1 to v31.2 Sept 2025); v34.1 in May 2026; `job_last_changed` field tracks job changes. [PDL July 2025 notes](https://docs.peopledatalabs.com/changelog/july-2025-release-notes-v310.md); [Sept 2025 notes](https://docs.peopledatalabs.com/changelog/september-2025-release-notes-v312.md); [May 2026 notes](https://docs.peopledatalabs.com/changelog/may-2026-release-notes-v341.md)
- Profile count conflicts: PDL's getting-started page says "over one billion people"; marketing/directories say ~3 billion profiles; others say 1.5 billion unique. [PDL getting started](https://docs.peopledatalabs.com/docs/getting-started); [ZoomInfo blog](https://pipeline.zoominfo.com/sales/people-data-labs-features)
- [Third party] Downstream resellers of PDL data (Primer) contractually bar their customers from reselling or giving third parties access to PDL data, suggesting PDL's standard terms restrict onward distribution unless negotiated. [Primer third-party terms](https://www.sayprimer.com/third-party-terms); Explorium (a competitor, 23 Apr 2026) says PDL redistribution requires an enterprise tier. [Explorium](https://www.explorium.ai/data-for-gtm/b2b-data-api-resale-rights-licensing-what-product-builders-need-to-know-now-in-2026/)
- PDL appears in the legacy California AG data broker registry (455 Market St, San Francisco). [CA OAG registry](https://oag.ca.gov/data-brokers?page=13)

#### Coresignal
- [Third party/Vendor] Credit plans from a 7-day trial (2,000 credits) to Elite at $5,000/month (10M credits); a full employee or company record costs 20 credits; search and collect credits are billed separately; real-time Employee API on Growth plan and above; bulk datasets from $1,000. [Coresignal pricing](https://coresignal.com/pricing); [Coresignal docs pricing](https://docs.coresignal.com/pricing); [apiserpent, 2026](https://apiserpent.com/blog/coresignal-pricing-explained). Third-party sources disagree on entry price ($49 vs $1,500/month).
- [Vendor claim] 921M+ employee profiles; "multi-source" employee data merged from public web sources; "Professional network data: 1B+ records from the largest professional network", collected since 2016. [Coresignal employee data API](https://coresignal.com/solutions/employee-data-api); [Coresignal professional network data](https://coresignal.com/professional-network-data)
- [Third party] Proxyway (Mar 2026): collects business-related public data and offers opt-out. [Proxyway review](https://proxyway.com/reviews/coresignal-review)
- Recruiting positioning: vendor pages and an unnamed "HR tech" case study. [Coresignal HR tech case study](https://www.coresignal.com/blog/case-study-hr-tech/)

#### Crustdata (YC F24)
- [Confirmed] Credit model: example on pricing page, search 1,000 people at 0.03 credits each + enrich 35 at 2 credits each = 100 credits; premium fields bill extra. [Crustdata pricing](https://crustdata.com/pricing); [Crustdata docs pricing](https://docs.crustdata.com/general/pricing)
- [Third party] Real-time "watchers" cost 150 credits per record; real-time API and enterprise endpoints are sales-led; no public $/credit. [SyncGTM review 2026](https://syncgtm.com/blog/crustdata-review)
- [Vendor claim] People Search API for recruiting agents; "1B+ profiles"; published recruiting-agent guides and a case study on keeping 100k candidate profiles fresh (case-study URL 404'd on fetch). [Crustdata academy](https://crustdata.com/academy/claude-guides/build-internal-recruiting-tools)
- No public statement of sourcing found.

#### Aviato
- [Third party, competitor] REST API with batch and webhooks, Clay integration, 90+ people and 240+ company datapoints, "near-daily" refresh (vendor claim), US-private-company emphasis, usage-based pricing not published, data sources not disclosed. [Explorium on Aviato](https://www.explorium.ai/compare/aviato/); docs at docs.data.aviato.co (not fetched)
- No primary information on recruiting customers or licence terms found.

#### Bright Data (datasets)
- [Confirmed] LinkedIn Profiles dataset "from $250/100K records"; free samples; record count stated as 669M+ (an older landing page says 524M+). [Bright Data LinkedIn profiles dataset](https://brightdata.com/products/datasets/linkedin/profiles); [Bright Data docs, purchase options](https://docs.brightdata.com/datasets/marketplace/purchase-options)
- [Third party] ~$2.50/1,000 records with a 100k minimum; Web Scraper API ~$1.50/1,000 records. [apiserpent](https://apiserpent.com/blog/brightdata-linkedin-pricing-explained)
- Sourcing is explicitly scraping of public LinkedIn pages (the product is a "LinkedIn dataset"). This conflicts directly with Parley's "no LinkedIn scraping" rule.

#### Proxycurl / Nubela
- [Confirmed] LinkedIn's suit (filed early 2025) ended in a settlement with a court-entered permanent injunction requiring Proxycurl to delete LinkedIn data and stop accessing LinkedIn; Proxycurl must send the injunction to its customers. [LinkedIn newsroom, 2025](https://news.linkedin.com/2025/LinkedInWinsLegalBattleToProtectMemberData)
- [Confirmed] Nubela shut Proxycurl down (July 2025) after growing it to ~$10M revenue; founder: "there is no winning in fighting this". [Nubela: Goodbye Proxycurl](https://nubela.co/blog/goodbye-proxycurl/); [Bloomberg Law](https://news.bloomberglaw.com/artificial-intelligence/linkedins-war-against-bot-scrapers-ramps-up-as-ai-gets-smarter)
- Successor products conflict between sources: Nubela points to NinjaPear; Unipile says "Enrich Layer". [Unipile](https://www.unipile.com/proxycurl-alternative/)

#### Apollo
- [Confirmed] API Terms (Last Updated 13 Aug 2024, **pre-2025 but still the live version**): licence is for internal business use; "You may not sublicense, sell, or distribute (including but not limited to sharing) the APIs"; you may not "integrate the APIs with your product or services, unless Apollo has authorized or approved such access or integration"; may not "sell, access or sublicense the API for use by a third party" or use it to "replicate or compete with any Apollo products". No caching/retention clause. [Apollo API Terms](https://www.apollo.io/terms/api)
- [Confirmed] Separate Data Reseller Program pitched at platforms that want to "embed" Apollo data in their product. [Apollo Data Reseller Program](https://www.apollo.io/partners/api-reseller?contact=true)
- Apollo's data partly comes from a "Data Contributor Network" (customers sharing email/calendar data). [Apollo knowledge base](https://knowledge.apollo.io/hc/en-us/articles/20727684184589-How-Data-Sharing-Works-with-the-Apollo-Data-Contributor-Network)

#### ZoomInfo
- [Confirmed] Partner Applications: approved partners build apps distributed to customers at multiple organisations, reviewed before install, Authorization Code (PKCE) flow only, so the end customer authenticates with their own ZoomInfo subscription. Subscription determines API scopes; GTM API default 25 req/s. [ZoomInfo docs](https://docs.zoominfo.com/docs/general-overview); [API overview](https://docs.zoominfo.com/reference/api-overview)
- [Confirmed] Licence terms: services may be provided via API "or as otherwise mutually agreed" (**dated 20 Dec 2021, pre-2025**). [ZoomInfo License T&C](https://www.zoominfo.com/legal/ltc_12_20_2021)
- [Third party] Redistribution requires custom negotiation. [Explorium, Apr 2026](https://www.explorium.ai/data-for-gtm/b2b-data-api-resale-rights-licensing-what-product-builders-need-to-know-now-in-2026/)

#### Lusha
- [Confirmed] API credits come out of the same balance as the app; credits charged according to data revealed. [Lusha docs: how credits are counted](https://docs.lusha.com/user-guide/usage-analytics/how-credits-are-counted); [Lusha API docs](https://docs.lusha.com/user-guide/lushas-api/all-there-is-to-know-about-lushas-api)
- [Third party] 1 credit/email, 5 or 10 credits/phone (sources disagree); Pro from ~$52 to $70/month with API. [ZoomInfo blog](https://pipeline.zoominfo.com/sales/lusha-pricing); [Landbase, Mar 2026](https://www.landbase.com/blog/lusha-pricing)
- No resale/OEM terms found.

#### ContactOut
- [Third party] Email+Phone plan ~$99/month, ~7,200 exports/year (~$0.165/export); no public per-credit API price. [noon.ai](https://www.noon.ai/blog/articles/436-lusha-pricing-2026)
- [Third party] Data-subject notice cites public websites, government records, customers and their users, and third-party providers; relies on legitimate interests. [LeadHaste](https://leadhaste.com/blog/is-contactout-legal)
- ContactOut's core product is a Chrome extension that overlays LinkedIn profiles (same model as KASPR, fined by CNIL; see section 2). No lawsuit or regulator action against ContactOut itself was found.

#### RocketReach
- [Third party] API only on top tiers (e.g., Ultimate ~$1,699/year with API; team Ultimate 10,000 calls/month); public API docs at docs.rocketreach.co. [ZoomInfo blog, Mar 2026](https://pipeline.zoominfo.com/sales/rocketreach-pricing); [Cognism](https://www.cognism.com/blog/rocketreach-pricing)
- No reseller terms found.

#### Hunter
- [Confirmed] Content Policy (v1.0, effective Aug 2026) prohibits "sharing or reselling Hunter data to third parties without prior written authorization from Hunter" and bulk export "for redistribution, resale". [Hunter content policy](https://hunter.io/transparency/content-policy)
- [Confirmed] Any API use, including through a third-party product, must comply with Hunter's terms. [Hunter ToS](https://www.hunter.io/terms-of-service)
- Hunter sources emails from the public web (domain-based finder), not LinkedIn profiles.

#### Findymail
- [Third party] From ~$49/month; API requires an active subscription; one comparison says resale/embedding "Not allowed". [Saleshandy 2026](https://www.saleshandy.com/blog/findymail-pricing/); [LeadMagic](https://leadmagic.io/blog/findymail-pricing)

#### Prospeo
- [Third party] Free (75 credits, API included) then ~$37 to $249 per user/month (sources conflict). [LeadMagic](https://leadmagic.io/blog/prospeo-pricing); [Prospeo help](https://help.prospeo.io/en/article/plans-and-pricing-overview-cdloq9/)

#### Clearbit / HubSpot Breeze Intelligence
- [Confirmed] Clearbit free tools (free platform, Weekly Visitor Report, Connect, TAM Calculator, Slack) discontinued 30 Apr 2025; Breeze Intelligence is the replacement; Logo API shut off Dec 2025 (1 vs 8 Dec, sources disagree). [Clearbit changelog](https://clearbit.com/changelog/2025-02-13); [Clearbit help](https://help.clearbit.com/hc/en-us/articles/31990018203031-Clearbit-Free-Tools-Sunset-April-30th-2025)
- [Third party] Breeze Intelligence is only inside paid HubSpot; no standalone enrichment API for new customers. [ZoomInfo review 2026](https://pipeline.zoominfo.com/sales/clearbit-review). Effectively not licensable for Parley.

#### LinkedIn official APIs
- [Confirmed] Recruiter System Connect (RSC): syncs a customer's candidates between an ATS and LinkedIn Recruiter (In-ATS indicator, one-click export, rediscovered candidates). APIs "restricted to LinkedIn-approved developers"; partners sign an API agreement with data restrictions and pass five certification modules; non-partners apply via a partner request form. [RSC overview](https://learn.microsoft.com/en-au/linkedin/talent/recruiter-system-connect); [RSC FAQ](https://learn.microsoft.com/en-us/linkedin/talent/recruiter-system-connect/rsc-faq); [Partner application](https://business.linkedin.com/hire/ats-partners/partner-application)
- [Confirmed] Talent release notes (updated 4 Dec 2026): Talent APIs versioned (latest 202604); REST.li-to-REST migration and unversioned v2 sunset extended to 31 Jul 2028; Recommended Matches and Unified Search widgets no longer offered to *new* RSC partners from Dec 2025; new "Verifications" data (identity/workplace) added to Apply Connect and Apply with LinkedIn; Apply with LinkedIn not accepting new partners (Sept 2023 note, **pre-2025**); Referrals closed to new integrations (2018, **pre-2025**). [LinkedIn Talent release notes](https://learn.microsoft.com/en-us/linkedin/talent/release-notes)
- [Confirmed] Apply Connect: Easy Apply renamed "LinkedIn Apply"; old Easy Apply integration fully deprecated. Same page.
- [Confirmed] Sign In with LinkedIn (OpenID Connect): scopes `openid profile email`; returns the signed-in member's name, picture and (optionally) email only. Old Sign In deprecated 1 Aug 2023. [Microsoft Learn: Sign In with LinkedIn v2](https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/sign-in-with-linkedin-v2)
- "Talent Hub" documentation was not found in current Microsoft Learn results.

#### GitHub API
- [Confirmed] Acceptable Use Policies section 7: scraping is defined as automated extraction and "does not refer to the collection of information through our API"; but users may not use information from the Service for spam, including "selling personal information, such as to recruiters, headhunters, and job boards"; must comply with GitHub Privacy Statement and secure gathered personal data. Page localisation stamp 11 Mar 2026. [GitHub AUP](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies)

#### Missed vendors worth adding
- [Vendor claim] Forager: 800M+ people, 65M+ companies, API or data feed; claims Clay, Juicebox, SeekOut, HubSpot, Andela among users; active profiles refreshed every 30 days; lookups that find nothing cost 0 credits. [ColdIQ on Forager API](https://coldiq.com/apis/forager-api); [Clay Forager integration](https://www.clay.com/integrations/data-provider/forager)
- Wiza (email finder, top hit rate in the Pin audit, see section 4). [Pin audit](https://www.pin.com/blog/email-finder-vendor-audit/)
- Explorium (sells resale rights on custom plans, by its own account) and Fiber AI (YC, markets to AI recruiting platforms) were seen but not researched. [Explorium](https://www.explorium.ai/data-for-gtm/b2b-data-api-resale-rights-licensing-what-product-builders-need-to-know-now-in-2026/); [Fiber AI YC page](https://ycombinator.com/companies/fiber-ai)

### Inferences
- For "display to our own customers", PDL remains the best-documented option for a startup: it publishes self-serve pricing, has an annual data-licence product, and named recruiting platforms (Workable, Hunt Club) embed it. The display/redistribution right still lives in the order form, so Parley should get it written into its platform contract rather than assume the self-serve ToS covers it.
- Apollo's standard API is not usable for Parley's model; only the Data Reseller Program is. ZoomInfo's partner-app model shifts licensing to the recruiter's own ZoomInfo seat (bring-your-own-licence), which works for enterprise customers but not as Parley's primary source.
- Coresignal, Bright Data, Crustdata, Aviato and Forager all sell "professional network" profiles at a scale (hundreds of millions to 1B+) that, in practice, can only come from LinkedIn-derived public data. None of them states it outright in the sources found. Under Parley's no-scraping rule, the honest reading is that buying these is buying scraped LinkedIn data at one remove. Bright Data is explicit about it.
- Email finders are complements (contact lookup at the moment of outreach), not candidate-search sources; their seat-based terms make bring-your-own-key the safer integration pattern.
- LinkedIn's official APIs give a startup nothing for candidate search. RSC is reachable only as a certified ATS/CRM partner, and new partners no longer get the Recommended Matches/Unified Search widgets. Sign In with LinkedIn can verify a candidate's identity and get their own profile basics with consent, which is useful for a candidate-facing flow and nothing more.

### Gaps
- Full licence agreements for PDL, Coresignal, Crustdata, Aviato, Lusha, ContactOut, RocketReach, Findymail and Prospeo are not public; display/OEM rights, caching windows and post-termination deletion duties need sales confirmation.
- No official per-credit price for Crustdata, Aviato, ContactOut API or ZoomInfo.
- Whether Coresignal/Crustdata/Aviato/Forager data is LinkedIn-scraped is not stated in any primary source found.
- LinkedIn Marketing APIs: not researched in depth; I found nothing suggesting they expose member profile search (they cover ads, company pages and analytics).
- Proxycurl successor product (NinjaPear vs Enrich Layer) unresolved.

---

## 2. Legal risk: lawsuits, GDPR enforcement, CCPA/Delete Act, and implications

### Takeaway
Courts have said scraping public pages is not "unauthorized access" under the CFAA, but LinkedIn keeps winning on contract, fake accounts and injunctions: hiQ (2022), Proxycurl (2025, shut down) and ProAPIs (settled Feb 2026). Meta and X lost against Bright Data (2024) on logged-out scraping. For a downstream licensee the practical risk is not being sued by LinkedIn directly, but losing the supplier overnight and being told to delete the data (Proxycurl's injunction had to be sent to its customers). On top of that, California's Delete Act deletion duty has applied to registered brokers since 1 Aug 2026, and EU regulators fine contact-data tools that harvest LinkedIn.

### Cited Findings
- **hiQ v. LinkedIn (pre-2025):** Nov 2022 summary judgment found hiQ breached LinkedIn's User Agreement through scraping and by using "turkers" to create fake profiles; Dec 2022 consent judgment of $500,000, a permanent injunction, and deletion of all scraped data, code and algorithms. Commentators note no precedential value. [ZwillGen](https://www.zwillgen.com/alternative-data/hiq-v-linkedin-wrapped-up-web-scraping-lessons-learned/); [Morgan Lewis, Dec 2022](https://www.morganlewis.com/blogs/sourcingatmorganlewis/2022/12/linkedin-v-hiq-landmark-data-scraPing-suit-provides-guidance-to-data-scrapers-and-web-operators); [National Law Review](https://natlawreview.com/article/linkedin-s-data-scraping-battle-hiq-labs-ends-proposed-judgment)
- **LinkedIn v. Proxycurl (2025):** settled with a court-entered permanent injunction: delete LinkedIn data, stop accessing LinkedIn, notify customers. Allegations included scraping, fake accounts and trademark misuse. Proxycurl shut down (July 2025). [LinkedIn newsroom](https://news.linkedin.com/2025/LinkedInWinsLegalBattleToProtectMemberData); [Nubela](https://nubela.co/blog/goodbye-proxycurl/); [Social Media Today](https://www.socialmediatoday.com/news/linkedin-wins-legal-case-data-scrapers-proxycurl/756101/)
- **LinkedIn v. ProAPIs (N.D. Cal. 3:25-cv-8393, filed Oct 2025):** alleged millions of fake accounts used to scrape member, company and school data, sold for up to $15,000/month; sought destruction of data, customer notification and damages. Stipulated judgment filed Feb 2026, terms undisclosed. [Law360 docket](https://www.law360.com/cases/68de9ea5043f17a5733e2cb8); [The Record](https://therecord.media/linkedin-sues-data-scraping-company); [Bloomberg Law, 9 Feb 2026](https://news.bloomberglaw.com/artificial-intelligence/linkedin-strikes-deal-to-settle-scraping-battle-with-startup); [LinkedIn newsroom, Oct 2025](https://news.linkedin.com/2025/linkedin-takes-legal-action-to-defend-member-privacy)
- No new LinkedIn-initiated scraping suit in 2026 was found; two 2026 suits run the other way (users suing LinkedIn over anti-scraping browser-extension detection). [Bloomberg Law](https://news.bloomberglaw.com/litigation/linkedin-hit-with-two-suits-over-browser-extension-tracking)
- **Meta v. Bright Data (pre-2025):** Jan 2024 summary judgment for Bright Data (logged-out scraping did not breach Meta's terms); Meta dropped remaining claim and waived appeal, 23 Feb 2024. [TechCrunch](https://techcrunch.com/2024/02/26/meta-drops-lawsuit-against-web-scraping-firm-bright-data-that-sold-millions-of-instagram-records/); [Eric Goldman blog](https://blog.ericgoldman.org/archives/2024/02/facebook-drops-anti-scraping-lawsuit-against-bright-data-guest-blog-post.htm)
- **X Corp v. Bright Data (pre-2025):** dismissed May 2024 by Judge Alsup; contract claims failed and copyright preemption applied to resale of publicly posted data; leave to amend granted. Later procedural status not confirmed. [CNBC](https://www.cnbc.com/2024/05/10/elon-musks-x-loses-lawsuit-against-bright-data-over-data-scraping.html); [MediaPost](https://www.mediapost.com/publications/article/395944/judge-throws-out-xs-claims-against-data-scraper.html)
- **GDPR, KASPR (CNIL, 5 Dec 2024, pre-2025 but directly on point):** €240,000 fine on a Chrome extension that showed contact details for LinkedIn profiles (≈160M contacts). Violations: collecting details users had restricted to 1st/2nd-degree connections (no legal basis), 5-year retention that reset on each update, late English-only notices, and vague "publicly accessible sources" answers to access requests. [CNIL](https://www.cnil.fr/en/node/166441); [EDPB](https://www.edpb.europa.eu/news/data-scraping-french-supervisory-authority-fined-kaspr-eu240-000_hu)
- **Other 2025 EU broker fines:** CNIL fined SOLOCAL €900,000 and CALOGA €80,000 (May 2025) for using broker-supplied prospect data without provable consent, holding the buyer responsible for proving lawfulness; Belgian DPA fined Infobel €40,000 (Nov 2025). [CNIL SOLOCAL](https://cnil.fr/en/node/167184); [CNIL CALOGA](https://www.cnil.fr/en/data-brokers-caloga-fined-eu80000); [Belgian DPA](https://www.dataprotectionauthority.be/belgian-dpa-fines-data-broker)
- noyb filed a GDPR complaint (Sept 2025) against Whitebridge AI arguing social-media-derived data isn't "manifestly public". [The Register](https://www.theregister.com/2025/09/29/whitebridge_ai_reputation_reports_complaint/)
- **California Delete Act / DROP:** registered brokers must access DROP at least every 45 days and process deletion requests, from 1 Aug 2026; penalties $200 per request per day of non-compliance. [CPPA DROP for data brokers](https://privacy.ca.gov/drop-for-data-brokers/); [CPPA processing DROP requests](https://privacy.ca.gov/drop-for-data-brokers/process-drop-requests/); [CPPA regs approved 13 Nov 2025](https://cppa.ca.gov/announcements/2025/20251113.html); [Fenwick](https://www.fenwick.com/insights/publications/dont-drop-ball-upcoming-changes-california-delete-act-five-key-steps-companies)
- First Delete Act enforcement action (against LocateSmarter) announced 13 Aug 2026; more than a dozen prior actions against brokers. [CA Governor, 13 Aug 2026](https://www.gov.ca.gov/2026/08/13/icymi-california-takes-historic-action-against-data-brokers/); [IAPP](https://iapp.org/news/a/navigating-drop-compliance-after-1-aug)
- [Third party] 300,000+ Californians had submitted DROP deletion requests; 600+ registered brokers. [Fenwick](https://www.fenwick.com/insights/publications/dont-drop-ball-upcoming-changes-california-delete-act-five-key-steps-companies); [TrustArc](https://trustarc.com/resource/california-delete-act-drop-platform-data-brokers/)
- CPPA registry page for 2026 showed 0 entries at time of search (registration period likely still open); 459 brokers registered as of June 2025. [CPPA registry](https://cppa.ca.gov/data_broker_registry); [Privacy Rights Clearinghouse](https://www.privacyrights.org/data-brokers)

### Inferences
- A licensee isn't party to the scraping suits, but the remedies reach it: Proxycurl's and ProAPIs' injunctions required data destruction and customer notification. If Parley's supplier is found to have scraped LinkedIn, Parley's cached candidate records could become subject to deletion demands, and its search product could lose its data source with little notice. Parley's contract should require the vendor to warrant its sourcing, indemnify, and give notice of any injunction.
- If Parley stores and resells (shows) licensed personal data about people it has no direct relationship with, it may itself meet California's "data broker" definition and need to register and process DROP deletions every 45 days. This needs counsel; at minimum, Parley should pass vendor opt-outs/deletions through (PDL applies API opt-outs immediately and licence opt-outs at next delivery) and avoid long-lived caches.
- The KASPR decision is the clearest template for regulator expectations on LinkedIn-derived contact data: no resetting retention, name actual sources in access responses, notify data subjects. For a North American product, GDPR exposure arises if EU residents' records are shown, so geofencing to NA records reduces exposure.
- SOLOCAL shows regulators hold the *buyer* responsible for proving the lawfulness of purchased data.

### Gaps
- Exact current CPPA 2026 registry status of PDL, Coresignal, ZoomInfo, Apollo, Lusha, RocketReach, ContactOut not verified (page showed zero 2026 entries). Vermont registry not checked.
- Whether a recruiting SaaS that displays vendor records counts as a "data broker" under California law: no authoritative source found.
- X v. Bright Data post-May-2024 status unconfirmed.

---

## 3. Which recruiting companies publicly use each vendor

### Takeaway
PDL has the most public recruiting proof (Workable and Hunt Club case studies; Gem, SeekOut, hireEZ, Phenom logos). Forager claims Juicebox and SeekOut. Crustdata publishes recruiting case studies and agent guides. Juicebox says it combines 30+ licensed sources without naming them. ZoomInfo's notable partners are sales tools (Outreach, Salesloft), not recruiting.

### Cited Findings
- [Confirmed] PDL HR-tech page shows ServiceNow, HireEZ, SeekOut, Hunt Club, Gem and Phenom logos. [PDL HR tech](https://peopledatalabs.com/industries/hr-tech); [PDL use cases](https://peopledatalabs.com/use-cases/hr-tech)
- [Confirmed] Workable uses PDL Person Enrichment, Person Search and Data License. [PDL Workable case study](https://peopledatalabs.com/pdf/How%20Workable%20powers%20critical%20functionality%20with%20People%20Data%20Labs.pdf)
- [Confirmed] Hunt Club uses PDL Enrichment API; CTO said PDL's data was "the best of the bunch"; PDL only charges for matches above the customer's confidence threshold. [PDL Hunt Club case study](https://peopledatalabs.com/pdf/PDL_case_study_Hunt_Club.pdf)
- [Vendor claim] Forager lists Clay, Juicebox, Nooks, HubSpot, Andela, SeekOut, Amplemarket. [ColdIQ](https://coldiq.com/apis/forager-api)
- [Vendor claim] Juicebox/PeopleGPT searches 800M+ profiles from 30+ sources (LinkedIn, GitHub, Google Scholar, personal sites) via "trusted partners". [Juicebox](https://juicebox.ai/peoplegpt); [Sacra](https://sacra.com/research/juicebox)
- [Vendor claim] Crustdata: case study of an unnamed "AI recruiting platform" keeping 100k candidate profiles fresh; CrustRecruiter product. [Product Hunt](https://www.producthunt.com/posts/crustrecruiter)
- [Confirmed] ZoomInfo API partners include Outreach and Salesloft. [destinationCRM](https://www.destinationcrm.com/Articles/ReadArticle.aspx?ArticleID=170672)
- Pin (recruiting platform) pays for Wiza, ContactOut, Forager and RocketReach in its pipeline. [Pin audit](https://www.pin.com/blog/email-finder-vendor-audit/)

### Inferences
- Logos alone don't show what is licensed (search vs enrichment vs bulk). Recruiting platforms commonly run several vendors in a waterfall (Pin: 62.5% of found emails came from only one provider).

### Gaps
- No primary recruiting customer evidence for Coresignal (case study unnamed), Aviato, Lusha, Hunter, Findymail or Prospeo.

---

## 4. Independent quality benchmarks (email accuracy, freshness)

### Takeaway
There is no neutral, side-by-side benchmark covering PDL, Hunter, Findymail, Prospeo and ContactOut. Every 2025 to 2026 test found is run by a vendor, and most score "valid" with verifiers rather than real sends. The most useful for a recruiting product is Pin's audit (1.3M recruiting lookups, Mar to May 2026), which measured find rates only: Wiza 55.2%, ContactOut 48.2%, Forager 45.9%, RocketReach 29.8%.

### Cited Findings
- Pin audit (published 17 Jul 2026, modified 26 Nov 2026): 1.3M+ lookups, 1 Mar to 31 May 2026, hit = at least one email returned (no bounce measurement). Wiza 55.2%, ContactOut 48.2% (lowest professional-domain share, 12.8%), Forager 45.9% (highest professional-domain share, 20.2%), RocketReach 29.8% (most addresses per match, 1.49). Best single provider on shared lookups 35.2%; all four combined 52.8%. Pin is a competing recruiting platform. [Pin](https://www.pin.com/blog/email-finder-vendor-audit/)
- Anymail Finder benchmark (data collected 19 Jun 2026): 15 finders, 5,000 B2B contacts from Sales Navigator across US/UK/FR/DE, validated by three verifiers; Icypeas 99% accuracy but 49% coverage. Publisher is a tested vendor. [Anymail Finder benchmark](https://anymailfinder.com/email-finder-benchmark); [guide](https://anymailfinder.com/blog/best-email-finder-tools)
- Dropcontact benchmark (2025): 15 tools, 20,000 contacts, "real rate" net of hard bounces; best tool 54.9% valid; vendor-run. [Dropcontact](https://www.dropcontact.com/email-finder-benchmark)
- Clay's data test lists Findymail, Hunter and Prospeo among providers tested (results not retrieved). [Clay University](https://university.clay.com/fr/docs/data-test-work-email-providers)
- CuFinder test: 10 tools, 2,000 lookups, warmed-domain send, accuracy 66% to 99% (vendor-run). [CuFinder](https://cufinder.io/blog/email-finder-accuracy-test/)
- Freshness: only vendor claims found (Aviato "near-daily", Forager "active profiles every 30 days", PDL monthly releases with `job_last_changed`, Crustdata real-time watchers with 1-day SLA). Sources as cited in section 1.

### Inferences
- Coverage from any one vendor tops out around 50 to 55% of recruiting lookups; a waterfall of two or three contact vendors behind PDL search is the pattern the evidence supports.
- Parley should run its own bake-off on a sample of its real North American candidate searches (find rate, real bounce rate on sends, job-title currency vs. a known-truth sample) before switching vendors; published numbers don't transfer.

### Gaps
- No independent freshness benchmark (profile staleness, job-change lag) for PDL, Coresignal, Crustdata or Aviato.
- No benchmark covering PDL's email/phone fields.
- G2 ratings were not collected.
