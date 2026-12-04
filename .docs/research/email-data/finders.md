# Email finders

Services that find a person's work email from their name and company, or from a LinkedIn URL.
Read 2026-12-02. Quotes are from the vendor's own pages. Prices are at 5,000 to 20,000 lookups a
month, per email found.

## Summary

| Service | Company | Embedding in standard terms | LinkedIn URL input | Price per email found |
|---|---|---|---|---|
| LeadMagic | Lead Magic Corporation, Massachusetts | Allowed | Yes | 2¢ to 1.25¢ |
| Anymail Finder | AMF Internet Services Ltd, England, since 2015 | Allowed | Yes, being phased out | about 1.3¢ to 2¢ |
| Hunter | Hunter Web Services, Delaware, since 2015 | Not addressed | Yes | 1¢ to 1.5¢ |
| Icypeas | French company | Allowed, with sublicence rights | Yes | about 0.9¢ |
| Findymail (current) | Peanuts SaaS Studio, France | Contradictory | Yes | about 2¢ |
| Prospeo | Defastra Tech Inc., Ontario | Internal use only | Yes | 1.7¢ to 2.5¢ |
| Dropcontact | Dropcontact SAS, France | Resale forbidden | Yes, Growth plan | not readable |
| Enrow | Schrute Farms SARL, Paris, 2023 | Custom plan only | not stated | about 0.87¢ |
| Snov.io | Snovio Inc., Delaware | Forbidden without consent | not stated | about 1¢ |
| Tomba | Tomba Technology, Delaware | Internal use only | not stated | not stated |
| RocketReach | Washington | Forbidden without consent | Yes | per seat |
| ContactOut | ContactOut Limited, Hong Kong | API pricing private | Yes | not public |
| Wiza | | Internal use only | Yes | by quote |
| FullEnrich, BetterContact, Clay | Waterfalls over several finders | Internal use only | Yes | 3.5¢ to 5.8¢ |

## Recommended

### LeadMagic

- **Terms.** §7.3 allows "selling, reselling, licensing, sharing, redistributing, displaying, or
  embedding delivered results in your products and services" on self-serve plans, with no
  separate agreement. Only resale of raw search access is excluded.
  ([terms](https://leadmagic.io/terms))
- **Data.** The privacy policy lists public social and professional network profiles, data
  partners, and "web scraping of publicly available business information".
  ([privacy](https://leadmagic.io/privacy))
- **API.** `POST /v1/people/email-finder` by name and domain, and `POST
  /v1/people/b2b-profile-email` by LinkedIn URL. 300 to 1,500 requests a minute by plan.
  ([OpenAPI](https://leadmagic.io/openapi.json))
- **Price.** $99 for 5,000 credits up to $849 for 100,000 a month, "charged only when we return a
  result". ([pricing](https://leadmagic.io/pricing))
- **Concerns.** A small Boston team. Its sources include scraping, so we should ask how the
  LinkedIn endpoint works.

### Anymail Finder

- **Terms.** The acceptable use policy allows customers to "build products and integrations on
  our API for their own users" and to keep results in their own database. Standalone data resale
  is excluded, and keys must be used from a server.
  ([AUP](https://anymailfinder.com/legal/acceptable-use-policy))
- **Data.** Sources aren't described. Its terms say a found or confirmed result may be returned
  to other customers, so it builds its database from searches.
  ([terms](https://anymailfinder.com/legal/terms-of-service))
- **API.** A LinkedIn URL endpoint exists but will be replaced by Find Person Email. No rate
  limits. Since 5 October 2026 it never returns risky emails. Repeats within 30 days are free.
- **Price.** Monthly plans from $149 for 5,000 to $799 for 100,000, about 1.3¢ on the yearly
  plan. Charged only for valid emails. ([pricing](https://anymailfinder.com/pricing))
- **Concerns.** Reusing results across customers needs a line in our privacy notice.

### Hunter

- **Data.** The clearest provenance in the category. It crawls public pages, following
  robots.txt, and infers addresses from patterns, and labels which method produced each one. It
  has a legitimate interest assessment and a DPIA, removes profiles within three months of their
  disappearing from the source, and lets anyone delete their address for good at hunter.io/claim.
  ([privacy](https://hunter.io/privacy-policy))
- **Terms.** Silent on embedding, and it forbids building "a similar or competitive service"
  without consent. Needs written confirmation. ([terms](https://hunter.io/terms-of-service))
- **API.** Email Finder takes a `linkedin_handle` and returns a score, `accept_all`, a
  verification status and sources. 15 requests a second.
  ([API](https://hunter.io/api-documentation/v2))
- **Price.** $149 a month for 10,000 credits, $299 for 25,000. No charge when nothing is found.
- **Popularity.** About 650 G2 reviews, and part of Clay's work-email waterfall.

### Icypeas

- **Terms.** Grants "a non-exclusive, worldwide right to use, reproduce, distribute, sublicense,
  and resell" its output, including inside our product.
  ([terms](https://www.icypeas.com/legal/terms-of-service))
- **Data.** Collected "from open sources", with employee and company profiles from a provider
  called Avanteer. It also sells a profile scraper, which raises the LinkedIn question.
  ([GDPR](https://www.icypeas.com/legal/gdpr-statement))
- **Price.** $89 a month for 10,000 credits, charged only when found, with catch-all
  verification included. Hosted in France.

## Findymail (current)

- **Company.** Peanuts SaaS Studio, Capinghem, France, founded 2022 by Valentin Wallyn, about 10
  people. No lawsuits, regulator actions or breaches found.
- **Data.** Its GDPR page says only that it processes "available online data". The privacy
  policy, last updated January 2023, doesn't describe sources. The Chrome extension is built
  around LinkedIn and Sales Navigator. ([GDPR](https://www.findymail.com/gdpr/))
- **DPA.** Calls Findymail a processor and makes the customer responsible for how the personal
  data was acquired, which doesn't fit a vendor that supplies the data.
  ([DPA](https://www.findymail.com/dpa/))
- **Terms conflict.** The pricing FAQ says credit plans suit customers who "embed it in your own
  product". The acceptable use policy forbids use "for the benefit of a third party", and the
  terms forbid distributing the service.
- **API and price.** Name and LinkedIn URL lookups at one credit each, only when found. $99 a
  month for 5,000. ([API docs](https://app.findymail.com/docs/))

Staying would need a credit plan and a signed addendum that permits our use.

## Not suitable without a negotiated agreement

- **Prospeo.** Output only for internal use, with partnerships by email. Its DPA makes Prospeo
  an independent controller of data we send it, which would feed our candidates into its
  dataset. ([terms](https://www.prospeo.io/terms-of-service), [DPA](https://prospeo.io/dpa))
- **Dropcontact.** Says it keeps no database and discards data after processing, and that a CNIL
  audit closed in 2020 without sanction. Both are its own statements. Resale is forbidden.
  ([storage](https://www.dropcontact.com/help/do-we-store-your-data))
- **Enrow.** Embedding goes through its Custom plan with a written agreement, and it forbids
  building a waterfall tool. ([resellers](https://www.enrow.io/en/solutions/api-resellers))
- **Snov.io, Tomba, RocketReach, Wiza.** Internal use only, or resale forbidden without consent.
- **ContactOut.** Its terms take a perpetual right to sublicense any data we submit to it.
  ([terms](https://contactout.com/terms))
- **FullEnrich, BetterContact, Clay.** Waterfalls over several finders. All limit use to the
  customer's own team and cost more per email than going direct.

## Legal context

- [CNIL fines Kaspr €240,000](https://www.cnil.fr/en/data-scraping-kaspr-fined-eu240000),
  December 2024, for collecting LinkedIn contact details through a Chrome extension, five-year
  retention and vague answers about sources.
- [LinkedIn wins against Proxycurl](https://news.linkedin.com/2025/LinkedInWinsLegalBattleToProtectMemberData),
  2025, ending in a permanent injunction and deletion of LinkedIn data.
- [LinkedIn sues ProAPIs](https://www.scworld.com/brief/proapis-sued-by-linkedin-over-alleged-massive-data-scraping-operation),
  October 2025.
