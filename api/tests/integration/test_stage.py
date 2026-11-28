import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.log import subject, write_log
from app.shapes import Origin, dump
from app.stage import MOVES, StageError, set_stage
from app.tables import Candidate, Log, Search
from tests.conftest import MakeUser


async def candidate(session: AsyncSession, make_user: MakeUser) -> Candidate:
    user = await make_user()
    search = Search(user_id=user.id, title="Role")
    session.add(search)
    await session.flush()
    row = Candidate(
        search_id=search.id,
        name="Sam Rivera",
        origin=dump(Origin(kind="paste", fetched_at=datetime.now(UTC))),
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return row


async def logs(session: AsyncSession, who: str) -> list[Log]:
    return list(await session.scalars(select(Log).where(Log.subject == who)))


async def test_set_stage_moves_and_logs_in_one_transaction(
    session: AsyncSession, make_user: MakeUser
) -> None:
    row = await candidate(session, make_user)
    assert await set_stage(session, row, "approved", actor="user", why="Strong payments work")
    await session.commit()

    assert row.stage == "approved"
    [entry] = await logs(session, subject("candidate", row.id))
    assert entry.verb == "stage.changed"
    assert entry.actor == "user"
    assert entry.data == {
        "from": "new",
        "to": "approved",
        "why": "Strong payments work",
        "search_id": str(row.search_id),
        "name": row.name,
    }


async def test_a_rolled_back_change_leaves_no_log_row(
    session: AsyncSession, make_user: MakeUser
) -> None:
    row = await candidate(session, make_user)
    await session.commit()
    await set_stage(session, row, "skipped", actor="user", why="Not a fit")
    await session.rollback()
    await session.refresh(row)
    assert row.stage == "new"
    assert await logs(session, subject("candidate", row.id)) == []


async def test_same_stage_is_a_no_op(session: AsyncSession, make_user: MakeUser) -> None:
    row = await candidate(session, make_user)
    assert not await set_stage(session, row, "new", actor="user", why="")
    assert await logs(session, subject("candidate", row.id)) == []


async def test_disallowed_moves_raise(session: AsyncSession, make_user: MakeUser) -> None:
    row = await candidate(session, make_user)
    with pytest.raises(StageError):
        await set_stage(session, row, "replied", actor="worker", why="")
    await set_stage(session, row, "declined", actor="worker", why="Opted out")
    with pytest.raises(StageError):
        await set_stage(session, row, "new", actor="user", why="")


def test_declined_is_reachable_from_every_other_stage_and_final() -> None:
    assert MOVES["declined"] == frozenset()
    assert all("declined" in moves for stage, moves in MOVES.items() if stage != "declined")


async def test_write_log_keeps_run_id_and_data(session: AsyncSession, make_user: MakeUser) -> None:
    user = await make_user()
    run = uuid.uuid4()
    row = await write_log(
        session,
        user_id=user.id,
        actor="planner",
        verb="run.step",
        subject=subject("user", user.id),
        data={"tool": "read_brief"},
        run_id=run,
    )
    await session.commit()
    assert row.id.version == 7
    assert row.run_id == run
    assert row.data == {"tool": "read_brief"}
