"""Notes to the recruiter (a hand-off, the digest) go once per key, even when Gmail takes one
and never confirms it."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.activities.common import NotInSentYet, email_recruiter
from app.activity import record
from app.providers.fake_outreach import FakeGmail
from app.providers.gmail import GmailError
from app.sending import LOOK_AGAIN
from app.tables import Activity, User
from tests import outreach
from tests.conftest import MakeUser


def to_recruiter() -> int:
    return sum(1 for s in FakeGmail.sent if "avery@example.com" in s.to)


async def test_a_note_gmail_took_unconfirmed_isnt_sent_again(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token="fake-refresh-lost-answer")
    await session.commit()
    user = await session.get(User, setup.user.id)
    assert user is not None
    note = {"key": "handoff:x", "subject": "Maya is ready to talk", "body": "Reply to her."}
    with pytest.raises(GmailError):
        await email_recruiter(session, user, **note)
    await session.rollback()
    assert await email_recruiter(session, user, **note)
    assert await email_recruiter(session, user, **note)
    assert to_recruiter() == 1
    emailed = await session.scalar(
        select(func.count()).select_from(Activity).where(Activity.verb == "recruiter.emailed")
    )
    assert emailed == 1


async def test_a_failed_lookup_raises_instead_of_sending(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-timeout-lookup-fails"
    )
    await session.commit()
    user = await session.get(User, setup.user.id)
    assert user is not None
    note = {"key": "digest:2026-12-02", "subject": "Parley", "body": "Today."}
    with pytest.raises(GmailError):
        await email_recruiter(session, user, **note)
    await session.rollback()
    with pytest.raises(GmailError):
        await email_recruiter(session, user, **note)
    assert to_recruiter() == 0
    # Only the first try reached Gmail; the retry stopped when it couldn't look in Sent.
    assert FakeGmail.attempts == ["avery@example.com"]


async def test_a_note_gmail_took_isnt_sent_again_when_sent_lags(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """Gmail's search can trail a send, so one miss in Sent isn't trusted: the note is looked
    for again, never sent again."""
    setup = await outreach.ready(
        session, make_user, gmail_token="fake-refresh-lost-answer-sent-lags"
    )
    await session.commit()
    user = await session.get(User, setup.user.id)
    assert user is not None
    note = {"key": "handoff:y", "subject": "Maya is ready to talk", "body": "Reply to her."}
    with pytest.raises(GmailError):
        await email_recruiter(session, user, **note)
    await session.rollback()
    await session.refresh(user)
    with pytest.raises(NotInSentYet):
        await email_recruiter(session, user, **note)
    await session.rollback()
    await session.refresh(user)
    assert await email_recruiter(session, user, **note)
    assert to_recruiter() == 1


async def test_a_note_still_missing_from_sent_later_is_given_up(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token="fake-refresh-lost-answer")
    await session.commit()
    user = await session.get(User, setup.user.id)
    assert user is not None
    await record(
        session,
        user_id=user.id,
        actor="system",
        verb="recruiter.emailing",
        data={"key": "digest:2026-12-03"},
    )
    await session.commit()
    note = {"key": "digest:2026-12-03", "subject": "Parley", "body": "Today."}
    with pytest.raises(NotInSentYet):
        await email_recruiter(session, user, **note)
    await session.rollback()
    await session.refresh(user)
    await session.execute(
        update(Activity)
        .where(Activity.verb == "recruiter.emailing")
        .values(created_at=datetime.now(UTC) - LOOK_AGAIN - timedelta(seconds=1))
    )
    await session.commit()
    assert not await email_recruiter(session, user, **note)
    assert to_recruiter() == 0
