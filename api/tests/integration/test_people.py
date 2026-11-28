"""The `people` and `person` cards (plan section 5): loading, filters, approve, skip and undo,
and the log rows each decision writes. Also the proposed count in What needs you."""

import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.demo import _payments_brief
from app.shapes import Origin, Profile, Verdict, dump
from app.tables import Candidate, Log, Search, User
from tests.conftest import MakeUser
from tests.helpers import sign_in

LINES = [
    "Payments or ledger experience",
    "Go or Java in production",
    "Seniority and scope",
    "Location fit",
]


def verdicts(*results: str) -> Any:
    return dump(
        [
            Verdict(line=line, result=r, evidence=f"{line} evidence")
            for line, r in zip(LINES, results, strict=True)
        ]
    )


async def setup(
    session: AsyncSession, user: User, status: str = "live"
) -> tuple[Search, dict[str, Candidate]]:
    search = Search(user_id=user.id, title="Payments", brief=_payments_brief(), status=status)
    session.add(search)
    await session.flush()
    rows = {
        # 35 + 25 + 25 + 7.5 = 92.5 -> 93
        "maya": ("Maya Okafor", "new", verdicts("met", "met", "met", "partial")),
        # 35 + 25 + 12.5 + 15 = 87.5 -> 88
        "daniel": ("Daniel Reyes", "new", verdicts("met", "met", "partial", "met")),
        # 0 + 25 + 25 + 15 = 65
        "leah": ("Leah Park", "new", verdicts("missed", "met", "met", "met")),
        "victor": ("Victor Lim", "new", []),
        "priya": ("Priya Natarajan", "approved", verdicts("met", "met", "partial", "partial")),
        "tomas": ("Tomás Alvarez", "contacted", verdicts("met", "met", "met", "missed")),
    }
    out: dict[str, Candidate] = {}
    for key, (name, stage, v) in rows.items():
        c = Candidate(
            search_id=search.id,
            name=name,
            email=f"{key}@work.example" if key != "victor" else None,
            linkedin=f"https://www.linkedin.com/in/{key}",
            profile=dump(
                Profile(title="Engineer", company="Lumen Pay", location="Toronto", years=8)
            ),
            origin=dump(Origin(kind="paste", fetched_at="2026-11-01T00:00:00Z")),
            verdicts=v,
            stage=stage,
        )
        session.add(c)
        out[key] = c
    await session.commit()
    return search, out


async def card(client: AsyncClient, key: str) -> dict[str, Any]:
    [found] = (await client.get("/api/cards", params={"ref": key})).json()
    return found  # type: ignore[no-any-return]


async def act(client: AsyncClient, verb: str, ref: str, **args: object) -> tuple[int, Any]:
    r = await client.post("/api/act", json={"verb": verb, "ref": ref, "args": args})
    return r.status_code, r.json()


async def test_the_people_card_shows_a_scored_shortlist(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search, _ = await setup(session, user)

    proposed = await card(client, f"people:search:{search.id}")
    assert proposed["type"] == "people" and proposed["filter"] == "proposed"
    assert proposed["key"] == f"people:search:{search.id}:proposed"
    assert proposed["line"] == 80 and proposed["search_title"] == "Payments"
    assert [(r["name"], r["fit"]) for r in proposed["rows"]] == [
        ("Maya Okafor", 93),
        ("Daniel Reyes", 88),
    ]
    maya = proposed["rows"][0]
    assert maya["proposed"] is True and maya["stage"] == "new"
    assert maya["reason"] == "Payments or ledger experience evidence."
    assert maya["reach"] == {
        "email": "maya@work.example",
        "email_status": "found",
        "linkedin": "https://www.linkedin.com/in/maya",
    }
    # Without an address the status says so, rather than the web guessing from a missing field.
    everyone = await card(client, f"people:search:{search.id}:all")
    [victor] = [r for r in everyone["rows"] if r["name"] == "Victor Lim"]
    assert victor["reach"] == {
        "email": None,
        "email_status": "missing",
        "linkedin": "https://www.linkedin.com/in/victor",
    }
    assert proposed["counts"] == {
        "proposed": 2,
        "new": 4,
        "approved": 1,
        "skipped": 0,
        "contacted": 1,
        "declined": 0,
        "all": 6,
    }

    waiting = await card(client, f"people:search:{search.id}:new")
    # Best fit first, people not scored yet last.
    assert [(r["name"], r["fit"]) for r in waiting["rows"]] == [
        ("Maya Okafor", 93),
        ("Daniel Reyes", 88),
        ("Leah Park", 65),
        ("Victor Lim", None),
    ]
    assert waiting["rows"][3]["reason"] == "Not scored yet."

    capped = await card(client, f"people:search:{search.id}:all:2")
    assert (capped["total"], len(capped["rows"]), capped["limit"]) == (6, 2, 2)
    contacted = await card(client, f"people:search:{search.id}:contacted")
    assert [r["name"] for r in contacted["rows"]] == ["Tomás Alvarez"]

    r = await client.get("/api/cards", params={"ref": f"people:search:{search.id}:famous"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_ref"


async def test_approving_and_skipping_change_stages_and_are_logged(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search, people = await setup(session, user)
    ref = f"people:search:{search.id}:proposed"

    status, body = await act(client, "approve", ref, candidate_id=str(people["maya"].id))
    assert status == 200, body
    assert [r["name"] for r in body["rows"]] == ["Daniel Reyes"]
    assert body["counts"]["approved"] == 2

    status, body = await act(
        client,
        "skip",
        f"people:search:{search.id}:new",
        candidate_ids=[str(people["daniel"].id), str(people["leah"].id)],
    )
    assert status == 200
    assert [r["name"] for r in body["rows"]] == ["Victor Lim"]

    status, body = await act(client, "undo", ref, candidate_id=str(people["daniel"].id))
    assert status == 200 and [r["name"] for r in body["rows"]] == ["Daniel Reyes"]

    rows = (
        await session.scalars(
            select(Log).where(Log.verb == "stage.changed").order_by(Log.created_at, Log.id)
        )
    ).all()
    assert [(r.data["name"], r.data["from"], r.data["to"]) for r in rows] == [
        ("Maya Okafor", "new", "approved"),
        ("Daniel Reyes", "new", "skipped"),
        ("Leah Park", "new", "skipped"),
        ("Daniel Reyes", "skipped", "new"),
    ]
    assert all(r.actor == "user" and r.data["search_id"] == str(search.id) for r in rows)
    assert rows[0].data["why"] == "Approved from the shortlist"

    # The activity for the search shows the decisions.
    log = (await client.get("/api/log", params={"search": str(search.id)})).json()
    assert [e["verb"] for e in log["entries"]][:4] == ["stage.changed"] * 4


async def test_decisions_are_all_or_none_and_say_why(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search, people = await setup(session, user)
    ref = f"people:search:{search.id}:all"

    status, body = await act(
        client, "approve", ref, candidate_ids=[str(people["maya"].id), str(people["tomas"].id)]
    )
    assert status == 409
    assert body["detail"]["message"] == (
        "Tomás Alvarez is already contacted, so they can't be approved."
    )
    await session.refresh(people["maya"])
    assert people["maya"].stage == "new"

    status, body = await act(client, "approve", ref)
    assert status == 422 and body["detail"]["code"] == "bad_args"
    status, body = await act(client, "approve", ref, candidate_id="not-an-id")
    assert status == 422
    status, body = await act(client, "approve", ref, candidate_id=str(uuid.uuid4()))
    assert status == 404

    # Approving someone already approved changes nothing and writes nothing.
    status, _ = await act(client, "approve", ref, candidate_id=str(people["priya"].id))
    assert status == 200
    assert (await session.scalars(select(Log).where(Log.verb == "stage.changed"))).all() == []

    status, _ = await act(client, "open", ref, candidate_id=str(people["maya"].id))
    assert status == 200


async def test_a_closed_search_keeps_its_people_as_they_are(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search, people = await setup(session, user, status="closed")
    status, body = await act(
        client, "approve", f"people:search:{search.id}", candidate_id=str(people["maya"].id)
    )
    assert status == 409 and "closed" in body["detail"]["message"]
    person = await card(client, f"person:candidate:{people['maya'].id}")
    assert (person["can_approve"], person["can_skip"], person["can_undo"]) == (False, False, False)


async def test_the_person_card(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    _, people = await setup(session, user)
    key = f"person:candidate:{people['leah'].id}"
    leah = await card(client, key)
    assert leah["type"] == "person" and leah["name"] == "Leah Park"
    assert (leah["fit"], leah["proposed"], leah["line"]) == (65, False, 80)
    assert leah["profile"]["company"] == "Lumen Pay"
    assert leah["origin"]["kind"] == "paste" and leah["origin"]["basis"] == "legitimate_interest"
    assert [(v["line"], v["weight"], v["result"]) for v in leah["verdicts"]] == [
        ("Payments or ledger experience", 35, "missed"),
        ("Go or Java in production", 25, "met"),
        ("Seniority and scope", 25, "met"),
        ("Location fit", 15, "met"),
    ]
    assert (leah["can_approve"], leah["can_skip"], leah["can_undo"]) == (True, True, False)

    status, body = await act(client, "approve", key)
    assert status == 200 and body["stage"] == "approved" and body["can_undo"] is True
    status, body = await act(client, "skip", key)
    assert status == 200 and body["stage"] == "skipped"
    status, body = await act(client, "undo", key)
    assert status == 200 and body["stage"] == "new"

    victor = await card(client, f"person:candidate:{people['victor'].id}")
    assert victor["fit"] is None and all(v["result"] is None for v in victor["verdicts"])

    status, body = await act(client, "skip", f"person:candidate:{people['tomas'].id}")
    assert status == 409 and body["detail"]["message"] == (
        "Tomás Alvarez is already contacted, so they can't be skipped."
    )
    [missing] = (
        await client.get("/api/cards", params={"ref": f"person:candidate:{uuid.uuid4()}"})
    ).json()
    assert missing["reason"] == "not_found"


async def test_proposed_people_count_in_what_needs_you(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession
) -> None:
    user = await make_user()
    sign_in(client, user)
    search, people = await setup(session, user)
    [row] = (await client.get("/api/searches")).json()
    assert row["needs"] == 2
    await act(client, "approve", f"people:search:{search.id}", candidate_id=str(people["maya"].id))
    [row] = (await client.get("/api/searches")).json()
    assert row["needs"] == 1
