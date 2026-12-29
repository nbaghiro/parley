"""The one writer of turns (`app.turns.write_turn`): an update with a key is posted once,
however often it's retried, and waits for a chat turn holding the thread."""

import asyncio

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import turns
from app.db import get_sessionmaker
from app.shapes import CardRef
from app.tables import Turn
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import held_on_lock


async def test_an_update_with_a_key_is_posted_once(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    written = []
    for _ in range(3):
        async with get_sessionmaker()() as s:
            turn = await turns.write_turn(
                s,
                user_id=setup.user.id,
                search_id=setup.search.id,
                speaker="parley",
                kind="update",
                body="Found 6 people above your line.",
                cards=[CardRef(type="people", ref=f"search:{setup.search.id}:proposed")],
                key=f"round:{setup.search.id}:0",
            )
            await s.commit()
            written.append(turn.id)
    assert len(set(written)) == 1
    assert await session.scalar(select(func.count()).select_from(Turn)) == 1


async def test_an_update_waits_for_the_turn_holding_the_thread(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    user_id, search_id = setup.user.id, setup.search.id
    order: list[str] = []

    async with get_sessionmaker()() as chat:
        await turns.lock_thread(chat, user_id, search_id)

        async def update() -> None:
            async with get_sessionmaker()() as s:
                await turns.write_turn(
                    s,
                    user_id=user_id,
                    search_id=search_id,
                    speaker="parley",
                    kind="update",
                    body="Priya replied and is interested.",
                    key="handoff:test",
                )
                await s.commit()
                order.append("update")

        task = asyncio.create_task(update())
        await held_on_lock()
        assert order == []
        await turns.write_turn(
            chat,
            user_id=user_id,
            search_id=search_id,
            speaker="parley",
            kind="message",
            body="Here's the shortlist.",
        )
        await chat.commit()
        order.append("chat")
        await task
    assert order == ["chat", "update"]
    rows = (await session.scalars(select(Turn).order_by(Turn.created_at, Turn.id))).all()
    assert [t.kind for t in rows] == ["message", "update"]
