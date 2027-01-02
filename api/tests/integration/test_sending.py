"""The edges of sending one message (`app.sending`) that the outreach tests leave out: each way
Gmail can refuse, a grant Parley can no longer read, a send an earlier attempt left `sending`,
the production rule that nothing goes out unverified, and a reply's thread that belongs to
another recruiter.

This is the code that puts email in front of real people, so every branch that decides whether
a message goes, waits or stops has a test here (`.docs/testing-plan.md` section 3.3). Gmail is
the in-process fake: its refresh token steers it (`fake-refresh-dailylimit` answers like a
mailbox over Gmail's sending limit, and so on).
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import checks, outreach, sending
from app.activity import RUN_FINISHED, record
from app.agents import credits
from app.cards import draft as draft_card
from app.cards.base import Ref
from app.db import get_sessionmaker
from app.demo import payments_brief
from app.providers import fake_outreach, gmail
from app.providers.fake_outreach import FakeGmail, FakeMillionVerifier
from app.providers.millionverifier import Verification
from app.refusals import ActionRefused
from app.settings import get_settings
from app.tables import (
    Activity,
    Candidate,
    Connection,
    Decision,
    Json,
    Message,
    Person,
    Search,
    User,
)
from tests import outreach as rows
from tests.conftest import MakeUser
from tests.helpers import sign_in


@pytest.fixture
def now() -> datetime:
    """The moment a test sends at, fixed so its assertions on `due_at` can be exact."""
    return datetime.now(UTC)


async def approved(
    session: AsyncSession,
    make_user: MakeUser,
    *,
    token: str = "fake-refresh-ok",
    email: str = "maya@lumenpay.example",
    verified: str | None = "verified",
) -> tuple[rows.Setup, Message]:
    setup = await rows.ready(session, make_user, gmail_token=token)
    c = await rows.candidate(session, setup, email=email, verified=verified)
    m = await rows.message(session, setup, c, status="approved")
    return setup, m


def status(m: Message) -> str:
    """The message's status now, read again after a call that changes it."""
    return m.status


async def failures(session: AsyncSession) -> list[Json]:
    found = await session.scalars(select(Activity).where(Activity.verb == "message.failed"))
    return [a.data for a in found]


@pytest.mark.parametrize(
    ("token", "wait"),
    [
        ("fake-refresh-projectquota", sending.LIMIT_WAIT),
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


async def test_a_mailbox_over_gmails_sending_limit_holds_every_email_until_gmail_says(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup, m = await approved(session, make_user, token="fake-refresh-dailylimit")
    other = await rows.message(
        session,
        setup,
        await rows.candidate(session, setup, name="Lena Park", email="lena@lumenpay.example"),
        status="approved",
    )
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "held"
    await session.refresh(m)
    assert m.status == "approved"
    # Gmail's "Retry after" time, hours away, not the five-minute retry of a rate limit.
    assert m.due_at is not None
    gap = m.due_at - now
    assert fake_outreach.MAIL_LIMIT_FOR <= gap < fake_outreach.MAIL_LIMIT_FOR + timedelta(minutes=1)
    assert await failures(session) == []

    # The card says Gmail's limit holds it, and the next email waits too without asking Gmail.
    tried = len(FakeGmail.attempts)
    ctx = await draft_card.owned(session, setup.user, other.id)
    held = await draft_card.held_by(session, ctx)
    assert held is not None
    assert held.name == "daily_limit"
    assert "Gmail says your mailbox has reached its sending limit" in held.reason
    assert (await sending.send_now(session, other.id, now=now)).outcome == "held"
    assert len(FakeGmail.attempts) == tried
    await session.refresh(other)
    assert other.due_at == m.due_at


async def test_a_gmail_limit_days_away_holds_only_as_long_as_the_card_can_explain_it(
    session: AsyncSession, make_user: MakeUser, now: datetime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gmail's retry time is brought inside `GMAIL_LIMIT_WINDOW`, so for as long as the email
    is held, the card still finds the limit that holds it."""
    monkeypatch.setattr(fake_outreach, "MAIL_LIMIT_FOR", timedelta(days=5))
    setup, m = await approved(session, make_user, token="fake-refresh-dailylimit")
    assert (await sending.send_now(session, m.id, now=now)).outcome == "held"
    await session.refresh(m)
    assert m.due_at == now + sending.LONGEST_LIMIT_HOLD
    [row] = await session.scalars(select(Activity).where(Activity.verb == checks.GMAIL_LIMITED))
    assert row.data["until"] == m.due_at.isoformat()
    assert m.due_at < row.created_at + checks.GMAIL_LIMIT_WINDOW
    just_before = m.due_at - timedelta(minutes=1)
    assert await checks.gmail_limited_until(session, setup.user.id, just_before) == m.due_at


async def test_a_gmail_limit_recorded_days_ago_no_longer_holds_sends(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    """The lookup reads only the last `GMAIL_LIMIT_WINDOW` of activity, so it stays cheap when
    there's no hold. Gmail's limit is a rolling day, so an older row can't still apply."""
    setup, _ = await approved(session, make_user)
    await record(
        session,
        user_id=setup.user.id,
        actor="system",
        verb=checks.GMAIL_LIMITED,
        data={"until": (now + timedelta(hours=3)).isoformat()},
    )
    await session.commit()
    assert await checks.gmail_limited_until(session, setup.user.id, now) is not None

    [row] = await session.scalars(select(Activity).where(Activity.verb == checks.GMAIL_LIMITED))
    row.created_at = now - checks.GMAIL_LIMIT_WINDOW - timedelta(hours=1)
    await session.commit()
    assert await checks.gmail_limited_until(session, setup.user.id, now) is None


async def test_google_refusing_parleys_oauth_client_keeps_the_connection_and_waits(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup, m = await approved(session, make_user, token="fake-refresh-badclient")
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "held"
    await session.refresh(m)
    assert m.status == "approved"
    assert m.due_at == now + checks.GMAIL_RETRY
    assert setup.connection is not None
    await session.refresh(setup.connection)
    # Reconnecting can't fix Parley's own OAuth client, so no recruiter is asked to.
    assert setup.connection.status == "ok"
    assert (
        await session.scalar(select(Activity).where(Activity.verb == "connection.failed")) is None
    )


async def test_a_revoked_grant_marks_gmail_failed_and_waits(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup, m = await approved(session, make_user, token="fake-refresh-revoked-on-send")
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "held"
    await session.refresh(m)
    assert m.status == "approved"
    assert m.due_at == now + checks.GMAIL_RETRY
    assert setup.connection is not None
    await session.refresh(setup.connection)
    assert setup.connection.status == "failed"
    assert setup.connection.failure is not None
    assert "Reconnect Gmail" in setup.connection.failure
    logged = await session.scalar(select(Activity).where(Activity.verb == "connection.failed"))
    assert logged is not None
    assert logged.data["provider"] == "gmail"


async def test_an_unanswered_send_stays_sending_so_the_retry_looks_in_sent_first(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    _, m = await approved(session, make_user, token="fake-refresh-timeout")
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "held"
    await session.refresh(m)
    assert m.status == "sending"
    assert m.external_id == sending.attempt_id(m.id, "avery@example.com")


async def test_a_message_gmail_rejects_fails_with_the_reason(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    _, m = await approved(session, make_user, email="rejected@lumenpay.example")
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "failed"
    await session.refresh(m)
    assert m.status == "failed"
    [failed] = await failures(session)
    assert failed["check"] == "gmail"
    assert "invalidArgument" in str(failed["reason"])


async def test_a_message_that_cant_be_rendered_fails_before_gmail(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    # An internationalised address needs SMTPUTF8, which the email Parley builds doesn't use.
    _, m = await approved(session, make_user, email="mayaé@lümen.example")
    out = await sending.send_now(session, m.id, now=now)
    assert out.outcome == "failed"
    [failed] = await failures(session)
    assert failed["check"] == "content"
    assert failed["reason"] == sending.UNRENDERABLE
    assert FakeGmail.sent == []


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
    assert out.outcome == "held"
    assert out.check is not None
    assert out.check.reason == "LinkedIn messages are sent by you."
    await session.refresh(note)
    assert note.status == "approved"


async def test_production_without_a_verifier_holds_every_email(
    session: AsyncSession, make_user: MakeUser, now: datetime, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, m = await approved(session, make_user)
    settings = get_settings()
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "fake_providers", settings.fake_providers - {"millionverifier"})
    out = await sending.prepare(session, m.id, now=now)
    assert out.outcome == "held"
    assert out.check is not None
    assert out.check.name == "address"
    assert m.status == "approved"
    assert m.due_at == now + sending.VERIFY_RETRY


async def test_an_address_the_verifier_cant_check_waits(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    _, m = await approved(session, make_user, email="sam@unverifiable.example", verified=None)
    out = await sending.prepare(session, m.id, now=now)
    assert out.outcome == "held"
    assert out.check is not None
    assert out.check.reason.startswith("Parley couldn't check the address")
    assert m.status == "approved"
    assert m.due_at == now + sending.VERIFY_RETRY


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
    assert m.status == "approved"
    assert m.due_at == now + checks.GMAIL_RETRY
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
    assert failed["check"] == "unconfirmed"
    assert failed["reason"] == sending.UNCONFIRMABLE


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
    assert m.status == "approved"
    assert m.due_at == now + checks.GMAIL_RETRY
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


async def test_a_stopped_retry_gmail_never_took_is_cancelled_or_left_to_the_recruiter(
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

    # A pause doesn't settle whether Gmail has it: Parley looks again, and never sends it.
    retry = await sending.prepare(session, held.id, now=now)
    assert retry.outcome == "ready"
    assert retry.stop is not None
    assert retry.stop.defers
    assert not await sending.deliver(session, held.id, now=now, stop=retry.stop)
    assert held.status == "sending"
    later = now + sending.LOOK_AGAIN
    assert not await sending.deliver(session, held.id, now=later, stop=retry.stop)
    assert status(held) == "failed"

    retry = await sending.prepare(session, cancelled.id, now=now)
    assert retry.stop is not None
    assert retry.stop.name == "do_not_contact"
    assert not await sending.deliver(session, cancelled.id, now=now, stop=retry.stop)
    assert cancelled.status == "cancelled"
    assert FakeGmail.sent == []


async def test_a_lost_answer_is_looked_for_twice_and_never_sent_again(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    # Gmail never answered and the email isn't in Sent. Its search can lag behind a send, so
    # the first miss isn't trusted; a second one, a few minutes later, asks the recruiter.
    _, m = await approved(session, make_user, token="fake-refresh-timeout")
    assert (await sending.send_now(session, m.id, now=now)).outcome == "held"
    assert m.status == "sending"
    first = now + timedelta(seconds=5)
    assert not await sending.deliver(session, m.id, now=first)
    assert not await sending.deliver(session, m.id, now=first + timedelta(seconds=40))
    assert m.status == "sending"
    assert await failures(session) == []
    assert not await sending.deliver(session, m.id, now=first + sending.LOOK_AGAIN)
    assert status(m) == "failed"
    [failed] = await failures(session)
    assert failed["check"] == "unconfirmed"
    assert failed["reason"] == sending.NOT_FOUND
    assert FakeGmail.sent == []


async def test_a_lost_answer_found_on_the_second_look_is_recorded_once(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    _, m = await approved(session, make_user, token="fake-refresh-lost-answer-sent-lags")
    assert (await sending.send_now(session, m.id, now=now)).outcome == "held"
    assert not await sending.deliver(session, m.id, now=now + timedelta(seconds=5))
    assert m.status == "sending"
    assert await sending.deliver(session, m.id, now=now + timedelta(seconds=15))
    assert status(m) == "sent"
    # Sent when the attempt went, not when Parley found it.
    assert m.sent_at == now
    assert len(FakeGmail.sent) == 1


async def test_a_retry_after_gmail_was_reconnected_as_someone_else_never_sends(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup, m = await approved(session, make_user, token="fake-refresh-timeout")
    assert (await sending.send_now(session, m.id, now=now)).outcome == "held"
    assert setup.connection is not None
    setup.connection.handle = "avery.chen@other.example"
    setup.connection.secret = gmail.secret_for(
        gmail.Grant(
            refresh_token="fake-refresh-ok",
            scopes=gmail.SCOPES,
            email="avery.chen@other.example",
        )
    )
    await session.commit()
    assert not await sending.deliver(session, m.id, now=now + timedelta(seconds=5))
    assert m.status == "failed"
    [failed] = await failures(session)
    assert failed["check"] == "unconfirmed"
    assert failed["reason"] == sending.moved("avery@example.com")
    assert FakeGmail.sent == []


@pytest.mark.parametrize("key", [outreach.CLOSING_KEY, "confirm"])
async def test_a_final_note_isnt_checked_again_or_held_on_credits(
    session: AsyncSession, make_user: MakeUser, now: datetime, key: str
) -> None:
    # A closing note or an opt-out confirmation goes to someone Parley has already written to:
    # it doesn't spend a credit re-checking their address, nor wait for one.
    setup = await rows.ready(session, make_user)
    c = await rows.candidate(session, setup, stage="replied")
    person = await rows.person_of(session, c)
    rows.email_of(person).checked_at = now - timedelta(days=45)
    await record(
        session,
        user_id=setup.user.id,
        actor="parley",
        verb=RUN_FINISHED,
        search_id=setup.search.id,
        data={"credits": 500},
    )
    if key == outreach.CLOSING_KEY:
        setup.search.status = "closed"
        setup.search.closed_at = now
        setup.search.closed_reason = "filled"
    else:
        r = await rows.reply(session, setup, c, body="Please take me off your list.")
        key = outreach.confirm_key(r.id)
        person.do_not_contact, person.do_not_contact_at = "opted_out", now
    note = await rows.message(session, setup, c, status="approved", key=key, body="Thanks.")
    out = await sending.prepare(session, note.id, now=now)
    assert out.outcome == "ready"
    assert await credits.spent(session, setup.search.id) == 500
    assert await session.scalar(select(Decision).where(Decision.kind == "proposal")) is None
    assert rows.email_of(person).checked_at == now - timedelta(days=45)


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
    assert m.status == "sent"
    assert m.thread_id != "blakes-thread"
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
    assert note.status == "sent"
    assert note.sent_at == now
    assert c.stage == "contacted"


async def test_send_redirect_delivers_to_the_tester_and_says_who_it_was_for(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "send_redirect", "tester@example.com")
    _, m = await approved(session, make_user)
    person = await session.scalar(select(Person))
    assert person is not None
    address = rows.email_of(person).email
    assert (await sending.send_now(session, m.id)).outcome == "ready"
    [sent] = FakeGmail.sent
    assert str(sent.message["To"]).endswith("<tester@example.com>")
    payload = sent.message.get_payload(decode=True)
    assert isinstance(payload, bytes)
    body = payload.decode()
    assert body.startswith("[Local test: Parley would have sent this to ")
    assert address in body.splitlines()[0]
    # What Parley records is unchanged: the message is still the person's.
    stored = await session.get(Message, m.id)
    assert stored is not None
    assert stored.status == "sent"
    assert "Local test" not in stored.body


async def test_a_check_just_before_sending_spends_a_credit(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup, m = await approved(session, make_user, verified=None)
    out = await sending.prepare(session, m.id, now=now)
    assert out.outcome == "ready"
    assert await credits.spent(session, setup.search.id) == 1
    # A fresh check isn't done again, so the next send spends nothing.
    c = await session.get(Candidate, m.candidate_id)
    assert c is not None
    m.status = "sent"
    second = await rows.message(session, setup, c, status="approved", key="step:1")
    assert (await sending.prepare(session, second.id, now=now)).outcome == "ready"
    assert await credits.spent(session, setup.search.id) == 1


async def test_a_search_out_of_credits_holds_an_unchecked_address_and_asks_to_raise(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup, m = await approved(session, make_user, verified=None)
    await record(
        session,
        user_id=setup.user.id,
        actor="parley",
        verb=RUN_FINISHED,
        search_id=setup.search.id,
        data={"credits": 500},
    )
    out = await sending.prepare(session, m.id, now=now)
    assert out.outcome == "held"
    assert out.check is not None
    assert out.check.name == "address"
    assert "provider credits" in out.check.reason
    assert m.status == "approved"
    assert m.due_at == now + sending.VERIFY_RETRY
    person = await session.scalar(select(Person))
    assert person is not None
    assert rows.email_of(person).checked_at is None
    asked = await session.scalar(select(Decision).where(Decision.kind == "proposal"))
    assert asked is not None
    assert (asked.key, asked.status) == ("credits:500", "open")
    assert await credits.spent(session, setup.search.id) == 500


async def test_sending_the_opt_out_confirmation_keeps_the_person_due_for_reducing(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    setup = await rows.ready(session, make_user)
    c = await rows.candidate(session, setup, stage="replied")
    reply = await rows.reply(session, setup, c, body="Please take me off your list.")
    person = await rows.person_of(session, c)
    person.do_not_contact = "opted_out"
    person.do_not_contact_at = now
    person.delete_after = now
    note = await rows.message(
        session, setup, c, status="approved", key=outreach.confirm_key(reply.id), body="Done."
    )
    assert (await sending.send_now(session, note.id, now=now)).outcome == "ready"
    await session.refresh(person)
    assert person.last_contacted_at == now
    assert person.delete_after == now


async def test_a_step_taken_out_of_the_sequence_is_cancelled_not_sent(
    session: AsyncSession, make_user: MakeUser, now: datetime
) -> None:
    """The recruiter shortens the sequence while a follow-up waits: Send now, or its day
    coming, cancels it with the reason instead of sending it."""
    setup = await rows.ready(session, make_user, sequence=rows.SEQUENCE[:1])
    c = await rows.candidate(session, setup, stage="contacted")
    await rows.message(session, setup, c, status="sent", key="step:0", sent_at=now)
    follow_up = await rows.message(session, setup, c, status="approved", key="step:1")
    prepared = await sending.prepare(session, follow_up.id, now=now, early=True)
    assert prepared.outcome == "cancelled"
    assert prepared.check is not None
    assert prepared.check.reason == "This step was taken out of the sequence, so it won't be sent."
    assert follow_up.status == "cancelled"
    assert [f["check"] for f in await failures(session)] == ["stage"]
    assert FakeGmail.sent == []

    # With the step still in the sequence the same follow-up goes.
    kept = await rows.ready(session, make_user, email="sam@example.com")
    other = await rows.candidate(session, kept, stage="contacted")
    await rows.message(session, kept, other, status="sent", key="step:0", sent_at=now)
    still = await rows.message(session, kept, other, status="approved", key="step:1")
    assert (await sending.prepare(session, still.id, now=now, early=True)).outcome == "ready"


async def test_discarding_an_intro_while_gmail_sends_it_says_it_has_gone(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Discard holds the person, then the message; the send holds the message across the Gmail
    call, then updates the person. Pressed during that call, Discard waits for the send and
    is refused, and the email is recorded as sent."""
    setup, m = await approved(session, make_user)
    assert (await sending.prepare(session, m.id)).outcome == "ready"
    await session.commit()
    in_gmail, release = asyncio.Event(), asyncio.Event()
    send = FakeGmail.send

    async def slow_send(
        self: FakeGmail, refresh_token: str, raw: bytes, *, thread_id: str | None
    ) -> gmail.Sent:
        in_gmail.set()
        await release.wait()
        return await send(self, refresh_token, raw, thread_id=thread_id)

    monkeypatch.setattr(FakeGmail, "send", slow_send)

    async def deliver() -> bool:
        async with get_sessionmaker()() as s:
            sent = await sending.deliver(s, m.id, fresh=True)
            await s.commit()
            return sent

    async def discard() -> str:
        async with get_sessionmaker()() as s:
            user = await s.get(User, setup.user.id)
            assert user is not None
            try:
                await draft_card.discard(s, user, Ref("message", str(m.id)), {})
            except ActionRefused as e:
                return str(e)
            await s.commit()
            return "discarded"

    delivering = asyncio.create_task(deliver())
    await in_gmail.wait()
    discarding = asyncio.create_task(discard())
    await asyncio.sleep(0.5)
    release.set()
    assert await delivering
    assert await discarding == "This message has already gone, so it can't be discarded."
    assert await session.scalar(select(Message.status).where(Message.id == m.id)) == "sent"


async def test_pausing_while_an_address_is_checked_waits_for_the_check_without_deadlocking(
    session: AsyncSession, make_user: MakeUser, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`prepare` holds the recruiter's row across the verifier call, so Pause waits for it.
    Both take that row before any message's, so they queue rather than deadlock."""
    setup, m = await approved(session, make_user, verified=None)
    sign_in(client, setup.user)
    in_check, release = asyncio.Event(), asyncio.Event()
    verify = FakeMillionVerifier.verify

    async def slow_verify(self: FakeMillionVerifier, email: str) -> Verification:
        in_check.set()
        await release.wait()
        return await verify(self, email)

    monkeypatch.setattr(FakeMillionVerifier, "verify", slow_verify)

    async def prepare() -> str:
        async with get_sessionmaker()() as s:
            out = await sending.prepare(s, m.id)
            await s.commit()
            return out.outcome

    preparing = asyncio.create_task(prepare())
    await in_check.wait()
    pausing = asyncio.create_task(client.post("/api/settings/pause"))
    await asyncio.sleep(0.5)
    assert not pausing.done()
    release.set()
    assert await preparing == "ready"
    assert (await pausing).status_code == 200


async def test_two_searches_sending_one_person_an_intro_at_once_send_only_the_first(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """Two open searches approved the same person at the same moment, and both intros are due.
    The check runs under the recruiter's lock, so the first to move its intro to `sending`
    goes, and the other is cancelled and its person put back to waiting in that search."""
    setup, first = await approved(session, make_user)
    c = await session.get(Candidate, first.candidate_id)
    assert c is not None
    ledger = Search(
        user_id=setup.user.id,
        title="Staff Engineer, Ledger",
        brief=payments_brief(),
        status="running",
    )
    session.add(ledger)
    await session.flush()
    other = Candidate(
        user_id=setup.user.id,
        search_id=ledger.id,
        person_id=c.person_id,
        verdicts=c.verdicts,
        fit=c.fit,
        stage="approved",
    )
    session.add(other)
    await session.commit()
    second = await rows.message(session, setup, other, status="approved")

    async def prepare(message_id: uuid.UUID) -> sending.Prepared:
        async with get_sessionmaker()() as s:
            out = await sending.prepare(s, message_id)
            await s.commit()
            return out

    outcomes = await asyncio.gather(prepare(first.id), prepare(second.id))
    assert sorted(o.outcome for o in outcomes) == ["cancelled", "ready"]
    [stopped] = [o for o in outcomes if o.outcome == "cancelled"]
    assert stopped.check is not None
    assert stopped.check.name == "elsewhere"
    won = first if outcomes[0].outcome == "ready" else second
    lost = second if won is first else first
    states = await session.execute(
        select(Message.id, Message.status, Candidate.stage)
        .join(Candidate, Candidate.id == Message.candidate_id)
        .where(Message.id.in_([won.id, lost.id]))
        .execution_options(populate_existing=True)
    )
    assert {m: (status, stage) for m, status, stage in states.all()} == {
        won.id: ("sending", "approved"),
        lost.id: ("cancelled", "new"),
    }
