# Competitors

How four AI sourcing tools get their people data, what they ask users to connect, and what that
means for Parley. Written 2026-12-02 from each vendor's public website, help centre and
`llms.txt`. Figures such as database sizes and reply rates are the vendors' own claims and have
not been checked independently.

| Tool | Notes | Profile data | Contact data | User connects | LinkedIn |
|---|---|---|---|---|---|
| Pin | [pin.md](pin.md) | Own index, 850M+ | 1 credit per email or phone | Gmail or Outlook | Manual tasks |
| Wrangle | [wrangle.md](wrangle.md) | Own index, 800M+, plus team network and ATS | Credits, 5 per email found | Google or Outlook, ATS | Scale plan only, mechanism not published |
| Metaview | [metaview.md](metaview.md) | Licensed from unnamed vendors, plus ATS and interview notes | Included | Work Gmail or Outlook, ATS | Reminders only |
| Juicebox | [juicebox.md](juicebox.md) | 800M+ from 30+ sources | Included, 200M+ with contacts | Gmail or Outlook | Manual tasks |
| Parley today | | PDL and Apollo on the recruiter's own key | Findymail and MillionVerifier on our keys | Gmail plus two data-provider keys | Manual tasks |

[vendors.md](vendors.md) lists the data, email and sending vendors behind these tools and others
(Gem, hireEZ, SeekOut, Loxo, Workable, Clay, Apollo), taken from their subprocessor lists.
People Data Labs is the most common profile source, including for Pin.

## What they have in common

- **The vendor holds the data.** None of the four asks users for a data-provider account or
  API key. Search runs on the vendor's own index or licensed data, and the user never sees
  which supplier is behind it.
- **Contacts are metered, search mostly isn't.** Pin charges one credit for each email or phone
  number revealed. Wrangle charges five credits per email found and refunds them when none is
  found. Searching inside the app is free on paid plans for both.
- **Email goes out from the recruiter's own mailbox.** All four connect Gmail and Outlook and
  send in the recruiter's name. Replies stop the remaining steps.
- **LinkedIn stays manual.** Pin, Metaview and Juicebox turn LinkedIn steps into tasks with a
  drafted message that the recruiter sends from their own account. Wrangle offers LinkedIn steps
  on its $499 plan without saying how they are sent. LinkedIn took Pin's company page and its
  CEO's profile down from September to November 2026, which shows the risk of anything more
  automated.
- **The ATS is both a source and a destination.** Wrangle and Metaview search the customer's
  ATS alongside their own data. Pin and Wrangle push candidates back into it.

## Where Parley differs

Pin and Wrangle are the closest to what we want: sign in with Google or Microsoft, connect a
mailbox, describe the role and get a shortlist. The main gap is setup. A Parley recruiter has to
open accounts with People Data Labs and Apollo and paste in keys before the first search.

That choice was deliberate, made on a cautious reading of the vendors' standard terms
([`../backend-core-2026-11-30.md`](../backend-core-2026-11-30.md) §1.2). PDL's agreement forbids
resale and sublicensing and limits caching to one end user per record, although its §2.2.1 does
allow displaying data to our own customers' users, with conditions. Apollo's pricing page says
its data can't power external products under standard terms. Running both on the recruiter's
own key keeps each recruiter as the customer of record. PDL names Pin, hireEZ and SeekOut as
customers, and Gem and Loxo list it as a subprocessor ([`vendors.md`](vendors.md)), so a
commercial agreement with PDL is the likely route, not a dead end.

Findymail and MillionVerifier already run on our keys. Findymail's pricing page allows
embedding on credit plans, but its acceptable use policy contradicts that, and both are under
review in [`../email-data/`](../email-data/README.md).

Matching Pin and Wrangle therefore needs commercial agreements before it needs code:

1. **A data licence we hold.** An agreement with People Data Labs that covers running it on our
   key for every recruiter, or a different search provider whose terms allow it. Apollo would need a Custom plan or its
   partner programme, or could be dropped from launch.
2. **Credits for contact lookups.** One credit per email or phone revealed, refunded when nothing
   is found, with search left free. The credit tables already exist; the change is in what we
   charge for.
3. **One sign-in that connects the mailbox.** Google or Microsoft sign-in with the send scope on
   the same consent screen, which means adding Outlook sending alongside Gmail.
4. **Start from a job title and company.** The Planner drafts the criteria and asks its
   questions, as Pin does. Our Planner already works this way, so this is onboarding design.

Calendar booking for interested replies, a shortlist link for hiring managers and ATS sync are
the next features both of them have that we don't.
