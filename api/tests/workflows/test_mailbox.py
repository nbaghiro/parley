"""MailboxWorkflow on the time-skipping test server: replies and bounces read from the fake Gmail
reach the candidate's workflow, a failed token waits for a reconnect, a reconnect as another
address reads the new mailbox from the start, and stop ends it."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, signals
from app.providers import fake_outreach, gmail
from app.routes import dev
from app.routes.connections import connect_gmail
from app.tables import Candidate, Connection, Message, Person, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import eventually
from tests.workflows.conftest import GRACE, Flow, fetch, stage_of

POLL = timedelta(seconds=150)


async def contacted(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> tuple[outreach.Setup, Candidate]:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await outreach.candidate(session, setup, stage="new")
    p = await outreach.person_of(session, c)
    await candidates.decide(session, setup.search, [(c, p)], "approve", actor="you", why="Test")
    assert setup.connection is not None
    signals.start_mailbox(session, setup.connection.id)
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
    session: AsyncSession, setup: outreach.Setup, c: Candidate, kind: dev.InboxKind, body: str
) -> None:
    """A message arrives in the recruiter's fake Gmail, on the intro's thread."""
    sent = await sent_intro(c)
    assert sent is not None
    assert setup.connection is not None
    person = await session.get(Person, c.person_id)
    assert person is not None
    raw = dev.inbox_mail(
        kind,
        candidate=person,
        sent=sent,
        mailbox=setup.connection.handle,
        body=body,
    )
    fake_outreach.deliver(setup.connection.handle, raw, thread_id=sent.thread_id)


async def test_a_reply_in_gmail_is_recorded_and_read(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    await arrive(session, setup, c, "reply", "Thanks, but I'm not interested.")
    await flow.skip(POLL)
    await eventually(lambda: stage_of(c), lambda s: s == "declined")
    got = await fetch(select(Message).where(Message.direction == "in"))
    assert got is not None
    assert got.intent == "decline"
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
        lambda p: p is not None and p.do_not_contact is not None,
    )
    assert person is not None
    assert person.do_not_contact == "bounced"
    await flow.finished(signals.candidate_workflow(c.id))


async def test_a_failed_token_waits_for_reconnect_and_stop_ends_it(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, gmail_token="fake-refresh-revoked")
    assert setup.connection is not None
    wf = signals.mailbox_workflow(setup.connection.id)
    signals.start_mailbox(session, setup.connection.id)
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
        lambda row: row is not None and row.status == "ok" and row.checked_at is not None,
    )
    assert checked is not None
    assert checked.failure is None

    signals.queue(session, wf, "stop")
    await flow.send(session)
    await flow.finished(wf)
    await flow.keep("mailbox-failed-reconnected-stopped", wf)


async def test_a_reply_after_reconnecting_as_another_address_is_read(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted(session, flow, make_user)
    assert setup.connection is not None
    old = setup.connection.handle
    # Traffic in the old mailbox moves its history id past where the new one's starts.
    for n in range(5):
        fake_outreach.deliver(old, f"Subject: {n}\r\nFrom: x@y.example\r\n\r\nhi".encode())
    await flow.skip(POLL)
    user = await session.get(User, setup.user.id)
    assert user is not None
    new = "avery.chen@other.example"
    grant = gmail.Grant(refresh_token="fake-refresh-ok", scopes=gmail.SCOPES, email=new)
    await connect_gmail(session, user, grant)
    sent = await sent_intro(c)
    assert sent is not None
    person = await session.get(Person, c.person_id)
    assert person is not None
    raw = dev.inbox_mail("reply", candidate=person, sent=sent, mailbox=new, body="No, thanks.")
    fake_outreach.deliver(new, raw, thread_id=sent.thread_id)
    await flow.send(session)
    await flow.skip(POLL)
    await eventually(lambda: stage_of(c), lambda s: s == "declined")
    await flow.keep(
        "mailbox-reconnected-as-another-address", signals.mailbox_workflow(setup.connection.id)
    )
