# Email finding and verification

Parley finds a candidate's work email and checks it before the recruiter's mailbox sends to it.
Both calls run on our own platform keys, today Findymail for finding and MillionVerifier for
checking. This folder looks at whether those two are sound choices and what the alternatives
are. Written 2026-12-02 from vendors' terms, privacy policies, API docs and pricing pages.
Prices and accuracy figures are the vendors' own unless marked otherwise.

- [finders.md](finders.md): Findymail and 13 alternatives.
- [verifiers.md](verifiers.md): MillionVerifier and 14 alternatives.
- [clay.md](clay.md): Clay's API, its terms, and how Wrangle appears to use it.
- [../competitors/vendors.md](../competitors/vendors.md): which of these the recruiting tools,
  Clay and the sales tools actually use.

Findymail is more established than its own documents suggest: Clay's guide places it first after
a free pattern guess, and Apollo offers it in its waterfall. ZeroBounce is Clay's default
verifier. MillionVerifier isn't built into Clay, Apollo or any recruiting tool we checked.

## What matters for Parley

We call these services from our server, for many recruiters, and store the result on the
candidate. That is embedded use, and most vendors' standard terms only allow internal use by
the customer's own team. So the first filter is what the terms say about embedding, ahead of
price or accuracy.

Two other points narrow the field:

- **How a LinkedIn URL is resolved.** France's CNIL fined Kaspr €240,000 in December 2024 for
  collecting contact details from LinkedIn through a Chrome extension, and LinkedIn has sued
  Proxycurl (shut down under an injunction in 2025) and ProAPIs. A finder that looks a LinkedIn
  URL up in its own index is safer than one that scrapes LinkedIn when we call it. Few vendors
  say which they do, so we should ask in writing.
- **Sourced addresses.** Kickbox and Emailable forbid verifying addresses collected from the web
  or without the person's opt-in, which describes every candidate email Parley handles.
  NeverBounce's API guidelines forbid checking stored addresses one at a time. Those three are
  out unless we negotiate.

## Findings

**Findymail** isn't a scam, and there's no lawsuit, regulator action or breach on record. The
concerns are real, though. It doesn't say where its data comes from, its DPA treats the emails
it returns as our data, and its acceptable use policy bans use "for the benefit of a third
party" while its pricing page says credit plans allow embedding.

**MillionVerifier** isn't a scam either. It changed owner in 2026: Southern Vector Limited, a New
Zealand company, bought it from the Hungarian operator, with no public announcement. It has no
SOC 2 or ISO certification, about 40 subprocessors including proxy networks, and weak catch-all
handling. In a September 2026 test of 8,000 catch-all addresses it gave no verdict on 59.6% and
was right on 18.9%. That test was run by a competitor, Anymail Finder, which published its
dataset.

## Recommendation

| Role | First choice | Why | Alternatives |
|---|---|---|---|
| Finding | **LeadMagic** or **Anymail Finder** | Both allow embedding and storing results in their standard terms, take a LinkedIn URL and charge only when an email is found | Hunter, with a written OK on embedding; Icypeas |
| Checking | **ZeroBounce** on its Integration Partner Program | SOC 2 Type 2 and ISO 27001, an EU endpoint, resolves some catch-alls, never charges for unknowns | Clearout; Reoon on price |
| Catch-alls | **BounceBan**, only for addresses that come back catch-all | The only service that resolves most catch-alls without sending a message | Anymail Finder's own verification |

Anymail Finder is worth a closer look as a single provider. It never returns risky addresses,
verifies before it charges, and scored highest in the catch-all test above, although that was its
own test. If its result holds on our data, it could replace both Findymail and MillionVerifier.

Before switching, run a sample of real candidate addresses through two or three finalists.
Corporate Google Workspace and Microsoft 365 domains are often catch-all, and that is where the
services differ most.

## Questions to settle in writing

- LeadMagic and Anymail Finder: how a LinkedIn URL lookup is resolved.
- Hunter: confirmation that embedded use is allowed and isn't a "competitive service".
- ZeroBounce: partner terms covering platform-key use and stored results, and the cost of
  Verify+ for catch-alls.
- BounceBan: written approval for embedding, and a signed DPA.
- Findymail, if we stay: an addendum that overrides the acceptable use policy, and a statement of
  where its data comes from.
