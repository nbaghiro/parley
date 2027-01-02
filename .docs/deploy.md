# Deploying to Render

Parley's hosted pilot runs on Render from `render.yaml`. This page lists what that file sets up
and the checks to run around a deploy. It covers only what the repository holds: the Render
account, the Neon project, the Temporal Cloud namespace and the R2 bucket are set up outside it.

## What runs where

- **`parley-api`** is a Docker web service built from `api/Dockerfile`. Its pre-deploy command
  is `alembic upgrade head`, so a migration runs before the new version takes traffic, and a
  failed migration leaves the old version live. Render checks `/api/health`. It runs as one
  instance, because the sign-in rate limits and caches live in memory.
- **`parley-worker`** is a background worker from the same image, started with
  `python -m app.worker`. It hosts the search, candidate, mailbox and day workflows and every
  agent run. Render gives it 300 seconds to stop (`maxShutdownDelaySeconds`); on SIGTERM it
  stops taking work and gives running activities up to 290 seconds to finish
  (`SHUTDOWN_GRACE` in `api/app/temporal.py`).
- **`parley-web`** is a static site built with `npm ci && npm run build` from `web/`. It
  rewrites `/api/*` to the API's onrender.com address, so the sign-in cookie stays first-party,
  and every other path to `index.html`.

Postgres and sign-in are Neon's `main` branch, workflows run on Temporal Cloud, and files go to
Cloudflare R2.

## Configuration

The API and the worker share the `parley-backend` environment group. Values that aren't secret
are in `render.yaml`. The ones marked `sync: false` (the database URL, the Temporal API key, the
model and provider keys, the Gmail OAuth client, the R2 endpoint and keys, and the optional
Sentry DSN) are entered in the Render dashboard or with the Render CLI, and never committed.

With `ENVIRONMENT=production`, the API and the worker refuse to start on unsafe settings
(`production_errors` in `api/app/settings.py`): the development secret key, http URLs, the
development sign-in issuer, a send redirect, a `TIME_SCALE` other than 1, a localhost
`DATABASE_URL`, or a missing `ANTHROPIC_API_KEY`, among others. The startup log says which
check failed. They start with a warning when `SENTRY_DSN`, `FINDYMAIL_API_KEY` or
`CLIENT_IP_HEADER` is empty (`production_warnings`).

`DATABASE_URL` can be pasted as Neon gives it (`postgresql://...?sslmode=require&channel_binding=require`).
Settings rewrites it for asyncpg: the scheme becomes `postgresql+asyncpg://`, `sslmode` becomes
`ssl` and `channel_binding` is dropped, as is `sslrootcert=system` (`asyncpg_url` in
`api/app/settings.py`). With `sslmode=verify-full` or `verify-ca`, the engine checks Neon's
certificate against the image's system certificates (`engine_options`). Other libpq options
asyncpg doesn't take, such as `application_name` or `options`, are refused at startup with
their names. The API, the worker and the migrations all read it through Settings. Use the
direct host, without `-pooler`.

In production the API also checks at startup that `DATABASE_URL` (or `NEON_AUTH_DATABASE_URL`)
is the database Neon Auth writes to and that its role can SELECT and DELETE on
`neon_auth.account` and `neon_auth.session`, and SELECT, UPDATE and DELETE on
`neon_auth."user"`. Without them every new account's first sign-in would answer 503, so the
API refuses to start and its log names what's missing. A database it can't reach at startup is
only logged, and `/api/health` reports it.

Google sign-in and Gmail come back to the web origin the recruiter started on when it's
`APP_URL` or one of `TRUSTED_ORIGINS`, and to `APP_URL` otherwise. The web app names its origin
on the start request, because behind Render's proxy uvicorn sees http and may see the API's own
host. So each allowed origin needs its `/connect/gmail` registered as a redirect URI on the
Gmail OAuth client, and its domain trusted in Neon Auth.

The static site sends HSTS and a Content-Security-Policy (`render.yaml`). The policy allows
`index.html`'s inline theme script by its sha256, and `make image-check` fails when the built
script no longer matches it. A missing file under `/assets/` answers 404 rather than
`index.html`, so a tab opened before a deploy reloads once when it asks for a chunk that's gone.

The services were created with the Render CLI from `render.yaml`, so Render doesn't sync the
file. A change to it is applied with `render services update`.

### Gmail while the Google app is in Testing

The Gmail OAuth client asks for `gmail.readonly`, a restricted scope, so until Google verifies
the app its publishing status is Testing (`integrations.md`, section 4). Two things follow:

- Only named test users can connect. Add each tester's Google address under the OAuth consent
  screen's test users before they connect Gmail, or Google blocks the consent screen. The limit
  is 100.
- Google expires the refresh tokens of a Testing app after 7 days. A week after a tester
  connects, the next send or mailbox poll gets `invalid_grant`: Parley marks the connection
  failed, shows it in Needs you, holds approved emails and stops reading replies until they
  reconnect. Tell testers to expect a weekly reconnect, or move the consent screen to "In
  production". Unverified, that shows Google's warning screen and keeps the 100-user cap, but
  the tokens stop expiring after a week.

### Sign-in under Parley's name

Neon Auth starts with two shared pieces: Google sign-in runs on Neon's Google OAuth client, so
Google's consent screen names Neon, and sign-up codes, sign-in codes and password resets come
from Neon's shared sender (`auth@mail.myneon.app`). Replace both before testers sign up
(`auth.md`, decisions D4 and D5). The steps follow Neon's
[Set up OAuth](https://neon.com/docs/auth/guides/setup-oauth) and
[production checklist](https://neon.com/docs/auth/production-checklist) pages as of
2027-01-02; check them again, since menu names change.

**Google OAuth client for sign-in.**

1. In the Google Cloud project that holds the Gmail OAuth client, open the OAuth consent screen
   (Google Auth Platform) and set the app name to Parley, a support email on `parleyhq.ai`,
   the developer contact email and `parleyhq.ai` under authorised domains. The consent screen
   belongs to the project, so the Gmail connection shows the same name. Sign-in asks only for
   `openid`, `email` and `profile`, which Google doesn't treat as sensitive.
2. Create a new OAuth client of type Web application for sign-in, separate from the Gmail one.
   Its authorised redirect URI is the branch's Neon Auth URL followed by `/callback/google`,
   with no other slash between them. For `main` that is `NEON_AUTH_URL` in `render.yaml` plus
   `/callback/google`. Every Neon branch has its own auth URL, so a branch that needs Google
   sign-in needs its own redirect URI here. Add the web origins as JavaScript origins only if
   Google asks for them. Copy the client ID and secret.
3. In the Neon Console, open the project, select `main` and go to its Auth settings. Neon can't
   switch the shared Google provider to your own keys in place: remove Google from the provider
   list, then choose Add OAuth provider, pick Google and enter the client ID and secret. The
   dialog shows the exact callback URL; if it differs from the one in step 2, register the
   dialog's. Google sign-in fails between removing and adding, so do both together. Neon's CLI
   can update it in place instead (`neon neon-auth oauth-provider update --provider-id google
   --oauth-client-id ... --oauth-client-secret ...`), and `neon neon-auth oauth-provider list`
   then shows the provider as `standard` rather than `shared`.
4. Sign in with Google on `https://parleyhq.ai` and check that the consent screen says Parley.
   `auth.md` section 9, note 7, records that the redirect URI for our own
   client hadn't been confirmed by a real sign-in; this step confirms it.

**Email sender on `parleyhq.ai`.**

1. In Resend (the provider chosen in D5), add the sending domain. Resend recommends a subdomain
   so its reputation stays separate from `parleyhq.ai`'s own mail, for example
   `mail.parleyhq.ai`. Copy the DKIM and SPF records from the domain's Records tab into the DNS
   exactly as Resend generates them: TXT records and an MX record on the Return-Path subdomain
   (`send.` by default). If the DNS is on Cloudflare, leave any CNAME record unproxied (DNS
   only), or verification won't finish. Once the domain verifies, add a DMARC TXT record at
   `_dmarc.parleyhq.ai`.
2. Create a Resend API key that can only send.
3. In the Neon Console, in `main`'s Auth settings (the production checklist calls the page
   Better Auth), choose the custom SMTP provider and enter host `smtp.resend.com`, port 465 or
   587, username `resend`, the API key as the password, a sender on the verified domain (for
   example `auth@mail.parleyhq.ai`) and Parley as the sender name. Save.
4. Send a test with `neon neon-auth config email-provider test --recipient-email <you>`, then
   sign up with a new address and request a password reset, and check both emails arrive from
   the new sender and pass SPF and DKIM. A custom sender changes the address but keeps Neon's
   default email templates.

## Deploy order

Only `parley-api` runs the migrations, as its pre-deploy command. Render deploys the two
services separately, so the new worker can start before that migration has finished. The worker
checks for this itself: before it polls Temporal it compares the database's `alembic_version`
with the head revision in its own code (`wait_for_schema` in `api/app/worker.py`).

- At head, it starts.
- Behind head, it logs "waiting for the migrations" and checks again every 5 seconds. After 10
  minutes it logs an error and exits with status 1, and Render starts it again. A worker that
  keeps exiting this way means the API's migration failed or never ran.
- At a revision its code doesn't know, the database is ahead of the code, as after a rollback.
  It logs an error and exits, so older code never writes rows the newer schema's code misreads.
  Render keeps the previous worker running until the new one is healthy.

So a deploy with a migration needs nothing in a particular order: deploy both, and the worker
waits for the API's pre-deploy step.

## Before and after a deploy

1. `make confirm` locally. It includes `make image-check`, which builds the production image,
   checks that it refuses development defaults, runs the migrations and boots the API and the
   worker on placeholder settings, and checks the web bundle holds no development sign-in code
   or localhost URL (`scripts/image_check.sh`).
2. After the deploy, `make hosted-check URL=https://parley-web-ne1w.onrender.com` runs the hosted
   smoke test against the live app (`testing.md`, Hosted smoke). It's run by hand; no
   workflow runs it. It needs the neon CLI signed in, and it hasn't been run against Render yet.
3. The `CLIENT_IP_HEADER` note in `render.yaml` still needs checking after the first deploy:
   that `CF-Connecting-IP` reaches the API, through the web origin's `/api` rewrite too.

## Pre-deploy checklist

What to check in the dashboards before the first deploy that testers will use. None of it is in
the repository, so nothing here can check it.

1. **Render, `parley-backend` group.** `DATABASE_URL` is Neon `main`'s direct connection string
   (no `-pooler` in the host). Neon's own form is fine; Settings rewrites it.
2. **Neon `main`.** The `DATABASE_URL` role can SELECT and DELETE on `neon_auth.account` and
   `neon_auth.session`, and SELECT, UPDATE and DELETE on `neon_auth."user"`, in the database
   Neon Auth uses (`neondb`). The API refuses to start without them. Neon Auth's trusted domains
   include `https://parleyhq.ai`, and the onrender.com web origin while it stays in
   `TRUSTED_ORIGINS`.
3. **Render secrets.** Every `sync: false` value is set: `DATABASE_URL`, `TEMPORAL_API_KEY`,
   `ANTHROPIC_API_KEY`, `PDL_API_KEY`, `MILLIONVERIFIER_API_KEY`, `FINDYMAIL_API_KEY`,
   `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `R2_ENDPOINT`, `R2_ACCESS_KEY_ID`,
   `R2_SECRET_ACCESS_KEY`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_MONTHLY`,
   `STRIPE_PRICE_ANNUAL` and `SENTRY_DSN`. The API and the worker refuse to start without the
   four Stripe values; a test-mode key (`rk_test_`) starts with a warning that nobody is
   charged. `GEMINI_API_KEY` only if a role runs on Gemini. Set
   `SENTRY_DSN` so errors reach someone during the test. The services are resumed, and
   auto-deploy is on the branch you expect: merging a pull request may deploy by itself.
4. **Render, `parley-web`.** The three rewrites and six headers in `render.yaml` exist, since
   the file isn't synced. `parleyhq.ai` and `www` are verified custom domains with certificates.
5. **Temporal Cloud.** Namespace `parley.kq4es` accepts API-key auth, and the key isn't close to
   its expiry.
6. **Google Cloud, the Gmail OAuth client.** `https://parleyhq.ai/connect/gmail` is an
   authorised redirect URI, and so is the onrender.com web origin's `/connect/gmail` if testers
   may use it. The Gmail API is enabled. Every tester's Google address is a test user, or the app
   is "In production" (see Gmail while the Google app is in Testing).
7. **Neon Auth on `main`.** Google sign-in uses Parley's own OAuth client, and codes and resets
   come from the custom sender on `parleyhq.ai` (Sign-in under Parley's name). Neon's shared
   client and shared sender are gone.
8. **The `parleyhq.ai` mailboxes.** `support@parleyhq.ai` and `privacy@parleyhq.ai`, which the
   public pages list (`web/src/lib/site.ts`), receive mail, as mailboxes or forwarding to one
   someone reads. Send a test message to each.
9. **Cloudflare R2.** The `parley` bucket exists and the key is scoped to it with read, write
   and delete.
10. **People Data Labs, MillionVerifier, Findymail, Anthropic.** Each key is a live key with
    credit and a spend limit. **Stripe** is set up as `billing.md` describes (a sandbox while
    testing): the two prices, a restricted key, the webhook endpoint at
    `https://parley-api-enjx.onrender.com/api/stripe/webhook` with its ten events
    (`checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted`, `invoice.paid`, `invoice.payment_failed`, `charge.refunded`, `charge.dispute.created`, `charge.dispute.closed` and `radar.early_fraud_warning.created`), the Customer Portal, and the Dashboard's branding.
11. **After the deploy.** The API's pre-deploy log shows `alembic upgrade head` reaching the
    head revision (0010 today), and the worker logs "worker started on parley". `curl https://parleyhq.ai/api/health`
    answers 200 with `"database":"ok"`, and `curl -sI https://parleyhq.ai/` shows the
    Strict-Transport-Security and Content-Security-Policy headers. Run
    `make hosted-check URL=https://parleyhq.ai`. Check that `CF-Connecting-IP` reaches the API
    through the rewrite (Before and after a deploy, step 3). Sign in once by code and once with Google, connect a
    Gmail, send one email to yourself, then use its unsubscribe link and the one-click header.
12. **Testers.** Send them `https://parleyhq.ai`. The onrender.com address works for sign-in and
    Gmail only while it's trusted in Neon Auth and registered on both OAuth clients.

## Recovery

What to do when a deploy or a running system goes wrong. Commands against production need the
production `DATABASE_URL` and Temporal Cloud credentials, so run them from a Render shell on the
service, or locally with those values exported for that one command and never written to `.env`.
The `temporal` commands below take `--address parley.kq4es.tmprl.cloud:7233 --namespace
parley.kq4es --api-key <key> --tls`.

### A failed pre-deploy migration

The API keeps serving the previous version, and the new worker waits, then exits and restarts
until the schema is at head. Read the API deploy's pre-deploy log for the error, fix the
migration, and deploy again. Alembic runs the whole upgrade in one transaction
(`api/migrations/env.py`), so a failed migration leaves the database where it was before the
deploy; `alembic current` confirms it.

### Rolling back

Roll back both services to the same earlier deploy in the Render dashboard.

- With no migration between the two versions, that's all.
- Across a migration, the older code doesn't know the newer revision. If Render runs the API's
  pre-deploy command for the rollback, `alembic upgrade head` fails with "Can't locate revision"
  and the newer version stays live. The older worker logs the unknown revision and exits, so
  the rollback doesn't take on the worker either. Roll forward with a fix, or downgrade the
  database first (`alembic downgrade`, where the migration allows it) and then roll back.
- Across a `workflow.patched` change, rolling the worker back is safe only until the new code
  has taken a patched branch. Once a workflow has, its history carries a marker for that patch,
  and the older worker can't replay it: the workflow task fails with a nondeterminism error
  (`TMPRL1100`) and that workflow stops making progress until a worker with the patch runs
  again. To tell, list the patch ids the newer deploy adds (`grep -rn "workflow.patched("
  api/app/workflows` on its commit, with the ids some of them name as constants) and look for
  a marker event with one of those ids in the histories of running workflows in the Temporal
  Cloud UI. Most patches guard a rare path, such as a request that gave up, so look rather
  than assume. If any workflow has one, roll the worker forward with a fix instead, and keep
  the patch in place.

Downgrading is a last resort, and it doesn't restore data. `alembic downgrade <revision>` has to
run from the newer image, the one that has that migration's code. Revision 0002's downgrade
restores the provider check but not the `pdl` and `apollo` connections its upgrade deleted, and
0003's downgrade drops `user.image` with whatever it held. 0004's drops two indexes and loses
no data. 0005's deletes every `resume` decision. 0006's keeps one address per person (the first
one that isn't invalid, work addresses after personal ones), drops the other addresses with
their verification, and drops `message.address`. 0007's drops `message.rfc_id`, so answers to
replies recorded before it thread under Parley's last email rather than the candidate's. 0008's
moves every Bounced candidate back to Declined. 0009's drops `message.mailbox`, so after a Gmail
reconnect the mailbox sync no longer knows which mailbox each thread belongs to. Take a Neon
branch of `main` before running one.

### A worker deploy that breaks running workflows

A change to what a workflow does that wasn't guarded with `workflow.patched` makes replay fail
with a nondeterminism error. Temporal retries the failed workflow task, so the workflow stops
making progress without failing. The worker logs the error and the Temporal Cloud UI shows it
on each affected workflow. Roll the worker back to the previous deploy, which replays those
histories as before. If the same deploy also added a patch that running workflows have already
taken, the older worker can't replay those either (see Rolling back above), so fix forward
instead. Then guard the change and test it against the recorded histories before deploying
again (`testing.md`, "Workflow histories and `workflow.patched`").

### A stuck workflow

Look at its history in the Temporal Cloud UI first. Workflow ids are `search:{id}`,
`candidate:{id}`, `mailbox:{connection_id}` and `user:{id}:day`.

- An activity failing over and over is usually a provider or data problem. The workflows log it
  at error once its retries run out (so it reaches Sentry), and wait 10 minutes before trying
  again. Fix the cause and
  let the next attempt pick it up.
- To start a workflow fresh, `temporal workflow terminate --workflow-id <id> --reason "<why>"`.
  The worker starts any search, candidate or mailbox workflow that should be running and isn't
  (`api/app/reconcile.py`), as it starts and every hour after, and the new run reads its state
  from Postgres. The same pass signals any candidate with a reply still unread after five
  minutes, and starts any whose closing note or opt-out confirmation is approved and unsent,
  closed searches included. Restarting the worker runs that check straight away.
- To replay from an earlier point instead, `temporal workflow reset --workflow-id <id> --type
  LastWorkflowTask --reason "<why>"`. Activities scheduled after that point run again, so prefer
  terminate for anything that sends email or spends credits.

### Temporal unreachable

The API keeps serving. Signals and starts it can't deliver are tried three times, then logged
and dropped (`api/app/temporal.py`). When Temporal is slow, a request waits at most two seconds
for its sends and the rest go on in the background, each dropped a minute after it was queued.
On a deploy, uvicorn waits up to 15 seconds for open requests and then gives those sends ten
seconds to finish, inside Render's 30 seconds; each signal it gives up on is logged by name and
workflow id. Signals to one workflow keep their order only within one API process, so the API
runs as a single uvicorn process on one instance (`api/Dockerfile`, `render.yaml`). The worker's
client reconnects by itself, and workflows carry on from their histories once Temporal is back.
What the API dropped is picked up by the workflows' own re-reads of Postgres and by the worker's
hourly reconcile; restart the worker to reconcile at once. Daily schedules live in Temporal Cloud and fire on their own. The worker sets
every recruiter's schedule again on each hourly pass, and removes the schedules of deleted
accounts, so a schedule change the API couldn't deliver lands within the hour.

### A worker that keeps restarting

Its log says why, in its last lines before each exit:

- "can't start in production with these settings" lists the settings to fix in the
  `parley-backend` environment group (`production_errors` in `api/app/settings.py`).
- "the database is still at ... not ..." means the migration didn't land. See the failed
  pre-deploy migration above.
- "Failed client connect" means Temporal Cloud refused or couldn't be reached. Check
  `TEMPORAL_ADDRESS`, `TEMPORAL_NAMESPACE`, `TEMPORAL_API_KEY` and the key's expiry.

Until the worker is back nothing is sourced, drafted or sent, and nothing is lost: workflows
wait in Temporal and pick up where they were.
