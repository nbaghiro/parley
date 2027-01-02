"""A person's several email addresses (`app.addresses`): which one an email goes to, verified
in order, personal first; the conversation staying on the address it started on; addresses
found later added beside the others; and never contact, bounces and unsubscribes reaching the
person from any of them. Reducing, redacting and deleting are in `test_retention.py`."""

from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import activity, addresses, mail, people, sending
from app import outreach as steps
from app.agents import credits, work
from app.demo import payments_brief
from app.people import Incoming
from app.providers.fake_outreach import FakeFindymail, FakeGmail
from app.shapes import Profile
from app.tables import Activity, Candidate, Message, Person, Search
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in

PERSONAL = "maya.okafor@gmail.com"
WORK = "maya@lumenpay.example"
MAILBOX = "avery@example.com"


async def _two_addresses(
    session: AsyncSession,
    setup: outreach.Setup,
    *,
    personal: str = PERSONAL,
    personal_status: str | None = None,
    work: str = WORK,
    work_status: str | None = "verified",
) -> Candidate:
    """Maya, approved, with a work address and a personal one (the personal one found later)."""
    c = await outreach.candidate(session, setup, email=work, verified=work_status)
    person = await outreach.person_of(session, c)
    person.emails.append(outreach.address(setup.user, personal, personal_status))
    await session.commit()
    return c


async def _sent_to(session: AsyncSession, setup: outreach.Setup, c: Candidate, key: str) -> str:
    """Send the step now (a follow-up too, as Send now does) and return who it went to."""
    m = await outreach.message(session, setup, c, status="approved", key=key)
    prepared = await sending.prepare(session, m.id, early=True)
    assert prepared.outcome == "ready", prepared.check
    await session.commit()
    assert await sending.deliver(session, m.id, fresh=prepared.fresh)
    await session.commit()
    return FakeGmail.sent[-1].to


async def test_a_verified_personal_address_is_used_before_a_verified_work_one(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await _two_addresses(session, setup, personal_status=None)
    # The personal address hasn't been checked: it's verified first, for one credit, and used.
    assert await _sent_to(session, setup, c, "step:0") == f"Maya Okafor <{PERSONAL}>"
    assert await credits.spent(session, setup.search.id) == 1
    person = await outreach.person_of(session, c)
    await session.refresh(person)
    by_email = {r.email: r for r in person.emails}
    assert by_email[PERSONAL].status == "verified"
    assert by_email[PERSONAL].checked_at is not None
    assert by_email[WORK].status == "verified"


async def test_a_personal_address_that_fails_verification_falls_back_to_the_work_one(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    # The fake verifier fails an address containing "invalid".
    c = await _two_addresses(session, setup, personal="maya.invalid@gmail.com", work_status=None)
    assert await _sent_to(session, setup, c, "step:0") == f"Maya Okafor <{WORK}>"
    assert await credits.spent(session, setup.search.id) == 2
    person = await outreach.person_of(session, c)
    await session.refresh(person)
    assert {r.email: r.status for r in person.emails} == {
        "maya.invalid@gmail.com": "invalid",
        WORK: "verified",
    }


async def test_a_verified_work_address_is_used_before_a_risky_personal_one(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await _two_addresses(session, setup, personal="maya.catchall@gmail.com")
    assert await _sent_to(session, setup, c, "step:0") == f"Maya Okafor <{WORK}>"


async def test_the_conversation_stays_on_the_address_it_started_on(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    c = await outreach.candidate(session, setup, email=WORK)
    assert await _sent_to(session, setup, c, "step:0") == f"Maya Okafor <{WORK}>"
    # A personal address turns up after the intro went, from an import into another search.
    other = Search(
        user_id=setup.user.id, title="Staff Engineer", brief=payments_brief(), status="running"
    )
    session.add(other)
    await session.flush()
    found = await people.add_to_search(
        session,
        other,
        [
            Incoming(
                name="Maya Okafor",
                emails=[PERSONAL],
                linkedin="https://www.linkedin.com/in/maya-okafor",
                profile=Profile(company="Lumen Pay"),
                kind="export",
            )
        ],
        actor="you",
    )
    await session.commit()
    person = await outreach.person_of(session, c)
    assert found.candidates[0].person_id == person.id
    assert set(addresses.emails_of(person)) == {PERSONAL, WORK}
    # A new conversation would start on the personal address; this one carries on at work.
    first = addresses.first_choice(person.emails, datetime.now(UTC))
    assert first is not None
    assert first.email == PERSONAL
    c.stage = "contacted"
    await session.commit()
    assert await _sent_to(session, setup, c, "step:1") == f"Maya Okafor <{WORK}>"


async def test_addresses_found_later_are_added_beside_the_others(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, email=PERSONAL, company="Lumen Pay")
    person = await outreach.person_of(session, c)
    _, found = await steps.find_email(session, person, FakeFindymail())
    assert found is not None
    assert (found.kind, found.source, found.status) == ("work", "findymail", "unknown")
    assert addresses.emails_of(person) == [PERSONAL, found.email]
    # The same address again changes nothing; one another person holds isn't taken from them.
    assert await addresses.add(session, person, found.email.upper(), source="pdl") == found
    other = await outreach.candidate(session, setup, name="Dan Ray", email="dan@x.example")
    assert await addresses.add(session, person, "dan@x.example", source="export") is None
    assert len(person.emails) == 2
    assert (await outreach.person_of(session, other)).id != person.id


async def test_never_contact_and_unsubscribing_reach_the_person_from_any_address(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await _two_addresses(session, setup)
    person = await outreach.person_of(session, c)
    for email in (PERSONAL, WORK.upper()):
        found = await people.by_address(session, setup.user.id, email=email, linkedin=None)
        assert found is not None
        assert found.id == person.id

    r = await client.post("/api/never-contact", json={"value": PERSONAL})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["person_id"] == str(person.id)
    assert body["emails"] == [PERSONAL, WORK]
    assert await session.scalar(select(func.count()).select_from(Person)) == 1

    # An unsubscribe link sent to the work address, for a candidate that's gone, still finds them.
    await client.delete(f"/api/never-contact/{person.id}")
    token = steps.unsubscribe_token(setup.user.id, setup.user.id, WORK)
    assert (await client.post(f"/u/{token}")).status_code == 200
    person_id = person.id
    session.expire_all()
    stopped = await session.get(Person, person_id)
    assert stopped is not None
    assert stopped.do_not_contact == "opted_out"


def _bounce(intro: Message, *recipients: str) -> mail.Bounce:
    return mail.Bounce(
        gmail_id=f"g-{intro.id}",
        kind="bounce",
        recipients=recipients,
        permanent=True,
        status="5.1.1",
        refs=(intro.id,),
        thread_id=intro.thread_id or "",
    )


async def test_a_bounce_marks_only_that_address_invalid_while_another_is_usable(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await _two_addresses(session, setup, personal_status="verified")
    intro = await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC), thread_id="t-1"
    )
    assert intro.address == PERSONAL
    [reached] = await mail.record_bounce(session, setup.user.id, _bounce(intro, PERSONAL), MAILBOX)
    await session.commit()
    assert reached.do_not_contact is None
    assert reached.profile != Profile()
    assert {r.email: r.status for r in reached.emails} == {
        PERSONAL: "invalid",
        WORK: "verified",
    }
    await session.refresh(c)
    assert c.stage not in ("declined", "bounced")
    await session.refresh(intro)
    assert intro.status == "sent"
    said = await session.scalar(select(Activity).where(Activity.verb == "person.address_bounced"))
    assert said is not None
    assert (await activity.describe(session, [said]))[said.id] == (
        "An email to Maya Okafor bounced, so Parley will write to their next address"
    )


async def test_a_bounce_from_the_last_usable_address_stops_the_person(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await _two_addresses(session, setup, personal_status="verified", work_status="invalid")
    intro = await outreach.message(
        session, setup, c, status="sent", sent_at=datetime.now(UTC), thread_id="t-1"
    )
    [stopped] = await mail.record_bounce(session, setup.user.id, _bounce(intro, PERSONAL), MAILBOX)
    await session.commit()
    assert stopped.do_not_contact == "bounced"
    assert stopped.profile == Profile()
    assert {r.status for r in stopped.emails} == {"invalid"}


async def test_after_a_bounce_the_sequence_carries_on_at_the_next_address_on_a_new_thread(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await _two_addresses(session, setup, personal_status="verified", work_status=None)
    assert await _sent_to(session, setup, c, "step:0") == f"Maya Okafor <{PERSONAL}>"
    intro = await session.scalar(select(Message).where(Message.key == "step:0"))
    assert intro is not None
    first = FakeGmail.sent[-1]
    await mail.record_bounce(session, setup.user.id, _bounce(intro, PERSONAL), MAILBOX)
    c.stage = "contacted"
    await session.commit()

    # The work address hasn't been checked: it's verified (one credit), then used, on its own
    # thread rather than as a reply to an email that never arrived.
    assert await _sent_to(session, setup, c, "step:1") == f"Maya Okafor <{WORK}>"
    follow = FakeGmail.sent[-1]
    assert follow.message["In-Reply-To"] is None
    assert follow.thread_id != first.thread_id
    assert await credits.spent(session, setup.search.id) == 1
    m = await session.scalar(select(Message).where(Message.key == "step:1"))
    assert m is not None
    assert m.address == WORK
    await session.refresh(intro)
    assert intro.status == "sent"
    # The People list shows the address the conversation is on now.
    [card] = (
        await client.get("/api/cards", params={"ref": f"people:search:{setup.search.id}:all"})
    ).json()
    [row] = [r for r in card["rows"] if r["candidate_id"] == str(c.id)]
    assert row["reach"]["email"] == WORK


async def test_a_follow_up_to_an_address_that_never_had_the_intro_is_written_to_stand_alone(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await _two_addresses(session, setup, personal_status="verified", work_status="verified")
    await _sent_to(session, setup, c, "step:0")
    person = await outreach.person_of(session, c)
    step = steps.step_info(setup.search.rules.sequence or outreach.SEQUENCE, 1)
    assert step is not None
    before = await work.write_trigger(session, setup.user, setup.search, c, person, step)
    assert "stand on its own" not in before

    intro = await session.scalar(select(Message).where(Message.key == "step:0"))
    assert intro is not None
    await mail.record_bounce(session, setup.user.id, _bounce(intro, PERSONAL), MAILBOX)
    await session.commit()
    after = await work.write_trigger(session, setup.user, setup.search, c, person, step)
    assert f"this one goes to {WORK}" in after
    assert "stand on its own" in after


async def test_the_people_list_shows_the_address_a_conversation_is_on(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, email=WORK)
    assert await _sent_to(session, setup, c, "step:0") == f"Maya Okafor <{WORK}>"
    person = await outreach.person_of(session, c)
    person.emails.append(outreach.address(setup.user, PERSONAL))
    waiting = await outreach.candidate(session, setup, name="Dan Ray", email="dan@x.example")
    dan = await outreach.person_of(session, waiting)
    dan.emails.append(outreach.address(setup.user, "dan.ray@gmail.com"))
    await session.commit()
    [card] = (
        await client.get("/api/cards", params={"ref": f"people:search:{setup.search.id}:all"})
    ).json()
    reach = {r["name"]: r["reach"]["email"] for r in card["rows"]}
    # Maya's conversation is on her work address; Dan hasn't been written to, so personal first.
    assert reach == {"Maya Okafor": WORK, "Dan Ray": "dan.ray@gmail.com"}


async def test_the_person_card_lists_every_address_with_the_one_parley_uses_first(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await _two_addresses(session, setup, personal_status=None)
    [card] = (await client.get("/api/cards", params={"ref": f"person:candidate:{c.id}"})).json()
    assert card["reach"]["email"] == PERSONAL
    assert card["reach"]["email_status"] == "found"
    assert card["reach"]["emails"] == [
        {"email": PERSONAL, "kind": "personal", "status": "found"},
        {"email": WORK, "kind": "work", "status": "verified"},
    ]
