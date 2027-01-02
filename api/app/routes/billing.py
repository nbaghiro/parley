"""Billing (`app.billing`, `.docs/billing.md`).

- `POST /api/billing/checkout {plan}` answers the URL of a Stripe Checkout page for the monthly
  or annual plan. It creates the Stripe customer the first time and reuses it after. 409 when
  the account already has a plan.
- `POST /api/billing/portal` answers the URL of the recruiter's Stripe Customer Portal, where
  they change the card, switch plans and cancel. 409 before they've chosen a plan.
- `POST /api/stripe/webhook` takes Stripe's events. It needs no session: the `Stripe-Signature`
  header is checked against the raw body with the webhook secret, and a bad one is a 400.

Both billing routes answer 503 when Stripe isn't set up on this server, and 502 when Stripe
couldn't be reached or refused the request.
"""

import logging
from typing import Annotated

import stripe
from fastapi import APIRouter, Header, Request
from pydantic import BaseModel

from app import billing
from app.auth import CurrentUser
from app.db import Session
from app.errors import UNAUTHENTICATED, errors, problem
from app.providers.stripe import PaidPlan

log = logging.getLogger("parley.billing")

router = APIRouter(prefix="/api", tags=["billing"])

UNAVAILABLE = "Billing isn't set up on this server yet."
FAILED = "Stripe couldn't be reached just now. Try again in a minute."


class CheckoutRequest(BaseModel):
    plan: PaidPlan


class BillingPage(BaseModel):
    # A Stripe page to send the browser to.
    url: str


class Received(BaseModel):
    received: bool


@router.post(
    "/billing/checkout",
    response_model=BillingPage,
    responses={**UNAUTHENTICATED, **errors(409, 502, 503)},
)
async def start_checkout(body: CheckoutRequest, user: CurrentUser, session: Session) -> BillingPage:
    try:
        return BillingPage(url=await billing.checkout(session, user, body.plan))
    except billing.BillingRefused as e:
        raise problem(409, "billing_refused", str(e)) from e
    except billing.BillingUnavailable as e:
        raise problem(503, "billing_unavailable", UNAVAILABLE) from e
    except stripe.StripeError as e:
        log.warning("starting Checkout failed: %s", type(e).__name__)
        raise problem(502, "billing_failed", FAILED) from e


@router.post(
    "/billing/portal",
    response_model=BillingPage,
    responses={**UNAUTHENTICATED, **errors(409, 502, 503)},
)
async def open_portal(user: CurrentUser) -> BillingPage:
    try:
        return BillingPage(url=await billing.portal(user))
    except billing.BillingRefused as e:
        raise problem(409, "billing_refused", str(e)) from e
    except billing.BillingUnavailable as e:
        raise problem(503, "billing_unavailable", UNAVAILABLE) from e
    except stripe.StripeError as e:
        log.warning("opening the Customer Portal failed: %s", type(e).__name__)
        raise problem(502, "billing_failed", FAILED) from e


@router.post("/stripe/webhook", response_model=Received, responses=errors(400, 503))
async def stripe_webhook(
    request: Request,
    session: Session,
    stripe_signature: Annotated[str | None, Header()] = None,
) -> Received:
    payload = await request.body()
    try:
        event = billing.signed_event(payload, stripe_signature)
    except billing.BadSignature as e:
        raise problem(400, "bad_signature", "The Stripe-Signature header doesn't match.") from e
    except billing.BillingUnavailable as e:
        raise problem(503, "billing_unavailable", UNAVAILABLE) from e
    outcome = await billing.handle(session, event)
    log.info("stripe event %s (%s): %s", event.id, event.type, outcome)
    return Received(received=True)
