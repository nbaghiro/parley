"""Retention decisions (`.docs/data-model.md` sections 5 and 6): when a never-contact entry is
reduced, how Today files expire and follow a search, and what the chat keeps of someone who
was deleted or reduced."""

import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import addresses, mail, people, turns
from app.agents.fake import FakeLLM, text_turn, tool_turn
from app.demo import payments_brief
from app.people import Incoming
from app.providers import fake_outreach, storage
from app.routes.dev import inbox_mail
from app.sending import send_now
from app.shapes import Attachment, CardRef, FileRef, Profile, Source
from app.signals import RecordingClient
from app.tables import Activity, Person, PersonEmail, Search, Turn
from tests import outreach
from tests.conftest import MakeUser, UseLLM
from tests.helpers import send, sign_in

FIXTURES = Path(__file__).parents[1] / "fixtures"


async def _search(session: AsyncSession, make_user: MakeUser) -> Search:
    user = await make_user()
    search = Search(user_id=user.id, title="A", brief=payments_brief(), status="running")
    session.add(search)
    await session.commit()
    return search


async def _person(
    session: AsyncSession, search: Search, name: str, email: str, *, kind: str = "paste"
) -> Person:
    found = await people.add_to_search(
        session,
        search,
        [
            Incoming(
                name=name,
                emails=[email],
                linkedin=f"https://www.linkedin.com/in/{name.lower().replace(' ', '-')}",
                profile=Profile(title="Staff Engineer", company="Lumen Pay"),
                kind="pdl" if kind == "pdl" else "paste",
            )
        ],
        actor="parley",
    )
    [c] = found.candidates
    person = await session.get(Person, c.person_id)
    assert person is not None
    return person


def _today_file(user_id: uuid.UUID, name: str = "jd.txt") -> storage.StoredFile:
    return storage.put(
        user_id,
        name=name,
        content_type="text/plain",
        data=b"The role",
        pages=None,
        text="The role",
    )


def _uploaded(key: str, at: datetime) -> None:
    """Date a local file as uploaded at `at`."""
    stamp = at.timestamp()
    for path in (storage.local_root() / key, storage.local_root() / f"{key}.json"):
        os.utime(path, (stamp, stamp))


async def test_a_by_you_entry_is_reduced_90_days_after_it_was_added(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """The clock starts when the recruiter added them, whatever clock the person had before:
    an imported person (no clock) is reduced too, and a sourced one isn't reduced early."""
    search = await _search(session, make_user)
    imported = await _person(session, search, "Imported Person", "imported@x.example")
    sourced = await _person(session, search, "Sourced Person", "sourced@x.example", kind="pdl")
    now = datetime.now(UTC)
    # Sourced long ago: their unengaged clock has passed.
    sourced.delete_after = now - timedelta(days=1)
    for p in (imported, sourced):
        await people.stop_contact(session, p, "by_you", actor="you", why="On your list")
    await session.commit()

    await people.sweep(session, search.user_id, now)
    await session.commit()
    for p in (imported, sourced):
        await session.refresh(p)
        assert p.profile.company == "Lumen Pay", p.name

    await people.sweep(session, search.user_id, now + timedelta(days=89))
    await session.commit()
    await session.refresh(imported)
    assert imported.profile.company == "Lumen Pay"

    await people.sweep(session, search.user_id, now + timedelta(days=91))
    await session.commit()
    for p in (imported, sourced):
        await session.refresh(p)
        assert p.profile == Profile(), p.name
        assert p.do_not_contact == "by_you"
        assert p.emails
    assert await session.scalar(select(Person.id).where(Person.id == sourced.id)) is not None


async def test_today_files_go_after_30_days(session: AsyncSession, make_user: MakeUser) -> None:
    search = await _search(session, make_user)
    user_id = search.user_id
    old = _today_file(user_id, "old.txt")
    recent = _today_file(user_id, "recent.txt")
    in_search = storage.put(
        user_id,
        name="s.txt",
        content_type="text/plain",
        data=b"x",
        pages=None,
        text="x",
        search_id=search.id,
    )
    now = datetime.now(UTC)
    _uploaded(old.key, now)
    _uploaded(recent.key, now + timedelta(days=20))
    await people.sweep(session, user_id, now + timedelta(days=29))
    await session.commit()
    assert storage.get(user_id, old.key) is not None

    await people.sweep(session, user_id, now + timedelta(days=31))
    await session.commit()
    assert storage.get(user_id, old.key) is None
    assert storage.read(user_id, old.key) is None
    assert storage.read(user_id, recent.key) == b"The role"
    assert storage.read(user_id, in_search.key) == b"x"


async def test_a_today_file_a_brief_still_points_at_is_moved_not_deleted(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """A job description attached on Today by older code is still the brief's source under
    `t/`: the sweep moves it into the search's folder (and the chat's references with it)
    instead of deleting it, and the original goes at the next sweep."""
    search = await _search(session, make_user)
    user_id = search.user_id
    jd = _today_file(user_id)
    other = _today_file(user_id, "other.txt")
    brief = search.brief
    search.brief = brief.model_copy(
        update={
            "source": brief.source.model_copy(
                update={
                    "value": Source(
                        kind="file", text="The role", file=FileRef(key=jd.key, name=jd.name)
                    )
                }
            )
        }
    )
    await turns.say(
        session,
        user_id=user_id,
        search_id=None,
        speaker="you",
        body="Here's the role.",
        cards=[CardRef(type="file", ref=f"file:{jd.key}")],
        attachments=[Attachment(key=jd.key, name=jd.name, type="text/plain")],
    )
    await session.commit()

    later = datetime.now(UTC) + timedelta(days=31)
    await people.sweep(session, user_id, later)
    await session.commit()
    await session.refresh(search)
    source = search.brief.source.value.file
    assert source is not None
    moved = storage.moved_key(user_id, jd.key, search.id)
    assert source.key == moved
    assert source.name == jd.name
    found = storage.get(user_id, moved)
    assert found is not None
    assert found.key == moved
    assert found.text == "The role"
    turn = await session.scalar(select(Turn).where(Turn.user_id == user_id))
    assert turn is not None
    assert [a.key for a in turn.attachments] == [moved]
    assert [c.ref for c in turn.cards] == [f"file:{moved}"]
    # Kept this time, as the move isn't committed when the sweep decides.
    assert storage.read(user_id, jd.key) == b"The role"
    assert storage.read(user_id, other.key) is None

    await people.sweep(session, user_id, later)
    await session.commit()
    assert storage.read(user_id, jd.key) is None
    assert storage.read(user_id, moved) == b"The role"

    # The search's own sweep removes it with the search's files.
    search.status, search.closed_reason = "closed", "filled"
    search.closed_at = later - timedelta(days=31)
    await session.commit()
    await people.sweep(session, user_id, later)
    await session.commit()
    assert storage.read(user_id, moved) is None


async def _say(session: AsyncSession, user_id: uuid.UUID, body: str) -> Turn:
    return await turns.say(session, user_id=user_id, search_id=None, speaker="parley", body=body)


async def test_deleting_or_reducing_someone_redacts_them_from_the_chat(
    session: AsyncSession, make_user: MakeUser
) -> None:
    search = await _search(session, make_user)
    user_id = search.user_id
    gone = await _person(session, search, "Ines Moreau", "ines.moreau@x.example", kind="pdl")
    opted = await _person(session, search, "Dan Ray", "dan@ray.example")
    stays = await _person(session, search, "Maya Okafor", "maya@x.example")
    texts = [
        (
            "Ines Moreau at Lumen Pay looks strong. Email ines.moreau@x.example or "
            "linkedin.com/in/ines-moreau."
        ),
        "INES   moreau replied. Inesa Moreaux is someone else.",
        (
            "Dan Ray (DAN@ray.example, https://www.linkedin.com/in/dan-ray/) opted out. "
            "Daniel Rayner and dan@ray.example.org stay."
        ),
        "Maya Okafor is next.",
    ]
    rows = [await _say(session, user_id, t) for t in texts]
    stranger = await make_user("sam@example.com", "Sam Lee")
    theirs = await _say(session, stranger.id, "Ines Moreau is in my search too.")
    gone.delete_after = datetime.now(UTC) - timedelta(days=1)
    await people.stop_contact(session, opted, "opted_out", actor="system", why="Unsubscribed")
    await session.commit()

    assert await people.sweep(session, user_id) == 1
    await session.commit()
    for row in (*rows, theirs):
        await session.refresh(row)
    assert rows[0].body == "someone at Lumen Pay looks strong. Email someone or someone."
    assert rows[1].body == "someone replied. Inesa Moreaux is someone else."
    assert rows[2].body == (
        "someone (someone, someone) opted out. Daniel Rayner and dan@ray.example.org stay."
    )
    assert rows[3].body == "Maya Okafor is next."
    assert theirs.body == "Ines Moreau is in my search too."
    await session.refresh(opted)
    await session.refresh(stays)
    assert opted.name == "Dan Ray"
    assert stays.profile.company == "Lumen Pay"


async def test_a_bounce_reduces_the_person_at_once(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    """Recording the bounce reduces them in the same transaction: the profile, their files and
    the evidence their scores quoted go, and so does their name in the chat. The never-contact
    entry still matches them and the activity row stays."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, name="Dan Ray")
    intro = await outreach.message(session, setup, c, status="approved")
    assert (await send_now(session, intro.id)).outcome == "ready"
    await session.refresh(intro)
    assert setup.connection is not None
    person = await outreach.person_of(session, c)
    cv = storage.put(
        setup.user.id,
        name="cv.txt",
        content_type="text/plain",
        data=b"A CV",
        pages=None,
        text="A CV",
        person_id=person.id,
    )
    person.origin = person.origin.model_copy(update={"file": FileRef(key=cv.key, name=cv.name)})
    said = await _say(session, setup.user.id, "Dan Ray is ready to go.")
    await session.commit()
    [email] = addresses.emails_of(person)
    linkedin = person.linkedin
    assert person.profile != Profile()

    start = await mail.sync(setup.connection.id)
    bounced = inbox_mail(
        "bounce", candidate=person, sent=intro, mailbox="avery@example.com", body=""
    )
    fake_outreach.deliver("avery@example.com", bounced, thread_id=intro.thread_id)
    result = await mail.sync(setup.connection.id, since=start.history_id)
    assert result.bounces == 1

    await session.refresh(person)
    await session.refresh(c)
    await session.refresh(said)
    assert person.do_not_contact == "bounced"
    assert person.profile == Profile()
    assert person.origin.file is None
    assert person.delete_after is None
    assert (person.name, addresses.emails_of(person), person.linkedin) == (
        "Dan Ray",
        [email],
        linkedin,
    )
    assert [r.status for r in person.emails] == ["invalid"]
    assert storage.read(setup.user.id, cv.key) is None
    assert all(v.evidence == "" for v in c.verdicts)
    assert c.stage == "declined"
    assert said.body == "someone is ready to go."
    again = await people.find(session, setup.user.id, emails=[email])
    assert again is not None
    assert again.id == person.id
    row = await session.scalar(select(Activity).where(Activity.verb == "person.do_not_contact"))
    assert row is not None
    assert row.data["reason"] == "bounced"


async def test_a_complaint_waits_for_the_sweep(session: AsyncSession, make_user: MakeUser) -> None:
    """Only a bounce is reduced at once; an opt-out or a complaint is reduced by the next
    sweep, as before."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    person = await outreach.person_of(session, c)
    await people.stop_contact(session, person, "complained", actor="system", why="Spam")
    await session.commit()
    await session.refresh(person)
    assert person.profile != Profile()
    await people.sweep(session, setup.user.id)
    await session.commit()
    await session.refresh(person)
    assert person.profile == Profile()


async def test_a_file_sent_in_a_searchs_thread_is_the_searchs(
    client: AsyncClient, make_user: MakeUser, use_llm: UseLLM, session: AsyncSession
) -> None:
    """The web app uploads every file to the Today folder. Sent in a search's thread, a file
    moves into the search's folder with the turn, so people imported from it keep it until 30
    days after the search closes, whatever the Today clock says."""
    user = await make_user()
    sign_in(client, user)
    search_id = (await client.post("/api/searches", json={})).json()["id"]
    path = FIXTURES / "imports" / "recruiter-export.csv"
    up = await client.post("/api/files", files={"file": (path.name, path.read_bytes(), "text/csv")})
    assert up.status_code == 201, up.text
    key = up.json()["key"]
    assert storage.in_today(user.id, key)
    use_llm(FakeLLM([tool_turn("import_people", {"notes": ""}), text_turn("Done.")]))

    r, _ = await send(client, "A few people.", search_id=search_id, files=[key])
    assert r.status_code == 200, r.text
    moved = storage.moved_key(user.id, key, uuid.UUID(search_id))
    turn = await session.scalar(select(Turn).where(Turn.user_id == user.id, Turn.speaker == "you"))
    assert turn is not None
    assert [a.key for a in turn.attachments] == [moved]
    assert [c.ref for c in turn.cards] == [f"file:{moved}"]
    imported = (await session.scalars(select(Person).where(Person.user_id == user.id))).all()
    assert imported
    assert {p.origin.file.key for p in imported if p.origin.file} == {moved}

    # The next sweep removes the Today original; the search's copy stays past 30 days.
    later = datetime.now(UTC) + timedelta(days=31)
    await people.sweep(session, user.id, later)
    await session.commit()
    assert storage.read(user.id, key) is None
    assert storage.get(user.id, moved) is not None


async def test_older_files_a_search_uses_move_into_it(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """Stored by older code: a Today file attached in a search's thread, or that someone in
    the search was imported from, moves into the search at the sweep instead of going."""
    search = await _search(session, make_user)
    user_id = search.user_id
    attached = _today_file(user_id, "attached.txt")
    origin = _today_file(user_id, "profile.txt")
    await turns.say(
        session,
        user_id=user_id,
        search_id=search.id,
        speaker="you",
        body="Have a look.",
        attachments=[Attachment(key=attached.key, name=attached.name)],
    )
    person = await _person(session, search, "Ines Moreau", "ines@x.example")
    person.origin = person.origin.model_copy(
        update={"file": FileRef(key=origin.key, name=origin.name)}
    )
    await session.commit()

    later = datetime.now(UTC) + timedelta(days=31)
    await people.sweep(session, user_id, later)
    await session.commit()
    await session.refresh(person)
    assert person.origin.file is not None
    assert person.origin.file.key == storage.moved_key(user_id, origin.key, search.id)
    turn = await session.scalar(select(Turn).where(Turn.search_id == search.id))
    assert turn is not None
    assert [a.key for a in turn.attachments] == [
        storage.moved_key(user_id, attached.key, search.id)
    ]
    await people.sweep(session, user_id, later)
    await session.commit()
    assert storage.today_files(user_id) == []
    assert storage.search_file_names(user_id) == {
        storage.name_of(attached.key),
        storage.name_of(origin.key),
    }


async def test_a_job_description_attached_on_today_moves_into_its_new_search(
    client: AsyncClient, make_user: MakeUser, llm: FakeLLM, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    data = (FIXTURES / "job-description.pdf").read_bytes()
    up = await client.post(
        "/api/files", files={"file": ("job-description.pdf", data, "application/pdf")}
    )
    key = up.json()["key"]

    r, _ = await send(client, "Here's the role.", files=[key])
    assert r.status_code == 200, r.text
    search = await session.scalar(select(Search).where(Search.user_id == user.id))
    assert search is not None
    moved = storage.moved_key(user.id, key, search.id)
    assert search.brief.source.value.file is not None
    assert search.brief.source.value.file.key == moved
    today = await session.scalar(
        select(Turn).where(Turn.user_id == user.id, Turn.search_id.is_(None), Turn.speaker == "you")
    )
    assert today is not None
    assert [a.key for a in today.attachments] == [moved]
    assert storage.get(user.id, moved) is not None


async def test_reducing_redacting_and_deleting_cover_every_address(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email="maya@lumenpay.example")
    person = await outreach.person_of(session, c)
    person.emails.append(outreach.address(setup.user, "maya.okafor@gmail.com"))
    said = Turn(
        user_id=setup.user.id,
        search_id=setup.search.id,
        speaker="parley",
        body="Maya Okafor writes from maya.okafor@gmail.com and maya@lumenpay.example.",
    )
    session.add(said)
    await session.commit()

    # Reduced: both addresses stay, so finding them again by either still matches.
    await people.stop_contact(session, person, "bounced", actor="system", why="Bounced")
    await session.commit()
    assert set(addresses.emails_of(person)) == {"maya.okafor@gmail.com", "maya@lumenpay.example"}
    for email in ("maya.okafor@gmail.com", "maya@lumenpay.example"):
        again = await people.find(session, setup.user.id, emails=[email])
        assert again is not None
        assert again.id == person.id
    await session.refresh(said)
    assert said.body == "someone writes from someone and someone."

    # Deleted: every address goes with them.
    other = await outreach.candidate(session, setup, name="Dan Ray", email="dan@x.example")
    dan = await outreach.person_of(session, other)
    dan.emails.append(outreach.address(setup.user, "dan.ray@gmail.com"))
    dan.delete_after = datetime.now(UTC) - timedelta(days=1)
    session.add(
        Turn(
            user_id=setup.user.id,
            search_id=setup.search.id,
            speaker="parley",
            body="Dan Ray: dan@x.example, dan.ray@gmail.com",
        )
    )
    await session.commit()
    assert await people.sweep(session, setup.user.id) == 1
    await session.commit()
    left = (await session.scalars(select(PersonEmail.email))).all()
    assert sorted(left) == sorted(["maya.okafor@gmail.com", "maya@lumenpay.example"])
    bodies = (await session.scalars(select(Turn.body).order_by(Turn.created_at))).all()
    assert bodies[-1] == "someone: someone, someone"
    assert turns.REDACTED == "someone"
