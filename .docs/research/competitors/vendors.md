# Which vendors they use

The data, email and sending vendors behind the recruiting tools and the sales tools that
recruiters and growth teams use alongside them. Researched 2026-12-02. The strongest evidence is a
company's own subprocessor list, which GDPR requires it to publish, followed by its DPA, help
docs and a vendor's customer page. Marketing pages and competitors' posts are weaker and are
marked.

Several lists are clearly incomplete. Metaview and Findem name only hosting and AI providers even
though both sell contact data, so a vendor missing from a list doesn't mean it isn't used.

## Recruiting tools

| Tool | Profile data | Email finding | Verification | Mailbox and sending | LinkedIn |
|---|---|---|---|---|---|
| Pin | People Data Labs (PDL's customer page) | Not named | Not named | Recruiter's Google or Outlook; Loops for its own mail | Unipile as an optional subprocessor; ATS LinkedIn URLs through Kombo |
| Wrangle | "RapidAPI and selected RapidAPI providers" for profile enrichment; Perplexity and Parallel for web research | Clay, "where enabled" | Not named, possibly inside Clay | Google and Microsoft 365; Resend for its own mail | No automation vendor listed |
| Juicebox | Licensed from unnamed providers | ContactOut, RocketReach "and more" | Kickbox | Nylas for the mailbox; SendGrid | Manual tasks; a Chrome extension reads the profile on screen |
| Metaview | Unnamed providers | Unnamed; 3 credits per email, 10 per phone | Not named | Not named | Reminders only |
| Gem | People Data Labs, Mixrank | ContactOut, Nymeria, Aeroleads; premium lookup needs a LinkedIn URL | Not named | Recruiter's Gmail or Outlook | InMail copied by hand, then marked sent |
| hireEZ | People Data Labs (PDL's customer page) | Not named | Not named | Not named | Chrome extension |
| SeekOut | People Data Labs (PDL's customer page) | Several providers queried live, no stored contact database | Not named | Not named | Not named |
| Loxo | People Data Labs | Clearbit | Not named | Nylas; Mailgun | Not named |
| Workable | Coresignal; PDL case study | ContactOut, RocketReach | Not named | Mailgun | Not named |
| Dweet Nova | Unnamed providers | Not named | Not named | Not named | Unipile for outreach and LinkedIn Recruiter |
| Findem | Not named | Not named | Not named | AWS | Not named |

Gem's vendor list comes from help pages that now return 404 and were read through search
snippets, so treat it as historical. Moonhub shut down in June 2025. LinkedIn's Hiring Assistant
runs on LinkedIn's own member data.

## Clay and sales tools

| Tool | Email finding | Verification |
|---|---|---|
| Clay | A waterfall it describes as 100+ providers. Its own guide shows a free pattern guess, then Findymail, Hunter, Wiza and Enrow. LeadMagic, Icypeas, Prospeo, Dropcontact, PDL, Apollo and others are available. | ZeroBounce by default. Also DeBounce, NeverBounce, LeadMagic, Icypeas, Findymail, and BounceBan on the customer's own key for catch-alls. MillionVerifier isn't built in. |
| Apollo | Its own database first, then a waterfall that includes Findymail, Hunter, Icypeas, LeadMagic, Prospeo, ContactOut, Wiza, Datagma and others | Its own verification; ZeroBounce, Bouncer and Enrichley as waterfall options |
| BetterContact | 20 named providers, including Hunter, Icypeas, LeadMagic, Anymail Finder, Enrow, Datagma, PDL, RocketReach, Wiza and Snov | Bouncer and ZeroBounce appear on its provider list |
| FullEnrich | "20+" providers; logos for Anymail Finder, Hunter, ContactOut, Snov, Wiza and Clearbit | Three verifiers per email, not named |
| Smartlead | LeadMagic, Anymail Finder, Apollo | BulkEmailChecker |
| Instantly | | Its own verifier, vendor not named |
| lemlist | Lusha built in | Possibly DeBounce (weak evidence); Bouncer as an integration |
| Outreach, HubSpot | No enrichment vendor on their subprocessor lists | None listed |

Clay doesn't publish its default finder order as a list; the order above comes from the demo
on its guide page. Clay runs providers on its own keys by default and lets customers bring their
own key instead, which removes the data charge but not the action charge.

## Patterns

- **People Data Labs is the common profile source.** It's confirmed for Gem and Loxo, has case
  studies with Workable and Hunt Club, and lists Pin, hireEZ and SeekOut on its HR-tech page.
  Those tools hold the PDL contract themselves, so PDL does license its data for use inside
  another company's product. Our earlier reading of its standard terms, which forbid resale,
  points to a separate commercial agreement, not to a dead end.
- **Recruiting tools favour contact-data vendors with large databases.** ContactOut appears most
  often (Gem, Juicebox, Workable), then RocketReach. Sales tools favour the newer finders:
  Hunter, Icypeas, LeadMagic, Findymail and Prospeo appear in nearly every waterfall.
- **ZeroBounce is the most widely built-in verifier.** It's Clay's default and an Apollo and
  BetterContact option. Bouncer comes next. BounceBan is the catch-all specialist. Among
  recruiting tools only Juicebox names a verifier, Kickbox, whose standard terms forbid checking
  sourced addresses, so Juicebox presumably has a negotiated agreement.
- **Mailboxes are the recruiter's own Gmail or Outlook everywhere.** Juicebox and Loxo connect
  them through Nylas; Wrangle and Gem connect directly, as Parley does.
- **LinkedIn automation is rare and runs through Unipile** where it exists (Pin, optionally,
  and Dweet Nova). Juicebox and Gem keep LinkedIn manual, and Pin moved to manual tasks after
  its takedown.
- **Kombo and Merge are the usual ATS connectors** (Pin, Juicebox).

## Sources

Recruiting tools:

- [Pin subprocessors](https://trust.pin.com/subprocessors), [Pin trust updates](https://trust.pin.com/updates)
- [People Data Labs HR-tech customers](https://peopledatalabs.com/use-cases/hr-tech)
- [Wrangle DPA, schedules 3 and 4](https://wrangle.ai/legal/data-processing-addendum)
- [Juicebox contact data](https://docs.juicebox.ai/contact-data), [Juicebox trust centre](https://trust.juicebox.ai/), [Juicebox email integrations](https://docs.juicebox.ai/email-integrations)
- [Metaview sourcing](https://support.metaview.ai/sourcing/overview), [Metaview enrichment credits](https://support.metaview.ai/enrichment-credits), [Metaview trust centre](https://trust.metaview.ai/)
- [Gem premium email finding](https://help.gem.com/external/premium-email-finding-automatically-send-sequence-when-email-is-returned), [Gem InMail sequences](https://help.gem.com/external/sending-inmail-sequences-in-gem)
- [hireEZ GDPR](https://hireez.com/gdpr/), [SeekOut contact info](https://support.seekout.com/en/articles/11878256-how-does-seekout-provide-contact-info-for-candidates)
- [Loxo subprocessors](https://www.loxo.co/legal/subprocessors), [Workable subprocessors](https://www.workable.com/subprocessors), [Dweet Nova legal](https://nova.dweet.com/docs/nova/legal), [Findem subprocessors](https://trust.findem.ai/subprocessors)
- [Moonhub team joins Salesforce](https://techcrunch.com/2025/06/02/salesforce-buys-moonhub-a-startup-building-ai-tools-for-hiring)

Clay and sales tools:

- [Clay waterfalls lesson](https://university.clay.com/lessons/enrich-people-waterfalls-clay-101), [Clay work-email waterfall](https://university.clay.com/docs/work-email-waterfall), [Clay find-work-email guide](https://www.clay.com/guides/how-to-find-work-email-address), [Clay credits](https://university.clay.com/docs/actions-data-credits)
- [Apollo waterfall enrichment](https://knowledge.apollo.io/hc/en-us/articles/34071089002509)
- [BetterContact providers](https://bettercontact.rocks/trusted-data-providers/), [FullEnrich waterfall](https://fullenrich.com/waterfall-enrichment)
- [Smartlead subprocessors](https://helpcenter.smartlead.ai/en/articles/137-smartlead-sub-processors), [Instantly verification](https://help.instantly.ai/en/articles/9662611), [lemlist enrichment](https://help.lemlist.com/en/articles/7939921)
- [Outreach subprocessors](https://www.outreach.ai/sub-processors), [HubSpot subprocessors](https://legal.hubspot.com/sub-processors-page)
