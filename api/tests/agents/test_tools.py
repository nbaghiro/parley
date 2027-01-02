"""Tools under the runtime's checks: scope, ownership between two recruiters, and the provider
credit allowance per search."""

import uuid

import pytest
from pydantic import JsonValue
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, drafts, searches, signals
from app.agents import work
from app.agents.engine import ToolResults
from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.agents.roles import PLANNER, WRITER
from app.agents.runtime import RunContext, run_agent
from app.providers import fake_people
from app.shapes import CardRef, SearchRules
from app.tables import Activity, Candidate, Connection, Decision, Json, Search, Turn
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import items, obj, run_tool, string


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

    _, out, failed = await run_tool(
        session, a.user, None, "read_person", {"candidate_id": str(theirs.id)}, role=PLANNER
    )
    assert failed
    assert out["error"] == f"There's no candidate {theirs.id}."
    _, out, failed = await run_tool(
        session,
        a.user,
        None,
        "decide",
        {"decision_ids": [str(decision.id)], "answer": "approve"},
        role=PLANNER,
    )
    assert failed
    assert "There's no decision" in string(out["error"])
    _, out, failed = await run_tool(
        session, a.user, None, "read_search", {"search_id": str(b.search.id)}, role=PLANNER
    )
    assert failed
    assert "There's no search" in string(out["error"])
    _, out, failed = await run_tool(
        session, a.user, None, "show_person", {"candidate_id": "nope"}, role=PLANNER
    )
    assert failed
    assert out["error"] == "nope isn't a candidate id."
    # A name lookup only sees the run's own recruiter's people.
    _, out, failed = await run_tool(
        session, a.user, None, "read_person", {"name": "Priya"}, role=PLANNER
    )
    assert failed
    assert "nobody called Priya" in string(out["error"])

    await session.refresh(decision)
    assert decision.status == "open"
    await session.refresh(theirs)
    assert theirs.stage == "new"

    # Their own recruiter can act on the same rows.
    _, out, failed = await run_tool(
        session,
        b.user,
        None,
        "decide",
        {"decision_ids": [str(decision.id)], "answer": "approve"},
        role=PLANNER,
    )
    assert not failed
    assert out["resolved"] == 1


async def test_chat_finishes_a_linkedin_note_by_marking_it_sent(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email=None)
    person = await outreach.person_of(session, c)
    note = await drafts.draft_step(
        session,
        setup.user,
        setup.search,
        c,
        person,
        channel="linkedin",
        subject_line="",
        body="Hi Maya, quick note.",
    )
    d = await drafts.gate(session, setup.user, setup.search, c, person, note)
    assert d is not None
    await session.commit()
    ids: list[JsonValue] = [str(d.id)]
    _, out, failed = await run_tool(session, setup.user, None, "read_decisions", {}, role=PLANNER)
    assert not failed
    [view] = items(out["open"])
    assert (obj(view)["channel"], obj(view)["answers"]) == ("linkedin", ["mark_sent", "discard"])
    _, out, failed = await run_tool(
        session,
        setup.user,
        None,
        "decide",
        {"decision_ids": ids, "answer": "approve"},
        role=PLANNER,
    )
    assert not failed
    assert out["resolved"] == 0
    [result] = items(out["results"])
    assert obj(result)["error"] == "A message decision takes mark_sent or discard."
    _, out, failed = await run_tool(
        session,
        setup.user,
        None,
        "decide",
        {"decision_ids": ids, "answer": "mark_sent"},
        role=PLANNER,
    )
    assert not failed
    assert out["resolved"] == 1
    await session.refresh(note)
    await session.refresh(c)
    assert note.status == "sent"
    assert c.stage == "contacted"


async def test_what_chat_answers_or_pauses_is_the_recruiters_and_names_the_run(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    maya = await outreach.candidate(session, setup, stage="new")
    dan = await outreach.candidate(session, setup, name="Dan Ray", stage="contacted")
    await candidates.propose(
        session, setup.user, setup.search, maya, await outreach.person_of(session, maya)
    )
    await session.commit()
    d = await session.scalar(select(Decision).where(Decision.candidate_id == maya.id))
    assert d is not None
    decided, out, failed = await run_tool(
        session,
        setup.user,
        None,
        "decide",
        {"decision_ids": [str(d.id)], "answer": "approve"},
        role=PLANNER,
    )
    assert not failed
    assert out["resolved"] == 1
    paused, _, failed = await run_tool(
        session, setup.user, None, "pause", {"candidate_id": str(dan.id)}, role=PLANNER
    )
    assert not failed
    await session.commit()
    rows = await session.execute(
        select(Activity.verb, Activity.actor, Activity.run_id).where(
            Activity.verb.in_(("candidate.approved", "candidate.paused"))
        )
    )
    assert sorted(tuple(r) for r in rows.all()) == [
        ("candidate.approved", "you", decided.run_id),
        ("candidate.paused", "you", paused.run_id),
    ]


async def test_a_name_lookup_reads_wildcards_as_letters(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    await outreach.candidate(session, setup, name="Mary Ann Doe")
    _, out, failed = await run_tool(
        session, setup.user, None, "read_person", {"name": "Mary_Ann"}, role=PLANNER
    )
    assert failed
    assert "nobody called Mary_Ann" in string(out["error"])


async def test_a_run_on_someone_elses_search_is_refused(
    session: AsyncSession, make_user: MakeUser
) -> None:
    a, b, _ = await two_recruiters(session, make_user)
    _, out, failed = await run_tool(session, a.user, b.search, "show_plan", {}, role=PLANNER)
    assert failed
    assert out["error"] == "This run's search belongs to someone else."


async def test_tools_need_their_scope(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    mine = await outreach.candidate(session, setup, name="Maya Okafor")
    other = await outreach.candidate(session, setup, name="Daniel Kim")

    # A search-scoped tool on Today.
    _, out, failed = await run_tool(
        session, setup.user, None, "import_people", {"notes": ""}, role=PLANNER
    )
    assert failed
    assert string(out["error"]).startswith("This needs a search")

    # A Writer run about one candidate can't draft to another.
    args = {"candidate_id": str(other.id), "channel": "email", "subject": "Hi", "body": "Hello"}
    _, out, failed = await run_tool(
        session, setup.user, setup.search, "draft_message", args, role=WRITER, candidate=mine
    )
    assert failed
    assert out["error"] == "This run is about another candidate."
    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "read_thread",
        {"candidate_id": str(mine.id)},
        role=WRITER,
    )
    assert failed
    assert "this run isn't about one" in string(out["error"])
    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "read_thread",
        {"candidate_id": str(mine.id), "limit": 5},
        role=WRITER,
        candidate=mine,
    )
    assert not failed
    assert out["candidate"] == "Maya Okafor"


async def test_provider_credits_are_charged_and_capped_per_search(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    fake_people.set_mode(setup.user.id, "on")

    # A round charges every record the provider returned to the search.
    await work.source_round(setup.search.id, llm=FakeLLM())
    finished = await session.scalar(
        select(Activity).where(
            Activity.verb == "run.finished", Activity.search_id == setup.search.id
        )
    )
    assert finished is not None
    spent = finished.data["credits"]
    assert isinstance(spent, int)
    assert spent > 0

    # With the allowance used up, the next round stops before searching and asks to raise it.
    search = await session.get(Search, setup.search.id)
    assert search is not None
    search.rules = SearchRules(credits=spent)
    await session.commit()
    before = await session.scalar(select(func.count()).select_from(Candidate))
    posted = await work.source_round(setup.search.id, llm=FakeLLM())
    assert await session.scalar(select(func.count()).select_from(Candidate)) == before

    [proposal] = (await session.scalars(select(Decision).where(Decision.kind == "proposal"))).all()
    assert proposal.key == f"credits:{spent}"
    assert proposal.status == "open"
    assert proposal.payload["change"] == {"credits": max(100, spent * 2)}
    turn = await session.get(Turn, posted)
    assert turn is not None
    assert turn.kind == "update"
    assert turn.cards == [CardRef(type="proposal", ref=f"decision:{proposal.id}")]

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
    fake_people.set_mode(setup.user.id, "refused")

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
    note: Json = {"candidate_id": str(c.id), "channel": "linkedin", "body": "Hi Pranay"}

    # "missing" means nobody has looked yet: the intro is an email, so find_email comes first.
    _, out, failed = await run_tool(
        session, setup.user, setup.search, "draft_message", note, role=WRITER, candidate=c
    )
    assert failed
    assert "Call find_email first" in string(out["error"])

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
    assert isinstance(drafted, ToolResults)
    assert not drafted.results[0].is_error


async def test_a_round_leaves_credits_for_outreach_and_a_raise_restarts_waiting_intros(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    fake_people.set_mode(setup.user.id, "on")
    search = await session.get(Search, setup.search.id)
    assert search is not None
    search.rules = search.rules.model_copy(update={"credits": 10})
    await session.commit()

    # A round spends at most four fifths of what's left, so approving someone from it can still
    # find and verify their address.
    await work.source_round(setup.search.id, llm=FakeLLM())
    finished = await session.scalar(
        select(Activity).where(
            Activity.verb == "run.finished", Activity.search_id == setup.search.id
        )
    )
    assert finished is not None
    credits = finished.data["credits"]
    assert isinstance(credits, int)
    assert 0 < credits <= 8

    # Raising the allowance restarts the sequence of anyone approved with nothing drafted.
    waiting = await outreach.candidate(session, setup, name="Pranay Sogani", email=None)
    await session.refresh(search)
    session.info.pop("signals", None)
    await searches.set_rules(session, search, {"credits": 100}, actor="you")
    started = [s for s in session.info.get("signals", []) if s.kind == "start"]
    assert [s.workflow_id for s in started] == [signals.candidate_workflow(waiting.id)]


async def test_the_planner_suggests_a_plan_change_for_the_recruiter_to_accept(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    why = "A larger pipeline fills the role sooner."
    ctx, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "propose",
        {"search_id": "", "change_json": '{"target": 12}', "why": f"  {why}  "},
        role=PLANNER,
    )
    assert not failed
    d = await session.get(Decision, uuid.UUID(string(out["decision_id"])))
    assert d is not None
    assert (d.kind, d.status, d.search_id) == ("proposal", "open", setup.search.id)
    assert d.payload == {"change": {"target": 12}, "why": why}
    assert [c.type for c in ctx.cards] == ["proposal"]
    # Nothing changes until the recruiter accepts it.
    await session.refresh(setup.search)
    assert setup.search.rules.target is None

    refused = {
        '{"target": 12': "isn't valid JSON",
        "[12]": "is an object with at least one key",
        '{"colour": "red"}': "colour can't be proposed",
    }
    for change, reason in refused.items():
        _, out, failed = await run_tool(
            session,
            setup.user,
            setup.search,
            "propose",
            {"search_id": "", "change_json": change, "why": why},
            role=PLANNER,
        )
        assert failed, change
        assert reason in string(out["error"])
    setup.search.status, setup.search.closed_reason = "closed", "filled"
    await session.commit()
    _, out, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "propose",
        {"search_id": "", "change_json": '{"target": 12}', "why": why},
        role=PLANNER,
    )
    assert failed
    assert string(out["error"]) == "This search is closed, so its plan can't change."
