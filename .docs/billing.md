# Billing

Parley has one plan, sold on the site at $99 a month or $990 a year in US dollars
(`web/src/lib/site.ts`), with a 14-day trial that needs no card. Stripe runs the payments:
recruiters subscribe on Stripe Checkout, manage their card, plan and cancellation on Stripe's
Customer Portal, and Stripe tells Parley what changed through webhooks. Parley keeps the trial
clock and the plan's state on the `user` row, and Stripe keeps the invoices, receipts and payment
methods.

The code is `api/app/billing.py` (the rules), `api/app/routes/billing.py` (the three routes),
`api/app/providers/stripe.py` (the client) and `api/app/providers/fake_stripe.py` (the fake used
in development and tests). The web side is `web/src/lib/api/billing.ts` and
`web/src/screens/Billing.tsx`.

## How it works

**The trial.** A new account's `trial_ends_at` is 14 days after sign-up (the column's default).
In the trial's last three days the shell shows a note with a link to Billing in Settings.

**Choosing a plan.** Settings has Choose monthly and Choose annual. Each calls
`POST /api/billing/checkout {plan}`, which creates the Stripe customer the first time (with an
idempotency key, so a double click makes one) and answers the URL of a Checkout Session in
`subscription` mode with the plan's price. Checkout comes back to `/settings?billing=done`, or
`?billing=cancelled` if the recruiter goes back. When more than 49 hours of the trial are left,
the session passes `subscription_data.trial_end` at the trial's end, so the subscription starts
trialing and the first payment is taken then (Stripe needs a trial end at least 48 hours ahead).
With less left, the first payment is taken straight away.

**Managing it.** Once there's a Stripe customer, Manage billing calls `POST /api/billing/portal`,
which answers a Customer Portal session that returns to `/settings?billing=portal`. The portal is
where the card changes, the plan switches between monthly and annual, invoices are listed, and
the plan is cancelled.

**Webhooks.** `POST /api/stripe/webhook` checks the `Stripe-Signature` header against the raw
body with `STRIPE_WEBHOOK_SECRET` through the SDK's `construct_event` (a bad or stale signature is
a 400). Each event id goes into `stripe_event` in the same transaction as the change it makes,
so a redelivered event changes nothing. The handler doesn't trust the event's snapshot: it finds
the subscription the event is about, reads it from Stripe, and sets the account from that. So
events that arrive out of order, or late, still leave the account as Stripe has it now. The
customer is found by `user.stripe_customer_id`, not by metadata.

Settings reads the account again a few times after coming back from Stripe, since a webhook can
land a moment after the browser does.

**When the trial or plan ends.** The account becomes `ended`. "Pause everything" goes on with
`paused_by = 'billing'`, so every search and sequence holds exactly as on a normal pause, and the
send checks and sourcing also refuse to run for an ended account. Resume everything is refused
until a plan is chosen. The shell shows a banner on every screen but Settings, and Ground rules
says why everything is paused. Choosing a plan lifts only the pause billing turned on and wakes
the workflows, so each search picks up where it stopped; a pause the recruiter turned on
themselves stays until they resume.

A trial is ended by whichever comes first: the worker's hourly pass (`end_lapsed_trials`, in
`app.reconcile.keep_reconciling`), or the recruiter's next `GET /api/me` (`settle`). Both are
idempotent. Between the trial's last moment and either of those, the send checks and sourcing
already treat the account as ended (`User.plan_ended`), so nothing is sent late.

**Deleting an account** cancels the subscription in Stripe first. If Stripe can't be reached,
nothing is deleted and the recruiter is asked to try again, so nobody is charged for an account
that no longer exists.

## The state machine

`user.plan` is one of `trial`, `monthly`, `annual` or `ended`, and `user.subscription_status`
holds Stripe's status of the subscription the plan comes from.

| From | What happens | To |
|---|---|---|
| `trial` | The trial runs out | `ended`, paused by billing |
| `trial` | A subscription becomes `active` or `trialing` | `monthly` or `annual` |
| `monthly`, `annual` | The portal switches the price | the other one |
| `monthly`, `annual` | A renewal fails (`past_due`) | unchanged, with "Payment failed: update your card" |
| `monthly`, `annual` | Cancelled in the portal (`cancel_at_period_end`) | unchanged, with "Cancels {date}" |
| `monthly`, `annual` | The subscription ends (`canceled`, `unpaid` or `incomplete_expired`) | `ended`, paused by billing |
| `ended` | A new subscription becomes `active` | `monthly` or `annual`, billing's pause lifted |

A subscription that isn't the account's current one is ignored unless it's live, so an old
subscription ending never ends a newer plan, and one that ended before its events arrived never
grants a plan. An `incomplete` subscription (a payment that needs the card's bank to confirm)
changes nothing until it becomes active.

Settings shows the state in words: "Trial, 9 days left", "Monthly, renews Feb 2", "Monthly,
first payment Feb 2" (chosen during the trial), "Cancels Feb 2", "Payment failed: update your
card", "Your trial has ended" and "Your plan has ended".

## Stripe objects and events

The API version is the one the official Python SDK is pinned to: `stripe` 17.2.0 and
`2026-12-16.endive`. Set the webhook endpoint to the same version. Every call goes through a
`StripeClient` instance with httpx, never the global `stripe.api_key`.

| Call | Used for |
|---|---|
| `POST /v1/customers` | The recruiter's Stripe customer, once, with their email and name |
| `POST /v1/checkout/sessions` | `mode=subscription`, one line item of the plan's price, `client_reference_id`, the success and cancel URLs, `integration_identifier=parley_settings_plan_rkqzvmwt`, and `subscription_data.trial_end` when the trial is kept |
| `POST /v1/billing_portal/sessions` | The Customer Portal, with the default configuration |
| `GET /v1/subscriptions/{id}` | The subscription each webhook is about |
| `DELETE /v1/subscriptions/{id}` | Cancelling now, when the account is deleted |

Checkout leaves the payment methods to the Dashboard (this API version has no
`payment_method_types` on a session). It doesn't set `automatic_tax` either: there's no tax
registration yet, and Stripe collects nothing without one. That's an owner decision for later (below).

The events handled are `checkout.session.completed`, `customer.subscription.created`,
`customer.subscription.updated`, `customer.subscription.deleted`, `invoice.paid` and
`invoice.payment_failed`. Any other event is recorded and ignored. The period's end comes from
the subscription item (`items.data[0].current_period_end`), where recent API versions keep it,
and an invoice names its subscription at `parent.subscription_details.subscription`.

## The fake Stripe

With `FAKE_PROVIDERS=true` (or a list naming `stripe`), `stripe_client()` is a real
`StripeClient` whose HTTP client answers in process instead of at api.stripe.com. The SDK encodes
the same requests and parses the same objects, and the fake refuses a request on another API
version, an unknown customer or price, or a parameter billing doesn't send. Its Checkout URL is a page under `/api/dev/stripe/` on the web app's origin with "Pay
with test card", which creates the subscription and its invoice, posts
`customer.subscription.created`, `invoice.paid` and `checkout.session.completed` to the webhook
with a real `Stripe-Signature`, and goes on to the success URL. Its portal page cancels at the
period's end, undoes that, switches plans, and under "Test helpers" fails a renewal, pays it, or
ends the period. State is kept in memory in the API process. `api/tests/unit/test_fake_stripe.py`
checks that every event it sends passes the SDK's signature check and parses into the SDK's
classes.

`PUT /api/dev/trial {ends_in_days}` moves a trial's end for the specs.

## Setting up Stripe (test mode)

Nothing here needs live mode. Use a Stripe sandbox, which keeps its settings and test data apart
from the live account; a second sandbox for CI keeps automated runs out of the one used by hand.

1. **A sandbox.** In the Dashboard's account picker, open Sandboxes and create one named
   `parley-dev`.
2. **The product and prices.** In the Product catalog, create one product, "Parley", with two
   recurring prices on it: $99.00 USD monthly and $990.00 USD yearly. Both are the same plan
   billed differently, so they belong on one product. Copy the two price ids (`price_...`) into
   `STRIPE_PRICE_MONTHLY` and `STRIPE_PRICE_ANNUAL`.
3. **A restricted key.** In Developers, API keys, create a restricted key named `parley-api` with
   Write on Customers, Checkout Sessions, Customer portal and Subscriptions, and None on
   everything else. Put it in `STRIPE_SECRET_KEY` (it starts `rk_test_`), in Render's secret
   environment rather than a committed file. If Stripe answers 403, the error names the
   permission to add.
4. **The webhook endpoint.** In Developers, Webhooks, add an endpoint at the API's own address,
   `https://parley-api-enjx.onrender.com/api/stripe/webhook`, on API version
   `2026-12-16.endive`, with the six events above. (`https://parleyhq.ai/api/stripe/webhook`
   reaches it too, through the web service's `/api` rewrite, but the direct address keeps a
   proxy out of the signed body's way.) Copy its signing secret (`whsec_...`)
   into `STRIPE_WEBHOOK_SECRET`. For a local API, `stripe listen --forward-to
   localhost:8031/api/stripe/webhook` prints a signing secret to use instead.
5. **The Customer Portal.** In Settings, Billing, Customer portal: turn on cancelling at the end
   of the billing period, turn on switching plans with the Parley product and both prices, keep
   updating payment methods and invoice history on, and set the default return link to
   `https://parleyhq.ai/settings`.
6. **Receipts and retries.** In Settings, Customer emails, turn on emails for successful payments
   (the receipts) and for failed payments. In Settings, Billing, Subscriptions and emails, choose
   what happens after the retries of a failed payment: cancelling the subscription ends the plan
   in Parley, and so does marking it unpaid.
7. **Checkout.** Optionally, under Checkout settings, limit each customer to one subscription.
   Parley already refuses Checkout to an account with a live plan.

Then test with Stripe's test cards: `4242 4242 4242 4242` pays, `4000 0000 0000 0341` attaches
and then fails on the next charge, which with a test clock shows "Payment failed".

**Live mode, later.** Repeat steps 2 to 7 in live mode (products, prices, keys and webhook
endpoints don't carry over from a sandbox), with a live restricted key and the live endpoint's
secret. Production starts on a test key, with a warning in the logs that nobody is charged.

## Open decisions

- **Sales tax.** Parley doesn't collect tax: `automatic_tax` is off and there's no
  registration. Pricing says prices don't include sales tax and Parley doesn't collect it today,
  and Terms make taxes the customer's. Turning on Stripe Tax needs registrations first, then
  `automatic_tax` on Checkout and the portal, and the copy changes back.
- **Refunds, disputes and fraud warnings** (`charge.refunded`, `charge.dispute.created`,
  `radar.early_fraud_warning.created`) aren't handled yet. Stripe recommends them before live
  payments; today the Dashboard is where they'd be seen.
