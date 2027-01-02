"""Billing through the fake Stripe: Checkout and the portal's pages send signed webhooks back
into the app exactly as Stripe would, so these run the real routes, signature check and handler."""

import json
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import billing
from app.providers import fake_stripe
from app.settings import get_settings
from app.signals import RecordingClient
from app.tables import Activity, Search, StripeEvent, User
from tests.conftest import MakeUser
from tests.helpers import sign_in


def _path(url: str) -> str:
    return urlsplit(url).path


async def _checkout(client: AsyncClient, plan: str = "monthly") -> str:
    r = await client.post("/api/billing/checkout", json={"plan": plan})
    assert r.status_code == 200, r.text
    return str(r.json()["url"])


async def _pay(client: AsyncClient, url: str) -> None:
    page = await client.get(_path(url))
    assert page.status_code == 200
    assert "Pay with test card" in page.text
    r = await client.post(f"{_path(url)}/pay")
    assert r.status_code == 303, r.text
    assert r.headers["location"] == f"{get_settings().app_url}/settings?billing=done"


async def _portal(client: AsyncClient, action: str) -> None:
    r = await client.post("/api/billing/portal")
    assert r.status_code == 200, r.text
    done = await client.post(f"{_path(r.json()['url'])}/{action}")
    assert done.status_code == 303, done.text


async def _billing(client: AsyncClient) -> dict[str, object]:
    me = await client.get("/api/me")
    assert me.status_code == 200, me.text
    found: dict[str, object] = me.json()["user"]["billing"]
    return found


async def _fresh(session: AsyncSession, user: User) -> User:
    session.expire_all()
    found = await session.get(User, user.id)
    assert found is not None
    return found


async def _post_event(
    client: AsyncClient, event: fake_stripe.Obj, *, secret: str | None = None
) -> Response:
    payload = json.dumps(event).encode()
    sig = fake_stripe.signature(payload, secret or fake_stripe.WEBHOOK_SECRET)
    return await client.post(
        "/api/stripe/webhook",
        content=payload,
        headers={"Stripe-Signature": sig, "Content-Type": "application/json"},
    )


def _subscription() -> fake_stripe.Obj:
    [sub] = fake_stripe.store.subscriptions.values()
    return sub


async def test_a_new_account_is_on_a_fourteen_day_trial(
    client: AsyncClient, make_user: MakeUser
) -> None:
    sign_in(client, await make_user())
    found = await _billing(client)
    assert found["plan"] == "trial"
    ends = datetime.fromisoformat(str(found["trial_ends_at"]))
    assert abs(ends - (datetime.now(UTC) + timedelta(days=14))) < timedelta(minutes=1)
    assert found["paid_until"] is None


async def test_choosing_monthly_in_the_trial_keeps_the_trial_and_the_webhooks_set_the_plan(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    await _pay(client, await _checkout(client))

    found = await _billing(client)
    assert found["plan"] == "monthly"
    assert found["first_payment_due"] is True
    paid_until = datetime.fromisoformat(str(found["paid_until"]))
    trial_ends_at = datetime.fromisoformat(str(found["trial_ends_at"]))
    assert abs(paid_until - trial_ends_at) < timedelta(seconds=1)
    fresh = await _fresh(session, user)
    assert fresh.stripe_customer_id in fake_stripe.store.customers
    assert fresh.subscription_status == "trialing"
    sub = _subscription()
    assert sub["trial_end"] == int(fresh.trial_ends_at.timestamp())
    [session_obj] = fake_stripe.store.sessions.values()
    assert session_obj["integration_identifier"] == billing.INTEGRATION
    handled = await session.scalars(select(StripeEvent.type).order_by(StripeEvent.type))
    assert handled.all() == [
        "checkout.session.completed",
        "customer.subscription.created",
        "invoice.paid",
    ]
    chosen = await session.scalars(select(Activity.data).where(Activity.verb == "plan.chosen"))
    assert chosen.all() == [{"plan": "monthly"}]

    again = await client.post("/api/billing/checkout", json={"plan": "annual"})
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "billing_refused"


async def test_choosing_a_plan_near_the_trial_end_charges_now_and_reuses_the_customer(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    await client.post("/api/billing/checkout", json={"plan": "monthly"})
    fresh = await _fresh(session, user)
    customer = fresh.stripe_customer_id
    fresh.trial_ends_at = datetime.now(UTC) + timedelta(days=1)
    await session.commit()

    await _pay(client, await _checkout(client, "annual"))
    found = await _billing(client)
    assert found["plan"] == "annual"
    assert found["first_payment_due"] is False
    paid_until = datetime.fromisoformat(str(found["paid_until"]))
    assert timedelta(days=364) < paid_until - datetime.now(UTC) < timedelta(days=367)
    assert (await _fresh(session, user)).stripe_customer_id == customer
    assert len(fake_stripe.store.customers) == 1


async def test_a_webhook_with_a_bad_or_stale_signature_is_refused(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    await _pay(client, await _checkout(client))
    event = fake_stripe.event("customer.subscription.updated", _subscription())
    payload = json.dumps(event).encode()

    wrong = await _post_event(client, event, secret="whsec_someone_else")
    assert wrong.status_code == 400
    assert wrong.json()["detail"]["code"] == "bad_signature"
    unsigned = await client.post("/api/stripe/webhook", content=payload)
    assert unsigned.status_code == 400
    stale = fake_stripe.signature(payload, fake_stripe.WEBHOOK_SECRET, int(time.time()) - 600)
    old = await client.post(
        "/api/stripe/webhook", content=payload, headers={"Stripe-Signature": stale}
    )
    assert old.status_code == 400
    tampered = await client.post(
        "/api/stripe/webhook",
        content=payload.replace(b'"livemode": false', b'"livemode": true'),
        headers={"Stripe-Signature": fake_stripe.signature(payload, fake_stripe.WEBHOOK_SECRET)},
    )
    assert tampered.status_code == 400
    assert await session.scalar(select(StripeEvent).where(StripeEvent.id == event["id"])) is None


async def test_the_same_event_twice_is_handled_once(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    await _pay(client, await _checkout(client))
    await _portal(client, "fail")
    failed = await session.scalar(
        select(func.count()).select_from(Activity).where(Activity.verb == "plan.payment_failed")
    )
    assert failed == 1

    [invoice] = [i for i in fake_stripe.store.invoices.values() if i["status"] == "open"]
    event = fake_stripe.event("invoice.payment_failed", invoice)
    first = await _post_event(client, event)
    second = await _post_event(client, event)
    assert (first.status_code, second.status_code) == (200, 200)
    seen = await session.scalar(
        select(func.count()).select_from(StripeEvent).where(StripeEvent.id == event["id"])
    )
    assert seen == 1
    again = await session.scalar(
        select(func.count()).select_from(Activity).where(Activity.verb == "plan.payment_failed")
    )
    assert again == 1
    assert (await _fresh(session, user)).subscription_status == "past_due"


async def test_events_out_of_order_leave_the_account_as_stripe_has_it(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    await _pay(client, await _checkout(client))
    active = json.loads(json.dumps(_subscription()))
    await _portal(client, "end")
    assert (await _billing(client))["plan"] == "ended"

    late = [
        fake_stripe.event("customer.subscription.created", active),
        fake_stripe.event("customer.subscription.updated", active),
    ]
    for event in late:
        assert (await _post_event(client, event)).status_code == 200
    fresh = await _fresh(session, user)
    assert fresh.plan == "ended"
    assert fresh.subscription_status == "canceled"


async def test_a_subscription_that_ended_before_its_events_arrived_grants_no_plan(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    url = await _checkout(client)
    created, *_ = fake_stripe.pay(_path(url).rsplit("/", 1)[-1])
    sub = _subscription()
    deleted = fake_stripe.event("customer.subscription.deleted", fake_stripe.cancel_now(sub))
    for event in (deleted, created):
        assert (await _post_event(client, event)).status_code == 200
    fresh = await _fresh(session, user)
    assert fresh.plan == "trial"
    assert fresh.stripe_subscription_id is None


async def test_a_failed_renewal_shows_a_note_and_keeps_the_plan_until_it_is_paid(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    await _pay(client, await _checkout(client))
    await _portal(client, "fail")
    found = await _billing(client)
    assert found["plan"] == "monthly"
    assert found["payment_failed"] is True

    await _portal(client, "recover")
    found = await _billing(client)
    assert found["payment_failed"] is False
    assert found["first_payment_due"] is False


async def test_cancelling_keeps_the_plan_until_the_period_ends_then_pauses_everything(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    await _pay(client, await _checkout(client))
    await _portal(client, "cancel")
    found = await _billing(client)
    assert found["plan"] == "monthly"
    assert found["cancels_at"] == found["paid_until"]

    await _portal(client, "renew")
    assert (await _billing(client))["cancels_at"] is None
    await _portal(client, "cancel")
    await _portal(client, "end")
    found = await _billing(client)
    assert found["plan"] == "ended"
    assert found["cancels_at"] is None
    fresh = await _fresh(session, user)
    assert fresh.paused_at is not None
    assert fresh.paused_by == "billing"
    ended = await session.scalars(select(Activity.data).where(Activity.verb == "plan.ended"))
    assert ended.all() == [{"was": "monthly"}]


async def test_a_trial_that_ran_out_pauses_everything_and_choosing_a_plan_lifts_it(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = Search(user_id=user.id, title="Running", status="running")
    session.add(search)
    await session.flush()
    search_id = search.id
    fresh = await _fresh(session, user)
    fresh.trial_ends_at = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()

    assert await billing.end_lapsed_trials() == 1
    assert await billing.end_lapsed_trials() == 0
    fresh = await _fresh(session, user)
    assert (fresh.plan, fresh.paused_by) == ("ended", "billing")
    assert fresh.paused_at is not None
    resume = await client.post("/api/settings/resume")
    assert resume.status_code == 409
    assert resume.json()["detail"]["code"] == "plan_ended"
    line = (await client.get(f"/api/searches/{search_id}")).json()["status_line"]
    assert line.startswith("Paused")

    await _pay(client, await _checkout(client))
    fresh = await _fresh(session, user)
    assert fresh.plan == "monthly"
    assert fresh.paused_at is None
    assert fresh.paused_by is None
    assert f"search:{search_id}" in {s.workflow_id for s in sent.named("resume")}


async def test_a_pause_of_your_own_stays_after_choosing_a_plan(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    assert (await client.post("/api/settings/pause")).status_code == 200
    fresh = await _fresh(session, user)
    fresh.trial_ends_at = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()
    assert (await _billing(client))["plan"] == "ended"

    await _pay(client, await _checkout(client))
    fresh = await _fresh(session, user)
    assert fresh.plan == "monthly"
    assert (fresh.paused_at is not None, fresh.paused_by) == (True, "you")


async def test_reading_the_account_records_a_trial_that_ran_out(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    fresh = await _fresh(session, user)
    fresh.trial_ends_at = datetime.now(UTC) - timedelta(seconds=5)
    await session.commit()
    me = (await client.get("/api/me")).json()["user"]
    assert me["billing"]["plan"] == "ended"
    assert me["paused_by"] == "billing"
    ended = await session.scalars(select(Activity.data).where(Activity.verb == "plan.ended"))
    assert ended.all() == [{"was": "trial"}]


async def test_deleting_the_account_cancels_the_subscription_first(
    client: AsyncClient, make_user: MakeUser
) -> None:
    sign_in(client, await make_user())
    await _pay(client, await _checkout(client))
    assert (await client.delete("/api/me")).status_code == 204
    assert _subscription()["status"] == "canceled"


async def test_the_portal_needs_a_plan_and_billing_needs_stripe(
    client: AsyncClient, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, await make_user())
    r = await client.post("/api/billing/portal")
    assert r.status_code == 409
    monkeypatch.setattr(get_settings(), "fake_providers", frozenset())
    r = await client.post("/api/billing/checkout", json={"plan": "monthly"})
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "billing_unavailable"
    hosted = await client.get("/api/dev/stripe/checkout/cs_test_x")
    assert hosted.status_code == 404


async def _pay_now(client: AsyncClient, session: AsyncSession, user: User) -> None:
    """Choose monthly with a day of the trial left, so the first payment is taken now."""
    fresh = await _fresh(session, user)
    fresh.trial_ends_at = datetime.now(UTC) + timedelta(days=1)
    await session.commit()
    await _pay(client, await _checkout(client))


def _sent(kind: str) -> fake_stripe.Obj:
    """The object of the fake's last event of `kind`, rebuilt as an event to post again."""
    if kind == "charge.refunded":
        [charge] = fake_stripe.store.charges.values()
        return fake_stripe.event(kind, charge)
    [dispute] = fake_stripe.store.disputes.values()
    return fake_stripe.event(kind, dispute)


async def _count(session: AsyncSession, verb: str) -> int | None:
    return await session.scalar(
        select(func.count()).select_from(Activity).where(Activity.verb == verb)
    )


async def test_checkout_sessions_carry_parleys_branding(
    client: AsyncClient, make_user: MakeUser
) -> None:
    sign_in(client, await make_user())
    page = await client.get(_path(await _checkout(client)))
    [sent] = fake_stripe.store.sessions.values()
    assert sent["_branding"] == {
        "display_name": "Parley",
        "background_color": "#f8f8f7",
        "button_color": "#1b1b1a",
        "border_style": "rounded",
        "font_family": "inter",
    }
    assert "background: #f8f8f7" in page.text
    assert "Inter" in page.text
    public = billing.branding("https://parleyhq.ai")
    assert public.get("icon") == {"type": "url", "url": "https://parleyhq.ai/parley-icon.png"}


async def test_a_refund_shows_in_settings_and_keeps_the_plan(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    await _pay_now(client, session, user)
    assert (await _billing(client))["last_refund"] is None

    await _portal(client, "refund")
    found = await _billing(client)
    assert found["plan"] == "monthly"
    refund = found["last_refund"]
    assert isinstance(refund, dict)
    assert refund["amount"] == 9900
    at = datetime.fromisoformat(str(refund["at"]))
    assert abs(at - datetime.now(UTC)) < timedelta(minutes=1)
    assert await _count(session, "plan.refunded") == 1

    again = _sent("charge.refunded")
    for _ in range(2):
        assert (await _post_event(client, again)).status_code == 200
    assert await _count(session, "plan.refunded") == 2
    seen = await session.scalar(
        select(func.count()).select_from(StripeEvent).where(StripeEvent.id == again["id"])
    )
    assert seen == 1
    fresh = await _fresh(session, user)
    assert (fresh.plan, fresh.paused_at) == ("monthly", None)


async def test_an_open_dispute_keeps_the_plan_and_warns_the_owner_and_a_lost_one_ends_it(
    client: AsyncClient,
    make_user: MakeUser,
    session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user = await make_user()
    sign_in(client, user)
    await _pay_now(client, session, user)

    with caplog.at_level("WARNING", logger="parley.billing"):
        await _portal(client, "dispute")
    [dispute] = fake_stripe.store.disputes.values()
    [opened] = [r for r in caplog.records if "dispute opened" in r.getMessage()]
    assert opened.levelname == "WARNING"
    assert str(dispute["id"]) in opened.getMessage()
    assert str(user.id) in opened.getMessage()
    assert (await _billing(client))["plan"] == "monthly"

    await _portal(client, "lost")
    found = await _billing(client)
    assert found["plan"] == "ended"
    assert _subscription()["status"] == "canceled"
    fresh = await _fresh(session, user)
    assert (fresh.subscription_status, fresh.paused_by) == ("canceled", "billing")
    assert await _count(session, "plan.ended") == 1

    closed = _sent("charge.dispute.closed")
    for _ in range(2):
        assert (await _post_event(client, closed)).status_code == 200
    assert await _count(session, "plan.ended") == 1


async def test_a_won_dispute_changes_nothing(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    await _pay_now(client, session, user)
    await _portal(client, "dispute")
    await _portal(client, "won")
    found = await _billing(client)
    assert found["plan"] == "monthly"
    assert found["last_refund"] is None
    assert _subscription()["status"] == "active"


async def test_an_early_fraud_warning_warns_the_owner_and_changes_nothing(
    client: AsyncClient,
    make_user: MakeUser,
    session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    user = await make_user()
    sign_in(client, user)
    await _pay_now(client, session, user)
    [charge] = fake_stripe.store.charges.values()
    warning = fake_stripe.fraud_warning(charge)
    data = warning["data"]
    assert isinstance(data, dict)
    obj = data["object"]
    assert isinstance(obj, dict)
    # Stripe may leave the PaymentIntent out; billing then reads it from the charge.
    obj["payment_intent"] = None

    with caplog.at_level("WARNING", logger="parley.billing"):
        assert (await _post_event(client, warning)).status_code == 200
    [warned] = [r for r in caplog.records if "early fraud warning" in r.getMessage()]
    assert str(obj["id"]) in warned.getMessage()
    assert str(user.id) in warned.getMessage()
    fresh = await _fresh(session, user)
    assert (fresh.plan, fresh.subscription_status, fresh.refunded_at) == ("monthly", "active", None)
    assert charge["refunded"] is False
