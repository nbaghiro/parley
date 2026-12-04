# Clay as a backend

Whether Parley could call Clay from its server to find emails, and how Wrangle appears to do it.
Researched 2026-12-02 from Clay's developer docs, Clay University, its terms and Wrangle's DPA and
OpenAPI spec. Statements marked as inference are ours, not Clay's or Wrangle's.

## Clay's API

Clay launched a public API and CLI on 9 July 2026, available on every plan, including Free.
([announcement](https://community.clay.com/x/announcements/msg_AOMXLxnE9dgA/introducing-clays-api-and-cli-build-and-run-workfl),
[using Clay as an API](https://university.clay.com/docs/using-clay-as-an-api))

- **Base and auth.** `https://api.clay.com/public/v0` with a `clay-api-key` header, tied to a user
  and workspace and kept on the server.
  ([auth](https://developers.clay.com/public-api/authentication.md))
- **Routines.** The unit of work. A routine is one of:
  - a Clay-managed function, such as finding a work email or phone number;
  - a custom function built in the Clay UI, such as our own email waterfall, with "API access"
    switched on;
  - a workflow, in alpha and built from the CLI.
  ([managed functions](https://developers.clay.com/routines/clay-managed-functions.md),
  [custom functions](https://developers.clay.com/routines/custom-functions.md))
- **Running one.** `POST /routines/{id}/run` takes 1 to 100 items and returns 202 with a run id.
  `GET /routines/run/{id}/results` returns progress until the run finishes, then the results, each
  with its own status. Larger jobs upload JSONL through a batch endpoint. There's no synchronous
  call. ([OpenAPI](https://developers.clay.com/openapi.json),
  [routines API](https://developers.clay.com/routines/api.md))
- **Callbacks.** A run can name a webhook, which Clay calls when it finishes, signed with
  HMAC-SHA256 in `X-Clay-Signature`. Clay says delivery isn't guaranteed, so we'd poll as well.
  ([webhooks](https://developers.clay.com/public-api/webhooks.md))
- **Limits.** 300 requests a minute per workspace, shared across keys, with 429 and `Retry-After`
  beyond that. Higher limits on request. Latency isn't published.
  ([rate limits](https://developers.clay.com/public-api/rate-limits.md))
- **Other endpoints.** People and company search, credit balance, and table queries on Enterprise.

The older route still works: push rows into a table through an inbound webhook (50,000
submissions per source, lifted by passthrough tables on Enterprise) and send results back with
the HTTP API column on Growth. ([webhook guide](https://university.clay.com/docs/webhook-integration-guide))

## Pricing

Since March 2026 Clay charges Data Credits for data, from $0.05 each, and Actions for
orchestration, under $0.01 each. A waterfall step that returns data costs credits plus one action;
a waterfall that finds nothing costs nothing. With our own provider keys the data credit falls
away and only the action is charged.
([pricing post](https://www.clay.com/blog/introducing-clays-new-pricing),
[plans](https://university.clay.com/docs/plans-and-billing))

| Plan | Price | Data Credits | Actions |
|---|---|---|---|
| Free | $0 | 100 | 500 |
| Launch | $185 a month | 2,500 | 15,000 |
| Growth | $495 a month | 6,000 | 40,000 |
| Enterprise | Custom | 100,000+ | |

A third-party review puts a three-provider email waterfall at 4 to 8 credits, about $0.20 to
$0.40 per email found at list price. Clay doesn't publish a figure.

## Terms

The standard terms limit use to "Customer's internal business purposes" and forbid using the
service "for the benefit of a third-party" (§2.2(c)) or offering its data as a standalone product
(§2.2(e)). Finding emails for our customers falls outside that, so we'd need an Enterprise order
or separate agreement that permits it. Clay's partner programme covers agencies and data
providers that plug into Clay, and there's no public embedding or OEM programme.
([terms](https://www.clay.com/legal/terms-of-service),
[partner programme](https://www.clay.com/blog/announcing-the-clay-partner-program))

## How Wrangle uses it

Wrangle mentions Clay in one place: its DPA lists "Clay Labs Inc." for "contact enrichment where
enabled", receiving candidate identifiers, contact details and enrichment results. "RapidAPI and
selected RapidAPI providers" are listed separately for profile enrichment. There's no Clay
integration for customers, no case study and no public statement from Wrangle.
([DPA](https://wrangle.ai/legal/data-processing-addendum))

Wrangle's own email API is `POST /api/developers/enrich/email`. It takes up to 100 LinkedIn URLs
or person ids, charges 5 credits per person (cache hits included), refunds when no email is found,
and answers synchronously with statuses that include `timeout` and `rate_limited`. Its errors
mention a "provider" rate limit and a failed "enrichment provider", and it keys a cache on the
person's current company. ([OpenAPI](https://wrangle.ai/openapi.json))

Our reading, which Wrangle hasn't confirmed:

- **Wrangle holds the Clay account.** Customers can't connect their own Clay workspace, and Clay
  is Wrangle's subprocessor, so Wrangle is the one calling it.
- **It calls a Clay function from its backend.** The 100-person limit matches Clay's per-run
  limit, and a synchronous answer with `timeout` fits a server that starts a Clay run and waits
  for it. The DPA is dated 5 August 2026, four weeks after Clay's API launched. It's most likely
  a custom email waterfall, with Wrangle's own cache in front.
- **The billing mirrors Clay's.** Neither charges when nothing is found. Wrangle's 5 credits are
  worth $0.125 to $0.20 depending on plan, which only leaves a margin on Enterprise rates, our
  own provider keys or a high cache hit rate.
- **It needs a contract beyond the standard terms.** Whether Wrangle has one isn't public.

## What Parley would need

1. An Enterprise order with Clay that allows delivering results to our customers, with volume
   credit pricing and higher rate limits.
2. An email waterfall built as a Clay custom function: LinkedIn URL, name and company in; email and
   status out. Clay's keys are simpler; our own provider keys are cheaper per hit but mean a
   contract with each provider.
3. A Temporal activity that runs the function in chunks of up to 100, waits on the signed webhook
   with polling as a fallback, and backs off on 429.
4. Our own cache per person and company, credits charged up front and refunded when nothing is
   found, and Clay Labs added to our subprocessor list.

The alternative is to contract with two or three providers directly and run the waterfall
ourselves, which [finders.md](finders.md) covers. Clay's value is the orchestration, the provider
coverage and a single bill.
