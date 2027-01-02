from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, searches, signals
from app.demo import payments_brief
from app.shapes import NextStep
from app.signals import RecordingClient
from app.tables import Activity, Message, Person, Search
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def _move(
    client: AsyncClient, search_id: object, verb: str, **body: object
) -> tuple[int, dict[str, object]]:
    """Start from the plan card, or pause, resume or close from the search header, as the app
    does."""
    if verb == "start":
        r = await client.post("/api/act", json={"verb": "start", "ref": f"plan:search:{search_id}"})
        if r.status_code == 200:
            r = await client.get(f"/api/searches/{search_id}")
    else:
        r = await client.post(
            f"/api/searches/{search_id}/{verb}", json=body if verb == "close" else None
        )
    out: dict[str, object] = r.json()
    return r.status_code, out


async def test_create_list_read_and_close(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    assert (await client.get("/api/searches")).json() == []

    r = await client.post("/api/searches", json={})
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["title"] == "New search"
    assert created["status"] == "draft"
    assert created["brief"]["line"]["value"] == 80
    assert created["rules"] == {
        "autonomy": None,
        "target": None,
        "sequence": None,
        "answers": None,
        "handoff": None,
        "credits": None,
    }
    assert created["effective"]["autonomy"] == "intros"
    assert created["pipeline"]["found"] == 0
    assert created["next_step"] is None

    r = await client.post("/api/searches", json={"title": "  Senior payments engineer "})
    second = r.json()
    assert second["title"] == "Senior payments engineer"

    listed = (await client.get("/api/searches")).json()
    assert [s["id"] for s in listed] == [second["id"], created["id"]]
    assert listed[0] == {
        "id": second["id"],
        "title": "Senior payments engineer",
        "status": "draft",
        "needs": 0,
        "status_line": "Draft · press Start when the plan is ready",
    }

    status, body = await _move(client, created["id"], "close", reason="filled")
    assert (status, body["status"], body["closed_reason"]) == (200, "closed", "filled")
    r = await client.get(f"/api/searches/{created['id']}")
    assert r.json()["status"] == "closed"
    assert r.json()["closed_at"] is not None

    bad = await client.post(f"/api/searches/{second['id']}/close", json={"reason": "archived"})
    assert bad.status_code == 422


async def test_unknown_search_is_404(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user())
    r = await client.get("/api/searches/0193f0e4-0000-7000-8000-000000000000")
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "not_found"
    assert (await client.get("/api/searches/not-a-uuid")).status_code == 422


async def test_needs_counts_open_decisions_per_search(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    proposed = await outreach.candidate(session, setup, name="Maya Okafor", stage="new")
    drafted = await outreach.candidate(session, setup, name="Daniel Reyes")

    await decisions.ask(
        session,
        user_id=setup.user.id,
        kind="person",
        workflow_id=signals.search_workflow(setup.search.id),
        key=f"person:{proposed.id}",
        search_id=setup.search.id,
        candidate_id=proposed.id,
    )
    m = await outreach.message(session, setup, drafted)
    await decisions.ask(
        session,
        user_id=setup.user.id,
        kind="message",
        workflow_id=signals.candidate_workflow(drafted.id),
        key="message:step:0",
        search_id=setup.search.id,
        candidate_id=drafted.id,
        message_id=m.id,
    )
    await session.commit()
    [row] = (await client.get("/api/searches")).json()
    assert row["needs"] == 2
    one = (await client.get(f"/api/searches/{setup.search.id}")).json()
    assert one["pipeline"] == {
        "found": 2,
        "approved": 1,
        "contacted": 0,
        "replied": 0,
        "interested": 0,
        "handed_off": 0,
        "skipped": 0,
        "declined": 0,
        "bounced": 0,
        "in_outreach": 1,
    }
    assert one["status_line"] == "Running · 1 in outreach · 2 waiting for you"
    assert one["next_step"] is None  # waiting on the recruiter has no time


async def test_start_runs_the_checks(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """Start on the plan card refuses an empty brief with what's missing, and starts a ready
    one."""
    user = await make_user()
    sign_in(client, user)
    empty = (await client.post("/api/searches", json={})).json()
    status, body = await _move(client, empty["id"], "start")
    assert status == 409
    assert "Add the job title." in str(body["detail"])

    ready = Search(user_id=user.id, title="Ready", brief=payments_brief())
    session.add(ready)
    await session.commit()
    status, body = await _move(client, ready.id, "start")
    assert status == 200, body
    assert body["status"] == "running"
    assert body["started_at"] is not None
    started = await session.scalar(
        select(Activity).where(Activity.verb == "search.started", Activity.search_id == ready.id)
    )
    assert started is not None
    assert started.actor == "you"

    # Already running: Start is refused and nothing changes.
    status, body = await _move(client, ready.id, "start")
    assert status == 409
    assert "already running" in str(body["detail"])


async def test_pause_resume_and_close(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    await outreach.candidate(session, setup, stage="contacted")
    waiting = await outreach.candidate(session, setup, name="Leah Park", stage="new")
    search_id = setup.search.id
    status, body = await _move(client, search_id, "pause")
    assert (status, body["status"]) == (200, "paused")
    status, body = await _move(client, search_id, "resume")
    assert (status, body["status"]) == (200, "running")
    status, body = await _move(client, search_id, "close")
    assert (status, body["status"], body["closed_reason"]) == (200, "closed", "cancelled")
    verbs = (
        await session.scalars(
            select(Activity.verb).where(Activity.search_id == search_id).order_by(Activity.id)
        )
    ).all()
    assert verbs == ["search.paused", "search.resumed", "search.closed"]
    # Never contacted and in no other open search: the retention clock starts.
    person = await session.get(Person, waiting.person_id)
    assert person is not None
    await session.refresh(person)
    assert person.delete_after is not None


async def test_moves_that_skip_a_check_are_refused(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    running = Search(user_id=user.id, title="Running", brief=payments_brief(), status="running")
    closed = Search(user_id=user.id, title="Closed", status="closed", closed_reason="filled")
    draft = Search(user_id=user.id, title="Draft")
    session.add_all([running, closed, draft])
    await session.commit()
    status, body = await _move(client, running.id, "resume")
    assert (status, body["status"]) == (200, "running")
    status, _ = await _move(client, draft.id, "pause")
    assert status == 409
    for verb in ("start", "pause", "resume"):
        status, body = await _move(client, closed.id, verb)
        assert status == 409, verb
        assert "This search is closed." in str(body["detail"]), verb


async def test_rules_per_search(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    path = f"/api/searches/{setup.search.id}"
    r = await client.patch(path, json={"rules": {"autonomy": "autopilot", "target": 8}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rules"]["autonomy"] == "autopilot"
    assert body["rules"]["target"] == 8
    assert body["effective"]["autonomy"] == "autopilot"
    # The recruiter's account settings still apply.
    assert body["effective"]["daily_limit"] == 40
    [signal] = sent.named("rules_changed")
    assert signal.workflow_id == f"search:{setup.search.id}"

    r = await client.patch(path, json={"rules": {"autonomy": None}})
    assert r.json()["rules"]["autonomy"] is None
    assert r.json()["effective"]["autonomy"] == "everything"

    r = await client.patch(path, json={"rules": {"daily_limit": 100}})
    assert r.status_code == 422
    assert "Ground rules" in r.json()["detail"]["message"]
    r = await client.patch(path, json={"rules": {"target": 0}})
    assert r.status_code == 422
    changed = (
        await session.scalars(select(Activity).where(Activity.verb == "rules.changed"))
    ).all()
    assert [c.data["fields"] for c in changed] == [["autonomy", "target"], ["autonomy"]]


async def _status_of(session: AsyncSession, m: Message) -> str | None:
    found: str | None = await session.scalar(select(Message.status).where(Message.id == m.id))
    return found


async def test_tightening_a_searchs_rules_puts_what_went_alone_back_for_review(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    c = await outreach.candidate(session, setup, stage="contacted")
    follow_up = await outreach.message(session, setup, c, status="approved", key="step:1")
    question = await outreach.reply(session, setup, c, intent="question")
    answer = await outreach.message(
        session, setup, c, status="approved", key=f"answer:{question.id}"
    )
    sign_in(client, setup.user)
    path = f"/api/searches/{setup.search.id}"

    r = await client.patch(path, json={"rules": {"answers": ["not_now"]}})
    assert r.status_code == 200, r.text
    await session.refresh(answer)
    assert answer.status == "draft"
    assert await _status_of(session, follow_up) == "approved"

    r = await client.patch(path, json={"rules": {"autonomy": "everything"}})
    assert r.status_code == 200, r.text
    assert await _status_of(session, follow_up) == "draft"
    for m in (answer, follow_up):
        assert await decisions.open_one(
            session, user_id=setup.user.id, kind="message", message_id=m.id
        )
    assert [s.args for s in sent.named("edit")] == [
        {"message_id": str(answer.id)},
        {"message_id": str(follow_up.id)},
    ]


async def test_starting_from_the_plan_then_pausing_resuming_and_closing(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = Search(user_id=user.id, title="Ready", brief=payments_brief())
    session.add(search)
    await session.commit()
    url = f"/api/searches/{search.id}"

    refused = await client.post(f"{url}/resume")
    assert refused.status_code == 409
    assert refused.json()["detail"]["message"] == "Only a paused search can be resumed."
    start = {"verb": "start", "ref": f"plan:search:{search.id}"}
    r = await client.post("/api/act", json=start)
    assert r.status_code == 200, r.text
    assert (await client.get(url)).json()["status_line"] == "Running · 0 in outreach"
    r = await client.post(f"{url}/pause")
    assert r.json()["status"] == "paused"
    assert r.json()["status_line"] == "Paused · 0 in outreach"
    assert (await client.post(f"{url}/resume")).json()["status"] == "running"
    r = await client.post(f"{url}/close", json={"reason": "filled"})
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["status_line"]) == ("closed", "Closed, filled")
    assert (await client.post("/api/act", json=start)).status_code == 409


async def test_the_status_line_names_the_next_send(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="contacted")
    maya.next_step = NextStep(
        kind="send", label="Follow-up", at=datetime.now(UTC) + timedelta(days=1)
    )
    await session.commit()
    one = (await client.get(f"/api/searches/{setup.search.id}")).json()
    assert one["status_line"].startswith("Running · 1 in outreach · next send tomorrow ")
    [row] = (await client.get("/api/searches")).json()
    assert row["status_line"] == one["status_line"]


async def test_renaming_a_step_keeps_what_waits_for_it_and_a_new_channel_cancels_it(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """A label is only a name: an approved follow-up and a draft both stay as they are. Moving
    the step to LinkedIn cancels them, since neither was written for that channel."""
    setup = await outreach.ready(session, make_user)
    maya = await outreach.candidate(session, setup, stage="contacted")
    sam = await outreach.candidate(
        session, setup, name="Sam Reyes", stage="contacted", company="Orbit"
    )
    approved = await outreach.message(session, setup, maya, status="approved", key="step:1")
    draft = await outreach.message(session, setup, sam, status="draft", key="step:1")
    intro, follow_up = outreach.SEQUENCE
    renamed = follow_up.model_copy(update={"label": "Check-in"})
    await searches.set_rules(session, setup.search, {"sequence": [intro, renamed]}, actor="you")
    await session.commit()
    await session.refresh(approved)
    await session.refresh(draft)
    assert (approved.status, draft.status) == ("approved", "draft")

    moved = renamed.model_copy(update={"channel": "linkedin"})
    await searches.set_rules(session, setup.search, {"sequence": [intro, moved]}, actor="you")
    await session.commit()
    await session.refresh(approved)
    await session.refresh(draft)
    assert (approved.status, draft.status) == ("cancelled", "cancelled")


async def test_a_follow_up_taken_out_of_the_sequence_stops_waiting_for_you_at_once(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """The follow-up waits for approval, so the person's next step is "Waiting for you". Taking
    the step out cancels it and clears that line in the same change, so the person sheet never
    shows a wait for a draft that's gone, even before their workflow looks again."""
    setup = await outreach.ready(session, make_user, autonomy="everything")
    c = await outreach.candidate(session, setup, stage="contacted")
    draft = await outreach.message(session, setup, c, status="draft", key="step:1")
    await decisions.ask(
        session,
        user_id=setup.user.id,
        kind="message",
        workflow_id=signals.candidate_workflow(c.id),
        key="message:step:1:1",
        search_id=setup.search.id,
        candidate_id=c.id,
        message_id=draft.id,
    )
    await session.commit()
    await session.refresh(c)
    assert c.next_step is not None
    assert c.next_step.kind == "wait_you"

    intro, _ = outreach.SEQUENCE
    await searches.set_rules(session, setup.search, {"sequence": [intro]}, actor="you")
    await session.commit()
    await session.refresh(draft)
    await session.refresh(c)
    assert draft.status == "cancelled"
    assert c.next_step == NextStep(kind="none")
