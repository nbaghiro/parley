"""Drafting a step and its gate, the draft card, the send checks and the two-phase send."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, drafts, sending
from app import outreach as steps
from app.cards.base import ActionRefused
from app.providers.fake_outreach import FakeGmail
from app.shapes import Exclude, Footer, QuietHours
from app.signals import RecordingClient
from app.tables import Activity, Decision, Message, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


@pytest.fixture(autouse=True)
def outbox() -> None:
    FakeGmail.sent.clear()


async def draft(session: AsyncSession, setup: outreach.Setup, c: object) -> Message:
    from app.tables import Candidate

    assert isinstance(c, Candidate)
    person = await outreach.person_of(session, c)
    m = await drafts.draft_step(
        session,
        setup.user,
        setup.search,
        c,
        person,
        channel="email",
        subject_line="Payments at Northwind",
        body="Hi Maya, your ledger work stood out.",
    )
    await drafts.gate(session, setup.user, setup.search, c, person, m)
    await session.commit()
    return m


async def test_a_step_is_drafted_once_under_its_key(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    first = await draft(session, setup, c)
    again = await draft(session, setup, c)
    assert first.id == again.id and first.key == "step:0"
    assert await session.scalar(select(func.count()).select_from(Message)) == 1
    # Review everything: the intro waits on a message decision, and the next step says so.
    [d] = (await session.scalars(select(Decision))).all()
    assert (d.kind, d.message_id, d.key) == ("message", first.id, "message:step:0")
    await session.refresh(c)
    assert c.next_step is not None and c.next_step["kind"] == "wait_you"


@pytest.mark.parametrize(
    ("autonomy", "intro", "follow_up"),
    [
        ("everything", "ask", "ask"),
        ("intros", "ask", "approve"),
        ("autopilot", "approve", "approve"),
    ],
)
def test_the_gate_by_autonomy(autonomy: str, intro: str, follow_up: str) -> None:
    rules = outreach.rules(autonomy=autonomy)
    assert drafts.gate_for(rules, 0) == intro
    assert drafts.gate_for(rules, 1) == follow_up


async def test_a_follow_up_under_approve_intros_is_approved_for_its_day(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    c = await outreach.candidate(session, setup, stage="contacted")
    sent_at = datetime.now(UTC) - timedelta(days=1)
    await outreach.message(session, setup, c, status="sent", sent_at=sent_at, thread_id="t-1")
    m = await draft(session, setup, c)
    assert m.key == "step:1" and m.status == "approved"
    assert m.subject == "Payments at Northwind"
    assert m.due_at is not None and abs(m.due_at - (sent_at + timedelta(days=4))).seconds < 5
    assert await session.scalar(select(func.count()).select_from(Decision)) == 0
    await session.refresh(c)
    assert c.next_step is not None and c.next_step["kind"] == "send"


async def test_drafting_refuses_what_cant_go(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    new = await outreach.candidate(session, setup, stage="new")
    with pytest.raises(ActionRefused, match="waiting for a decision"):
        await draft(session, setup, new)
    no_email = await outreach.candidate(session, setup, name="Leah Park", email=None)
    with pytest.raises(ActionRefused, match="no work email"):
        await draft(session, setup, no_email)


async def test_approving_on_the_draft_card_resolves_the_decision(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await draft(session, setup, c)
    key = f"draft:message:{m.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["step"] == "Intro" and card["status"] == "draft" and card["can_approve"]
    assert card["decision_id"] is not None and card["from"] == "avery@example.com"
    assert card["candidate"]["email_status"] == "verified"

    r = await client.post(
        "/api/act", json={"verb": "edit", "ref": key, "args": {"body": "Hi Maya, shorter."}}
    )
    assert r.json()["body"] == "Hi Maya, shorter." and r.json()["author"] == "you"
    r = await client.post("/api/act", json={"verb": "approve", "ref": key})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    d = await session.scalar(select(Decision))
    assert d is not None
    await session.refresh(d)
    assert d.answer == {"approve": True}
    names = [(s.workflow_id, s.name) for s in sent.sent]
    assert (f"candidate:{c.id}", "decided") in names
    verbs = (await session.scalars(select(Activity.verb).order_by(Activity.id))).all()
    assert "message.edited" in verbs and "message.approved" in verbs


async def test_discarding_cancels_and_resolves_without_approval(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await draft(session, setup, c)
    r = await client.post("/api/act", json={"verb": "discard", "ref": f"draft:message:{m.id}"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    d = await session.scalar(select(Decision))
    assert d is not None
    await session.refresh(d)
    assert d.answer == {"approve": False}
    assert (await client.get("/api/needs/count")).json()["total"] == 0


async def test_a_linkedin_note_is_marked_sent_by_the_recruiter(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    note = await outreach.message(session, setup, c, channel="linkedin", body="Hi Maya")
    key = f"draft:message:{note.id}"
    r = await client.post("/api/act", json={"verb": "approve", "ref": key})
    assert r.status_code == 409
    assert (
        await client.post("/api/act", json={"verb": "copy_open", "ref": key})
    ).status_code == 200
    r = await client.post("/api/act", json={"verb": "mark_sent", "ref": key})
    assert r.json()["status"] == "sent"
    await session.refresh(c)
    assert c.stage == "contacted"


async def test_two_phase_send(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    prepared = await sending.prepare(session, m.id)
    assert prepared.outcome == "ready"
    await session.commit()
    await session.refresh(m)
    assert m.status == "sending"
    assert m.external_id == f"<parley-{m.id}@example.com>"
    assert await sending.deliver(session, m.id)
    await session.commit()
    await session.refresh(m)
    await session.refresh(c)
    assert m.status == "sent" and m.external_id and m.external_id.startswith("fake-")
    assert m.thread_id is not None and c.stage == "contacted"
    [email] = FakeGmail.sent
    assert email.to == "Maya Okafor <maya@lumenpay.example>"
    assert "unsubscribe here" in email.text
    person = await outreach.person_of(session, c)
    assert person.last_contacted_at is not None


async def test_a_send_that_died_finds_its_email_in_sent(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    await sending.prepare(session, m.id)
    await session.commit()
    assert await sending.deliver(session, m.id)
    # As if the process stopped after Gmail took it but before the row was marked sent.
    await session.refresh(m)
    gmail_id = m.external_id
    m.status = "sending"
    m.external_id = f"<parley-{m.id}@example.com>"
    await session.commit()
    assert await sending.deliver(session, m.id)
    await session.commit()
    await session.refresh(m)
    assert m.status == "sent" and m.external_id == gmail_id
    assert len(FakeGmail.sent) == 1  # never sent twice


async def test_checks_that_wait_and_checks_that_cancel(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(
        session,
        make_user,
        quiet_hours=QuietHours(**{"from": "00:00", "to": "23:59", "tz": "UTC"}),
        exclude=Exclude(companies=["Fernpay"]),
    )
    quiet = await outreach.candidate(session, setup)
    waiting = await outreach.message(session, setup, quiet, status="approved")
    out = await sending.send_now(session, waiting.id)
    assert out.outcome == "held" and out.check is not None and out.check.name == "quiet_hours"
    await session.refresh(waiting)
    assert waiting.status == "approved" and waiting.due_at is not None

    excluded = await outreach.candidate(session, setup, name="Nina Volkova", company="Fernpay")
    gone = await outreach.message(session, setup, excluded, status="approved")
    out = await sending.send_now(session, gone.id)
    assert out.outcome == "cancelled" and out.check is not None
    assert out.check.reason == "Fernpay is on your excluded companies."
    failed = await session.scalar(select(Activity).where(Activity.verb == "message.failed"))
    assert failed is not None and failed.data["check"] == "excluded"


async def test_an_email_waits_for_a_postal_address_in_the_footer(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """CAN-SPAM and CASL: no email goes without the sender's postal address. The draft card
    says why and where to fix it (the field is on Settings), approving is refused, and an
    approved email that reaches the send without one fails rather than going out. Once the
    address is there, the same draft is approved and sent."""
    setup = await outreach.ready(session, make_user, footer=Footer(name="Avery Chen", address=" "))
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await draft(session, setup, c)
    reason = "Add your postal address to the email footer in Settings. Every email needs one."
    key = f"draft:message:{m.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["problem"] == reason and not card["can_approve"]
    r = await client.post("/api/act", json={"verb": "approve", "ref": key})
    assert r.status_code == 409 and reason in r.text

    approved = await outreach.message(
        session, setup, await outreach.candidate(session, setup, name="Dan Ray"), status="approved"
    )
    out = await sending.send_now(session, approved.id)
    assert out.outcome == "failed" and out.check is not None and out.check.name == "footer"
    assert out.check.reason == reason
    await session.refresh(approved)
    assert approved.status == "failed" and FakeGmail.sent == []

    r = await client.put(
        "/api/settings",
        json={
            **(await client.get("/api/settings")).json(),
            "footer": {"name": "Avery Chen", "address": "100 King St W, Toronto ON"},
        },
    )
    assert r.status_code == 200, r.text
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["problem"] == "" and card["can_approve"]
    r = await client.post("/api/act", json={"verb": "approve", "ref": key})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    # The request saved the rules in a session of its own.
    message_id = m.id
    session.expire_all()
    out = await sending.send_now(session, message_id)
    assert out.outcome == "ready", out.check
    [email] = FakeGmail.sent
    assert "100 King St W, Toronto ON" in email.text


async def test_pause_holds_a_send(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    user = await session.get(User, setup.user.id)
    assert user is not None
    user.paused_at = datetime.now(UTC)
    await session.commit()
    out = await sending.send_now(session, m.id)
    assert out.outcome == "held" and out.check is not None and out.check.name == "paused"
    user.paused_at = None
    c.paused_at = datetime.now(UTC)
    await session.commit()
    out = await sending.send_now(session, m.id)
    assert out.check is not None and out.check.reason == "You paused Maya."


async def test_the_daily_limit_counts_sends_under_way(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, daily_limit=1)
    a = await outreach.candidate(session, setup)
    b = await outreach.candidate(session, setup, name="Dan Ray")
    first = await outreach.message(session, setup, a, status="approved")
    second = await outreach.message(session, setup, b, status="approved")
    assert (await sending.prepare(session, first.id)).outcome == "ready"
    await session.commit()
    held = await sending.prepare(session, second.id)
    assert held.outcome == "held" and held.check is not None
    assert held.check.name == "daily_limit"


async def test_a_follow_up_waits_for_its_day(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC), thread_id="t-1"
    )
    follow_up = await outreach.message(session, setup, c, status="approved", key="step:1")
    out = await sending.send_now(session, follow_up.id)
    assert out.check is not None and out.check.name == "schedule"


async def test_an_invalid_address_cancels(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(
        session, setup, email="nina@invalid.fernpay.example", verified=None
    )
    m = await outreach.message(session, setup, c, status="approved")
    out = await sending.send_now(session, m.id)
    assert out.outcome == "cancelled"
    person = await outreach.person_of(session, c)
    await session.refresh(person)
    assert person.email_status == "invalid" and person.email_checked_at is not None


def test_message_keys() -> None:
    import uuid

    reply = uuid.uuid4()
    assert steps.step_number("step:3") == 3 and steps.step_number("answer:x") is None
    assert steps.answer_reply_id(steps.answer_key(reply)) == reply
    assert steps.answer_reply_id("step:0") is None


async def test_open_decisions_are_withdrawn_when_the_workflow_moves_on(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await draft(session, setup, c)
    assert await decisions.withdraw_for(session, user_id=setup.user.id, message_id=m.id) == 1
    d = await session.scalar(select(Decision))
    assert d is not None and d.status == "withdrawn" and d.resolved_at is not None
    assert not await decisions.resolve(session, d, {"approve": True})


async def test_an_unconfirmed_send_counts_against_its_own_day_only(
    session: AsyncSession, make_user: MakeUser
) -> None:
    from app import checks

    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = Message(
        user_id=setup.user.id,
        candidate_id=c.id,
        channel="email",
        direction="out",
        key="step:0",
        author="parley",
        status="approved",
        body="Hello",
    )
    session.add(m)
    await session.commit()
    now = datetime.now(UTC)
    assert (await sending.prepare(session, m.id, now=now)).outcome == "ready"
    await session.commit()
    tz = "America/Toronto"
    assert await checks.sends_today(session, setup.user.id, tz, now) == 1
    # Left `sending` by a send Gmail never confirmed, it stops counting the next day.
    assert await checks.sends_today(session, setup.user.id, tz, now + timedelta(days=1)) == 0
