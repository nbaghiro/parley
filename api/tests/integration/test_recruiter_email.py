"""Notes to the recruiter (a hand-off, the digest) go once per key, even when Gmail takes one
and never confirms it."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activities.common import email_recruiter
from app.providers.fake_outreach import FakeGmail
from app.providers.gmail import GmailError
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
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token="fake-refresh-timeout")
    await session.commit()

    async def unreachable(self: FakeGmail, *args: object, **kwargs: object) -> None:
        raise GmailError("Gmail couldn't be reached (ConnectError)", transient=True)

    user = await session.get(User, setup.user.id)
    assert user is not None
    note = {"key": "digest:2026-12-02", "subject": "Parley", "body": "Today."}
    with pytest.raises(GmailError):
        await email_recruiter(session, user, **note)
    await session.rollback()
    monkeypatch.setattr(FakeGmail, "find_sent", unreachable)
    with pytest.raises(GmailError):
        await email_recruiter(session, user, **note)
    assert to_recruiter() == 0
