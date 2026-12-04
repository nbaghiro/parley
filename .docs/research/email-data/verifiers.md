# Email verifiers

Services that check whether an address will accept mail before we send to it. Parley checks one
address at a time from the server and stores valid, invalid or risky on the candidate. Read
2026-12-02. Quotes are from the vendor's own pages.

On ordinary addresses most services claim 95% to 99% accuracy. They differ on catch-all domains,
which accept mail for any address and so can't be checked by asking the mail server. Corporate
Google Workspace and Microsoft 365 domains are often set up this way, so this matters for
candidate emails.

## Summary

| Service | Company | Certifications | Embedding | Catch-alls | Per 10,000 checks |
|---|---|---|---|---|---|
| ZeroBounce | Hertza LLC, Nevada | SOC 2 Type 2, ISO 27001 | Partner programme | Partly resolved | about $129 |
| BounceBan | Anewstip LLC, Delaware | None | Allowed for clients, with approval | Resolves 85% to 95% (claimed) | $40 |
| Clearout | Clearout Inc., subsidiary of Datacept | SOC 2 Type 2, ISO 27001 | Not addressed | Deep Verify, priced separately | about $65 |
| Reoon | Reoon Technology, Bangladesh | None | Allowed | Flagged only | $11.90 |
| MillionVerifier (current) | Southern Vector Ltd, New Zealand | Badge only | Supported as subprocessor | Flagged, refunded | about $37 |
| Emailable | Emailable LLC, New York | SOC 2 Type 2 | Wholesale programme | Flagged only | $60 |
| Bouncer | Bouncer Sp. z o.o., Poland | SOC 2 Type 1 (2023) | Not addressed | Flagged only | $60 |
| Kickbox | Ziff Davis | Inconsistent claims | Forbidden | Flagged only | $70 |
| NeverBounce | ZoomInfo | Parent holds SOC 2 | Not obtained | Flagged only | $50 |
| BriteVerify | Validity | SOC 2 Type 2 | Forbidden | Flagged only | sales only |
| Mailgun Optimize | Sinch | SOC 2 Type 2, ISO 27001 | Implied | Flagged only | about $139 |
| SendGrid validation | Twilio | Twilio's | Allowed | No catch-all field | Pro plan required |
| Verifalia | Cobisi Research, Italy | none stated | Reseller plans only | Flagged only | $49.90 |
| DeBounce | No legal entity stated | none stated | not stated | 10 credits each | not readable |
| Scrubby | Scrubby App OÜ, Estonia | none stated | | Sends real test emails | |

## Recommended

### ZeroBounce

- **Compliance.** SOC 2 Type 2 since 2022, ISO 27001, HIPAA, published DPAs, an EU endpoint
  (`api-eu.zerobounce.net`), and uploaded files deleted after 30 days. Its terms let it cache and
  store results. ([certifications](https://www.zerobounce.net/docs/about-zerobounce/certifications-and-accreditations))
- **Terms.** Standard use is "solely for its own internal business purposes", so showing results
  inside Parley needs its [Integration Partner Program](https://www.zerobounce.net/integration-partners)
  for SaaS platforms. ([terms](https://www.zerobounce.net/terms-of-use))
- **API.** `GET /v2/validate` with a 3 to 60 second timeout. Returns valid, invalid, catch-all,
  unknown, spamtrap, abuse or do_not_mail. Verify+ can reclassify some catch-alls, and AI scoring
  rates them 1 to 10 at extra cost. Unknowns are never charged.
  ([API](https://www.zerobounce.net/docs/email-validation-api-quickstart/v2-validate-emails))
- **Price.** The most expensive mainstream option. Credits bought after June 2026 expire two
  years after the last purchase.
- **Popularity.** About 1,370 G2 reviews.

### BounceBan, for catch-alls

- **Catch-alls.** Resolves them "without sending an email" and claims 85% to 95% resolved. In
  Anymail Finder's test it was right on 73.6% of contested catch-alls, with almost no unanswered
  results.
- **Terms.** Resale or making it part of our product needs written approval, but use "for your
  clients" as a processor is allowed and we may keep results. ([terms](https://bounceban.com/tos))
- **API.** The single check waits 15 seconds, then returns "verifying" to poll or receive by
  webhook. 25 requests a second. Single checks are charged even when the answer is unknown.
- **Concerns.** No certifications, a registered-agent address, no named founders, US-only
  servers, a 2022 privacy policy and an unpublished DPA. Best used only on addresses another
  verifier has marked catch-all.

### Clearout

- **Compliance.** SOC 2 Type 2, ISO 27001 and ISO 27701, a published DPA and uploads kept 30
  days. ([security](https://clearout.io/security-compliance))
- **Terms.** Silent on embedding. Needs a written OK.
- **API.** `/v2/email_verify/instant`. Deep Verify for catch-alls runs asynchronously by webhook
  at a separate price. The smallest plan allows 25 requests a minute. Unknowns are free.

### Reoon, on price

- **Terms.** The clearest of any verifier: embedding is allowed when the product's main purpose
  isn't verification, and it can act as our subprocessor for our clients.
  ([terms](https://www.reoon.com/terms-and-conditions/))
- **Concerns.** A team of up to 10 in Bangladesh, no certifications, hosting not stated, and
  catch-alls flagged only. Its quick mode marks catch-alls as valid.

## MillionVerifier (current)

- **Ownership.** Its terms, published 19 October 2026, say Southern Vector Limited of
  Christchurch, New Zealand acquired the business from GBD Software as a Service, the Hungarian
  operator. We found no public announcement.
  ([terms](https://www.millionverifier.com/policies/terms-of-service/))
- **Compliance.** A "SOC 2 Controls" badge but no attestation. Data may be processed in New
  Zealand, Hungary, the EEA, the US and elsewhere. About 40 subprocessors, including proxy
  networks such as Webshare and GloryCloud of Hong Kong.
  ([subprocessors](https://www.millionverifier.com/service-providers-recipients-and-subprocessors/))
- **In its favour.** A published DPA that covers acting as a subprocessor for our clients, files
  deleted within 30 days, addresses cached for up to 7 days, credits that never expire, and terms
  that say submitted addresses don't need to have opted in.
  ([DPA](https://www.millionverifier.com/policies/data-processing-agreement/))
- **Catch-alls.** Not resolved, with refunds described as goodwill. In Anymail Finder's test it
  gave no verdict on 59.6% and was right on 18.9%.

## Ruled out for sourced candidates

- **Kickbox** forbids verifying addresses "obtained from a third party or obtained indirectly
  without the recipients' knowledge and consent".
  ([terms](https://docs.kickbox.com/v2.0/docs/terms-of-service))
- **Emailable** forbids lists "collected from the Internet" and using any other verifier.
  ([terms](https://emailable.com/terms-of-service/))
- **NeverBounce** says not to use single verification on an existing database one by one.
  ([guidelines](https://developers.neverbounce.com/reference/usage-guidelines)) Its owner,
  ZoomInfo, settled right-of-publicity class actions for about $29.5M in 2024.
- **BriteVerify** forbids making the service available to any third party for a fee.
- **Scrubby** resolves catch-alls by sending real blank emails, which candidates would receive.
- **DeBounce** names no legal entity, address or governing law.

## Benchmarks

- [Anymail Finder, September 2026](https://anymailfinder.com/blog/email-verifier-benchmark):
  8,000 catch-all and greylisted addresses. Anymail Finder 81.3%, BounceBan 73.6%, ZeroBounce
  60.6%, MillionVerifier 18.9%, NeverBounce 3.0%. Run by a competitor that placed itself first,
  with the dataset published.
- [ZeroBounce, July 2026](https://www.zerobounce.net/benchmark): vendor-run, claims 98%.
- Instantly's January 2026 comparison has no methodology and is left out.

The useful test is our own: a few hundred real candidate addresses through two or three
finalists, compared against actual bounces.
