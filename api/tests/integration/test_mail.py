"""The mail job (plan section 8, M5): the fake Gmail's mailbox is read for replies and bounces,
recording is idempotent, a reply stops the follow-ups, and a bounce blocks the address."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any

import pytest
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import mail, worker
from app.cards import notice
from app.log import subject
from app.outreach import header_id
from app.providers import fake_outreach
from app.providers.fake_outreach import FakeGmail
from app.tables import Block, Candidate, Connection, Log, Message
from tests import outreach
from tests.conftest import MakeUser

MAILBOX = "avery@example.com"


@pytest.fixture(autouse=True)
def outbox() -> Iterator[None]:
    FakeGmail.sent.clear()
    yield
    FakeGmail.sent.clear()


def reply_raw(c: Candidate, sent: Message, body: str, **headers: str) -> bytes:
    m = EmailMessage()
    m["From"] = f"{c.name} <{c.email}>"
    m["To"] = MAILBOX
    m["Subject"] = f"Re: {sent.subject}"
    m["Message-ID"] = "<reply-1@mail.example>"
    m["In-Reply-To"] = header_id(sent.id, MAILBOX)
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    m.set_content(body)
    return m.as_bytes()


def bounce_raw(address: str, sent: Message) -> bytes:
    return (
        "From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\r\n"
        f"To: {MAILBOX}\r\n"
        f"X-Failed-Recipients: {address}\r\n"
        "Subject: Delivery Status Notification (Failure)\r\n"
        f"References: {header_id(sent.id, MAILBOX)}\r\n"
        "Content-Type: text/plain\r\n\r\n"
        f"Your message wasn't delivered to {address}.\r\n"
    ).encode()


async def contacted(
    session: AsyncSession, make_user: MakeUser, **kw: Any
) -> tuple[outreach.Setup, Candidate, Message]:
    setup = await outreach.ready(session, make_user, **kw)
    c = await outreach.candidate(session, setup, stage="contacted")
    sent = await outreach.message(
        session,
        setup,
        c,
        status="sent",
        sent_at=datetime.now(UTC) - timedelta(days=1),
        thread_id="thread-maya",
    )
    return setup, c, sent


def conn(setup: outreach.Setup) -> Connection:
    assert setup.connection is not None
    return setup.connection


async def sync(setup: outreach.Setup) -> mail.SyncResult:
    assert setup.connection is not None
    return await mail.sync(setup.connection.id)


async def rows(session: AsyncSession, query: Select[Any]) -> list[Any]:
    return list((await session.scalars(query.execution_options(populate_existing=True))).all())


async def test_a_reply_on_the_thread_is_recorded_and_stops_the_follow_up(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, c, sent = await contacted(session, make_user)
    follow_up = await outreach.message(
        session, setup, c, status="approved", due_at=datetime.now(UTC) + timedelta(days=2)
    )
    first = await sync(setup)  # where the mailbox stands
    assert first.first and first.replies == []

    fake_outreach.deliver(MAILBOX, reply_raw(c, sent, "Is it remote?"), thread_id="thread-maya")
    result = await sync(setup)
    [reply_id] = result.replies

    reply = await session.get(Message, reply_id, populate_existing=True)
    assert reply is not None
    assert (reply.speaker, reply.channel, reply.body) == ("candidate", "email", "Is it remote?")
    assert reply.thread_id == "thread-maya" and reply.external_id
    assert reply.cards == [{"type": "reply", "ref": f"message:{reply.id}"}]
    assert reply.intent is None  # the reply job reads it
    await session.refresh(c)
    assert c.stage == "replied"
    assert await session.get(Message, follow_up.id, populate_existing=True) is None
    [discarded] = await rows(
        session,
        select(Log).where(Log.verb == "draft.discarded", Log.subject == f"message:{follow_up.id}"),
    )
    assert discarded.data["why"] == "Maya replied"
    [received] = await rows(session, select(Log).where(Log.verb == "reply.received"))
    assert received.data["rfc_id"] == "<reply-1@mail.example>"

    # Read again: nothing new is recorded.
    assert (await sync(setup)).replies == []
    count = await session.scalar(
        select(func.count()).select_from(Message).where(Message.speaker == "candidate")
    )
    assert count == 1


async def test_the_first_sync_catches_up_on_replies_to_parleys_threads_only(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, c, sent = await contacted(session, make_user)
    fake_outreach.deliver(MAILBOX, reply_raw(c, sent, "Sounds good."), thread_id="thread-maya")
    fake_outreach.deliver(
        MAILBOX,
        b"From: news@newsletter.example\r\nSubject: News\r\n\r\nHello\r\n",
        thread_id="someone-else",
    )
    result = await sync(setup)
    assert result.first and len(result.replies) == 1


async def test_a_reply_found_by_its_references_when_the_thread_differs(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, c, sent = await contacted(session, make_user)
    await sync(setup)
    fake_outreach.deliver(MAILBOX, reply_raw(c, sent, "Hello again"), thread_id="new-thread")
    assert len((await sync(setup)).replies) == 1


async def test_unrelated_mail_its_own_sent_mail_and_auto_replies_are_left_alone(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, c, sent = await contacted(session, make_user)
    await sync(setup)
    fake_outreach.deliver(MAILBOX, b"From: news@x.example\r\nSubject: Hi\r\n\r\nHi\r\n")
    fake_outreach.deliver(
        MAILBOX, reply_raw(c, sent, "Mine"), thread_id="thread-maya", labels=("SENT",)
    )
    fake_outreach.deliver(
        MAILBOX,
        reply_raw(c, sent, "I'm away until Monday.", Auto_Submitted="auto-replied"),
        thread_id="thread-maya",
    )
    result = await sync(setup)
    assert result.replies == [] and result.seen == 2  # its own sent mail is never fetched
    await session.refresh(c)
    assert c.stage == "contacted"
    [auto] = await rows(session, select(Log).where(Log.verb == "mail.auto_reply"))
    assert auto.subject == f"candidate:{c.id}"


async def test_a_bounce_blocks_the_address_and_declines_the_person(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, c, sent = await contacted(session, make_user)
    follow_up = await outreach.message(
        session, setup, c, status="approved", due_at=datetime.now(UTC) + timedelta(days=2)
    )
    await sync(setup)
    fake_outreach.deliver(MAILBOX, bounce_raw(c.email or "", sent), thread_id="thread-maya")
    result = await sync(setup)
    assert result.bounces == 1 and result.replies == []

    await session.refresh(c)
    assert c.stage == "declined"
    [block] = await rows(session, select(Block))
    assert (block.value, block.reason, block.user_id) == (c.email, "bounce", setup.user.id)
    waiting = await session.get(Message, follow_up.id, populate_existing=True)
    assert waiting is not None and waiting.status == "failed"
    [failed] = await rows(
        session,
        select(Log).where(Log.verb == "send.failed", Log.subject == f"message:{follow_up.id}"),
    )
    assert failed.data["check"] == "block" and "bounced" in failed.data["reason"]
    [raised] = await rows(session, select(Log).where(Log.verb == notice.RAISED))
    assert raised.data["kind"] == "bounce" and "bounced" in raised.data["text"]
    assert "—" not in raised.data["text"]
    [post] = await rows(session, select(Message).where(Message.channel == "chat"))
    assert post.cards == [{"type": "notice", "ref": f"log:{raised.id}"}]

    # The same bounce read again changes nothing.
    fake_outreach.deliver(MAILBOX, bounce_raw(c.email or "", sent), thread_id="thread-maya")
    assert (await sync(setup)).bounces == 0


async def test_a_reply_to_a_closed_search_is_still_recorded(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, c, sent = await contacted(session, make_user)
    setup.search.status = "closed"
    session.add(setup.search)
    await session.commit()
    await sync(setup)
    fake_outreach.deliver(MAILBOX, reply_raw(c, sent, "Late answer"), thread_id="thread-maya")
    assert len((await sync(setup)).replies) == 1


async def test_a_revoked_grant_marks_gmail_failed_and_asks_to_reconnect(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, _, _ = await contacted(session, make_user, gmail_token="fake-refresh-revoked")
    result = await sync(setup)
    assert result.error
    connection = await session.get(Connection, conn(setup).id, populate_existing=True)
    assert connection is not None and connection.status == "failed"
    [raised] = await rows(session, select(Log).where(Log.verb == notice.RAISED))
    assert raised.data["fix"] == "reconnect_gmail"
    # A failed connection isn't read again until it's reconnected.
    assert (await sync(setup)).skipped


async def test_gmail_down_leaves_the_history_where_it_was(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, c, sent = await contacted(session, make_user)
    await sync(setup)
    before = await mail.last_history_id(session, conn(setup))
    fake_outreach.deliver(MAILBOX, reply_raw(c, sent, "Hi"), thread_id="thread-maya")

    async def down(*args: object, **kwargs: object) -> None:
        from app.providers.gmail import GmailError

        raise GmailError("Gmail couldn't be reached (ConnectError)", transient=True)

    original = FakeGmail.fetch
    FakeGmail.fetch = down  # type: ignore[method-assign]
    try:
        result = await sync(setup)
    finally:
        FakeGmail.fetch = original  # type: ignore[method-assign]
    assert result.error and result.replies == []
    assert await mail.last_history_id(session, setup.connection) == before  # type: ignore[arg-type]
    [failed] = await rows(session, select(Log).where(Log.verb == mail.SYNC_FAILED))
    assert failed.data["auth"] is False
    # Back up: the next sync reads the same changes and records the reply.
    assert len((await sync(setup)).replies) == 1


async def test_the_worker_reads_each_mailbox_every_poll(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, c, sent = await contacted(session, make_user)
    assert await worker.run_job(worker.MAIL) == 1
    # Read a moment ago: not due again until the poll interval passes.
    assert await worker.run_job(worker.MAIL) == 0
    later = datetime.now(UTC) + timedelta(minutes=3)
    fake_outreach.deliver(MAILBOX, reply_raw(c, sent, "Yes"), thread_id="thread-maya")
    assert await worker.run_job(worker.MAIL, now=later) == 1
    count = await session.scalar(
        select(func.count()).select_from(Message).where(Message.speaker == "candidate")
    )
    assert count == 1
    polls = await session.scalar(
        select(func.count())
        .select_from(Log)
        .where(Log.verb == mail.SYNCED, Log.subject == subject("connection", conn(setup).id))
    )
    assert polls == 2


async def test_a_second_sync_of_the_same_mailbox_waits_its_turn(
    session: AsyncSession, make_user: MakeUser
) -> None:
    from sqlalchemy import text

    from app.db import get_sessionmaker

    setup, _, _ = await contacted(session, make_user)
    async with get_sessionmaker()() as holder, holder.begin():
        await holder.execute(
            text("select pg_advisory_xact_lock(:s, hashtext(:c))"),
            {"s": mail.MAIL_LOCK_SPACE, "c": str(conn(setup).id)},
        )
        assert (await sync(setup)).skipped


async def test_a_message_that_cant_be_recorded_is_set_aside_and_the_next_one_still_lands(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup, c, sent = await contacted(session, make_user)
    await sync(setup)
    before = await mail.last_history_id(session, conn(setup))
    fake_outreach.deliver(MAILBOX, reply_raw(c, sent, "First"), thread_id="thread-maya")
    fake_outreach.deliver(MAILBOX, reply_raw(c, sent, "Second"), thread_id="thread-maya")

    original = mail.record_reply
    calls = 0

    async def broken_once(*args: Any, **kwargs: Any) -> Message | None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ValueError("this email can't be read")
        return await original(*args, **kwargs)

    monkeypatch.setattr(mail, "record_reply", broken_once)
    result = await sync(setup)
    assert result.error is None
    assert len(result.set_aside) == 1 and len(result.replies) == 1
    [reply] = await rows(session, select(Message).where(Message.speaker == "candidate"))
    assert reply.body == "Second"
    [skipped] = await rows(session, select(Log).where(Log.verb == mail.SKIPPED))
    assert skipped.data["gmail_id"] == result.set_aside[0]
    assert skipped.subject == f"connection:{conn(setup).id}"
    assert "can't be read" in skipped.data["error"]
    # The sync finished and moved on, so the poll interval holds.
    assert await mail.last_history_id(session, conn(setup)) != before
    [synced] = await rows(
        session, select(Log).where(Log.verb == mail.SYNCED).order_by(Log.created_at.desc()).limit(1)
    )
    assert synced.data["set_aside"] == result.set_aside

    # The same changes read again (as after a sync that stopped part way): the set-aside
    # message isn't retried, so it isn't recorded later either, and the other is deduped.
    monkeypatch.setattr(mail, "record_reply", original)
    await session.delete(synced)
    await session.commit()
    assert await mail.last_history_id(session, conn(setup)) == before
    again = await sync(setup)
    assert again.seen == 2 and again.set_aside == [] and again.replies == []
    assert len(await rows(session, select(Message).where(Message.speaker == "candidate"))) == 1


async def test_a_reply_from_someone_else_on_the_thread_is_marked(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup, c, sent = await contacted(session, make_user)
    await sync(setup)
    raw = reply_raw(c, sent, "Please remove me from your list.")
    raw = raw.replace(f"{c.name} <{c.email}>".encode(), b"Sam Colleague <sam@lumenpay.example>")
    fake_outreach.deliver(MAILBOX, raw, thread_id="thread-maya")
    [reply_id] = (await sync(setup)).replies
    [received] = await rows(
        session,
        select(Log).where(Log.verb == "reply.received", Log.subject == f"message:{reply_id}"),
    )
    assert received.data["from"] == "sam@lumenpay.example"
    assert received.data["from_candidate"] is False


async def test_the_mailbox_read_longest_ago_goes_first(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """More connections due than a tick takes: the oldest connections don't take every turn."""
    old = await outreach.ready(session, make_user, email="old@example.com")
    middle = await outreach.ready(session, make_user, email="middle@example.com")
    new = await outreach.ready(session, make_user, email="new@example.com")
    now = datetime.now(UTC)
    for setup, ago in ((old, 1), (middle, 10)):
        session.add(
            Log(
                user_id=setup.user.id,
                actor="worker",
                verb=mail.SYNCED,
                subject=subject("connection", conn(setup).id),
                data={"history_id": "1"},
                created_at=now - timedelta(minutes=ago + 5),
            )
        )
    await session.commit()
    due = (await session.scalars(mail.due_query(now))).all()
    assert [c.id for c in due] == [conn(new).id, conn(middle).id, conn(old).id]


def postmaster_raw(body: str, **headers: str) -> bytes:
    m = EmailMessage()
    m["From"] = "Postmaster <postmaster@anything.example>"
    m["To"] = MAILBOX
    m["Subject"] = "A note about your mail"
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    m.set_content(body)
    return m.as_bytes()


async def test_a_postmaster_note_tied_to_nothing_parley_sent_changes_nothing(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """Anyone can write from an address called postmaster. A note on a thread Parley never
    wrote on, naming no email Parley sent, doesn't decline or block anyone, even when its text
    names a candidate's address."""
    setup, c, _sent = await contacted(session, make_user)
    await sync(setup)
    fake_outreach.deliver(
        MAILBOX,
        postmaster_raw(f"Please update your records for {c.email}, it moved last week."),
        thread_id="thread-unrelated",
    )
    fake_outreach.deliver(
        MAILBOX,
        postmaster_raw("Delivery failed.", X_Failed_Recipients=c.email or ""),
        thread_id="thread-unrelated-2",
    )
    result = await sync(setup)
    assert result.bounces == 0 and result.replies == []
    await session.refresh(c)
    assert c.stage == "contacted"
    assert await rows(session, select(Block)) == []
    assert await rows(session, select(Log).where(Log.verb == "email.bounced")) == []


async def test_a_bounce_only_reaches_addresses_parley_wrote_to(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """A real bounce on Parley's thread that also lists an address Parley never emailed (a
    candidate who was only approved) leaves that person alone."""
    setup, c, sent = await contacted(session, make_user)
    other = await outreach.candidate(
        session, setup, name="Daniel Reyes", email="daniel@brightledger.example"
    )
    await sync(setup)
    raw = (
        "From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\r\n"
        f"To: {MAILBOX}\r\n"
        f"X-Failed-Recipients: {c.email}, {other.email}\r\n"
        "Subject: Delivery Status Notification (Failure)\r\n"
        "Content-Type: text/plain\r\n\r\n"
        "Your message wasn't delivered.\r\n"
    ).encode()
    fake_outreach.deliver(MAILBOX, raw, thread_id=sent.thread_id)
    assert (await sync(setup)).bounces == 1
    await session.refresh(c)
    await session.refresh(other)
    assert (c.stage, other.stage) == ("declined", "approved")
    assert [b.value for b in await rows(session, select(Block))] == [c.email]


def test_a_postmaster_note_with_no_parley_reference_has_no_recipients() -> None:
    from app.providers.gmail import Fetched

    raw = postmaster_raw("Your colleague ada@candidate.example asked us to write.")
    item = mail.read(Fetched("g1", "t-unrelated", ("INBOX",), raw, None), MAILBOX)
    assert isinstance(item, mail.Bounce)
    assert item.recipients == () and item.refs == ()
