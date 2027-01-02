# Parley: what's still ahead

What has to happen before launch, the work still open, the risks and the questions not yet
settled. How the product works is in `product.md`, and the build so far is in git history. When
an item here is done, remove it and make sure the doc it belongs to describes the result.

## Launch checklist

The public pages describe Parley as it will work at launch (`product.md`, Decisions), so these
have to be true before it goes live:

- [ ] **Billing with Stripe**: built in test mode against the fake Stripe ([`billing.md`](billing.md)):
      the trial from sign-up, Checkout, the Customer Portal, the webhooks, and a trial or plan
      ending pausing everything until a plan is chosen. Left before launch: the Stripe sandbox and
      then live mode set up as `billing.md` lists, receipts turned on in Stripe, and handling
      refunds and disputes.
- [ ] **The production deploy on Render**: the services get their secrets and are resumed, the
      pre-deploy checklist is worked through, and `make hosted-check` passes against them
      (`deploy.md`).
- [ ] **Sign-in under Parley's name**: Parley's own Google OAuth client for sign-in, Resend as
      the sign-in email sender on `parleyhq.ai`, and the Neon settings for each branch
      (`auth.md` section 5, `deploy.md`, Sign-in under Parley's name).
- [ ] **The `parleyhq.ai` mailboxes** the pages list, `support@` and `privacy@`, receiving mail
      (`deploy.md`, Pre-deploy checklist).
- [ ] **Google's verification for the Gmail scopes**, which needs the privacy page live on the
      domain, and the CASA security assessment for the restricted `gmail.readonly` scope
      (`integrations.md`, The recruiter's mailbox). Until then pilot recruiters are added by
      hand as test users, at most 100.
- [ ] **A lawyer's review of the Privacy Policy and Terms.**
- [ ] **The service providers listed in the Privacy Policy match production**, Temporal Cloud,
      R2 and the sign-in email sender included.
- [ ] **People Data Labs' terms**: PDL's written confirmation that Parley's use is covered, and
      the steps its agreement requires (`pdl.md` sections 2 and 8).
- [ ] **Findymail and MillionVerifier terms** for use inside a product. Findymail's acceptable
      use policy bans use for a third party's benefit; if the answer is no, the bake-off picks a
      replacement (`integrations.md`, Finding and checking emails).
- [ ] **Counsel** on the questions below: PDL's employment clause and the FCRA, California
      broker status and the Delete Act, and CASL consent and GDPR Article 14 notices for sourced
      candidates.
- [ ] **The repository**: a licence decision, since there's no licence file yet, and a check that
      no secrets are in the history before it's made public.

## Open work

Scope left for later during the build, written down so it isn't lost.

- **Changing an answer from the candidate's conversation.** d2's conversation screen has its own
  composer ("Tell Parley how to change the reply"). Parley takes that request in the search's
  chat instead ("make the answer to Fatima shorter", `rewrite_answer`), and the answer can also
  be edited by hand on the reply card. The composer on the candidate's conversation is still to
  build.
- **A recruiter's judgements for the eval set.** `make eval` runs (`api/evals/`,
  `app/evals.py`), but the yes, no and maybe on the 50 profiles and the intents on the 20
  replies were written by us as a stand-in. Scoring agreement and kappa are measured against our
  guess, so the eval can't yet catch score drift before a prompt or effort change, which is the
  mitigation the risks below rely on. A pilot recruiter judges the 50 profiles; each entry they
  judge is marked `"judged_by": "recruiter"`, and until all are, the summary `make eval` prints
  says how many are stand-ins.
- **People data.** A cache of provider responses, acting on PDL's subject requests, leaving out
  people the account already has (today a round leaves out only the search's own), and a
  monthly people allowance per plan (`pdl.md` sections 6 to 8).
- **Finding emails.** A bake-off for a second email finder after PDL's `work_email`
  (`integrations.md`, Finding and checking emails).
- **Proposals not adopted yet**: web evidence for the Sourcer and ATS rediscovery
  (`integrations.md`).
- **Test setup**: the Actions secrets for `live.yml` (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`,
  `PDL_API_KEY`, `NEON_API_KEY`) and `LIVE_E2E_NIGHTLY` if the live journey should run nightly;
  the `dev` branch's `NEON_AUTH_DATABASE_URL` in `.env`; and, for the live Gmail step, a Google
  OAuth client, a `LIVE_TEST_INBOX` address and a `LIVE_GMAIL_REFRESH_TOKEN` (`testing.md`,
  Live).
- **After launch**: agent activity with undo, Outlook, ATS import, teams and organizations,
  LinkedIn beyond manual steps (`linkedin.md`), and booking calls after a hand-off.

## Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Google verification takes longer than the pilot | Pilot limited to 100 test users who reconnect Gmail weekly | Submit early; keep the pilot small |
| LinkedIn imports are clumsy | Recruiters don't bring candidates | Test the PDF and CSV flows with pilot recruiters; PDL enrichment from a URL as a fallback |
| Scores disagree with the recruiter | Trust drops | The eval set with real judgements; reasons on every score; the recruiter can edit the rubric and the line |
| Drafts sound generic | Low reply rates | A Writer prompt grounded in one specific reason from the profile; recruiter edits feed the eval set |
| Email deliverability | Bounces hurt the recruiter's domain | Verification before every send, a conservative daily limit, never reusing an address that bounced |
| Token cost per search | Margin | Effort per task, caching, batch scoring, daily caps per search |
| A data supplier loses its data or its licence | Sourcing stops, and we may have to delete what we hold | The sourcing warranty and injunction notice in the PDL contract (`pdl.md` section 2) |

## Open questions

- **Plan pricing**: how many people a month the plan includes, given PDL's price.
- **PDL's contract**: whether Pro covers a multi-tenant recruiting product, what "one End User"
  means for Parley, and whether searches are still billed per record (`pdl.md`).
- **Counsel**: whether Parley counts as a California data broker and so owes Delete Act
  deletions every 45 days; whether fit scores could count as consumer reports under the FCRA,
  which a pending class action against Eightfold argues; and whether ranking candidates falls
  under PDL's ban on "evaluating a consumer for employment".
- **LinkedIn**: whether Parley posts jobs to LinkedIn, which Recruiter System Connect requires
  first (`linkedin.md`).
