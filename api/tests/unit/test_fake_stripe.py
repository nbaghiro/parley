"""The fake Stripe speaks Stripe's API as the official SDK reads it: the SDK's own requests get
answers it parses into its own classes, and every webhook event the fake sends passes the SDK's
signature check and parses into the object its type names."""

import json
from urllib.parse import urlsplit

import pytest
import stripe

from app import billing
from app.providers import fake_stripe


def _verified(event: fake_stripe.Obj) -> stripe.Event:
    payload = json.dumps(event).encode()
    header = fake_stripe.signature(payload, fake_stripe.WEBHOOK_SECRET)
    return fake_stripe.fake_client().construct_event(payload, header, fake_stripe.WEBHOOK_SECRET)


def _last(url: str) -> str:
    return urlsplit(url).path.rsplit("/", 1)[-1]


async def _paid(client: stripe.StripeClient) -> tuple[str, list[fake_stripe.Obj]]:
    customer = await client.v1.customers.create_async(
        {"email": "avery@example.com", "name": "Avery Chen"}
    )
    assert isinstance(customer, stripe.Customer)
    session = await client.v1.checkout.sessions.create_async(
        {
            "mode": "subscription",
            "customer": customer.id,
            "line_items": [{"price": fake_stripe.PRICES["monthly"], "quantity": 1}],
            "success_url": "https://parley.example/settings?billing=done",
            "cancel_url": "https://parley.example/settings?billing=cancelled",
            "integration_identifier": "parley_test_abcdefgh",
            "branding_settings": billing.branding("https://parley.example"),
        }
    )
    assert isinstance(session, stripe.checkout.Session)
    assert session.mode == "subscription"
    assert session.url is not None
    return customer.id, fake_stripe.pay(_last(session.url))


async def test_every_event_through_a_plan_s_life_parses_with_the_sdk() -> None:
    fake_stripe.reset()
    client = fake_stripe.fake_client()
    customer, events = await _paid(client)
    portal = await client.v1.billing_portal.sessions.create_async(
        {"customer": customer, "return_url": "https://parley.example/settings"}
    )
    assert isinstance(portal, stripe.billing_portal.Session)
    for action in (
        "cancel",
        "renew",
        "switch",
        "fail",
        "recover",
        "refund",
        "dispute",
        "won",
        "dispute",
        "lost",
        "warn",
        "end",
    ):
        events += fake_stripe.portal_action(_last(portal.url), action)

    kinds: set[str] = set()
    for raw in events:
        event = _verified(raw)
        kinds.add(event.type)
        assert event.api_version == stripe.api_version
        obj = event.data.object
        if event.type.startswith("customer.subscription."):
            assert isinstance(obj, stripe.Subscription)
            item = obj["items"].data[0]
            assert isinstance(item, stripe.SubscriptionItem)
            assert item.current_period_end > item.current_period_start
            assert item.price.recurring is not None
        elif event.type == "charge.refunded":
            assert isinstance(obj, stripe.Charge)
            assert obj.refunded
            assert obj.amount_refunded == obj.amount
        elif event.type.startswith("charge.dispute."):
            assert isinstance(obj, stripe.Dispute)
            assert isinstance(obj.payment_intent, str)
        elif event.type.startswith("radar."):
            assert isinstance(obj, stripe.radar.EarlyFraudWarning)
            assert obj.actionable
        elif event.type.startswith("invoice."):
            assert isinstance(obj, stripe.Invoice)
            assert obj.parent is not None
            assert obj.parent.subscription_details is not None
            subscription = obj.parent.subscription_details.subscription
            assert isinstance(subscription, str)
            assert subscription.startswith("sub_")
        else:
            assert isinstance(obj, stripe.checkout.Session)
            assert obj.payment_status == "paid"
            assert obj.subscription is not None
    assert kinds == {
        "checkout.session.completed",
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
        "invoice.paid",
        "invoice.payment_failed",
        "charge.refunded",
        "charge.dispute.created",
        "charge.dispute.closed",
        "radar.early_fraud_warning.created",
    }


async def test_a_charge_leads_to_its_subscription_as_billing_looks_it_up() -> None:
    fake_stripe.reset()
    client = fake_stripe.fake_client()
    await _paid(client)
    [charge] = fake_stripe.store.charges.values()
    found = await client.v1.charges.retrieve_async(str(charge["id"]))
    assert isinstance(found, stripe.Charge)
    assert isinstance(found.payment_intent, str)
    payments = await client.v1.invoice_payments.list_async(
        {
            "payment": {"type": "payment_intent", "payment_intent": found.payment_intent},
            "status": "paid",
        }
    )
    [payment] = [p async for p in payments.auto_paging_iter()]
    assert isinstance(payment, stripe.InvoicePayment)
    assert isinstance(payment.invoice, str)
    invoice = await client.v1.invoices.retrieve_async(payment.invoice)
    assert isinstance(invoice, stripe.Invoice)
    assert invoice.parent is not None
    assert invoice.parent.type == "subscription_details"
    assert invoice.parent.subscription_details is not None
    assert invoice.parent.subscription_details.subscription in fake_stripe.store.subscriptions


async def test_the_sdk_reads_the_fake_s_refusals_as_stripe_errors() -> None:
    fake_stripe.reset()
    client = fake_stripe.fake_client()
    with pytest.raises(stripe.InvalidRequestError, match="No such customer"):
        await client.v1.checkout.sessions.create_async(
            {
                "mode": "subscription",
                "customer": "cus_missing",
                "line_items": [{"price": fake_stripe.PRICES["monthly"], "quantity": 1}],
                "success_url": "https://parley.example/s",
                "cancel_url": "https://parley.example/c",
            }
        )
    customer = await client.v1.customers.create_async({"email": "a@b.co"})
    with pytest.raises(stripe.InvalidRequestError, match="No such price"):
        await client.v1.checkout.sessions.create_async(
            {
                "mode": "subscription",
                "customer": customer.id,
                "line_items": [{"price": "price_someone_elses", "quantity": 1}],
                "success_url": "https://parley.example/s",
                "cancel_url": "https://parley.example/c",
            }
        )
    with pytest.raises(stripe.InvalidRequestError, match="No such subscription"):
        await client.v1.subscriptions.retrieve_async("sub_missing")


async def test_an_idempotency_key_answers_the_same_customer() -> None:
    fake_stripe.reset()
    client = fake_stripe.fake_client()
    first = await client.v1.customers.create_async({"email": "a@b.co"}, {"idempotency_key": "k1"})
    second = await client.v1.customers.create_async({"email": "a@b.co"}, {"idempotency_key": "k1"})
    assert first.id == second.id
    assert len(fake_stripe.store.customers) == 1


def test_a_signature_from_another_secret_fails_the_sdk_s_check() -> None:
    payload = json.dumps(fake_stripe.event("invoice.paid", {"object": "invoice", "id": "in_1"}))
    header = fake_stripe.signature(payload.encode(), "whsec_other")
    with pytest.raises(stripe.SignatureVerificationError):
        fake_stripe.fake_client().construct_event(payload, header, fake_stripe.WEBHOOK_SECRET)
