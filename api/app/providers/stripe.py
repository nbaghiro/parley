"""Stripe, for billing (`.docs/billing.md`). A platform key, `STRIPE_SECRET_KEY`, best a
restricted key (`rk_...`) with only the permissions billing uses.

`stripe_client()` answers a `StripeClient` on the API version the SDK is pinned to, sending its
requests through httpx so they're async. With `FAKE_PROVIDERS` faking `stripe` it's the same
client over the in-process fake (`app.providers.fake_stripe`), so the SDK encodes the same
requests and parses the same objects either way. Without a key it's None, and billing answers
that it isn't set up.
"""

from typing import Literal

import stripe

from app.settings import get_settings

PaidPlan = Literal["monthly", "annual"]

TIMEOUT = 30.0
RETRIES = 2


def stripe_client() -> stripe.StripeClient | None:
    settings = get_settings()
    if settings.fakes("stripe"):
        from app.providers.fake_stripe import fake_client

        return fake_client()
    if not settings.stripe_secret_key:
        return None
    return stripe.StripeClient(
        settings.stripe_secret_key,
        http_client=stripe.HTTPXClient(timeout=TIMEOUT),
        max_network_retries=RETRIES,
    )


def webhook_secret() -> str:
    settings = get_settings()
    if settings.fakes("stripe") and not settings.stripe_webhook_secret:
        from app.providers.fake_stripe import WEBHOOK_SECRET

        return WEBHOOK_SECRET
    return settings.stripe_webhook_secret


def price_for(plan: PaidPlan) -> str:
    settings = get_settings()
    price = settings.stripe_price_monthly if plan == "monthly" else settings.stripe_price_annual
    if not price and settings.fakes("stripe"):
        from app.providers.fake_stripe import PRICES

        return PRICES[plan]
    return price
