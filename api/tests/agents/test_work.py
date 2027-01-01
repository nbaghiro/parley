"""The agents' work outside chat, on the scripted FakeLLM and the fake providers: a sourcing
round, drafting a step, reading a reply, and importing people in chat."""

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import sending
from app.activity import tokens_today
from app.agents import work
from app.agents.fake import FakeLLM
from app.providers import fake_people
from app.providers.fake_outreach import FakeGmail
from app.signals import RecordingClient
from app.tables import Activity, Candidate, Decision, Message, Person, Turn
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import send, sign_in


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


async def test_a_paused_search_isnt_sourced(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    fake_people.set_mode(setup.user.id, "on")
    setup.search.status = "paused"
    await session.commit()
    assert await work.source_round(setup.search.id, llm=FakeLLM()) is None
    assert await session.scalar(select(func.count()).select_from(Candidate)) == 0


async def test_a_round_scores_everyone_an_import_left_waiting(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    for n in range(60):
        await outreach.candidate(
            session,
            setup,
            name=f"Person Number{n}",
            stage="new",
            company=f"Company {n}",
            verified=None,
            verdicts=[],
        )
    await work.source_round(setup.search.id, llm=FakeLLM(), key="round:test:1")
    waiting = await session.scalar(
        select(func.count()).select_from(Candidate).where(Candidate.fit.is_(None))
    )
    assert waiting == 0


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
