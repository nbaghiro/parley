"""A reply run (plan sections 2, 7.3 and 8, M5): the reply job reads a recorded reply, acts on
what it says and has the Writer draft the answer. The model is the FakeLLM; nothing is sent."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import mail, worker
from app.agents import answer
from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.agents.runtime import RunContext, ToolFailed, Usage, UserText
from app.agents.tools.planner import RewriteAnswerInput, rewrite_answer
from app.cards import notice
from app.cards.base import Ref
from app.log import subject
from app.outreach import ANSWER, header_id
from app.providers import fake_outreach
from app.providers.fake_outreach import FakeGmail
from app.settings import get_settings
from app.tables import Block, Candidate, Log, Message
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import send, sign_in, text_of

MAILBOX = "avery@example.com"


@pytest.fixture(autouse=True)
def outbox() -> Iterator[None]:
    FakeGmail.sent.clear()
    yield
    FakeGmail.sent.clear()


async def replied(
    session: AsyncSession, make_user: MakeUser, body: str
) -> tuple[outreach.Setup, Candidate, Message]:
    """A contacted candidate whose reply the mail job has just recorded."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    sent = await outreach.message(
        session,
        setup,
        c,
        status="sent",
        sent_at=datetime.now(UTC) - timedelta(days=1),
        thread_id="thread-maya",
    )
    assert setup.connection is not None
    await mail.sync(setup.connection.id)
    m = EmailMessage()
    m["From"] = f"{c.name} <{c.email}>"
    m["To"] = MAILBOX
    m["Subject"] = f"Re: {sent.subject}"
    m["Message-ID"] = "<maya-1@lumenpay.example>"
    m["In-Reply-To"] = header_id(sent.id, MAILBOX)
    m.set_content(body)
    fake_outreach.deliver(MAILBOX, m.as_bytes(), thread_id="thread-maya")
    [reply_id] = (await mail.sync(setup.connection.id)).replies
    reply = await session.get(Message, reply_id)
    assert reply is not None
    return setup, c, reply


async def fresh(session: AsyncSession, row: Candidate | Message) -> None:
    await session.refresh(row)


async def answers(session: AsyncSession, reply: Message) -> list[Message]:
    rows = await session.scalars(
        select(Message)
        .join(Log, Log.subject == func.concat("message:", Message.id))
        .where(Log.verb == ANSWER, Log.data["reply_id"].astext == str(reply.id))
        .execution_options(populate_existing=True)
    )
    return list(rows.all())


async def posts(session: AsyncSession) -> list[Message]:
    rows = await session.scalars(
        select(Message)
        .where(Message.channel == "chat", Message.speaker == "writer")
        .order_by(Message.created_at)
        .execution_options(populate_existing=True)
    )
    return list(rows.all())


async def test_a_question_gets_an_answer_drafted_for_the_recruiter(
    session: AsyncSession, make_user: MakeUser
) -> None:
    _, c, reply = await replied(session, make_user, "Is the team remote, or in Toronto?")
    assert await worker.run_job(worker.REPLY) == 1
    assert await worker.run_job(worker.REPLY) == 0  # asked once

    await fresh(session, reply)
    await fresh(session, c)
    assert reply.intent == "question"
    assert c.stage == "replied"
    [draft] = await answers(session, reply)
    assert (draft.status, draft.speaker, draft.channel) == ("draft", "writer", "email")
    assert draft.subject == "Re: Senior Backend Engineer at Northwind"
    assert draft.body.startswith("Thanks for the question, Maya.") and draft.body.endswith("Avery")
    assert "—" not in draft.body
    [post] = await posts(session)
    assert post.cards[0] == {"type": "reply", "ref": f"message:{reply.id}"}
    assert post.body == "Maya asked a question. Here's an answer to check before it goes."
    [classified] = (await session.scalars(select(Log).where(Log.verb == "reply.classified"))).all()
    assert classified.data["intent"] == "question" and classified.data["handoff"] is None
    # Nothing goes without the recruiter: the answer waits as a draft.
    assert FakeGmail.sent == []
    assert await worker.run_job(worker.SEND) == 0


async def test_a_hand_off_rule_hands_the_person_over_without_an_answer(
    session: AsyncSession, make_user: MakeUser
) -> None:
    _, c, reply = await replied(session, make_user, "Happy to talk. What's the salary range?")
    await worker.run_job(worker.REPLY)
    await fresh(session, c)
    assert c.stage == "handed_off"
    assert await answers(session, reply) == []
    [post] = await posts(session)
    assert post.body == "Maya asks about pay, so this one is yours. I haven't drafted an answer."
    [changed] = (
        await session.scalars(
            select(Log).where(Log.verb == "stage.changed", Log.data["to"].astext == "handed_off")
        )
    ).all()
    assert changed.data["why"] == "Maya asks about pay"


async def test_an_opt_out_blocks_and_declines(session: AsyncSession, make_user: MakeUser) -> None:
    _setup, c, reply = await replied(session, make_user, "Please unsubscribe me from these emails.")
    await worker.run_job(worker.REPLY)
    await fresh(session, c)
    assert c.stage == "declined"
    blocked = (await session.scalars(select(Block.value).where(Block.reason == "opt_out"))).all()
    assert set(blocked) == {c.email, c.linkedin}
    assert await answers(session, reply) == []
    [post] = await posts(session)
    assert "never-contact list" in post.body


async def test_a_decline_declines(session: AsyncSession, make_user: MakeUser) -> None:
    _, c, reply = await replied(session, make_user, "Thanks, but I'm not interested.")
    await worker.run_job(worker.REPLY)
    await fresh(session, c)
    assert c.stage == "declined"
    assert await answers(session, reply) == []


async def test_interest_moves_them_on_and_gets_an_answer(
    session: AsyncSession, make_user: MakeUser
) -> None:
    _, c, reply = await replied(session, make_user, "Sounds good, happy to talk next week.")
    await worker.run_job(worker.REPLY)
    await fresh(session, c)
    assert c.stage == "interested"
    [draft] = await answers(session, reply)
    assert "Tuesday or Wednesday" in draft.body


async def test_a_reply_that_cant_be_read_offers_read_again(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, _c, reply = await replied(session, make_user, "simulate an error please")
    await worker.run_job(worker.REPLY)
    await fresh(session, reply)
    assert reply.intent is None
    [raised] = (await session.scalars(select(Log).where(Log.verb == notice.RAISED))).all()
    assert raised.data["fix"] == "read_again" and raised.data["reply_id"] == str(reply.id)
    [post] = await posts(session)
    assert post.cards == [
        {"type": "reply", "ref": f"message:{reply.id}"},
        {"type": "notice", "ref": f"log:{raised.id}"},
    ]
    assert await worker.run_job(worker.REPLY) == 0

    # Read again: the reply job picks it up once more. (A request starts its own transaction,
    # so the reset is stamped after the request that came before it.)
    await session.commit()
    await notice.read_again(session, setup.user, Ref("log", str(raised.id)), {})
    await session.commit()
    [due] = (await session.scalars(answer.due_query())).all()
    assert due.id == reply.id


async def test_the_model_can_hand_a_conversation_over_itself(
    session: AsyncSession, make_user: MakeUser
) -> None:
    _, c, reply = await replied(session, make_user, "Could we move our call to Friday?")
    await answer.claim(session, reply)
    await session.commit()
    usage = Usage(input_tokens=10, output_tokens=10)
    llm = FakeLLM(
        [
            tool_turn(
                "hand_off",
                {"reply_id": str(reply.id), "reason": "Wants to move the call"},
                usage=usage,
            ),
            text_turn("Maya wants to move the call, so I've handed this to you.", usage=usage),
        ],
        structured={
            "classify": {"intent": "question", "summary": "Asks to move the call.", "handoff": None}
        },
    )
    await answer.answer(reply.id, llm=llm)
    await fresh(session, c)
    assert c.stage == "handed_off"
    assert llm.structured_calls == [("classify", "low")]
    assert "send" not in " ".join(llm.seen_tools[0])
    [post] = await posts(session)
    assert post.body == "Maya wants to move the call, so I've handed this to you."


async def test_a_hand_off_the_model_invents_is_dropped(
    session: AsyncSession, make_user: MakeUser
) -> None:
    _, c, reply = await replied(session, make_user, "What's the team like?")
    llm = FakeLLM(
        structured={
            "classify": {
                "intent": "question",
                "summary": "Asks about the team.",
                "handoff": "asks about the team",
            }
        }
    )
    await answer.answer(reply.id, llm=llm)
    await fresh(session, c)
    assert c.stage == "replied"
    assert len(await answers(session, reply)) == 1


async def test_a_search_out_of_allowance_reads_replies_tomorrow(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, _, reply = await replied(session, make_user, "Is it remote?")
    session.add(
        Log(
            user_id=setup.user.id,
            actor="writer",
            verb="run.step",
            subject=subject("search", setup.search.id),
            data={"tokens": get_settings().search_daily_tokens},
        )
    )
    await session.commit()
    assert await worker.run_job(worker.REPLY) == 1
    # Deferred to tomorrow: it isn't claimed (and refused) again on every tick.
    assert await worker.run_job(worker.REPLY) == 0
    raised = (await session.scalars(select(Log).where(Log.verb == notice.RAISED))).all()
    assert [r.data["kind"] for r in raised] == ["reply_daily_limit"]
    [deferred] = (await session.scalars(select(Log).where(Log.verb == "reply.deferred"))).all()
    retry_at = datetime.fromisoformat(deferred.data["retry_at"])
    assert retry_at > datetime.now(UTC)
    await fresh(session, reply)
    assert reply.intent is None
    # Once the day turns it's due again.
    later = retry_at + timedelta(seconds=1)
    assert [m.id for m in (await session.scalars(answer.due_query(later))).all()] == [reply.id]


async def test_someone_elses_opt_out_on_the_thread_waits_for_the_recruiter(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """A colleague the email was forwarded to asks to be removed: the candidate isn't blocked
    or declined, no answer is drafted, and the reply waits on the recruiter."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    sent = await outreach.message(
        session,
        setup,
        c,
        status="sent",
        sent_at=datetime.now(UTC) - timedelta(days=1),
        thread_id="thread-maya",
    )
    assert setup.connection is not None
    await mail.sync(setup.connection.id)
    m = EmailMessage()
    m["From"] = "Sam Colleague <SAM@lumenpay.example>"
    m["To"] = MAILBOX
    m["Subject"] = f"Re: {sent.subject}"
    m["In-Reply-To"] = header_id(sent.id, MAILBOX)
    m.set_content("Please remove me from this thread, I'm not the right person.")
    fake_outreach.deliver(MAILBOX, m.as_bytes(), thread_id="thread-maya")
    [reply_id] = (await mail.sync(setup.connection.id)).replies
    reply = await session.get(Message, reply_id)
    assert reply is not None

    await worker.run_job(worker.REPLY)
    await fresh(session, reply)
    await fresh(session, c)
    assert reply.intent == "opt_out"  # what it says is kept
    assert c.stage == "replied"  # but nothing is done about it
    assert (await session.scalars(select(Block))).all() == []
    assert await answers(session, reply) == []
    [post] = await posts(session)
    assert "sam@lumenpay.example" in post.body and "haven't acted on it" in post.body
    from app.cards import reply as reply_card

    data = await reply_card.load(session, setup.user, Ref("message", str(reply.id)))
    assert data.other_sender == "sam@lumenpay.example"
    assert data.state == "open" and data.can_take_over and data.can_edit_answer


async def test_a_reply_read_again_after_a_failure_is_read(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, _c, reply = await replied(
        session, make_user, "simulate an error once. Is the role remote?"
    )
    await worker.run_job(worker.REPLY)
    await fresh(session, reply)
    assert reply.intent is None
    [raised] = (await session.scalars(select(Log).where(Log.verb == notice.RAISED))).all()
    await session.commit()
    await notice.read_again(session, setup.user, Ref("log", str(raised.id)), {})
    await session.commit()
    assert await worker.run_job(worker.REPLY) == 1
    await fresh(session, reply)
    assert reply.intent == "question"
    [draft] = await answers(session, reply)
    assert draft.status == "draft"


async def _reply_row(
    session: AsyncSession, setup: outreach.Setup, c: Candidate, at: datetime
) -> Message:
    row = Message(
        user_id=setup.user.id,
        search_id=c.search_id,
        candidate_id=c.id,
        channel="email",
        speaker="candidate",
        subject="Re: Senior Backend Engineer at Northwind",
        body="Is the role remote?",
        created_at=at,
    )
    session.add(row)
    await session.commit()
    return row


async def _requested(session: AsyncSession, reply: Message) -> bool:
    found = await session.scalar(
        select(Log.id).where(
            Log.verb == "reply.requested", Log.subject == subject("message", reply.id)
        )
    )
    return found is not None


async def test_one_recruiters_spent_allowance_doesnt_hold_up_anothers_replies(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """Six replies on a search out of allowance, all older than another recruiter's reply: the
    reply job still reads the other recruiter's on its first tick, and the six wait for
    tomorrow instead of being claimed and refused on every tick."""
    busy = await outreach.ready(session, make_user, email="busy@example.com")
    session.add(
        Log(
            user_id=busy.user.id,
            actor="writer",
            verb="run.step",
            subject=subject("search", busy.search.id),
            data={"tokens": get_settings().search_daily_tokens},
        )
    )
    start = datetime.now(UTC) - timedelta(hours=1)
    held = []
    for i in range(6):
        c = await outreach.candidate(
            session, busy, name=f"Person {i} Held", email=f"p{i}@held.example", stage="replied"
        )
        held.append(await _reply_row(session, busy, c, start + timedelta(minutes=i)))
    other = await outreach.ready(session, make_user, email="other@example.com")
    c = await outreach.candidate(session, other, stage="replied", email="maya@other.example")
    theirs = await _reply_row(session, other, c, start + timedelta(minutes=30))

    await worker.run_job(worker.REPLY)
    assert await _requested(session, theirs)
    await fresh(session, theirs)
    assert theirs.intent == "question"

    await worker.run_job(worker.REPLY)  # the rest of the six are deferred
    assert await worker.run_job(worker.REPLY) == 0
    for row in held:
        assert not await _requested(session, row)
    deferred = (await session.scalars(select(Log).where(Log.verb == "reply.deferred"))).all()
    assert len(deferred) == 6


async def test_a_run_that_crashes_before_reading_still_reaches_needs_you(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import replies

    _, c, reply = await replied(session, make_user, "Is the role remote?")

    async def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(answer, "classify", boom)
    await worker.run_job(worker.REPLY)
    await fresh(session, reply)
    await fresh(session, c)
    assert reply.intent is None
    [failed] = (await session.scalars(select(Log).where(Log.verb == "reply.failed"))).all()
    assert "RuntimeError" in failed.data["error"]
    [raised] = (await session.scalars(select(Log).where(Log.verb == notice.RAISED))).all()
    assert raised.data["fix"] == "read_again"
    assert await replies.waiting(session, reply, c)
    assert await worker.run_job(worker.REPLY) == 0


async def test_a_run_that_crashes_after_reading_keeps_the_reply_waiting(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import replies

    _, c, reply = await replied(session, make_user, "Is the role remote?")

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the Writer fell over")

    monkeypatch.setattr(answer, "run_agent", boom)
    await worker.run_job(worker.REPLY)
    await fresh(session, reply)
    await fresh(session, c)
    assert reply.intent == "question"
    [finished] = (await session.scalars(select(Log).where(Log.verb == "reply.finished"))).all()
    assert finished.data["status"] == "error"
    assert await replies.waiting(session, reply, c)
    assert await worker.run_job(worker.REPLY) == 0


async def test_a_read_that_never_finished_is_due_again_and_waits_on_the_recruiter(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """The worker restarted after claiming the reply, before reading it: nothing came of the
    request, so after `STALE_READ` the reply job asks again and What needs you counts it."""
    from app import replies

    _, c, reply = await replied(session, make_user, "Is the role remote?")
    assert await answer.claim(session, reply) == reply.id
    await session.commit()
    now = datetime.now(UTC)
    assert (await session.scalars(answer.due_query(now))).all() == []
    assert not await replies.waiting(session, reply, c)

    later = now + replies.STALE_READ + timedelta(minutes=1)
    assert [m.id for m in (await session.scalars(answer.due_query(later))).all()] == [reply.id]
    assert await replies.reading_failed(session, reply, now=later)
    # Backdated, as it would be after a quarter of an hour: the reply counts in Needs you.
    [requested] = (await session.scalars(select(Log).where(Log.verb == "reply.requested"))).all()
    requested.created_at = now - replies.STALE_READ - timedelta(minutes=1)
    await session.commit()
    assert await replies.waiting(session, reply, c)
    assert await worker.run_job(worker.REPLY) == 1
    await fresh(session, reply)
    assert reply.intent == "question"


async def test_asking_in_chat_for_a_shorter_answer_has_the_writer_rewrite_it(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, llm: FakeLLM
) -> None:
    """The recruiter asks the Planner to shorten the answer to a reply: the Planner finds the
    open reply, and the Writer rewrites the same draft there and then, through the function the
    reply card's Edit uses. The reply isn't read again and nothing is sent."""
    setup, c, reply = await replied(session, make_user, "Is the team remote, or in Toronto?")
    assert await worker.run_job(worker.REPLY) == 1
    [before] = await answers(session, reply)
    old_body = before.body
    sign_in(client, setup.user)

    _, events = await send(
        client, "Make the answer to Maya shorter", search_id=str(setup.search.id)
    )
    assert "I've rewritten the answer to Maya" in text_of(events)
    shown = [e.data["key"] for e in events if e.event == "card"]
    assert f"reply:message:{reply.id}" in shown

    [after] = await answers(session, reply)
    assert after.id == before.id and after.status == "draft"
    assert after.body != old_body
    assert after.body == "Good question, Maya. I'll find out and get back to you.\n\nAvery"
    assert after.subject == "Re: Senior Backend Engineer at Northwind"
    [edited] = (
        await session.scalars(
            select(Log).where(Log.verb == "draft.edited", Log.subject == f"message:{after.id}")
        )
    ).all()
    assert edited.actor == "writer" and edited.data["reply_id"] == str(reply.id)
    assert edited.data["before"]["body"] == old_body

    # The Writer ran inside the Planner's run, with only the answer tools and the request.
    writer_steps = (
        await session.scalars(
            select(Log).where(Log.verb == "run.step", Log.actor == "writer").order_by(Log.id)
        )
    ).all()
    tools_used = [t["name"] for s in writer_steps for t in s.data["tools"]]
    assert "draft_answer" in tools_used and "show_reply" in tools_used
    assert any(
        "draft_answer" in tools and "hand_off" not in tools and "draft_message" not in tools
        for tools in llm.seen_tools
    )
    triggers = [h[0].text for h in llm.seen_history if h and isinstance(h[0], UserText)]
    [asked] = {t for t in triggers if "<asked>" in t}
    assert '"instructions": "Make the answer to Maya shorter"' in asked
    assert '"current": {"subject": ' in asked and "Thanks for the question, Maya." in asked

    # Not read again, not acted on again, nothing sent.
    assert (await session.scalar(select(func.count()).where(Log.verb == "reply.classified"))) == 1
    assert await session.scalar(select(Log).where(Log.verb == "reply.reset")) is None
    await fresh(session, reply)
    await fresh(session, c)
    assert reply.intent == "question" and c.stage == "replied"
    assert FakeGmail.sent == []
    assert await worker.run_job(worker.SEND) == 0


async def test_a_rewrite_of_an_answer_refuses_what_it_cant_change(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, llm: FakeLLM
) -> None:
    setup, _, reply = await replied(session, make_user, "Is the team remote, or in Toronto?")
    sign_in(client, setup.user)
    search_id = str(setup.search.id)

    # Not read yet: the Planner says so and nothing is drafted.
    _, events = await send(client, "Make the answer to Maya shorter", search_id=search_id)
    assert "Parley is still reading Maya's reply" in text_of(events)
    assert await answers(session, reply) == []

    assert await worker.run_job(worker.REPLY) == 1
    [answer_row] = await answers(session, reply)
    r = await client.post(
        "/api/act", json={"verb": "send_answer", "ref": f"reply:message:{reply.id}", "args": {}}
    )
    assert r.status_code == 200, r.text
    approved_body = answer_row.body

    # Approved: it's no longer open, so there's nothing to rewrite.
    _, events = await send(client, "Make the answer to Maya shorter", search_id=search_id)
    assert "There's no reply in this search waiting for an answer." in text_of(events)
    [still] = await answers(session, reply)
    assert still.body == approved_body and still.status == "approved"

    # Asked straight for that reply, the tool refuses too.
    ctx = RunContext(
        session=session,
        user=setup.user,
        search=setup.search,
        run_id=uuid.uuid4(),
        role="planner",
        llm=llm,
    )
    with pytest.raises(ToolFailed, match="already been approved"):
        await rewrite_answer(ctx, RewriteAnswerInput(reply_id=str(reply.id), instructions="x"))

    # Another recruiter's reply id is no reply in this search.
    other = await outreach.ready(session, make_user, email="sam@example.com")
    ctx.user, ctx.search = other.user, other.search
    with pytest.raises(ToolFailed, match="There's no reply"):
        await rewrite_answer(ctx, RewriteAnswerInput(reply_id=str(reply.id), instructions="x"))
