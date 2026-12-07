# How recruiting and outreach products use Apollo (research notes, 7 December 2026)

Scope: how recruiting products, and the enrichment and outreach tools recruiters use beside
them, connect to Apollo.io. These notes extend `apollo.md` in this folder and feed the "How
competitors use Apollo" section of `.docs/apollo.md`. Already known and not repeated here:
Apollo's Data Reseller Program and "Reseller" key type, the OAuth partner route for mutual
customers, Firecrawl as a confirmed reseller, Clay's bring-your-own-account Apollo actions, and
the internal-use-only standard API terms.

Each product is put in one of five buckets:

- **(a) BYO key:** the user pastes their own Apollo API key.
- **(b) OAuth or marketplace app:** the user authorises their own Apollo account, usually through
  an app listed in Apollo's marketplace.
- **(c) Embedded:** Apollo data on the product's own account (reseller, licence or enrichment
  waterfall), so the user needs no Apollo account.
- **(d) Sync or export only:** contacts move between the product and the user's Apollo account,
  often through Zapier-style middleware.
- **(e) None found.**

Labels: **[Confirmed]** is the product's or Apollo's own page. **[Third party]** is a review
site, blog or competitor. **[Inference]** is my reading. "Not found" means I searched the
product's site, help centre and the main automation directories and found nothing; it doesn't
prove there is no relationship.

About 60 searches and fetches. Apollo's knowledge base (knowledge.apollo.io) and G2 returned 403
to the fetch tool, so anything from them comes from search snippets and is marked. Several ATS
integration directories render with JavaScript, so a missing Apollo listing there is weak
evidence.

---

## 1. Summary

No recruiting product I checked names Apollo as an embedded data source. Every recruiting product
that touches Apollo does it on the recruiter's own Apollo account: a marketplace app (Recruitly),
an account connection (iSmartRecruit), a discount on Apollo's own plans (Paraform), Apollo's
own ATS connector (Greenhouse), or Zapier-style automations (Ashby, Lever, Gem, hireEZ, Recruit
CRM, Crelate, Manatal). The AI sourcing products (Juicebox, Pin, Wrangle, Metaview, SeekOut,
Findem, Loxo, Weekday, Kula) don't mention Apollo at all.

The embedded cases I found are outside recruiting. Salesforce's Hunter agent gives Salesforce
customers Apollo data "without a separate Apollo subscription" (15 September 2026), and Popl
names Apollo as "a key data source for Popl's enrichment engine" (13 October 2026). With
Firecrawl, that makes three confirmed embedded arrangements, all negotiated deals. Apollo's own
2026 guidance says exposing data to non-Apollo users needs a "Custom contract" and to "Contact
Apollo before building".

Among waterfall tools, only FullEnrich is said to use Apollo on its own account, and I could
confirm that only from search snippets of FullEnrich pages, not from a page I could read.
BetterContact's published provider list (20 September 2026) does not include Apollo. The flow
also runs the other way: Wiza and ContactOut are providers inside Apollo's own waterfall.

## 2. Recruiting products

| Product | Bucket | Evidence |
|---|---|---|
| Recruitly | (b) | Apollo marketplace listing; "You need an active Apollo.io subscription" |
| iSmartRecruit | (b) | "you'll need to connect your Apollo account" |
| Paraform | (d) | Partner page with 25% off Apollo plans; recruiters use their own Apollo |
| Greenhouse | (d) | Apollo-built connector using a Greenhouse Harvest key |
| Ashby, Lever, Gem, hireEZ, Recruit CRM, Crelate, Manatal | (d) | Zapier, Relay, Pipedream, Integrately only |
| Bullhorn | (e) | No marketplace listing found |
| Juicebox (and Fetcher) | (e) | Not in its integration list or subprocessors |
| Pin, Wrangle, SeekOut, Findem, Loxo, Weekday, Kula | (e) | No mention found |
| Metaview | (e) direct | Contact data via FullEnrich (subprocessor); see section 3 |

### Recruitly (UK recruitment CRM)

- [Confirmed] Listed in Apollo's integrations marketplace as a partner-built app. The listing
  covers moving Apollo leads into Recruitly, bulk enrichment of candidate and client records
  (Apollo "automatically fills in the missing information", such as phone numbers, LinkedIn
  profiles or email addresses), and "Sourcing candidates in Apollo and moving them into Recruitly". [Apollo
  marketplace: Recruitly](https://www.apollo.io/product/integrations/partner/recruitly)
- [Confirmed] Recruitly's own page: "You need an active Apollo.io subscription to use their data
  through Recruitly", and team members use it "each according to their own Apollo access level".
  No date on the page. [Recruitly: Apollo integration](https://recruitly.io/features/apollo-integration)
- [Confirmed] Setup: create an Apollo account, click "Install" in Recruitly's Integrations
  Settings, then "Authorize" on a terms page. No API key is mentioned. No publication date.
  [Recruitly help: Install & Activate Apollo](https://help.recruitly.io/kb/article/36/install--activate-apollo)
- [Inference] The "Authorize" step and the marketplace listing match Apollo's OAuth partner
  route, so this is the mutual-customer model, not a reseller arrangement.

This is the only recruiting product I found listed in Apollo's marketplace. The marketplace has
a "Recruiting" category, but its listing is paginated with JavaScript, so I couldn't see every
entry.

### iSmartRecruit

- [Confirmed, via search snippet] Its Apollo guide says "you'll need to connect your Apollo
  account with iSmartRecruit" so candidates and leads can go into Apollo sequences. [iSmartRecruit
  help: Apollo integration](https://help.ismartrecruit.com/integration-with-ismartrecruit/apollo-integration);
  [iSmartRecruit: Apollo](https://ismartrecruit.com/integration/other/apollo)

### Paraform

- [Confirmed] "We've partnered with Apollo.io to accelerate your recruiting", "it only takes a
  few clicks to source and send a candidate to a role you're recruiting for", and "Paraform
  recruiters qualify for 25% off Apollo.io's annual plans." No date other than the © 2026
  footer. [Paraform: Apollo partner page](https://www.paraform.com/partners/apollo)
- [Confirmed] Paraform's help centre describes its own Chrome extension on LinkedIn and LinkedIn
  Recruiter for sourcing and submitting, and has no Apollo article. [Paraform Chrome extension](https://www.paraform.com/help/article/chrome-extension)
- [Inference] A discount on Apollo's annual plans means each recruiter buys their own Apollo
  seat. Paraform does not appear to carry Apollo data on its own account.

### Greenhouse

- [Confirmed, via search snippet; the article returned 403] Apollo's help article "Integrate
  Greenhouse with Apollo" describes pushing Apollo contacts into Greenhouse and "deploying your
  Greenhouse candidates into your Apollo sequences". It needs admin rights in both products, a
  Greenhouse Harvest API key, and is "available on certain Apollo plans". [Apollo KB: Greenhouse](https://knowledge.apollo.io/hc/en-us/articles/13396898202765-Integrate-Greenhouse-with-Apollo)
- [Confirmed] I found no Apollo entry in Greenhouse's own partner directory. [Greenhouse integrations](https://integrations.greenhouse.com/partners/apollo)
- This is Apollo's connector on the user's Apollo account, so (d).

### Ashby, Lever, Gem, hireEZ, Recruit CRM, Crelate, Manatal, Kula

- [Confirmed] Only third-party automations connect these to Apollo: Zapier (Ashby, hireEZ, Recruit
  CRM, Crelate, Manatal), Relay.app (Ashby, Lever), Pipedream (Gem, Recruit CRM), Integrately and
  viaSocket (Recruit CRM), Flozic (Manatal). Typical recipes are "Add new Apollo contacts to
  Recruit CRM", "Create new Crelate contacts from new Apollo contacts" and adding Gem candidates
  to an Apollo sequence. All run on the user's own Apollo connection.
  [Zapier: Apollo + Ashby](https://zapier.com/apps/apollo/integrations/ashby);
  [Relay: Apollo + Lever](https://www.relay.app/apps/apollo/integrations/lever);
  [Pipedream: Apollo + Gem](https://pipedream.com/apps/apollo-io/integrations/gem);
  [Zapier: Apollo + hireEZ](https://zapier.com/apps/apollo/integrations/hireez);
  [Zapier: Recruit CRM + Apollo](https://zapier.com/apps/recruitcrm/integrations/apollo);
  [Zapier: Apollo + Crelate](https://zapier.com/apps/apollo/integrations/crelate/1678842/create-new-crelate-contacts-from-new-apollo-contacts);
  [Zapier: Manatal](https://zapier.com/apps/manatal/integrations)
- [Confirmed] Gem's help centre says its default email search uses "primary data providers" and
  premium email finding adds "additional data sources" and a research team, without naming any.
  [Gem: No emails found](https://help.gem.com/external/no-emails-found)
- Kula: no Apollo connection found, not even through Zapier.

### Bullhorn

- No Apollo listing found in the Bullhorn Marketplace or by search. Bullhorn says partners "must
  contract directly with Bullhorn for API and platform access". [Bullhorn Marketplace](https://www.bullhorn.com/marketplace/partner-engagement-hub/)

### Juicebox and Fetcher

- [Confirmed] Juicebox's integrations page lists 100+ ATSs, Salesforce, HubSpot and Affinity, and
  no Apollo. It doesn't name its contact-data providers. [Juicebox integrations](https://docs.juicebox.ai/integrations)
- [Confirmed, from `ai_native_sourcers.md`] Juicebox's 24 subprocessors include no people-data
  vendor, Apollo included. Fetcher's assets were bought by Juicebox in October 2026 and its
  platform retired on 16 October.

### Pin, Wrangle, Metaview, SeekOut, Findem, Loxo, Weekday

- [Confirmed] Pin "partners with dozens of data providers" without naming them; its blog treats
  Apollo as a competing profile-data API "from $49/mo". Its llms-full.txt has no mention of Apollo.
  [Pin: profile data APIs](https://www.pin.com/blog/profile-data-apis/)
- [Confirmed] Metaview's outreach page says "We provide verified emails and phone numbers" and
  names no provider; its subprocessor list names FullEnrich for "Contact enrichment for Sourcing
  outreach" (from `wrangle_pin_metaview.md`). [Metaview outreach](https://metaview.ai/outreach)
- [Confirmed] Loxo says it uses "proprietary technology and a network of commercial data
  partnerships", naming none. [Loxo contact finder](https://www.loxo.co/ai-agents/contact-info-finding-agent)
- Wrangle, SeekOut, Findem, Weekday: no Apollo mention in their sites, help centres, or the
  automation directories. hireEZ's only link is the Zapier one above.

## 3. Enrichment and outreach tools

| Product | Bucket | Evidence |
|---|---|---|
| Clay | (a) | All 14 Apollo actions "Bring Your Own Account Required" |
| Zapier | (b) | Listed in Apollo's marketplace; user connects their Apollo account |
| HubSpot, Salesforce | (d) | Apollo-built CRM syncs, "Built by Apollo" |
| Salesforce Hunter | (c) | Apollo data "without a separate Apollo subscription" (15 Sep 2026) |
| Persana | (d) | "Add Leads to Apollo Sequences" |
| Lemlist, Instantly, Smartlead | (d) | Push contacts from Apollo into campaigns |
| FullEnrich | (c), unconfirmed | Snippets of its pages name Apollo in its waterfall |
| BetterContact | (e) | Not on its provider list (20 Sep 2026) |
| Wiza | Reverse | Wiza is a provider inside Apollo's waterfall |
| Popl (events, not recruiting) | (c) | "a key data source for Popl's enrichment engine" (13 Oct 2026) |

### Clay

- [Confirmed] All 14 Apollo actions on Clay's integration page are labelled "Bring Your Own
  Account Required", including "Enrich Person" and "Find People". [Clay: Apollo](https://www.clay.com/integrations/data-provider/apollo-io)
- [Confirmed] Clay's waterfall page still lists Apollo among the providers it checks for work
  emails ("Prospeo, DropContact, Datagma, Hunter, PeopleDataLabs, Nimbler, Apollo, Lusha, Snov").
  [Clay waterfall enrichment](https://www.clay.com/waterfall-enrichment)
- [Third party] Clay community staff: Apollo enrichment needs your own Apollo key, and own-key
  enrichments use 0 Clay credits. [Clay community](https://community.clay.com/x/support/lzoohplucq2i/apolloio-enrichment-using-clay-credits-faq)
- [Inference] Apollo can appear in a Clay waterfall only when the user has connected their own
  Apollo key. Clay is the clearest sign that even the largest enrichment platform did not get, or
  did not take, resale rights for Apollo.

### Zapier, HubSpot, Salesforce

- [Confirmed] Apollo's marketplace has partner pages for Zapier, HubSpot and Salesforce. The
  Salesforce integration is "Built by Apollo", a two-way sync that can "Update and fill in missing
  contact and account fields in Salesforce", with a link to its AgentExchange listing. All three
  run on the user's Apollo account. [Apollo: Salesforce](https://www.apollo.io/product/integrations/partner/salesforce);
  [Apollo: Zapier](https://www.apollo.io/product/integrations/partner/zapier);
  [Apollo: HubSpot](https://www.apollo.io/product/integrations/partner/hubspot)
- [Confirmed] **Salesforce Hunter is an embedded arrangement.** Apollo's announcement (15
  September 2026) says Salesforce customers can reach Apollo's network "even if they are not
  Apollo customers", and Salesforce's Rohan Punamia says Hunter brings Apollo in "without a
  separate Apollo subscription to manage". The integration is "built specifically for
  Salesforce's Hunter" and separate from the AgentExchange listing. "Mutual Apollo and Salesforce
  customers will be able to use Apollo as a data vendor by connecting their existing Apollo
  account." No terms or pricing are given. [Apollo announcement](https://www.apollo.io/newsroom/announcements/apollo-named-flagship-data-partner-for-hunter-salesforces-new-outbound-sales-agent)

### Persana

- [Confirmed] Persana's integrations page lists Apollo.io as "Add Leads to Apollo Sequences".
  Its enrichment providers listed there include ContactOut, Datagma, Icypeas, LeadMagic and
  Prospeo, not Apollo. The site also carries a "We're joining forces with Rox" banner, undated.
  [Persana integrations](https://www.persana.ai/integrations)

### Lemlist, Instantly, Smartlead

- [Confirmed] Instantly has an Apollo marketplace app to "Import targeted contacts to fuel
  outbound campaigns with enriched leads", and a help article on exporting Apollo lists as CSV.
  [Instantly help: build lead lists with Apollo](https://help.instantly.ai/en/articles/9245047-how-to-build-lead-lists-with-apollo-io)
- [Third party] Apollo has a native Lemlist push under Settings > Integrations using the Lemlist
  key. Smartlead has no native integration; automation tools connect them.
  [Modern Inbound: Apollo + Lemlist](https://moderninbound.com/blog/apollo-lemlist-integration-guide);
  [Relay: Apollo + Smartlead](https://www.relay.app/apps/apollo/integrations/smartlead-ai)
- All three are (d): the user's Apollo contacts go into the sequencer's campaigns.

### FullEnrich

- [Third party, unconfirmed] Search snippets of FullEnrich's own pages say its waterfall
  "dynamically prioritizes providers based on the lead's location", with Apollo first for US
  contacts, and that its network includes "Apollo, Lusha, and ZoomInfo data". The FAQ page that
  carried the first quote now returns 410, and the second page (dated 2 June 2026) did not show
  the sentence when I read it. [FullEnrich: Apollo alternatives](https://fullenrich.com/content/apollo-alternatives)
- [Confirmed] FullEnrich's 23 September 2026 article on Apollo's waterfall lists the 17 data
  providers and 3 validators inside Apollo, and FullEnrich is not among them. [FullEnrich: Apollo waterfall enrichment](https://fullenrich.com/content/apollo-waterfall-enrichment)
- [Confirmed, from `apollo.md`] Firecrawl's 1 October 2026 post lists Apollo and FullEnrich as
  separate providers in its people pack, called with "your Firecrawl key".
- [Inference] If FullEnrich does query Apollo on its own account, it is the one waterfall vendor
  doing so, and it would reach Metaview's users one level down. FullEnrich publishes no provider
  list or Apollo terms, so this needs a direct question if it matters.

### BetterContact

- [Confirmed] Its "Trusted Data Providers" page (last updated 20 September 2026) lists 20
  providers: Enrow, Icypeas, Hunter, Datagma, Trestle, Forager, SocieteInfo, AnymailFinder,
  RocketReach, FinalScout, PeopleDataLabs, Snov, Kendo, Smarte, UseBouncer, Wiza, Cleon1, Pipl,
  Leadmagic and Zerobounce. Apollo is not on it. [BetterContact providers](https://bettercontact.rocks/trusted-data-providers/)
- [Third party] An older review quoted support as naming Apollo among its sources. The current
  list supersedes it.

### Wiza and Apollo's own waterfall

- [Confirmed] "Wiza's industry-leading database is now part of Apollo's Waterfall Enrichment".
  [Apollo marketplace: Wiza](https://www.apollo.io/product/integrations/partner/wiza)
- [Third party] FullEnrich lists Apollo's waterfall sources as Bytemine, ClearoutPhone,
  ContactOut, Datagma, Dropcontact, Findymail, Global Database, Hunter.io, Icypeas, LeadMagic,
  Limadata, Prospeo, SMARTe, Swordfish.ai, Trestle, upcell and Wiza, plus Bouncer, Enrichley and
  ZeroBounce as validators. Some can be run on the user's own subscription, and the list is
  closed. [FullEnrich: Apollo waterfall enrichment](https://fullenrich.com/content/apollo-waterfall-enrichment)
- [Confirmed] Apollo's API waterfall runs "through the data sources configured for your team",
  and "Other data sources may consume credits for a lookup even when they don't find an email
  address or phone number" (updatedAt 17 November 2026). [Apollo docs: waterfall](https://docs.apollo.io/docs/enrich-phone-and-email-using-data-waterfall)

### Popl (event lead capture, the closest non-recruiting embedded case)

- [Confirmed] "The agreement establishes Apollo as a key data source for Popl's enrichment
  engine", "Popl draws on 20+ hand-picked data partners, including Apollo", and "Apollo plays a
  primary role in the enrichment waterfall". Dated 13 October 2026 on Popl's page; trade press
  carried it earlier. The post doesn't say whether Popl customers need Apollo accounts.
  [Popl announcement](https://popl.co/blogs/all/popl-and-apollo-io-join-forces-to-power-the-data-layer-of-in-person-events)
- [Inference] Popl is the closest public example of what Parley would be: a product that runs
  Apollo as one step of its own enrichment waterfall for its customers.

## 4. Apollo's own partner pages

- [Confirmed] Apollo's technology partners page offers "Data Licensing Partners": "Use our API to
  uplevel your platform and give your users access to our vast database. See if you qualify by
  applying below (restrictions may apply)." No partners are named. A search snippet of the same
  page says partners can offer the data to their users, "Apollo user or not". [Apollo technology partners](https://apollo.io/partners/technology)
- [Confirmed] Apollo's guide on using its API in your own application (13 November 2026) has a
  table where "Exposing data to non-Apollo users" and "Reselling or redistributing contact data"
  both need a "Custom contract", with the action "Contact Apollo before building". It names the
  Salesforce Hunter deal as "a negotiated agreement, not something ordinary API access grants".
  [Apollo insights](https://www.apollo.io/insights/how-can-i-use-the-apollo-api-as-a-data-source-for-my-own-application)
- No page lists Apollo's data reseller partners. Firecrawl, Salesforce Hunter and Popl are the
  only arrangements I could confirm, each from its own announcement or terms.

## 5. How recruiters use Apollo directly

- [Confirmed, vendor] Apollo's 2022 recruiting posts pitch saved searches, sequences, CSV
  enrichment and the LinkedIn Chrome extension for sourcing, and say Personal Emails let
  "hiring managers, recruiters, sourcers, founders, and more" reach candidates, with "a
  contact's business and personal email with only a single email credit" (7 July 2022).
  [Apollo blog, 7 Nov 2022](https://www.apollo.io/blog/tips-for-recruitment-sourcing-in-apollo);
  [Apollo magazine, 7 Jul 2022](https://www.apollo.io/magazine/source-candidates-with-personal-emails-for-a-stronger-talent-pipeline)
- [Confirmed, vendor] Apollo's December 2025 release notes added education filters, described as
  "ideal for persona-based targeting, recruiting workflows". (Search snippet; the KB returns 403.)
  [Apollo release notes 2025](https://knowledge.apollo.io/hc/en-us/articles/34072157047309-Release-Notes-2025)
- [Confirmed, vendor] Apollo's own 22 June 2026 comparison lists Apollo's email focus as
  "Work/professional" and says "According to sourcing community feedback on Reddit, ContactOut is
  recognized as the leader specifically for personal email coverage." It names recruiters as the
  main legitimate use for personal emails and warns that "Sending unsolicited commercial email to
  personal addresses carries real legal risk." [Apollo insights: personal email software](https://www.apollo.io/insights/best-software-for-discovering-personal-email-addresses)
- [Third party] Reviews from recruiters (via search snippets; G2 returned 403) describe Apollo as
  a sourcing and sequencing hub for UK staffing, physicians and manufacturing candidates. One HR
  operations reviewer notes missing "HR-focused integrations" and audit logs. General reviews
  report bounced "verified" emails and weaker accuracy outside the US and in niche industries.
  [G2: Apollo reviews](https://www.g2.com/products/apollo-io/reviews)
- [Third party] A Fetcher review calls Apollo "a sales prospecting tool that does sourcing", cheap
  but without recruiting workflows or ATS depth. [Makerstack](https://makerstack.co/reviews/fetcher-review/)
- I found no measurement of Apollo's coverage of software engineers, and no r/recruiting thread
  the search tools could return. Apollo's own recruiter job posts list LinkedIn Recruiter and Gem
  as their sourcing tools (search snippets; the posts have since closed).

## 6. Inference for Parley

- The recruiting market has settled on bring-your-own Apollo. No recruiting product I found
  resells Apollo data, and the one with the deepest Apollo tie (Recruitly) requires each customer
  to hold an Apollo subscription.
- Embedded Apollo exists, but only as negotiated deals (Firecrawl, Salesforce Hunter, Popl). That
  supports what `apollo.md` already says: the Data Reseller Program is the only route to platform
  use, and it is a real programme with live partners.
- Clay keeps Apollo bring-your-own, and BetterContact leaves Apollo out. That suggests Apollo's
  reseller terms or prices don't suit high-volume waterfall resale, or that Apollo avoids
  supplying direct competitors. I have no source for either reason.
- Firecrawl is the one route to Apollo data on a platform key without signing with Apollo
  directly, and it passes Apollo's ToS through to each end customer (see `apollo.md`).

## Gaps

- Whether FullEnrich queries Apollo on its own account; its provider list isn't public.
- Juicebox, Pin, Wrangle, Gem, hireEZ and SeekOut don't name their contact-data vendors, so an
  indirect Apollo source through an aggregator can't be ruled out.
- Full contents of Apollo's "Recruiting" marketplace category (paginated client-side).
- Any measurement of Apollo's coverage of engineers or of Canada.
