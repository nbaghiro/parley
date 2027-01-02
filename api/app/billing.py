"""Billing (`.docs/billing.md`): the trial, the plan Stripe bills for, and what happens when
either ends.

The trial runs 14 days from sign-up (`user.trial_ends_at`) and needs no card. To choose a plan
the recruiter goes through Stripe Checkout (`checkout`), which creates the subscription; Stripe's
Customer Portal (`portal`) changes the card, switches between monthly and annual, and cancels.
Choosing a plan with more than `KEEP_TRIAL_AFTER` of the trial left keeps the rest of it: the
subscription starts trialing and the first payment is taken when the trial would have ended.

Stripe's webhooks (`handle`) are the only thing that moves a plan. Each event is recorded by id
in `stripe_event` in the same transaction as the change it makes, so a redelivered event changes
nothing. An event only says which subscription changed: the subscription itself is read from
Stripe each time, so events arriving out of order still leave the account as Stripe has it now.

When the trial runs out without a plan, or the plan ends (cancelled at the period's end, or
unpaid after Stripe's retries), the account is `ended` (`end`): "Pause everything" goes on with
`paused_by = 'billing'`, so searches pause as they do on a normal pause and nothing more is
sent. The send checks and sourcing also treat a lapsed trial as ended from its last moment
(`User.plan_ended`), before `end_lapsed_trials` records it on the worker's hourly pass or
`settle` does on the recruiter's next visit. Choosing a plan again lifts only the pause billing
turned on; one the recruiter turned on stays.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Literal

import stripe
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from stripe.params.checkout import SessionCreateParams

from app import searches
from app.activity import record
from app.db import get_sessionmaker
from app.providers.stripe import PaidPlan, price_for, stripe_client, webhook_secret
from app.settings import get_settings
from app.tables import Plan, StripeEvent, User

log = logging.getLogger("parley.billing")

# Stripe Checkout takes a trial end at least 48 hours ahead; a little more allows for the time
# the recruiter spends on the payment page.
KEEP_TRIAL_AFTER = timedelta(hours=49)
# Tags the sessions this integration creates, so Stripe's Dashboard can tell them apart. Stripe
# asks for a label ending in 8 random letters; these were picked once and stay fixed.
INTEGRATION = "parley_settings_plan_rkqzvmwt"
# Subscription statuses that keep a plan: paid, in a kept trial, or paid late while Stripe
# retries. Past these a subscription has ended.
LIVE = frozenset({"active", "trialing", "past_due"})
ENDED = frozenset({"canceled", "unpaid", "incomplete_expired"})
HANDLED = frozenset(
    {
        "checkout.session.completed",
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
        "invoice.paid",
        "invoice.payment_failed",
    }
)

PLAN_CHOSEN = "plan.chosen"
PLAN_ENDED = "plan.ended"
PAYMENT_FAILED = "plan.payment_failed"


class BillingUnavailable(Exception):
    """Stripe isn't set up on this server."""


class BillingRefused(Exception):
    """What the recruiter asked for doesn't fit the account's plan; the message says why."""


class BadSignature(Exception):
    """A webhook whose Stripe-Signature doesn't match the payload."""


class BillingOut(BaseModel):
    # `ended` as soon as the trial runs out, before it's recorded.
    plan: Plan
    trial_ends_at: datetime
    # When the plan renews, or the kept trial's first payment is due.
    paid_until: datetime | None
    # When a cancelled plan stops.
    cancels_at: datetime | None
    # The last payment failed and Stripe is retrying it.
    payment_failed: bool
    # The plan was chosen during the trial, and its first payment is still to come.
    first_payment_due: bool


def billing_out(user: User, now: datetime) -> BillingOut:
    return BillingOut(
        plan="ended" if user.plan_ended(now) else user.plan,
        trial_ends_at=user.trial_ends_at,
        paid_until=user.paid_until,
        cancels_at=user.cancels_at,
        payment_failed=user.subscription_status == "past_due",
        first_payment_due=user.subscription_status == "trialing",
    )


def _client() -> stripe.StripeClient:
    client = stripe_client()
    if client is None:
        raise BillingUnavailable
    return client


def _has_plan(user: User) -> bool:
    return user.plan in ("monthly", "annual") and user.subscription_status in LIVE


async def _customer(session: AsyncSession, client: stripe.StripeClient, user: User) -> str:
    if user.stripe_customer_id is not None:
        return user.stripe_customer_id
    # The idempotency key makes a second click (or a retry) answer the same customer.
    customer = await client.v1.customers.create_async(
        {"email": user.email, "name": user.name, "metadata": {"parley_user_id": str(user.id)}},
        {"idempotency_key": f"parley-customer-{user.id}"},
    )
    user.stripe_customer_id = customer.id
    await session.flush()
    return customer.id


async def checkout(session: AsyncSession, user: User, plan: PaidPlan) -> str:
    """The URL of a Stripe Checkout page for `plan`, which comes back to Settings either way."""
    if _has_plan(user):
        raise BillingRefused("You already have a plan. Manage billing changes or cancels it.")
    client = _client()
    customer = await _customer(session, client, user)
    app_url = get_settings().app_url
    params: SessionCreateParams = {
        "mode": "subscription",
        "customer": customer,
        "client_reference_id": str(user.id),
        "line_items": [{"price": price_for(plan), "quantity": 1}],
        "success_url": f"{app_url}/settings?billing=done",
        "cancel_url": f"{app_url}/settings?billing=cancelled",
        "integration_identifier": INTEGRATION,
    }
    now = datetime.now(UTC)
    if user.plan == "trial" and user.trial_ends_at - now > KEEP_TRIAL_AFTER:
        params["subscription_data"] = {"trial_end": int(user.trial_ends_at.timestamp())}
    found = await client.v1.checkout.sessions.create_async(params)
    if found.url is None:
        raise BillingUnavailable
    return found.url


async def portal(user: User) -> str:
    """The URL of the recruiter's Stripe Customer Portal, which comes back to Settings."""
    if user.stripe_customer_id is None:
        raise BillingRefused("Choose a plan first. Managing billing opens once you have one.")
    client = _client()
    found = await client.v1.billing_portal.sessions.create_async(
        {
            "customer": user.stripe_customer_id,
            "return_url": f"{get_settings().app_url}/settings?billing=portal",
        }
    )
    return found.url


async def cancel_for_deletion(user: User) -> None:
    """Cancel the subscription now, before the account is deleted, so nobody is charged for an
    account that no longer exists."""
    if user.stripe_subscription_id is None or user.subscription_status not in LIVE:
        return
    await _client().v1.subscriptions.cancel_async(user.stripe_subscription_id)


async def end(session: AsyncSession, user: User, now: datetime) -> None:
    """The trial or the plan ended: pause everything for billing, unless it's paused already."""
    if user.plan == "ended":
        return
    was = user.plan
    user.plan = "ended"
    user.cancels_at = None
    if user.paused_at is None:
        user.paused_at = now
        user.paused_by = "billing"
    await record(session, user_id=user.id, actor="system", verb=PLAN_ENDED, data={"was": was})


async def settle(session: AsyncSession, user: User) -> None:
    """Record a trial that ran out, when the recruiter shows up before the worker's pass."""
    now = datetime.now(UTC)
    if user.plan == "trial" and user.plan_ended(now):
        # Held, so the worker's pass or a webhook at the same moment doesn't end it twice.
        await session.refresh(user, with_for_update=True)
        if user.plan == "trial":
            await end(session, user, now)


async def end_lapsed_trials(batch: int = 500) -> int:
    """End every trial that has run out without a plan. Safe to run at any time: an account it
    ended is `ended` and isn't read again, and one being changed right now is left for the next
    pass."""
    n = 0
    while True:
        async with get_sessionmaker()() as session:
            now = datetime.now(UTC)
            lapsed = (
                await session.scalars(
                    select(User)
                    .where(User.plan == "trial", User.trial_ends_at <= now)
                    .order_by(User.id)
                    .limit(batch)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for user in lapsed:
                await end(session, user, now)
            await session.commit()
        n += len(lapsed)
        if len(lapsed) < batch:
            return n


class _Recurring(BaseModel):
    interval: str


class _Price(BaseModel):
    id: str
    recurring: _Recurring | None = None


class _Item(BaseModel):
    current_period_end: int
    price: _Price


class _Items(BaseModel):
    data: list[_Item]


class _Subscription(BaseModel):
    id: str
    customer: str
    status: str
    cancel_at_period_end: bool
    cancel_at: int | None = None
    items: _Items


class _SubscriptionDetails(BaseModel):
    subscription: str | None = None


class _InvoiceParent(BaseModel):
    subscription_details: _SubscriptionDetails | None = None


class _Object(BaseModel):
    """The fields of an event's object that say which subscription and customer it's about:
    a Checkout Session, a Subscription or an Invoice."""

    object: str
    id: str
    customer: str | None = None
    subscription: str | None = None
    parent: _InvoiceParent | None = None

    def subscription_id(self) -> str | None:
        if self.object == "subscription":
            return self.id
        if self.object == "invoice":
            details = self.parent.subscription_details if self.parent else None
            return details.subscription if details else None
        return self.subscription


def _at(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


def _plan_of(sub: _Subscription) -> PaidPlan:
    price = sub.items.data[0].price
    if price.id == price_for("annual"):
        return "annual"
    if price.id == price_for("monthly"):
        return "monthly"
    return "annual" if price.recurring and price.recurring.interval == "year" else "monthly"


def signed_event(payload: bytes, signature: str | None) -> stripe.Event:
    """The event, once its signature checks out against the webhook secret."""
    secret = webhook_secret()
    if not secret:
        raise BillingUnavailable
    try:
        return _client().construct_event(payload, signature, secret)
    except (ValueError, stripe.SignatureVerificationError) as e:
        raise BadSignature from e


async def handle(session: AsyncSession, event: stripe.Event) -> Literal["done", "seen", "ignored"]:
    """Apply one verified webhook event (see the module docstring)."""
    fresh = await session.scalar(
        insert(StripeEvent)
        .values(id=event.id, type=event.type)
        .on_conflict_do_nothing()
        .returning(StripeEvent.id)
    )
    if fresh is None:
        return "seen"
    if event.type not in HANDLED:
        return "ignored"
    try:
        obj = _Object.model_validate(event.data.object.to_dict())
    except ValidationError:
        log.warning("a %s event's object couldn't be read", event.type)
        return "ignored"
    sub_id = obj.subscription_id()
    if obj.customer is None or sub_id is None:
        return "ignored"
    user = await session.scalar(
        select(User).where(User.stripe_customer_id == obj.customer).with_for_update()
    )
    if user is None:
        log.info("a %s event for a customer Parley doesn't know", event.type)
        return "ignored"
    found = await _client().v1.subscriptions.retrieve_async(sub_id)
    await apply(session, user, _Subscription.model_validate(found.to_dict()))
    return "done"


async def apply(session: AsyncSession, user: User, sub: _Subscription) -> None:
    """Make the account match the subscription as Stripe has it now."""
    current = user.stripe_subscription_id
    if current is not None and current != sub.id and sub.status not in LIVE:
        # An older subscription ending, or a second one that never went through.
        return
    now = datetime.now(UTC)
    if sub.status in LIVE:
        was, status = user.plan, user.subscription_status
        user.plan = _plan_of(sub)
        user.stripe_subscription_id = sub.id
        user.subscription_status = sub.status
        user.paid_until = _at(sub.items.data[0].current_period_end)
        if sub.cancel_at is not None:
            user.cancels_at = _at(sub.cancel_at)
        else:
            user.cancels_at = user.paid_until if sub.cancel_at_period_end else None
        if was in ("trial", "ended"):
            await record(
                session, user_id=user.id, actor="you", verb=PLAN_CHOSEN, data={"plan": user.plan}
            )
            if user.paused_by == "billing":
                user.paused_at = None
                user.paused_by = None
                await searches.wake_account(session, user.id)
        if sub.status == "past_due" and status != "past_due":
            await record(session, user_id=user.id, actor="system", verb=PAYMENT_FAILED)
        return
    if current != sub.id:
        return
    user.subscription_status = sub.status
    if sub.status in ENDED and user.plan in ("monthly", "annual"):
        await end(session, user, now)
