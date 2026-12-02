"""`GET /api/cards` and `POST /api/act` for the M2 cards: plan, file and notice."""

import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.demo import _payments_brief
from app.signals import RecordingClient
from app.tables import Activity, Decision, Search, User
from tests.conftest import MakeUser
from tests.helpers import sign_in


async def payments_search(session: AsyncSession, user: User, status: str = "draft") -> Search:
    search = Search(user_id=user.id, title="Payments", brief=_payments_brief(), status=status)
    session.add(search)
    await session.commit()
    return search


async def act(client: AsyncClient, verb: str, ref: str, **args: object) -> tuple[int, dict]:  # type: ignore[type-arg]
    r = await client.post("/api/act", json={"verb": verb, "ref": ref, "args": args})
    return r.status_code, r.json()


async def test_plan_card_shows_the_brief(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    key = f"plan:search:{search.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["type"] == "plan"
    assert card["key"] == key and card["ref"] == f"search:{search.id}"
    assert card["title"] == "Payments" and card["status"] == "draft"
    assert card["brief"]["line"] == {
        "value": 80,
        "by": "you",
        "at": card["brief"]["line"]["at"],
    }
    assert card["missing"] == [] and card["can_start"] is True
    assert card["rules"]["autonomy"] is None and card["effective"]["autonomy"] == "intros"


async def test_editing_sections_on_the_card(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    key = f"plan:search:{search.id}"

    status, card = await act(client, "edit_section", key, section="line", value=85)
    assert status == 200, card
    assert card["brief"]["line"]["value"] == 85 and card["brief"]["line"]["by"] == "you"

    role = {**card["brief"]["role"]["value"], "salary": "$180k"}
    status, card = await act(client, "edit_section", key, section="role", value=role)
    assert card["brief"]["role"]["value"]["salary"] == "$180k"
    assert card["brief"]["role"]["by"] == "you"

    rubric = [{"line": "Payments", "detail": "", "weight": 60}, {"line": "Go", "weight": 40}]
    status, card = await act(client, "edit_section", key, section="rubric", value=rubric)
    assert status == 200
    assert [r["weight"] for r in card["brief"]["rubric"]["value"]] == [60, 40]

    logged = (await session.scalars(select(Activity).where(Activity.verb == "brief.changed"))).all()
    assert [r.data["section"] for r in logged] == ["line", "role", "rubric"]
    assert all(r.actor == "you" and r.search_id == search.id for r in logged)
    # The fit line and the rubric are what fits are scored against: the workflow rescores.
    assert [s.name for s in sent.sent] == ["rubric_changed", "rubric_changed"]


async def test_bad_edits_are_refused_with_a_reason(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    key = f"plan:search:{search.id}"
    cases: list[tuple[dict[str, object], str]] = [
        ({"section": "line", "value": 140}, "bad_args"),
        ({"section": "line", "value": "high"}, "bad_args"),
        ({"section": "source", "value": {}}, "bad_args"),
        ({"section": "rubric", "value": [{"line": "", "weight": 10}]}, "bad_args"),
        ({"section": "role", "value": {"title": "x", "colour": "red"}}, "bad_args"),
        ({"section": "line"}, "bad_args"),
    ]
    for args, code in cases:
        status, body = await act(client, "edit_section", key, **args)
        assert (status, body["detail"]["code"]) == (422, code), args
        assert body["detail"]["message"]
    status, body = await act(client, "explode", key)
    assert (status, body["detail"]["code"]) == (422, "unknown_action")
    status, body = await act(client, "start", "plan")
    assert (status, body["detail"]["code"]) == (422, "bad_ref")
    status, body = await act(client, "approve", f"draft:message:{search.id}")
    assert status == 404


async def test_start_needs_a_title_and_a_rubric(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user())
    created = (await client.post("/api/searches", json={"title": "Empty"})).json()
    key = f"plan:search:{created['id']}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["can_start"] is False
    assert card["missing"] == ["Add the job title.", "Add at least one rubric line."]

    status, body = await act(client, "start", key)
    assert status == 409 and body["detail"]["code"] == "action_refused"
    assert body["detail"]["message"].startswith("Before starting: Add the job title.")

    await act(client, "edit_section", key, section="role", value={"title": "Designer"})
    await act(
        client, "edit_section", key, section="rubric", value=[{"line": "Craft", "weight": 100}]
    )
    status, card = await act(client, "start", key)
    assert status == 200 and card["status"] == "running" and card["can_start"] is False
    status, body = await act(client, "start", key)
    assert status == 409 and body["detail"]["message"] == "This search is already running."

    search = await session.get(Search, uuid.UUID(created["id"]))
    assert search is not None and search.started_at is not None
    started = await session.scalar(select(Activity).where(Activity.verb == "search.started"))
    assert started is not None and started.actor == "you"


async def test_a_closed_plan_cant_change(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = Search(
        user_id=user.id,
        title="Payments",
        brief=_payments_brief(),
        status="closed",
        closed_reason="filled",
    )
    session.add(search)
    await session.commit()
    key = f"plan:search:{search.id}"
    status, body = await act(client, "edit_section", key, section="line", value=70)
    assert status == 409
    status, body = await act(client, "start", key)
    assert status == 409 and "closed" in body["detail"]["message"]


async def test_setting_a_searchs_rules_on_the_plan_card(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    key = f"plan:search:{search.id}"
    status, card = await act(client, "set_rules", key, autonomy="autopilot", target=5)
    assert status == 200, card
    assert card["rules"]["autonomy"] == "autopilot" and card["effective"]["target"] == 5
    status, body = await act(client, "set_rules", key, quiet_hours={"from": "20:00"})
    assert status == 422 and body["detail"]["code"] == "bad_args"


async def test_proposal_cards_accept_and_dismiss(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user, status="running")

    def proposal(key: str, change: dict[str, object]) -> Decision:
        return Decision(
            user_id=user.id,
            search_id=search.id,
            kind="proposal",
            payload={"change": change, "why": "You skipped 9 of 12 agency profiles"},
            workflow_id=f"user:{user.id}:day",
            key=key,
        )

    accept, dismiss = proposal("a", {"line": 85, "autonomy": "autopilot"}), proposal("b", {})
    session.add_all([accept, dismiss])
    await session.commit()
    key = f"proposal:decision:{accept.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["why"] == "You skipped 9 of 12 agency profiles" and card["can_accept"] is True
    status, card = await act(client, "accept", key)
    assert status == 200, card
    assert (card["status"], card["accepted"], card["can_accept"]) == ("resolved", True, False)
    await session.refresh(search)
    assert search.brief["line"]["value"] == 85 and search.rules == {"autonomy": "autopilot"}
    assert [s.name for s in sent.sent if s.workflow_id == f"user:{user.id}:day"] == ["decided"]
    status, _ = await act(client, "accept", key)
    assert status == 409
    status, card = await act(client, "dismiss", f"proposal:decision:{dismiss.id}")
    assert (card["status"], card["accepted"]) == ("resolved", False)


async def test_unavailable_cards_come_back_in_order(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    keys = [
        f"stats:search:{uuid.uuid4()}",
        f"plan:search:{uuid.uuid4()}",
        f"plan:search:{search.id}",
        "plan:search:not-a-uuid",
        "plan:user:x",
        "file:file:" + "a" * 32,
        "proposal:decision:" + str(uuid.uuid4()),
        "mystery:search:1",
    ]
    cards = (await client.get("/api/cards", params=[("ref", k) for k in keys])).json()
    assert [c["key"] for c in cards] == keys
    assert [(c["type"], c.get("reason")) for c in cards] == [
        ("unavailable", "not_found"),
        ("unavailable", "not_found"),
        ("plan", None),
        ("unavailable", "not_found"),
        ("unavailable", "not_found"),
        ("unavailable", "not_found"),
        ("unavailable", "not_found"),
        ("unavailable", "unsupported"),
    ]
    assert cards[0]["card_type"] == "stats"
    assert cards[-1]["message"] == "Parley doesn't know this card."

    r = await client.get("/api/cards", params={"ref": "plan"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_ref"
    assert (await client.get("/api/cards")).status_code == 422


async def test_another_recruiters_cards_are_unavailable(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    a = await make_user(email="a@example.com")
    search = await payments_search(session, a)
    suggestion = Decision(
        user_id=a.id,
        search_id=search.id,
        kind="proposal",
        payload={"change": {"line": 1}},
        workflow_id="x",
        key="y",
    )
    session.add(suggestion)
    await session.commit()
    sign_in(client, await make_user(email="b@example.com"))
    keys = [f"plan:search:{search.id}", f"proposal:decision:{suggestion.id}"]
    cards = (await client.get("/api/cards", params=[("ref", k) for k in keys])).json()
    assert [c["reason"] for c in cards] == ["not_found", "not_found"]
    attempts: list[tuple[str, str, dict[str, object]]] = [
        ("edit_section", keys[0], {"section": "line", "value": 1}),
        ("set_rules", keys[0], {"autonomy": "autopilot"}),
        ("start", keys[0], {}),
        ("accept", keys[1], {}),
        ("dismiss", keys[1], {}),
    ]
    for verb, key, args in attempts:
        status, _ = await act(client, verb, key, **args)
        assert status == 404, verb
    await session.refresh(search)
    assert search.status == "draft"
