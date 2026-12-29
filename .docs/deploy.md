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

The services were created with the Render CLI from `render.yaml`, so Render doesn't sync the
file. A change to it is applied with `render services update`.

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
   smoke test against the live app (`.docs/testing.md`, Hosted smoke). It's run by hand; no
   workflow runs it. It needs the neon CLI signed in, and it hasn't been run against Render yet.
3. The `CLIENT_IP_HEADER` note in `render.yaml` still needs checking after the first deploy:
   that `CF-Connecting-IP` reaches the API, through the web origin's `/api` rewrite too.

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
no data. Take a Neon branch of `main` before running one.

### A worker deploy that breaks running workflows

A change to what a workflow does that wasn't guarded with `workflow.patched` makes replay fail
with a nondeterminism error. Temporal retries the failed workflow task, so the workflow stops
making progress without failing. The worker logs the error and the Temporal Cloud UI shows it
on each affected workflow. Roll the worker back to the previous deploy, which replays those
histories as before. If the same deploy also added a patch that running workflows have already
taken, the older worker can't replay those either (see Rolling back above), so fix forward
instead. Then guard the change and test it against the recorded histories before deploying
again (`.docs/testing.md`, "Workflow histories and `workflow.patched`").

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
and dropped (`api/app/temporal.py`). The worker's client reconnects by itself, and workflows
carry on from their histories once Temporal is back. What the API dropped is picked up by the
workflows' own re-reads of Postgres and by the worker's hourly reconcile; restart the worker to
reconcile at once. Daily schedules live in Temporal Cloud and fire on their own. The worker sets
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
