"""Today and the morning brief."""

import uuid
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import morning
from app.agents.fake import FakeLLM
from app.agents.runtime import LLMError
from app.shapes import Rules, dump
from app.tables import Activity, Search, Turn, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import send, sign_in


async def test_who_is_due_for_a_brief(session: AsyncSession, make_user: MakeUser) -> None:
    setup = await outreach.ready(session, make_user)
    user = await session.get(User, setup.user.id)
    assert user is not None
    setup.search.created_at = datetime.now(UTC) - timedelta(days=2)
    await session.commit()
    moment = morning.brief_moment(Rules.model_validate(user.rules))
    after = moment + timedelta(minutes=5)
    due = (await session.scalars(morning.due_query(after))).all()
    assert [u.id for u in due] == [user.id]
    assert (await session.scalars(morning.due_query(moment - timedelta(minutes=5)))).all() == []
    await morning.claim(session, user, after)
    await session.commit()
    assert (await session.scalars(morning.due_query(after))).all() == []


async def test_the_brief_is_written_into_today(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    await outreach.candidate(session, setup, stage="new")
    turn_id = await morning.write(setup.user.id, llm=FakeLLM())
    assert turn_id is not None
    turn = await session.get(Turn, turn_id)
    assert turn is not None and turn.speaker == "parley" and turn.search_id is None
    # A proactive turn: an update, written once per day through the thread's one writer.
    assert turn.kind == "update" and turn.key is not None and turn.key.startswith("brief:")
    assert turn.cards[0]["type"] == "needs"
    sent = await session.scalar(select(Activity).where(Activity.verb == morning.POSTED))
    assert sent is not None and sent.data["turn_id"] == str(turn_id)
    assert await morning.write(setup.user.id, llm=FakeLLM()) == turn_id

    today = (await client.get("/api/today")).json()
    assert today["summary"]["turn_id"] == str(turn_id)
    assert today["has_searches"] is True and today["started"] is False
    thread = (await client.get("/api/turns", params={"today": 1})).json()["turns"]
    assert [(t["id"], t["kind"]) for t in thread] == [(str(turn_id), "update")]


async def test_without_the_model_the_brief_comes_from_the_facts(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)

    class Down(FakeLLM):
        def stream(self, **kwargs: object) -> object:  # type: ignore[override]
            raise LLMError("down")

    turn_id = await morning.write(setup.user.id, llm=Down())
    turn = await session.get(Turn, turn_id)
    assert turn is not None and turn.body.startswith("Nothing needs you this morning.")


async def test_today_is_started_once_the_recruiter_writes_there(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, llm: FakeLLM
) -> None:
    user = await make_user()
    sign_in(client, user)
    session.add(Search(user_id=user.id, title="Open", status="draft"))
    stored = await session.get(User, user.id)
    assert stored is not None
    stored.rules = dump(Rules())
    await session.commit()
    assert (await client.get("/api/today")).json()["started"] is False
    await send(client, "What needs me today?")
    today = (await client.get("/api/today")).json()
    assert today["started"] is True and today["first_name"] == "Avery"


async def test_the_dev_route_writes_the_brief_now(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    r = await client.post("/api/dev/brief", json={"allowance_spent": True})
    assert r.status_code == 200, r.text
    turn = await session.get(Turn, uuid.UUID(r.json()["turn_id"]))
    assert turn is not None and turn.body.startswith("Nothing needs you")
