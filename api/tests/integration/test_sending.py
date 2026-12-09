"""The edges of sending one message (`app.sending`) that the outreach tests leave out: each way
Gmail can refuse, a grant Parley can no longer read, a send an earlier attempt left `sending`,
the production rule that nothing goes out unverified, and a reply's thread that belongs to
another recruiter.

This is the code that puts email in front of real people, so every branch that decides whether
a message goes, waits or stops has a test here (`.docs/testing-plan.md` section 3.3). Gmail is
the in-process fake: its refresh token steers it (`fake-refresh-dailylimit` answers like a
mailbox over its daily limit, and so on).
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import checks, outreach, sending
from app.providers import gmail
from app.providers.fake_outreach import FakeGmail
from app.settings import get_settings
from app.tables import Activity, Connection, Message, Person
from tests import outreach as rows
from tests.conftest import MakeUser


@pytest.fixture
def now() -> datetime:
    """The moment a test sends at, fixed so its assertions on `due_at` can be exact."""
    return datetime.now(UTC)


@pytest.fixture(autouse=True)
def outbox() -> None:
    FakeGmail.sent.clear()


async def approved(
    session: AsyncSession, make_user: MakeUser, *, token: str = "fake-refresh-ok", **kw: object
) -> tuple[rows.Setup, Message]:
    setup = await rows.ready(session, make_user, gmail_token=token)
    c = await rows.candidate(session, setup, **kw)  # type: ignore[arg-type]
    m = await rows.message(session, setup, c, status="approved")
    return setup, m


async def failures(session: AsyncSession) -> list[dict[str, object]]:
    found = await session.scalars(select(Activity).where(Activity.verb == "message.failed"))
    return [a.data for a in found]


# --- Gmail refusing -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("token", "wait"),
    [
        ("fake-refresh-dailylimit", sending.LIMIT_WAIT),
        ("fake-refresh-ratelimit", None),
        ("fake-refresh-unreachable", None),
    ],
)
async def test_a_refusal_worth_retrying_waits_and_sends_nothing(
    session: AsyncSession, make_user: MakeUser, now: datetime, token: str, wait: timedelta | None
) -> None:
    _, m = await approved(session, make_user, token=token)
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "held"
    await session.refresh(m)
    assert m.status == "approved"
    assert m.due_at == now + (wait or sending.retry_after())
    assert FakeGmail.sent == []
    assert await failures(session) == []


async def test_a_revoked_grant_marks_gmail_failed_and_waits(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup, m = await approved(session, make_user, token="fake-refresh-revoked-on-send")
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "held"
    await session.refresh(m)
    assert m.status == "approved" and m.due_at == now + checks.GMAIL_RETRY
    assert setup.connection is not None
    await session.refresh(setup.connection)
    assert setup.connection.status == "failed"
    assert setup.connection.failure is not None and "Reconnect Gmail" in setup.connection.failure
    logged = await session.scalar(select(Activity).where(Activity.verb == "connection.failed"))
    assert logged is not None and logged.data["provider"] == "gmail"


async def test_an_unanswered_send_stays_sending_so_the_retry_looks_in_sent_first(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    _, m = await approved(session, make_user, token="fake-refresh-timeout")
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "held"
    await session.refresh(m)
    assert m.status == "sending"
    assert m.external_id == outreach.header_id(m.id, "avery@example.com")


async def test_a_message_gmail_rejects_fails_with_the_reason(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    _, m = await approved(session, make_user, email="rejected@lumenpay.example")
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "failed"
    await session.refresh(m)
    assert m.status == "failed"
    [failed] = await failures(session)
    assert failed["check"] == "gmail" and "invalidArgument" in str(failed["reason"])


async def test_a_message_that_cant_be_rendered_fails_before_gmail(
    session: AsyncSession, make_user: MakeUser, now: datetime, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, m = await approved(session, make_user)

    def broken(**_: object) -> None:
        raise ValueError("bad header")

    monkeypatch.setattr(outreach, "render", broken)
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "failed"
    [failed] = await failures(session)
    assert failed["check"] == "content" and failed["reason"] == sending.UNRENDERABLE
    assert FakeGmail.sent == []


# --- what `prepare` refuses -----------------------------------------------------------------


async def test_prepare_leaves_alone_what_isnt_an_approved_outbound_message(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await rows.ready(session, make_user)
    c = await rows.candidate(session, setup)
    draft = await rows.message(session, setup, c, status="draft")
    inbound = await rows.reply(session, setup, c)
    assert (await sending.prepare(session, uuid.uuid4())).outcome == "gone"
    assert (await sending.prepare(session, inbound.id)).outcome == "gone"
    assert (await sending.prepare(session, draft.id)).outcome == "gone"
    await session.refresh(draft)
    assert draft.status == "draft"


async def test_parley_never_sends_a_linkedin_note(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup = await rows.ready(session, make_user)
    c = await rows.candidate(session, setup)
    note = await rows.message(session, setup, c, channel="linkedin", status="approved")
    out = await sending.prepare(session, note.id, now=now)
    assert out.outcome == "held" and out.check is not None
    assert out.check.reason == "LinkedIn messages are sent by you."
    await session.refresh(note)
    assert note.status == "approved"


async def test_production_without_a_verifier_holds_every_email(
    session: AsyncSession, make_user: MakeUser, now: datetime, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, m = await approved(session, make_user)
    production = get_settings().model_copy(update={"environment": "production"})
    monkeypatch.setattr(sending, "get_settings", lambda: production)
    monkeypatch.setattr(sending, "email_verifier", lambda: None)
    out = await sending.prepare(session, m.id, now=now)
    assert out.outcome == "held" and out.check is not None and out.check.name == "address"
    assert m.status == "approved" and m.due_at == now + sending.VERIFY_RETRY


async def test_an_address_the_verifier_cant_check_waits(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    _, m = await approved(session, make_user, email="sam@unverifiable.example", verified=None)
    out = await sending.prepare(session, m.id, now=now)
    assert out.outcome == "held" and out.check is not None
    assert out.check.reason.startswith("Parley couldn't check the address")
    assert m.status == "approved" and m.due_at == now + sending.VERIFY_RETRY


# --- what `deliver` does with what it finds -------------------------------------------------


async def test_deliver_only_acts_on_a_message_being_sent(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup = await rows.ready(session, make_user)
    c = await rows.candidate(session, setup)
    sent = await rows.message(session, setup, c, status="sent", sent_at=now, thread_id="t-1")
    queued = await rows.message(session, setup, c, status="approved", key="step:1")
    assert not await sending.deliver(session, uuid.uuid4())
    assert await sending.deliver(session, sent.id)
    assert not await sending.deliver(session, queued.id)
    assert FakeGmail.sent == []


async def test_a_fresh_send_without_gmail_goes_back_to_approved(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup, m = await approved(session, make_user)
    assert (await sending.prepare(session, m.id, now=now)).fresh
    await session.commit()
    assert setup.connection is not None
    await session.delete(setup.connection)
    await session.commit()
    assert not await sending.deliver(session, m.id, now=now, fresh=True)
    assert m.status == "approved" and m.due_at == now + checks.GMAIL_RETRY
    assert await failures(session) == []


async def test_a_retry_that_cant_look_in_sent_any_more_fails_and_says_so(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    # An earlier attempt may have reached Gmail, and with Gmail disconnected Parley can't find
    # out, so it neither sends again nor pretends it went.
    setup, m = await approved(session, make_user)
    await sending.prepare(session, m.id, now=now)
    await session.commit()
    assert setup.connection is not None
    await session.delete(setup.connection)
    await session.commit()
    assert not await sending.deliver(session, m.id, now=now)
    assert m.status == "failed"
    [failed] = await failures(session)
    assert failed["check"] == "unconfirmed" and failed["reason"] == sending.UNCONFIRMABLE


async def test_a_grant_that_cant_be_unsealed_marks_gmail_failed(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup, m = await approved(session, make_user)
    await sending.prepare(session, m.id, now=now)
    await session.commit()
    assert setup.connection is not None
    connection = await session.get(Connection, setup.connection.id)
    assert connection is not None
    connection.secret = b"not a sealed grant"
    await session.commit()
    assert not await sending.deliver(session, m.id, now=now, fresh=True)
    assert m.status == "approved" and m.due_at == now + checks.GMAIL_RETRY
    assert connection.status == "failed"
    assert connection.failure == "The stored grant can't be read."
    # A second failure doesn't log the connection twice.
    await sending.mark_connection_failed(session, connection, "again", now=now)
    logged = (
        await session.scalars(select(Activity).where(Activity.verb == "connection.failed"))
    ).all()
    assert len(logged) == 1


async def test_a_retry_that_cant_reach_sent_stays_sending(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup, m = await approved(session, make_user)
    await sending.prepare(session, m.id, now=now)
    await session.commit()
    assert setup.connection is not None
    setup.connection.secret = gmail.secret_for(
        gmail.Grant(
            refresh_token="fake-refresh-unreachable",
            scopes=gmail.SCOPES,
            email="avery@example.com",
        )
    )
    await session.commit()
    assert not await sending.deliver(session, m.id, now=now)
    assert m.status == "sending"
    assert FakeGmail.sent == []


async def test_a_stopped_retry_gmail_never_took_is_held_or_cancelled(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup = await rows.ready(session, make_user)
    held_for = await rows.candidate(session, setup)
    held = await rows.message(session, setup, held_for, status="approved")
    opted = await rows.candidate(session, setup, name="Dan Ray")
    cancelled = await rows.message(session, setup, opted, status="approved")
    for m in (held, cancelled):
        await sending.prepare(session, m.id, now=now)
    await session.commit()

    # While both were `sending`, the recruiter paused Maya and Dan asked not to be contacted.
    held_for.paused_at = now
    dan = await session.get(Person, opted.person_id)
    assert dan is not None
    dan.do_not_contact, dan.do_not_contact_at = "by_you", now
    await session.commit()

    retry = await sending.prepare(session, held.id, now=now)
    assert retry.outcome == "ready" and retry.stop is not None and retry.stop.defers
    assert not await sending.deliver(session, held.id, now=now, stop=retry.stop)
    assert held.status == "approved" and held.due_at == now + checks.PAUSE_RETRY

    retry = await sending.prepare(session, cancelled.id, now=now)
    assert retry.stop is not None and retry.stop.name == "do_not_contact"
    assert not await sending.deliver(session, cancelled.id, now=now, stop=retry.stop)
    assert cancelled.status == "cancelled"
    assert FakeGmail.sent == []


async def test_an_answer_never_threads_under_another_recruiters_reply(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    mine = await rows.ready(session, make_user, email="avery@example.com")
    theirs = await rows.ready(session, make_user, email="blake@example.com")
    their_candidate = await rows.candidate(session, theirs, stage="contacted")
    their_reply = await rows.reply(session, theirs, their_candidate)
    their_reply.thread_id = "blakes-thread"

    c = await rows.candidate(session, mine, stage="contacted")
    m = await rows.message(
        session, mine, c, status="approved", key=outreach.answer_key(their_reply.id)
    )
    await session.commit()
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "ready"
    await session.refresh(m)
    assert m.status == "sent" and m.thread_id != "blakes-thread"
    [email] = FakeGmail.sent
    assert email.thread_id != "blakes-thread"


async def test_an_answer_threads_under_the_recruiters_own_reply(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup = await rows.ready(session, make_user)
    c = await rows.candidate(session, setup, stage="contacted")
    reply = await rows.reply(session, setup, c)
    reply.thread_id = "their-thread"
    m = await rows.message(session, setup, c, status="approved", key=outreach.answer_key(reply.id))
    await session.commit()
    assert (await sending.send_now(session, m.id, now=now)).outcome == "ready"
    [email] = FakeGmail.sent
    assert email.thread_id == "their-thread"


async def test_marking_a_linkedin_note_sent_moves_an_approved_candidate_on(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup = await rows.ready(session, make_user)
    c = await rows.candidate(session, setup)
    note = await rows.message(session, setup, c, channel="linkedin", status="approved")
    ctx = await sending.context(session, note)
    assert ctx is not None
    await sending.mark_sent(session, ctx, now=now)
    await session.commit()
    assert note.status == "sent" and note.sent_at == now
    assert c.stage == "contacted"


# --- local testing ------------------------------------------------------------------------------


async def test_send_redirect_delivers_to_the_tester_and_says_who_it_was_for(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "send_redirect", "tester@example.com")
    _, m = await approved(session, make_user)
    person = await session.scalar(select(Person))
    assert person is not None and person.email
    assert (await sending.send_now(session, m.id)).outcome == "ready"
    [sent] = FakeGmail.sent
    assert str(sent.message["To"]).endswith("<tester@example.com>")
    payload = sent.message.get_payload(decode=True)
    assert isinstance(payload, bytes)
    body = payload.decode()
    assert body.startswith("[Local test: Parley would have sent this to ")
    assert person.email in body.splitlines()[0]
    # What Parley records is unchanged: the message is still the person's.
    stored = await session.get(Message, m.id)
    assert stored is not None and stored.status == "sent" and "Local test" not in stored.body
