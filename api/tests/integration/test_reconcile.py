"""The worker starts what should be running: a start the API dropped is recovered."""

from sqlalchemy.ext.asyncio import AsyncSession

from app import reconcile, signals
from app.signals import RecordingClient
from app.tables import Search
from tests import outreach
from tests.conftest import MakeUser


async def test_starts_searches_candidates_and_mailboxes_that_should_run(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    waiting = await outreach.candidate(session, setup, name="Maya Okafor")
    finished = await outreach.candidate(session, setup, name="Owen Grant", stage="contacted")
    finished.next_step = {"kind": "none", "label": ""}
    new = await outreach.candidate(session, setup, name="Lena Park", stage="new")
    closed = Search(
        user_id=setup.user.id, title="Closed", brief={}, status="closed", closed_reason="filled"
    )
    session.add(closed)
    await session.flush()
    await outreach.candidate(session, setup, name="Ida Lund", search=closed)
    await session.commit()

    assert await reconcile.reconcile() > 0
    starts = {(s.name, s.workflow_id) for s in sent.sent if s.kind == "start"}
    assert ("SearchWorkflow", signals.search_workflow(setup.search.id)) in starts
    assert ("CandidateWorkflow", signals.candidate_workflow(waiting.id)) in starts
    assert setup.connection is not None
    assert ("MailboxWorkflow", signals.mailbox_workflow(setup.connection.id)) in starts
    started = {w for _, w in starts}
    assert signals.candidate_workflow(finished.id) not in started
    assert signals.candidate_workflow(new.id) not in started
    assert signals.search_workflow(closed.id) not in started
    assert len(starts) == 3
