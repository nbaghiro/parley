"""The migration and `app.tables` describe the same schema, and its constraints hold."""

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.shapes import Brief, Origin, SearchRules
from app.tables import (
    Activity,
    Candidate,
    Decision,
    Message,
    Person,
    PersonEmail,
    Search,
    Turn,
    User,
)
from tests.conftest import MakeUser

API_DIR = Path(__file__).resolve().parents[2]


async def test_models_match_the_migration(database: str) -> None:
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database)
    # On a difference this raises, naming what app/tables.py and the migrations disagree on.
    await asyncio.to_thread(command.check, config)


async def test_the_nine_tables_exist(session: AsyncSession) -> None:
    names = set(
        await session.scalars(text("select tablename from pg_tables where schemaname = 'public'"))
    )
    assert {
        "user",
        "connection",
        "search",
        "person",
        "candidate",
        "message",
        "turn",
        "decision",
        "activity",
    } <= names
    assert {"log", "block"}.isdisjoint(names)


def origin() -> Origin:
    return Origin(kind="paste", fetched_at=datetime.now(UTC))


async def rows(session: AsyncSession, user: User) -> tuple[Search, Person, Candidate]:
    search = Search(user_id=user.id, title="Payments engineer")
    session.add(search)
    await session.flush()
    person = Person(
        user_id=user.id,
        name="Sam",
        emails=[PersonEmail(user_id=user.id, email="sam@x.co", kind="work", source="paste")],
        origin=origin(),
    )
    session.add(person)
    await session.flush()
    c = Candidate(user_id=user.id, search_id=search.id, person_id=person.id)
    session.add(c)
    await session.flush()
    return search, person, c


async def test_ids_are_uuidv7_and_emails_ignore_case(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user(email="Avery@Example.com")
    assert user.id.version == 7
    found = await session.scalar(select(User).where(User.email == "avery@example.COM"))
    assert found is not None
    assert found.id == user.id
    assert found.plan == "trial"
    assert found.trial_ends_at > datetime.now(UTC)


async def test_users_are_unique_by_auth_id_not_email(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user(email="avery@example.com")
    session.add(User(auth_id="neon-other", email="AVERY@example.com", name="Copy"))
    await session.flush()
    session.add(User(auth_id=user.auth_id, email="else@example.com", name="Twin"))
    with pytest.raises(IntegrityError, match="uq_user_auth_id"):
        await session.flush()


async def test_check_constraints_refuse_unknown_values(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    _, _, c = await rows(session, user)
    with pytest.raises(IntegrityError, match="ck_candidate_stage"):
        await session.execute(update(Candidate).where(Candidate.id == c.id).values(stage="ghosted"))


async def test_a_closed_search_needs_a_reason(session: AsyncSession, make_user: MakeUser) -> None:
    user = await make_user()
    session.add(Search(user_id=user.id, title="Role", status="closed"))
    with pytest.raises(IntegrityError, match="ck_search_closed"):
        await session.flush()


async def test_people_are_unique_per_recruiter_by_email_and_linkedin(
    session: AsyncSession, make_user: MakeUser
) -> None:
    a = await make_user(email="a@x.co")
    b = await make_user(email="b@x.co")

    def sam(user: User, email: str) -> Person:
        held = PersonEmail(user_id=user.id, email=email, kind="work", source="paste")
        return Person(user_id=user.id, name="Sam", emails=[held], origin=origin())

    session.add_all([sam(a, "sam@x.co"), sam(b, "sam@x.co")])
    await session.flush()
    session.add(sam(a, "SAM@x.co"))
    with pytest.raises(IntegrityError, match="uq_person_email_user_id_email"):
        await session.flush()


async def test_do_not_contact_needs_its_time(session: AsyncSession, make_user: MakeUser) -> None:
    user = await make_user()
    session.add(Person(user_id=user.id, name="Sam", origin=origin(), do_not_contact="by_you"))
    with pytest.raises(IntegrityError, match="ck_person_do_not_contact_at"):
        await session.flush()


async def test_a_person_is_in_a_search_once(session: AsyncSession, make_user: MakeUser) -> None:
    user = await make_user()
    search, person, _ = await rows(session, user)
    session.add(Candidate(user_id=user.id, search_id=search.id, person_id=person.id))
    with pytest.raises(IntegrityError, match="uq_candidate_search_id_person_id"):
        await session.flush()


async def test_messages_are_keyed_once_per_candidate(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    _, _, c = await rows(session, user)

    def out(key: str) -> Message:
        return Message(
            user_id=user.id,
            candidate_id=c.id,
            channel="email",
            direction="out",
            key=key,
            status="draft",
        )

    session.add(out("step:0"))
    await session.flush()
    session.add(out("step:0"))
    with pytest.raises(IntegrityError, match="uq_message_candidate_id_key"):
        await session.flush()


@pytest.mark.parametrize(
    ("direction", "status", "intent", "constraint"),
    [
        ("in", "draft", None, "ck_message_received"),
        ("out", "received", None, "ck_message_received"),
        ("out", "draft", "question", "ck_message_intent_inbound"),
    ],
)
async def test_message_direction_status_and_intent_agree(
    session: AsyncSession,
    make_user: MakeUser,
    direction: str,
    status: str,
    intent: str | None,
    constraint: str,
) -> None:
    user = await make_user()
    _, _, c = await rows(session, user)
    session.add(
        Message(
            user_id=user.id,
            candidate_id=c.id,
            channel="email",
            direction=direction,
            status=status,
            intent=intent,
        )
    )
    with pytest.raises(IntegrityError, match=constraint):
        await session.flush()


async def test_decisions_are_asked_once_per_workflow_key(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    search, _, c = await rows(session, user)

    def ask() -> Decision:
        return Decision(
            user_id=user.id,
            search_id=search.id,
            candidate_id=c.id,
            kind="person",
            workflow_id=f"search:{search.id}",
            key=f"person:{c.id}",
        )

    session.add(ask())
    await session.flush()
    session.add(ask())
    with pytest.raises(IntegrityError, match="uq_decision_workflow_id_key"):
        await session.flush()


async def test_an_open_decision_has_no_resolved_time(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    session.add(
        Decision(
            user_id=user.id,
            kind="proposal",
            workflow_id="x",
            key="y",
            resolved_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError, match="ck_decision_resolved_at"):
        await session.flush()


async def test_turn_kinds(session: AsyncSession, make_user: MakeUser) -> None:
    user = await make_user()
    session.add(Turn(user_id=user.id, speaker="parley", kind="summary", body="So far."))
    await session.flush()
    session.add(Turn(user_id=user.id, speaker="parley", kind="aside"))
    with pytest.raises(IntegrityError, match="ck_turn_kind"):
        await session.flush()


async def test_deleting_a_user_deletes_their_rows(
    session: AsyncSession, make_user: MakeUser
) -> None:
    user = await make_user()
    search, _, _ = await rows(session, user)
    session.add(Activity(user_id=user.id, actor="you", verb="search.created", search_id=search.id))
    session.add(Turn(user_id=user.id, search_id=search.id, speaker="you", body="Hi"))
    await session.commit()

    await session.execute(text('delete from "user" where id = :id'), {"id": user.id})
    await session.commit()
    for table in ("search", "person", "candidate", "activity", "turn"):
        assert await session.scalar(text(f"select count(*) from {table}")) == 0


async def test_defaults_fill_in(session: AsyncSession, make_user: MakeUser) -> None:
    user = await make_user()
    search, person, c = await rows(session, user)
    await session.refresh(search)
    await session.refresh(person)
    await session.refresh(c)
    assert search.status == "draft"
    assert search.brief == Brief()
    assert search.rules == SearchRules()
    [address] = person.emails
    assert (address.status, address.checked_at) == ("unknown", None)
    assert person.do_not_contact is None
    assert (c.stage, c.fit, c.verdicts, c.next_step) == ("new", None, [], None)
    assert isinstance(search.id, uuid.UUID)
