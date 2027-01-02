"""The agents' work outside chat, on the scripted FakeLLM and the fake providers: a sourcing
round, drafting a step, reading a reply, and importing people in chat."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, searches, sending
from app.activities import search as search_acts
from app.activity import record, tokens_today
from app.agents import credits, scorer, work
from app.agents.fake import FakeLLM
from app.agents.roles import PLANNER
from app.db import get_sessionmaker
from app.providers import fake_people
from app.providers.fake_outreach import FakeGmail
from app.shapes import Verdict
from app.signals import RecordingClient
from app.tables import Activity, Candidate, Decision, Message, Person, Search, Turn, User
from app.workflows import search as search_workflow
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import run_tool, send, sign_in


async def test_a_sourcing_round_finds_scores_and_proposes(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    fake_people.set_mode(setup.user.id, "on")
    turn_id = await work.source_round(setup.search.id, llm=FakeLLM())
    assert turn_id is not None
    found = (await session.scalars(select(Candidate))).all()
    assert found
    assert all(c.fit is not None for c in found)
    people = (await session.scalars(select(Person))).all()
    assert all(p.origin.kind in ("pdl", "apollo") for p in people)
    assert all(p.delete_after is not None for p in people)
    proposed = await session.scalar(
        select(func.count()).select_from(Decision).where(Decision.kind == "person")
    )
    line = 80
    assert proposed == sum(1 for c in found if (c.fit or 0) >= line)
    turn = await session.get(Turn, turn_id)
    assert turn is not None
    assert turn.speaker == "parley"
    assert [c.type for c in turn.cards] == ["people"]
    finished = await session.scalar(select(Activity).where(Activity.verb == "run.finished"))
    assert finished is not None
    assert finished.data["role"] == "sourcer"


async def test_a_search_that_finds_only_people_below_the_line_says_so(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    fake_people.set_mode(setup.user.id, "on")
    rubric = [{"line": "Mainframe COBOL", "detail": "", "weight": 100}]
    await searches.edit_section(session, setup.search, "rubric", rubric, by="you")
    await session.commit()
    turn_id = await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:0")
    found = await session.scalar(select(func.count()).select_from(Candidate))
    assert turn_id is not None
    turn = await session.get(Turn, turn_id)
    assert turn is not None
    assert (
        turn.body
        == f"Scored {found} new people for {setup.search.title}. Nobody reached your line."
    )
    assert turn.cards == []


async def test_a_round_that_finds_no_one_says_so_once_per_plan(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    fake_people.set_mode(setup.user.id, "on")
    # A role in Halifax only: a remote one would search every city.
    criteria = setup.search.brief.criteria.value.model_copy(update={"locations": ["Halifax"]})
    role = setup.search.brief.role.value.model_copy(update={"location": "Halifax, NS"})
    await searches.edit_section(session, setup.search, "role", role.model_dump(), by="you")
    await searches.edit_section(session, setup.search, "criteria", criteria.model_dump(), by="you")
    await session.commit()
    first = await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:1")
    again = await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:2")
    assert first is not None
    assert again == first
    turn = await session.get(Turn, first)
    assert turn is not None
    assert turn.body.startswith("People Data Labs found no one who matches this plan.")
    assert await session.scalar(select(func.count()).select_from(Candidate)) == 0

    # Once the plan changes, a round that still finds nobody says so again.
    await searches.edit_section(
        session,
        setup.search,
        "criteria",
        {**criteria.model_dump(), "locations": ["Regina"]},
        by="you",
    )
    await session.commit()
    third = await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:3")
    assert third not in (None, first)


async def test_a_round_while_pdl_has_no_credits_says_so_once_and_asks_nothing(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    fake_people.set_mode(setup.user.id, "out-of-credits")
    first = await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:1")
    again = await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:2")
    assert first is not None
    assert again == first
    turn = await session.get(Turn, first)
    assert turn is not None
    assert turn.body.startswith("People Data Labs has no credits left on Parley's account")
    assert await session.scalar(select(func.count()).select_from(Decision)) == 0
    assert await credits.spent(session, setup.search.id) == 0


async def test_a_paused_search_isnt_sourced(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    fake_people.set_mode(setup.user.id, "on")
    setup.search.status = "paused"
    await session.commit()
    assert await work.source_round(setup.search.id, llm=FakeLLM()) is None
    assert await session.scalar(select(func.count()).select_from(Candidate)) == 0


async def imported(session: AsyncSession, setup: outreach.Setup, n: int) -> None:
    """`n` people an import added to the search and left unscored."""
    for i in range(n):
        await outreach.candidate(
            session,
            setup,
            name=f"Person Number{i}",
            stage="new",
            company=f"Company {i}",
            verified=None,
            verdicts=[],
        )


async def test_a_round_scores_everyone_an_import_left_waiting(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    await imported(session, setup, 60)
    await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:1")
    waiting = await session.scalar(
        select(func.count()).select_from(Candidate).where(Candidate.fit.is_(None))
    )
    assert waiting == 0


async def test_scoring_an_import_over_two_rounds_never_searches_people_data_labs(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user)
    fake_people.set_mode(setup.user.id, "on")
    await imported(session, setup, 60)
    # Out of scoring time after one batch, so the round asks for another to score the rest.
    monkeypatch.setattr(work, "SCORING_TIME", timedelta(0))
    await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:0")
    await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:1")

    assert await credits.spent(session, setup.search.id) == 0
    people = (await session.scalars(select(Person))).all()
    assert len(people) == 60
    assert (
        await session.scalar(
            select(func.count()).select_from(Candidate).where(Candidate.fit.is_(None))
        )
        == 60 - 2 * scorer.BATCH
    )


async def test_find_more_searches_even_with_an_import_waiting(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    fake_people.set_mode(setup.user.id, "on")
    await imported(session, setup, 30)
    _, _, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "find_more",
        {"search_id": str(setup.search.id), "hints": []},
        role=PLANNER,
    )
    assert not failed
    await session.commit()
    await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:0")
    assert await credits.spent(session, setup.search.id) > 0

    # That ask is answered: the next round only scores.
    spent = await credits.spent(session, setup.search.id)
    await imported_more(session, setup)
    await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:1")
    assert await credits.spent(session, setup.search.id) == spent


async def test_find_more_asked_while_an_import_is_scored_searches_next_round(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user)
    fake_people.set_mode(setup.user.id, "on")
    await imported(session, setup, 60)

    async def ask(other: AsyncSession, search: Search) -> None:
        await record(
            other,
            user_id=search.user_id,
            actor="parley",
            verb="search.find_more",
            search_id=search.id,
            data={"hints": []},
        )

    # The recruiter clicks Find more after the first batch, while the rest are still scored.
    in_another_tab(monkeypatch, work, "_run", ask)
    await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:0")
    assert await credits.spent(session, setup.search.id) == 0

    await imported_more(session, setup)
    await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:1")
    assert await credits.spent(session, setup.search.id) > 0


async def imported_more(session: AsyncSession, setup: outreach.Setup) -> None:
    for i in range(scorer.BATCH):
        await outreach.candidate(
            session,
            setup,
            name=f"Later Person{i}",
            stage="new",
            company=f"Later Company {i}",
            verified=None,
            verdicts=[],
        )


def test_a_round_stops_scoring_with_time_left_for_a_batch_before_its_timeout() -> None:
    margin = search_workflow.ROUND - work.SCORING_TIME
    assert margin >= timedelta(minutes=5)


def in_another_tab(
    monkeypatch: pytest.MonkeyPatch,
    module: object,
    name: str,
    change: Callable[[AsyncSession, Search], Awaitable[None]],
) -> list[int]:
    """Wraps `module.name` so that, once its first call returns, `change` runs on the round's
    search in another session, as the recruiter would in another tab. Returns a list that
    counts the calls."""
    calls: list[int] = []
    real = getattr(module, name)

    async def wrapped(*args: object, **kwargs: object) -> object:
        out = await real(*args, **kwargs)
        calls.append(1)
        if len(calls) == 1:
            async with get_sessionmaker()() as other:
                search = await other.scalar(select(Search))
                assert search is not None
                await change(other, search)
                await other.commit()
        return out

    monkeypatch.setattr(module, name, wrapped)
    return calls


async def raise_line(other: AsyncSession, search: Search) -> None:
    await searches.edit_section(other, search, "line", 97, by="you")


async def test_raising_the_line_while_an_import_is_scored_leaves_nobody_under_it_in_needs_you(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user)
    await searches.edit_section(session, setup.search, "line", 60, by="you")
    await session.commit()
    await imported(session, setup, 60)

    # The line goes up while the first batch is with the model.
    in_another_tab(monkeypatch, scorer, "score_all", raise_line)
    await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:0")

    fits = (await session.scalars(select(Candidate.fit))).all()
    assert len(fits) == 60
    assert all(fit is not None and 60 <= fit < 97 for fit in fits)
    assert (
        await session.scalar(
            select(func.count())
            .select_from(Decision)
            .where(Decision.kind == "person", Decision.status == "open")
        )
        == 0
    )


async def test_on_autopilot_nobody_under_a_line_raised_mid_round_is_approved(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    await searches.edit_section(session, setup.search, "line", 60, by="you")
    await session.commit()
    await imported(session, setup, 30)

    in_another_tab(monkeypatch, scorer, "score_all", raise_line)
    await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:0")

    stages = (await session.scalars(select(Candidate.stage))).all()
    assert stages == ["new"] * 30


@pytest.mark.parametrize("what", ["search", "account"])
async def test_pausing_while_an_import_is_scored_stops_the_round(
    session: AsyncSession, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch, what: str
) -> None:
    setup = await outreach.ready(session, make_user)
    await imported(session, setup, 60)

    async def pause(other: AsyncSession, search: Search) -> None:
        if what == "search":
            await searches.pause(other, search, actor="you")
            return
        user = await other.get(User, search.user_id)
        assert user is not None
        user.paused_at = datetime.now(UTC)

    runs = in_another_tab(monkeypatch, work, "_run", pause)
    await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:0")

    assert len(runs) == 1
    assert (
        await session.scalar(
            select(func.count()).select_from(Candidate).where(Candidate.fit.is_(None))
        )
        == 60 - scorer.BATCH
    )


async def test_a_rescore_withdraws_asks_left_under_the_current_line(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    # Everything met but the location: a fit of 85.
    verdicts = [*outreach.VERDICTS[:3], Verdict(line="Location fit", result="missed", evidence="")]
    c = await outreach.candidate(session, setup, stage="new", verdicts=verdicts)
    assert c.fit == 85
    person = await outreach.person_of(session, c)
    assert await candidates.propose(session, setup.user, setup.search, c, person) == "asked"
    # An ask a round made just as the line went up, after the edit's own clean-up ran.
    brief = setup.search.brief
    setup.search.brief = brief.model_copy(
        update={"line": brief.line.model_copy(update={"value": 97})}
    )
    await session.commit()

    assert await search_acts.rescore(str(setup.search.id)) == 0
    d = await session.scalar(select(Decision).where(Decision.candidate_id == c.id))
    assert d is not None
    await session.refresh(d)
    assert d.status == "withdrawn"


async def test_writing_a_step_drafts_it_and_asks(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup)
    message_id = await work.write_step(c.id, llm=FakeLLM())
    assert message_id is not None
    m = await session.get(Message, message_id)
    assert m is not None
    assert m.key == "step:0"
    assert m.status == "draft"
    assert m.author == "parley"
    d = await session.scalar(select(Decision))
    assert d is not None
    assert d.kind == "message"
    assert d.message_id == message_id
    # Run again (a retried activity), it returns the same draft and writes nothing new.
    assert await work.write_step(c.id, llm=FakeLLM()) == message_id
    assert await session.scalar(select(func.count()).select_from(Message)) == 1
    assert await session.scalar(select(func.count()).select_from(Decision)) == 1


async def test_with_no_email_the_writer_writes_on_linkedin(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(
        session, setup, name="Owen Grant", company="Stealth Startup", email=None
    )
    message_id = await work.write_step(c.id, llm=FakeLLM())
    m = await session.get(Message, message_id)
    assert m is not None
    assert m.channel == "linkedin"


async def test_reading_a_question_drafts_an_answer_and_asks(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="replied")
    await outreach.message(session, setup, c, status="sent", thread_id="t-1")
    reply = await outreach.reply(session, setup, c, body="What does on-call look like?")
    outcome = await work.read_reply(reply.id, llm=FakeLLM())
    assert outcome == "asked"
    await session.refresh(reply)
    assert reply.intent == "question"
    d = await session.scalar(select(Decision).where(Decision.kind == "reply"))
    assert d is not None
    assert d.payload["reply_id"] == str(reply.id)
    answer = await session.get(Message, d.message_id)
    assert answer is not None
    assert answer.key == f"answer:{reply.id}"


async def test_reading_an_opt_out_stops_everything(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="replied")
    reply = await outreach.reply(session, setup, c, body="Please take me off your list.")
    assert await work.read_reply(reply.id, llm=FakeLLM()) == "opted_out"
    person = await outreach.person_of(session, c)
    await session.refresh(person)
    assert person.do_not_contact == "opted_out"
    assert [s.name for s in sent.sent] == ["stop"]


async def test_reading_a_reply_counts_against_the_day(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="replied")
    reply = await outreach.reply(session, setup, c, body="Please take me off your list.")
    llm = FakeLLM()
    assert await work.read_reply(reply.id, llm=llm) == "opted_out"
    assert llm.structured_calls == [("classify", "low")]
    # No run follows an opt-out: the reading's own ledger row carries what it cost.
    tz = setup.user.rules.quiet_hours.tz
    assert await tokens_today(session, setup.user.id, tz) > 0


async def test_importing_a_pasted_profile_in_chat(
    client: object, make_user: MakeUser, session: AsyncSession, llm: FakeLLM
) -> None:
    assert isinstance(client, AsyncClient)
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    profile = (
        "Priya Natarajan\nBackend Lead, Fintech at Coastline\nVancouver, British Columbia\n"
        "https://www.linkedin.com/in/priya-natarajan\n\nExperience\nBackend Lead\nCoastline\n"
        "Jan 2020 - Present\n"
    )
    r, events = await send(client, profile, search_id=str(setup.search.id))
    assert r.status_code == 200
    assert [e.data["type"] for e in events if e.event == "card"] == ["people"]
    [person] = (await session.scalars(select(Person))).all()
    assert person.linkedin == "https://www.linkedin.com/in/priya-natarajan"
    [c] = (await session.scalars(select(Candidate))).all()
    assert c.fit is not None


async def test_a_personal_only_address_is_imported_verified_and_sent_to(
    client: object, make_user: MakeUser, session: AsyncSession, llm: FakeLLM
) -> None:
    assert isinstance(client, AsyncClient)
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    sign_in(client, setup.user)
    profile = (
        "Priya Natarajan\nBackend Lead, Fintech at Coastline\nVancouver, British Columbia\n"
        "https://www.linkedin.com/in/priya-natarajan\npriya.natarajan@gmail.com\n\n"
        "Experience\nBackend Lead\nCoastline\nJan 2020 - Present\n"
    )
    r, _ = await send(client, profile, search_id=str(setup.search.id))
    assert r.status_code == 200
    [person] = (await session.scalars(select(Person))).all()
    address = outreach.email_of(person)
    assert (address.email, address.kind, address.status) == (
        "priya.natarajan@gmail.com",
        "personal",
        "unknown",
    )
    [c] = (await session.scalars(select(Candidate))).all()
    c.stage = "approved"
    await session.commit()

    message_id = await work.write_step(c.id, llm=FakeLLM())
    session.expire_all()
    m = await session.get(Message, message_id)
    assert m is not None
    assert (m.channel, m.status) == ("email", "approved")
    await session.refresh(person)
    address = outreach.email_of(person)
    assert address.status == "verified"
    assert address.checked_at is not None

    m.due_at = None
    await session.commit()
    out = await sending.send_now(session, m.id)
    assert out.outcome == "ready", out.check
    [email] = FakeGmail.sent
    assert email.to == "Priya Natarajan <priya.natarajan@gmail.com>"
    assert "unsubscribe here:" in email.text
