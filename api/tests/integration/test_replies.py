"""Replies: recording one stops the follow-ups, reading one acts on it, the reply card, and the
mailbox recording replies and bounces from Gmail."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from email import message_from_bytes

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, mail, people, replies, sending, signals
from app.db import get_sessionmaker
from app.providers import fake_outreach, gmail
from app.providers.fake_outreach import FakeGmail
from app.refusals import ActionRefused
from app.replies import Reading, Thread
from app.routes.connections import connect_gmail
from app.routes.dev import inbox_mail
from app.sending import send_now
from app.signals import RecordingClient
from app.tables import Activity, Candidate, Decision, Message, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import queued_for_rows, sign_in

Cancel = Callable[[AsyncSession, Candidate], Awaitable[None]]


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
    assert handoff is not None
    assert handoff.payload == {"why": "Free next week.", "rule": ""}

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
    assert {"why": "Owen asks about pay", "rule": "asks about pay"} in whys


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
    assert answer.key == f"answer:{t.reply.id}"
    assert answer.subject is not None
    assert answer.subject.startswith("Re: ")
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


async def test_a_question_isnt_answered_alone_under_rules_changed_while_it_was_read(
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
    await session.commit()
    async with get_sessionmaker()() as other:
        changed = await other.get(User, user.id)
        assert changed is not None
        changed.rules = changed.rules.model_copy(update={"autonomy": "everything"})
        await other.commit()

    reading = Reading("question", "On-call?", None, confident=True)
    assert await replies.apply_reading(session, user, t, reading, answer=answer) == "asked"
    assert answer.status == "draft"


async def test_a_linkedin_answer_always_waits_for_the_recruiter(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """Parley doesn't send on LinkedIn, so even a confident answer the rules let go alone is
    asked about, as a draft the recruiter copies and marks sent."""
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    user = await session.get(User, setup.user.id)
    assert user is not None
    c = await outreach.candidate(session, setup, stage="replied")
    r = await outreach.reply(session, setup, c, body="Not right now.", channel="linkedin")
    t = await replies.owned_reply(session, setup.user, r.id)
    assert t is not None
    answer = await replies.save_answer(
        session, t, subject_line=None, body="Thanks, Maya. May I check back?", author="parley"
    )
    assert answer.channel == "linkedin"
    reading = Reading("not_now", "Not now.", None, confident=True)
    assert await replies.apply_reading(session, user, t, reading, answer=answer) == "asked"
    assert answer.status == "draft"
    asked = await session.scalar(select(Decision).where(Decision.kind == "reply"))
    assert asked is not None
    assert asked.message_id == answer.id


async def test_only_the_newest_reply_is_answered(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    """The person writes again while the answer to their first reply waits out its grace
    period: that answer doesn't go, and the trail says Parley cancelled it."""
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    sign_in(client, setup.user)
    user = await session.get(User, setup.user.id)
    assert user is not None
    c = await outreach.candidate(session, setup, stage="replied")
    t = await thread(session, setup, c)
    first = await replies.save_answer(
        session, t, subject_line=None, body="Thanks, may I check back?", author="parley"
    )
    sure = Reading("not_now", "Not now.", None, confident=True)
    assert await replies.apply_reading(session, user, t, sure, answer=first) == "answered"
    assert first.status == "approved"

    person = await outreach.person_of(session, c)
    await replies.record_reply(
        session, candidate=c, person=person, channel="email", body="Also, is it remote?"
    )
    await session.commit()
    status = await session.scalar(select(Message.status).where(Message.id == first.id))
    assert status == "cancelled"
    cancelled = await session.scalar(select(Activity).where(Activity.verb == "message.cancelled"))
    assert cancelled is not None
    assert (cancelled.actor, cancelled.data["message_id"]) == ("parley", str(first.id))
    [card] = (await client.get("/api/cards", params={"ref": f"reply:message:{t.reply.id}"})).json()
    assert card["state"] == "closed"

    # Two replies Parley hadn't read yet: a question in the earlier one is only noted.
    other = await outreach.candidate(session, setup, name="Dan Ray", stage="replied")
    dan = await outreach.person_of(session, other)
    early = await replies.record_reply(
        session, candidate=other, person=dan, channel="email", body="What's on-call like?"
    )
    late = await replies.record_reply(
        session, candidate=other, person=dan, channel="email", body="And is it remote?"
    )
    question = Reading("question", "A question.", None, confident=True)
    for row, outcome in ((early, "noted"), (late, "answered")):
        found = await replies.owned_reply(session, setup.user, row.id)
        assert found is not None
        draft = await replies.save_answer(
            session, found, subject_line=None, body="An answer.", author="parley"
        )
        assert await replies.apply_reading(session, user, found, question, answer=draft) == outcome
        assert draft.status == ("cancelled" if outcome == "noted" else "approved")
    assert await replies.superseded(session, early)
    assert not await replies.superseded(session, late)
    asked = await session.scalar(
        select(Decision).where(Decision.kind == "reply", Decision.status == "open")
    )
    assert asked is None


async def test_an_opt_out_in_an_earlier_reply_still_counts(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    user = await session.get(User, setup.user.id)
    assert user is not None
    c = await outreach.candidate(session, setup, stage="replied")
    t = await thread(session, setup, c)
    person = await outreach.person_of(session, c)
    await replies.record_reply(session, candidate=c, person=person, channel="email", body="Thanks.")
    assert await replies.superseded(session, t.reply)
    stop = Reading("opt_out", "Asks to stop.", None)
    assert await replies.apply_reading(session, user, t, stop) == "opted_out"
    assert person.do_not_contact == "opted_out"


async def test_nobody_excluded_or_on_the_never_contact_list_is_answered(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    user = await session.get(User, setup.user.id)
    assert user is not None
    exclude = user.rules.exclude.model_copy(update={"companies": ["Lumen Pay"]})
    user.rules = user.rules.model_copy(update={"exclude": exclude})
    c = await outreach.candidate(session, setup, stage="replied")
    t = await thread(session, setup, c)
    with pytest.raises(ActionRefused, match="excluded companies"):
        await replies.save_answer(session, t, subject_line=None, body="Hi.", author="parley")

    other = await outreach.candidate(
        session, setup, name="Dan Ray", company="Ledgerly", stage="replied"
    )
    t2 = await thread(session, setup, other)
    t2.person.do_not_contact = "opted_out"
    with pytest.raises(ActionRefused, match="never-contact"):
        await replies.save_answer(session, t2, subject_line=None, body="Hi.", author="you")
    t2.person.do_not_contact = None
    answer = await replies.save_answer(session, t2, subject_line=None, body="Hi.", author="you")
    assert answer.status == "draft"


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
    assert card["state"] == "open"
    assert card["intent"] == "question"
    assert card["summary"] == "Asks about on-call."
    assert card["answer"]["body"] == "One week in six."
    assert card["can_send_answer"]
    assert card["decision_id"] is not None
    needs = (await client.get("/api/needs")).json()
    [group] = [g for g in needs["groups"] if g["key"] == "replies"]
    assert [i["key"] for i in group["items"]] == [key]

    r = await client.post(
        "/api/act", json={"verb": "send_answer", "ref": key, "args": {"body": "One in six."}}
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "answered"
    assert r.json()["answer"]["status"] == "approved"
    assert (await client.get("/api/needs/count")).json()["total"] == 0
    assert (await send_now(session, answer.id)).outcome == "ready"
    await session.refresh(answer)
    assert answer.status == "sent"
    r = await client.post("/api/act", json={"verb": "not_now", "ref": key})
    assert r.status_code == 409


async def test_an_answer_sent_in_quiet_hours_shows_when_they_end(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """Send answer times the answer as an approved intro is timed, so the card, the timeline
    and the person's next step name when quiet hours end."""
    quiet, ends = outreach.quiet_now()
    setup = await outreach.ready(session, make_user, quiet_hours=quiet)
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
    r = await client.post("/api/act", json={"verb": "send_answer", "ref": key})
    assert r.status_code == 200, r.text
    await session.refresh(answer)
    assert answer.due_at == ends
    await session.refresh(c)
    assert c.next_step is not None
    assert (c.next_step.kind, c.next_step.label, c.next_step.at) == ("send", "Answer to Maya", ends)
    assert c.next_step.until_reply is False
    assert r.json()["answer"]["held"] == "quiet_hours"
    assert r.json()["answer"]["held_reason"].startswith(
        "It's within your quiet hours, so this goes"
    )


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
    assert r.status_code == 200
    assert r.json()["state"] == "taken_over"
    await session.refresh(c)
    assert c.stage == "handed_off"

    keen = await outreach.candidate(session, setup, name="Elena Petrova", stage="replied")
    t2 = await thread(session, setup, keen)
    await replies.apply_reading(session, user, t2, Reading("interested", "Keen.", None))
    await session.commit()
    key = f"person:candidate:{keen.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["can_resolve"]
    assert card["handoff_why"] == "Keen."
    r = await client.post("/api/act", json={"verb": "resolve", "ref": key})
    assert r.status_code == 200
    assert r.json()["stage"] == "handed_off"
    assert r.json()["can_resolve"] is False
    # Marked handled, the reply that handed her over offers nothing more to do.
    [reply] = (
        await client.get("/api/cards", params={"ref": f"reply:message:{t2.reply.id}"})
    ).json()
    assert reply["state"] != "open"
    assert (reply["can_take_over"], reply["can_not_now"], reply["can_send_answer"]) == (
        False,
        False,
        False,
    )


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
    assert r.status_code == 200
    assert r.json()["stage"] == "replied"
    row = await session.scalar(select(Message).where(Message.direction == "in"))
    assert row is not None
    assert row.channel == "linkedin"


async def test_the_mailbox_records_a_reply_once_and_a_bounce(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    intro = await outreach.message(session, setup, c, status="approved")
    assert (await send_now(session, intro.id)).outcome == "ready"
    await session.refresh(intro)
    assert setup.connection is not None

    person = await outreach.person_of(session, c)
    raw = inbox_mail(
        "reply", candidate=person, sent=intro, mailbox="avery@example.com", body="Interested!"
    )
    fake_outreach.deliver("avery@example.com", raw, thread_id=intro.thread_id)
    first = await mail.sync(setup.connection.id)
    assert len(first.replies) == 1
    assert first.history_id is not None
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
    bounced = inbox_mail(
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
    assert gone.do_not_contact == "bounced"
    assert other.stage == "bounced"


async def test_an_answer_replies_to_the_persons_email(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """Its In-Reply-To names their reply, so their mail client threads the answer under what
    they wrote rather than under Parley's intro."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    intro = await outreach.message(session, setup, c, status="approved")
    assert (await send_now(session, intro.id)).outcome == "ready"
    await session.refresh(intro)
    assert setup.connection is not None
    person = await outreach.person_of(session, c)
    raw = inbox_mail(
        "reply", candidate=person, sent=intro, mailbox="avery@example.com", body="Is it remote?"
    )
    theirs = str(message_from_bytes(raw)["Message-ID"]).strip()
    fake_outreach.deliver("avery@example.com", raw, thread_id=intro.thread_id)
    [reply_id] = (await mail.sync(setup.connection.id)).replies
    got = await session.get(Message, reply_id)
    assert got is not None
    assert got.rfc_id == theirs

    t = await replies.owned_reply(session, setup.user, got.id)
    assert t is not None
    answer = await replies.save_answer(
        session, t, subject_line=None, body="It's remote.", author="you"
    )
    answer.status = "approved"
    await session.commit()
    assert (await send_now(session, answer.id)).outcome == "ready"
    email = FakeGmail.sent[-1].message
    assert str(email["In-Reply-To"]).strip() == theirs
    assert str(email["References"]).split()[-1] == theirs


async def test_a_reply_postgres_couldnt_store_is_read_again_next_sync(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    intro = await outreach.message(session, setup, c, status="approved")
    assert (await send_now(session, intro.id)).outcome == "ready"
    await session.refresh(intro)
    assert setup.connection is not None
    start = await mail.sync(setup.connection.id)
    assert start.history_id is not None
    person = await outreach.person_of(session, c)
    raw = inbox_mail(
        "reply", candidate=person, sent=intro, mailbox="avery@example.com", body="Remove me."
    )
    fake_outreach.deliver("avery@example.com", raw, thread_id=intro.thread_id)

    # The sync's connection is cut while it waits to write the reply, as when Postgres
    # restarts mid-transaction.
    async with get_sessionmaker()() as holder:
        await holder.execute(select(Candidate.id).where(Candidate.id == c.id).with_for_update())
        syncing = asyncio.create_task(mail.sync(setup.connection.id, since=start.history_id))
        await queued_for_rows(1)
        waiting = await holder.scalar(QUEUED_PID)
        assert await holder.scalar(text("select pg_terminate_backend(:pid)"), {"pid": waiting})
        await holder.rollback()
    failed = await syncing

    # Nothing is set aside and the history id stays put, so the next sync reads it again.
    assert failed.replies == []
    assert failed.set_aside == []
    assert failed.history_id is None
    assert failed.error is not None
    again = await mail.sync(setup.connection.id, since=start.history_id)
    assert len(again.replies) == 1
    assert again.history_id is not None


QUEUED_PID = text(
    "select pid from pg_stat_activity"
    " where datname = current_database() and wait_event_type = 'Lock'"
)


async def test_a_reply_postgres_refuses_to_store_is_set_aside(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    intro = await outreach.message(session, setup, c, status="approved")
    assert (await send_now(session, intro.id)).outcome == "ready"
    await session.refresh(intro)
    assert setup.connection is not None
    start = await mail.sync(setup.connection.id)
    person = await outreach.person_of(session, c)
    # Postgres can't keep a NUL character in text: this email can never be stored, so it
    # mustn't stall the mailbox.
    raw = inbox_mail(
        "reply", candidate=person, sent=intro, mailbox="avery@example.com", body="Hi\x00there"
    )
    fake_outreach.deliver("avery@example.com", raw, thread_id=intro.thread_id)
    result = await mail.sync(setup.connection.id, since=start.history_id)
    assert len(result.set_aside) == 1
    assert result.history_id is not None


async def test_after_reconnecting_as_another_address_the_new_mailbox_is_caught_up(
    session: AsyncSession, make_user: MakeUser, client: AsyncClient
) -> None:
    """A Gmail thread id means something only in its own mailbox. The new mailbox is caught up
    on its own threads, a follow-up to someone written to from the old one starts a new thread,
    and Settings names the old mailbox, whose replies Parley can't read now."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    intro = await outreach.message(session, setup, c, status="approved")
    assert (await send_now(session, intro.id)).outcome == "ready"
    await session.refresh(intro)
    assert setup.connection is not None
    for n in range(5):
        fake_outreach.deliver("avery@example.com", f"Subject: {n}\r\n\r\nhi".encode())
    old = await mail.sync(setup.connection.id)
    assert old.mailbox == "avery@example.com"
    assert old.history_id is not None

    new = "avery.chen@other.example"
    setup.connection.handle = new
    intro.sent_at = datetime.now(UTC) - timedelta(days=10)
    await session.commit()
    follow_up = await outreach.message(session, setup, c, status="approved", key="step:1")
    assert (await send_now(session, follow_up.id)).outcome == "ready"
    assert FakeGmail.sent[-1].thread_id != intro.thread_id
    other = await outreach.candidate(session, setup, name="Dan Ray")
    second = await outreach.message(session, setup, other, status="approved")
    assert (await send_now(session, second.id)).outcome == "ready"
    await session.refresh(second)
    raw = inbox_mail(
        "reply",
        candidate=await outreach.person_of(session, other),
        sent=second,
        mailbox=new,
        body="Not now, thanks.",
    )
    fake_outreach.deliver(new, raw, thread_id=second.thread_id)
    # The old mailbox's history id is ahead of the new one's: read from it, the reply is missed.
    result = await mail.sync(setup.connection.id, since=old.history_id, mailbox=old.mailbox)
    assert result.caught_up
    assert len(result.replies) == 1
    assert result.mailbox == new

    sign_in(client, setup.user)
    [gmail] = (await client.get("/api/connections")).json()
    assert (gmail["handle"], gmail["other_mailboxes"]) == (new, ["avery@example.com"])


async def test_a_reply_that_came_while_gmail_was_disconnected_is_read_after_reconnecting(
    session: AsyncSession, make_user: MakeUser, client: AsyncClient
) -> None:
    """Disconnecting removes the connection, so reconnecting the same mailbox starts reading it
    afresh. The first sync reads every thread Parley wrote on from it, however long ago the
    reply came."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    intro = await outreach.message(session, setup, c, status="approved")
    assert (await send_now(session, intro.id)).outcome == "ready"
    await session.refresh(intro)
    sign_in(client, setup.user)
    assert (await client.delete("/api/connections/gmail")).status_code == 204
    person = await outreach.person_of(session, c)
    raw = inbox_mail(
        "reply", candidate=person, sent=intro, mailbox="avery@example.com", body="Sounds good."
    )
    fake_outreach.deliver(
        "avery@example.com",
        raw,
        thread_id=intro.thread_id,
        at=datetime.now(UTC) - timedelta(days=10),
    )

    user = await session.get(User, setup.user.id)
    assert user is not None
    grant = gmail.Grant(refresh_token="fake-refresh-ok", scopes=gmail.SCOPES, email=user.email)
    again = await connect_gmail(session, user, grant)
    await session.commit()
    result = await mail.sync(again.id)

    assert result.first
    assert len(result.replies) == 1
    row = await session.get(Message, result.replies[0])
    assert row is not None
    assert (row.candidate_id, row.mailbox) == (c.id, "avery@example.com")


async def test_a_reply_to_an_email_gmail_never_confirmed_is_still_recorded(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """Gmail took the intro but its answer was lost, so Parley doesn't know its thread yet. A
    reply naming the intro's Message-ID still reaches the candidate."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    intro = await outreach.message(session, setup, c, status="sending")
    assert setup.connection is not None
    start = await mail.sync(setup.connection.id)
    assert start.history_id is not None

    person = await outreach.person_of(session, c)
    raw = inbox_mail(
        "reply", candidate=person, sent=intro, mailbox="avery@example.com", body="Sounds good."
    )
    fake_outreach.deliver("avery@example.com", raw, thread_id="thread-parley-never-saw")
    result = await mail.sync(setup.connection.id, since=start.history_id)
    assert len(result.replies) == 1
    row = await session.get(Message, result.replies[0])
    assert row is not None
    assert row.candidate_id == c.id


async def test_a_reply_parley_hasnt_read_offers_nothing_until_it_has(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """Until the reading lands, the card says Parley is reading the reply and every button is
    off, so a choice made now can't be overtaken by the reading a moment later."""
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="replied")
    t = await thread(session, setup, c)
    key = f"reply:message:{t.reply.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["state"] == "reading"
    assert not any(card[k] for k in card if k.startswith("can_"))
    for verb, args in (
        ("not_now", {}),
        ("take_over", {}),
        ("edit_answer", {"body": "Mine."}),
        ("send_answer", {"body": "Mine."}),
    ):
        r = await client.post("/api/act", json={"verb": verb, "ref": key, "args": args})
        assert r.status_code == 409, (verb, r.text)
    assert await session.scalar(select(func.count()).select_from(Decision)) == 0
    assert await session.scalar(select(func.count()).where(Message.direction == "out")) == 0


async def test_a_reading_that_lands_after_you_took_over_answers_nothing(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """The recruiter takes over from the person sheet while Parley reads the reply. The reading
    still notes what the reply says, but the answer the Writer drafted is cancelled and nothing
    is approved or handed off."""
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    sign_in(client, setup.user)
    user = await session.get(User, setup.user.id)
    assert user is not None
    c = await outreach.candidate(session, setup, stage="replied")
    t = await thread(session, setup, c)
    answer = await replies.save_answer(
        session, t, subject_line=None, body="Thanks, may I check back?", author="parley"
    )
    await session.commit()
    r = await client.post("/api/act", json={"verb": "take_over", "ref": f"person:candidate:{c.id}"})
    assert r.status_code == 200, r.text

    for intent in ("not_now", "interested"):
        sure = Reading(intent, "Not now.", None, confident=True)
        assert await replies.apply_reading(session, user, t, sure, answer=answer) == "noted"
    await session.commit()
    await session.refresh(answer)
    await session.refresh(c)
    assert answer.status == "cancelled"
    assert c.stage == "handed_off"
    assert t.reply.intent == "interested"
    kinds = (await session.scalars(select(Decision.kind).where(Decision.status == "open"))).all()
    assert kinds == []


async def test_a_reading_that_lands_after_you_closed_the_reply_answers_nothing(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """The reply was closed with Not now before the reading was stored (the reading retried
    after the recruiter answered its question): the confident answer doesn't go."""
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    sign_in(client, setup.user)
    user = await session.get(User, setup.user.id)
    assert user is not None
    c = await outreach.candidate(session, setup, stage="replied")
    t = await thread(session, setup, c)
    await replies.ask_about_reply(session, t, Reading("question", "", None), None)
    await session.commit()
    key = f"reply:message:{t.reply.id}"
    r = await client.post("/api/act", json={"verb": "not_now", "ref": key})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "not_now"

    answer = await replies.save_answer(
        session, t, subject_line=None, body="Thanks, may I check back?", author="parley"
    )
    sure = Reading("not_now", "Not now.", None, confident=True)
    assert await replies.apply_reading(session, user, t, sure, answer=answer) == "noted"
    await session.commit()
    assert answer.status == "cancelled"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["state"] == "not_now"
    approved = await session.scalar(select(func.count()).where(Message.status == "approved"))
    assert approved == 0


async def test_a_reply_to_an_email_gmail_never_confirmed_marks_it_sent(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """The reply proves the intro went: it's recorded as sent on the reply's thread, so the
    retry that looks for it in a lagging Sent folder finds it sent instead of cancelling it."""
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-lost-answer-sent-lags"
    )
    c = await outreach.candidate(session, setup, stage="approved")
    intro = await outreach.message(session, setup, c, status="sending")
    attempted = intro.due_at
    assert setup.connection is not None
    start = await mail.sync(setup.connection.id)

    person = await outreach.person_of(session, c)
    raw = inbox_mail(
        "reply", candidate=person, sent=intro, mailbox="avery@example.com", body="Sounds good."
    )
    fake_outreach.deliver("avery@example.com", raw, thread_id="thread-parley-never-saw")
    result = await mail.sync(setup.connection.id, since=start.history_id)
    assert len(result.replies) == 1
    await session.refresh(intro)
    await session.refresh(c)
    assert (intro.status, intro.thread_id, intro.sent_at) == (
        "sent",
        "thread-parley-never-saw",
        attempted,
    )
    assert c.stage == "replied"
    # The send's retry finds it sent and sends nothing.
    assert await sending.deliver(session, intro.id)
    await session.refresh(intro)
    assert intro.status == "sent"
    assert fake_outreach.FakeGmail.attempts == []


async def test_a_bounce_for_an_email_gmail_never_confirmed_still_counts(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """A bounce naming an email still `sending` marks the address invalid like any other, so
    the follow-up doesn't go to it, and the email counts as sent."""
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await outreach.candidate(session, setup, stage="approved")
    intro = await outreach.message(session, setup, c, status="sending")
    assert setup.connection is not None
    start = await mail.sync(setup.connection.id)

    person = await outreach.person_of(session, c)
    bounced = inbox_mail(
        "bounce", candidate=person, sent=intro, mailbox="avery@example.com", body=""
    )
    fake_outreach.deliver("avery@example.com", bounced, thread_id="thread-of-the-bounce")
    result = await mail.sync(setup.connection.id, since=start.history_id)
    assert result.bounces == 1
    await session.refresh(person)
    await session.refresh(intro)
    await session.refresh(c)
    assert [e.status for e in person.emails] == ["invalid"]
    assert person.do_not_contact == "bounced"
    assert c.stage == "bounced"
    assert intro.status == "sent"
    follow_up = await outreach.message(session, setup, c, status="approved", key="step:1")
    assert (await send_now(session, follow_up.id)).outcome == "cancelled"
    assert fake_outreach.FakeGmail.sent == []


async def test_a_cancel_waiting_on_a_send_doesnt_undo_it(
    make_user: MakeUser, session: AsyncSession
) -> None:
    """Take over cancels what hasn't gone, and so does a newer reply for the answer to an
    earlier one. A send that took the email first keeps it: the cancel waits for the send's
    lock, and then leaves the row alone."""
    setup = await outreach.ready(session, make_user)
    taken = await outreach.candidate(session, setup, stage="contacted")
    follow_up = await outreach.message(session, setup, taken, status="approved", key="step:1")
    wrote = await outreach.candidate(session, setup, name="Dan Ray", stage="replied")
    t = await thread(session, setup, wrote)
    answer = await replies.save_answer(
        session, t, subject_line=None, body="One week in six.", author="parley"
    )
    answer.status = "approved"
    await session.commit()

    async def take_over(other: AsyncSession, c: Candidate) -> None:
        await candidates.drop_unsent(other, c, why="You took over")

    async def write_again(other: AsyncSession, c: Candidate) -> None:
        person = await outreach.person_of(other, c)
        await replies.record_reply(other, candidate=c, person=person, channel="email", body="Also?")

    for held, c, cancel in ((follow_up, taken, take_over), (answer, wrote, write_again)):
        async with get_sessionmaker()() as sender:
            assert (await sending.prepare(sender, held.id)).outcome == "ready"

            async def meanwhile(c: Candidate = c, cancel: Cancel = cancel) -> None:
                async with get_sessionmaker()() as other:
                    fresh = await other.get(Candidate, c.id)
                    assert fresh is not None
                    await cancel(other, fresh)
                    await other.commit()

            task = asyncio.create_task(meanwhile())
            await asyncio.sleep(0.5)
            assert not task.done()
            await sender.commit()
            await task
        status = await session.scalar(select(Message.status).where(Message.id == held.id))
        assert status == "sending"


async def test_activity_gives_a_reply_one_line_and_a_never_contact_entry_no_repeat(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    """An opt-out reads as the reply and the decline that says why. Reading the reply and the
    never-contact entry made in the same change add nothing to those, so they aren't listed.
    An entry that declined nobody (they'd already declined) keeps its line."""
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    user = await session.get(User, setup.user.id)
    assert user is not None
    maya = await outreach.candidate(session, setup, stage="contacted")
    person = await outreach.person_of(session, maya)
    row = await replies.record_reply(
        session, candidate=maya, person=person, channel="email", body="Please stop emailing me."
    )
    await session.commit()
    t = await replies.owned_reply(session, setup.user, row.id)
    assert t is not None
    reading = Reading("opt_out", "Asks to stop.", None)
    assert await replies.apply_reading(session, user, t, reading) == "opted_out"
    await session.commit()

    dan = await outreach.candidate(session, setup, name="Dan Ray", stage="declined")
    await people.stop_contact(
        session, await outreach.person_of(session, dan), "bounced", actor="system", why="Bounced"
    )
    await session.commit()

    entries = (await client.get("/api/activity")).json()["entries"]
    lines = [(e["text"], e["why"]) for e in entries]
    assert [line for line in lines if "Maya" in line[0]] == [
        ("Maya Okafor declined", "Asked not to be contacted"),
        ("Maya Okafor replied", None),
    ]
    assert [line for line in lines if "Dan" in line[0]] == [
        ("Dan Ray has an address that bounced", None)
    ]


def sent_by(raw: bytes, sender: str) -> bytes:
    """The same email, from another address."""
    message = message_from_bytes(raw)
    message.replace_header("From", sender)
    return message.as_bytes()


async def test_someone_elses_reply_in_the_thread_is_handed_to_you(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """A colleague answering, or the person forwarding the thread on, isn't the person's reply:
    Parley doesn't read it as theirs. It stops the follow-ups and hands the conversation to the
    recruiter, saying who wrote."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    intro = await outreach.message(session, setup, c, status="approved")
    assert (await send_now(session, intro.id)).outcome == "ready"
    await session.refresh(intro)
    follow_up = await outreach.message(session, setup, c, status="approved", key="step:1")
    assert setup.connection is not None
    person = await outreach.person_of(session, c)
    raw = inbox_mail(
        "reply", candidate=person, sent=intro, mailbox="avery@example.com", body="Maya left."
    )
    fake_outreach.deliver(
        "avery@example.com", sent_by(raw, "Sam Lee <sam@acme.example>"), thread_id=intro.thread_id
    )

    first = await mail.sync(setup.connection.id)
    again = await mail.sync(setup.connection.id, since=None)

    assert first.replies == again.replies == []
    inbound = select(func.count()).select_from(Message).where(Message.direction == "in")
    assert await session.scalar(inbound) == 0
    [handoff] = (
        await session.scalars(
            select(Decision).where(Decision.candidate_id == c.id, Decision.kind == "handoff")
        )
    ).all()
    assert handoff.status == "open"
    assert handoff.payload["why"] == (
        "Someone else replied in the thread, from sam@acme.example: Maya left."
    )
    await session.refresh(follow_up)
    await session.refresh(c)
    assert follow_up.status == "cancelled"
    assert c.stage == "contacted"


async def test_a_reply_from_another_address_of_theirs_is_theirs(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    intro = await outreach.message(session, setup, c, status="approved")
    assert (await send_now(session, intro.id)).outcome == "ready"
    await session.refresh(intro)
    assert setup.connection is not None
    person = await outreach.person_of(session, c)
    other = outreach.address(setup.user, "maya.personal@gmail.example")
    other.person_id = person.id
    session.add(other)
    await session.commit()
    raw = inbox_mail(
        "reply", candidate=person, sent=intro, mailbox="avery@example.com", body="Tell me more."
    )
    fake_outreach.deliver(
        "avery@example.com",
        sent_by(raw, "Maya <Maya.Personal@gmail.example>"),
        thread_id=intro.thread_id,
    )

    result = await mail.sync(setup.connection.id)

    assert len(result.replies) == 1
    handoffs = select(func.count()).select_from(Decision).where(Decision.kind == "handoff")
    assert await session.scalar(handoffs) == 0
