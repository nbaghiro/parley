"""Each request in `.docs/agent-runtime.md` section 3.3, end to end through `POST /api/chat`
with the scripted Planner: what chat asks for has the same effect as the button."""

import uuid
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates
from app.activity import RUN_FINISHED
from app.agents import work
from app.agents.engine import AssistantTurn
from app.agents.fake import FakeLLM
from app.agents.roles import WRITER
from app.demo import PAYMENTS_JD
from app.shapes import Brief, SearchRules
from app.signals import RecordingClient
from app.tables import Activity, Candidate, Decision, Message, Search, Turn
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import Event, count_of, send, sign_in, string, text_of


def cards_of(events: list[Event]) -> list[str]:
    return [string(e.data["type"]) for e in events if e.event == "card"]


async def say(
    client: AsyncClient, body: str, search: Search | None = None
) -> tuple[list[Event], str]:
    r, events = await send(client, body, **({"search_id": str(search.id)} if search else {}))
    assert r.status_code == 200, r.text
    assert events[-1].event == "done", events
    assert "error" not in [e.event for e in events], events
    return events, text_of(events)


async def test_a_job_description_gets_a_plan(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, llm: FakeLLM
) -> None:
    sign_in(client, await make_user())
    events, _ = await say(client, f"Hiring a backend engineer, here's the JD.\n\n{PAYMENTS_JD}")
    assert cards_of(events) == ["plan"]
    [search] = (await session.scalars(select(Search))).all()
    assert Brief.model_validate(search.brief).rubric.value
    assert ("brief", "high") in llm.structured_calls
    # Started on Today, the plan is also posted in the new search's own thread.
    [posted] = (await session.scalars(select(Turn).where(Turn.search_id == search.id))).all()
    assert posted.kind == "update"
    assert posted.key == f"plan:{search.id}"


async def test_weighting_the_rubric_rescores_the_search(
    client: AsyncClient,
    session: AsyncSession,
    make_user: MakeUser,
    llm: FakeLLM,
    sent: RecordingClient,
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    before = {r.line: r.weight for r in Brief.model_validate(setup.search.brief).rubric.value}
    events, text = await say(client, "Make the rubric weight payments more", setup.search)
    assert "I updated the rubric section" in text
    assert cards_of(events) == ["plan"]
    await session.refresh(setup.search)
    after = {r.line: r.weight for r in Brief.model_validate(setup.search.brief).rubric.value}
    payments = next(line for line in after if "payments" in line.lower())
    assert after[payments] == before[payments] + 10
    assert sum(after.values()) == 100
    assert [s.workflow_id for s in sent.named("rubric_changed")] == [f"search:{setup.search.id}"]


async def test_finding_more_people_like_someone(
    client: AsyncClient,
    session: AsyncSession,
    make_user: MakeUser,
    llm: FakeLLM,
    sent: RecordingClient,
) -> None:
    setup = await outreach.ready(session, make_user)
    await outreach.candidate(session, setup, name="Priya Raman", stage="contacted")
    sign_in(client, setup.user)
    _, text = await say(client, "Find more people like Priya", setup.search)
    assert "look for more people with Staff Engineer, Payments in mind" in text
    [signal] = sent.named("find_more")
    assert signal.workflow_id == f"search:{setup.search.id}"
    assert signal.args == {"hints": ["Staff Engineer, Payments"]}
    await session.refresh(setup.search)
    assert (
        "Staff Engineer, Payments" in Brief.model_validate(setup.search.brief).criteria.value.nice
    )


async def test_approving_the_top_five(
    client: AsyncClient,
    session: AsyncSession,
    make_user: MakeUser,
    llm: FakeLLM,
    sent: RecordingClient,
) -> None:
    setup = await outreach.ready(session, make_user)
    for name in ("Ana Lee", "Ben Ito", "Cal Moss", "Dee Park", "Eli Shaw", "Fay Wong"):
        c = await outreach.candidate(session, setup, name=name, stage="new")
        await candidates.propose(
            session, setup.user, setup.search, c, await outreach.person_of(session, c)
        )
    await session.commit()
    sign_in(client, setup.user)
    _, text = await say(client, "Approve the top five", setup.search)
    assert text.startswith("Approved 5 people.")
    stages = (await session.scalars(select(Candidate.stage))).all()
    assert sorted(stages) == ["approved"] * 5 + ["new"]
    decided = (await session.scalars(select(Decision).where(Decision.kind == "person"))).all()
    assert sorted(d.status for d in decided) == ["open"] + ["resolved"] * 5
    # Each approval starts that person's sequence once the turn commits.
    assert len(sent.named("CandidateWorkflow")) == 5
    # Recorded as the recruiter's own decision.
    actors = (
        await session.scalars(select(Activity.actor).where(Activity.verb == "candidate.approved"))
    ).all()
    assert actors
    assert set(actors) == {"you"}


async def test_rewriting_an_answer_keeps_its_decision_open(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, llm: FakeLLM
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, name="Fatima Haddad", stage="contacted")
    await outreach.message(session, setup, c, status="sent", sent_at=outreach_sent())
    reply = await outreach.reply(session, setup, c, body="Is the role open to remote work?")
    assert await work.read_reply(reply.id, llm=FakeLLM()) == "asked"
    answer = await session.scalar(select(Message).where(Message.key == f"answer:{reply.id}"))
    assert answer is not None
    before = answer.body
    sign_in(client, setup.user)

    events, text = await say(client, "Make the reply to Fatima shorter", setup.search)
    assert text == "I've rewritten the draft to Fatima. It's on the card, still waiting for you."
    assert cards_of(events) == ["reply"]
    await session.refresh(answer)
    assert answer.body != before
    assert len(answer.body) < len(before)
    assert answer.status == "draft"
    decision = await session.scalar(select(Decision).where(Decision.kind == "reply"))
    assert decision is not None
    assert decision.status == "open"
    # The Writer ran as a sub-run of the Planner's turn, with its own run row.
    runs = (
        await session.scalars(
            select(Activity).where(Activity.verb == RUN_FINISHED).order_by(Activity.created_at)
        )
    ).all()
    planner = next(r for r in runs if r.data["role"] == "planner")
    rewrite = next(r for r in runs if r.data["role"] == "rewrite")
    assert rewrite.data["parent_run_id"] == str(planner.run_id)
    assert count_of(rewrite.data, "tokens") > 0
    rewritten = await session.scalar(select(Activity).where(Activity.verb == "message.rewritten"))
    assert rewritten is not None
    assert rewritten.run_id == rewrite.run_id


def outreach_sent() -> datetime:
    return datetime.now(UTC) - timedelta(days=1)


async def test_pausing_a_search_from_today(
    client: AsyncClient,
    session: AsyncSession,
    make_user: MakeUser,
    llm: FakeLLM,
    sent: RecordingClient,
) -> None:
    setup = await outreach.ready(session, make_user)
    design = Search(
        user_id=setup.user.id,
        title="Senior Product Designer",
        brief=setup.search.brief,
        status="running",
    )
    session.add(design)
    await session.commit()
    sign_in(client, setup.user)

    _, text = await say(client, "Pause the design search")
    assert text.startswith("Paused.")
    await session.refresh(design)
    await session.refresh(setup.search)
    assert design.status == "paused"
    assert setup.search.status == "running"
    assert [s.workflow_id for s in sent.named("pause")] == [f"search:{design.id}"]
    # The search's own thread says what changed, and that it was asked from Today.
    [update] = (await session.scalars(select(Turn).where(Turn.search_id == design.id))).all()
    assert update.kind == "update"
    assert update.body == "Asked from Today: Paused the search."
    paused = await session.scalar(select(Activity).where(Activity.verb == "search.paused"))
    assert paused is not None
    assert paused.actor == "parley"


async def test_switching_a_search_to_autopilot(
    client: AsyncClient,
    session: AsyncSession,
    make_user: MakeUser,
    llm: FakeLLM,
    sent: RecordingClient,
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    _, text = await say(client, "Switch this search to autopilot", setup.search)
    assert text.startswith("Switched to Autopilot.")
    await session.refresh(setup.search)
    assert SearchRules.model_validate(setup.search.rules).autonomy == "autopilot"
    assert [s.workflow_id for s in sent.named("rules_changed")] == [f"search:{setup.search.id}"]
    # Nothing was posted elsewhere: the change was asked in the search's own thread.
    assert not (await session.scalars(select(Turn).where(Turn.kind == "update"))).all()


async def test_asking_what_happened_with_someone(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, llm: FakeLLM
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, name="Daniel Kim", stage="replied")
    await outreach.message(session, setup, c, status="sent", sent_at=outreach_sent())
    await outreach.reply(session, setup, c, body="Thanks, tell me more.")
    sign_in(client, setup.user)
    events, text = await say(client, "What happened with Daniel?", setup.search)
    assert text == "Daniel is replied. 1 message has gone to them. They replied 1 time."
    [card] = [e.data for e in events if e.event == "card"]
    assert card["type"] == "person"
    assert card["ref"] == f"candidate:{c.id}"
    calls = [
        c.name for m in llm.seen_history[-1] if isinstance(m, AssistantTurn) for c in m.tool_calls
    ]
    assert calls == ["read_person", "show_person"]


async def test_standing_guidance_reaches_the_writer(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, llm: FakeLLM
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    _, text = await say(client, "Never mention the salary range", setup.search)
    assert "added that to the plan's guidance" in text
    await session.refresh(setup.search)
    guidance = Brief.model_validate(setup.search.brief).guidance
    assert guidance.value == ["Never mention the salary range."]
    assert guidance.by == "parley"
    seen = await work.worker_context(session, setup.user, setup.search, WRITER)
    assert 'Guidance from the recruiter: ["Never mention the salary range."]' in seen


async def test_a_turn_names_only_the_recruiters_own_rows(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, llm: FakeLLM
) -> None:
    mine = await outreach.ready(session, make_user)
    theirs = await outreach.ready(session, make_user, email="blake@example.com")
    await outreach.candidate(session, theirs, name="Daniel Kim", stage="replied")
    sign_in(client, mine.user)
    _, text = await say(client, "What happened with Daniel?", mine.search)
    assert text.startswith("I couldn't do that. There's nobody called Daniel")
    assert uuid.UUID(str(mine.search.id))


async def test_chat_answers_from_earlier_turns_and_the_pipeline(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    for name, stage in (("Ana Lee", "new"), ("Ben Ito", "approved"), ("Cal Moss", "new")):
        await outreach.candidate(session, setup, name=name, stage=stage)
    await session.commit()
    sign_in(client, setup.user)
    _, first = await say(client, "What did I ask you earlier?", setup.search)
    assert first == "This is the first thing you've asked me in this thread."
    await say(client, "Never mention the salary range.", setup.search)
    _, recalled = await say(client, "What did I ask you earlier?", setup.search)
    assert 'Earlier you asked: "What did I ask you earlier?' in recalled
    # The counts come from the subject block the context carries, not from a tool.
    events, facts = await say(client, "How many people are in this search?", setup.search)
    assert facts == "There are 3 people in this search: 1 approved, 2 new."
    assert [e for e in events if e.event == "tool"] == []


async def test_pausing_a_person_by_name_in_a_search_pauses_only_them(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser, llm: FakeLLM
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, name="Priya Raman", stage="contacted")
    sign_in(client, setup.user)

    _, text = await say(client, "pause Priya", setup.search)
    assert text == "Paused Priya. Nothing goes to them until you resume them."
    await session.refresh(c)
    await session.refresh(setup.search)
    assert c.paused_at is not None
    assert setup.search.status == "running"

    _, text = await say(client, "resume Priya", setup.search)
    assert text.startswith("Resumed Priya.")
    await session.refresh(c)
    assert c.paused_at is None
