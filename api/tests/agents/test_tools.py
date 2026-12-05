"""Tools under the runtime's checks: scope, ownership between two recruiters, and the provider
credit allowance per search."""

import uuid
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates
from app.agents import work
from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.agents.roles import PLANNER, WRITER, Role
from app.agents.runtime import (
    JsonObject,
    RunContext,
    ToolResults,
    run_agent,
)
from app.providers import fake_people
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


def connect_pdl(setup: outreach.Setup, mode: fake_people.Mode = "on") -> None:
    """Turns the fake People Data Labs on for this recruiter."""
    fake_people.set_mode(setup.user.id, mode)


async def test_provider_credits_are_charged_and_capped_per_search(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    connect_pdl(setup)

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


async def test_a_refused_key_is_logged_for_parley_not_posted_to_the_recruiter(
    session: AsyncSession, make_user: MakeUser, caplog: pytest.LogCaptureFixture
) -> None:
    setup = await outreach.ready(session, make_user)
    connect_pdl(setup, "refused")

    # PDL refusing Parley's key is Parley's to fix: an error in the logs (and Sentry), no turn
    # in the recruiter's thread and nothing in Needs you.
    with caplog.at_level("ERROR", logger="parley.agents"):
        posted = await work.source_round(setup.search.id, llm=FakeLLM(), key="round:x:1")
    assert posted is None
    assert await session.scalar(select(func.count()).select_from(Turn)) == 0
    assert await session.scalar(select(func.count()).select_from(Connection)) == 1  # Gmail
    assert any("refused Parley's key" in r.getMessage() for r in caplog.records)


async def test_an_email_step_writes_on_linkedin_only_after_looking_for_an_address(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, name="Pranay Sogani", email=None)
    await session.commit()
    note = {"candidate_id": str(c.id), "channel": "linkedin", "body": "Hi Pranay"}

    # "missing" means nobody has looked yet: the intro is an email, so find_email comes first.
    out, failed = await call(
        session, setup.user, setup.search, "draft_message", note, role=WRITER, candidate_id=c.id
    )
    assert failed and "Call find_email first" in out["error"]

    # Once the run has looked, a LinkedIn note is the Writer's call.
    llm = FakeLLM(
        [
            tool_turn("find_email", {"candidate_id": str(c.id)}),
            tool_turn("draft_message", note),
            text_turn("Done."),
        ]
    )
    ctx = RunContext(
        session=session,
        user=setup.user,
        search=setup.search,
        run_id=uuid.uuid4(),
        role=WRITER.name,
        llm=llm,
        candidate_id=c.id,
    )
    async for _ in run_agent(ctx, system=[], history=[], tools=list(WRITER.tools), effort="low"):
        pass
    drafted = llm.seen_history[2][-1]
    assert isinstance(drafted, ToolResults) and not drafted.results[0].is_error


async def test_a_round_leaves_credits_for_outreach_and_a_raise_restarts_waiting_intros(
    session: AsyncSession, make_user: MakeUser
) -> None:
    from app import searches, signals

    setup = await outreach.ready(session, make_user)
    connect_pdl(setup)
    search = await session.get(Search, setup.search.id)
    assert search is not None
    search.rules = {**search.rules, "credits": 10}
    await session.commit()

    # A round spends at most four fifths of what's left, so approving someone from it can still
    # find and verify their address.
    await work.source_round(setup.search.id, llm=FakeLLM())
    finished = await session.scalar(
        select(Activity).where(
            Activity.verb == "run.finished", Activity.search_id == setup.search.id
        )
    )
    assert finished is not None and 0 < finished.data["credits"] <= 8

    # Raising the allowance restarts the sequence of anyone approved with nothing drafted.
    waiting = await outreach.candidate(session, setup, name="Pranay Sogani", email=None)
    await session.refresh(search)
    session.info.pop("signals", None)
    await searches.set_rules(session, search, {"credits": 100}, actor="you")
    started = [s for s in session.info.get("signals", []) if s.kind == "start"]
    assert [s.workflow_id for s in started] == [signals.candidate_workflow(waiting.id)]
