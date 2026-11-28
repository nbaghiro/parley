"""`GET /api/cards` and `POST /api/act` for the M2 cards: plan, file and notice."""

import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cards import notice
from app.demo import _payments_brief
from app.tables import Log, Search, User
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
        "by": "user",
        "at": card["brief"]["line"]["at"],
    }
    assert card["missing"] == [] and card["can_start"] is True


async def test_editing_sections_on_the_card(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    key = f"plan:search:{search.id}"

    status, card = await act(client, "edit_section", key, section="line", value=85)
    assert status == 200, card
    assert card["brief"]["line"]["value"] == 85 and card["brief"]["line"]["by"] == "user"

    role = {**card["brief"]["role"]["value"], "salary": "$180k"}
    status, card = await act(client, "edit_section", key, section="role", value=role)
    assert card["brief"]["role"]["value"]["salary"] == "$180k"
    assert card["brief"]["role"]["by"] == "user"

    rubric = [{"line": "Payments", "detail": "", "weight": 60}, {"line": "Go", "weight": 40}]
    status, card = await act(client, "edit_section", key, section="rubric", value=rubric)
    assert status == 200
    assert [r["weight"] for r in card["brief"]["rubric"]["value"]] == [60, 40]

    logged = (await session.scalars(select(Log).where(Log.verb == "brief.section_set"))).all()
    assert [r.data["section"] for r in logged] == ["line", "role", "rubric"]
    assert logged[0].data["from"] == 80 and logged[0].data["to"] == 85
    assert all(r.actor == "user" and r.data["by"] == "user" for r in logged)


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
    status, body = await act(client, "approve", f"people:search:{search.id}")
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
    assert status == 200 and card["status"] == "live" and card["can_start"] is False
    status, body = await act(client, "start", key)
    assert status == 409 and body["detail"]["message"] == "This search is already running."

    search = await session.get(Search, uuid.UUID(created["id"]))
    assert search is not None and search.next_source_at is not None
    started = await session.scalar(select(Log).where(Log.verb == "search.started"))
    assert started is not None and started.data == {"from": "draft"}


async def test_a_closed_plan_cant_change(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user, status="closed")
    key = f"plan:search:{search.id}"
    status, body = await act(client, "edit_section", key, section="line", value=70)
    assert status == 409
    status, body = await act(client, "start", key)
    assert status == 409 and "closed" in body["detail"]["message"]


async def test_notice_cards_dismiss(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    raised = await notice.raise_notice(session, user, level="info", text="Heads up.")
    await session.commit()
    key = f"notice:log:{raised.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["text"] == "Heads up." and card["fix"] is None and card["resolved"] is False
    status, _ = await act(client, "retry", key)
    assert status == 409
    status, card = await act(client, "dismiss", key)
    assert status == 200 and card["resolved"] is True
    status, card = await act(client, "dismiss", key)  # once is enough
    resolved = (await session.scalars(select(Log).where(Log.verb == "notice.resolved"))).all()
    assert len(resolved) == 1 and resolved[0].subject == f"log:{raised.id}"


async def test_unavailable_cards_come_back_in_order(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search = await payments_search(session, user)
    keys = [
        f"people:search:{search.id}:proposed",
        f"plan:search:{uuid.uuid4()}",
        f"plan:search:{search.id}",
        "plan:search:not-a-uuid",
        "plan:user:x",
        "file:file:" + "a" * 32,
        "notice:log:" + str(uuid.uuid4()),
        "mystery:search:1",
    ]
    cards = (await client.get("/api/cards", params=[("ref", k) for k in keys])).json()
    assert [c["key"] for c in cards] == keys
    assert [(c["type"], c.get("reason")) for c in cards] == [
        ("unavailable", "unsupported"),
        ("unavailable", "not_found"),
        ("plan", None),
        ("unavailable", "not_found"),
        ("unavailable", "not_found"),
        ("unavailable", "not_found"),
        ("unavailable", "not_found"),
        ("unavailable", "unsupported"),
    ]
    assert cards[0]["card_type"] == "people"
    assert cards[0]["message"] == "This card isn't available yet."

    r = await client.get("/api/cards", params={"ref": "plan"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_ref"
    assert (await client.get("/api/cards")).status_code == 422


async def test_another_recruiters_cards_are_unavailable(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    a = await make_user(email="a@example.com")
    search = await payments_search(session, a)
    raised = await notice.raise_notice(session, a, level="error", text="A's", fix="retry")
    await session.commit()
    sign_in(client, await make_user(email="b@example.com"))
    keys = [f"plan:search:{search.id}", f"notice:log:{raised.id}"]
    cards = (await client.get("/api/cards", params=[("ref", k) for k in keys])).json()
    assert [c["reason"] for c in cards] == ["not_found", "not_found"]
    for verb, key, args in [
        ("edit_section", keys[0], {"section": "line", "value": 1}),
        ("start", keys[0], {}),
        ("dismiss", keys[1], {}),
        ("retry", keys[1], {}),
    ]:
        status, _ = await act(client, verb, key, **args)
        assert status == 404, verb
    await session.refresh(search)
    assert search.status == "draft"
