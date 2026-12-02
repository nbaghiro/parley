"""Tools under the runtime's checks: scope, ownership between two recruiters, and the provider
credit allowance per search."""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, crypto
from app.agents import work
from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.agents.roles import PLANNER, SOURCER, WRITER, Role
from app.agents.runtime import (
    JsonObject,
    RunContext,
    RunFinished,
    ToolResults,
    UserText,
    run_agent,
)
from app.tables import Activity, Candidate, Connection, Decision, Search, Turn, User
from tests import outreach
from tests.conftest import MakeUser


async def call(
    session: AsyncSession,
    user: User,
    search: Search | None,
    tool: str,
    args: dict[str, Any],
    *,
    role: Role = PLANNER,
    candidate_id: uuid.UUID | None = None,
) -> tuple[JsonObject, bool]:
    """Run `role` for one tool call and return the result the model got back."""
    llm = FakeLLM([tool_turn(tool, args), text_turn("Done.")])
    ctx = RunContext(
        session=session,
        user=user,
        search=search,
        run_id=uuid.uuid4(),
        role=role.name,
        llm=llm,
        candidate_id=candidate_id,
    )
    async for _ in run_agent(ctx, system=[], history=[], tools=list(role.tools), effort="low"):
        pass
    results = llm.seen_history[1][-1]
    assert isinstance(results, ToolResults)
    return results.results[0].content, results.results[0].is_error


async def two_recruiters(
    session: AsyncSession, make_user: MakeUser
) -> tuple[outreach.Setup, outreach.Setup, Candidate]:
    a = await outreach.ready(session, make_user, email="avery@example.com")
    b = await outreach.ready(session, make_user, email="blake@example.com")
    theirs = await outreach.candidate(session, b, name="Priya Raman", stage="new")
    person = await outreach.person_of(session, theirs)
    await candidates.propose(session, b.user, b.search, theirs, person)
    await session.commit()
    return a, b, theirs


async def test_ids_of_another_recruiter_are_refused(
    session: AsyncSession, make_user: MakeUser
) -> None:
    a, b, theirs = await two_recruiters(session, make_user)
    decision = await session.scalar(select(Decision).where(Decision.candidate_id == theirs.id))
    assert decision is not None

    out, failed = await call(session, a.user, None, "read_person", {"candidate_id": str(theirs.id)})
    assert failed and out["error"] == f"There's no candidate {theirs.id}."
    out, failed = await call(
        session, a.user, None, "decide", {"decision_ids": [str(decision.id)], "answer": "approve"}
    )
    assert failed and "There's no decision" in out["error"]
    out, failed = await call(session, a.user, None, "read_search", {"search_id": str(b.search.id)})
    assert failed and "There's no search" in out["error"]
    out, failed = await call(session, a.user, None, "show_person", {"candidate_id": "nope"})
    assert failed and out["error"] == "nope isn't a candidate id."
    # A name lookup only sees the run's own recruiter's people.
    out, failed = await call(session, a.user, None, "read_person", {"name": "Priya"})
    assert failed and "nobody called Priya" in out["error"]

    await session.refresh(decision)
    assert decision.status == "open"
    await session.refresh(theirs)
    assert theirs.stage == "new"

    # Their own recruiter can act on the same rows.
    out, failed = await call(
        session, b.user, None, "decide", {"decision_ids": [str(decision.id)], "answer": "approve"}
    )
    assert not failed and out["resolved"] == 1


async def test_a_run_on_someone_elses_search_is_refused(
    session: AsyncSession, make_user: MakeUser
) -> None:
    a, b, _ = await two_recruiters(session, make_user)
    out, failed = await call(session, a.user, b.search, "show_plan", {})
    assert failed and out["error"] == "This run's search belongs to someone else."


async def test_tools_need_their_scope(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    mine = await outreach.candidate(session, setup, name="Maya Okafor")
    other = await outreach.candidate(session, setup, name="Daniel Kim")

    # A search-scoped tool on Today.
    out, failed = await call(session, setup.user, None, "import_people", {"notes": ""})
    assert failed and out["error"].startswith("This needs a search")

    # A Writer run about one candidate can't draft to another.
    args = {"candidate_id": str(other.id), "channel": "email", "subject": "Hi", "body": "Hello"}
    out, failed = await call(
        session, setup.user, setup.search, "draft_message", args, role=WRITER, candidate_id=mine.id
    )
    assert failed and out["error"] == "This run is about another candidate."
    out, failed = await call(
        session,
        setup.user,
        setup.search,
        "read_thread",
        {"candidate_id": str(mine.id)},
        role=WRITER,
    )
    assert failed and "this run isn't about one" in out["error"]
    out, failed = await call(
        session,
        setup.user,
        setup.search,
        "read_thread",
        {"candidate_id": str(mine.id), "limit": 5},
        role=WRITER,
        candidate_id=mine.id,
    )
    assert not failed and out["candidate"] == "Maya Okafor"


async def connect_pdl(session: AsyncSession, setup: outreach.Setup) -> None:
    session.add(
        Connection(
            user_id=setup.user.id,
            provider="pdl",
            handle="Key ending 7f2a",
            secret=crypto.seal("pdl-test-key-7f2a"),
        )
    )
    await session.commit()


async def test_provider_credits_are_charged_and_capped_per_search(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    await connect_pdl(session, setup)

    # A round charges every record the provider returned to the search.
    await work.source_round(setup.search.id, llm=FakeLLM())
    finished = await session.scalar(
        select(Activity).where(
            Activity.verb == "run.finished", Activity.search_id == setup.search.id
        )
    )
    assert finished is not None and finished.data["credits"] > 0
    spent = finished.data["credits"]

    # With the allowance used up, the next round stops before searching and asks to raise it.
    search = await session.get(Search, setup.search.id)
    assert search is not None
    search.rules = {"credits": spent}
    await session.commit()
    before = await session.scalar(select(func.count()).select_from(Candidate))
    posted = await work.source_round(setup.search.id, llm=FakeLLM())
    assert await session.scalar(select(func.count()).select_from(Candidate)) == before

    [proposal] = (await session.scalars(select(Decision).where(Decision.kind == "proposal"))).all()
    assert proposal.key == f"credits:{spent}" and proposal.status == "open"
    assert proposal.payload["change"] == {"credits": max(100, spent * 2)}
    turn = await session.get(Turn, posted)
    assert turn is not None and turn.kind == "update"
    assert turn.cards == [{"type": "proposal", "ref": f"decision:{proposal.id}"}]

    # Asked once per allowance, however many rounds run.
    await work.source_round(setup.search.id, llm=FakeLLM())
    assert (
        await session.scalar(
            select(func.count()).select_from(Decision).where(Decision.kind == "proposal")
        )
        == 1
    )


async def test_a_rejected_key_is_posted_by_the_round_not_the_sourcer(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    await connect_pdl(session, setup)
    connection = await session.scalar(select(Connection).where(Connection.provider == "pdl"))
    assert connection is not None
    connection.secret = crypto.seal("pdl-key-revoked")
    await session.commit()

    # The Sourcer's tools write no turn: they leave what happened for the activity.
    ctx = RunContext(
        session=session,
        user=setup.user,
        search=setup.search,
        run_id=uuid.uuid4(),
        role=SOURCER.name,
        llm=FakeLLM(),
    )
    trigger = work.source_trigger(setup.search, ["People Data Labs"], [])
    events = [
        e
        async for e in run_agent(
            ctx, system=[], history=[UserText(trigger)], tools=list(SOURCER.tools), effort="low"
        )
    ]
    assert isinstance(events[-1], RunFinished)
    assert await session.scalar(select(func.count()).select_from(Turn)) == 0
    assert ctx.inputs.get("rejected") == ["pdl"]
    search_id = setup.search.id
    await session.rollback()

    # The round's activity posts it once, with the connection card to fix it.
    connection = await session.scalar(select(Connection).where(Connection.provider == "pdl"))
    assert connection is not None
    connection.status = "ok"
    await session.commit()
    posted = await work.source_round(search_id, llm=FakeLLM(), key="round:x:1")
    turn = await session.get(Turn, posted)
    assert turn is not None and turn.kind == "update" and turn.key == "round:x:1:rejected:pdl"
    assert "People Data Labs refused your key" in turn.body
    assert turn.cards == [{"type": "connection", "ref": "connection:pdl"}]
    await session.refresh(connection)
    assert connection.status == "failed"
