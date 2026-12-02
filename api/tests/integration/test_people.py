"""People and candidates: one person per human per recruiter, proposals, approve and skip, the
never-contact rules and retention."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, decisions, people, signals
from app.demo import _payments_brief
from app.people import Incoming
from app.shapes import Exclude, Profile, Rules, dump
from app.signals import RecordingClient
from app.tables import Activity, Candidate, Decision, Message, Person, Search
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in


def incoming(
    name: str,
    *,
    email: str | None = None,
    linkedin: str | None = None,
    company: str = "Lumen Pay",
    kind: str = "paste",
    provider_id: str | None = None,
) -> Incoming:
    return Incoming(
        name=name,
        email=email,
        linkedin=linkedin,
        profile=Profile(title="Staff Engineer", company=company),
        kind=kind,  # type: ignore[arg-type]
        provider_id=provider_id,
    )


async def two_searches(session: AsyncSession, make_user: MakeUser) -> tuple[Search, Search]:
    user = await make_user()
    a = Search(user_id=user.id, title="A", brief=_payments_brief(), status="running")
    b = Search(user_id=user.id, title="B", brief=_payments_brief(), status="running")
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
    assert person is not None and person.email == "maya@lumenpay.example"
    assert person.name == "Maya Okafor"
    # In the same search twice: added once.
    twice = await people.add_to_search(
        session, a, [incoming("Maya", email="MAYA@lumenpay.example")], actor="you"
    )
    assert (twice.candidates, twice.already) == ([], 1)
    assert await session.scalar(select(func.count()).select_from(Person)) == 1
    added = (await session.scalars(select(Activity).where(Activity.verb == "people.added"))).all()
    assert [r.data["count"] for r in added] == [1, 1]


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
    assert filled.already == 1 and filled.matched[0].filled == ["linkedin"]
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
    assert person is not None and person.delete_after is not None
    assert person.origin["key_owner"] == "recruiter" and person.origin["provider_id"] == "pdl-1"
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
    assert gone is not None and opted is not None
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
    assert left[0].profile == {} and left[0].email == "opted@x.example"


async def test_proposals_ask_or_approve_by_autonomy(
    session: AsyncSession, make_user: MakeUser, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user, autonomy="intros")
    strong = await outreach.candidate(session, setup, stage="new")
    weak = await outreach.candidate(
        session,
        setup,
        name="Leah Park",
        stage="new",
        verdicts=[{"line": "Location fit", "result": "met", "evidence": ""}],
    )
    person = await outreach.person_of(session, strong)
    assert strong.fit == 100 and weak.fit == 15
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

    setup.search.rules = {"autonomy": "autopilot"}
    other = await outreach.candidate(session, setup, name="Dan Ray", stage="new")
    outcome = await candidates.propose(
        session, setup.user, setup.search, other, await outreach.person_of(session, other)
    )
    assert outcome == "approved" and other.stage == "approved"
    await session.commit()
    await signals.deliver(session)
    [start] = sent.named("CandidateWorkflow")
    assert start.kind == "start" and start.workflow_id == f"candidate:{other.id}"


async def test_approving_on_the_card_resolves_the_decision_and_starts_the_workflow(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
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
    assert card["proposed"] is True and card["decision_id"] is not None and card["fit"] == 100
    r = await client.post("/api/act", json={"verb": "approve", "ref": key})
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "approved" and r.json()["decision_id"] is None
    d = await session.scalar(select(Decision))
    assert d is not None
    await session.refresh(d)
    assert (d.status, d.answer) == ("resolved", {"approve": True})
    assert [(s.kind, s.name) for s in sent.sent] == [
        ("signal", "decided"),
        ("start", "CandidateWorkflow"),
        ("signal", "pipeline_changed"),
    ]
    row = await session.scalar(select(Activity).where(Activity.verb == "candidate.approved"))
    assert row is not None and row.actor == "you" and row.candidate_id == c.id


async def test_moving_back_from_approved_cancels_what_hadnt_gone(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, sent: RecordingClient
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    c = await outreach.candidate(session, setup, stage="approved")
    m = await outreach.message(session, setup, c, status="draft")
    r = await client.post("/api/act", json={"verb": "undo", "ref": f"person:candidate:{c.id}"})
    assert r.status_code == 200 and r.json()["stage"] == "new"
    await session.refresh(m)
    assert m.status == "cancelled"
    assert [s.name for s in sent.sent if s.workflow_id == f"candidate:{c.id}"] == ["stop"]
    # Back in review, with a fresh decision so it's in Needs you again.
    assert (await client.get("/api/needs/count")).json()["total"] == 1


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
    assert [x.id for x in stopped.declined] == [c.id]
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
    lumen = Person(name="M", email="m@x.example", profile=dump(Profile(company="lumen pay")))
    acme = Person(name="A", email="a@eu.acme.example", profile={})
    fine = Person(name="F", email="f@acme.examples", profile={})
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
    assert card["filter"] == "proposed" and card["total"] == 1
    assert card["counts"]["new"] == 2 and card["counts"]["all"] == 2
    [row] = card["rows"]
    assert row["candidate_id"] == str(strong.id) and row["reach"]["email_status"] == "verified"
    [person] = (
        await client.get("/api/cards", params={"ref": f"person:candidate:{strong.id}"})
    ).json()
    assert person["origin"]["kind"] == "paste" and person["do_not_contact"] is None
    assert [v["result"] for v in person["verdicts"]] == ["met"] * 4
    assert person["can_approve"] and person["can_skip"] and not person["can_log_reply"]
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
    assert r.status_code == 409 and "closed" in r.json()["detail"]["message"]
    rows = await session.scalar(select(func.count()).select_from(Message))
    assert rows == 0
    assert (await session.get(Candidate, c.id)) is not None


async def test_the_sweep_removes_a_closed_searchs_files_after_30_days(
    session: AsyncSession, make_user: MakeUser
) -> None:
    from app.providers import storage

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
