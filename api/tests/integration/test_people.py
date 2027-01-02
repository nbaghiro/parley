"""People and candidates: one person per human per recruiter, proposals, approve and skip, the
never-contact rules and retention; people across searches, the person sheet, and the controls on
one person in a search (pause, resume, send now, cancel in the grace period, take over)."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import addresses, candidates, decisions, drafts, people, replies, signals
from app.activities import search as search_acts
from app.agents.roles import PLANNER
from app.db import get_sessionmaker
from app.demo import payments_brief
from app.people import Incoming
from app.providers import storage
from app.refusals import ActionRefused
from app.replies import Reading
from app.shapes import Exclude, FileRef, NextStep, OriginKind, Profile, Rules, SearchRules, Verdict
from app.signals import RecordingClient
from app.tables import Activity, Candidate, Decision, Message, Person, PersonEmail, Search, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import (
    at_once,
    items,
    obj,
    queued_for_rows,
    resolve,
    run_tool,
    sign_in,
    string,
    verbs,
)
from tests.helpers import card as card_of


def incoming(
    name: str,
    *,
    email: str | None = None,
    linkedin: str | None = None,
    company: str = "Lumen Pay",
    kind: OriginKind = "paste",
    provider_id: str | None = None,
) -> Incoming:
    return Incoming(
        name=name,
        emails=[email] if email else [],
        linkedin=linkedin,
        profile=Profile(title="Staff Engineer", company=company),
        kind=kind,
        provider_id=provider_id,
    )


async def two_searches(session: AsyncSession, make_user: MakeUser) -> tuple[Search, Search]:
    user = await make_user()
    a = Search(user_id=user.id, title="A", brief=payments_brief(), status="running")
    b = Search(user_id=user.id, title="B", brief=payments_brief(), status="running")
    session.add_all([a, b])
    await session.commit()
    return a, b


async def test_finding_someone_again_matches_their_person_row(
    session: AsyncSession, make_user: MakeUser
) -> None:
    a, b = await two_searches(session, make_user)
    url = "https://www.linkedin.com/in/maya-okafor"
    first = await people.add_to_search(
        session, a, [incoming("Maya Okafor", linkedin=url)], actor="you"
    )
    # Found again in another search by email, with the URL: the same person.
    again = await people.add_to_search(
        session,
        b,
        [incoming("Maya O.", email="maya@lumenpay.example", linkedin=url)],
        actor="parley",
    )
    assert len(first.candidates) == len(again.candidates) == 1
    assert first.candidates[0].person_id == again.candidates[0].person_id
    person = await session.get(Person, first.candidates[0].person_id)
    assert person is not None
    assert addresses.emails_of(person) == ["maya@lumenpay.example"]
    assert person.name == "Maya Okafor"
    # In the same search twice: added once.
    twice = await people.add_to_search(
        session, a, [incoming("Maya", email="MAYA@lumenpay.example")], actor="you"
    )
    assert (twice.candidates, twice.already) == ([], 1)
    assert await session.scalar(select(func.count()).select_from(Person)) == 1
    added = (await session.scalars(select(Activity).where(Activity.verb == "people.added"))).all()
    assert [r.data["count"] for r in added] == [1, 1]


async def test_two_searches_finding_the_same_new_person_at_once_share_one_person_row(
    session: AsyncSession, make_user: MakeUser
) -> None:
    a, b = await two_searches(session, make_user)
    url = "https://www.linkedin.com/in/maya-okafor"

    async def add(search: Search) -> people.Added:
        async with get_sessionmaker()() as s:
            found = await s.get(Search, search.id)
            assert found is not None
            out = await people.add_to_search(
                s, found, [incoming("Maya Okafor", linkedin=url)], actor="parley"
            )
            await s.commit()
            return out

    first, second = await asyncio.gather(add(a), add(b))
    assert len(first.candidates) == len(second.candidates) == 1
    assert first.candidates[0].person_id == second.candidates[0].person_id
    assert await session.scalar(select(func.count()).select_from(Person)) == 1


async def test_name_and_company_match_when_nothing_contradicts(
    session: AsyncSession, make_user: MakeUser
) -> None:
    a, _ = await two_searches(session, make_user)
    await people.add_to_search(session, a, [incoming("Sam Rivera")], actor="you")
    # A pasted profile with a URL is the same Sam; one with a different URL is not.
    filled = await people.add_to_search(
        session,
        a,
        [incoming("sam  rivera", linkedin="https://www.linkedin.com/in/sam-rivera")],
        actor="you",
    )
    assert filled.already == 1
    assert filled.matched[0].filled == ["linkedin"]
    other = await people.add_to_search(
        session,
        a,
        [incoming("Sam Rivera", linkedin="https://www.linkedin.com/in/sam-rivera-2")],
        actor="you",
    )
    assert len(other.candidates) == 1
    assert await session.scalar(select(func.count()).select_from(Person)) == 2


async def test_provider_people_get_the_retention_clock_until_they_engage(
    session: AsyncSession, make_user: MakeUser
) -> None:
    a, _ = await two_searches(session, make_user)
    found = await people.add_to_search(
        session, a, [incoming("Ines", kind="pdl", provider_id="pdl-1")], actor="parley"
    )
    [c] = found.candidates
    person = await session.get(Person, c.person_id)
    assert person is not None
    assert person.delete_after is not None
    assert person.origin.key_owner == "parley"
    assert person.origin.provider_id == "pdl-1"
    await candidates.decide(session, a, [(c, person)], "approve", actor="you", why="Good")
    assert person.delete_after is None


async def test_the_retention_sweep(session: AsyncSession, make_user: MakeUser) -> None:
    a, _ = await two_searches(session, make_user)
    found = await people.add_to_search(
        session,
        a,
        [
            incoming("Gone", kind="pdl", email="gone@x.example"),
            incoming("Opted", kind="pdl", email="opted@x.example"),
        ],
        actor="parley",
    )
    rows = [await session.get(Person, c.person_id) for c in found.candidates]
    gone, opted = rows
    assert gone is not None
    assert opted is not None
    await people.stop_contact(session, opted, "opted_out", actor="system", why="Unsubscribed")
    past = datetime.now(UTC) - timedelta(days=1)
    gone.delete_after = past
    opted.delete_after = past
    await session.commit()
    assert await people.sweep(session, a.user_id) == 1
    await session.commit()
    left = (await session.scalars(select(Person))).all()
    # The opted-out person stays, reduced, so finding them again still matches.
    assert [p.name for p in left] == ["Opted"]
    assert left[0].profile == Profile()
    assert addresses.emails_of(left[0]) == ["opted@x.example"]


async def test_an_opt_out_is_reduced_by_the_next_sweep_and_loses_their_files(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """Someone Parley wrote to (so no retention clock) who then opts out is reduced to name,
    email and LinkedIn by the next sweep, and their stored files go (`.docs/data-model.md`
    section 6)."""
    a, _ = await two_searches(session, make_user)
    found = await people.add_to_search(
        session, a, [incoming("Opted", kind="pdl", email="opted@x.example")], actor="parley"
    )
    [c] = found.candidates
    person = await session.get(Person, c.person_id)
    assert person is not None
    await candidates.decide(session, a, [(c, person)], "approve", actor="you", why="Good")
    assert person.delete_after is None
    cv = storage.put(
        a.user_id,
        name="cv.txt",
        content_type="text/plain",
        data=b"A CV",
        pages=None,
        text="A CV",
        person_id=person.id,
    )
    person.origin = person.origin.model_copy(update={"file": FileRef(key=cv.key, name=cv.name)})
    await people.stop_contact(session, person, "opted_out", actor="system", why="Unsubscribed")
    await session.commit()

    assert await people.sweep(session, a.user_id) == 0
    await session.commit()

    await session.refresh(person)
    assert person.profile == Profile()
    assert person.origin.file is None
    assert addresses.emails_of(person) == ["opted@x.example"]
    assert person.delete_after is None
    assert storage.read(a.user_id, cv.key) is None


async def test_an_opt_out_who_writes_again_is_still_reduced(
    session: AsyncSession, make_user: MakeUser
) -> None:
    a, _ = await two_searches(session, make_user)
    found = await people.add_to_search(
        session,
        a,
        [
            incoming("Thanks", kind="pdl", email="thanks@x.example"),
            incoming("Earlier", kind="pdl", email="earlier@x.example"),
        ],
        actor="parley",
    )
    c, _ = found.candidates
    thanks, earlier = [await session.get(Person, f.person_id) for f in found.candidates]
    assert thanks is not None
    assert earlier is not None
    await people.stop_contact(session, thanks, "opted_out", actor="system", why="Unsubscribed")
    await replies.record_reply(
        session, candidate=c, person=thanks, channel="email", body="Thanks, all the best"
    )
    assert thanks.delete_after is not None
    # Opted out before stop_contact set the clock: no delete_after at all.
    earlier.do_not_contact = "opted_out"
    earlier.do_not_contact_at = datetime.now(UTC)
    earlier.delete_after = None
    await session.commit()

    assert await people.sweep(session, a.user_id) == 0
    await session.commit()

    for person in (thanks, earlier):
        await session.refresh(person)
        assert person.profile == Profile()
        assert person.delete_after is None


async def test_proposals_ask_or_approve_by_autonomy(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    strong = await outreach.candidate(session, setup, stage="new")
    weak = await outreach.candidate(
        session,
        setup,
        name="Leah Park",
        stage="new",
        verdicts=[Verdict(line="Location fit", result="met", evidence="")],
    )
    person = await outreach.person_of(session, strong)
    assert strong.fit == 100
    assert weak.fit == 15
    assert await candidates.propose(session, setup.user, setup.search, strong, person) == "asked"
    assert (
        await candidates.propose(
            session, setup.user, setup.search, weak, await outreach.person_of(session, weak)
        )
        == "below"
    )
    # Asking twice finds the same decision.
    await candidates.propose(session, setup.user, setup.search, strong, person)
    assert await session.scalar(select(func.count()).select_from(Decision)) == 1

    setup.search.rules = SearchRules(autonomy="autopilot")
    other = await outreach.candidate(session, setup, name="Dan Ray", stage="new")
    run_id = uuid.uuid4()
    outcome = await candidates.propose(
        session,
        setup.user,
        setup.search,
        other,
        await outreach.person_of(session, other),
        run_id=run_id,
    )
    assert outcome == "approved"
    assert other.stage == "approved"
    # The approval is traced to the Sourcer's run that made it.
    approved = await session.scalar(
        select(Activity).where(
            Activity.candidate_id == other.id, Activity.verb == "candidate.approved"
        )
    )
    assert approved is not None
    assert approved.run_id == run_id


async def test_approving_on_the_card_resolves_the_decision(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="new")
    await candidates.propose(
        session, setup.user, setup.search, c, await outreach.person_of(session, c)
    )
    await session.commit()
    key = f"person:candidate:{c.id}"
    [card] = (await client.get("/api/cards", params={"ref": key})).json()
    assert card["proposed"] is True
    assert card["decision_id"] is not None
    assert card["fit"] == 100
    r = await client.post("/api/act", json={"verb": "approve", "ref": key})
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "approved"
    assert r.json()["decision_id"] is None
    d = await session.scalar(select(Decision))
    assert d is not None
    await session.refresh(d)
    assert (d.status, d.answer) == ("resolved", {"approve": True})
    row = await session.scalar(select(Activity).where(Activity.verb == "candidate.approved"))
    assert row is not None
    assert row.actor == "you"
    assert row.candidate_id == c.id


async def test_moving_back_from_approved_cancels_what_hadnt_gone(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="approved")
    m = await outreach.message(session, setup, c, status="draft")
    r = await client.post("/api/act", json={"verb": "undo", "ref": f"person:candidate:{c.id}"})
    assert r.status_code == 200
    assert r.json()["stage"] == "new"
    await session.refresh(m)
    assert m.status == "cancelled"
    assert [s.name for s in sent.sent if s.workflow_id == f"candidate:{c.id}"] == ["stop"]
    # Back in review, with a fresh decision so it's in Needs you again.
    assert (await client.get("/api/needs/count")).json()["total"] == 1
    # Activity uses the same words as the button and its note.
    page = (await client.get("/api/activity", params={"candidate": str(c.id)})).json()
    assert page["entries"][0]["text"] == "Moved Maya Okafor back to waiting"


async def test_moving_back_someone_the_exclusions_rule_out_doesnt_ask_about_them_again(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="skipped", company="Coastline")
    setup.user.rules = setup.user.rules.model_copy(
        update={"exclude": Exclude(companies=["Coastline"], domains=[])}
    )
    await session.commit()
    r = await client.post("/api/act", json={"verb": "undo", "ref": f"person:candidate:{c.id}"})
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "new"
    assert r.json()["can_approve"] is False
    assert r.json()["decision_id"] is None
    assert (await client.get("/api/needs/count")).json()["total"] == 0


async def _handed_off(session: AsyncSession, setup: outreach.Setup, c: Candidate) -> Decision:
    user = await session.get(User, setup.user.id)
    assert user is not None
    r = await outreach.reply(session, setup, c, body="Keen to talk!")
    t = await replies.owned_reply(session, user, r.id)
    assert t is not None
    await replies.apply_reading(session, user, t, Reading("interested", "Keen.", None))
    await session.commit()
    d = await decisions.open_one(session, user_id=user.id, kind="handoff", candidate_id=c.id)
    assert d is not None
    return d


@pytest.mark.parametrize("second", ["resolve", "handled", "take_over"])
async def test_a_hand_off_answered_twice_at_once_is_answered_once(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, second: str
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="replied")
    d = await _handed_off(session, setup, c)
    key = f"person:candidate:{c.id}"
    other = (
        resolve(client, d.id, "handled")
        if second == "handled"
        else client.post("/api/act", json={"verb": second, "ref": key})
    )

    rs = await at_once(
        select(Decision.id).where(Decision.id == d.id).with_for_update(),
        client.post("/api/act", json={"verb": "resolve", "ref": key}),
        other,
    )

    assert [r.status_code for r in rs] == [200, 409], [r.text for r in rs]
    counts = await verbs(session, c.id)
    assert counts.get("candidate.handed_off") == 1
    assert (counts.get("handoff.handled"), counts.get("reply.taken_over")) == (1, None)
    await session.refresh(d)
    assert d.answer == {"handled": True, "reply_myself": False}


@pytest.mark.parametrize(
    ("verb", "statuses", "verb_row"),
    [
        ("pause", [200, 200], "candidate.paused"),
        ("take_over", [200, 409], "reply.taken_over"),
    ],
)
async def test_the_same_person_action_twice_at_once_acts_once(
    client: AsyncClient,
    make_user: MakeUser,
    session: AsyncSession,
    verb: str,
    statuses: list[int],
    verb_row: str,
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="contacted")
    act = {"verb": verb, "ref": f"person:candidate:{c.id}"}

    rs = await at_once(
        select(Candidate.id).where(Candidate.id == c.id).with_for_update(),
        client.post("/api/act", json=act),
        client.post("/api/act", json=act),
    )

    assert [r.status_code for r in rs] == statuses, [r.text for r in rs]
    assert (await verbs(session, c.id)).get(verb_row) == 1


async def test_decisions_are_all_or_none_and_say_why(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    new = await outreach.candidate(session, setup, stage="new")
    talking = await outreach.candidate(session, setup, name="Dan Ray", stage="contacted")
    ref = f"people:search:{setup.search.id}"
    r = await client.post(
        "/api/act",
        json={
            "verb": "approve",
            "ref": ref,
            "args": {"candidate_ids": [str(new.id), str(talking.id)]},
        },
    )
    assert r.status_code == 409
    assert r.json()["detail"]["message"] == (
        "Dan Ray is already contacted, so they can't be approved."
    )
    await session.refresh(new)
    assert new.stage == "new"


async def test_never_contact_stops_everything_waiting(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="approved")
    m = await outreach.message(session, setup, c, status="approved")
    await decisions.ask(
        session,
        user_id=setup.user.id,
        kind="message",
        workflow_id=f"candidate:{c.id}",
        key="message:step:0",
        candidate_id=c.id,
        message_id=m.id,
    )
    person = await outreach.person_of(session, c)
    stopped = await people.stop_contact(
        session, person, "by_you", actor="you", why="On your never-contact list"
    )
    await session.commit()
    assert [x.id for x in stopped.ended] == [c.id]
    await session.refresh(m)
    await session.refresh(c)
    assert (m.status, c.stage) == ("cancelled", "declined")
    assert (
        await session.scalar(
            select(func.count()).select_from(Decision).where(Decision.status == "open")
        )
        == 0
    )
    # A stronger reason replaces the recruiter's own, and can't be lifted.
    await people.stop_contact(session, person, "bounced", actor="system", why="Bounced")
    assert person.do_not_contact == "bounced"
    assert not await people.allow_contact(session, person)
    await signals.deliver(session)
    assert [s.name for s in sent.sent] == ["stop"]


def test_exclusions_by_company_and_domain() -> None:
    rules = Rules(exclude=Exclude(companies=["Lumen  Pay"], domains=["@acme.example"]))

    def held(email: str) -> list[PersonEmail]:
        return [PersonEmail(email=email, kind="work", source="paste")]

    lumen = Person(name="M", emails=held("m@x.example"), profile=Profile(company="lumen pay"))
    acme = Person(
        name="A",
        emails=[*held("a@gmail.com"), *held("a@eu.acme.example")],
        profile=Profile(),
    )
    fine = Person(name="F", emails=held("f@acme.examples"), profile=Profile())
    assert people.excluded(rules, lumen) == "lumen pay is on your excluded companies."
    assert people.excluded(rules, acme) == "eu.acme.example is on your excluded domains."
    assert people.excluded(rules, fine) is None


async def test_the_people_card_and_the_person_card(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    strong = await outreach.candidate(session, setup, stage="new")
    await outreach.candidate(session, setup, name="Unscored", stage="new", verdicts=[])
    [card] = (
        await client.get("/api/cards", params={"ref": f"people:search:{setup.search.id}"})
    ).json()
    assert card["filter"] == "proposed"
    assert card["total"] == 1
    assert card["counts"]["new"] == 2
    assert card["counts"]["all"] == 2
    [row] = card["rows"]
    assert row["candidate_id"] == str(strong.id)
    assert row["reach"]["email_status"] == "verified"
    [person] = (
        await client.get("/api/cards", params={"ref": f"person:candidate:{strong.id}"})
    ).json()
    assert person["origin"]["kind"] == "paste"
    assert person["do_not_contact"] is None
    assert [v["result"] for v in person["verdicts"]] == ["met"] * 4
    assert person["can_approve"]
    assert person["can_skip"]
    assert not person["can_log_reply"]
    r = await client.post(
        "/api/act", json={"verb": "pause", "ref": f"person:candidate:{strong.id}"}
    )
    assert r.json()["paused"] is True


async def test_a_closed_search_keeps_its_people(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="new")
    setup.search.status = "closed"
    setup.search.closed_reason = "filled"
    await session.commit()
    r = await client.post("/api/act", json={"verb": "approve", "ref": f"person:candidate:{c.id}"})
    assert r.status_code == 409
    assert "closed" in r.json()["detail"]["message"]
    rows = await session.scalar(select(func.count()).select_from(Message))
    assert rows == 0
    assert (await session.get(Candidate, c.id)) is not None


async def test_the_sweep_removes_a_closed_searchs_files_after_30_days(
    session: AsyncSession, make_user: MakeUser
) -> None:
    a, b = await two_searches(session, make_user)
    files = {
        s.id: storage.put(
            s.user_id,
            name="jd.txt",
            content_type="text/plain",
            data=b"The role",
            pages=None,
            text="The role",
            search_id=s.id,
        )
        for s in (a, b)
    }
    now = datetime.now(UTC)
    a.status, a.closed_reason, a.closed_at = "closed", "filled", now - timedelta(days=31)
    b.status, b.closed_reason, b.closed_at = "closed", "filled", now - timedelta(days=5)
    await session.commit()
    await people.sweep(session, a.user_id, now)
    await session.commit()
    assert storage.read(a.user_id, files[a.id].key) is None
    assert storage.read(b.user_id, files[b.id].key) == b"The role"
    removed = await session.scalar(
        select(func.count()).select_from(Activity).where(Activity.verb == "search.files_removed")
    )
    assert removed == 1
    await people.sweep(session, a.user_id, now)
    await session.commit()
    again = await session.scalar(
        select(func.count()).select_from(Activity).where(Activity.verb == "search.files_removed")
    )
    assert again == 1


async def _second_search(session: AsyncSession, setup: outreach.Setup) -> Search:
    other = Search(
        user_id=setup.user.id,
        title="Staff Engineer, Ledger",
        brief=payments_brief(),
        status="running",
        started_at=datetime.now(UTC),
    )
    session.add(other)
    await session.commit()
    return other


async def test_people_across_searches_filtered_by_stage_search_and_name(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    other = await _second_search(session, setup)
    maya = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(session, setup, maya, status="sent", sent_at=datetime.now(UTC))
    maya.next_step = NextStep(
        kind="send", label="Follow-up", at=datetime.now(UTC) + timedelta(days=2)
    )
    await session.commit()
    await outreach.candidate(session, setup, name="Dan Ray", stage="new")
    await outreach.candidate(session, setup, name="Leah Park", stage="new", search=other)

    page = (await client.get("/api/people")).json()
    assert [p["name"] for p in page["people"]] == ["Leah Park", "Dan Ray", "Maya Okafor"]
    assert page["total"] == 3
    assert page["counts"]["new"] == 2
    assert page["counts"]["contacted"] == 1
    first = page["people"][2]
    assert first["search_title"] == "Senior Backend Engineer, Payments"
    assert first["next_step_line"].startswith("Follow-up sends ")
    assert first["next_step_line"].endswith(" unless Maya replies")
    assert first["card_key"] == f"person:candidate:{maya.id}"
    # Someone new with nothing planned waits for approval, or sits below the fit line.
    dan = page["people"][1]
    assert dan["next_step_line"] == "Waiting for your approval"
    leah = await session.get(Candidate, uuid.UUID(page["people"][0]["candidate_id"]))
    assert leah is not None
    leah.fit = 10
    await session.commit()
    again = (await client.get("/api/people", params={"stage": "new"})).json()
    assert [p["next_step_line"] for p in again["people"]] == [
        "Below the fit line",
        "Waiting for your approval",
    ]

    new = (await client.get("/api/people", params={"stage": "new"})).json()
    assert [p["name"] for p in new["people"]] == ["Leah Park", "Dan Ray"]
    assert new["total"] == 2
    both = await client.get("/api/people", params=[("stage", "new"), ("stage", "contacted")])
    assert both.json()["total"] == 3
    in_other = (await client.get("/api/people", params={"search": str(other.id)})).json()
    assert [p["name"] for p in in_other["people"]] == ["Leah Park"]
    assert in_other["counts"]["new"] == 1
    assert in_other["counts"]["contacted"] == 0
    named = (await client.get("/api/people", params={"q": "may"})).json()
    assert [p["name"] for p in named["people"]] == ["Maya Okafor"]
    for literal in ("%", "_", "M_ya"):
        matched = (await client.get("/api/people", params={"q": literal})).json()
        assert matched["people"] == [], literal

    one = (await client.get("/api/people", params={"limit": 2})).json()
    assert len(one["people"]) == 2
    assert one["before"] == one["people"][-1]["candidate_id"]
    rest = (await client.get("/api/people", params={"before": one["before"]})).json()
    assert [p["name"] for p in rest["people"]] == ["Maya Okafor"]
    assert rest["before"] is None
    assert (await client.get("/api/people", params={"stage": "lost"})).status_code == 422


async def test_contacted_counts_everyone_emailed_and_handed_off_counts_a_waiting_hand_off(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(session, setup, maya, status="sent", sent_at=datetime.now(UTC))
    ana = await outreach.candidate(session, setup, name="Ana Lee", stage="interested")
    await outreach.message(session, setup, ana, status="sent", sent_at=datetime.now(UTC))
    await outreach.reply(session, setup, ana, body="Happy to talk.", intent="interested")
    await decisions.ask(
        session,
        user_id=setup.user.id,
        kind="handoff",
        workflow_id=signals.candidate_workflow(ana.id),
        key=f"handoff:{ana.id}",
        search_id=setup.search.id,
        candidate_id=ana.id,
        payload={"why": "Interested", "rule": ""},
        label="Handed to you",
    )
    # Approved with the intro drafted but not sent: not contacted yet.
    dan = await outreach.candidate(session, setup, name="Dan Ray", stage="approved")
    await outreach.message(session, setup, dan, status="approved")
    await session.commit()

    page = (await client.get("/api/people")).json()
    assert page["everyone"] == 3
    assert page["counts"]["contacted"] == 2
    assert page["counts"]["handed_off"] == 1
    assert page["counts"]["interested"] == 1
    contacted = (await client.get("/api/people", params={"stage": "contacted"})).json()
    assert sorted(p["name"] for p in contacted["people"]) == ["Ana Lee", "Maya Okafor"]
    assert contacted["total"] == 2
    handed = (await client.get("/api/people", params={"stage": "handed_off"})).json()
    assert [(p["name"], p["handoff_waiting"]) for p in handed["people"]] == [("Ana Lee", True)]

    pipeline = (await client.get(f"/api/searches/{setup.search.id}")).json()["pipeline"]
    assert (pipeline["contacted"], pipeline["handed_off"]) == (2, 1)
    funnel = obj((await card_of(client, f"stats:search:{setup.search.id}"))["funnel"])
    assert (funnel["contacted"], funnel["handed_off"]) == (2, 1)
    shown = await card_of(client, f"people:search:{setup.search.id}:contacted")
    assert sorted(string(obj(r)["name"]) for r in items(shown["rows"])) == [
        "Ana Lee",
        "Maya Okafor",
    ]
    assert obj(shown["counts"])["contacted"] == 2


async def test_the_person_sheet_shows_every_search_and_the_timeline(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    other = await _second_search(session, setup)
    maya = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(session, setup, maya, status="sent", sent_at=datetime.now(UTC))
    p = await outreach.person_of(session, maya)
    again = Candidate(user_id=setup.user.id, search_id=other.id, person_id=p.id, stage="new")
    session.add(again)
    await session.commit()

    sheet = (await client.get(f"/api/people/{p.id}")).json()
    assert sheet["name"] == "Maya Okafor"
    assert sheet["reach"]["email_status"] == "verified"
    assert [c["search_title"] for c in sheet["candidates"]] == [
        "Staff Engineer, Ledger",
        "Senior Backend Engineer, Payments",
    ]
    contacted = sheet["candidates"][1]
    assert contacted["stage"] == "contacted"
    assert contacted["can_pause"] is True
    assert contacted["can_take_over"] is True
    assert contacted["next_step_line"] == "Nothing planned"
    timeline = (await client.get(f"/api/people/{p.id}/timeline")).json()
    assert [t["message"]["status"] for t in timeline] == ["sent"]

    # The timeline spans their searches, a closed one included.
    earlier = Search(
        user_id=setup.user.id, title="Earlier", status="closed", closed_reason="filled"
    )
    session.add(earlier)
    await session.flush()
    before = Candidate(
        user_id=setup.user.id, search_id=earlier.id, person_id=p.id, stage="contacted"
    )
    session.add(before)
    await session.commit()
    await outreach.message(session, setup, before, status="sent", sent_at=datetime.now(UTC))
    await outreach.message(session, setup, again)
    timeline = (await client.get(f"/api/people/{p.id}/timeline")).json()
    assert [(t["search_title"], t["message"]["status"]) for t in timeline] == [
        ("Senior Backend Engineer, Payments", "sent"),
        ("Earlier", "sent"),
        ("Staff Engineer, Ledger", "draft"),
    ]

    # Never contact from Ground rules takes them out of every search they're in.
    r = await client.post("/api/never-contact", json={"value": "maya@lumenpay.example"})
    assert r.status_code == 201, r.text
    sheet = (await client.get(f"/api/people/{p.id}")).json()
    assert sheet["do_not_contact"] == "by_you"
    assert {c["stage"] for c in sheet["candidates"]} == {"declined"}


def _person_action(client: AsyncClient, c: Candidate) -> Callable[[str], Awaitable[Response]]:
    """Press one of the person card's buttons, the way the card does."""

    async def act(verb: str) -> Response:
        return await client.post("/api/act", json={"verb": verb, "ref": f"person:candidate:{c.id}"})

    return act


async def test_pause_resume_and_send_now_on_one_person(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="contacted")
    await outreach.message(session, setup, maya, status="sent", sent_at=datetime.now(UTC))
    act = _person_action(client, maya)

    r = await act("pause")
    assert r.status_code == 200, r.text
    assert r.json()["paused"] is True
    assert r.json()["can_resume"] is True
    refused = await act("send_now")
    assert refused.status_code == 409
    assert refused.json()["detail"]["message"] == "Maya Okafor is paused. Resume them first."
    r = await act("resume")
    assert r.json()["paused"] is False
    assert r.json()["can_send_now"] is True
    assert (await act("send_now")).status_code == 200
    assert (await act("archive")).status_code == 422


@pytest.mark.parametrize(
    ("autonomy", "offered"), [("everything", False), ("intros", False), ("autopilot", True)]
)
async def test_just_approved_reads_as_the_intro_being_written(
    client: AsyncClient,
    make_user: MakeUser,
    session: AsyncSession,
    autonomy: str,
    offered: bool,
) -> None:
    """Right after Approve the intro is being written. When the recruiter approves it first,
    Send now has nothing to act on until it's written, so it isn't offered."""
    setup = await outreach.ready(session, make_user, autonomy=autonomy)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    r = await _person_action(client, maya)("approve")
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["stage"] == "approved"
    assert card["next_step_line"] == "Writing the intro"
    assert card["can_send_now"] is offered
    [row] = (await client.get("/api/people")).json()["people"]
    assert row["next_step_line"] == "Writing the intro"
    if not offered:
        refused = await _person_action(client, maya)("send_now")
        assert refused.status_code == 409
        message = refused.json()["detail"]["message"]
        assert message == "There's nothing waiting to go to Maya Okafor."


async def test_cancel_in_the_grace_period_puts_the_email_back_to_approve(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup)
    m = await outreach.message(session, setup, maya, status="approved")
    act = _person_action(client, maya)

    card = (await client.get("/api/cards", params={"ref": f"draft:message:{m.id}"})).json()[0]
    assert card["can_cancel"] is True
    r = await act("cancel")
    assert r.status_code == 200, r.text
    assert r.json()["waiting_message_id"] is None
    assert r.json()["can_cancel"] is False
    await session.refresh(m)
    assert m.status == "draft"
    asked = await decisions.open_one(
        session, user_id=setup.user.id, kind="message", message_id=m.id
    )
    assert asked is not None
    again = await act("cancel")
    assert again.status_code == 409
    assert again.json()["detail"]["message"] == "Nothing is waiting to go to Maya Okafor."


async def test_take_over_hands_the_person_over_and_stops_what_was_waiting(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="contacted")
    follow_up = await outreach.message(session, setup, maya, key="step:1")

    r = await _person_action(client, maya)("take_over")
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "handed_off"
    assert r.json()["can_take_over"] is False
    await session.refresh(follow_up)
    assert follow_up.status == "cancelled"

    dan = await outreach.candidate(session, setup, name="Dan Ray")
    refused = await _person_action(client, dan)("take_over")
    assert refused.status_code == 409
    assert "hasn't been written to yet" in refused.json()["detail"]["message"]


async def test_take_over_answers_an_open_reply(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    user = await session.get(User, setup.user.id)
    assert user is not None
    maya = await outreach.candidate(session, setup, stage="replied")
    reply = await outreach.reply(session, setup, maya)
    t = await replies.owned_reply(session, user, reply.id)
    assert t is not None
    await replies.apply_reading(session, user, t, Reading("question", "Asks about on-call.", None))
    await session.commit()

    r = await _person_action(client, maya)("take_over")
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "handed_off"
    done = (await client.get("/api/decisions", params={"status": "resolved"})).json()
    assert [x["text"] for x in done["decisions"]] == ["Took over the conversation with Maya Okafor"]


async def test_excluded_people_are_not_proposed_approved_or_drafted(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """The account's exclusions hold where decisions are made, not only at send time: nobody at
    an excluded company is asked about, approved by Autopilot, approved by hand or drafted."""
    setup = await outreach.ready(
        session, make_user, autonomy="autopilot", exclude=Exclude(companies=["lumen pay"])
    )
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    dan = await outreach.candidate(session, setup, name="Dan Ray", stage="new", company="Fernpay")
    maya_p = await outreach.person_of(session, maya)
    assert await candidates.propose(session, setup.user, setup.search, maya, maya_p) == "left_out"
    assert maya.stage == "new"
    setup.search.rules = SearchRules(autonomy="intros")
    assert await candidates.propose(session, setup.user, setup.search, maya, maya_p) == "left_out"
    assert await session.scalar(select(func.count()).select_from(Decision)) == 0
    await session.commit()

    r = await client.post(
        "/api/act", json={"verb": "approve", "ref": f"person:candidate:{maya.id}"}
    )
    assert r.status_code == 409
    assert r.json()["detail"]["message"] == "Lumen Pay is on your excluded companies."
    await session.refresh(maya)
    assert maya.stage == "new"

    # Kept back by Autopilot, then the pipeline has room: only Dan is approved.
    setup.search.rules = SearchRules(autonomy="autopilot")
    await session.commit()
    assert await search_acts.rescore(str(setup.search.id)) == 1
    await session.refresh(maya)
    await session.refresh(dan)
    assert (maya.stage, dan.stage) == ("new", "approved")

    # Someone approved before the exclusion isn't drafted for.
    approved = await outreach.candidate(session, setup, name="Leah Park", stage="approved")
    with pytest.raises(ActionRefused, match="Lumen Pay is on your excluded companies"):
        await drafts.draft_step(
            session,
            setup.user,
            setup.search,
            approved,
            await outreach.person_of(session, approved),
            channel="email",
            subject_line="Payments at Northwind",
            body="Hi Leah, your ledger work stood out.",
        )
    assert await session.scalar(select(func.count()).select_from(Message)) == 0


async def test_adding_an_exclusion_withdraws_what_waits_for_those_people(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    new = await outreach.candidate(session, setup, stage="new")
    await candidates.propose(
        session, setup.user, setup.search, new, await outreach.person_of(session, new)
    )
    approved = await outreach.candidate(
        session, setup, name="Leah Park", stage="approved", email="leah@acme.example"
    )
    draft = await outreach.message(session, setup, approved, status="draft")
    await decisions.ask(
        session,
        user_id=setup.user.id,
        kind="message",
        workflow_id=signals.candidate_workflow(approved.id),
        key="message:step:0",
        search_id=setup.search.id,
        candidate_id=approved.id,
        message_id=draft.id,
    )
    talking = await outreach.candidate(session, setup, name="Sam Wu", stage="contacted")
    failed = await outreach.message(session, setup, talking, status="failed", key="step:1")
    other = await outreach.candidate(session, setup, name="Dan Ray", stage="new", company="Fernpay")
    await candidates.propose(
        session, setup.user, setup.search, other, await outreach.person_of(session, other)
    )
    await session.commit()
    sent.sent.clear()

    rules = (await client.get("/api/settings")).json()
    rules["exclude"] = {"companies": ["Lumen Pay"], "domains": ["acme.example"]}
    r = await client.put("/api/settings", json=rules)
    assert r.status_code == 200, r.text

    for m in (draft, failed):
        await session.refresh(m)
        assert m.status == "cancelled"
    still = (
        await session.scalars(select(Decision.candidate_id).where(Decision.status == "open"))
    ).all()
    assert still == [other.id]
    for c, stage in ((new, "new"), (approved, "approved"), (talking, "contacted")):
        await session.refresh(c)
        assert c.stage == stage
    stopped = {s.workflow_id for s in sent.named("stop")}
    assert stopped == {f"candidate:{approved.id}", f"candidate:{talking.id}"}
    assert (await client.get("/api/needs/count")).json()["total"] == 1

    # Saving the same exclusions again changes nothing.
    sent.sent.clear()
    assert (await client.put("/api/settings", json=r.json())).status_code == 200
    assert sent.named("stop") == []


async def test_never_contact_cancels_a_failed_send_too(
    session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    m = await outreach.message(session, setup, c, status="failed", key="step:1")
    person = await outreach.person_of(session, c)
    stopped = await people.stop_contact(session, person, "opted_out", actor="system", why="Asked")
    await session.commit()
    await session.refresh(m)
    assert m.status == "cancelled"
    assert stopped.cancelled == [m.id]


async def test_reducing_someone_blanks_what_their_scores_quoted(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """The verdicts' evidence is quoted from the profile, so it goes when the profile does."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="contacted")
    person = await outreach.person_of(session, c)
    await people.stop_contact(session, person, "opted_out", actor="system", why="Unsubscribed")
    await session.commit()

    assert await people.sweep(session, setup.user.id) == 0
    await session.commit()
    await session.refresh(c)
    assert [v.evidence for v in c.verdicts] == ["", "", "", ""]
    assert [v.result for v in c.verdicts] == ["met"] * 4
    assert c.fit == 100

    # A person reduced before the evidence was blanked is picked up by the next sweep.
    c.verdicts = list(outreach.VERDICTS)
    await session.commit()
    await people.sweep(session, setup.user.id)
    await session.commit()
    await session.refresh(c)
    assert [v.evidence for v in c.verdicts] == ["", "", "", ""]


async def test_two_decisions_on_one_person_at_once_take_turns(
    session: AsyncSession, make_user: MakeUser
) -> None:
    """Approve and skip land together: the skip waits for the approval and moves the person on
    from approved, so what was started is stopped again."""
    setup = await outreach.ready(session, make_user)
    c = await outreach.candidate(session, setup, stage="new")
    await candidates.propose(
        session, setup.user, setup.search, c, await outreach.person_of(session, c)
    )
    await session.commit()
    maker = get_sessionmaker()
    async with maker() as first, maker() as second:
        a = await first.get(Search, setup.search.id)
        b = await second.get(Search, setup.search.id)
        assert a is not None
        assert b is not None
        # Both read the person while they're still new.
        approving = await candidates.in_search(first, a, [c.id])
        skipping = await candidates.in_search(second, b, [c.id])
        assert await candidates.decide(first, a, approving, "approve", actor="you", why="A") == 1
        skip = asyncio.create_task(
            candidates.decide(second, b, skipping, "skip", actor="you", why="B")
        )
        await queued_for_rows(1)
        assert not skip.done()
        await first.commit()
        assert await skip == 1
        await second.commit()
    await session.refresh(c)
    assert c.stage == "skipped"
    moves = (
        await session.scalars(
            select(Activity.data["from"].astext)
            .where(Activity.candidate_id == c.id, Activity.verb.like("candidate.%"))
            .order_by(Activity.created_at)
        )
    ).all()
    assert moves == ["new", "approved"]


async def test_the_cards_dont_offer_approving_someone_parley_may_not_contact(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user, exclude=Exclude(companies=["lumen pay"]))
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    dan = await outreach.candidate(session, setup, name="Dan Ray", stage="new", company="Fernpay")
    leah = await outreach.candidate(
        session, setup, name="Leah Park", stage="new", company="Fernpay"
    )
    leah_p = await outreach.person_of(session, leah)
    leah_p.do_not_contact = "by_you"
    leah_p.do_not_contact_at = datetime.now(UTC)
    await session.commit()

    async def card(ref: str) -> dict[str, object]:
        [got] = (await client.get("/api/cards", params={"ref": ref})).json()
        assert isinstance(got, dict)
        return got

    for c, offered in ((maya, False), (dan, True), (leah, False)):
        person = await card(f"person:candidate:{c.id}")
        assert (person["can_approve"], person["proposed"]) == (offered, offered)
    people = await card(f"people:search:{setup.search.id}:new")
    rows = people["rows"]
    assert isinstance(rows, list)
    by_name = {r["name"]: (r["can_approve"], r["proposed"]) for r in rows}
    assert by_name == {
        "Maya Okafor": (False, False),
        "Dan Ray": (True, True),
        "Leah Park": (False, False),
    }
    counts = people["counts"]
    assert isinstance(counts, dict)
    assert counts["proposed"] == 1

    # The Planner's view of the pipeline follows the same rule.
    _, result, failed = await run_tool(
        session,
        setup.user,
        setup.search,
        "read_pipeline",
        {"search_id": str(setup.search.id), "filter": "proposed"},
        role=PLANNER,
    )
    assert not failed
    assert isinstance(result, dict)
    proposed = result["people"]
    assert isinstance(proposed, list)
    assert [r["name"] for r in proposed if isinstance(r, dict)] == ["Dan Ray"]


async def _exclude(client: AsyncClient, companies: list[str], domains: list[str]) -> None:
    rules = (await client.get("/api/settings")).json()
    rules["exclude"] = {"companies": companies, "domains": domains}
    r = await client.put("/api/settings", json=rules)
    assert r.status_code == 200, r.text


async def _resume_cards(client: AsyncClient) -> list[Any]:
    needs = (await client.get("/api/needs")).json()
    [suggestions] = [g for g in needs["groups"] if g["key"] == "proposals"]
    return [i["data"] for i in suggestions["items"] if i["type"] == "resume"]


async def test_lifting_an_exclusion_offers_the_people_it_stopped_back(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    """One card lists everyone a lifted exclusion had stopped, and a second lift while it's
    open adds to the same card. Resume picks each of them up where they stopped: the person
    waiting for review is asked about again and the sequences start again."""
    setup = await outreach.ready(session, make_user, autonomy="intros")
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    await candidates.propose(
        session, setup.user, setup.search, maya, await outreach.person_of(session, maya)
    )
    leah = await outreach.candidate(
        session, setup, name="Leah Park", company="Acme", email="leah@acme.example"
    )
    intro = await outreach.message(session, setup, leah, status="draft")
    sam = await outreach.candidate(session, setup, name="Sam Wu", stage="contacted")
    await outreach.message(session, setup, sam, status="failed", key="step:1")
    await session.commit()

    await _exclude(client, ["Lumen Pay"], ["acme.example"])
    assert await _resume_cards(client) == []
    await session.refresh(intro)
    assert intro.status == "cancelled"

    await _exclude(client, [], ["acme.example"])
    [card] = await _resume_cards(client)
    assert [p["name"] for p in card["people"]] == ["Maya Okafor", "Sam Wu"]
    [d] = (await client.get("/api/decisions", params={"kind": "resume"})).json()["decisions"]
    assert d["answers"] == ["resume", "dismiss"]
    assert d["text"] == "Pick up 2 people an exclusion had stopped"
    [needs] = (await client.get("/api/cards", params={"ref": f"needs:user:{setup.user.id}"})).json()
    lines = {g["key"]: g["line"] for g in needs["groups"]}
    assert lines["proposals"] == "People an exclusion had stopped can be picked up again"

    await _exclude(client, [], [])
    [card] = await _resume_cards(client)
    assert card["decision_id"] == d["id"]
    assert [p["name"] for p in card["people"]] == ["Maya Okafor", "Leah Park", "Sam Wu"]

    sent.sent.clear()
    r = await resolve(client, d["id"], "resume")
    assert r.status_code == 200, r.text
    resumed = await card_of(client, d["card_key"])
    assert (resumed["status"], resumed["resumed"]) == ("resolved", True)
    assert r.json()["decisions"][0]["text"] == "Picked up 3 people again"
    started = {s.workflow_id for s in sent.named("CandidateWorkflow")}
    assert started == {signals.candidate_workflow(leah.id), signals.candidate_workflow(sam.id)}
    asked = await decisions.open_for(session, user_id=setup.user.id, kind="person")
    assert [a.candidate_id for a in asked] == [maya.id]
    restarted = (
        await session.scalars(
            select(Activity.candidate_id).where(Activity.verb == "candidate.restarted")
        )
    ).all()
    assert set(restarted) == {maya.id, leah.id, sam.id}

    again = await resolve(client, d["id"], "resume")
    assert again.status_code == 409


async def test_a_lift_undone_or_dismissed_leaves_the_people_stopped(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    sign_in(client, setup.user)
    leah = await outreach.candidate(session, setup, name="Leah Park")
    await outreach.message(session, setup, leah, status="draft")
    await session.commit()
    await _exclude(client, ["Lumen Pay"], [])
    await _exclude(client, [], [])
    [card] = await _resume_cards(client)

    # Leaving the company out again takes the card away: nobody on it can be picked up.
    await _exclude(client, ["Lumen Pay"], [])
    assert await _resume_cards(client) == []
    withdrawn = await session.get(Decision, uuid.UUID(str(card["decision_id"])))
    assert withdrawn is not None
    await session.refresh(withdrawn)
    assert withdrawn.status == "withdrawn"

    await _exclude(client, [], [])
    [card] = await _resume_cards(client)
    assert card["decision_id"] != str(withdrawn.id)
    sent.sent.clear()
    r = await client.post("/api/act", json={"verb": "dismiss", "ref": f"resume:{card['ref']}"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["resumed"], r.json()["can_resume"]) == (
        "resolved",
        False,
        False,
    )
    assert sent.named("CandidateWorkflow") == []
    assert (await client.get("/api/needs/count")).json()["total"] == 0


async def test_resuming_someone_who_had_replied_reopens_their_reply(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    """The exclusion cancelled the answer Parley drafted and withdrew the reply decision. Resume
    puts the reply back in Needs you for the recruiter to answer; nothing goes on its own."""
    setup = await outreach.ready(session, make_user, autonomy="autopilot")
    sign_in(client, setup.user)
    sam = await outreach.candidate(session, setup, name="Sam Wu", stage="replied")
    await outreach.message(
        session, setup, sam, status="sent", sent_at=datetime.now(UTC) - timedelta(days=2)
    )
    reply = await outreach.reply(session, setup, sam, intent="question")
    answer = await outreach.message(session, setup, sam, key=f"answer:{reply.id}")
    await decisions.ask(
        session,
        user_id=setup.user.id,
        kind="reply",
        workflow_id=signals.candidate_workflow(sam.id),
        key=f"reply:{reply.id}",
        search_id=setup.search.id,
        candidate_id=sam.id,
        message_id=answer.id,
        payload={"reply_id": str(reply.id), "intent": "question", "summary": "Asks about on-call."},
    )
    await session.commit()

    await _exclude(client, ["Lumen Pay"], [])
    await _exclude(client, [], [])
    [card] = await _resume_cards(client)
    assert [(p["name"], p["stage"]) for p in card["people"]] == [("Sam Wu", "replied")]

    sent.sent.clear()
    r = await resolve(client, card["decision_id"], "resume")
    assert r.status_code == 200, r.text
    [reopened] = await decisions.open_for(session, user_id=setup.user.id, kind="reply")
    assert reopened.payload["reply_id"] == str(reply.id)
    assert reopened.payload["summary"] == "Asks about on-call."
    assert reopened.message_id is None
    await session.refresh(answer)
    assert answer.status == "cancelled"
    assert [s.workflow_id for s in sent.named("CandidateWorkflow")] == [
        signals.candidate_workflow(sam.id)
    ]
    [shown] = (await client.get("/api/cards", params={"ref": f"reply:message:{reply.id}"})).json()
    assert shown["state"] == "open"


async def test_someone_whose_reply_was_answered_isnt_offered_back(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    sam = await outreach.candidate(session, setup, name="Sam Wu", stage="replied")
    reply = await outreach.reply(session, setup, sam, intent="question")
    await decisions.ask(
        session,
        user_id=setup.user.id,
        kind="reply",
        workflow_id=signals.candidate_workflow(sam.id),
        key=f"reply:{reply.id}",
        search_id=setup.search.id,
        candidate_id=sam.id,
        payload={"reply_id": str(reply.id)},
    )
    [d] = await decisions.open_for(session, user_id=setup.user.id, kind="reply")
    await decisions.resolve(session, d, {"send": True}, signal=False)
    await session.commit()
    await _exclude(client, ["Lumen Pay"], [])
    await _exclude(client, [], [])
    assert await _resume_cards(client) == []


async def test_someone_resumed_while_autopilot_is_full_is_picked_up_when_a_place_frees(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    """Maya was asked about, then her company was left out, which withdrew the ask. Resumed
    while Autopilot's pipeline is at its target, she waits, and the next rescore after a place
    frees approves her: the withdrawn ask doesn't count as her having been proposed."""
    setup = await outreach.ready(session, make_user, autonomy="intros", target=1)
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    await candidates.propose(
        session, setup.user, setup.search, maya, await outreach.person_of(session, maya)
    )
    leah = await outreach.candidate(session, setup, name="Leah Park", company="Acme")
    await session.commit()
    await _exclude(client, ["Lumen Pay"], [])
    setup.search.rules = SearchRules(autonomy="autopilot")
    await session.commit()
    await _exclude(client, [], [])
    [card] = await _resume_cards(client)
    r = await resolve(client, card["decision_id"], "resume")
    assert r.status_code == 200, r.text
    stage = select(Candidate.stage).where(Candidate.id == maya.id)
    assert await session.scalar(stage) == "new"

    r = await client.post("/api/act", json={"verb": "skip", "ref": f"person:candidate:{leah.id}"})
    assert r.status_code == 200, r.text
    assert (await search_acts.look(str(setup.search.id))).waiting == 1
    assert await search_acts.rescore(str(setup.search.id)) == 1
    assert await session.scalar(stage.execution_options(populate_existing=True)) == "approved"


async def test_an_ask_withdrawn_by_an_exclusion_still_holds_someone_back_without_resume(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    sign_in(client, setup.user)
    maya = await outreach.candidate(session, setup, stage="new")
    await candidates.propose(
        session, setup.user, setup.search, maya, await outreach.person_of(session, maya)
    )
    await session.commit()
    await _exclude(client, ["Lumen Pay"], [])
    await _exclude(client, [], [])
    [card] = await _resume_cards(client)
    r = await client.post("/api/act", json={"verb": "dismiss", "ref": f"resume:{card['ref']}"})
    assert r.status_code == 200, r.text
    assert (await search_acts.look(str(setup.search.id))).waiting == 0
    assert await search_acts.rescore(str(setup.search.id)) == 0


async def _in_two_searches(
    session: AsyncSession, make_user: MakeUser, *, stage: str = "contacted"
) -> tuple[outreach.Setup, Candidate, Candidate, Search]:
    """Maya in the setup's search at `stage`, and new in a second open search."""
    setup = await outreach.ready(session, make_user, autonomy="intros")
    first = await outreach.candidate(session, setup, stage=stage)
    ledger = Search(
        user_id=setup.user.id,
        title="Staff Engineer, Ledger",
        brief=payments_brief(),
        status="running",
    )
    session.add(ledger)
    await session.flush()
    second = Candidate(
        user_id=setup.user.id,
        search_id=ledger.id,
        person_id=first.person_id,
        verdicts=first.verdicts,
        fit=first.fit,
        stage="new",
    )
    session.add(second)
    await session.commit()
    return setup, first, second, ledger


async def test_a_person_another_search_is_writing_to_isnt_asked_about_or_approved_here(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup, first, second, ledger = await _in_two_searches(session, make_user)
    sign_in(client, setup.user)
    await outreach.message(session, setup, first, status="sent", sent_at=datetime.now(UTC))
    maya = await outreach.person_of(session, second)
    assert await candidates.propose(session, setup.user, ledger, second, maya) == "left_out"
    await session.commit()
    assert await session.scalar(select(func.count()).select_from(Decision)) == 0

    note = (
        "Maya is in your Senior Backend Engineer, Payments search, so Parley won't write to "
        "them from this one."
    )
    r = await client.post(
        "/api/act", json={"verb": "approve", "ref": f"person:candidate:{second.id}"}
    )
    assert r.status_code == 409
    assert r.json()["detail"]["message"] == note
    await session.refresh(second)
    assert second.stage == "new"
    person = await card_of(client, f"person:candidate:{second.id}")
    assert (person["next_step_line"], person["can_approve"]) == (note, False)
    listed = await card_of(client, f"people:search:{ledger.id}:all")
    rows = [obj(r) for r in items(listed["rows"])]
    assert [(r["left_out"], r["can_approve"]) for r in rows] == [(note, False)]
    everyone = (await client.get("/api/people", params={"search": str(ledger.id)})).json()
    assert [p["next_step_line"] for p in everyone["people"]] == [note]


async def test_after_a_search_ends_with_someone_no_other_search_writes_to_them_for_90_days(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup, first, second, _ = await _in_two_searches(session, make_user)
    sign_in(client, setup.user)
    setup.search.status = "closed"
    setup.search.closed_reason = "filled"
    wrote = datetime.now(UTC) - timedelta(days=30)
    intro = await outreach.message(session, setup, first, status="sent", sent_at=wrote)
    tz = setup.user.rules.quiet_hours.tz
    free = (wrote + timedelta(days=90)).astimezone(ZoneInfo(tz))
    r = await client.post(
        "/api/act", json={"verb": "approve", "ref": f"person:candidate:{second.id}"}
    )
    assert r.status_code == 409
    assert r.json()["detail"]["message"] == (
        "Parley wrote to Maya for your Senior Backend Engineer, Payments search. Another search "
        f"can write to them from {free.strftime('%b')} {free.day}."
    )

    intro.sent_at = datetime.now(UTC) - timedelta(days=91)
    await session.commit()
    r = await client.post(
        "/api/act", json={"verb": "approve", "ref": f"person:candidate:{second.id}"}
    )
    assert r.status_code == 200, r.text
    await session.refresh(second)
    assert second.stage == "approved"


async def test_approving_someone_in_one_search_withdraws_the_other_searches_asks(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    setup, first, second, ledger = await _in_two_searches(session, make_user, stage="new")
    sign_in(client, setup.user)
    for c, s in ((first, setup.search), (second, ledger)):
        p = await outreach.person_of(session, c)
        assert await candidates.propose(session, setup.user, s, c, p) == "asked"
    await session.commit()
    r = await client.post(
        "/api/act", json={"verb": "approve", "ref": f"person:candidate:{first.id}"}
    )
    assert r.status_code == 200, r.text
    left = await decisions.open_for(session, user_id=setup.user.id, kind="person")
    assert left == []
    r = await client.post(
        "/api/act", json={"verb": "approve", "ref": f"person:candidate:{second.id}"}
    )
    assert r.status_code == 409
    assert "is in your Senior Backend Engineer, Payments search" in r.json()["detail"]["message"]
