"""Activities every workflow uses, and the helpers behind them.

- `post_update`: Parley posts in a thread on its own (`.docs/agent-runtime.md` section 3.4),
  through `app.turns.write_turn`, keyed so a retried activity posts once.
- `set_next_step`: mirrors what a candidate workflow is waiting for into
  `candidate.next_step`, the line the web app shows.
- `email_recruiter`: a short note to the recruiter from their own Gmail (a hand-off, the daily
  digest), sent once per key.
"""

import logging
import uuid
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, formataddr

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio import activity
from temporalio.exceptions import ApplicationError

from app import crypto, outreach, sending, turns
from app.activity import record
from app.db import get_sessionmaker
from app.providers.gmail import GmailError, gmail_client, refresh_token_of
from app.shapes import CardRef
from app.tables import Activity, Candidate, Connection, Turn, User
from app.workflows.shared import NextStepIn

log = logging.getLogger("parley.activities")


def uid(value: str) -> uuid.UUID:
    return uuid.UUID(value)


async def post(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    search_id: uuid.UUID | None,
    body: str,
    cards: list[CardRef],
    key: str,
) -> Turn:
    """Post an update in the thread, once per key."""
    return await turns.write_turn(
        session,
        user_id=user_id,
        search_id=search_id,
        speaker="parley",
        kind="update",
        body=body,
        cards=cards,
        key=key,
    )


@activity.defn(name="set_next_step")
async def set_next_step(inp: NextStepIn) -> None:
    async with get_sessionmaker()() as session:
        c = await session.get(Candidate, uid(inp.candidate_id), with_for_update=True)
        if c is None:
            return
        if c.next_step != inp.next_step:
            c.next_step = inp.next_step
        await session.commit()


async def _keyed(session: AsyncSession, user_id: uuid.UUID, verb: str, key: str) -> bool:
    found = await session.scalar(
        select(Activity.id).where(
            Activity.user_id == user_id,
            Activity.verb == verb,
            Activity.data["key"].astext == key,
        )
    )
    return found is not None


class NotInSentYet(ApplicationError):
    """A note an earlier attempt gave Gmail isn't in Sent yet: look again, never send again."""


def recruiter_message_id(user_id: uuid.UUID, key: str, sender: str) -> str:
    """The Message-ID of the note for `key`: the same on every attempt, so a retry can look for
    it in the Sent folder."""
    return outreach.header_id(uuid.uuid5(uuid.NAMESPACE_URL, f"{user_id}:{key}"), sender)


def _attempt_time() -> datetime:
    """When this try runs: a retried activity's own scheduled time, which is the workflow's
    clock, so `LOOK_AGAIN` is measured the way its retries are spaced."""
    if activity.in_activity() and activity.info().attempt > 1:
        return activity.info().current_attempt_scheduled_time
    return datetime.now(UTC)


async def email_recruiter(
    session: AsyncSession, user: User, *, key: str, subject: str, body: str
) -> bool:
    """Send the recruiter a note from their own Gmail, once per `key`. Returns False when there's
    no working Gmail to send it from (nothing is retried: the same news is in Needs you and the
    brief). Commits.

    Two-phase like outreach: a `recruiter.emailing` row is committed before Gmail is called.
    When a retry finds it, Sent is searched for the note's Message-ID, and the note is never
    sent again. A failed search, or a miss soon after the attempt, raises to be retried, and a
    miss `LOOK_AGAIN` after it gives up."""
    if await _keyed(session, user.id, "recruiter.emailed", key):
        return True
    connection = await session.scalar(
        select(Connection).where(
            Connection.user_id == user.id,
            Connection.provider == "gmail",
            Connection.status == "ok",
        )
    )
    gmail = gmail_client()
    if connection is None or gmail is None:
        return False
    try:
        token = refresh_token_of(connection.secret)
    except crypto.Unsealable:
        return False
    rfc_id = recruiter_message_id(user.id, key, connection.handle)
    tried_at = await session.scalar(
        select(Activity.created_at).where(
            Activity.user_id == user.id,
            Activity.verb == "recruiter.emailing",
            Activity.data["key"].astext == key,
        )
    )
    if tried_at is not None:
        if await gmail.find_sent(token, mailbox=connection.handle, rfc_id=rfc_id) is not None:
            return await _sent(session, user, key)
        # Gmail's search can trail a send, so a miss soon after the attempt is looked at again.
        # Still missing `LOOK_AGAIN` later, it's given up rather than risk a second note.
        if _attempt_time() - tried_at < sending.LOOK_AGAIN:
            raise NotInSentYet("The note isn't in Sent yet; looking again.")
        log.warning("a note to the recruiter (%s) may not have gone: it isn't in Sent", key)
        return False
    await record(
        session, user_id=user.id, actor="system", verb="recruiter.emailing", data={"key": key}
    )
    await session.commit()
    email = EmailMessage(policy=outreach.SEND_POLICY)
    email["From"] = formataddr(("Parley", connection.handle))
    email["To"] = formataddr((outreach.one_line(user.name), user.email))
    email["Subject"] = outreach.one_line(subject)
    email["Date"] = format_datetime(datetime.now(UTC))
    email["Message-ID"] = rfc_id
    email.set_content(body)
    try:
        await gmail.send(token, email.as_bytes(), thread_id=None)
    except GmailError as e:
        if e.transient or e.unconfirmed:
            raise
        log.warning("emailing the recruiter failed: %s", e.message)
        return False
    return await _sent(session, user, key)


async def _sent(session: AsyncSession, user: User, key: str) -> bool:
    await record(
        session, user_id=user.id, actor="system", verb="recruiter.emailed", data={"key": key}
    )
    await session.commit()
    return True
