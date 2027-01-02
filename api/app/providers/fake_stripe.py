"""An in-process Stripe for development, the end-to-end specs and the API tests
(`FAKE_PROVIDERS` faking `stripe`). Nothing here reaches the network or charges anyone.

**The API.** `fake_client()` is a real `stripe.StripeClient` whose HTTP client answers here
instead of at api.stripe.com, so the SDK encodes the same form-encoded requests and parses the
same JSON it would from Stripe. It answers the calls billing makes, with the objects Stripe's
API reference gives for the SDK's pinned version (`stripe.api_version`):

- `POST /v1/customers`, which honours `Idempotency-Key` as Stripe does;
- `POST /v1/checkout/sessions` in `subscription` mode, with one line item of a known price, and
  `subscription_data.trial_end` at least 48 hours ahead when given;
- `POST /v1/billing_portal/sessions`;
- `GET /v1/subscriptions/{id}` and `DELETE /v1/subscriptions/{id}` (cancel now);
- `GET /v1/charges/{id}`, `GET /v1/invoices/{id}`, and `GET /v1/invoice_payments` by
  PaymentIntent, which lead from a charge to its subscription.

Each paid invoice with an amount has a PaymentIntent, its charge and an InvoicePayment behind
it, as on API versions from 2025-03-31.basil.

A request without a key or on another API version is refused with Stripe's error shape, and so
is a parameter billing doesn't send (Stripe takes many more). Everything is kept in memory in
the API process, so a restart forgets it.

**The hosted pages.** A Checkout Session's `url` and a portal session's `url` point at
`/api/dev/stripe/...` on the web app's origin, served by `router` here and only while faking
Stripe. The Checkout page has "Pay with test card", which makes the subscription and its paid
invoice and then sends `customer.subscription.created`, `invoice.paid` and
`checkout.session.completed` to `POST /api/stripe/webhook`, signed with `Stripe-Signature:
t=...,v1=...` (HMAC-SHA256 of `{t}.{payload}` under the webhook secret), before going on to
the success URL. The portal page cancels at the period's end, undoes that, and switches between
monthly and annual, each sending `customer.subscription.updated`. Under "Test helpers", which
stand in for time passing in a Stripe test clock, a renewal can fail (`invoice.payment_failed`
and `past_due`), succeed (`invoice.paid`), or the period can end
(`customer.subscription.deleted`); the last payment can be refunded (`charge.refunded`),
disputed (`charge.dispute.created`), the dispute won or lost (`charge.dispute.closed`), or an
early fraud warning raised (`radar.early_fraud_warning.created`). Stripe doesn't cancel a
subscription when a dispute is lost, and nor does the fake. Both pages are drawn with the
session's `branding_settings`, and otherwise the Dashboard branding `.docs/billing.md` sets.
"""

import asyncio
import hashlib
import hmac
import html
import json
import re
import secrets
import string
import time
from calendar import monthrange
from collections.abc import Awaitable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import parse_qsl, urlsplit

import httpx
import stripe
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import JsonValue

from app.billing import BRANDING, ICON_PATH
from app.errors import not_found
from app.providers.stripe import PaidPlan, price_for
from app.settings import get_settings

WEBHOOK_SECRET = "whsec_fake_parley_development_only"
PRICES: dict[PaidPlan, str] = {"monthly": "price_fake_monthly", "annual": "price_fake_annual"}
AMOUNTS: dict[PaidPlan, int] = {"monthly": 9900, "annual": 99000}
INTERVALS: dict[PaidPlan, Literal["month", "year"]] = {"monthly": "month", "annual": "year"}
PRODUCT = "prod_fake_parley"
# Stripe's shortest allowed trial end from now, for `subscription_data.trial_end`.
MIN_TRIAL = 48 * 3600

type Obj = dict[str, JsonValue]
type Form = dict[str, JsonValue]


@dataclass
class Store:
    customers: dict[str, Obj] = field(default_factory=dict)
    sessions: dict[str, Obj] = field(default_factory=dict)
    portals: dict[str, Obj] = field(default_factory=dict)
    subscriptions: dict[str, Obj] = field(default_factory=dict)
    invoices: dict[str, Obj] = field(default_factory=dict)
    invoice_payments: dict[str, Obj] = field(default_factory=dict)
    charges: dict[str, Obj] = field(default_factory=dict)
    disputes: dict[str, Obj] = field(default_factory=dict)
    idempotent: dict[str, Obj] = field(default_factory=dict)


store = Store()


def reset() -> None:
    """Forget everything, for a test that starts afresh."""
    for kept in vars(store).values():
        kept.clear()


def _id(prefix: str) -> str:
    alphabet = string.ascii_letters + string.digits
    return f"{prefix}_{''.join(secrets.choice(alphabet) for _ in range(24))}"


class Refused(Exception):
    def __init__(self, status: int, message: str, param: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.param = param


def _form(body: str) -> Form:
    """Stripe's form encoding (`line_items[0][price]=...`) as nested objects and lists."""
    out: Form = {}
    for key, value in parse_qsl(body, keep_blank_values=True):
        path = re.findall(r"[^\[\]]+", key)
        node = out
        for part in path[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[path[-1]] = value
    return {k: _lists(v) for k, v in out.items()}


def _lists(value: JsonValue) -> JsonValue:
    if not isinstance(value, dict):
        return value
    fixed = {k: _lists(v) for k, v in value.items()}
    if fixed and all(k.isdigit() for k in fixed):
        return [fixed[k] for k in sorted(fixed, key=int)]
    return fixed


def _text(form: Form, key: str, *, required: bool = True) -> str | None:
    value = form.get(key)
    if isinstance(value, str) and value:
        return value
    if required:
        raise Refused(400, f"Missing required param: {key}.", key)
    return None


def _only(form: Form, allowed: set[str]) -> None:
    for key in form:
        if key not in allowed:
            raise Refused(400, f"This fake doesn't take the parameter {key}.", key)


def _plan_of_price(price: str) -> PaidPlan:
    for plan in ("monthly", "annual"):
        if price == price_for(plan):
            return plan
    raise Refused(400, f"No such price: '{price}'", "line_items[0][price]")


def _add_period(start: int, plan: PaidPlan) -> int:
    at = datetime.fromtimestamp(start, UTC)
    months = at.year * 12 + at.month - 1 + (12 if plan == "annual" else 1)
    year, month = divmod(months, 12)
    day = min(at.day, monthrange(year, month + 1)[1])
    return int(at.replace(year=year, month=month + 1, day=day).timestamp())


def _price(plan: PaidPlan) -> Obj:
    return {
        "id": price_for(plan),
        "object": "price",
        "active": True,
        "billing_scheme": "per_unit",
        "created": 1767225600,
        "currency": "usd",
        "livemode": False,
        "lookup_key": None,
        "metadata": {},
        "nickname": None,
        "product": PRODUCT,
        "recurring": {
            "interval": INTERVALS[plan],
            "interval_count": 1,
            "meter": None,
            "usage_type": "licensed",
        },
        "tax_behavior": "unspecified",
        "type": "recurring",
        "unit_amount": AMOUNTS[plan],
        "unit_amount_decimal": str(AMOUNTS[plan]),
    }


def _items(sub_id: str, plan: PaidPlan, start: int, end: int) -> Obj:
    return {
        "object": "list",
        "data": [
            {
                "id": _id("si"),
                "object": "subscription_item",
                "created": start,
                "current_period_start": start,
                "current_period_end": end,
                "discounts": [],
                "metadata": {},
                "price": _price(plan),
                "quantity": 1,
                "subscription": sub_id,
                "tax_rates": [],
            }
        ],
        "has_more": False,
        "total_count": 1,
        "url": f"/v1/subscription_items?subscription={sub_id}",
    }


def _period_end(sub: Obj) -> int:
    items = sub["items"]
    assert isinstance(items, dict)
    data = items["data"]
    assert isinstance(data, list)
    first = data[0]
    assert isinstance(first, dict)
    end = first["current_period_end"]
    assert isinstance(end, int)
    return end


def _sub_plan(sub: Obj) -> PaidPlan:
    items = sub["items"]
    assert isinstance(items, dict)
    data = items["data"]
    assert isinstance(data, list)
    first = data[0]
    assert isinstance(first, dict)
    price = first["price"]
    assert isinstance(price, dict)
    return _plan_of_price(str(price["id"]))


def _invoice(sub: Obj, *, paid: bool, reason: str, amount: int) -> Obj:
    now = int(time.time())
    invoice: Obj = {
        "id": _id("in"),
        "object": "invoice",
        "customer": sub["customer"],
        "status": "paid" if paid else "open",
        "amount_due": amount,
        "amount_paid": amount if paid else 0,
        "amount_remaining": 0 if paid else amount,
        "attempt_count": 1,
        "attempted": True,
        "billing_reason": reason,
        "collection_method": "charge_automatically",
        "created": now,
        "currency": "usd",
        "hosted_invoice_url": None,
        "invoice_pdf": None,
        "livemode": False,
        "metadata": {},
        "parent": {
            "type": "subscription_details",
            "quote_details": None,
            "subscription_details": {"metadata": {}, "subscription": sub["id"]},
        },
        "period_start": now,
        "period_end": now,
        "total": amount,
    }
    store.invoices[str(invoice["id"])] = invoice
    sub["latest_invoice"] = invoice["id"]
    if paid and amount:
        _charge(invoice, amount, now)
    return invoice


def _charge(invoice: Obj, amount: int, now: int) -> None:
    """The PaymentIntent's successful charge behind a paid invoice, and the InvoicePayment that
    links the two, as Stripe records them on API versions from 2025-03-31.basil."""
    intent = _id("pi")
    charge: Obj = {
        "id": _id("ch"),
        "object": "charge",
        "amount": amount,
        "amount_captured": amount,
        "amount_refunded": 0,
        "balance_transaction": _id("txn"),
        "billing_details": {"address": None, "email": None, "name": None, "phone": None},
        "captured": True,
        "created": now,
        "currency": "usd",
        "customer": invoice["customer"],
        "description": "Subscription creation",
        "disputed": False,
        "failure_code": None,
        "failure_message": None,
        "livemode": False,
        "metadata": {},
        "outcome": {"network_status": "approved_by_network", "type": "authorized"},
        "paid": True,
        "payment_intent": intent,
        "payment_method": _id("pm"),
        "receipt_url": None,
        "refunded": False,
        "status": "succeeded",
    }
    store.charges[str(charge["id"])] = charge
    payment: Obj = {
        "id": _id("inpay"),
        "object": "invoice_payment",
        "amount_paid": amount,
        "amount_requested": amount,
        "created": now,
        "currency": "usd",
        "invoice": invoice["id"],
        "is_default": True,
        "livemode": False,
        "payment": {"type": "payment_intent", "payment_intent": intent},
        "status": "paid",
        "status_transitions": {"canceled_at": None, "paid_at": now},
    }
    store.invoice_payments[str(payment["id"])] = payment


def event(kind: str, obj: Obj, previous: Obj | None = None) -> Obj:
    data: Obj = {"object": json.loads(json.dumps(obj))}
    if previous is not None:
        data["previous_attributes"] = previous
    return {
        "id": _id("evt"),
        "object": "event",
        "api_version": stripe.api_version,
        "created": int(time.time()),
        "data": data,
        "livemode": False,
        "pending_webhooks": 1,
        "request": {"id": None, "idempotency_key": None},
        "type": kind,
    }


def signature(payload: bytes, secret: str, at: int | None = None) -> str:
    """The `Stripe-Signature` header Stripe sends with `payload`."""
    t = at if at is not None else int(time.time())
    mac = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={t},v1={mac}"


def _customer(form: Form) -> Obj:
    _only(form, {"email", "name", "metadata"})
    metadata = form.get("metadata")
    customer: Obj = {
        "id": _id("cus"),
        "object": "customer",
        "created": int(time.time()),
        "email": _text(form, "email", required=False),
        "name": _text(form, "name", required=False),
        "livemode": False,
        "metadata": metadata if isinstance(metadata, dict) else {},
    }
    store.customers[str(customer["id"])] = customer
    return customer


def _known_customer(form: Form) -> str:
    customer = _text(form, "customer")
    assert customer is not None
    if customer not in store.customers:
        raise Refused(400, f"No such customer: '{customer}'", "customer")
    return customer


def _pages_url() -> str:
    return f"{get_settings().app_url}/api/dev/stripe"


def _checkout_session(form: Form) -> Obj:
    _only(
        form,
        {
            "mode",
            "customer",
            "client_reference_id",
            "line_items",
            "success_url",
            "cancel_url",
            "integration_identifier",
            "subscription_data",
            "branding_settings",
        },
    )
    if form.get("mode") != "subscription":
        raise Refused(400, "This fake only creates sessions in subscription mode.", "mode")
    customer = _known_customer(form)
    items = form.get("line_items")
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        raise Refused(400, "Give exactly one line item.", "line_items")
    price = items[0].get("price")
    plan = _plan_of_price(str(price))
    if items[0].get("quantity") != "1":
        raise Refused(400, "The quantity must be 1.", "line_items[0][quantity]")
    trial_end: int | None = None
    extra = form.get("subscription_data")
    if isinstance(extra, dict):
        raw = extra.get("trial_end")
        trial_end = int(str(raw)) if raw is not None else None
        if trial_end is not None and trial_end < int(time.time()) + MIN_TRIAL:
            raise Refused(
                400,
                "The `trial_end` date has to be at least 2 days in the future.",
                "subscription_data[trial_end]",
            )
    branding = _branding(form.get("branding_settings"))
    session_id = _id("cs_test")
    now = int(time.time())
    session: Obj = {
        "id": session_id,
        "object": "checkout.session",
        "amount_subtotal": 0 if trial_end else AMOUNTS[plan],
        "amount_total": 0 if trial_end else AMOUNTS[plan],
        "cancel_url": _text(form, "cancel_url"),
        "client_reference_id": _text(form, "client_reference_id", required=False),
        "created": now,
        "currency": "usd",
        "customer": customer,
        "expires_at": now + 24 * 3600,
        "integration_identifier": _text(form, "integration_identifier", required=False),
        "livemode": False,
        "metadata": {},
        "mode": "subscription",
        "payment_status": "unpaid",
        "status": "open",
        "subscription": None,
        "success_url": _text(form, "success_url"),
        "url": f"{_pages_url()}/checkout/{session_id}",
        "_price": price,
        "_trial_end": trial_end,
        "_branding": branding,
    }
    store.sessions[session_id] = session
    return session


BORDERS = {"rounded": "8px", "rectangular": "0", "pill": "999px"}
FONTS = {"default": "system-ui", "inter": "Inter"}
BRANDING_KEYS = {
    "display_name",
    "background_color",
    "button_color",
    "border_style",
    "font_family",
    "icon",
    "logo",
}


def _branding(value: JsonValue) -> Obj:
    """`branding_settings` as Stripe checks it: hex colours, a known border style and font, and
    an icon or logo given by URL."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise Refused(400, "Invalid branding_settings.", "branding_settings")
    for key, given in value.items():
        param = f"branding_settings[{key}]"
        if key not in BRANDING_KEYS:
            raise Refused(400, f"Received unknown parameter: {param}", param)
        if key.endswith("_color") and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(given)):
            raise Refused(400, f"Invalid hex color: {given}", param)
        if key == "border_style" and given not in BORDERS:
            raise Refused(400, f"Invalid border_style: {given}", param)
        if key == "font_family" and given not in FONTS:
            raise Refused(400, f"This fake doesn't draw the font {given}.", param)
        if key in ("icon", "logo") and not (
            isinstance(given, dict) and given.get("type") == "url" and given.get("url")
        ):
            raise Refused(400, f"Give {key} as a URL.", param)
    return dict(value)


def _portal_session(form: Form) -> Obj:
    _only(form, {"customer", "return_url"})
    customer = _known_customer(form)
    portal_id = _id("bps")
    portal: Obj = {
        "id": portal_id,
        "object": "billing_portal.session",
        "configuration": "bpc_fake_default",
        "created": int(time.time()),
        "customer": customer,
        "flow": None,
        "livemode": False,
        "locale": None,
        "on_behalf_of": None,
        "return_url": _text(form, "return_url"),
        "url": f"{_pages_url()}/portal/{portal_id}",
    }
    store.portals[portal_id] = portal
    return portal


def _public(obj: Obj) -> Obj:
    return {k: v for k, v in obj.items() if not k.startswith("_")}


def answer(method: str, path: str, form: Form, headers: Mapping[str, str]) -> tuple[int, Obj]:
    """One API request, as Stripe answers it."""
    if not headers.get("Authorization", "").startswith("Bearer "):
        raise Refused(401, "You did not provide an API key.")
    version = headers.get("Stripe-Version")
    if version != stripe.api_version:
        raise Refused(400, f"This fake answers API version {stripe.api_version}, not {version}.")
    key = headers.get("Idempotency-Key")
    if method == "POST" and key and key in store.idempotent:
        return 200, store.idempotent[key]
    parts = path.strip("/").split("/")
    found: Obj
    match method, parts:
        case "POST", ["v1", "customers"]:
            found = _customer(form)
        case "POST", ["v1", "checkout", "sessions"]:
            found = _checkout_session(form)
        case "POST", ["v1", "billing_portal", "sessions"]:
            found = _portal_session(form)
        case "GET", ["v1", "subscriptions", sub_id]:
            found = _subscription(sub_id)
        case "DELETE", ["v1", "subscriptions", sub_id]:
            found = cancel_now(_subscription(sub_id))
        case "GET", ["v1", "invoices", invoice_id]:
            found = _find(store.invoices, invoice_id, "invoice")
        case "GET", ["v1", "charges", charge_id]:
            found = _find(store.charges, charge_id, "charge")
        case "GET", ["v1", "invoice_payments"]:
            found = _invoice_payments(form)
        case _:
            raise Refused(404, f"Unrecognized request URL ({method}: {path}).")
    if method == "POST" and key:
        store.idempotent[key] = _public(found)
    return 200, _public(found)


def _subscription(sub_id: str) -> Obj:
    return _find(store.subscriptions, sub_id, "subscription")


def _find(kept: dict[str, Obj], found_id: str, kind: str) -> Obj:
    found = kept.get(found_id)
    if found is None:
        raise Refused(404, f"No such {kind}: '{found_id}'", "id")
    return found


def _invoice_payments(form: Form) -> Obj:
    """`GET /v1/invoice_payments` filtered by PaymentIntent and status, as billing asks it."""
    _only(form, {"payment", "status"})
    payment = form.get("payment")
    if not isinstance(payment, dict) or payment.get("type") != "payment_intent":
        raise Refused(400, "This fake lists invoice payments by PaymentIntent.", "payment[type]")
    intent = payment.get("payment_intent")
    status = form.get("status")
    data: list[JsonValue] = [
        p
        for p in store.invoice_payments.values()
        if isinstance(p["payment"], dict)
        and p["payment"].get("payment_intent") == intent
        and (status is None or p["status"] == status)
    ]
    return {"object": "list", "data": data, "has_more": False, "url": "/v1/invoice_payments"}


class FakeStripeHTTP(stripe.HTTPClient):
    name = "fake"

    async def request_async(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        post_data: str | bytes | None = None,
    ) -> tuple[bytes, int, Mapping[str, str]]:
        parts = urlsplit(url)
        body = post_data.decode() if isinstance(post_data, bytes) else (post_data or parts.query)
        try:
            status, found = answer(method.upper(), parts.path, _form(body), headers)
        except Refused as e:
            status = e.status
            found = {
                "error": {
                    "type": "invalid_request_error",
                    "message": str(e),
                    **({"param": e.param} if e.param else {}),
                }
            }
        return json.dumps(found).encode(), status, {"Request-Id": _id("req")}

    async def close_async(self) -> None:
        return None

    def sleep_async(self, secs: float) -> Awaitable[None]:
        return asyncio.sleep(secs)


def fake_client() -> stripe.StripeClient:
    return stripe.StripeClient(
        "rk_test_fake_parley",
        http_client=FakeStripeHTTP(),
        base_addresses={"api": "https://fake-stripe.invalid"},
    )


def pay(session_id: str) -> list[Obj]:
    """Pay for the Checkout Session with a test card, as Stripe's hosted page does, and answer
    the events Stripe would send."""
    session = store.sessions.get(session_id)
    if session is None or session["status"] != "open":
        raise Refused(404, "This checkout page has expired.")
    plan = _plan_of_price(str(session["_price"]))
    trial_end = session["_trial_end"]
    now = int(time.time())
    sub_id = _id("sub")
    end = trial_end if isinstance(trial_end, int) else _add_period(now, plan)
    sub: Obj = {
        "id": sub_id,
        "object": "subscription",
        "billing_cycle_anchor": end,
        "cancel_at": None,
        "cancel_at_period_end": False,
        "canceled_at": None,
        "collection_method": "charge_automatically",
        "created": now,
        "currency": "usd",
        "customer": session["customer"],
        "ended_at": None,
        "items": _items(sub_id, plan, now, end),
        "latest_invoice": None,
        "livemode": False,
        "metadata": {},
        "start_date": now,
        "status": "trialing" if trial_end else "active",
        "trial_end": trial_end,
        "trial_start": now if trial_end else None,
    }
    store.subscriptions[sub_id] = sub
    invoice = _invoice(
        sub, paid=True, reason="subscription_create", amount=0 if trial_end else AMOUNTS[plan]
    )
    session.update(
        status="complete",
        subscription=sub_id,
        payment_status="no_payment_required" if trial_end else "paid",
    )
    return [
        event("customer.subscription.created", sub),
        event("invoice.paid", invoice),
        event("checkout.session.completed", _public(session)),
    ]


Action = Literal[
    "cancel",
    "renew",
    "switch",
    "fail",
    "recover",
    "end",
    "refund",
    "dispute",
    "won",
    "lost",
    "warn",
]


def cancel_now(sub: Obj) -> Obj:
    """Cancel the subscription now, as `DELETE /v1/subscriptions/{id}` does."""
    now = int(time.time())
    sub.update(status="canceled", ended_at=now, canceled_at=sub["canceled_at"] or now)
    return sub


def portal_action(portal_id: str, action: Action) -> list[Obj]:
    """Do what a button on the portal page (or its test helpers) does, and answer the events
    Stripe would send."""
    portal = store.portals.get(portal_id)
    sub = _live_subscription(portal)
    if portal is None or sub is None:
        raise Refused(404, "There's no plan to manage.")
    before = {k: sub[k] for k in ("status", "cancel_at", "cancel_at_period_end", "canceled_at")}
    now = int(time.time())
    plan = _sub_plan(sub)
    match action:
        case "cancel":
            sub.update(cancel_at_period_end=True, cancel_at=_period_end(sub), canceled_at=now)
        case "renew":
            sub.update(cancel_at_period_end=False, cancel_at=None, canceled_at=None)
        case "switch":
            other: PaidPlan = "annual" if plan == "monthly" else "monthly"
            before["items"] = sub["items"]
            sub.update(items=_items(str(sub["id"]), other, now, _add_period(now, other)))
            paid = _invoice(sub, paid=True, reason="subscription_update", amount=AMOUNTS[other])
            return [
                event("customer.subscription.updated", sub, before),
                event("invoice.paid", paid),
            ]
        case "fail":
            failed = _invoice(sub, paid=False, reason="subscription_cycle", amount=AMOUNTS[plan])
            sub.update(status="past_due")
            return [
                event("invoice.payment_failed", failed),
                event("customer.subscription.updated", sub, before),
            ]
        case "recover":
            start = max(now, _period_end(sub)) if sub["status"] == "active" else now
            before["items"] = sub["items"]
            sub.update(
                status="active", items=_items(str(sub["id"]), plan, start, _add_period(start, plan))
            )
            paid = _invoice(sub, paid=True, reason="subscription_cycle", amount=AMOUNTS[plan])
            return [
                event("invoice.paid", paid),
                event("customer.subscription.updated", sub, before),
            ]
        case "end":
            return [event("customer.subscription.deleted", cancel_now(sub))]
        case "refund":
            return [refund(_latest_charge(sub))]
        case "dispute":
            return [open_dispute(_latest_charge(sub))]
        case "won" | "lost":
            return [close_dispute(_latest_charge(sub), action)]
        case "warn":
            return [fraud_warning(_latest_charge(sub))]
    return [event("customer.subscription.updated", sub, before)]


def _latest_charge(sub: Obj) -> Obj:
    mine = [c for c in store.charges.values() if c["customer"] == sub["customer"]]
    if not mine:
        raise Refused(404, "There's no payment yet.")
    return mine[-1]


def refund(charge: Obj) -> Obj:
    """Refund the whole charge, as the Dashboard's Refund button does, and answer the
    `charge.refunded` event."""
    before: Obj = {"amount_refunded": charge["amount_refunded"], "refunded": charge["refunded"]}
    charge.update(amount_refunded=charge["amount"], refunded=True)
    return event("charge.refunded", charge, before)


def open_dispute(charge: Obj) -> Obj:
    """The card's bank disputes the charge as fraudulent: `charge.dispute.created`."""
    now = int(time.time())
    dispute: Obj = {
        "id": _id("dp"),
        "object": "dispute",
        "amount": charge["amount"],
        "balance_transactions": [],
        "charge": charge["id"],
        "created": now,
        "currency": "usd",
        "enhanced_eligibility_types": [],
        "evidence": {"customer_email_address": None, "product_description": None},
        "evidence_details": {
            "due_by": now + 7 * 24 * 3600,
            "enhanced_eligibility": {},
            "has_evidence": False,
            "past_due": False,
            "submission_count": 0,
        },
        "is_charge_refundable": False,
        "livemode": False,
        "metadata": {},
        "network_reason_code": "10.4",
        "payment_intent": charge["payment_intent"],
        "payment_method_details": {
            "type": "card",
            "card": {"brand": "visa", "case_type": "chargeback", "network_reason_code": "10.4"},
        },
        "reason": "fraudulent",
        "status": "needs_response",
    }
    store.disputes[str(dispute["id"])] = dispute
    charge["disputed"] = True
    return event("charge.dispute.created", dispute)


def close_dispute(charge: Obj, outcome: Literal["won", "lost"]) -> Obj:
    """The bank decides the charge's open dispute: `charge.dispute.closed`."""
    open_ = [
        d
        for d in store.disputes.values()
        if d["charge"] == charge["id"] and d["status"] == "needs_response"
    ]
    if not open_:
        raise Refused(404, "There's no open dispute.")
    dispute = open_[-1]
    dispute.update(status=outcome)
    return event("charge.dispute.closed", dispute, {"status": "needs_response"})


def fraud_warning(charge: Obj) -> Obj:
    """The card's issuer flags the charge as likely fraud: `radar.early_fraud_warning.created`."""
    warning: Obj = {
        "id": _id("issfr"),
        "object": "radar.early_fraud_warning",
        "actionable": True,
        "charge": charge["id"],
        "created": int(time.time()),
        "fraud_type": "unauthorized_use_of_card",
        "livemode": False,
        "payment_intent": charge["payment_intent"],
    }
    return event("radar.early_fraud_warning.created", warning)


def _live_subscription(portal: Obj | None) -> Obj | None:
    if portal is None:
        return None
    mine = [
        s
        for s in store.subscriptions.values()
        if s["customer"] == portal["customer"] and s["status"] != "canceled"
    ]
    return mine[-1] if mine else None


async def deliver(request: Request, events: list[Obj]) -> list[int]:
    """Send each event to the webhook endpoint, signed, in order, as Stripe does, and answer
    the status each got. The request goes through the whole app in process."""
    settings = get_settings()
    secret = settings.stripe_webhook_secret or WEBHOOK_SECRET
    statuses: list[int] = []
    transport = httpx.ASGITransport(app=request.app)
    async with httpx.AsyncClient(transport=transport, base_url=settings.api_url) as client:
        for e in events:
            payload = json.dumps(e).encode()
            got = await client.post(
                "/api/stripe/webhook",
                content=payload,
                headers={
                    "Content-Type": "application/json; charset=utf-8",
                    "Stripe-Signature": signature(payload, secret),
                    "User-Agent": "Stripe/1.0 (+https://stripe.com/docs/webhooks)",
                },
            )
            statuses.append(got.status_code)
    return statuses


async def _faking() -> None:
    if not get_settings().fakes("stripe"):
        raise not_found("That page")


router = APIRouter(
    prefix="/api/dev/stripe", include_in_schema=False, dependencies=[Depends(_faking)]
)

# Stripe's hosted pages draw every part in the one font chosen, with the border style on the
# buttons and fields. The text and line colours are Parley's (`web/src/ui/tokens.css`).
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
{favicon}
<style>
body {{ font: 14px/1.5 "{font}", system-ui, sans-serif; background: {background};
  color: #1b1b1a; margin: 0; -webkit-font-smoothing: antialiased; }}
header {{ max-width: 440px; margin: 40px auto 0; display: flex; align-items: center; gap: 10px;
  font-size: 15px; font-weight: 600; }}
header img {{ width: 28px; height: 28px; border-radius: 8px; }}
main {{ max-width: 440px; margin: 16px auto 48px; background: #ffffff; border: 1px solid #e9e9e6;
  border-radius: 12px; padding: 24px 28px;
  box-shadow: 0 1px 2px rgba(0,0,0,.04), 0 6px 20px rgba(0,0,0,.06); }}
h1 {{ font-size: 20px; font-weight: 600; margin: 0 0 4px; }}
h2 {{ font-size: 13px; font-weight: 600; margin: 24px 0 6px; color: #6b6b68; }}
p {{ margin: 8px 0; color: #6b6b68; }} form {{ display: inline; }}
button {{ font: inherit; font-size: 13.5px; padding: 7px 12px; border-radius: {radius};
  border: 1px solid #dededa; background: #ffffff; color: #1b1b1a; cursor: pointer;
  margin: 4px 6px 4px 0; }}
button:hover {{ background: #f5f5f4; }}
button.pay {{ background: {button}; color: #ffffff; border-color: {button}; width: 100%;
  padding: 11px 18px; font-size: 15px; font-weight: 500; }}
.note {{ font-size: 12.5px; color: #9a9a96; }} a {{ color: #4a5d78; }}
</style></head><body>
<header>{icon}<span>{name}</span></header>
<main>
<p class="note">Stripe test mode, faked by Parley for development. Nothing is charged.</p>
{body}
</main></body></html>"""


def _account_branding() -> Obj:
    """What the account's Dashboard branding would be, set as `.docs/billing.md` says: the same
    values billing sends with each Checkout Session, and the icon uploaded there."""
    found: Obj = json.loads(json.dumps(BRANDING))
    found["icon"] = {"type": "url", "url": f"{get_settings().app_url}{ICON_PATH}"}
    return found


def _look(branding: Obj, key: str) -> str:
    value = branding.get(key)
    if isinstance(value, dict):
        url = value.get("url")
        return str(url) if url else ""
    return str(value) if value else ""


def _page(title: str, body: str, status: int = 200, branding: Obj | None = None) -> HTMLResponse:
    """A hosted page drawn with the session's branding, and the account's for anything the
    session leaves out, as Stripe does."""
    look = {**_account_branding(), **(branding or {})}
    icon = html.escape(_look(look, "logo") or _look(look, "icon"))
    favicon = html.escape(_look(look, "icon"))
    filled = PAGE.format(
        title=html.escape(title),
        favicon=f'<link rel="icon" href="{favicon}">' if favicon else "",
        font=FONTS.get(_look(look, "font_family"), "system-ui"),
        background=html.escape(_look(look, "background_color") or "#ffffff"),
        button=html.escape(_look(look, "button_color") or "#1b1b1a"),
        radius=BORDERS.get(_look(look, "border_style"), "8px"),
        icon=f'<img src="{icon}" alt="">' if icon else "",
        name=html.escape(_look(look, "display_name") or "Parley"),
        body=body,
    )
    return HTMLResponse(filled, status_code=status)


def _money(cents: int) -> str:
    return f"${cents // 100:,}"


def _date(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%b %-d, %Y")


@router.get("/checkout/{session_id}")
async def checkout_page(session_id: str) -> HTMLResponse:
    session = store.sessions.get(session_id)
    if session is None or session["status"] != "open":
        return _page("Checkout", "<h1>This checkout page has expired.</h1>", 404)
    plan = _plan_of_price(str(session["_price"]))
    trial_end = session["_trial_end"]
    charge = (
        f"<p>Nothing is charged today. The first payment of {_money(AMOUNTS[plan])} is on "
        f"{_date(trial_end)}.</p>"
        if isinstance(trial_end, int)
        else f"<p>{_money(AMOUNTS[plan])} today, then every {INTERVALS[plan]}.</p>"
    )
    cancel = html.escape(str(session["cancel_url"]))
    body = (
        f"<h1>Subscribe to Parley, {plan}</h1>{charge}"
        f'<form method="post" action="{session_id}/pay">'
        '<button class="pay" type="submit">Pay with test card</button></form>'
        f'<p><a href="{cancel}">Back to Parley</a></p>'
    )
    branding = session["_branding"]
    return _page("Checkout", body, branding=branding if isinstance(branding, dict) else None)


@router.post("/checkout/{session_id}/pay", response_model=None)
async def checkout_pay(session_id: str, request: Request) -> HTMLResponse | RedirectResponse:
    try:
        events = pay(session_id)
    except Refused as e:
        return _page("Checkout", f"<h1>{html.escape(str(e))}</h1>", 404)
    statuses = await deliver(request, events)
    if any(s >= 300 for s in statuses):
        listed = ", ".join(str(s) for s in statuses)
        return _page("Checkout", f"<h1>The webhook didn't take the events ({listed}).</h1>", 502)
    return RedirectResponse(str(store.sessions[session_id]["success_url"]), status_code=303)


@router.get("/portal/{portal_id}")
async def portal_page(portal_id: str) -> HTMLResponse:
    portal = store.portals.get(portal_id)
    if portal is None:
        return _page("Billing", "<h1>This billing page has expired.</h1>", 404)
    back = html.escape(str(portal["return_url"]))
    sub = _live_subscription(portal)
    if sub is None:
        body = f'<h1>No current plan</h1><p><a href="{back}">Return to Parley</a></p>'
        return _page("Billing", body)
    plan = _sub_plan(sub)
    end = _date(_period_end(sub))
    if sub["cancel_at_period_end"]:
        state = f"Your plan cancels on {end}."
        change = _button(portal_id, "renew", "Don't cancel")
    elif sub["status"] == "past_due":
        state = "The last payment failed."
        change = _button(portal_id, "recover", "Update card and pay")
    else:
        state = f"Renews on {end}."
        change = _button(portal_id, "cancel", "Cancel plan")
    other = "annual" if plan == "monthly" else "monthly"
    body = (
        f"<h1>Parley, {plan}</h1><p>{_money(AMOUNTS[plan])} per {INTERVALS[plan]}. {state}</p>"
        f"{change}{_button(portal_id, 'switch', f'Switch to {other}')}"
        "<h2>Test helpers</h2>"
        '<p class="note">These stand in for time passing on a Stripe test clock.</p>'
        f"{_button(portal_id, 'fail', 'Renewal payment fails')}"
        f"{_button(portal_id, 'recover', 'Renewal payment succeeds')}"
        f"{_button(portal_id, 'end', 'End the period now')}"
        f"{_button(portal_id, 'refund', 'Refund the last payment')}"
        f"{_button(portal_id, 'dispute', 'Open a dispute')}"
        f"{_button(portal_id, 'won', 'Dispute won')}"
        f"{_button(portal_id, 'lost', 'Dispute lost')}"
        f"{_button(portal_id, 'warn', 'Early fraud warning')}"
        f'<p><a href="{back}">Return to Parley</a></p>'
    )
    return _page("Billing", body)


def _button(portal_id: str, action: Action, label: str) -> str:
    return (
        f'<form method="post" action="{portal_id}/{action}">'
        f'<button type="submit">{html.escape(label)}</button></form>'
    )


@router.post("/portal/{portal_id}/{action}", response_model=None)
async def portal_do(
    portal_id: str, action: Action, request: Request
) -> HTMLResponse | RedirectResponse:
    try:
        events = portal_action(portal_id, action)
    except Refused as e:
        return _page("Billing", f"<h1>{html.escape(str(e))}</h1>", 404)
    statuses = await deliver(request, events)
    if any(s >= 300 for s in statuses):
        listed = ", ".join(str(s) for s in statuses)
        return _page("Billing", f"<h1>The webhook didn't take the events ({listed}).</h1>", 502)
    return RedirectResponse(f"{_pages_url()}/portal/{portal_id}", status_code=303)
