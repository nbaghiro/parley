# LinkedIn

How LinkedIn works in Parley today, and the checklist for registering with LinkedIn and applying
for its partner APIs later. The partner details come from LinkedIn's developer docs as of
2026-12-02, updated 2026-12-05 after the research in `research/people-data/report.md`. Partner
programmes change, so check each link again before applying.

## LinkedIn in Parley today

On 2027-01-02 Naib decided that connecting a LinkedIn account, and Parley sending and reading
LinkedIn messages, wait until LinkedIn's permission and a legal review are in place. That
replaced the 2026-11-29 decision to describe a LinkedIn connection that sends and reads
messages, and the public site, Security, Privacy and Terms now say LinkedIn is manual. The
levels below are that later work.

- **Manual steps.** A sequence's LinkedIn step is a connection note or an InMail (`inmail` on
  the step, chosen on the plan card or in Ground rules). Parley drafts it, and the recruiter
  opens the profile from the card, copies the text (an InMail a part at a time), sends it from
  LinkedIn and presses "I sent it". Replies are pasted into the person's sheet with "Add a
  reply from LinkedIn". InMail credits are the recruiter's own, and Parley doesn't track them.
- **Always a decision.** A LinkedIn step waits for the recruiter at every autonomy level, even
  Autopilot, and LinkedIn follow-ups never send on a timer. That also matches the Messages API's
  consent rules (level 2), so nothing changes in the product if that access is granted.
- **The limits Parley drafts to:** a note of 200 characters, and an InMail subject of 200
  characters with a message of 1,900 (`check_text` in `api/app/replies.py`). LinkedIn's help
  page on invitations says a note "can be up to 200 characters" (checked 2027-01-02), so Parley
  keeps notes to 200 to fit every account. The InMail figures come from LinkedIn's InMail
  guidance and several third-party summaries; some summaries give 2,000 for the message, so
  1,900 is the safer of the two.
- **No automation of the recruiter's session.** Sending from a personal account through an
  unofficial integration (Unipile, HeyReach and similar tools) breaches LinkedIn's User
  Agreement section 8.2 and puts the recruiter's account at risk, and so does scraping profiles
  with a browser extension. Pin lists Unipile as a subprocessor.

## What we want, and what LinkedIn allows

The goal: a recruiter signs in to LinkedIn through LinkedIn's own OAuth, and Parley works with
their LinkedIn on their behalf. No session automation and no scraping, since LinkedIn's user
agreement prohibits both.

**There is no LinkedIn data licence.** LinkedIn doesn't sell or license its member data for
search to anyone. "Official" access means one of the APIs below, each tied to one narrow job and
mostly limited to approved partners. None of them is needed for Parley's core loop: search runs
on PDL and email goes through the recruiter's mailbox. Without levels 2 and 3, LinkedIn steps
stay manual for the recruiter, and the product still works.

**LinkedIn data at one remove isn't a workaround.** The user agreement forbids using member data
obtained "through third parties (such as search tools or data aggregators or brokers)". A vendor
selling LinkedIn-derived profiles (Bright Data's dataset, Proxycurl before it shut down, the
live-fetch people APIs) carries the same exposure as scraping. LinkedIn enforces this: it
removed the company pages of Pin, Gem and Neuroscale in September and October 2026, citing
scraping, and restored Pin's in November.

| Level | Gives Parley | Access | Status |
|---|---|---|---|
| 1. Sign In with LinkedIn (OpenID Connect) | The recruiter's name, email and photo | Self-serve | Not started |
| 2. Messages API | Sending a message from the recruiter's account, and its thread | Approved partners only | Not applied |
| 3. Recruiter System Connect (RSC) | One-click export from LinkedIn Recruiter, InMail history, LinkedIn's profile widget in Parley | Talent Solutions partners, after certification | Not applied |

There's no self-serve people search. Sales Navigator's partner programme (SNAP) says it isn't
taking new partners, so searching LinkedIn stays inside the recruiter's own Recruiter seat, and
RSC is how those results reach Parley.

## Before anything: the developer app

1. Create a LinkedIn Company Page for Parley, if there isn't one. A developer app has to be
   linked to a Company Page, and a page admin confirms the link.
2. Create the app in the LinkedIn Developer Portal (linkedin.com/developers), owned by a company
   account, not a personal one.
3. Fill in the app: Parley's name and logo, privacy policy URL, terms URL and the website.
4. Add redirect URLs for each environment: local (`http://localhost:8031/...`), staging and
   production.
5. Keep the client ID and secret in the secrets store only, never in the repo. The settings
   will be `LINKEDIN_CLIENT_ID` and `LINKEDIN_CLIENT_SECRET`.

One app is used for every level below, so partner approvals attach to it.

## Level 1: Sign In with LinkedIn

Self-serve, so it can be built straight away.

- In the app's Products tab, add **Sign In with LinkedIn using OpenID Connect**.
- Scopes: `openid`, `profile`, `email`. The userinfo endpoint returns the member ID, name,
  picture and email.
- In Parley, once connecting LinkedIn is allowed: an optional "Connect LinkedIn" in Settings
  that stores the member ID on a `linkedin` connection row. It identifies the recruiter's
  account, and the Messages API connection reuses it later.

## Level 2: Messages API

Restricted to approved partners. The docs don't publish a form for it specifically; requests go
through LinkedIn's partner process ("Getting access" page) or a partner representative. It's
rarely granted, so apply but don't plan the product around it.

**What to prepare for the application:**

- A one-page use case: recruiters send a first message and follow-ups to candidates they've
  chosen, each message written by Parley, read and sent by the recruiter.
- Screens of the send flow showing the full draft, editing, and a separate Send button.
- The privacy policy and how message data is stored and deleted (`data-model.md` section 6).
- Expected volume: messages per recruiter per day, bounded by Parley's daily limit.

**Rules we must follow once approved,** from LinkedIn's Messages API docs:

- Every send comes from a specific action by the member. Automated or scheduled events don't
  count.
- The member opts in to sending, rather than opting out.
- A prewritten draft is shown in full, can be edited, and needs a separate step to send.
- No incentive for sending.

For Parley this means a LinkedIn step is always a decision, even under Autopilot, and LinkedIn
follow-ups never send on a timer. The workflow code already makes LinkedIn steps wait for the
recruiter.

## Level 3: Recruiter System Connect

LinkedIn's integration for ATS and talent CRM partners. It's the native way to bring people
the recruiter found in LinkedIn Recruiter into Parley, and to see their InMail history.

**Prerequisite:** RSC requires a Job Posting API integration first. That makes Parley a job
posting partner as well, which is a product decision in itself (posting a search's role to
LinkedIn Jobs).

**How to apply:**

1. Contact LinkedIn Business Development and ask for the Partner Onboarding Form.
2. Build against LinkedIn's development tools. API calls use two-legged OAuth, and Parley keeps
   a configuration per customer, each with its own credentials and identifiers.
3. Pass certification: five modules of test cases. LinkedIn then provisions the production API
   key.

**Features and limits to plan around:**

- One-Click Export from Recruiter into Parley, up to 300 requests a month per seat.
- Retrieving InMail history, and stub profiles for people who replied to an InMail.
- The Enhanced Profile Widget, which shows LinkedIn's view of a person inside Parley. Check it
  is still offered: LinkedIn's Talent release notes say new RSC partners haven't been offered
  the Recommended Matches and Unified Search widgets since December 2025, and the same could
  apply to other widgets.
- Deletion: Parley calls LinkedIn's delete endpoints for candidates, notes and applications,
  and LinkedIn deletes all copies within 30 days.
- LinkedIn gives no SLA for partner engineering support.

Customers using RSC are LinkedIn Recruiter customers, so this level suits teams that already
pay for Recruiter. It's also the only route that brings real LinkedIn profile data into Parley
through the front door, which makes it the level most worth the effort.

## Order of work

All of this waits for LinkedIn's permission and the legal review (LinkedIn in Parley today).

1. Company Page and developer app.
2. Build Sign In with LinkedIn (level 1).
3. Decide whether Parley posts jobs to LinkedIn; if yes, start the partner conversation for Job
   Posting and then RSC (level 3), in parallel with launch.
4. Apply for the Messages API (level 2) with the prepared material, without depending on it.

## Log

Record each step here as it happens: date, who we spoke to, what was submitted, the answer.

| Date | Step | Outcome |
|---|---|---|
| | | |

## Sources

- [Personalize invitations to connect](https://www.linkedin.com/help/linkedin/answer/46662)
- [Improve InMail response rates: keep readability in mind](https://business.linkedin.com/sales-solutions/resources/improve-inmail-response-rates/keep-readability-in-mind)
- [Getting access to LinkedIn APIs](https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access)
- [Messages API](https://learn.microsoft.com/en-us/linkedin/shared/integrations/communications/messages)
- [Recruiter System Connect overview](https://learn.microsoft.com/en-au/linkedin/talent/recruiter-system-connect)
- [RSC development tools](https://learn.microsoft.com/en-us/linkedin/talent/recruiter-system-connect/rsc-development-tools)
- [RSC FAQ](https://learn.microsoft.com/en-us/linkedin/talent/recruiter-system-connect/rsc-faq)
- [RSC certification](https://learn.microsoft.com/ru-ru/linkedin/talent/recruiter-system-connect/rsc-certification)
- [Job Posting API](https://learn.microsoft.com/en-us/linkedin/talent/job-postings/api/overview)
- [Sales Navigator APIs](https://learn.microsoft.com/en-us/linkedin/sales/)
- [LinkedIn Talent partners](https://business.linkedin.com/talent-solutions/partners)
- [LinkedIn Talent release notes](https://learn.microsoft.com/en-us/linkedin/talent/release-notes)
- [ERE on the Pin, Gem and Neuroscale removals](https://www.ere.net/articles/three-recruiting-technology-companies-have-vanished-from-linkedin)
