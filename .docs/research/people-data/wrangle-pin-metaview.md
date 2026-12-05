# People-data sources behind Wrangle, Pin and Metaview (as of 5 Dec 2026)

Scope: where each product's candidate profiles come from, how it finds contact emails, how it sends outreach, and any LinkedIn controversy. "Confirmed" means named in the company's own documents. "Inference" means my reading of the evidence. All pages were fetched on 5 Dec 2026 unless a different date is noted.

## Wrangle (wrangle.ai, Wrangle Jobs, Inc.)

### Takeaway
Wrangle describes three pools: its own "talent graph" (third parties report about 800M profiles), the team's synced LinkedIn network (collected through a Chrome extension), and records from the customer's ATS. Its privacy policy says it gets profile data from "public or licensed sources" but names no vendor. Its subprocessor list names no people-data vendor, though it does name embedding and vector-search infrastructure (Voyage AI, Turbopuffer).

### Cited Findings
- **Sources, from the homepage:** "Search can cover Wrangle's talent graph, a team's warm network, connected ATS records" and imported candidate collections. — [wrangle.ai](https://www.wrangle.ai/)
- **ATS integrations:** "Wrangle connects sourcing to Ashby, Greenhouse, Lever, and Recruit CRM." — [wrangle.ai](https://www.wrangle.ai/)
- **Outreach:** "Sequences draft personalized email and LinkedIn outreach from the candidate and role context already in Wrangle." The page does not say whether email goes through the customer's Gmail or Outlook or through Wrangle's own servers. — [wrangle.ai](https://www.wrangle.ai/)
- **Privacy policy on data sources:** Wrangle may obtain "professional information from public or licensed sources and customer-directed integrations." No vendor is named, and neither LinkedIn nor the extension is mentioned. The only date on the page is the advertising disclosure, "last revised September 25, 2026". — [wrangle.ai/privacy](https://www.wrangle.ai/privacy)
- **Google API data:** The privacy policy says "Google Workspace APIs are not used to develop, improve, or train AI and/or ML models." This implies a Google Workspace integration, probably Gmail or Calendar, but the page doesn't name the scopes. — [wrangle.ai/privacy](https://www.wrangle.ai/privacy)
- **Trust centre:** It lists 11 subprocessors: Vercel, ClickHouse, GCP, OpenAI, GitHub, Google Workspace, Slack, Turbopuffer ("data storage and processing"), Checkr ("Recruiting"), Vanta and Voyage AI ("Engineering"). It names no people-data, enrichment or scraping vendor. — [trust.wrangle.ai/subprocessors](https://trust.wrangle.ai/subprocessors)
- **SOC 2:** The trust centre shows a SOC 2 Type I badge with no audit date. — [trust.wrangle.ai](https://trust.wrangle.ai)
- **Chrome extension:** A "Wrangle" listing on the Chrome Web Store reads "Sync your network with Wrangle to enable easy and intelligent sourcing" and "The free way to source, organize, enrich and export candidate profiles!" It is version 1.29, updated 21 January 2026, and the publisher is listed as "reid". This comes from the search snippet: the listing page did not render when fetched. — [Chrome Web Store](https://chromewebstore.google.com/detail/wrangle/kggconnlpiabdcicokfbhijihlhfcllf)
- **Third-party review (7 Oct 2026):** The database is "about 800 million profiles". "Searches extend beyond LinkedIn to sources such as GitHub, X, and published papers." Network search runs over "an organization's combined LinkedIn network". Entry plans include "1,600+ email enrichments for $199/month", and "contact information, API sourcing, and MCP usage consume credits." — [SelectSoftwareReviews](https://www.selectsoftwarereviews.com/reviews/wrangle)
- **Other size claims:** An aggregator gives "800M+ profiles", while a press release from 27 Oct 2025 says "millions of candidate profiles across the United States". — [Mammoth Times / MarketersMedia PR](https://business.mammothtimes.com/mammothtimes/article/marketersmedia-2025-10-27-wrangle-introduces-a-new-standard-for-ai-recruiting-and-candidate-search)
- **Funding:** CB Insights reports $4M raised over 5 rounds, the latest a $2M seed on 16 May 2023. I couldn't confirm that this profile is the recruiting Wrangle, because other companies share the name. — [CB Insights](https://www.cbinsights.com/company/wrangle-1/financials)
- **Founder:** No source confirmed the founders. The trust centre lists reid@wrangle.ai as a contact, and a LinkedIn profile for Reid Carolan (Palo Alto) promotes Wrangle. — [trust.wrangle.ai/subprocessors](https://trust.wrangle.ai/subprocessors), [LinkedIn](https://www.linkedin.com/in/make)

### Inferences
- The "warm network" pool is almost certainly built from LinkedIn data collected by the Chrome extension ("sync your network"). That means LinkedIn first-degree connections are gathered through a browser extension, not an official LinkedIn partnership. This is the method LinkedIn's User Agreement prohibits ("browser plugins and add-ons"; see Pin below).
- An 800M-profile index from a small seed-stage team is very unlikely to come from its own crawl. "Licensed sources" in the privacy policy points to a bulk people-data vendor such as PDL, Coresignal or Crustdata. None is listed as a subprocessor, which is consistent with a vendor that supplies data to Wrangle but does not process customer data on its behalf.
- Voyage AI (embeddings) plus Turbopuffer (vector search) suggests Wrangle embeds the licensed profiles and serves semantic search from its own index.
- Checkr is a background-check provider. It is probably listed for Wrangle's own hiring or as an integration, not as a profile source.

### Gaps
- No named bulk data vendor or email-enrichment vendor in any Wrangle document.
- How email is sent (connected Gmail or Outlook versus Wrangle's own infrastructure) and how LinkedIn messages are sent are not documented on the pages I could read.
- Whether Wrangle is a LinkedIn Talent Solutions partner: no evidence either way. It doesn't appear in any partner mention I found.
- No lawsuits or takedowns found.

## Pin (pin.com, AI recruiter "Pin")

### Takeaway
Pin claims "850M+ profiles across dozens of data sources" and "its own index" built from professional networks, GitHub, Stack Overflow, patents, publications and the open web. It names no licensed vendor in its privacy policies or its 23-entry subprocessor list. Outreach sends from the customer's connected Gmail or Outlook. LinkedIn steps are tasks the recruiter sends from their own account, possibly through Unipile, which is listed as a subprocessor. LinkedIn removed Pin's company page and its CEO's profile in September 2026, citing scraping in general terms, and restored both in November 2026.

### Cited Findings
- **Size claim:** "Pin searches 850M+ profiles across dozens of data sources". The homepage also says "Finds the strongest matches in 850M+ profiles". — [pin.com](https://www.pin.com/)
- **Coverage claim:** "850M+ profiles across multiple sources, with 100% coverage of North America and Europe." — [Pin AI sourcing](https://www.pin.com/features/ai-sourcing/)
- **Source list:** "One search covers LinkedIn, GitHub, Crunchbase, Kaggle and more, deduplicated into a single shortlist." — [Pin AI sourcing](https://www.pin.com/features/ai-sourcing/)
- **Index and sources:** The 850M+ profiles come from "professional networks, GitHub, Stack Overflow, patents, publications, and the open web", and search runs on "its own index". — [Pin blog, LinkedIn update (Nov 2026)](https://www.pin.com/blog/pin-linkedin-update/)
- **Vendor framing:** A search snippet for Pin's own copy says it "partners with dozens of data providers". I couldn't see this on the page itself, so treat it as unverified wording. — [pin.com search results](https://www.pin.com/features/ai-sourcing/)
- **Candidate privacy policy (effective 16 Dec 2025):** Pin collects data "directly and from third parties" and from "publicly available sources", including social profiles you "make publicly available", such as LinkedIn, Twitter/X and GitHub. "We do not collect data from websites that have been designated as private." It names no vendor. Candidates can opt out of email discovery through a "Do Not Sell My Personal Information" link: "To stop recruiters using Pin from finding your email address." — [pin.com/candidate-privacy](https://www.pin.com/candidate-privacy)
- **General privacy policy (effective 16 Dec 2025):** Third-party sources include "Data providers, such as information services and data licensors that provide demographic and other information." On Gmail: "Pin uses restricted scopes for Gmail which allow access to User Data." The policy also names Google Gemini, OpenAI and Anthropic Claude as AI providers. — [pin.com/privacy](https://www.pin.com/privacy)
- **Subprocessors:** Pin lists 23: AWS, Anthropic, Cloudflare, Google Cloud, Langfuse, Loops, OpenAI, OpenRouter, PostHog, Retool, Sentry, Stripe, Facebook, GA/GTM, LinkedIn (opt-in ads), Cal, Close, G Suite, Pylon, Slack, Zapier, Kombo (optional, "Universal ATS integrations") and Unipile (optional, "Access to messaging services"). None is a people-data or enrichment vendor. A trust-centre update dated 7 Jul 2026 describes a two-way ATS sync of candidates' LinkedIn URLs and ATS IDs: "We do not sync any CV or resume data from your ATS." — [trust.pin.com/subprocessors](https://trust.pin.com/subprocessors)
- **Outreach:** "sends it from your own Gmail or Outlook, on schedule, until they reply" and "Pin sends from your connected Gmail or Outlook account, in your name." — [pin.com](https://www.pin.com/)
- **LinkedIn steps:** A LinkedIn step in a sequence is "a task the recruiter sends from their own account." — [Pin blog](https://www.pin.com/blog/pin-linkedin-update/)
- **Contact lookup:** "Contact lookup credits (for revealing email and phone) start at 500/month." The source of the contact data is not stated. — [Pin AI sourcing](https://www.pin.com/features/ai-sourcing/)
- **LinkedIn takedown:** CEO Steve Lu's update on 16 Sep 2026 read "Pin's page and my profile are no longer on LinkedIn." In November 2026 LinkedIn "restored both accounts" after Pin "showed them we're compliant." The post was last modified 17 Nov 2026. — [Pin blog](https://www.pin.com/blog/pin-linkedin-update/). The homepage FAQ adds that LinkedIn "temporarily took down Pin's company page in September 2026" and "restored it in November 2026 after reviewing how Pin works", and that "Pin doesn't depend on LinkedIn, so the product never stopped running." — [pin.com](https://www.pin.com/)
- **ERE coverage (13 Oct 2026, David Manaster):** Pin, Gem and Neuroscale pages "have disappeared from LinkedIn." A LinkedIn spokesperson said: "LinkedIn takes action when necessary to prevent our members' information from being scraped and used without their consent." The spokesperson declined to name the policy that was violated. Pin's statement read "LinkedIn's team raised concerns about our presence on their platform." Lu said in a video: "LinkedIn doesn't get to determine who's in business or not." The article notes that LinkedIn's User Agreement prohibits "crawlers, browser plugins and add-ons" and the use of data obtained "through third parties (such as search tools or data aggregators or brokers)". — [ERE](https://www.ere.net/articles/three-recruiting-technology-companies-have-vanished-from-linkedin)
- **Competitor commentary:** A competitor blog covers the ban. — [noon.ai](https://www.noon.ai/blog/articles/445-pin-linkedin-banned)

### Inferences
- LinkedIn is the first source Pin lists, and its ATS sync is keyed on LinkedIn URLs, so LinkedIn-derived profile data is probably at the core of the 850M index. Pin is not a LinkedIn partner, so that data most likely comes from third-party aggregators or brokers, the category LinkedIn's terms name. The 850M figure sits in the range bulk vendors such as PDL, Coresignal and Crustdata advertise for global profiles, which is consistent with licensed data plus enrichment from GitHub, patents and similar sources.
- "Dozens of data sources" and "data licensors" in the privacy policy point to licensed vendors. None appears as a subprocessor, which is consistent with vendors that supply data to Pin rather than process data on its behalf.
- Unipile is an unofficial LinkedIn and email messaging API, so LinkedIn steps are probably sent through the recruiter's own LinkedIn session via Unipile.
- LinkedIn's restoration of the page doesn't establish that Pin's data practices were cleared. Only Pin has described the outcome.

### Gaps
- No named bulk data vendor or contact-enrichment vendor.
- No Pin Chrome extension found. The pages I read don't mention one.
- Pin is not shown as a LinkedIn Talent Solutions partner, and I found no evidence that it is one.
- No lawsuit found. The takedown is the only controversy I found.

## Metaview (metaview.ai)

### Takeaway
Metaview started as an interview-notes tool. It added AI sourcing in September and October 2025 and outreach in early 2026. Sourcing is described as an agent that runs web searches and also rediscovers candidates in the customer's ATS. Metaview makes no profile-count claim. Its subprocessor list names FullEnrich for contact enrichment and Kombo for ATS integrations, and it names no bulk profile database vendor.

### Cited Findings
- **Sourcing launch:** "September 2025 update: All in on AI Sourcing", dated 3 Oct 2025, describes "an AI teammate that finds candidates for you" that is "not just boolean filters on top of a database." The post gives no data source. — [Metaview blog](https://www.metaview.ai/resources/blog/september-update-ai-sourcing)
- **How search works:** "the agent kicks off a web search, scanning and evaluating candidate profiles against your exact criteria." — [metaview.ai/sourcing](https://metaview.ai/sourcing)
- **Beyond LinkedIn (4 Nov 2026):** "Metaview Sourcing can now research and find candidates without LinkedIn profiles", and "The agent searches for relevant experience and expertise across the web, rather than relying on professional profiles alone." — [Metaview blog](https://www.metaview.ai/resources/blog/november-sourcing-searches-outreach)
- **ATS rediscovery (Jan 2026):** Recruiters can "source candidates directly from your ATS with Metaview's AI sourcing agent." — [Metaview blog](https://www.metaview.ai/resources/blog/rediscover-talent-ats)
- **MCP access:** AI Sourcing is also available through MCP clients such as Claude and Cursor. — [Metaview support](https://support.metaview.ai/recruiting-platform/ai-sourcing)
- **Subprocessors (21):** AWS, Anthropic, AssemblyAI, Cartesia, Cloudflare, Datadog, ElevenLabs, Foundry Labs (E2B), **FullEnrich ("Contact enrichment for Sourcing outreach")**, Recall.ai, **Kombo.dev ("API integration with customer-selected HR/recruiting systems")**, LangChain, LiveKit, LlamaIndex, Modal, Netlify, OpenAI, Plain, Twilio (VoIP and transactional email), TypeSafe AI and WorkOS. No profile-data or search vendor is listed. — [trust.metaview.ai/subprocessors](https://trust.metaview.ai/subprocessors)
- **Certifications:** SOC 2 Type II (report "Metaview-SOC2Type2-2026.pdf"), GDPR and CCPA. — [trust.metaview.ai](https://trust.metaview.ai)
- **Outreach:** "Sequences are sent via automated email." Sequences are "Multi-step, multi-channel" with "Mailbox delegation", so users can "Send on behalf of teammates". Contact details come from the ATS where they exist; otherwise "verified emails and phone numbers" are unlocked with credits (3 per email, 10 per phone, 500 free per month). — [metaview.ai/outreach](https://metaview.ai/outreach)
- **Channels:** The 4 Nov 2026 post says sequences can run across email, LinkedIn, SMS and WhatsApp. — [Metaview blog](https://www.metaview.ai/resources/blog/november-sourcing-searches-outreach)
- **Promotion:** A banner offers "Free, unlimited candidate contact enrichments" until 31 Dec. — [metaview.ai/sourcing](https://metaview.ai/sourcing)
- **Chrome extension:** Metaview has one, but it is for interview notes and scorecards, not LinkedIn sourcing. This is based on a search summary; I didn't open the listing. — [Chrome Web Store](https://chromewebstore.google.com/detail/metaview/aomhdoacekemkclcefjpplppefjfnlka)
- **Funding:** TechRepublic reports a $60M raise on 1 Oct 2026 for agents that "source, screen and schedule", including the autonomous agent "fillmore". — [TechRepublic](https://www.techrepublic.com/fr/article/news-metaview-60m-ai-recruiting-agents/)
- **Competitor claims about Metaview:** Pin, a competitor, says Metaview launched outreach in February 2026, acquired the recruiting firm Reval in August 2026, and tripled sourcing pricing after March 2026. — [Pin blog](https://www.pin.com/blog/metaview-alternatives/)

### Inferences
- Metaview describes sourcing as agentic web search, not a licensed profile database, and it makes no profile-count claim. It most likely runs live web and search-engine queries through an agent. That would fit E2B and Modal sandboxes plus LLMs, and possibly a search API that isn't listed because it receives only queries. "Candidates without LinkedIn profiles" being presented as new in November 2026 implies that before then, results centred on LinkedIn profile URLs found through search, not a licensed database.
- Emails and phone numbers come from FullEnrich, which is confirmed as a subprocessor. FullEnrich is a waterfall aggregator that queries many contact providers, so the underlying vendors are hidden one level down.
- Sending through Twilio's transactional email plus "mailbox delegation" leaves it unclear whether mail goes out from Twilio/SendGrid or from the customer's connected mailbox. How LinkedIn steps are sent isn't documented.

### Gaps
- No search or web-data vendor is named, and there is no profile count.
- Whether outreach sends from the customer's Gmail or Outlook is not stated.
- No LinkedIn partner status found, and no LinkedIn takedown, lawsuit or controversy found.

## Cross-cutting notes

### Takeaway
None of the three names a bulk people-data vendor in its public documents. Profile vendors don't seem to appear on subprocessor lists because they supply data to the company rather than process customer data. Only Metaview names its contact-enrichment vendor (FullEnrich).

### Cited Findings
- LinkedIn has removed company pages of data and sales vendors before. In March 2025 it removed pages of tools whose Chrome extensions pulled data from LinkedIn, and Apollo and Seamless pages were also reported removed. — [Expandi](https://expandi.io/blog/is-linkedin-scraping-legal/), [Ligo Social](https://ligosocial.com/blog/linkedins-major-crackdown-on-data-scraping-apollo-and-seamless-company-pages-gone)

### Inferences
- Wrangle's "LinkedIn network sync" extension and Pin's LinkedIn-first index are the most exposed to LinkedIn enforcement. Pin has already been hit. Metaview's web-search approach plus ATS rediscovery is the least exposed.

### Gaps
- I didn't check LinkedIn's Talent Solutions partner directory directly. None of the three appears in any partner mention I found.
- I didn't search job postings for vendor names.
