# People-data sources behind AI-native sourcing and recruiting startups (as of 5 Dec 2026)

Scope: Juicebox (PeopleGPT), Fetcher (now folded into Juicebox), Moonhub, Paraform, Findem, Tezi, Alex (alex.com), Mercor's sourcing side, Noon, Kula, plus Weekday and Persana. Gem is out of scope. Unless a date is given, a page was read on 2026-12-05 and showed no date of its own.

## Q1. Where do candidate profiles come from, and what counts and sources does each company claim?

### Takeaway
Only Juicebox has a specific primary-source disclosure. Its trust centre says its 800M+ profiles are "licensed under contract from vetted third-party providers". It does not name those providers, and none of them appears on its subprocessor list. Findem says it draws on 100,000+ sources plus customer ATS and CRM data. Weekday says its base was "built independently". Tezi pointed to aggregated public profiles, including LinkedIn and GitHub. Kula pulls from LinkedIn and GitHub pages through a Chrome extension. Paraform and Mercor rely mainly on human recruiters, with Mercor using LinkedIn Recruiter and Sales Navigator. Noon and Alex disclose nothing about where profiles come from.

### Cited Findings

**Juicebox / PeopleGPT (juicebox.ai)**
- Juicebox's own pages say "800 million profiles across the globe from dozens of data sources. We continue to add region-specific sources." The number of sources is inconsistent across its pages: most say "30+" and one PeopleGPT page says "60+". - [Juicebox talent insights](https://juicebox.ai/talent-insights); [Juicebox blog](https://blog.juicebox.ai/)
- The trust centre (read 2026-12-05, no page date) says: "Juicebox builds its database of more than 800 million profiles from public professional data licensed under contract"; "Sources include public professional profiles, company websites, developer and open-source profiles, academic sources and public portfolios."; "Profile data is licensed under contract from vetted third-party providers"; "Profile data is refreshed on an ongoing basis from licensed provider deliveries"; "Data license agreements require providers to confirm that data was collected lawfully"; "A profile is deleted when it can no longer be refreshed, when its source is removed or when the individual opts out." The page does not mention LinkedIn. - [trust.juicebox.ai](https://trust.juicebox.ai/)
- The trust centre lists 24 subprocessors, all in the US: Algolia (search), AWS, Anthropic, Baseten, Better Stack, Braintrust, Deepgram, Fireworks, Gong, GCP, Hookdeck, HubSpot, Kombo ("Third-party ATS connectivity"), Merge ("Third-party ATS and CRM connectivity"), Nylas ("Email and calendar connectivity"), OpenAI, PostHog, Pylon, Recall, Sentry, Stripe, Supabase, Twilio SendGrid ("Email delivery") and Upstash. No people-data vendor appears on it (no PDL, Coresignal, Crustdata, Proxycurl, Bright Data, ContactOut, Apollo, Lusha or RocketReach). - [trust.juicebox.ai](https://trust.juicebox.ai/)
- The privacy policy was last updated 2026-09-13. It says "we and our data partners may collect information about your professional qualifications" from profiles, resumes and CVs posted on websites, and that Juicebox obtains information "from third parties, such as marketing partners and data providers". It also says customers may "retrieve personal information (including candidate contact information, such as phone numbers and email addresses)" from third-party sources. - [Juicebox privacy policy](https://juicebox.ai/privacy-policy)
- On the PMF Show, the founder (David Paffenholz) said that early on they "paid different data partners money for every profile that we showed", which limited how many profiles they could display. This wording comes from a search summary of the episode and has not been checked against the audio. - [PMF Show ep. 99](https://www.pmf.show/episodes/ep-99-he-killed-a-viral-app-with-50k-users-2-years-later-he-hit-10m-arr-and-raised-30m)
- On the Elite Recruiter Podcast, he said they have "most of different public professional profiles" and are adding sources such as "website bios, articles, past speeches, and podcasts". This also comes from a search summary. - [Elite Recruiter Podcast](https://www.eliterecruiterpodcast.com/disrupting-recruiting-with-david-paffenholz-from-people-gpt/)
- Third-party competitor HeroHunt says Juicebox's sources include LinkedIn, GitHub, Dribbble, Stack Overflow, Crunchbase and academic repositories. I could not confirm this list on any Juicebox page. - [HeroHunt Juicebox alternatives](https://www.herohunt.ai/blog/juicebox-alternatives-2026-top-10-compared/)

**Fetcher (fetcher.ai), now part of Juicebox**
- Juicebox announced an agreement to acquire Fetcher's "intellectual property and other assets" (Business Wire, 2026-10-06). Axios Pro reported it as a completed purchase, confirmed by the CEO. - [Morningstar/Business Wire](https://www.morningstar.com/news/business-wire/20261006182215/juicebox-announces-agreement-to-acquire-fetcher-assets); [Axios Pro](https://www.axios.com/pro/enterprise-software-deals/2026/10/06/recruiting-platform-juicebox-fletchers)
- Fetcher's platform "retires October 16th" and remaining account data is deleted after November 19. Fetcher's FAQ is quoted as saying "Your candidate data is only shared with Juicebox if you become a Juicebox customer and choose to upload it yourself." Both points come from one secondary source, Beri. - [Beri](https://www.beri.net/article/juicebox-fetcher-asset-acquisition-shutdown-october-16-data-export-ats-revoke-recruiting-sourcing)
- fetcher.ai/privacy-policy now returns a 308 permanent redirect to juicebox.ai/privacy-policy (checked 2026-12-05). - [fetcher.ai/privacy-policy](https://www.fetcher.ai/privacy-policy)
- Fetcher's Chrome extension "works on both Linkedin public profiles and in recruiter mode" to add candidates to searches. Version 0.23.70 was updated 2026-02-09. - [Chrome Web Store: Fetcher](https://chromewebstore.google.com/detail/fetcher/ilioglebbpfjhbidmabngdkkpaoanmgf)
- A third-party FAQ says Fetcher "curates these profiles from a variety of databases and job boards" and offers verified personal emails. No vendors are named. - [SourceForge Fetcher](https://sourceforge.net/app/fetcher/web-app/)

**Findem (findem.ai)**
- Its "3D data" page says it is "Built from over 100,000 data sources" and "resolves information from more than 100,000 sources, including GitHub, Stack Overflow, Crunchbase", combined with "your ATS and CRM data". The page has no date. - [Findem 3D data](https://www.findem.ai/why-findem/3d-data)
- A marketplace listing says Findem has "1.6 trillion data points" and enriches "over 800 million global candidate profiles and 8 million global company profiles". - [SoftwareOne listing](https://platform.softwareone.com/product/findem-talent-data-cloud/PCP-1656-6231)
- Sacra describes the inputs as "public sources, including GitHub, patents, publications, press mentions, and social profiles, plus customers' internal ATS and CRM data". - [Sacra: Findem](https://sacra.com/research/findem)
- The privacy policy link now redirects to a trust portal (trust.findem.ai). I could not read the policy text or the subprocessor list there. - [Findem trust portal](https://trust.findem.ai/resources?s=wx68810xv1p96vsleoxsvw&name=privacy-policy)

**Moonhub**
- Moonhub shut down in June 2025. Salesforce said "Moonhub is ceasing operations, and a portion of its team will be joining Salesforce", and denied that this was an acquisition. - [TechCrunch 2025-06-02](https://techcrunch.com/2025/06/02/salesforce-buys-moonhub-a-startup-building-ai-tools-for-hiring)
- Secondary coverage says Moonhub's AI scanned public data "from sources like GitHub, LinkedIn, and personal websites". I did not find a primary source for this. - [Dataconomy 2025-06-03](https://dataconomy.com/2025/06/03/salesforce-brings-on-moonhub-talent-as-part-of-ai-hr-push)

**Paraform**
- Paraform is a recruiter marketplace. Its matching agent, ParaAI, "searches through our entire vetted candidate network", meaning "candidates who already have relationships with Paraform recruiters". No external data source is named. The help article says "Last updated 1 month ago" and gives no calendar date. - [Paraform help: ParaAI](https://knowledge.paraform.com/articles/2430127816-paraai-candidate-matching)
- Recruiters "source" a candidate into a private CRM and "submit" them to the hiring manager. - [Paraform help](https://knowledge.paraform.com/articles/5253208160)

**Tezi (Max)**
- Tezi's help centre says Max applies criteria to "~750 million global profiles". The profile information is "publicly available ... aggregated from a wide range of online data sources, including LinkedIn, GitHub, and social media profiles". Both quotes come from a search snippet; the page returned 503 when I fetched it. - [Tezi help: candidate FAQ](https://tezi.helpkit.so/for-candidates/5MJQyfNxL9dYJifaLgmzoS/candidate-faqs/5MJQyfNxLc6KYdkJcb47d5)
- A single source dated 2026-04-12 reports that Headway hired Tezi's team and that Max "clocked out". I have not confirmed this elsewhere. - [yespress.io](https://yespress.io/tezi)

**Alex (alex.com, formerly Apriora)**
- Alex raised a $17M Series A (2025-09-29). Coverage describes it as an AI interviewer that screens, schedules and syncs with ATSs, not as a sourcing database. - [TechCrunch 2025-09-29](https://techcrunch.com/2025/09/29/ai-recruiter-alex-raises-17m-to-automate-initial-job-interviews); [Alex blog](https://www.alex.com/blog/we-raised-20m-to-help-ai-hire-more-humans)

**Mercor (sourcing side)**
- Mercor job ads list duties of finding and recruiting experts on "LinkedIn Recruiter and Sales Navigator" and sourcing across "LinkedIn Recruiter, job boards, Boolean search". - [Wellfound: Mercor Growth Associate](https://wellfound.com/jobs/4333256-growth-associate); [Wellfound: Mercor Technical Recruiter](https://wellfound.com/jobs/4953788-technical-recruiter)

**Noon (noon.ai)**
- The homepage says only that Noon "sources, screens, and reaches out to qualified candidates" and calls it "the world's first autonomous sourcer". It gives no database size and names no sources. - [noon.ai](https://www.noon.ai/)

**Kula (kula.ai)**
- Its "Kula - Everywhere" Chrome extension (v6.8.5, updated 2026-11-26, about 831 users) can "Fetch a single profile, or all your connections or even profiles from the people search page" on LinkedIn, and "Uncover the contact details behind a GitHub project". - [Chrome Web Store: Kula Everywhere](https://chromewebstore.google.com/detail/kula-everywhere/ddhaimlijioaojcmmloghloilpknghcc)

**Weekday (weekday.works, YC W21)**
- Its sourcing page says the base was "built independently for proactive sourcing" and contrasts this with tools that rely on "aggregated public-web data". The page gives no database size. - [Weekday AI candidate sourcing](https://www.weekday.works/ai-candidate-sourcing)
- Size claims conflict: the YC listing says 250M+ people in the US and India with contact data, while other Weekday pages say 300M+. - [YC: Weekday](https://ycombinator.com/companies/weekday); [Weekday vs Loxo](https://www.weekday.works/weekday-vs-loxo)

**Persana (persana.ai)**
- Persana is marketed for sales prospecting. Its waterfall enrichment lets you "pick from 100+ providers"; a Persana blog post says it connects to "over 75". I found no recruiting-specific product. - [Persana waterfall enrichment](https://persana.ai/waterfall-enrichment)

### Inferences
- Juicebox now explicitly licenses its profile data. Being licensed "under contract" from providers whose sources include "public professional profiles" fits a LinkedIn-derived aggregator such as PDL, Coresignal or Crustdata. The founder's remark about paying "data partners ... for every profile that we showed" points to per-record licensing. Which vendor it uses is unconfirmed.
- Providers are left off the subprocessor list probably because they act as data sources (controllers or licensors), not processors. So a subprocessor list cannot show who supplies the profiles.
- Through Fetcher's assets, Juicebox gets the Chrome extension that captures LinkedIn and Recruiter profiles. This is inferred from the deal scope, not confirmed.
- Two camps show up. Database-first products (Juicebox, Findem, Tezi, Weekday) claim index sizes of 250M to 800M+. Network or workflow products (Paraform, Mercor, Alex, Kula) rely on recruiters' own LinkedIn access, extensions, or the ATS.

### Gaps
- None of these companies names its people-data vendor in a primary source. Noon publishes nothing at all.
- I could not read Findem's privacy policy or subprocessor list behind its trust portal.
- The Tezi help page returned 503, so its quote rests on a search snippet.
- I did not research Upfront, Hirefly, Turing-style sourcing agents, or Coda, because I ran out of time.
- I did not hear the podcast audio, so the Juicebox founder quotes rest on search summaries.

## Q2. How do they get contact info and send outreach?

### Takeaway
Juicebox sends outreach from customers' own mailboxes through Nylas and from its own sending service through SendGrid, and it connects to ATSs through Merge and Kombo. It does not say where its contact data comes from. Weekday sends by email, WhatsApp and phone. Kula enriches emails and automates LinkedIn connection requests and InMails through its extension. Fetcher sent from customers' Gmail or Outlook.

### Cited Findings
- Juicebox's subprocessors include Nylas ("Email and calendar connectivity"), Twilio SendGrid ("Email delivery") and Merge and Kombo (ATS and CRM connectivity). - [trust.juicebox.ai](https://trust.juicebox.ai/)
- Juicebox's help docs mention mailboxes connected in an Integrations tab, "active sequences", export credits, and a deliverability section covering bounces, domain health and sending limits. - [Juicebox docs](https://docs.juicebox.ai/help)
- Fetcher connected to customers' Gmail or Outlook mailboxes and an ATS API key, and also had its own email sending service. - [Beri](https://www.beri.net/article/juicebox-fetcher-asset-acquisition-shutdown-october-16-data-export-ats-revoke-recruiting-sourcing)
- Weekday says "Profiles include work history and verified contact data". It claims phone coverage of 80% with 95% accuracy and personal-email coverage of 90% with 95% accuracy, and "runs personalised outreach sequences across email, WhatsApp, and phone." These are self-reported figures. - [Weekday AI candidate sourcing](https://www.weekday.works/ai-candidate-sourcing)
- Kula's extension pulls contact and company details from LinkedIn and GitHub, and lets recruiters "enrich the profiles and send automated nudges on personal and work email addresses". Per third-party summaries, it also automates LinkedIn connection requests and InMails. - [Chrome Web Store: Kula Everywhere](https://chromewebstore.google.com/detail/kula-everywhere/ddhaimlijioaojcmmloghloilpknghcc)
- On Paraform, outreach is done by the human recruiter who already knows the candidate: "Outreach will be fast and we'll work to get them formally submitted to your role." - [Paraform help: ParaAI](https://knowledge.paraform.com/articles/2430127816-paraai-candidate-matching)

### Inferences
- A customer's own mailbox (through Nylas, or Gmail/Outlook OAuth) plus a platform sending service (SendGrid) looks like the standard outreach setup in this category.

### Gaps
- I found no named contact-data vendor (ContactOut, RocketReach, Lusha, Apollo, etc.) for any of these companies.

## Q3. Did anyone switch providers after Proxycurl, and do data vendors name any of them as customers?

### Takeaway
Proxycurl shut down in July 2025 after LinkedIn sued it in January 2025. I found no public evidence naming any of these recruiting startups as a Proxycurl customer, or showing any of them switching providers. PDL, Coresignal and Crustdata case studies I found name none of them. Crustdata's recruiting case study is about an unnamed two-person agency.

### Cited Findings
- LinkedIn sued Proxycurl in January 2025. The service was permanently shut down by 2025-07-04, and the case settled. Accounts differ on how customers were moved: the founder's post says customers got help with transitions, while Enrich Layer says it reached an agreement to take them on. - [Enrich Layer](https://enrichlayer.com/blog/what-happened-to-proxycurl); [Nubela founder post](https://nubela.co/blog/what-is-proxycurl-api-now-in-2026-im-the-founder/)
- Migration guides list PDL, Coresignal, Crustdata, Bright Data, Apify and Unipile as replacements. These guides are written by vendors. - [Captain Data](https://www.captaindata.com/blog/proxycurl-migration-guide); [LinkedAPI](https://linkedapi.io/guides/proxycurl-alternatives)
- Crustdata markets itself to "AI recruiting platforms". Its recruiting case study is about an unnamed "two-person recruiting agency". - [Crustdata](https://crustdata.com/); [Crustdata case study](https://crustdata.com/casestudies/grow-sourcing-capacity)
- Crustdata's Coresignal review page quotes unnamed "AI recruiting teams", one saying Coresignal data was "like three months old". - [Crustdata Coresignal review](https://crustdata.com/reviews/coresignal)
- peopledatalabs.com/customers returned 404 on 2026-12-05. - [PDL customers](https://www.peopledatalabs.com/customers)

### Inferences
- The trust-centre wording "licensed provider deliveries" suggests a bulk-dataset arrangement (Coresignal or PDL style) rather than per-call scraping APIs such as Proxycurl. This is inference only.

### Gaps
- I found no vendor customer page or case study that names Juicebox, Findem, Fetcher, Paraform, Tezi, Noon, Mercor, Kula or Weekday.
- I did not check Coresignal's case-study index directly.
