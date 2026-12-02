"""Replies: recording one stops the follow-ups, reading one acts on it, the reply card, and the
mailbox recording replies and bounces from Gmail."""

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import mail, replies, signals
from app.providers import fake_outreach
from app.replies import Reading, Thread
from app.sending import send_now
from app.signals import RecordingClient
from app.tables import Candidate, Decision, Message, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def thread(session: AsyncSession, setup: outreach.Setup, c: Candidate) -> Thread:
    r = await outreach.reply(session, setup, c)
    found = await replies.owned_reply(session, setup.user, r.id)
    assert found is not None
    return found


async def test_a_reply_stops_the_follow_ups(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    follow_up = await outreach.message(session, setup, c, status="approved", key="step:1")
    person = await outreach.person_of(session, c)
    row = await replies.record_reply(
        session, candidate=c, person=person, channel="email", body="Tell me more."
    )
    await session.commit()
    await signals.deliver(session)
    await session.refresh(follow_up)
    assert follow_up.status == "cancelled"
    assert (row.direction, row.status, c.stage) == ("in", "received", "replied")
    [signal] = sent.named("reply_received")
    assert signal.args == {"message_id": str(row.id)}


async def test_reading_acts_on_the_intent(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    user = await session.get(User, setup.user.id)
    assert user is not None

    opted = await outreach.candidate(session, setup, stage="replied")
    t = await thread(session, setup, opted)
    assert (
        await replies.apply_reading(session, user, t, Reading("opt_out", "Asks to stop.", None))
        == "opted_out"
    )
    assert (opted.stage, t.person.do_not_contact) == ("declined", "opted_out")

    declined = await outreach.candidate(session, setup, name="Dan Ray", stage="replied")
    t = await thread(session, setup, declined)
    assert await replies.apply_reading(session, user, t, Reading("decline", "", None)) == (
        "declined"
    )

    keen = await outreach.candidate(session, setup, name="Elena Petrova", stage="replied")
    t = await thread(session, setup, keen)
    assert (
        await replies.apply_reading(
            session, user, t, Reading("interested", "Free next week.", None)
        )
        == "handed_off"
    )
    assert keen.stage == "interested"
    handoff = await session.scalar(select(Decision).where(Decision.kind == "handoff"))
    assert handoff is not None and handoff.payload == {"why": "Free next week."}

    pay = await outreach.candidate(session, setup, name="Owen Grant", stage="replied")
    t = await thread(session, setup, pay)
    assert (
        await replies.apply_reading(
            session, user, t, Reading("question", "Asks the range.", "asks about pay")
        )
        == "handed_off"
    )
    await session.commit()
    whys = (await session.scalars(select(Decision.payload).where(Decision.kind == "handoff"))).all()
    assert {"why": "Owen asks about pay"} in whys


async def test_a_question_is_answered_alone_only_when_the_rules_allow(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    user = await session.get(User, setup.user.id)
    assert user is not None
    c = await outreach.candidate(session, setup, stage="replied")
    t = await thread(session, setup, c)
    answer = await replies.save_answer(
        session, t, subject_line=None, body="One week in six.", author="parley"
    )
    assert answer.key == f"answer:{t.reply.id}" and answer.subject.startswith("Re: ")  # type: ignore[union-attr]
    unsure = Reading("question", "On-call?", None, confident=False)
    assert await replies.apply_reading(session, user, t, unsure, answer=answer) == "asked"
    assert answer.status == "draft"

    other = await outreach.candidate(session, setup, name="Dan Ray", stage="replied")
    t2 = await thread(session, setup, other)
    sure = await replies.save_answer(
        session, t2, subject_line=None, body="One week in six.", author="parley"
    )
    reading = Reading("question", "On-call?", None, confident=True)
    assert await replies.apply_reading(session, user, t2, reading, answer=sure) == "answered"
    assert sure.status == "approved"


async def test_the_reply_card(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    user = await session.get(User, setup.user.id)
    assert user is not None
    c = await outreach.candidate(session, setup, stage="replied")
    t = await thread(session, setup, c)
    answer = await replies.save_answer(
        session, t, subject_line=None, body="One week in six.", author="parley"
    )
    await replies.apply_reading(
        session, user, t, Reading("question", "Asks about on-call.", None), answer=answer
    )
    await session.commit()
    key = f"reply:message:{t.reply.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["state"] == "open" and card["intent"] == "question"
    assert card["summary"] == "Asks about on-call." and card["answer"]["body"] == "One week in six."
    assert card["can_send_answer"] and card["decision_id"] is not None
    needs = (await client.get("/api/needs")).json()
    [group] = [g for g in needs["groups"] if g["key"] == "replies"]
    assert [i["key"] for i in group["items"]] == [key]

    r = await client.post(
        "/api/act", json={"verb": "send_answer", "ref": key, "args": {"body": "One in six."}}
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "answered" and r.json()["answer"]["status"] == "approved"
    assert (await client.get("/api/needs/count")).json()["total"] == 0
    assert (await send_now(session, answer.id)).outcome == "ready"
    await session.refresh(answer)
    assert answer.status == "sent"
    r = await client.post("/api/act", json={"verb": "not_now", "ref": key})
    assert r.status_code == 409


async def test_taking_over_and_marking_a_hand_off_handled(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    user = await session.get(User, setup.user.id)
    assert user is not None
    c = await outreach.candidate(session, setup, stage="replied")
    t = await thread(session, setup, c)
    await replies.apply_reading(session, user, t, Reading("question", "", None))
    await session.commit()
    r = await client.post(
        "/api/act", json={"verb": "take_over", "ref": f"reply:message:{t.reply.id}"}
    )
    assert r.status_code == 200 and r.json()["state"] == "taken_over"
    await session.refresh(c)
    assert c.stage == "handed_off"

    keen = await outreach.candidate(session, setup, name="Elena Petrova", stage="replied")
    t2 = await thread(session, setup, keen)
    await replies.apply_reading(session, user, t2, Reading("interested", "Keen.", None))
    await session.commit()
    key = f"person:candidate:{keen.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["can_resolve"] and card["handoff_why"] == "Keen."
    r = await client.post("/api/act", json={"verb": "resolve", "ref": key})
    assert r.status_code == 200 and r.json()["stage"] == "handed_off"
    assert r.json()["can_resolve"] is False


async def test_a_linkedin_reply_is_pasted_in(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="contacted")
    key = f"person:candidate:{c.id}"
    r = await client.post(
        "/api/act", json={"verb": "log_reply", "ref": key, "args": {"body": "Sounds good."}}
    )
    assert r.status_code == 200 and r.json()["stage"] == "replied"
    row = await session.scalar(select(Message).where(Message.direction == "in"))
    assert row is not None and row.channel == "linkedin"


async def test_the_mailbox_records_a_reply_once_and_a_bounce(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    intro = await outreach.message(session, setup, c, status="approved")
    assert (await send_now(session, intro.id)).outcome == "ready"
    await session.refresh(intro)
    assert setup.connection is not None
    from app.routes.dev import _inbox_mail

    person = await outreach.person_of(session, c)
    raw = _inbox_mail(
        "reply", candidate=person, sent=intro, mailbox="avery@example.com", body="Interested!"
    )
    fake_outreach.deliver("avery@example.com", raw, thread_id=intro.thread_id)
    first = await mail.sync(setup.connection.id)
    assert len(first.replies) == 1 and first.history_id is not None
    again = await mail.sync(setup.connection.id, since=None)
    assert again.replies == []
    assert (
        await session.scalar(
            select(func.count()).select_from(Message).where(Message.direction == "in")
        )
        == 1
    )
    assert [s.name for s in sent.sent] == ["reply_received"]

    other = await outreach.candidate(session, setup, name="Dan Ray")
    second = await outreach.message(session, setup, other, status="approved")
    assert (await send_now(session, second.id)).outcome == "ready"
    await session.refresh(second)
    bounced = _inbox_mail(
        "bounce",
        candidate=await outreach.person_of(session, other),
        sent=second,
        mailbox="avery@example.com",
        body="",
    )
    fake_outreach.deliver("avery@example.com", bounced, thread_id=second.thread_id)
    result = await mail.sync(setup.connection.id, since=first.history_id)
    assert result.bounces == 1
    gone = await outreach.person_of(session, other)
    await session.refresh(gone)
    await session.refresh(other)
    assert gone.do_not_contact == "bounced" and other.stage == "declined"
