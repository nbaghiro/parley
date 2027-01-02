from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.activity import record
from app.shapes import Origin
from app.stage import ENDED, MOVES, StageError, set_stage
from app.tables import Activity, Candidate, Person, Search
from tests.conftest import MakeUser


async def candidate(session: AsyncSession, make_user: MakeUser) -> Candidate:
    user = await make_user()
    search = Search(user_id=user.id, title="Role")
    session.add(search)
    await session.flush()
    person = Person(
        user_id=user.id,
        name="Sam Rivera",
        origin=Origin(kind="paste", fetched_at=datetime.now(UTC)),
    )
    session.add(person)
    await session.flush()
    row = Candidate(user_id=user.id, search_id=search.id, person_id=person.id)
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return row


async def rows(session: AsyncSession, c: Candidate) -> list[Activity]:
    return list(await session.scalars(select(Activity).where(Activity.candidate_id == c.id)))


async def test_set_stage_moves_and_records_in_one_transaction(
    session: AsyncSession, make_user: MakeUser
) -> None:
    c = await candidate(session, make_user)
    assert await set_stage(session, c, "approved", actor="you", why="Strong fit", name="Sam")
    await session.commit()
    [row] = await rows(session, c)
    assert (row.actor, row.verb) == ("you", "candidate.approved")
    assert row.search_id == c.search_id
    assert row.data == {"from": "new", "why": "Strong fit", "name": "Sam"}


async def test_a_rolled_back_change_leaves_no_activity(
    session: AsyncSession, make_user: MakeUser
) -> None:
    c = await candidate(session, make_user)
    await session.commit()
    c_id = c.id
    await set_stage(session, c, "skipped", actor="you", why="No")
    await session.rollback()
    found = await session.scalars(select(Activity).where(Activity.candidate_id == c_id))
    assert found.all() == []
    again = await session.get(Candidate, c_id)
    assert again is not None
    assert again.stage == "new"


async def test_same_stage_is_a_no_op(session: AsyncSession, make_user: MakeUser) -> None:
    c = await candidate(session, make_user)
    assert not await set_stage(session, c, "new", actor="you", why="")
    assert await rows(session, c) == []


async def test_disallowed_moves_raise(session: AsyncSession, make_user: MakeUser) -> None:
    c = await candidate(session, make_user)
    with pytest.raises(StageError):
        await set_stage(session, c, "contacted", actor="parley", why="")
    await set_stage(session, c, "declined", actor="parley", why="Opted out")
    with pytest.raises(StageError):
        await set_stage(session, c, "new", actor="you", why="")


def test_declined_and_bounced_are_reachable_from_every_other_stage_and_final() -> None:
    for end in ENDED:
        assert all(end in moves for stage, moves in MOVES.items() if stage not in ENDED)
        assert MOVES[end] == frozenset()


async def test_record_keeps_run_id_and_data(session: AsyncSession, make_user: MakeUser) -> None:
    c = await candidate(session, make_user)
    run = c.id
    row = await record(
        session,
        user_id=c.user_id,
        actor="parley",
        verb="run.finished",
        search_id=c.search_id,
        data={"tokens": 12},
        run_id=run,
    )
    assert (row.run_id, row.data) == (run, {"tokens": 12})
