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

**Refunds, disputes and fraud warnings.** These events are about a charge, so the handler finds
the subscription the way Stripe's guide does for this API version: the charge's PaymentIntent
(read from the charge when a dispute or warning leaves it out), the paid invoice payments of that
PaymentIntent, and the first of their invoices whose `parent.type` is `subscription_details`.
The account is the one with that invoice's customer. What each does:

| Event                                  | What Parley does                                                                                                                                                                                           | Why                                                                                                                                                                                                                                                       |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `charge.refunded`                      | Records the refund on the account (`refunded_at`, and `refunded_amount`, all refunded of that payment in cents). Settings shows "Refunded $99 on Feb 2." and Activity has a line. The plan stays as it is. | A refund is often a goodwill or partial one, and it shouldn't pause anyone's searches on its own. Ending a plan is cancelling its subscription, which the Dashboard offers next to the refund, and `customer.subscription.deleted` already ends the plan. |
| `charge.dispute.created`               | Nothing on the account. Logs a warning, and sends it to Sentry when `SENTRY_DSN` is set, with the dispute, charge, invoice, subscription and account ids.                                                  | The outcome isn't known yet, and the owner answers the dispute in the Dashboard. The recruiter sees nothing about it.                                                                                                                                     |
| `charge.dispute.closed`, `lost`        | Ends the plan (paused by billing, as any ended plan) and cancels the account's subscription now if it's still live, since Stripe doesn't cancel it. Logs a warning.                                        | The bank has taken the payment back, so the plan has no payment behind it. Settings shows "Your plan has ended", and the recruiter can choose a plan again.                                                                                               |
| `charge.dispute.closed`, anything else | Nothing. Logged at info.                                                                                                                                                                                   | Won, or closed as a warning or prevented: the payment stands.                                                                                                                                                                                             |
| `radar.early_fraud_warning.created`    | Nothing on the account. Logs a warning, and sends it to Sentry, with the ids.                                                                                                                              | Stripe suggests refunding and cancelling to head off a dispute. That's the owner's decision in the Dashboard, so Parley never refunds on its own.                                                                                                         |

Each is idempotent through `stripe_event`, as every other event is. A charge Parley can't tie to
a subscription invoice changes nothing; a dispute or warning on it is still logged as a warning.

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

| From                | What happens                                                         | To                                                 |
| ------------------- | -------------------------------------------------------------------- | -------------------------------------------------- |
| `trial`             | The trial runs out                                                   | `ended`, paused by billing                         |
| `trial`             | A subscription becomes `active` or `trialing`                        | `monthly` or `annual`                              |
| `monthly`, `annual` | The portal switches the price                                        | the other one                                      |
| `monthly`, `annual` | A renewal fails (`past_due`)                                         | unchanged, with "Payment failed: update your card" |
| `monthly`, `annual` | Cancelled in the portal (`cancel_at_period_end`)                     | unchanged, with "Cancels {date}"                   |
| `monthly`, `annual` | The subscription ends (`canceled`, `unpaid` or `incomplete_expired`) | `ended`, paused by billing                         |
| `ended`             | A new subscription becomes `active`                                  | `monthly` or `annual`, billing's pause lifted      |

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

| Call                               | Used for                                                                                                                                                                                                                                                  |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `POST /v1/customers`               | The recruiter's Stripe customer, once, with their email and name                                                                                                                                                                                          |
| `POST /v1/checkout/sessions`       | `mode=subscription`, one line item of the plan's price, `client_reference_id`, the success and cancel URLs, `integration_identifier=parley_settings_plan_rkqzvmwt`, `branding_settings` (below), and `subscription_data.trial_end` when the trial is kept |
| `POST /v1/billing_portal/sessions` | The Customer Portal, with the default configuration                                                                                                                                                                                                       |
| `GET /v1/subscriptions/{id}`       | The subscription each webhook is about                                                                                                                                                                                                                    |
| `DELETE /v1/subscriptions/{id}`    | Cancelling now, when the account is deleted or a dispute is lost                                                                                                                                                                                          |
| `GET /v1/charges/{id}`             | The charge a refund, dispute or fraud warning is about                                                                                                                                                                                                    |
| `GET /v1/invoice_payments`         | With `payment[type]=payment_intent`, the PaymentIntent and `status=paid`: the invoices a charge paid                                                                                                                                                      |
| `GET /v1/invoices/{id}`            | Each of those invoices, for its customer and subscription                                                                                                                                                                                                 |

Checkout leaves the payment methods to the Dashboard (this API version has no
`payment_method_types` on a session). It doesn't set `automatic_tax` either: there's no tax
registration yet, and Stripe collects nothing without one. That's an owner decision for later (below).

The events handled are `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted`, `invoice.paid`, `invoice.payment_failed`, `charge.refunded`, `charge.dispute.created`, `charge.dispute.closed` and `radar.early_fraud_warning.created`. Any other event is recorded and ignored.
`charge.dispute.updated` and the dispute's `funds_withdrawn` and `funds_reinstated` events aren't
subscribed to, since Parley does nothing with them; Stripe advises subscribing only to events an
integration acts on. The period's end comes from
the subscription item (`items.data[0].current_period_end`), where recent API versions keep it,
and an invoice names its subscription at `parent.subscription_details.subscription`.

## Stripe's hosted pages in Parley's look

Recruiters pay and manage billing on Stripe's own pages, Checkout and the Customer Portal, with
no Stripe UI embedded in the app. Both are styled with Parley's light-theme tokens
(`web/src/ui/tokens.css`).

**Checkout**, per session. `billing.BRANDING` is sent as `branding_settings` with every session,
a parameter the SDK's 2026-12-16.endive types have:

| Parameter          | Value                               | From                                                                                                                                    |
| ------------------ | ----------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| `display_name`     | `Parley`                            |                                                                                                                                         |
| `background_color` | `#f8f8f7`                           | `--side`, the sidebar                                                                                                                   |
| `button_color`     | `#1b1b1a`                           | `--pri`, primary buttons                                                                                                                |
| `border_style`     | `rounded`                           | Parley's buttons and fields are rounded (8px)                                                                                           |
| `font_family`      | `inter`                             | Parley's interface font is Geist, which Stripe doesn't offer. Inter is the closest of Stripe's fonts: a neutral sans of the same build. |
| `icon`             | `{app_url}/parley-icon.png`, by URL | The logo tile (`web/public/parley-icon.png`, 512 by 512, rendered from `favicon.svg`), served at `https://parleyhq.ai/parley-icon.png`  |

The icon goes only when `APP_URL` is an `https://` address, since Stripe fetches it and a local
address can't answer; locally Checkout uses the Dashboard's icon. With only an icon, Checkout
shows it beside the name and uses it as the favicon. Anything a session leaves out comes from the
Dashboard's branding settings.

**The Customer Portal, receipts and invoices** take the account's branding from the Dashboard
only. Set it to match, in the sandbox now and again in live mode:

1. **Settings, Branding.** Upload `web/public/parley-icon.png` as the icon, and leave the logo
   empty (Parley has no wordmark file; the icon and the business name show instead). Set the
   brand colour to `#f8f8f7` and the accent colour to `#1b1b1a`.
2. **Settings, Branding, Checkout.** Background `#f8f8f7`, button `#1b1b1a`, font Inter, shapes
   Rounded. These are the defaults for anything a session doesn't set.
3. **Settings, Business details.** The public business name is `Parley`, so receipts, the portal
   and the statement line match the name on Checkout. The support email is
   `support@parleyhq.ai`.
4. **Settings, Billing, Customer portal, Business information.** Headline "Manage your Parley
   plan", terms of service `https://parleyhq.ai/terms`, privacy policy
   `https://parleyhq.ai/privacy`.

The fake's pages under `/api/dev/stripe/` draw the same way: the session's `branding_settings`,
and for the portal and anything a session leaves out, the values above with the icon from the
web app, so local development and the specs look like the real pages.

## The fake Stripe

With `FAKE_PROVIDERS=true` (or a list naming `stripe`), `stripe_client()` is a real
`StripeClient` whose HTTP client answers in process instead of at api.stripe.com. The SDK encodes
the same requests and parses the same objects, and the fake refuses a request on another API
version, an unknown customer or price, or a parameter billing doesn't send. Its Checkout URL is a page under `/api/dev/stripe/` on the web app's origin with "Pay
with test card", which creates the subscription and its invoice, posts
`customer.subscription.created`, `invoice.paid` and `checkout.session.completed` to the webhook
with a real `Stripe-Signature`, and goes on to the success URL. Its portal page cancels at the
period's end, undoes that, switches plans, and under "Test helpers" fails a renewal, pays it,
ends the period, refunds the last payment (`charge.refunded`), opens a dispute on it
(`charge.dispute.created`), closes that dispute as won or lost (`charge.dispute.closed`), or
raises an early fraud warning (`radar.early_fraud_warning.created`). Each paid invoice with an
amount has a PaymentIntent, a charge and an InvoicePayment behind it, so billing's lookups from a
charge to its subscription run against the fake as they would against Stripe. State is kept in memory in the API process. `api/tests/unit/test_fake_stripe.py`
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
   Write on Customers, Checkout Sessions, Customer portal and Subscriptions, Read on Charges
   and Invoices (for refunds, disputes and fraud warnings), and None on everything else. Put it in `STRIPE_SECRET_KEY` (it starts `rk_test_`), in Render's secret
   environment rather than a committed file. If Stripe answers 403, the error names the
   permission to add.
4. **The webhook endpoint.** In Developers, Webhooks, add an endpoint at the API's own address,
   `https://parley-api-enjx.onrender.com/api/stripe/webhook`, on API version
   `2026-12-16.endive`, with these ten events: `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted`, `invoice.paid`, `invoice.payment_failed`, `charge.refunded`, `charge.dispute.created`, `charge.dispute.closed` and `radar.early_fraud_warning.created`. (`https://parleyhq.ai/api/stripe/webhook`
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
8. **Branding.** Set the Dashboard's branding as "Stripe's hosted pages in Parley's look" says.

Then test with Stripe's test cards: `4242 4242 4242 4242` pays, `4000 0000 0000 0341` attaches
and then fails on the next charge, which with a test clock shows "Payment failed".

**Live mode, later.** Repeat steps 2 to 8 in live mode (products, prices, keys and webhook
endpoints don't carry over from a sandbox), with a live restricted key and the live endpoint's
secret. Production starts on a test key, with a warning in the logs that nobody is charged.

## Open decisions

- **Sales tax.** Parley doesn't collect tax: `automatic_tax` is off and there's no
  registration. Pricing says prices don't include sales tax and Parley doesn't collect it today,
  and Terms make taxes the customer's. Turning on Stripe Tax needs registrations first, then
  `automatic_tax` on Checkout and the portal, and the copy changes back.
