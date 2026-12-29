from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import decisions, signals
from app.demo import payments_brief
from app.shapes import NextStep
from app.signals import RecordingClient
from app.tables import Activity, Message, Person, Search
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def _status(
    client: AsyncClient, search_id: object, to: str, **extra: object
) -> tuple[int, dict[str, object]]:
    r = await client.patch(f"/api/searches/{search_id}", json={"status": to, **extra})
    body: dict[str, object] = r.json()
    return r.status_code, body


async def test_create_list_read_and_change_status(client: AsyncClient, make_user: MakeUser) -> None:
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

    status, body = await _status(client, created["id"], "closed", closed_reason="filled")
    assert (status, body["status"], body["closed_reason"]) == (200, "closed", "filled")
    r = await client.get(f"/api/searches/{created['id']}")
    assert r.json()["status"] == "closed"
    assert r.json()["closed_at"] is not None

    bad = await client.patch(f"/api/searches/{created['id']}", json={"status": "archived"})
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
        "in_outreach": 1,
    }
    assert one["status_line"] == "Running · 1 in outreach · 2 waiting for you"
    assert one["next_step"] is None  # waiting on the recruiter has no time


async def test_start_runs_the_checks_and_starts_the_workflow(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    """Going to running through PATCH is the same as Start on the plan card: an empty brief is
    refused with what's missing, a ready one starts and its workflow is started."""
    user = await make_user()
    sign_in(client, user)
    empty = (await client.post("/api/searches", json={})).json()
    status, body = await _status(client, empty["id"], "running")
    assert status == 409
    assert "Add the job title." in str(body["detail"])

    ready = Search(user_id=user.id, title="Ready", brief=payments_brief())
    session.add(ready)
    await session.commit()
    status, body = await _status(client, ready.id, "running")
    assert status == 200, body
    assert body["status"] == "running"
    assert body["started_at"] is not None
    started = await session.scalar(
        select(Activity).where(Activity.verb == "search.started", Activity.search_id == ready.id)
    )
    assert started is not None
    assert started.actor == "you"
    [start] = sent.named("SearchWorkflow")
    assert (start.kind, start.workflow_id) == ("start", f"search:{ready.id}")

    # Already running: nothing changes.
    status, body = await _status(client, ready.id, "running")
    assert status == 200
    assert body["status"] == "running"


async def test_pause_resume_and_close_signal_the_workflow(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    talking = await outreach.candidate(session, setup, stage="contacted")
    waiting = await outreach.candidate(session, setup, name="Leah Park", stage="new")
    search_id = setup.search.id
    status, body = await _status(client, search_id, "paused")
    assert (status, body["status"]) == (200, "paused")
    status, body = await _status(client, search_id, "running")
    assert (status, body["status"]) == (200, "running")
    status, body = await _status(client, search_id, "closed")
    assert (status, body["status"], body["closed_reason"]) == (200, "closed", "cancelled")
    names = [(s.workflow_id, s.name) for s in sent.sent]
    assert names == [
        (f"search:{search_id}", "pause"),
        (f"search:{search_id}", "resume"),
        # Resuming wakes everyone in outreach rather than leaving them to their next recheck.
        (f"candidate:{talking.id}", "resume"),
        (f"search:{search_id}", "close"),
        (f"candidate:{talking.id}", "stop"),
    ]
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


async def test_patch_refuses_moves_that_skip_a_check(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    running = Search(user_id=user.id, title="Running", brief=payments_brief(), status="running")
    closed = Search(user_id=user.id, title="Closed", status="closed", closed_reason="filled")
    draft = Search(user_id=user.id, title="Draft")
    session.add_all([running, closed, draft])
    await session.commit()
    status, body = await _status(client, running.id, "draft")
    assert status == 409
    status, _ = await _status(client, draft.id, "paused")
    assert status == 409
    for to in ("running", "paused", "draft"):
        status, body = await _status(client, closed.id, to)
        assert status == 409, to
        assert "closed" in str(body["detail"])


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


async def test_start_pause_resume_and_close_routes(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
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
    r = await client.post(f"{url}/start")
    assert r.status_code == 200, r.text
    assert r.json()["status_line"] == "Running · 0 in outreach"
    r = await client.post(f"{url}/pause")
    assert r.json()["status"] == "paused"
    assert r.json()["status_line"] == "Paused · 0 in outreach"
    assert (await client.post(f"{url}/resume")).json()["status"] == "running"
    r = await client.post(f"{url}/close", json={"reason": "filled"})
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["status_line"]) == ("closed", "Closed, filled")
    assert (await client.post(f"{url}/start")).status_code == 409
    assert [(s.name, s.kind) for s in sent.sent if s.workflow_id == f"search:{search.id}"] == [
        ("SearchWorkflow", "start"),
        ("pause", "signal"),
        ("resume", "signal"),
        ("close", "signal"),
    ]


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


async def test_editing_a_brief_section(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    url = f"/api/searches/{setup.search.id}/brief"
    rubric = [{"line": "Payments domain", "detail": "", "weight": 100}]
    r = await client.put(f"{url}/rubric", json={"value": rubric})
    assert r.status_code == 200, r.text
    assert r.json()["brief"]["rubric"]["value"][0]["line"] == "Payments domain"
    assert r.json()["brief"]["rubric"]["by"] == "you"
    assert sent.named("rubric_changed")
    r = await client.put(f"{url}/guidance", json={"value": ["Never mention the salary range."]})
    assert r.json()["brief"]["guidance"]["value"] == ["Never mention the salary range."]
    bad = await client.put(f"{url}/line", json={"value": 140})
    assert bad.status_code == 422
    assert bad.json()["detail"]["code"] == "bad_section"
    assert (await client.put(f"{url}/source", json={"value": {}})).status_code == 422
