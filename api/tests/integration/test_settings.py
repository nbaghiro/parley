import asyncio
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import cards, decisions, signals
from app.agents import credits
from app.shapes import Origin, SearchRules
from app.signals import RecordingClient, Signal
from app.tables import Activity, Candidate, Message, Person, Search, User
from app.temporal import Bounded
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import card, resolve, sign_in


async def test_read_and_replace_rules(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    rules = (await client.get("/api/settings")).json()
    assert rules["autonomy"] == "intros"
    assert rules["quiet_hours"] == {"from": "19:00", "to": "08:00", "tz": "America/Toronto"}

    rules["daily_limit"] = 25
    rules["quiet_hours"]["from"] = "18:30"
    r = await client.put("/api/settings", json=rules)
    assert r.status_code == 200, r.text
    assert r.json()["daily_limit"] == 25

    again = (await client.get("/api/settings")).json()
    assert again == rules
    assert (await client.get("/api/me")).json()["rules"] == rules

    [entry] = await session.scalars(select(Activity).where(Activity.verb == "rules.changed"))
    assert entry.data == {"fields": ["daily_limit", "quiet_hours"]}
    assert entry.search_id is None


async def test_a_save_changes_only_the_fields_it_sends(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    r = await client.put("/api/settings", json={"daily_limit": 12})
    assert r.status_code == 200, r.text
    footer = {"name": "Rae Chen", "address": "100 King St W, Toronto ON"}
    r = await client.put("/api/settings", json={"footer": footer, "brief_at": "06:30"})
    assert r.status_code == 200, r.text

    rules = (await client.get("/api/settings")).json()
    assert rules["daily_limit"] == 12
    assert rules["footer"] == footer
    assert rules["brief_at"] == "06:30"
    assert rules["quiet_hours"] == {"from": "19:00", "to": "08:00", "tz": "America/Toronto"}
    entries = await session.scalars(
        select(Activity).where(Activity.verb == "rules.changed").order_by(Activity.created_at)
    )
    assert [e.data for e in entries] == [
        {"fields": ["daily_limit"]},
        {"fields": ["brief_at", "footer"]},
    ]


async def test_bad_rules_are_refused(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    rules = (await client.get("/api/settings")).json()
    for change in (
        {"daily_limit": -1},
        {"brief_at": "noon"},
        {"autonomy": "never"},
        {"approval": "every_message"},
        {"exclude": {"companies": [""]}},
    ):
        r = await client.put("/api/settings", json={**rules, **change})
        assert r.status_code == 422, change


async def test_a_default_searches_inherit_tells_their_workflows(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    user = await make_user()
    sign_in(client, user)
    running = Search(user_id=user.id, title="Running", status="running")
    closed = Search(user_id=user.id, title="Closed", status="closed", closed_reason="filled")
    session.add_all([running, closed])
    await session.commit()
    rules = (await client.get("/api/settings")).json()
    rules["daily_limit"] = 10
    await client.put("/api/settings", json=rules)
    assert sent.named("rules_changed") == []
    rules["autonomy"] = "autopilot"
    await client.put("/api/settings", json=rules)
    [signal] = sent.named("rules_changed")
    assert signal.workflow_id == f"search:{running.id}"


async def test_pause_everything(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    r = await client.post("/api/settings/pause")
    assert r.status_code == 200
    assert r.json()["paused_at"] is not None
    assert (await client.get("/api/settings/usage")).json()["paused"] is True
    assert (await client.get("/api/me")).json()["user"]["paused_at"] is not None
    r = await client.post("/api/settings/resume")
    assert r.json()["paused_at"] is None
    words = (await client.get("/api/activity")).json()["entries"]
    assert [e["text"] for e in words] == ["Resumed everything", "Paused everything"]


class _SlowTemporal:
    """Temporal up but slow: each send takes a second, then reaches `to`."""

    def __init__(self, to: RecordingClient) -> None:
        self.to = to

    async def send(self, signal: Signal) -> None:
        await asyncio.sleep(1)
        await self.to.send(signal)


async def test_resume_everything_answers_at_the_deadline_and_still_tells_everyone(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    """While Temporal is slow, Resume everything for 20 people in outreach answers within the
    request's deadline, and every search and person still hears `resume` afterwards."""
    user = await make_user()
    sign_in(client, user)
    search = Search(user_id=user.id, title="Running", status="running")
    session.add(search)
    await session.flush()
    for n in range(20):
        person = Person(
            user_id=user.id,
            name=f"Person {n}",
            emails=[outreach.address(user, f"p{n}@x.co")],
            origin=Origin(kind="paste", fetched_at=datetime.now(UTC)),
        )
        session.add(person)
        await session.flush()
        session.add(
            Candidate(user_id=user.id, search_id=search.id, person_id=person.id, stage="contacted")
        )
    await session.commit()
    assert (await client.post("/api/settings/pause")).status_code == 200

    bounded = Bounded(_SlowTemporal(sent), timedelta(seconds=0.5))
    signals.use_client(bounded)
    began = asyncio.get_running_loop().time()
    r = await client.post("/api/settings/resume")
    assert r.status_code == 200, r.text
    assert asyncio.get_running_loop().time() - began < 3
    assert sent.named("resume") == []

    await bounded.drain(timedelta(seconds=10))
    told = {s.workflow_id for s in sent.named("resume")}
    assert len(told) == 21
    assert f"search:{search.id}" in told


async def _held_send(session: AsyncSession, user: User) -> tuple[Search, Candidate]:
    """A running search with one approved person whose approved intro hasn't gone yet."""
    search = Search(user_id=user.id, title="Running", status="running")
    person = Person(
        user_id=user.id,
        name="Priya",
        emails=[outreach.address(user, "priya@x.co")],
        origin=Origin(kind="paste", fetched_at=datetime.now(UTC)),
    )
    session.add_all([search, person])
    await session.flush()
    candidate = Candidate(
        user_id=user.id, search_id=search.id, person_id=person.id, stage="approved"
    )
    session.add(candidate)
    await session.flush()
    session.add(
        Message(
            user_id=user.id,
            candidate_id=candidate.id,
            channel="email",
            direction="out",
            key="step:0",
            author="parley",
            status="approved",
            body="Hello",
            # Held until quiet hours end.
            due_at=datetime.now(UTC) + timedelta(hours=3),
        )
    )
    await session.commit()
    return search, candidate


async def test_changing_the_mailbox_limits_wakes_held_sends(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    user = await make_user()
    sign_in(client, user)
    _, candidate = await _held_send(session, user)
    rules = (await client.get("/api/settings")).json()
    rules["brief_at"] = "06:30"
    await client.put("/api/settings", json=rules)
    assert sent.named("rules_changed") == []
    rules["quiet_hours"] = {"from": "00:00", "to": "00:00", "tz": "America/Toronto"}
    await client.put("/api/settings", json=rules)
    [signal] = sent.named("rules_changed")
    assert signal.workflow_id == f"candidate:{candidate.id}"


async def test_ending_quiet_hours_brings_an_intro_approved_in_them_forward(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    """Approved in quiet hours, the intro waits for them to end. Ending them in Ground rules
    moves it to now and wakes its workflow."""
    quiet, _ = outreach.quiet_now()
    setup = await outreach.ready(session, make_user, quiet_hours=quiet)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, c)
    await cards.act(session, setup.user, "approve", f"draft:message:{m.id}", {})
    await session.commit()
    assert m.due_at is not None
    assert m.due_at > datetime.now(UTC) + timedelta(minutes=1)

    await _put(client, quiet_hours={"from": "00:00", "to": "00:00", "tz": "UTC"})
    await session.refresh(m)
    assert m.due_at is not None
    assert m.due_at <= datetime.now(UTC)
    [signal] = sent.named("rules_changed")
    assert signal.workflow_id == f"candidate:{c.id}"


async def test_resuming_everything_wakes_the_workflows(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    user = await make_user()
    sign_in(client, user)
    search, candidate = await _held_send(session, user)
    await client.post("/api/settings/pause")
    await client.post("/api/settings/resume")
    woken = {s.workflow_id for s in sent.named("resume")}
    assert woken == {f"search:{search.id}", f"candidate:{candidate.id}"}
    # Resuming when nothing is paused wakes nothing.
    await client.post("/api/settings/resume")
    assert len(sent.named("resume")) == 2


async def test_pausing_everything_reads_as_paused_on_each_search_and_person(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search, _ = await _held_send(session, user)
    await client.post("/api/settings/pause")
    [summary] = (await client.get("/api/searches")).json()
    one = (await client.get(f"/api/searches/{search.id}")).json()
    assert summary["status_line"].startswith("Paused · ")
    assert "next send" not in summary["status_line"]
    assert one["status_line"] == summary["status_line"]
    [row] = (await client.get("/api/people")).json()["people"]
    assert row["paused"] is True
    assert (await card(client, row["card_key"]))["paused"] is True

    await client.post("/api/settings/resume")
    [summary] = (await client.get("/api/searches")).json()
    assert summary["status_line"].startswith("Running · ")
    [row] = (await client.get("/api/people")).json()["people"]
    assert row["paused"] is False


async def test_pausing_a_search_reads_as_paused_on_each_of_its_people(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search, _ = await _held_send(session, user)
    assert (await client.post(f"/api/searches/{search.id}/pause")).status_code == 200
    [row] = (await client.get("/api/people")).json()["people"]
    assert row["paused"] is True
    assert (await card(client, row["card_key"]))["paused"] is True

    assert (await client.post(f"/api/searches/{search.id}/resume")).status_code == 200
    [row] = (await client.get("/api/people")).json()["people"]
    assert row["paused"] is False
    assert (await card(client, row["card_key"]))["paused"] is False


async def _put(client: AsyncClient, **changes: object) -> None:
    rules = (await client.get("/api/settings")).json()
    r = await client.put("/api/settings", json={**rules, **changes})
    assert r.status_code == 200, r.text


async def test_tightening_the_default_autonomy_puts_emails_approved_alone_back_for_review(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    alone = await outreach.candidate(session, setup)
    auto = await outreach.drafted(session, setup, alone)
    yours_c = await outreach.candidate(session, setup, name="Dan Ray", email="dan@x.example")
    yours = await outreach.message(session, setup, yours_c, status="draft")
    await cards.act(session, setup.user, "approve", f"draft:message:{yours.id}", {})
    own = Search(
        user_id=setup.user.id,
        title="Own rules",
        brief=setup.search.brief,
        status="running",
        rules=SearchRules(autonomy="autopilot"),
    )
    session.add(own)
    await session.commit()
    kept_c = await outreach.candidate(
        session, setup, name="Lee Wu", email="lee@x.example", search=own
    )
    kept = await outreach.message(session, setup, kept_c, status="approved")
    assert [auto.status, yours.status] == ["approved", "approved"]
    sign_in(client, setup.user)

    await _put(client, autonomy="everything")
    for m in (auto, yours, kept):
        await session.refresh(m)
    assert auto.status == "draft"
    asked = await decisions.open_one(
        session, user_id=setup.user.id, kind="message", message_id=auto.id
    )
    assert asked is not None
    await session.refresh(alone)
    assert alone.next_step is not None
    assert alone.next_step.decision_id == str(asked.id)
    assert [s.workflow_id for s in sent.named("edit")] == [f"candidate:{alone.id}"]
    # The recruiter approved this one, and the other search keeps its own autonomy.
    assert yours.status == "approved"
    assert kept.status == "approved"
    assert [s.workflow_id for s in sent.named("rules_changed")] == [f"search:{setup.search.id}"]

    # Loosening it again releases the draft, as the gate would have approved it alone.
    await _put(client, autonomy="autopilot")
    released = await session.scalar(select(Message.status).where(Message.id == auto.id))
    assert released == "approved"


async def test_dropping_an_intent_from_the_default_answers_puts_its_answer_back(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    c = await outreach.candidate(session, setup, stage="contacted")
    question = await outreach.reply(session, setup, c, intent="question")
    later = await outreach.reply(session, setup, c, body="Maybe in spring.", intent="not_now")
    asked = await outreach.message(
        session, setup, c, status="approved", key=f"answer:{question.id}"
    )
    waits = await outreach.message(session, setup, c, status="approved", key=f"answer:{later.id}")
    sign_in(client, setup.user)

    await _put(client, answers=["not_now", "opt_out"])
    await session.refresh(asked)
    await session.refresh(waits)
    assert asked.status == "draft"
    assert await decisions.open_one(
        session, user_id=setup.user.id, kind="message", message_id=asked.id
    )
    assert waits.status == "approved"
    assert [s.args for s in sent.named("edit")] == [{"message_id": str(asked.id)}]


async def test_raising_the_default_credits_withdraws_the_old_suggestion(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    waiting = await outreach.candidate(session, setup)
    own = Search(
        user_id=setup.user.id,
        title="Own allowance",
        brief=setup.search.brief,
        status="running",
        rules=SearchRules(credits=200),
    )
    session.add(own)
    await session.commit()
    old = await credits.ask_to_raise(session, setup.user, setup.search)
    theirs = await credits.ask_to_raise(session, setup.user, own)
    await session.commit()
    sign_in(client, setup.user)

    await _put(client, credits=5000)
    await session.refresh(old)
    await session.refresh(theirs)
    assert old.status == "withdrawn"
    assert theirs.status == "open"
    r = await resolve(client, old.id, "accept")
    assert r.status_code == 409
    await session.refresh(setup.search)
    user = await session.get(User, setup.user.id)
    assert user is not None
    await session.refresh(user)
    assert credits.allowance(user, setup.search) == 5000
    # Someone the old allowance left without an intro is tried again.
    assert [s.workflow_id for s in sent.named("CandidateWorkflow")] == [f"candidate:{waiting.id}"]

    await _put(client, credits=1000)
    assert len(sent.named("CandidateWorkflow")) == 1
