"""Drafting a step and its gate, the draft card, the send checks and the two-phase send."""

import uuid
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import checks, decisions, drafts, sending
from app import outreach as steps
from app.providers.fake_outreach import FakeGmail
from app.refusals import ActionRefused, BadArgs
from app.shapes import Exclude, Footer, NextStep, QuietHours, Step
from app.signals import RecordingClient
from app.status import when
from app.tables import Activity, Decision, Message, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import card, resolve, sign_in


async def test_a_step_is_drafted_once_under_its_key(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    first = await outreach.drafted(session, setup, c)
    again = await outreach.drafted(session, setup, c)
    assert first.id == again.id
    assert first.key == "step:0"
    assert await session.scalar(select(func.count()).select_from(Message)) == 1
    # Review everything: the intro waits on a message decision, and the next step says so.
    [d] = (await session.scalars(select(Decision))).all()
    assert (d.kind, d.message_id, d.key) == ("message", first.id, "message:step:0")
    await session.refresh(c)
    assert c.next_step is not None
    assert c.next_step.kind == "wait_you"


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
    m = await outreach.drafted(session, setup, c)
    assert m.key == "step:1"
    assert m.status == "approved"
    assert m.subject == "Payments at Northwind"
    assert m.due_at is not None
    assert abs(m.due_at - (sent_at + timedelta(days=4))).seconds < 5
    assert await session.scalar(select(func.count()).select_from(Decision)) == 0
    await session.refresh(c)
    assert c.next_step is not None
    assert c.next_step.kind == "send"


async def test_drafting_refuses_what_cant_go(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    new = await outreach.candidate(session, setup, stage="new")
    with pytest.raises(ActionRefused, match="waiting for a decision"):
        await outreach.drafted(session, setup, new)
    no_email = await outreach.candidate(session, setup, name="Leah Park", email=None)
    with pytest.raises(ActionRefused, match="no email address"):
        await outreach.drafted(session, setup, no_email)


async def test_approving_on_the_draft_card_resolves_the_decision(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.drafted(session, setup, c)
    key = f"draft:message:{m.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["step"] == "Intro"
    assert card["status"] == "draft"
    assert card["can_approve"]
    assert card["decision_id"] is not None
    assert card["from"] == "avery@example.com"
    assert card["candidate"]["email_status"] == "verified"

    r = await client.post(
        "/api/act", json={"verb": "edit", "ref": key, "args": {"body": "Hi Maya, shorter."}}
    )
    assert r.json()["body"] == "Hi Maya, shorter."
    assert r.json()["author"] == "you"
    unchanged = {"subject": None, "body": "Hi Maya, shorter still."}
    r = await client.post("/api/act", json={"verb": "edit", "ref": key, "args": unchanged})
    assert r.json()["subject"] == "Payments at Northwind"
    assert r.json()["body"] == "Hi Maya, shorter still."
    r = await client.post("/api/act", json={"verb": "edit", "ref": key, "args": {"body": 5}})
    assert r.status_code == 422
    r = await client.post("/api/act", json={"verb": "approve", "ref": key})
    assert r.status_code == 200
    assert r.json()["status"] == "approved"
    d = await session.scalar(select(Decision))
    assert d is not None
    await session.refresh(d)
    assert d.answer == {"approve": True}
    verbs = (await session.scalars(select(Activity.verb).order_by(Activity.id))).all()
    assert "message.edited" in verbs
    assert "message.approved" in verbs


async def test_discarding_cancels_and_resolves_without_approval(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.drafted(session, setup, c)
    r = await client.post("/api/act", json={"verb": "discard", "ref": f"draft:message:{m.id}"})
    assert r.status_code == 200
    assert r.json()["status"] == "cancelled"
    d = await session.scalar(select(Decision))
    assert d is not None
    await session.refresh(d)
    assert d.answer == {"approve": False}
    assert (await client.get("/api/needs/count")).json()["total"] == 0


async def test_discarding_an_intro_skips_the_person_and_undo_brings_them_back(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    """Discarding the intro skips the person, so their place in the pipeline frees up and
    sourcing can fill it. Undo on the person puts them back up for review."""
    setup = await outreach.ready(session, make_user, autonomy="intros")
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.drafted(session, setup, c)
    [d] = await decisions.open_for(session, user_id=setup.user.id, kind="message")

    r = await resolve(client, d.id, "discard")
    assert r.status_code == 200, r.text
    assert (await card(client, f"draft:message:{m.id}"))["status"] == "cancelled"
    await session.refresh(c)
    await session.refresh(m)
    await session.refresh(d)
    assert (c.stage, m.status, d.answer) == ("skipped", "cancelled", {"approve": False})
    names = [(s.workflow_id, s.name) for s in sent.sent]
    assert (f"search:{setup.search.id}", "pipeline_changed") in names
    assert (f"candidate:{c.id}", "stop") in names
    verbs = (await session.scalars(select(Activity.verb).order_by(Activity.created_at))).all()
    assert verbs[-2:] == ["message.discarded", "candidate.skipped"]

    r = await client.post("/api/act", json={"verb": "undo", "ref": f"person:candidate:{c.id}"})
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "new"
    assert r.json()["decision_id"] is not None


async def test_discarding_a_follow_up_keeps_the_person_where_they_are(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC) - timedelta(days=4)
    )
    m = await outreach.drafted(session, setup, c)
    assert m.key == "step:1"
    r = await client.post("/api/act", json={"verb": "discard", "ref": f"draft:message:{m.id}"})
    assert r.status_code == 200, r.text
    await session.refresh(c)
    assert c.stage == "contacted"


async def test_discarding_an_approved_follow_up_clears_the_step(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(
        session,
        setup,
        c,
        status="sent",
        sent_at=datetime.now(UTC) - timedelta(days=1),
        thread_id="t",
    )
    m = await outreach.drafted(session, setup, c)
    assert m.status == "approved"
    await session.refresh(c)
    assert c.next_step is not None
    assert c.next_step.message_id == str(m.id)

    r = await client.post("/api/act", json={"verb": "discard", "ref": f"draft:message:{m.id}"})
    assert r.status_code == 200
    assert r.json()["status"] == "cancelled"
    await session.refresh(c)
    assert c.next_step is not None
    assert c.next_step.kind == "none"
    [person] = (await client.get("/api/cards", params={"ref": f"person:candidate:{c.id}"})).json()
    assert person["next_step"]["kind"] == "none"


async def test_a_linkedin_note_decision_is_finished_by_marking_it_sent(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, email=None)
    person = await outreach.person_of(session, c)
    note = await drafts.draft_step(
        session,
        setup.user,
        setup.search,
        c,
        person,
        channel="linkedin",
        subject_line="",
        body="Hi Maya, quick note.",
    )
    d = await drafts.gate(session, setup.user, setup.search, c, person, note)
    assert d is not None
    other = await outreach.candidate(session, setup, name="Sam Lee")
    email = await outreach.drafted(session, setup, other)
    await session.commit()
    email_d = await decisions.open_one(
        session, user_id=setup.user.id, kind="message", message_id=email.id
    )
    assert email_d is not None
    listed = (await client.get("/api/decisions", params={"kind": "message"})).json()
    answers = {row["id"]: row["answers"] for row in listed["decisions"]}
    assert answers == {str(d.id): ["mark_sent", "discard"], str(email_d.id): ["approve", "discard"]}
    # Mark sent doesn't fit an email.
    r = await resolve(client, email_d.id, "mark_sent")
    assert r.status_code == 409
    r = await resolve(client, d.id, "mark_sent")
    assert r.status_code == 200
    [row] = r.json()["decisions"]
    assert row["status"] == "resolved"
    assert row["text"] == "Marked the LinkedIn note to Maya Okafor sent"
    assert (await card(client, f"draft:message:{note.id}"))["status"] == "sent"
    await session.refresh(c)
    assert c.stage == "contacted"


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


async def test_an_inmail_step_is_drafted_with_a_subject_and_edited_within_linkedin_limits(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(
        session,
        make_user,
        sequence=[Step(day=0, channel="linkedin", label="InMail", inmail=True)],
    )
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, email=None)
    person = await outreach.person_of(session, c)
    with pytest.raises(BadArgs, match="Add a subject line for the InMail"):
        await drafts.draft_step(
            session,
            setup.user,
            setup.search,
            c,
            person,
            channel="linkedin",
            subject_line="",
            body="Hi Maya",
        )
    inmail = await drafts.draft_step(
        session,
        setup.user,
        setup.search,
        c,
        person,
        channel="linkedin",
        subject_line="Payments role at Lumen",
        body="Hi Maya, " + "a longer note than a connection request allows. " * 10,
    )
    assert await drafts.gate(session, setup.user, setup.search, c, person, inmail) is not None
    await session.commit()
    key = f"draft:message:{inmail.id}"
    shown = await card(client, key)
    assert (shown["channel"], shown["inmail"], shown["subject"]) == (
        "linkedin",
        True,
        "Payments role at Lumen",
    )
    r = await client.post(
        "/api/act", json={"verb": "edit", "ref": key, "args": {"body": "x" * 1_901}}
    )
    assert r.status_code == 422
    assert "InMails are limited to 1,900 characters" in r.text
    r = await client.post(
        "/api/act", json={"verb": "edit", "ref": key, "args": {"subject": "Still hiring"}}
    )
    assert r.status_code == 200
    assert (await card(client, key))["subject"] == "Still hiring"
    r = await client.post("/api/act", json={"verb": "mark_sent", "ref": key})
    assert r.json()["status"] == "sent"
    await session.refresh(c)
    assert c.stage == "contacted"
    moved = await session.scalar(
        select(Activity).where(
            Activity.candidate_id == c.id, Activity.verb == "candidate.contacted"
        )
    )
    assert moved is not None
    assert moved.data["why"] == "Sent a LinkedIn InMail"


async def test_two_phase_send(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    prepared = await sending.prepare(session, m.id)
    assert prepared.outcome == "ready"
    await session.commit()
    await session.refresh(m)
    assert m.status == "sending"
    assert m.external_id == f"<parley-{m.id}@example.com> avery@example.com"
    assert await sending.deliver(session, m.id, fresh=prepared.fresh)
    await session.commit()
    await session.refresh(c)
    sent = await session.get(Message, m.id, populate_existing=True)
    assert sent is not None
    assert sent.status == "sent"
    assert sent.external_id
    assert sent.external_id.startswith("fake-")
    assert sent.thread_id is not None
    assert c.stage == "contacted"
    [email] = FakeGmail.sent
    assert email.to == "Maya Okafor <maya@lumenpay.example>"
    assert "unsubscribe here" in email.text
    person = await outreach.person_of(session, c)
    assert person.last_contacted_at is not None


async def test_a_sent_email_is_no_longer_the_persons_next_step(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    c.next_step = NextStep(kind="send", label="Intro to Maya", message_id=str(m.id))
    prepared = await sending.prepare(session, m.id)
    await session.commit()
    assert await sending.deliver(session, m.id, fresh=prepared.fresh)
    await session.commit()
    await session.refresh(c)
    assert c.next_step == NextStep(kind="none")


async def test_a_send_that_died_finds_its_email_in_sent(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c, status="approved")
    prepared = await sending.prepare(session, m.id)
    await session.commit()
    assert await sending.deliver(session, m.id, fresh=prepared.fresh)
    # As if the process stopped after Gmail took it but before the row was marked sent.
    await session.refresh(m)
    gmail_id = m.external_id
    m.status = "sending"
    m.external_id = sending.attempt_id(m.id, "avery@example.com")
    await session.commit()
    assert await sending.deliver(session, m.id)
    await session.commit()
    sent = await session.get(Message, m.id, populate_existing=True)
    assert sent is not None
    assert sent.status == "sent"
    assert sent.external_id == gmail_id
    assert len(FakeGmail.sent) == 1  # never sent twice


async def test_checks_that_wait_and_checks_that_cancel(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(
        session,
        make_user,
        quiet_hours=outreach.quiet_now()[0],
        exclude=Exclude(companies=["Fernpay"]),
    )
    quiet = await outreach.candidate(session, setup)
    waiting = await outreach.message(session, setup, quiet, status="approved")
    out = await sending.send_now(session, waiting.id)
    assert out.outcome == "held"
    assert out.check is not None
    assert out.check.name == "quiet_hours"
    await session.refresh(waiting)
    assert waiting.status == "approved"
    assert waiting.due_at is not None

    excluded = await outreach.candidate(session, setup, name="Nina Volkova", company="Fernpay")
    gone = await outreach.message(session, setup, excluded, status="approved")
    out = await sending.send_now(session, gone.id)
    assert out.outcome == "cancelled"
    assert out.check is not None
    assert out.check.reason == "Fernpay is on your excluded companies."
    failed = await session.scalar(select(Activity).where(Activity.verb == "message.failed"))
    assert failed is not None
    assert failed.data["check"] == "excluded"


async def test_the_closing_note_is_still_held_to_the_exclusions(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """The closing note skips only the closed-search check (`.docs/data-model.md` section 4.3):
    someone whose company the account excludes doesn't get it."""
    setup = await outreach.ready(session, make_user, exclude=Exclude(companies=["Fernpay"]))
    c = await outreach.candidate(
        session, setup, name="Nina Volkova", company="Fernpay", stage="replied"
    )
    setup.search.status = "closed"
    setup.search.closed_reason = "filled"
    setup.search.closed_at = datetime.now(UTC)
    await session.commit()
    note = await outreach.message(session, setup, c, status="approved", key=steps.CLOSING_KEY)

    out = await sending.send_now(session, note.id)

    assert out.outcome == "cancelled"
    assert out.check is not None
    assert out.check.name == "excluded"
    assert FakeGmail.sent == []


async def test_accepting_the_closing_note_leaves_out_excluded_people_and_people_who_never_replied(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, exclude=Exclude(companies=["Fernpay"]))
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="replied")
    nina = await outreach.candidate(
        session, setup, name="Nina Volkova", company="Fernpay", stage="replied"
    )
    for c in (maya, nina):
        await outreach.reply(session, setup, c)
    # Emailed and never wrote back: the sequence stopping is all they hear.
    await outreach.candidate(
        session, setup, name="Dan Ray", company="Brightledger", stage="contacted"
    )
    setup.search.status = "closed"
    setup.search.closed_reason = "filled"
    setup.search.closed_at = datetime.now(UTC)
    note = Decision(
        user_id=setup.user.id,
        search_id=setup.search.id,
        kind="proposal",
        payload={"why": "Two people are still in conversation"},
        workflow_id=f"search:{setup.search.id}",
        key="closing_note",
    )
    session.add(note)
    await session.commit()

    ref = f"proposal:decision:{note.id}"
    # Before Accept, the card names who gets the note and shows what it says.
    [card] = (await client.get("/api/cards", params={"ref": ref})).json()
    assert [n["name"] for n in card["notes"]] == ["Maya Okafor"]
    assert "the Senior Backend Engineer, Payments role has been filled" in card["notes"][0]["body"]
    r = await client.post("/api/act", json={"verb": "accept", "ref": ref})

    assert r.status_code == 200, r.text
    written = (
        await session.scalars(select(Message.candidate_id).where(Message.key == steps.CLOSING_KEY))
    ).all()
    assert written == [maya.id]
    assert nina.id not in written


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
    m = await outreach.drafted(session, setup, c)
    reason = "Add your postal address to the email footer in Settings. Every email needs one."
    key = f"draft:message:{m.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["problem"] == reason
    assert not card["can_approve"]
    r = await client.post("/api/act", json={"verb": "approve", "ref": key})
    assert r.status_code == 409
    assert reason in r.text

    approved = await outreach.message(
        session, setup, await outreach.candidate(session, setup, name="Dan Ray"), status="approved"
    )
    out = await sending.send_now(session, approved.id)
    assert out.outcome == "failed"
    assert out.check is not None
    assert out.check.name == "footer"
    assert out.check.reason == reason
    await session.refresh(approved)
    assert approved.status == "failed"
    assert FakeGmail.sent == []

    r = await client.put(
        "/api/settings",
        json={
            **(await client.get("/api/settings")).json(),
            "footer": {"name": "Avery Chen", "address": "100 King St W, Toronto ON"},
        },
    )
    assert r.status_code == 200, r.text
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["problem"] == ""
    assert card["can_approve"]
    r = await client.post("/api/act", json={"verb": "approve", "ref": key})
    assert r.status_code == 200
    assert r.json()["status"] == "approved"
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
    assert out.outcome == "held"
    assert out.check is not None
    assert out.check.name == "paused"
    user.paused_at = None
    c.paused_at = datetime.now(UTC)
    await session.commit()
    out = await sending.send_now(session, m.id)
    assert out.check is not None
    assert out.check.reason == "You paused Maya."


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
    assert held.outcome == "held"
    assert held.check is not None
    assert held.check.name == "daily_limit"


async def test_the_daily_limit_waits_past_midnight_for_quiet_hours_to_end(
    session: AsyncSession, make_user: MakeUser
) -> None:
    quiet = QuietHours(**{"from": "19:00", "to": "08:00", "tz": "America/Toronto"})
    setup = await outreach.ready(session, make_user, daily_limit=1, quiet_hours=quiet)
    a = await outreach.candidate(session, setup)
    b = await outreach.candidate(session, setup, name="Dan Ray")
    await outreach.message(session, setup, a, status="sent", sent_at=datetime.now(UTC))
    second = await outreach.message(session, setup, b, status="approved")
    held = await sending.prepare(session, second.id)
    assert held.check is not None
    assert held.check.name == "daily_limit"
    toronto = ZoneInfo("America/Toronto")
    tomorrow = datetime.now(toronto).date() + timedelta(days=1)
    assert held.check.retry_at == datetime.combine(tomorrow, time(8), tzinfo=toronto)


async def test_a_follow_up_waits_for_its_day(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC), thread_id="t-1"
    )
    follow_up = await outreach.message(session, setup, c, status="approved", key="step:1")
    out = await sending.send_now(session, follow_up.id)
    assert out.check is not None
    assert out.check.name == "schedule"
    # The card shows this reason as it is, so it says when the follow-up goes.
    assert out.check.retry_at is not None
    goes = when(out.check.retry_at, setup.user.rules.quiet_hours.tz)
    assert out.check.reason == f"This follow-up waits for its day in the sequence and goes {goes}."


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
    address = outreach.email_of(person)
    assert address.status == "invalid"
    assert address.checked_at is not None


def test_message_keys() -> None:
    reply = uuid.uuid4()
    assert steps.step_number("step:3") == 3
    assert steps.step_number("answer:x") is None
    assert steps.answer_reply_id(steps.answer_key(reply)) == reply
    assert steps.answer_reply_id("step:0") is None


async def test_open_decisions_are_withdrawn_when_the_workflow_moves_on(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    m = await outreach.drafted(session, setup, c)
    assert await decisions.withdraw_for(session, user_id=setup.user.id, message_id=m.id) == 1
    d = await session.scalar(select(Decision))
    assert d is not None
    assert d.status == "withdrawn"
    assert d.resolved_at is not None
    with pytest.raises(decisions.DecisionRefused, match="already been answered"):
        await decisions.resolve(session, d, {"approve": True})


async def test_an_unconfirmed_send_counts_against_its_own_day_only(
    session: AsyncSession, make_user: MakeUser
) -> None:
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


async def test_send_now_isnt_offered_while_everything_is_paused(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    await outreach.message(session, setup, c, status="approved")
    ref = f"person:candidate:{c.id}"

    async def offered() -> bool:
        [card] = (await client.get("/api/cards", params={"ref": ref})).json()
        return bool(card["can_send_now"])

    assert await offered()
    assert (await client.post("/api/settings/pause")).status_code == 200
    assert not await offered()
    r = await client.post("/api/act", json={"verb": "send_now", "ref": ref})
    assert r.status_code == 409
    assert r.json()["detail"]["message"] == "Everything is paused. Resume it first."
    assert sent.named("send_now") == []

    assert (await client.post("/api/settings/resume")).status_code == 200
    assert await offered()
    r = await client.post("/api/act", json={"verb": "send_now", "ref": ref})
    assert r.status_code == 200
    assert [s.workflow_id for s in sent.named("send_now")] == [f"candidate:{c.id}"]


async def test_send_now_isnt_offered_while_quiet_hours_or_the_daily_limit_hold_it(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    """Send now doesn't skip the mailbox's limits, and the next step already says when the
    email goes, so the button isn't there and a press from an older card says why."""
    quiet, _ = outreach.quiet_now()
    setup = await outreach.ready(session, make_user, quiet_hours=quiet)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    await outreach.message(session, setup, c, status="approved")
    ref = f"person:candidate:{c.id}"

    async def offered() -> bool:
        [card] = (await client.get("/api/cards", params={"ref": ref})).json()
        return bool(card["can_send_now"])

    assert not await offered()
    r = await client.post("/api/act", json={"verb": "send_now", "ref": ref})
    assert r.status_code == 409
    assert r.json()["detail"]["message"].startswith("It's within your quiet hours, so this goes")

    rules = (await client.get("/api/settings")).json()
    rules["quiet_hours"] = {"from": "00:00", "to": "00:00", "tz": "UTC"}
    rules["daily_limit"] = 1
    assert (await client.put("/api/settings", json=rules)).status_code == 200
    assert await offered()
    await session.refresh(setup.user)
    other = await outreach.candidate(session, setup, name="Dan Ray")
    gone = await outreach.message(session, setup, other, status="approved")
    assert (await sending.send_now(session, gone.id)).outcome == "ready"
    assert not await offered()
    r = await client.post("/api/act", json={"verb": "send_now", "ref": ref})
    assert r.status_code == 409
    assert r.json()["detail"]["message"] == (
        "You've reached today's limit of 1 email, so this goes tomorrow."
    )
    assert sent.named("send_now") == []
