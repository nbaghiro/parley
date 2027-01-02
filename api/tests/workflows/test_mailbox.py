"""MailboxWorkflow on the time-skipping test server: replies and bounces read from the fake Gmail
reach the candidate's workflow, a failed token waits for a reconnect, a reconnect as another
address reads the new mailbox from the start, and stop ends it."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import signals
from app.providers import fake_outreach, gmail
from app.routes import dev
from app.routes.connections import connect_gmail
from app.tables import Connection, Message, Person, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import eventually
from tests.workflows.conftest import (
    POLL,
    Flow,
    arrive,
    contacted_with_mailbox,
    fetch,
    sent_intro,
    stage_of,
)


async def test_a_reply_in_gmail_is_recorded_and_read(
    session: AsyncSession, flow: Flow, make_user: MakeUser
) -> None:
    setup, c = await contacted_with_mailbox(session, flow, make_user)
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
    setup, c = await contacted_with_mailbox(session, flow, make_user)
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
    setup, c = await contacted_with_mailbox(session, flow, make_user)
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
    await flow.send(session)
    await flow.skip(POLL)
    sent = await sent_intro(c)
    assert sent is not None
    person = await session.get(Person, c.person_id)
    assert person is not None
    # Gmail thread ids belong to one mailbox, so a reply written to the new address starts a
    # thread of its own there; it names the intro's Message-ID.
    raw = dev.inbox_mail("reply", candidate=person, sent=sent, mailbox=new, body="No, thanks.")
    fake_outreach.deliver(new, raw)
    await flow.skip(POLL)
    await eventually(lambda: stage_of(c), lambda s: s == "declined")
    await flow.keep(
        "mailbox-reconnected-as-another-address", signals.mailbox_workflow(setup.connection.id)
    )
