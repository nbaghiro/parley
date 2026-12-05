# People-data sources behind incumbent recruiting and sourcing platforms

Research date: 2026-12-05. "Retrieved" dates below are 2026-12-05 unless stated. Registry checks were run against the California Privacy Protection Agency (CPPA) CSV files downloaded on 2026-12-05 (registry page shows "Last Updated: 10/30/2026"). Vermont's registry was not checked (see Gaps).

## Q1. Where does each platform's candidate profile data come from, and what counts do they claim?

### Takeaway
The sourcing-first incumbents (SeekOut, hireEZ, Gem's AI sourcing, Loxo, AmazingHiring, Findem) all present a pre-built index of hundreds of millions to 1B+ "public" profiles, typically assembled from open-web crawling plus licensed third-party data; the ATS/CRM-first players (Beamery, Eightfold) lean on customer data, with Beamery having used People Data Labs for enrichment until Dec 2024. Contact details are almost always looked up live from third-party contact-data vendors rather than owned.

### Cited Findings
**SeekOut**
- Privacy policy (Last Updated 06/01/2026): its Candidate Database "is comprised of publicly available and licensed vocational information about job candidates"; "SeekOut licenses this information from third-party data providers"; refreshed "sometimes as often as daily". No providers named. — [SeekOut Privacy Policy](https://seekout.com/privacy)
- Same policy: "The entity maintaining this website is a data broker under Texas law." — [SeekOut Privacy Policy](https://seekout.com/privacy)
- Help article (undated, "updated this week" as of 2026-12-05): "SeekOut is not a primary source of candidate contact info and we do not build a database of contact info about candidates." "SeekOut queries multiple trusted contact data providers in real time and ranks every result, rather than relying on a single vendor." "We do not scrape contact details from LinkedIn or other platforms." — [SeekOut support](https://support.seekout.com/en/articles/11878256-how-does-seekout-provide-contact-info-for-candidates)
- A separate candidate-facing policy for "SeekOut Spot" (its agentic/recruiting-service product) describes collection from "publicly available sources, such as professional networking sites, personal websites, and other publicly accessible online profiles" (seen via search snippet, not fetched in full). — [SeekOut candidate privacy](https://seekout.com/privacy/candidate)

**hireEZ (formerly Hiretual; legal entity HireTeamMate, Inc.)**
- Claimed index: "800M+ diverse candidate profiles from open web platforms" on hireEZ pages; third-party marketplace listings say "750M+ candidates from 45+ platforms (i.e. GitHub, Kaggle, Stack Overflow, LinkedIn) on the open web"; hireEZ also claims 600M+ non-US profiles. Figures are self-reported and vary by page. — [hireEZ comparison page](https://explore.hireez.com/hireez-vs-our-competitors); [Bullhorn Marketplace listing](https://www.bullhorn.com/marketplace/hireez/); [CB Insights](https://www.cbinsights.com/company/hiretual)
- Help centre (via search snippet; direct fetch returned HTTP 403): hireEZ gathers candidates' contact information from third-party data providers; categories collected are name, email, general location, social profile links, education, experience, skills, projects, publications. — [hireEZ help: Where does hireEZ gather contact info](https://help.hireez.com/hc/en-us/articles/4406147461531-Where-Does-hireEZ-Gather-Candidate-s-Personal-Contact-Information); [hireEZ help: what to reply when a candidate asks](https://help.hireez.com/hc/en-us/articles/4406155173531-hireEZ-Data-Protection-What-to-reply-when-a-candidate-questions-on-how-you-get-his-her-data)

**Gem (incl. AI Sourcing Agent)**
- Help centre: Gem AI sourcing matches candidates from "our database of 800M+ public profiles". No provider, LinkedIn or enrichment vendor named; profiles show a "last updated" refresh indicator. Undated. — [Gem help: Getting started with AI Sourcing](https://help.gem.com/external/getting-started-with-ai-sourcing)
- Product pages: "800M+ profiles" on the AI Sourcing Agent page; older pages and llms.txt say 650M+, and an older AI Outbound Sourcing page says 600M+. Growth sequence is inferred from page versions, not dated. — [Gem AI Sourcing Agent](https://app.gem.com/product/ai-powered-sourcing); [Gem llms.txt](https://gem.com/llms.txt); [Gem AI Outbound Sourcing](https://gem.com/product/ai-outbound-sourcing)
- Gem's original and still-central sourcing path is its Chrome extension: help centre describes finding talent "on LinkedIn, Indeed, and similar sites", one-click add, auto-filled details; for LinkedIn Recruiter/Recruiter Lite profiles Gem asks the user to open the public profile to link them. — [Gem help: Chrome extension overview](https://help.gem.com/external/the-gem-chrome-extension-overview-installation); [Gem extension supported websites](https://help.gem.com/external/gem-extension-supported-websites)
- A Gem help page on extension permissions (surfaced in search; now 404) said downloading a PDF of a candidate's LinkedIn profile is how recruiters import candidates from LinkedIn into Gem. — [Gem help: permissions (404 on 2026-12-05)](https://help.gem.com/internal/permissions-requested-by-the-gem-chrome-extension)

**Loxo**
- Self-described "1.2+ billion professional profiles from 100+ data sources", including public open-web profiles "such as LinkedIn and GitHub"; Source product aggregates "public and proprietary sources" and "a variety of premium global data partners". An older Loxo post says "over one billion publicly available profiles". — [Loxo Source](https://loxo.co/products/source); [Loxo blog: the truth about talent data](https://www.loxo.co/blog/the-truth-about-talent-data); [Loxo contact info agent](https://loxo.co/ai-agents/contact-info-finding-agent)
- A ZoomInfo-published review claims the 1.2B profiles are owned rather than licensed; Loxo's own wording mixes "owned" and "partner" sourcing. — [ZoomInfo Pipeline: Loxo review 2026](https://pipeline.zoominfo.com/sales/loxo-review)

**AmazingHiring**
- Aggregates profiles from "50+ networks like GitHub, StackOverflow, Facebook, Kaggle", "collects information only from open sources"; extension covers GitHub, Stack Overflow, Kaggle, Behance, Dribbble, Google Play. — [AmazingHiring: Search engine and extension](https://help.amazinghiring.com/article/4827); [AmazingHiring data security whitepaper (PDF)](https://amazinghiring.com/docs/amazinghiring-data-security-and-compliance-whitepaper.pdf)

**Entelo**
- Entelo was NOT acquired by Findem. SilkRoad Technology (rebranded Rival in 2023) acquired Entelo's candidate search and recruitment-marketing business on 2022-08-10; Entelo CEO Robert Tsao became SilkRoad CEO. — [Business Wire, 2022-08-10](https://www.businesswire.com/news/home/20220810005451/en/SilkRoad-Technology-Adds-Entelo-SaaS-Candidate-Search-and-Recruitment-Marketing-Technology); [Wikipedia: Rival](https://en.wikipedia.org/wiki/Rival_(software_company))
- Findem separately acquired Getro (announced 2025-12-04). — [Staffing Industry Analysts](https://www.staffingindustry.com/news/global-daily-news/findem-acquires-getro-debuts-ai-driven-job-posts)

**Eightfold**
- Claims its models analyse "more than 1 billion global profiles"; press describes profiles "compiled from hundreds of public data sources"; a 2021 Eightfold product summary lists inputs including resumes, career pages, social profiles, code repositories, portfolio sites, census and industry data. — [Eightfold product video page](https://eightfold.ai/?p=7909); [Analytics India Magazine](https://analyticsindiamag.com/how-this-startup-is-using-ai-for-talent-acquisition/); [Eightfold Product Summary PDF](https://eightfold.ai/wp-content/uploads/Product-Summary-Delivering-Talent-Advantage-for-Enterprises.pdf)
- In the 2026 lawsuit (below) an Eightfold spokesperson said the platform works on data candidates share or customers provide. — [Computerworld, Jan 2026](https://www.computerworld.com/article/4121074/workers-challenge-hidden-ai-hiring-tools-in-class-action-with-major-regulatory-stakes.html)

**Beamery**
- Data Enrichment Policy: enrichment used a third-party API to fill candidate profiles "from other sources including publicly available sources", provider named as **People Data Labs**; service "will be discontinued for all customers by 1st December 2024". — [Beamery Data Enrichment Policy](https://beamery.com/data-enrichment-policy/)
- AI FAQ: graph-learning model trained on public data, "~2m people profiles". — [Beamery AI FAQ](https://support.beamery.com/hc/en-us/articles/9869063660689)

**LinkedIn Recruiter / RSC**
- RSC integrates Recruiter with an ATS for real-time candidate data; named RSC partners on LinkedIn pages include Greenhouse, iCIMS, Lever, Workday, Workable, SmartRecruiters, JobDiva, Teamtailor and others; CRM Connect is the separate CRM program. — [LinkedIn RSC page](https://business.linkedin.com/talent-solutions/linkedin-ats-integrations/sourcing-package); [LinkedIn data security page](https://business.linkedin.com/talent-solutions/product-update/recruiting-and-candidate-search-tool/data-security); [LinkedIn partner directory](https://business.linkedin.com/talent-solutions/partners); [Microsoft Learn: RSC overview](https://learn.microsoft.com/pl-pl/linkedin/talent/recruiter-system-connect)

**Apollo.io and Clay (as used by recruiters)**
- Clay's own recruiting blog: Clay "runs a waterfall of data providers to find personal email addresses and phone numbers". Clay's waterfall page names People Data Labs, ContactOut and Selligence among providers; other Clay pages reference Hunter, Apollo, Prospeo. — [Clay: how Clay uses Clay for recruiting](https://clay.com/blog/how-clay-uses-clay-for-recruiting-top-talent); [Clay waterfall enrichment](https://clay.com/lp/waterfall-enrichment)
- Typical recruiter workflow: LinkedIn Sales Navigator search exported into Clay, enriched, then sequenced elsewhere; Clay community says LinkedIn data is available via integrations "if you have API access". Vendor/affiliate sources. — [HeroHunt playbook](https://www.herohunt.ai/blog/clay-for-recruiting-2026-candidate-sourcing-playbook/); [Clay community](https://community.clay.com/x/support/9k4e4wdxrl30/utilizing-clay-for-comprehensive-candidate-scrapin)

### Inferences
- SeekOut, hireEZ, Gem, Loxo and AmazingHiring each hold a persistent profile index (they cite counts and refresh cadence, and offer deletion/opt-out). SeekOut and hireEZ explicitly mix licensed and public data; Gem names no source, so whether Gem's 800M index is licensed (e.g. from a PDL-style vendor) or self-built is unknown.
- The near-identical 600M-1.2B counts across vendors, and Beamery's named use of PDL, are consistent with a shared upstream supply of licensed people data, but no vendor except Beamery and Clay names its provider.
- Contact data is a separate layer, looked up at query time from contact vendors (SeekOut explicitly; hireEZ "third-party data providers"; Clay waterfall).

### Gaps
- No primary source names the data vendors for SeekOut, hireEZ, Gem or Loxo. Subprocessor lists for these were not located in this pass.
- Apollo.io's claimed people count and recruiter-specific product were not researched in depth.
- Gem's LinkedIn RSC / CRM Connect partner status was not confirmed: LinkedIn pages found list ATS partners but the search did not surface Gem, Beamery or Eightfold by name; the live partner directory needs a direct check.

## Q2. What do privacy pages say, and do they let people opt out of their database?

### Takeaway
SeekOut, hireEZ and AmazingHiring publish candidate-side deletion or opt-out paths, which is consistent with holding their own index. hireEZ says it also asks its partners to delete. SeekOut notes that removing contact info from SeekOut does not remove it from upstream providers.

### Cited Findings
- SeekOut: "We voluntarily provide you with the ability to opt out of the use of this personal information"; Privacy Choices Portal, email, and Global Privacy Control signals honoured. CPPA registry lists consumer-rights URL https://www.seekout.com/privacy/choices. — [SeekOut Privacy Policy](https://seekout.com/privacy); [CPPA registry CSV](https://cppa.ca.gov/data_broker_registry/registry.csv)
- SeekOut: restricting contact info "doesn't remove their info from the original data providers" (search snippet of help article). — [SeekOut support](https://support.seekout.com/en/articles/11878256-how-does-seekout-provide-contact-info-for-candidates)
- hireEZ: candidates can opt out; hireEZ deletes after confirmation and notifies partners to remove data; "Own Your Data" tool (app.hireez.com/ownyourdata) or privacy@hireez.com (search snippet; page returned 403 to direct fetch). — [hireEZ help: GDPR](https://help.hireez.com/hc/en-us/articles/4406155109403-GDPR-Profiles); [CPPA registry CSV](https://cppa.ca.gov/data_broker_registry/registry.csv)
- hireEZ reported 13,337 deletion requests for 2024, all complied with, median 1 day (third-party summary of CPPA filing; not verified in the CSV). — [OffList: HireTeamMate](https://www.offlist.me/ca-broker/hireteammate-inc)
- AmazingHiring: help centre tells people to make profiles private on source sites; whitepaper points to a GDPR request form (amazinghiring.com/gdpr-form). — [AmazingHiring help: remove my data](https://help.amazinghiring.com/help/article/4824); [AmazingHiring whitepaper](https://amazinghiring.com/docs/amazinghiring-data-security-and-compliance-whitepaper.pdf)
- Beamery: enrichment policy still governs profiles enriched with PDL data before Dec 2024. — [Beamery Data Enrichment Policy](https://beamery.com/data-enrichment-policy/)

### Inferences
- Gem offers no public "remove me from Gem's 800M database" page that this pass found, despite holding an index; that is either a gap in my search or a sign Gem frames itself as processor of licensed data.

### Gaps
- Gem, Loxo, Eightfold privacy/DSR pages were not fetched; whether they offer database-level opt-out is unverified.

## Q3. Which are registered data brokers (California / Vermont)?

### Takeaway
In California's 2026 registry: SeekOut (ZipStorm, Inc.), hireEZ (HireTeamMate, Inc.), Findem, Apollo.io (Zenleads, Inc.) and Clay (Clay Labs, Inc.) are registered, along with upstream vendors PDL, ContactOut, Lusha, RocketReach, Aviato, ZoomInfo, Juicebox, Wiza, Swordfish, Hunter and RecruitBot. Gem, Loxo, AmazingHiring, Eightfold, Beamery and LinkedIn do not appear. Coresignal appears only in historical filings; Crustdata, Proxycurl and Bright Data do not appear.

### Cited Findings (all from [CPPA current registry CSV](https://cppa.ca.gov/data_broker_registry/registry.csv) and [CPPA complete historical CSV](https://cppa.ca.gov/data_broker_registry/complete-reg-data-brokers.csv), downloaded 2026-12-05; registry page "Last Updated: 10/30/2026", [CPPA registry page](https://cppa.ca.gov/data_broker_registry/))
- Current registry: ID 1599 "ZipStorm, Inc." DBA SeekOut, Bellevue WA, rights URL seekout.com/privacy/choices. Historical: "Zipstorm LLC" (seekout.io, Redmond WA), opt-out via opout@seekout.io.
- ID 1131 "HireTeamMate, Inc." DBA hireEZ, Mountain View CA, rights URL app.hireez.com/ownyourdata. Also in historical file.
- ID 1286 "Findem, Inc.", Redwood City CA.
- ID 1088 "Zenleads, Inc." DBA Apollo.io. Historical: "ZenLeads Inc. (d/b/a Apollo.io)".
- ID 1249 "Clay Labs, Inc.", New York.
- Upstream vendors in current registry: People Data Labs (1028), ContactOut Limited (1083), Lusha Systems (1052), RocketReach (1178), "Bachmanity, Inc." DBA Aviato (1004), ZoomInfo Technologies (1137), Pipl (1156), Hunter Web Services (1194), Wiza (1320), Swordfish AI (1293), Juicebox App, Inc. (1045), RecruitBot (1337), Dice Career Solutions (1212).
- Coresignal appears in the historical file as "Deeptrace Inc." (coresignal.com) but no match in the current 2026 CSV.
- Greenhouse is in the historical file with a scoped registration: "Greenhouse's role as a data broker is limited to Interseller for Agencies and excludes all other Greenhouse products", dated 9/27/2023.
- No match in either file for: Gem, Loxo, AmazingHiring, Entelo, SilkRoad/Rival, Eightfold, Beamery, LinkedIn, Hiretual, Crustdata, Proxycurl/Nubela, Bright Data.
- SeekOut also self-declares as a data broker under Texas law. — [SeekOut Privacy Policy](https://seekout.com/privacy)

### Inferences
- Registration by SeekOut, hireEZ and Findem is strong evidence they hold and sell access to their own people index. Gem's absence despite an "800M+" database suggests Gem either treats itself as not meeting the CA definition (e.g. licensed data used on customer instruction) or has not registered; this cannot be resolved from public sources here.
- Absence matching is by name string; a vendor registered under an unexpected legal name could be missed.

### Gaps
- Vermont Secretary of State data broker registry not checked (search UI, not a downloadable file in this pass). Texas registry not checked.

## Q4. How do established players handle LinkedIn?

### Takeaway
Three patterns: (1) official LinkedIn programs (RSC for ATSs, CRM Connect for CRMs) that sync Recruiter activity rather than export LinkedIn's member graph; (2) Chrome extensions that capture the profile a logged-in recruiter is viewing (Gem, hireEZ, AmazingHiring, Apollo); (3) open-web indexes that list LinkedIn among "public" sources (hireEZ, Loxo). LinkedIn enforcement has fallen on scrapers and API resellers rather than on recruiting suites.

### Cited Findings
- Gem extension: works on LinkedIn, Recruiter and Recruiter Lite; asks users to open the public profile to link records; an (now 404) help page said import from LinkedIn works by downloading the profile PDF. — [Gem extension overview](https://help.gem.com/external/the-gem-chrome-extension-overview-installation)
- hireEZ third-party listings name LinkedIn among the "45+ platforms" on the "open web". — [Bullhorn Marketplace](https://www.bullhorn.com/marketplace/hireez/)
- Loxo names LinkedIn among public open-web profile sources. — [Loxo Source](https://loxo.co/products/source)
- SeekOut: "We do not scrape contact details from LinkedIn or other platforms." — [SeekOut support](https://support.seekout.com/en/articles/11878256-how-does-seekout-provide-contact-info-for-candidates)
- LinkedIn removed Apollo.io and Seamless.ai company pages around 6-7 March 2025, with commentators tying it to their LinkedIn-overlay Chrome extensions; LinkedIn gave no public reason; a July 2026 update says Apollo's page is live again. Sources are vendor blogs. — [MarTech](https://martech.org/a-pair-of-lead-gen-providers-have-disappeared-from-linkedin/); [LeadGenius, 2026 update](https://www.leadgenius.com/resources/linkedins-b2b-data-crackdown-what-changed-by-2026)

### Inferences
- No incumbent in scope publicly claims a LinkedIn data licence; LinkedIn-derived fields in their indexes would come via user-side extensions or upstream vendors.

### Gaps
- hireEZ/Hiretual's earlier LinkedIn-related history (any C&D or extension takedown) was not found in this pass.
- Whether Gem is a CRM Connect / RSC partner today was not confirmed.

## Q5. Lawsuits, LinkedIn enforcement, GDPR complaints

### Takeaway
The live legal risk is FCRA-style (Eightfold, Jan 2026) and LinkedIn's anti-scraping suits against data suppliers (Proxycurl, ProAPIs), not suits against the sourcing suites themselves.

### Cited Findings
- Kistler and Bhaumik v. Eightfold, filed 2026-01-20 in Contra Costa County Superior Court: alleges AI scores are consumer reports under FCRA; alleges profiles built from social media, location and tracking data plus public sources; Eightfold denies. Pending as of latest coverage. — [Computerworld](https://www.computerworld.com/article/4121074/workers-challenge-hidden-ai-hiring-tools-in-class-action-with-major-regulatory-stakes.html); [Ogletree](https://ogletree.com/insights-resources/blog-posts/groundbreaking-lawsuit-tests-whether-ai-hiring-tools-trigger-fcra-compliance/); [Fisher Phillips](https://www.fisherphillips.com/en/news-insights/job-applicants-sue-ai-screening-company-for-fcra-violations.html)
- LinkedIn v. Proxycurl (filed Jan 2025): Proxycurl shut down 2025-07-04; permanent injunction requires deleting LinkedIn data obtained without authorisation. — [LinkedIn newsroom](https://news.linkedin.com/2025/LinkedInWinsLegalBattleToProtectMemberData); [Social Media Today](https://www.socialmediatoday.com/news/linkedin-wins-legal-case-data-scrapers-proxycurl/756101/)
- LinkedIn v. ProAPIs (N.D. Cal. No. 3:25-cv-8393): alleged millions of fake accounts, customers paying up to $15,000/month; parties exploring early resolution per a Dec 8 filing. — [LinkedIn newsroom](https://news.linkedin.com/2025/linkedin-takes-legal-action-to-defend-member-privacy); [Bloomberg Law](https://news.bloomberglaw.com/artificial-intelligence/linkedins-war-against-bot-scrapers-ramps-up-as-ai-gets-smarter)

### Gaps
- No GDPR regulator decisions against SeekOut, hireEZ, Gem, Loxo or AmazingHiring were found in this pass (not searched exhaustively).

## Q6. Contact info and outreach

### Takeaway
Contact data is bought, not owned, across the board; outreach runs through the platform's own email sequencing (Gem, hireEZ, SeekOut, Loxo) or a separate sequencer (Clay users).

### Cited Findings
- SeekOut queries multiple contact-data providers in real time and ranks results. — [SeekOut support](https://support.seekout.com/en/articles/11878256-how-does-seekout-provide-contact-info-for-candidates)
- hireEZ gathers contact info from third-party data providers. — [hireEZ help](https://help.hireez.com/hc/en-us/articles/4406147461531-Where-Does-hireEZ-Gather-Candidate-s-Personal-Contact-Information)
- Gem help centre lists email sequences and ATS push. — [Gem advanced features](https://help.gem.com/external/advanced-features-in-gem)
- Loxo has a dedicated contact-info-finding agent. — [Loxo contact info agent](https://loxo.co/ai-agents/contact-info-finding-agent)
- Clay: waterfall across PDL, ContactOut, Hunter, Apollo and others; Clay does not send LinkedIn messages itself. — [Clay waterfall](https://clay.com/lp/waterfall-enrichment); [HeroHunt playbook](https://www.herohunt.ai/blog/clay-for-recruiting-2026-candidate-sourcing-playbook/)

### Gaps
- Specific contact vendors used by SeekOut, hireEZ, Gem, Loxo are not named in any primary source found.

## Q7. Which data vendors list these platforms as customers?

### Takeaway
Only one confirmed vendor-to-incumbent link was found: Beamery used People Data Labs. Clay openly integrates PDL and ContactOut.

### Cited Findings
- Beamery names People Data Labs as its enrichment provider (discontinued 2024-12-01). — [Beamery Data Enrichment Policy](https://beamery.com/data-enrichment-policy/)
- Clay integrates PDL, ContactOut, Selligence and others. — [Clay waterfall](https://clay.com/lp/waterfall-enrichment)

### Gaps
- Customer pages of PDL, Coresignal, Crustdata, Bright Data, ContactOut were not checked for SeekOut/hireEZ/Gem/Loxo logos in this pass; that is the next step to tie indexes to suppliers.
