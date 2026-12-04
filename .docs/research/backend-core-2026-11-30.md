# Backend core: research and design

> **Status, 2026-12-04.** Historical research. Parts are superseded:
>
> - The runtime in section 3 and the runtime parts of sections 4 and 6: Temporal was chosen, as
>   described in `../agent-runtime.md`.
> - The schema in section 1.1: `../data-model.md`.
> - Findymail and MillionVerifier in section 1.2: `email-data/`.
> - Whether PDL can run on our key: `competitors/vendors.md`. Section 1.2 already notes that
>   PDL's agreement (§2.2.1) allows display to our customers' own users, with conditions.
>
> The open legal questions, the sourcing work not yet built, and the Gmail and LinkedIn findings
> are listed in `../plan.md` section 15.

Research for the next stage of Parley's backend: people search across providers, outreach from
the recruiter's own accounts, and the agent runtime. Written 2026-11-30 against the code on
`main` at `f7a4105` and the plan in `plan.md` (final version 2026-11-27, decisions to
2026-11-29). Every web source was read on 2026-11-30 unless marked otherwise. This is research
and design, not legal advice; the points marked for counsel need a lawyer.

Earlier research in the Sourcewell repository (`.docs/people-data-apis.md`,
`people-data-providers.md`, `linkedin-channel.md`, `agent-architecture.md` and others) is reused
where it still holds and corrected where the current terms say something different.

## Summary

**People search.**

- Keep pass-through search on the recruiter's own key and store only the people who enter a
  search. The current shape is right. Tighten it in three ways:
  - search providers in parallel;
  - stop paying twice for the same People Data Labs record;
  - delete provider-sourced people the recruiter never engaged with on a fixed schedule.
- Recommended storage model: a hybrid.
  - A short per-recruiter cache of provider responses, for paging and retries only.
  - Durable rows only for candidates in a search.
  - A retention clock on the ones nobody approved.
- Nothing is shared between recruiters. People Data Labs' agreement says cached data may not be
  shown to more than one end user, so a shared person table is ruled out for that provider.
- Two term findings change the plan:
  - Apollo's pricing page says its standard plans are for internal use only, and that powering
    an external product needs a separate agreement.
  - Findymail's usage-based plans are internal-use only. Only its credit-based plans cover
    embedding, so `plan.md` section 9 ("its plans allow resale") needs that qualifier.
- People Data Labs' acceptable use policy bars using its data "for the purpose of evaluating a
  consumer for employment". Fit scoring on PDL data needs counsel's view.

**Gmail.**

- The current integration is careful and mostly complete: the two-phase send marker, its own
  Message-IDs, history polling with a catch-up path, bounce reading and one-click unsubscribe.
- The blocker is Google. `gmail.send` alone is a sensitive scope, but every way of reading mail,
  including `gmail.metadata`, is restricted. Reply detection therefore needs restricted-scope
  verification and an annual CASA assessment, about six weeks of review plus the lab's work.
- Start that now.
- One code improvement is worth doing soon: resolve "unconfirmed" sends by searching the Sent
  folder for Parley's own Message-ID instead of asking the recruiter to check.

**LinkedIn.**

- No official API lets a third party send connection requests, messages or InMail from a
  recruiter's account. The Sales Navigator partner programme is closed, and the Talent APIs read
  InMail history but don't send.
- Every vendor that sends (Unipile, Linked API, HeyReach and others) drives the recruiter's own
  session, which LinkedIn's User Agreement section 8.2 prohibits.
- Recommendation:
  - Change the public site to describe assisted sending: Parley drafts, the recruiter sends in
    one or two clicks.
  - Improve that flow.
  - Read LinkedIn's own notification emails to notice replies.
- If automated sending is still wanted, ship it only as an opt-in beta with the conditions in
  section 2.2.
- Apollo's terms separately forbid "using any API with LinkedIn automations".

**Agents.**

- Stay on plain code over the Anthropic SDK with the Postgres worker queue. Parley's
  human-in-the-loop design already avoids the hard case most frameworks exist for: an agent
  never sends, and approval is a row the worker acts on, not a paused agent.
- Add four things:
  - one tool registry with per-role allow-lists and declared effects;
  - delegation with run lineage;
  - a small generic task table for multi-step background work;
  - retries on model calls.
- Revisit DBOS Transact if the sourcing pipeline grows past what the current job pattern handles
  cleanly. None of the other frameworks reviewed earns its place today.

**Decisions for Naib** are listed at the end (section 6).

---

## 1. People search across providers

### 1.1 What Parley does now

| Piece | Where | Behaviour |
|---|---|---|
| Contract | `providers/people.py` | `PeopleProvider` with `search(query, limit, cursor)`, `enrich(...)`, `verify_key()`. Failures raise `ProviderError`, never an empty page |
| Query | `query_from_brief` | Titles, locations, up to four short keywords from the must-haves, companies, exclusions, from the brief |
| People Data Labs | `providers/pdl.py` | `POST /v5/person/search` with an Elasticsearch bool query limited to Canada and the US, `scroll_token` paging; enrich by PDL id, LinkedIn URL, email, or name and company; work email only |
| Apollo | `providers/apollo.py` | `POST /api/v1/mixed_people/api_search` (no credits), page numbers; enrich via `people/match`; work email only |
| Fan-out | `agents/tools/sourcer.py` `search_people` | Providers in a fixed order (PDL, then Apollo), **one after another**, up to 3 pages each, stopping at 25 new people. A failed provider posts a notice and the run continues |
| Dedupe | `candidates.Known` | Within one search: by LinkedIn URL, email, provider id, then name and company. A name-and-company match fills in a missing URL or email instead of adding a row |
| Storage | `candidate` | One row per person per search: `profile` JSON, `origin` `{kind, fetched_at, provider_id, basis}`, unique on `(search_id, linkedin)` and `(search_id, email)` |
| Email | `outreach.find_email`, `verify_email` | Findymail (platform key) by LinkedIn URL or name and company; MillionVerifier (platform key) result kept as an `email.verified` log row; re-verified at send when older than 30 days |
| Keys | `connection` | PDL and Apollo on the recruiter's own key (BYO), sealed; Findymail and MillionVerifier on platform keys |

That's a sound base. The gaps:

- **Sequential providers.** PDL is asked first and Apollo only when PDL didn't fill the limit, so
  Apollo's free search rarely runs and a slow PDL holds the whole tool call.
- **No credit awareness.** Each PDL search costs one credit per record returned, and PDL charges
  again for a record it has returned before. `search_people` filters known people after the
  call, so a daily run on a live search can pay for the same people every morning.
- **No retention rule.** Every hit becomes a `candidate` row and stays until the search or the
  account is deleted, including people the recruiter skipped or never looked at.
- **No cross-search identity.** The same person in two searches is two unrelated rows. Only the
  90-day "recently contacted" check and the block list look across searches.

### 1.2 What the terms allow us to store

This is the part that decides the design. "Customer" below is whoever holds the provider
account. For PDL and Apollo that is the recruiter, because Parley runs them on the recruiter's
own key.

#### People Data Labs

Services Subscription Agreement, effective 2026-08-06:

- **Caching, §1.3:** "Data returned in API endpoints may not be saved in Customer databases
  ('Cached Data') for longer than necessary to perform actions permitted via Service License."
  And: "Cached Data may not be provided or displayed to more than one End User."
- **Licence, §2.2.1:** showing PDL data to the customer's own end users inside its product is
  allowed.
- **Restrictions:**
  - No resale or sublicensing (§2.6.1).
  - No product that gives end users programmatic access to "a material portion of the Data"
    (§2.6.3).
  - "Solution Providers" must flow these restrictions down to their users (§2.6.4).
- **Termination, §6.1 and §6.4:** on termination or a material downgrade, all data, cached data
  included, must be deleted within 30 days, along with anything derived from it (§6.3).
- **Data subject requests, §10.6:** PDL publishes opt-outs at `/v5/person/subjectrequest`. The
  customer must check it "as frequently as required by applicable data protection laws" and apply
  them to data it still holds.
- **Roles, §9.2:** PDL and the customer are independent controllers.
- **Acceptable Data Use Policy**, effective 2026-04-02: prohibits use "for the purpose of
  evaluating a consumer for employment, promotion, reassignment or retention as an employee", any
  FCRA purpose, and training generative models on the data.
  - Sourcing and outreach are arguably different from an eligibility decision.
  - Scoring candidates on PDL data and hiding those below the bar is close enough to need
    counsel's view.

**What this means for Parley:**

- Storing PDL-sourced candidates for the duration of a search is permitted ("necessary to
  perform actions permitted").
- Keeping them indefinitely after the search closes, or after the recruiter stops using PDL, is
  not.
- A person record shared between recruiters is not permitted.
- Two recruiters who want the same person each pay for them.

#### Apollo

Terms of Service, updated 2026-08-10:

- **Licence, §2(a)(i):** use is "solely for your internal business purposes", and the listed
  purposes include recruiting.
- **Perpetual licence, §2(a)(ii):** Business Contact Information "incorporated into your own
  records, systems... or workflows" during the subscription may be kept and used after it ends,
  again for internal purposes only.
- **Restrictions:**
  - No making data available to third parties.
  - No accessing "the Platform on behalf of any person or entity other than you".
  - No competing databases.
  - No giving API access to third parties.
  - No "using any API with LinkedIn automations".
- **Pricing page:** "Using Apollo data to power external products, share with customers, or
  resell is not permitted under standard terms." API access is listed on Custom plans.
- **Storage:** permissive. There's no deletion on termination for data incorporated into the
  recruiter's records.
- **The open question is whether Parley calling Apollo on a recruiter's own key is that
  recruiter's internal use.**
  - Parley never shows one recruiter's Apollo data to anyone else, which helps.
  - Parley's server is still the thing calling the API, and the pricing page's wording about
    external products is broad.
  - Sourcewell's research reached the same point (a 2026-11-13 Apollo article said
    customer-facing products need an agreement).
  - Ask Apollo directly, or apply to its partner programme.
- Whether a recruiter on a non-Custom paid plan can get an API key with the search scope is
  unverified. Sourcewell's notes say any paid key with the right scope works.

#### Findymail

Terms & Conditions, updated 2024-05-23, and the pricing page:

- **Ownership:** data collected through the service is "Customer Data" and "You own and retain
  all rights to the Customer Data" (§6). There is no storage limit and no refresh duty.
- **Use:** the acceptable use policy limits use to "internal business purposes" and forbids
  "service bureau purposes or otherwise for the benefit of a third party".
- **Plans:** the pricing FAQ says credit-based plans are "the right fit if you resell Findymail
  data or embed it in your own product, as usage-based plans are for use within your own team
  only."
- **Billing:** you pay only when an email is found.

**What this means for Parley:** the platform key must be on a credit-based plan. Found emails can
be stored for as long as the candidate is.

#### MillionVerifier

Terms of Service, published 2026-10-19 (now Southern Vector Ltd):

- **Ownership:** results are "Customer Content" with no limit on keeping them.
- **Their copies:** MillionVerifier deletes its own copies after about 30 days.
- **Lawful basis:** the customer must have one for the list and honour suppression requirements.
- **Price:** one credit per verification, and paid credits don't expire. List price is $449 for
  1 million, or $89 for 50,000 ($0.0018 each).
- **Unknown and catch-all results:** a refund for these on API calls is discretionary.

**What this means for Parley:** caching results is fine, and the current 30-day reuse is
reasonable.

#### Summary

| Provider | Key | Keep in our DB? | How long | Share across recruiters? | Duty on exit |
|---|---|---|---|---|---|
| People Data Labs | Recruiter's | Yes, as needed for the search | No longer than needed | No (one end user) | Delete within 30 days when the recruiter's PDL subscription ends; apply PDL opt-outs |
| Apollo | Recruiter's | Yes | Perpetual for records incorporated, internal use | No | None stated, but the internal-use question is open |
| Findymail | Platform | Yes | No limit | Technically allowed on credit plans; don't, for privacy reasons | None stated |
| MillionVerifier | Platform | Yes | No limit | Yes (a status, not personal data beyond the address) | None stated |

### 1.3 Storage options

| Option | What it is | Fits the terms? | Cost effect |
|---|---|---|---|
| **Durable store** | Keep every person returned, build our own searchable corpus, refresh it | No for PDL (§1.3, §2.6.3), no for Apollo (competing database) | Highest: pays for people never used, and the corpus decays |
| **TTL cache only** | Call the provider for every view; cache responses for hours | Yes | Every return visit re-bills. Breaks the product: candidate rows, verdicts and message history need a stable person |
| **Hybrid (recommended)** | A short response cache for paging and retries, durable candidate rows for people in a search, and a retention clock that deletes provider-sourced people nobody engaged with | Yes, if the clock is enforced and nothing is shared | Lowest for this product: each person is paid for once per recruiter, and the cache absorbs retries |

**Recommended rules:**

1. **Response cache.**
   - Table `provider_fetch(user_id, provider, request_hash, response jsonb, credits, fetched_at,
     expires_at)`.
   - A 24-hour TTL. Never read across `user_id`.
   - Used for a retried step, a second page and a re-run in the same day.
   - A nightly job deletes expired rows.
2. **Engaged people** stay as long as the recruiter's account does, subject to erasure requests.
   These are candidates the recruiter approved, contacted, imported themselves, or who replied.
   Their history is needed for the 90-day check, follow-ups and the block list.
3. **Unengaged provider-sourced people** are deleted 30 days after the search closes, or 90 days
   after they were added if the search is still live and they're still `new` or `skipped`. This
   means `origin.kind` in (`pdl`, `apollo`) and a stage of `new` or `skipped`.
   - The numbers are a starting proposal, not a legal threshold.
   - "Necessary" in PDL's sense is the recruiter's active work on a search.
   - The deletion writes one log row per batch, not per person, so the log doesn't become a
     shadow copy.
4. **Opt-outs and erasure.**
   - A weekly job reads PDL's subject-request endpoint (free, per its billing docs) on each
     recruiter's key and deletes matching PDL-sourced rows.
   - An erasure request from a person deletes every candidate row with that email or LinkedIn
     URL across the recruiter's searches, and keeps only a block row so they're never contacted
     again.
   - For the platform-wide list, store a keyed hash of the address rather than the address
     itself. That's a change to `block.value` for `user_id is null`.
5. **Provenance.**
   - `origin` already records kind, time and provider id.
   - Add `key_owner` (`recruiter` or `platform`), so a PDL termination or a key removal can find
     exactly the rows it covers.
   - Add `published_at` evidence for CASL where we have it (section 1.7).
6. **Key removal.** When a recruiter removes their PDL key, ask whether their PDL subscription is
   ending. If it is, the unengaged PDL-sourced rows go at once, and the engaged ones get a notice.
   - Parley can't know when a recruiter's PDL subscription ends. The Terms should say that the
     recruiter tells us.

### 1.4 Fan-out across providers

```mermaid
flowchart LR
  B[Brief] --> Q[Per-provider query<br/>translation]
  Q --> P1[PDL search<br/>excludes known PDL ids]
  Q --> P2[Apollo search<br/>0 credits]
  P1 --> C[(provider_fetch<br/>24h cache)]
  P2 --> C
  C --> N[Normalise to PersonHit]
  N --> R[Resolve identity<br/>within recruiter]
  R --> F[Cheap pre-rank<br/>no model]
  F --> E[Enrich top N<br/>credit budget]
  E --> A[candidates.add]
  A --> S[Score with Claude<br/>batched]
```

**How it should run:**

1. **Translate the query per provider.** `query_from_brief` stays the source, and each adapter
   owns its translation:
   - PDL can take SQL or Elasticsearch.
   - Apollo has its own filters: seniority, current versus past titles, company size and
     technologies.
   - Translation is code, not the model. The Sourcer can propose a variant (wider titles, a
     dropped location) through a tool argument, but the adapter builds the request.
2. **Search in parallel with a deadline.**
   - Run `asyncio.gather` over the connected providers with a per-provider timeout (20 to 25
     seconds now) and per-provider rate limits.
   - PDL search defaults to 10 requests a minute per key. Apollo's paid search allows 200 a
     minute and 50,000 a day.
   - A failed provider still posts its notice, and the others' results stand.
3. **Don't buy the same PDL record twice.**
   - PDL's search FAQ says known PDL ids can be excluded, up to 1,000 per query.
   - Add a `must_not` on the ids already in this recruiter's candidates, and in `provider_fetch`
     for the last day.
   - Past 1,000 known ids, exclude the most recent 1,000, then filter the rest after the call.
4. **Use Apollo's free search for breadth and enrich selectively.**
   - Apollo search costs nothing but returns no email, often no LinkedIn URL, and a shortened
     last name.
   - Enrichment costs 1 credit, or 9 with a mobile number, which Parley never asks for.
   - Pre-rank the merged hits on title, company and location against the brief, and enrich only
     the top ones within the search's credit budget.
5. **Pre-rank before Claude.**
   - A deterministic score is enough to cut 200 hits to the 25 worth scoring: title match,
     location match, excluded companies and must-have keywords in skills.
   - That keeps the token budget for people who might clear the bar.
6. **Budgets.** Each search gets a per-day provider budget beside the token budget:
   - PDL records;
   - Apollo enrichment credits;
   - Findymail finds.
   - Each call writes its credits to the log (PDL returns `x-call-credits-spent`).
   - The source run stops at the budget and says so in a notice, as it does for tokens.
   - PDL and Apollo spend the recruiter's own credits, so Settings should show what each search
     spent.

Where this runs: inside the existing source job. Section 3 describes how to make its steps
resumable.

### 1.5 One candidate model and identity resolution

**The model.** `PersonHit` and `candidate.profile` are already a common shape. Two additions:

- `sources: [{provider, provider_id, fetched_at, key_owner}]` on the candidate, so one person can
  carry both a PDL id and an Apollo id after a merge.
- A per-field note of where the value came from when sources disagree (for example, title from
  Apollo dated 2026-10, from PDL dated 2026-06). Keep only the winning value and its source, not
  every version.

**Identity resolution** stays deterministic, in this order:

1. Normalised LinkedIn URL (`imports.normalize_linkedin`). This is the strongest key: both
   providers return it, and recruiters paste it.
2. Work email, lower-cased.
3. Provider id, within that provider.
4. Name plus company key (`person_key`). This is weaker. Keep the current behaviour: merge only
   when neither side has a conflicting URL or email, and record `candidate.matched`.

Don't use the model to decide that two records are the same person. A wrong merge sends one
person's message to another's address, and the deterministic keys already cover nearly every
case. Where only a name and a company match and both sides have different URLs, keep both rows.

**Scope.** Resolution runs within one recruiter, not globally:

- **Within a search (today):** `candidates.Known`.
- **Across the recruiter's searches (proposed):**
  - A `person` table keyed by `(user_id, linkedin)` and `(user_id, email)`, with candidate rows
    pointing at it.
  - Scoring and verdicts stay on the candidate, because they're per brief.
  - Profile, email status and contact history move to the person.
  - This makes "recently contacted" a lookup instead of a join over candidates, and lets the
    Sourcer say "you contacted her for the Payments role in October".
  - It's an eighth table, which `plan.md` section 1 limits to seven. It's the one schema change
    in this report that earns a new table, but it can wait until phase 3.

### 1.6 Search over the normalised data

What there is to search is the recruiter's own pipeline: every person they've added, scored,
approved or contacted. That's a few thousand rows per recruiter, not a corpus. Postgres covers it
without a separate search engine:

- **Structured filters** on the JSON profile through generated columns: title, company, location
  and years.
- **Full text** with `tsvector` over title, company, skills and summary, and `pg_trgm` for names.
- **Similarity** ("people like Maya") with `pgvector` embeddings of the profile summary. This is
  optional and later. If added, use an embedding model whose terms allow it. Embeddings of PDL
  data are derived data, so they get deleted with the row.

**The product use is rediscovery:**

- Before paying a provider, the Sourcer searches the recruiter's own past candidates for this
  brief and proposes the ones who fit and weren't contacted recently.
- It's free, it's data the recruiter already holds, and it's a reason to keep engaged people.
- It needs a `search_pipeline` tool and the `person` table from 1.5.

### 1.7 GDPR, PIPEDA and CASL, as they shape the design

These are summarised only to the extent they change tables and jobs. Counsel should confirm
them.

**GDPR.** Parley targets Canada and the US, and the PDL query is limited to those countries, but
an EU resident can still appear through an import.

- **Article 14:** a person whose data wasn't collected from them must be told who holds it, the
  categories and the source, at the latest at first contact.
  - Put a short privacy line and a link in the first email.
  - Keep `origin` complete so the notice and any access request can name the provider.
- **Legitimate interest** is the usual basis for contacting someone about a role
  (`origin.basis` already records it).
- **Minimisation and storage limitation** are the reason for the retention clock in 1.3.
- **Erasure and objection** are the reason for the delete-everywhere-keep-a-hash rule.
- (Articles other than 14 are stated from general knowledge, not re-read for this report.)

**PIPEDA.**

- The Act doesn't apply to business contact information used "solely for the purpose of
  communicating... in relation to their employment, business or profession" (s. 4.01). A work
  email used to approach someone about a role plausibly fits.
- Career history, skills and summaries from a data broker are not business contact information.
- The "publicly available" exception is limited to the classes in SOR/2001-7, which don't
  clearly include aggregated broker profiles.
- So the profile data is personal information under the Act. That supports the same rules:
  - minimisation;
  - retention limits;
  - an access and deletion path;
  - work email only, which Parley already enforces.

**CASL.**

- Implied consent by conspicuous publication (s. 10(9)(b)) needs the person to have published the
  address, without a no-solicitation note, and the message to be relevant to their role.
  - An address Findymail found or inferred wasn't published by the person, which weakens that
    basis.
  - Whether a cold job approach is a commercial electronic message at all isn't settled by the
    text.
- Parley already includes the sender, a postal address and an unsubscribe that works, which the
  Act requires. CASL requires honouring an unsubscribe within 10 business days; Parley does it
  at once.
- **Design response:**
  - Record where an address came from: `email_source` of `profile_published`, `provider` or
    `finder`.
  - Let a recruiter treat finder-only addresses in Canada as LinkedIn-first if counsel advises.

**Proposed schema touches:**

- `origin.key_owner`
- `origin.email_source`
- hashed platform-wide blocks
- the retention job
- the PDL opt-out job

### 1.8 Risks and open questions

- **PDL's employment-evaluation clause** could make scoring on PDL data a breach. Ask counsel
  and PDL. A fallback is to use PDL data for discovery and contact details only, and score from
  what the recruiter adds.
- **Apollo's internal-use terms** may not cover Parley calling it for recruiters. Ask Apollo
  before launch, and be ready to make Apollo optional or drop it.
- **Findymail plan type:** confirm the platform account is on a credit-based plan.
- **PDL termination** is invisible to Parley. The Terms need to make the recruiter tell us, and
  the key-removal flow should ask.
- **Not verified:**
  - PDL's API build cadence;
  - whether Apollo re-charges for a contact already revealed (its credit page says "never more
    than 1 credit per contact");
  - MillionVerifier's API rate limits;
  - the CRTC FAQ wording (the page refused automated reading).

---

## 2. Outreach on the recruiter's behalf

### 2.1 Gmail

#### What Parley does now

| Concern | Current code (`providers/gmail.py`, `sending.py`, `mail.py`, `outreach.py`) |
|---|---|
| Scopes | `gmail.send` and `gmail.readonly`, plus `openid email`; offline access with `prompt=consent`; the grant is sealed at rest; a partial grant (one scope unticked) is refused |
| Sending | RFC 2822 through `users.messages.send`, with Parley's own `Message-ID` (`<parley-<uuid>@...>`), `threadId`, `In-Reply-To` and `References` for follow-ups and answers |
| Idempotency | Two phases: `prepare` runs the checks and writes `send.started` inside the claim; `deliver` sends and commits the Gmail ids on their own. A send with no outcome after the marker becomes `unconfirmed` for the recruiter to check; it's never sent twice |
| Errors | `GmailError` classifies `auth` (reconnect notice), `transient` (retry up to 3 times), `limit` (`rate` waits, `daily` waits an hour) and `unconfirmed` (timeouts and 5xx, never retried) |
| Replies | The mail job polls `history.list` every 2 minutes per connection from the last `mail.synced` history id, falls back to the last 7 days on `HistoryGone`, fetches with `format=raw`, and records only mail on a Parley thread or naming a Parley Message-ID. Dedupe by the unique `(user_id, external_id)` |
| Bounces | Delivery-status and abuse reports on Parley's threads block the address and decline the person |
| Deliverability | MillionVerifier before sending, daily limit (default 40, at most 200), quiet hours, a footer with a postal address, an unsubscribe link and `List-Unsubscribe` with `List-Unsubscribe-Post: One-Click` |
| Tokens | Access tokens cached in memory; revoke on disconnect (best effort) |

This is close to what Google's documentation recommends. The gaps are verification, a few edge
cases and scale features that aren't needed yet.

#### Scopes and what each one costs

From Google's Gmail scope table:

| Scope | Class | Gives |
|---|---|---|
| `gmail.send` | Sensitive | Send only |
| `gmail.metadata` | Restricted | Headers and labels, no body, no `q` search |
| `gmail.readonly` | Restricted | Read everything |
| `gmail.compose`, `gmail.modify`, `https://mail.google.com/` | Restricted | Wider than Parley needs |

- **Sending only.** `gmail.send` alone covers sending, including follow-ups in Parley's own
  thread: Parley sets its own Message-ID and keeps Gmail's `threadId`.
  - Whether Gmail always keeps a client-set Message-ID on API sends is unverified.
  - The mail job already matches by thread as well, which covers it either way.
- **Reading replies.** Detecting a reply needs at least `gmail.metadata`. Classifying it and
  quoting it needs the body, so `gmail.readonly`.
- **No way around it.** There is no Gmail read scope that avoids restricted-scope verification.

**Options for reading replies:**

| Option | Verification | Effect |
|---|---|---|
| A. `gmail.send` + `gmail.readonly` (current) | Restricted: CASA yearly | Full product as designed |
| B. `gmail.send` + `gmail.metadata` | Restricted: same CASA | Can see that someone replied, can't read what they said. No benefit over A |
| C. `gmail.send` only, `Reply-To` a Parley inbound address that forwards to the recruiter | Sensitive only | Avoids CASA. Replies leave the recruiter's Gmail thread, a different reply domain can look odd to recipients and filters, and Parley holds candidates' replies directly. A launch fallback, not a destination |
| D. Unified email API with its own verified Google app (Nylas, Unipile) | The vendor's | Consent screen shows the vendor's name. Nylas lists a CASA-verified shared app as a $2,400 a year add-on on Pro annual; Unipile's shared client includes "CASA Tier 2". Moving to our own client later means every recruiter consents again |

**Recommendation: option A, and start verification now.**

- **Google's steps:**
  - brand verification (2 to 3 business days);
  - verified domains;
  - a homepage and privacy policy on the domain;
  - a scope justification;
  - a demo video showing every scope in use;
  - restricted-scope review (about 6 weeks, not guaranteed);
  - a CASA assessment by an authorised lab.
- **Assessment levels.** Google now assigns AL1 or AL2. The old Tier 2 and Tier 3 wording is
  gone, and the mapping between them isn't published.
- **Labs** include TAC Security, Leviathan, NCC Group, Bishop Fox, DEKRA and Prescient Security.
- **Cost:**
  - Google charges nothing; the lab sets the price.
  - TAC Security's published tiers were around $540 to $1,800 a year for the lower level
    (secondary source; their site refused automated reading).
  - Google's Health API page quotes $500 to $4,500 (seen in a search snippet only).
  - Treat $1,000 to $5,000 a year as a planning range, not a quote.
- **Renewal:** reassessment every 12 months, as a full test whatever changed.
- **Prerequisite:** the domain, which `plan.md` lists as open, so it's the first dependency.
- **Limited Use.** The Workspace user data policy also requires:
  - a Limited Use statement on the site;
  - no use of mailbox data to train models beyond the user's own feature;
  - no human reading of mail except with consent, or for security or legal needs.
- **Parley's position.** It sends replies to Claude to classify and draft. That is a user-facing
  feature of the app, which the policy allows. The privacy page should say so.

**Until verified:**

- The app runs in Testing status with up to 100 test users, and their grants expire after 7 days.
- The 100-user cap for unverified apps covers the project's whole life and can't be reset. Don't
  use the production client for casual testing.

#### Watching for replies: polling or push

- **Push.** `users.watch` sends Pub/Sub notifications.
  - The watch must be renewed at least every 7 days (Google suggests daily).
  - At most one notification per second per user.
  - Notifications can be delayed or dropped, so Google says to keep a periodic `history.list`
    anyway.
  - Push endpoints verify the Pub/Sub OIDC token (`aud`, `iss`, `email`, `email_verified`).
- **Polling.** `history.list` costs 2 quota units. Polling every 2 minutes is 1,440 calls a day,
  about 2,900 units per mailbox per day. The per-user limit is 6,000 units a minute, so polling is
  nowhere near any limit at Parley's scale.

**Recommendation:**

- Keep polling. It's simpler, already built and tested, and replies to recruiting emails don't
  need sub-minute latency.
- Add push only if a pilot shows two minutes is too slow, or the number of mailboxes makes the
  worker's polling loop expensive. The poll then becomes the safety net, as Google advises.
- A `historyId` is "typically valid for at least a week, but in some rare circumstances may be
  valid for only a few hours". The `HistoryGone` catch-up already handles the rare case.

#### Tokens

**Refresh tokens stop working when:**

- the user revokes access;
- the token is unused for 6 months;
- the user changes password (for Gmail scopes);
- an admin restricts the app (`admin_policy_enforced`);
- the app is in Testing (7 days);
- the account has more than 100 refresh tokens for the client, in which case the oldest is
  silently dropped.

`GmailError.auth` already turns all of these into the reconnect notice.

**Three additions:**

1. **Cross-Account Protection (RISC).** Register for Google's security events and delete the
   stored grant on `token-revoked` or `tokens-revoked`, so Parley stops at once instead of at the
   next failed call. The page frames it for sign-in apps; the events cover OAuth grants too.
2. **Workspace admins.** A recruiter on a company Google Workspace may find the admin has blocked
   unverified or third-party apps. The connect screen should say what to ask the admin for. This
   is a support note more than code.
3. **Revocation on account deletion** is a launch blocker in `plan.md`. `revoke()` exists; the
   deletion flow needs to call it.

#### Quotas and limits

- **Sending limits:**
  - Consumer Gmail: 500 a day.
  - Workspace: 2,000 messages a day on a rolling 24 hours, 500 on trial accounts.
  - API sends very likely count, though the page doesn't say so explicitly.
  - Parley's own `daily_limit` (40 by default) sits far below either.
- **Quota units:** `messages.send` costs 100. The per-user ceiling is 6,000 a minute.
- **New Gmail API tiers:** Google announced Standard and Scaled tiers, live since 2026-11-24, with
  billing for Scaled use from 2027-04-01. Google expects fewer than 1% of developers to need more
  than Standard. Parley's use is well inside it.
- **Workspace AI Tools Addendum, from 2027-02-01:** AI agents are to reach Workspace data through
  Google's MCP servers or `gwscli`, and agents calling REST directly are held to Standard quotas.
  - In Parley, deterministic worker code calls Gmail. The model never does.
  - Whether Google treats that as "an AI agent" is unclear.
  - Read the addendum before launch. This is an open question, not a known problem.

#### Deliverability

**Google's sender guidelines** apply to everyone sending to Gmail:

- SPF or DKIM, TLS, and well-formed messages;
- a spam rate under 0.3%, aiming for under 0.1%;
- above 5,000 a day to Gmail from one domain: SPF, DKIM, DMARC and one-click unsubscribe on
  marketing mail.

**How they apply to Parley:**

- A recruiter sending from `@gmail.com` is authenticated by Google.
- A recruiter on a company domain depends on that domain's DNS, and the 5,000 count is per
  domain, across all the company's mail.
- Parley already sends one-click unsubscribe headers.

**What to add:**

1. **Domain check at connect.** Look up SPF, DKIM (common selectors) and DMARC for the
   recruiter's domain and show a plain warning if they're missing. DKIM selectors can't be listed,
   so "not found" is a warning, not a fact.
2. **Ramp-up for a new connection.** Start at, say, 15 a day and rise to the recruiter's
   `daily_limit` over two weeks, unless the recruiter says the mailbox already sends at volume.
3. **Spread sends.** At the end of quiet hours, today's held emails all become due at once. Add
   a minute or two of random spacing per recruiter.
4. **Bounce-rate brake.** Pause a recruiter's sending when hard bounces pass 3% of the last 50
   sends, and post a notice. Sourcewell's research suggested 2%. Either is a judgement call;
   Google publishes no bounce threshold.
5. **Keep messages plain.** No open-tracking pixels or link rewriting. Parley doesn't track opens
   now; keep it that way.

#### One improvement to send idempotency

An `unconfirmed` send currently asks the recruiter to check their Sent folder. With
`gmail.readonly`, the worker can check instead:

- Search `rfc822msgid:<parley-...>` in `in:sent`. Gmail supports `rfc822msgid:` in search; it
  should be tested against the API's `q`.
- If found, record it as sent with Gmail's ids.
- If not found after a short wait, mark it failed and release it for a fresh approval.

This removes the one manual step in the send path without risking a double send, because the
check runs before any retry.

#### Outlook

Microsoft Graph `sendMail` needs only `Mail.Send`. There's no paid assessment: publisher
verification is free with a Microsoft partner ID. Reading replies needs `Mail.Read`. Outlook is a
post-MVP item in `plan.md`. Built behind the same send and sync interfaces, it's mostly a second
adapter.

### 2.2 LinkedIn

#### What Parley does now

- The Writer drafts LinkedIn steps.
- The draft card offers copy and open (`copy_open`) and `mark_sent`.
- The person card takes a pasted LinkedIn reply (`log_reply`).
- Nothing is sent or read automatically.
- The public site, Privacy Policy and Terms describe a connected LinkedIn account that sends what
  the recruiter approves and reads the replies. `plan.md` section 15 lists that as a launch
  blocker.

#### What the official APIs offer

| Programme | What it does | Sends for the recruiter? | Access |
|---|---|---|---|
| Recruiter System Connect | ATS sync: In-ATS indicator, one-click export, profile widget, InMail history, stub profiles after an InMail reply | No. Reads InMail history | Approved partners; needs a Job Posting integration first, then certification |
| Apply Connect, Job Posting | Jobs and applications | No | Approved partners |
| CRM Connect | Export, profile plugin, InMail history | No (the widget's Send InMail button is LinkedIn UI the recruiter clicks) | Talent partners, by application |
| Messages API | Send to first-degree connections after a specific member action, editable draft, affirmative send | Only member-initiated, first degree, no InMail | Approved partners; page last updated 2023-12-20 and looks legacy |
| Sales Navigator Application Platform | Embedded LinkedIn UI including messaging and InMail | Only inside LinkedIn's iframe | "Not currently accepting new partners" |
| Marketing APIs | Pages, posts, ads | No member DMs | Advertising approval |

- **Partner application.** The Talent partner form is open, but LinkedIn says it "cannot promise
  a formal agreement". It asks for customer count, largest customers and daily job volume.
- **Odds.** An early recruiting assistant is unlikely to be accepted, and acceptance wouldn't
  give it sending anyway.

#### Unofficial options

All of these act through the recruiter's own LinkedIn session. LinkedIn's User Agreement
(effective 2025-11-03), section 8.2, forbids:

- "Use bots or other unauthorized automated methods to... send or redirect messages";
- software "to scrape or copy the Services";
- bypassing "access controls or use limits";
- using another's account "such as sharing log-in credentials or copying cookies".

The help centre says such tools risk accounts being "restricted or shut down".

| Option | How it works | Ban and legal risk | Replies | Cost (2026-11-30) |
|---|---|---|---|---|
| **Unipile** | Hosted login with password or `li_at` cookie, a proxy per account, calls replayed from the session. Invitations, messages, InMail (`inmail=true`), Recruiter and Sales Navigator | Breaches 8.2. Says it is "not a LinkedIn partner"; terms leave compliance to the customer; no indemnity. Storing credentials and TOTP secrets for "infinite login" is a security liability | Webhooks for new messages; accepted invitations arrive by polling, up to 8 hours late | €49 a month for up to 10 accounts, then €5.00 down to €3.00 per account a month |
| **Linked API** | A cloud browser per account at human pace, Python SDK | Breaches 8.2 | API and webhooks | $49 to $69 per seat a month |
| **HeyReach, La Growth Machine, Expandi, PhantomBuster** | Campaign tools with proxies per sender, some with APIs | Breaches 8.2. LinkedIn removed several such vendors' company pages in 2025 and 2026 (secondary sources) | Their own inboxes and webhooks | $56 to $180 per seat a month |
| **Own browser automation** (Playwright or an extension) | Drive linkedin.com directly | Breaches 8.2. LinkedIn was reported in April 2026 to probe for more than 6,000 extension IDs (press reports). Maintenance as the site changes | Scrape the inbox | Engineering time |
| **Assisted manual send** (current) | Draft in Parley, recruiter opens the profile and sends | None | Pasted by the recruiter | None |

**Commonly reported limits.** These are vendor figures except where LinkedIn's help centre is
cited.

- **Invitations:** LinkedIn publishes no weekly number. Vendors cite about 100 to 200 a week.
- **Notes on invitations:** free members get three a month at 200 characters (LinkedIn help
  centre, which showed five in a search snippet the same day, so it varies). Premium members get
  unlimited notes.
- **InMail credits a month:**
  - Premium Career: 5.
  - Premium Business: 15.
  - Sales Navigator Core: 50.
  - Recruiter Lite: 30.
  - Recruiter Corporate: 150 per seat, pooled (secondary).
- **Hitting the invitation limit** usually means a one-week wait that LinkedIn won't shorten.

**Enforcement history:**

- *hiQ v. LinkedIn* ended in 2022 with LinkedIn's terms upheld in contract and a consent
  judgment.
- Proxycurl was sued in January 2025 and shut down on 2025-07-04.
- LinkedIn sued ProAPIs in October 2025 (settlement reported February 2026).
- No public action against Unipile was found. That isn't evidence either way.
- For Parley, the more relevant precedent is *Facebook v. Power Ventures* (9th Cir. 2016),
  summarised in Sourcewell's `linkedin-channel.md`. A tool acting with users' consent was held to
  be acting without authorisation once the platform sent a cease-and-desist and blocked it. So a
  letter from LinkedIn is the point where continuing becomes a legal problem for Parley, not only
  for the recruiter.

**One further conflict:** Apollo's API terms forbid "using any API with LinkedIn automations". A
Parley that both calls Apollo and automates LinkedIn sends would be in breach of Apollo's terms
as well.

#### Recommendation

**What Parley can't do legitimately:**

- send connection requests, messages or InMail from a recruiter's account by API;
- read their LinkedIn inbox;
- search LinkedIn.

Every product that does is using the recruiter's session against section 8.2.

**The path:**

1. **Make the public pages match what's built.**
   - Replace "Parley sends the connection requests and messages you approve" with assisted
     sending: Parley drafts the note, opens the profile and puts the text on the clipboard, and
     the recruiter sends it.
   - That clears the launch blocker without new risk.
   - The Privacy Policy and Terms lose the clauses about a connected LinkedIn account.
2. **Make assisted sending quick.**
   - **Respect the limits.** Keep notes under 200 characters when the recruiter is on a free
     account; ask the recruiter's plan once.
   - **Order the work.** A LinkedIn queue in Needs you orders today's notes and opens each
     profile in turn.
   - **Mark as sent.** One key marks the note sent and moves to the next.
   - **Deep links.** The messaging compose deep link (`/messaging/compose/?recipient=`) is
     undocumented, and a body prefill isn't supported anywhere documented. Use the profile URL.
   - **Limits apply across channels.** LinkedIn sends count toward a separate LinkedIn daily
     limit, quiet hours and the shared block list, as the site promises.
3. **Notice replies from the recruiter's own mail.**
   - LinkedIn emails members about new messages and accepted invitations.
   - With `gmail.readonly`, the mail job can recognise those notifications from LinkedIn's
     sending addresses, match the sender's name to a contacted candidate, and post "Maya replied
     on LinkedIn" with a link to the conversation and a paste box.
   - This reads the recruiter's own mailbox for a feature they use, inside Limited Use.
   - Limitations: notification formats change, recruiters can turn them off, and name matching
     can be ambiguous, so it suggests a match rather than recording one.
   - This should be tested on real notifications before it's promised.
4. **Apply to the Talent partner programme** for CRM Connect once there are customers. It would
   add one-click export and InMail history, not sending. Don't plan around it.

**If automated sending is still wanted,** ship it as an opt-in beta only, on the conditions
Sourcewell's `linkedin-channel.md` set out:

- one recruiter click per send, sent at the time of the click;
- volumes well under the vendor's limits;
- written acknowledgement from the recruiter that it breaches LinkedIn's terms and risks their
  account;
- no company Recruiter seat without the employer's admin agreeing;
- no LinkedIn marks or "official" wording;
- a plan to switch it off within days of a letter;
- a DPA with the vendor.

On top of those, Apollo's clause means the beta and Apollo can't be used together.

**Cost:** Unipile would be about €5 per connected account a month. Engineering is small:
Sourcewell already built the adapter.

---

## 3. Agent orchestration and runtime

### 3.1 What Parley does now

**Runtime** (`agents/runtime.py`):

- One loop over the Messages API through a neutral conversation model.
- Tools take Pydantic inputs (sent as strict schemas, validated again before running) and run in
  a savepoint.
- Limits per run: 12 steps, 50,000 tokens, 90 seconds.
- A daily token allowance per search: 2 million by default, summed from `log`.
- Every step is a `run.step` log row under a `run_id`.
- `FakeLLM` scripts everything for tests and e2e.

**Claude client** (`agents/claude.py`):

- `claude-opus-5-5`;
- adaptive thinking and effort per role;
- strict tools with eager input streaming;
- prompt caching with explicit breakpoints;
- server-side refusal fallbacks;
- structured output for brief parsing, scoring and classification.

**Roles** (`agents/roles.py`): Planner, Sourcer and Writer, each a prompt plus a tuple of tools.
Shared tools (`IMPORT`, `SHOW_PEOPLE`) are reused across modules.

**Triggers.** The worker runs the background roles:

- `write` (draft the next step);
- `send`;
- `source`;
- `mail`;
- `reply` (classify and answer);
- `brief` (the morning summary).

Each claims due domain rows with `FOR UPDATE SKIP LOCKED`, records a marker in `log`, commits,
then runs the agent as a follow-up outside the lock. The chat endpoint runs the Planner directly
and streams.

**Handoffs** work in two ways:

- **Durable:** the Planner writes a domain marker, such as `draft.reset` or
  `search.source_requested`, and a worker job picks it up.
- **Inline:** `rewrite_answer` runs the Writer inside the Planner's run with only `draft_answer`
  and `show_reply`.

**Human approval** is not an agent pause.

- There's no send tool.
- An approved draft is a row with `status = 'approved'` and a `due_at`, and the send job acts on
  it after the checks.
- An agent can be gone for days and nothing waits on it.

This last point matters for the framework question. Most agent frameworks' durability features
exist to pause an agent mid-run for a human and resume it with its state intact. Parley's design
doesn't need that: each agent run is short (under 90 seconds), and everything that waits on a
person is ordinary state in Postgres.

### 3.2 What's missing

1. **Resumable multi-step background work.**
   - The source run will grow: per-provider searches, merge, pre-rank, enrich, find and verify
     emails, then score.
   - Today a crash mid-run loses that run's progress; the next morning's run starts over.
   - The catch-up scoring pattern (re-arm `next_source_at` to now) works but is specific to
     scoring.
2. **A generic job record.**
   - Each job derives its due set from domain rows plus log markers.
   - Each re-implements claiming, leasing and "lost request" detection (`replies.STALE_READ`,
     `SEND_LEASE`).
   - That's precise but costly to extend.
3. **Retries on model calls.** `ClaudeLLM` turns a 429, 529 or 5xx into `LLMError` at once. The
   Anthropic SDK retries some errors by default (`max_retries`, 2 by default in recent SDK
   versions); confirm Parley isn't overriding it and that streaming requests are covered.
4. **Tool scoping by declaration.**
   - Tools are scoped by which module's `TOOLS` list a role takes.
   - There's no declared effect (read, write, external call, spend), so budgets and audit can't
     reason about them.
5. **Run lineage.** An inline sub-run (the Writer inside the Planner) logs under its own role,
   with no link to the parent run.
6. **Provider spend** isn't in the budget (section 1.4).

### 3.3 Frameworks against plain code

Versions and prices are from each project's own pages on 2026-11-30, unless marked.

| Option | What it is | Python | Infra | Human approval | Fit for Parley |
|---|---|---|---|---|---|
| **Plain code + Postgres queue (current)** | Own loop on the Anthropic SDK; worker with `SKIP LOCKED` | Yes | None new | Domain state | Already built and tested; full access to every Claude feature on release |
| **DBOS Transact** 3.7.0, MIT | Library: decorators checkpoint workflow steps into your Postgres | Yes | Postgres only. Multi-process recovery is coordinated by its paid Conductor (Pro $99 a month) | `recv`/events, durable sleep | **Best candidate if one is adopted.** Same database, same process model. Conductor dependency for multi-worker recovery needs checking |
| **Absurd** (Earendil), Apache-2.0 | One SQL file of stored procedures; Python SDK; tasks, checkpoints, sleep, await-event | Yes | Postgres only | Await-event for days | Minimal and inspectable, but self-described "deliberately minimal": no scheduler, no partitioning yet |
| **Hatchet** 1.46, MIT | Durable task engine | Yes | Its own engine service on Postgres | Durable event waits | A second service to run. Cloud $30 per million runs after 1 million free |
| **Temporal** (temporalio 1.37) | Deterministic replay, activities, signals | Mature | A Temporal cluster or Temporal Cloud | Signals, Updates, long timers | The most proven, and the heaviest. Workflow determinism rules apply to all orchestration code. Startup credits of $6,000 exist |
| **Inngest** (Python SDK 0.5) | Step memoisation over HTTP | Yes, still 0.x | Inngest server (SSPL) or cloud | `wait_for_event`; runs capped at 30 days (free) or 90 (Pro) | A push model into FastAPI; licence and run caps matter |
| **Restate** (SDK 1.5) | Durable promises, journaling | Yes | Restate server (BSL 1.1) | Awakeables | Another server; BSL licence |
| **Pydantic AI** 2.77, MIT | Agent framework: typed tools, deferred tools for approval, durable backends (Temporal, DBOS, Prefect, Absurd and others) | Yes | Whatever backend you choose | `requires_approval` and `DeferredToolRequests` | Good design, but replaces a runtime that works and the `FakeLLM` harness the e2e suite depends on. Worth borrowing ideas from |
| **OpenAI Agents SDK** 0.26 | Agents, handoffs, guardrails; Claude through LiteLLM; Temporal integration | Yes, pre-1.0 | Optional Temporal | `needs_approval`, serialisable `RunState` | Running Claude through a translation layer risks losing adaptive thinking, effort, cache breakpoints and refusal fallbacks, which `claude.py` uses directly |
| **LangGraph** 1.2, MIT | Graph of nodes, checkpointer, `interrupt()` | Yes | Postgres checkpointer; LangSmith Deployment for hosting | `interrupt` and `Command(resume=)` | Checkpoints aren't a queue; you still run workers and timers. The graph abstraction adds little to three roles with short runs |
| **Mastra** 1.x | TypeScript agents and workflows, suspend and resume | **No** | Node service | Yes | Would mean a second backend language. Not a fit |
| **Claude Managed Agents** (beta) | Anthropic-hosted sessions, custom tools run in your app, permission policies | Via API | Anthropic's | Per-tool confirmation | Tools still live in Parley. Not eligible for zero data retention unless self-hosted. $0.08 per session-hour. How long a session can wait for a tool result is unverified |
| **Claude Agent SDK** | Library around the Claude Code runtime | Yes | A process per agent | Hooks and permissions | Built for agents that work on files and shells. Heavier than needed |
| **Trigger.dev** v4 | Durable tasks with waitpoints | No (TypeScript) | Service or cloud | Waitpoint tokens | Not a fit for a Python backend |

**Verdict.**

- **Don't adopt a framework now.** None of them supplies what Parley still has to build itself:
  - send idempotency against Gmail;
  - per-recruiter daily limits and quiet hours;
  - token and credit budgets;
  - recruiter isolation.
  The OpenAI Agents SDK's own documentation says approval "does not guarantee exactly-once
  execution" and tells you to use idempotency keys.
- **What a framework would add** is step checkpointing for the source pipeline, and a uniform
  task record.
- **If that's needed,** DBOS is the closest fit: a library on the database Parley already has.
  Absurd is the minimal alternative.
- **Both are a contained experiment:** wrap the source run's steps, and leave chat, write, send,
  mail, reply and brief as they are.

### 3.4 The design going forward

#### One tool registry, scoped per role

Each tool is declared once, with what it touches. A role is an allow-list of names.

```python
@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    run: Callable[[RunContext, Any], Awaitable[JsonObject]]
    effects: frozenset[Literal["read", "write", "external", "spend", "show"]]
    needs: Literal["search", "user"] = "search"      # what the context must hold
    spend: Literal["pdl", "apollo", "findymail", "millionverifier"] | None = None

REGISTRY: dict[str, Tool] = {t.name: t for t in (*planner.TOOLS, *sourcer.TOOLS, *writer.TOOLS)}

ROLES = {
    "planner": Role(tools=("read_brief", "set_brief_section", "start_search", "read_candidates",
                           "find_people", "rewrite_draft", "rewrite_answer", "show_plan", ...)),
    "sourcer": Role(tools=("import_candidates", "search_people", "enrich_profile",
                           "score_candidate", "show_people")),
    "writer":  Role(tools=("find_email", "verify_email", "draft_message", "classify_reply",
                           "draft_answer", "hand_off", "show_draft", "show_reply")),
}
```

**What this gives:**

- **Shared tools need no special handling.** A tool used by two roles (`import_candidates`,
  `show_people`) is just named in both lists.
- **Effects are checkable:**
  - a test asserts that no tool with `external` effect on a send path exists;
  - a narrowed sub-run can be limited to `read` and `show`;
  - `spend` tools check the search's provider budget before they run.
- **The cache stays stable.** The tool list each role sends is still a stable, sorted tuple, so
  the prompt cache prefix doesn't change.

#### Handoffs between agents

Keep both kinds and make the rule explicit.

```mermaid
flowchart TB
  R[Recruiter message] --> P[Planner run]
  P -- inline, recruiter waiting, short --> W1[Writer sub-run<br/>narrowed tools<br/>parent_run_id]
  P -- durable, can wait --> M[(domain marker<br/>draft.reset /<br/>search.source_requested)]
  M --> J[Worker job claims]
  J --> W2[Writer or Sourcer run]
  W2 --> D[(draft row)]
  D --> A{Recruiter approves?}
  A -- yes --> S[Send job<br/>checks, two-phase send]
  A -- no --> X[Discard or rewrite]
  S --> G[Gmail]
  G --> MJ[Mail job records reply]
  MJ --> RJ[Reply job: classify,<br/>Writer drafts answer]
  RJ --> D
```

- **Inline:**
  - Use it when the recruiter is waiting in chat and the sub-task fits in the parent's remaining
    time and budget.
  - It runs through one helper:
    `delegate(ctx, role, task, tools=subset, budget=share) -> RunFinished`.
  - The helper:
    - starts a child `RunContext` with a new `run_id`;
    - records `parent_run_id` on its `run.step` rows;
    - charges its tokens to the parent's run budget and to the same daily allowance;
    - narrows the tools to the subset.
  - `rewrite_answer` becomes the first caller.
- **Durable:** use it for anything that can wait, or that a later worker tick would do anyway.
  The handoff is the domain marker, which is already idempotent because the job's due query keys
  on it.

#### Durable steps for long background work

For the source pipeline, add a small `task` table rather than more log-marker conventions:

```sql
create table task (
  id          uuid primary key default uuidv7(),
  user_id     uuid not null references "user" on delete cascade,
  kind        text not null,                 -- 'source', later others
  key         text not null,                 -- idempotency key, e.g. 'source:<search>:<date>'
  state       jsonb not null default '{}',   -- completed steps and their outputs (ids, not data)
  status      text not null default 'due' check (status in ('due','running','waiting','done','failed')),
  run_after   timestamptz not null default now(),
  lease_until timestamptz,
  attempts    int not null default 0,
  created_at  timestamptz not null default now(),
  unique (user_id, kind, key)
);
```

**How it works:**

- A source task records each finished step in `state`:
  - which provider pages were fetched (the responses sit in `provider_fetch`);
  - which candidates were added;
  - which were enriched and scored.
- A restart resumes from the last finished step.
- The unique key stops a second task for the same search and day.
- The worker claims tasks with the existing `SKIP LOCKED` pattern and a lease.

This is the part a library like DBOS would replace. Building it by hand is about a day's work and
keeps one model of the world. Adopting DBOS is the alternative if more pipelines like this appear.

**What stays as it is:** sends, mail sync, replies, writes and the brief keep their current
domain-driven jobs. They're short and already correct.

#### Budgets and limits

| Limit | Today | Add |
|---|---|---|
| Per run | 12 steps, 50k tokens, 90 s | Child runs share the parent's budget |
| Per search per day | 2M tokens | Provider credits per provider (1.4), shown in Settings |
| Per recruiter per day | Email `daily_limit`, quiet hours | A LinkedIn daily limit for assisted sends; a ramp-up for new Gmail connections |
| Platform | None | A global daily token ceiling as a kill switch, and an alert on spend rate |

**Accounting:**

- Token and credit sums come from `log` with a JSON cast. That's fine at pilot scale.
- When it isn't, add a `usage(user_id, search_id, day, kind, amount)` rollup written in the same
  transaction as the log row.

#### Retries and idempotency

- **Model calls:**
  - Retry 429, 529 and connection errors with exponential backoff and jitter, two or three
    times, inside `ClaudeLLM`, and only before any streamed output has reached the recruiter.
  - Mid-stream failures stay errors, as now.
- **Tools that call providers:**
  - Retry transient errors once inside the adapter.
  - Read the 24-hour response cache first, so a retried step doesn't spend twice.
- **Sends:** the current two-phase marker, plus Sent-folder reconciliation (2.1). Gmail has no
  idempotency key, so the Message-ID is the key.
- **Inbound:** the unique `(user_id, external_id)` index already makes recording idempotent. A
  LinkedIn notification match (2.2) would use the notification's Gmail id the same way.

#### Observability

- **Source of truth.** `log` is a good trace store already: every step, tool call summary, usage
  and status under a `run_id`. Keep it as the source of truth, because it's inside the database
  that recruiter isolation and deletion already cover.
- **Third-party trace stores.** Send model inputs and outputs only to a store covered by a DPA
  and deletion. The Sentry setup already excludes them on purpose.
  - Langfuse can be self-hosted (Langfuse was acquired by ClickHouse in January 2026 and its core
    remains open source). Self-hosting needs ClickHouse, Redis and object storage (unverified).
  - Logfire self-hosting is Enterprise only.
- **Run viewer.** For a pilot, a small internal page over `log` grouped by `run_id` is enough.
- **OpenTelemetry.** The GenAI agent span conventions (`invoke_agent`, `execute_tool`) are still
  marked Development. Name the fields the same way in `run.step` data, so exporting later is a
  mapping.
- **Metrics worth a dashboard:**
  - runs by status;
  - tokens and credits per search per day;
  - send outcomes by check;
  - `unconfirmed` count;
  - mail sync lag;
  - reply classification confidence.

#### Evals

`make eval` covers brief quality, scoring agreement, draft checks and reply classification
against stand-in judgements. Add:

1. **Recruiter edits as data.** The difference between a drafted message and what the recruiter
   approved is a labelled example. Store it, with consent in the Terms, and sample it into the
   draft eval.
2. **Trace replay.** Turn a recorded `run.step` sequence into a `FakeLLM` script to reproduce a
   bad run in a test.
3. **Tool-choice checks.** Given a trigger, did the Sourcer search before scoring, stay within
   budget, and show the card? These are assertions over the log, cheap to run with the fake.
4. **Real judgements.** A pilot recruiter's own judgements, as `plan.md` already notes.

### 3.5 Risks and open questions

- The `task` table adds a third job pattern beside domain-driven jobs and log markers. Limit it
  to multi-step pipelines.
- The Gmail AI Tools Addendum (2.1) might touch how Parley may call Gmail. Read it before launch.
- Long Claude outages: runs fail cleanly and notices explain it. A global circuit breaker would
  stop the worker spending retries during an outage.
- Whether DBOS Transact recovers a crashed worker's workflows without Conductor in a multi-worker
  deployment wasn't confirmed. Check before choosing it.

---

## 4. Phased build order

Each phase is small enough to finish with every check passing, in the style of `plan.md`'s
milestones.

| Phase | Work | Why first |
|---|---|---|
| **0. Decisions and paperwork** (no code) | Domain; Google brand and restricted-scope verification and a CASA lab; Findymail credit plan; questions to PDL (employment clause, BYO in a product) and Apollo (internal use); counsel on PDL ADUP, CASL for found addresses and Article 14 wording; LinkedIn decision | Google's review takes weeks; the domain blocks it; the LinkedIn and Apollo answers change the site and the provider list |
| **1. Site and LinkedIn copy** | Rewrite the LinkedIn sections of the site, Privacy Policy and Terms to assisted sending; Limited Use statement | Clears the launch blocker in `plan.md` §15 without new risk |
| **2. Storage hygiene** | `origin.key_owner` and `email_source`; retention job for unengaged provider-sourced candidates; PDL subject-request sweep; erasure across searches; hashed platform-wide blocks; key-removal flow | Needed before real candidate data accumulates |
| **3. Gmail hardening** | Sent-folder reconciliation of `unconfirmed`; RISC events; revoke on account deletion; domain DNS check; new-connection ramp; send spacing; bounce-rate brake | Small, contained, and makes the pilot safer |
| **4. Search fan-out** | Parallel providers with deadlines; per-provider query translation; PDL known-id exclusion; `provider_fetch` cache; deterministic pre-rank; enrich top N; per-search credit budgets and Settings display | The biggest cost lever for recruiters' own credits |
| **5. Runtime upkeep** | Tool registry with effects; `delegate()` with `parent_run_id`; model-call retries; `task` table for the source pipeline (or a DBOS trial); usage rollup if needed | Makes phase 4's longer pipeline resumable |
| **6. LinkedIn assist** | LinkedIn queue in Needs you; free-account note length; LinkedIn daily limit; notification-email reply detection (after testing on real mail) | Improves the channel that stays manual |
| **7. Identity and rediscovery** | `person` table per recruiter; `search_pipeline` tool; full-text search; optional embeddings | Valuable once recruiters have history |
| **Later** | Outlook through Graph; Gmail Pub/Sub push if polling lags; Talent partner application; any opt-in LinkedIn beta, only if decided | Not needed for the pilot |

---

## 5. Risks in one place

| Risk | Effect | Mitigation |
|---|---|---|
| Google verification or CASA takes longer than planned | Pilot stuck at 100 test users with 7-day grants | Start in phase 0; option C (Reply-To) as a fallback if it slips badly |
| PDL's employment-evaluation clause applies to scoring | Breach of PDL's policy on the recruiter's key | Counsel; ask PDL; score from recruiter-added data if needed |
| Apollo says Parley's use isn't internal | Apollo has to go | Ask before launch; PDL plus imports still work |
| Recruiters keep provider data indefinitely through Parley | Breach of PDL §1.3, GDPR storage limitation | Retention job (phase 2) |
| LinkedIn copy on the site overpromises | Misleading customers; pressure to automate | Phase 1 rewrite |
| An opt-in LinkedIn automation beta | Recruiter accounts restricted; cease-and-desist exposure for Parley; Apollo terms breach | Don't ship by default; conditions in 2.2 if shipped |
| Repeat PDL charges on daily runs | Recruiters' credits drain | Known-id exclusion and cache (phase 4) |
| Deliverability on company domains | Bounces and spam reports hurt the recruiter's domain | Verification, ramp-up, bounce brake, DNS check |
| Gmail's 2027 AI Tools Addendum | Possible quota or access constraints | Read it before launch |

---

## 6. Decisions for Naib

1. **LinkedIn.** Change the site to assisted sending (recommended), or ship an opt-in automated
   beta through Unipile with the conditions in 2.2 and without Apollo in the same account.
2. **Gmail verification.** Start restricted-scope verification and choose a CASA lab now, which
   needs the domain first. Or launch on option C (`gmail.send` with a Parley Reply-To) and verify
   later, or use a vendor's verified app (option D).
3. **Apollo.** Keep it pending Apollo's answer on internal use, or drop it from launch and keep
   PDL plus imports.
4. **Retention numbers.** 30 days after a search closes and 90 days for unengaged people on a
   live search, or other values.
5. **PDL scoring.** Whether to wait for counsel before scoring PDL-sourced people, or to score
   with the human approval already in place and accept the risk until counsel answers.
6. **Durable steps.** A hand-built `task` table, or a DBOS trial for the source pipeline.
7. **An eighth table.** Whether the `person` table (phase 7) is worth relaxing the seven-table
   rule.

---

## Sources

All accessed 2026-11-30 unless marked. "Secondary" means a third-party page or a search snippet,
not the provider's own page.

**People Data Labs**

- Services Subscription Agreement (effective 2026-08-06):
  https://privacy.peopledatalabs.com/policies?name=services-subscription-agreement
- Acceptable Data Use Policy (effective 2026-04-02):
  https://privacy.peopledatalabs.com/policies?name=acceptable-data-use-policy
- How credits work: https://docs.peopledatalabs.com/support/billing/how-credits-work
- Person Search FAQ (excluding known ids):
  https://docs.peopledatalabs.com/docs/faqs-person-search-api
- Person Search reference: https://docs.peopledatalabs.com/docs/reference-person-search-api.md
- Usage limits: https://docs.peopledatalabs.com/docs/usage-limits.md
- Compare plans: https://docs.peopledatalabs.com/support/billing/compare-plans
- Data sources: https://docs.peopledatalabs.com/docs/data-sources

**Apollo**

- Terms of Service (updated 2026-08-10): https://www.apollo.io/terms
- Pricing: https://www.apollo.io/pricing
- About credits: https://www.apollo.io/pricing/about-credits
- People API search: https://docs.apollo.io/reference/people-api-search
- People enrichment: https://docs.apollo.io/reference/people-enrichment
- Rate limits: https://docs.apollo.io/reference/rate-limits
- Endpoint deprecation thread (secondary):
  https://community.clay.com/x/support/dr4xc6lhkk7g/apollo-api-endpoint-deprecation-use-new-apisearch

**Findymail and MillionVerifier**

- Findymail terms (updated 2024-05-23): https://www.findymail.com/terms-conditions/
- Findymail acceptable use policy: https://www.findymail.com/acceptable-use-policy
- Findymail pricing: https://www.findymail.com/pricing/
- Findymail API: https://app.findymail.com/docs/
- MillionVerifier terms (published 2026-10-19):
  https://www.millionverifier.com/policies/terms-of-service/
- MillionVerifier pricing: https://www.millionverifier.com/
- MillionVerifier API: https://developer.millionverifier.com/

**Law**

- GDPR Article 14 (unofficial mirror): https://gdpr-info.eu/art-14-gdpr/
- PIPEDA: https://laws-lois.justice.gc.ca/eng/acts/P-8.6/page-1.html
- Regulations Specifying Publicly Available Information, SOR/2001-7:
  https://laws-lois.justice.gc.ca/eng/regulations/SOR-2001-7/page-1.html
- OPC consent guidelines:
  https://www.priv.gc.ca/en/privacy-topics/collecting-personal-information/consent/gl_omc_201805/
- CASL: https://laws-lois.justice.gc.ca/eng/acts/E-1.6/page-1.html and
  https://laws-lois.justice.gc.ca/eng/acts/E-1.6/page-2.html
- CASL regulations, SOR/2012-36:
  https://laws-lois.justice.gc.ca/eng/regulations/SOR-2012-36/page-1.html

**Gmail and Google**

- Gmail scopes: https://developers.google.com/workspace/gmail/api/auth/scopes
- messages.send: https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/send
- history.list: https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.history/list
- messages.list: https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list
- Message resource (threading): https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages
- Sending guide: https://developers.google.com/workspace/gmail/api/guides/sending
- Push notifications: https://developers.google.com/workspace/gmail/api/guides/push
- Sync guide: https://developers.google.com/workspace/gmail/api/guides/sync
- Quotas and tiers: https://developers.google.com/workspace/gmail/api/reference/quota
- Workspace tools safety: https://developers.google.com/workspace/tools-safety
- Restricted scope verification:
  https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification
- Verification FAQ and timelines: https://support.google.com/cloud/answer/13463817
- Annual recertification: https://support.google.com/cloud/answer/13463816
- Assurance levels: https://support.google.com/cloud/answer/13465431
- Unverified apps: https://support.google.com/cloud/answer/7454865
- Testing status: https://support.google.com/cloud/answer/15549945
- CASA authorised labs: https://www.appdefensealliance.org/certification/authorized-labs
- Google API Services User Data Policy:
  https://developers.google.com/terms/api-services-user-data-policy
- Workspace API user data policy:
  https://developers.google.com/workspace/workspace-api-user-data-developer-policy
- OAuth 2.0 and refresh token expiry: https://developers.google.com/identity/protocols/oauth2
- Revocation: https://developers.google.com/identity/protocols/oauth2/web-server
- Cross-Account Protection (RISC): https://developers.google.com/identity/protocols/risc
- Pub/Sub push authentication:
  https://docs.cloud.google.com/pubsub/docs/authenticate-push-subscriptions
- Gmail sending limits: https://support.google.com/mail/answer/22839
- Workspace sending limits:
  https://knowledge.workspace.google.com/admin/gmail/gmail-sending-limits-in-google-workspace
- Sender guidelines: https://support.google.com/a/answer/81126
- Sender guidelines FAQ: https://support.google.com/a/answer/14229414
- Gmail Program Policies: https://support.google.com/mail/answer/16734397
- Google Health API verification costs (secondary, search snippet):
  https://developers.google.com/health/app-verification
- TAC Security pricing (secondary): https://tacsecurity.com/?p=16935

**Email alternatives**

- Microsoft Graph sendMail: https://learn.microsoft.com/en-us/graph/api/user-sendmail
- Graph throttling: https://learn.microsoft.com/en-us/graph/throttling-limits
- Publisher verification:
  https://learn.microsoft.com/en-us/entra/identity-platform/publisher-verification-overview
- Nylas pricing: https://www.nylas.com/pricing/
- Unipile pricing: https://www.unipile.com/pricing-api/

**LinkedIn**

- User Agreement (effective 2025-11-03): https://www.linkedin.com/legal/user-agreement
- Professional Community Policies: https://www.linkedin.com/legal/professional-community-policies
- Prohibited software: https://www.linkedin.com/help/linkedin/answer/a1341387
- Automated activity restrictions: https://www.linkedin.com/help/linkedin/answer/90586
- Invitation limits: https://www.linkedin.com/help/linkedin/answer/4800 and
  https://www.linkedin.com/help/billing/answer/a550555
- Invitation notes: https://www.linkedin.com/help/linkedin/answer/a563153
- InMail credits: https://www.linkedin.com/help/linkedin/answer/a541643
- Recruiter Corporate InMail (secondary, search snippet):
  https://www.linkedin.com/help/linkedin/answer/a417251
- Recruiter System Connect:
  https://learn.microsoft.com/en-us/linkedin/talent/recruiter-system-connect
- Talent Solutions: https://learn.microsoft.com/en-us/linkedin/talent/
- Apply Connect:
  https://learn.microsoft.com/en-us/linkedin/talent/apply-connect/apply-connect-overview
- Partner application:
  https://business.linkedin.com/talent-solutions/ats-partners/partner-application
- Messages API:
  https://learn.microsoft.com/en-us/linkedin/shared/integrations/communications/messages
- Sales Navigator API: https://learn.microsoft.com/en-us/linkedin/sales/
- Share plugin:
  https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/plugins/share-plugin
- Proxycurl action: https://news.linkedin.com/2025/linkedin-takes-legal-action-to-defend-member-privacy
- hiQ settlement (secondary):
  https://newmedialaw.proskauer.com/2022/12/08/hiq-and-linkedin-reach-proposed-settlement-in-landmark-scraping-case/
- ProAPIs case (secondary): https://www.law360.com/cases/68de9ea5043f17a5733e2cb8 and
  https://news.bloomberglaw.com/artificial-intelligence/linkedin-strikes-deal-to-settle-scraping-battle-with-startup
- Vendor page removals (secondary):
  https://martech.org/a-pair-of-lead-gen-providers-have-disappeared-from-linkedin/
- Extension scanning (secondary, press):
  https://www.bleepingcomputer.com/news/security/linkedin-secretely-scans-for-6-000-plus-chrome-extensions-collects-data
- Unipile LinkedIn docs: https://developer.unipile.com/docs/linkedin
- Unipile sending: https://developer.unipile.com/docs/send-messages
- Unipile accepted invitations: https://developer.unipile.com/docs/detecting-accepted-invitations.md
- Unipile limits (vendor figures):
  https://developer.unipile.com/docs/provider-limits-and-restrictions.md
- Linked API comparison (competitor page): https://linkedapi.io/vs/unipile.md
- HeyReach pricing: https://www.heyreach.io/pricing
- La Growth Machine pricing: https://lagrowthmachine.com/pricing/
- *Facebook v. Power Ventures* (9th Cir. 2016):
  https://law.justia.com/cases/federal/appellate-courts/ca9/13-17102/13-17102-2016-12-09.html
  (cited through Sourcewell's `linkedin-channel.md`, not re-read)

**Agent frameworks and infrastructure**

- Mastra: https://mastra.ai/blog/announcing-mastra-1, https://github.com/mastra-ai/mastra,
  https://www.mastra.ai/pricing
- LangGraph: https://pypi.org/project/langgraph/,
  https://docs.langchain.com/oss/python/langgraph/interrupts (secondary, snippet),
  https://www.langchain.com/langsmith-pricing
- Pydantic AI: https://pypi.org/project/pydantic-ai/,
  https://pydantic.dev/docs/ai/integrations/durable_execution/overview/,
  https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/
- OpenAI Agents SDK: https://pypi.org/project/openai-agents/,
  https://openai.github.io/openai-agents-python/human_in_the_loop/,
  https://docs.temporal.io/develop/python/integrations/openai-agents
- Anthropic: https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-runner (secondary,
  snippet), https://code.claude.com/docs/en/agent-sdk/overview,
  https://pypi.org/project/claude-agent-sdk/,
  https://platform.claude.com/docs/en/managed-agents/overview,
  https://platform.claude.com/docs/en/managed-agents/tools,
  https://claude.com/platform/claude-managed-agents
- Temporal: https://pypi.org/project/temporalio/, https://temporal.io/pricing
- Inngest: https://pypi.org/project/inngest/, https://www.inngest.com/pricing,
  https://www.inngest.com/docs-markdown/self-hosting, https://github.com/inngest/inngest
- Restate: https://pypi.org/project/restate-sdk/,
  https://raw.githubusercontent.com/restatedev/restate/main/LICENSE, https://restate.dev/cloud
- Hatchet: https://pypi.org/project/hatchet-sdk/, https://hatchet.run/pricing
- DBOS: https://pypi.org/project/dbos/, https://www.dbos.dev/pricing
- Absurd: https://lucumr.pocoo.org/2025/11/3/absurd-workflows/,
  https://lucumr.pocoo.org/2026/4/4/absurd-in-production/,
  https://github.com/earendil-works/absurd
- Prefect: https://www.prefect.io/pricing
- Trigger.dev (secondary, snippet): https://trigger.dev/blog/trigger-v4-ga
- Langfuse: https://langfuse.com/blog/joining-clickhouse, https://langfuse.com/pricing
- Logfire: https://pydantic.dev/logfire/pricing
- Braintrust: https://www.braintrust.dev/pricing
- OpenTelemetry GenAI conventions:
  https://github.com/open-telemetry/semantic-conventions-genai

**Earlier internal research**

- Sourcewell `.docs/people-data-apis.md`, `people-data-providers.md`, `linkedin-channel.md` and
  `agent-architecture.md` (checked 2026-11-27, read from disk).
