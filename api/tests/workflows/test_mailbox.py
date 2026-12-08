"""MailboxWorkflow on the time-skipping test server: replies and bounces read from the fake Gmail
reach the candidate's workflow, a failed token waits for a reconnect, and stop ends it."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, signals
from app.providers import fake_outreach, gmail
from app.routes import dev
from app.tables import Candidate, Connection, Message, Person
from tests import outreach
from tests.conftest import MakeUser
from tests.workflows.conftest import GRACE, Flow, eventually, fetch

POLL = timedelta(seconds=150)


async def contacted(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> tuple[outreach.Setup, Candidate]:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await outreach.candidate(session, setup, stage="new")
    p = await outreach.person_of(session, c)
    await candidates.decide(session, setup.search, [(c, p)], "approve", actor="you", why="Test")
    assert setup.connection is not None
    signals.start(
        session,
        "MailboxWorkflow",
        signals.mailbox_workflow(setup.connection.id),
        {"connection_id": str(setup.connection.id)},
    )
    await flow.send(session)
    await flow.skip(GRACE)
    await eventually(lambda: sent_intro(c), lambda m: m is not None)
    return setup, c


async def sent_intro(c: Candidate) -> Message | None:
    found: Message | None = await fetch(
        select(Message).where(
            Message.candidate_id == c.id, Message.key == "step:0", Message.status == "sent"
        )
    )
    return found


async def arrive(
    session: AsyncSession, setup: outreach.Setup, c: Candidate, kind: str, body: str
) -> None:
    """A message arrives in the recruiter's fake Gmail, on the intro's thread."""
    sent = await sent_intro(c)
    assert sent is not None and setup.connection is not None
    person = await session.get(Person, c.person_id)
    assert person is not None
    raw = dev._inbox_mail(
        kind,  # type: ignore[arg-type]
        candidate=person,
        sent=sent,
        mailbox=setup.connection.handle,
        body=body,
    )
    fake_outreach.deliver(setup.connection.handle, raw, thread_id=sent.thread_id)


async def stage_of(c: Candidate) -> str:
    stage: str = await fetch(select(Candidate.stage).where(Candidate.id == c.id))
    return stage


async def test_a_reply_in_gmail_is_recorded_and_read(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await arrive(session, setup, c, "reply", "Thanks, but I'm not interested.")
    await flow.skip(POLL)
    await eventually(lambda: stage_of(c), lambda s: s == "declined")
    got = await fetch(select(Message).where(Message.direction == "in"))
    assert got is not None and got.intent == "decline"
    await flow.finished(signals.candidate_workflow(c.id))
    assert setup.connection is not None
    await flow.keep("mailbox-reply", signals.mailbox_workflow(setup.connection.id))


async def test_a_bounce_stops_contact(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await arrive(session, setup, c, "bounce", "")
    await flow.skip(POLL)
    person = await eventually(
        lambda: fetch(select(Person).where(Person.id == c.person_id)),
        lambda p: p.do_not_contact is not None,
    )
    assert person.do_not_contact == "bounced"
    await flow.finished(signals.candidate_workflow(c.id))


async def test_a_failed_token_waits_for_reconnect_and_stop_ends_it(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token="fake-refresh-revoked")
    assert setup.connection is not None
    wf = signals.mailbox_workflow(setup.connection.id)
    signals.start(session, "MailboxWorkflow", wf, {"connection_id": str(setup.connection.id)})
    await flow.send(session)
    query = select(Connection.status).where(Connection.id == setup.connection.id)
    await eventually(lambda: fetch(query), lambda s: s == "failed")

    connection = await session.get(Connection, setup.connection.id)
    assert connection is not None
    await session.refresh(connection)
    grant = gmail.Grant(
        refresh_token="fake-refresh-ok", scopes=gmail.SCOPES, email=connection.handle
    )
    connection.secret = gmail.secret_for(grant)
    connection.status = "ok"
    connection.failure = None
    signals.queue(session, wf, "reconnected")
    await flow.send(session)
    connection_id = connection.id
    checked = await eventually(
        lambda: fetch(select(Connection).where(Connection.id == connection_id)),
        lambda row: row.status == "ok" and row.checked_at is not None,
    )
    assert checked.failure is None

    signals.queue(session, wf, "stop")
    await flow.send(session)
    await flow.finished(wf)
    await flow.keep("mailbox-failed-reconnected-stopped", wf)
