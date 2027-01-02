"""The demo accounts (`make seed`) land in the stages they claim, and seeding twice is safe."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth, demo
from app.activities import day
from app.tables import Candidate, Connection, Decision, Message, Person, Search, User
from app.workflows.shared import DayIn


def as_account(client: AsyncClient, key: demo.Stage) -> None:
    account = demo.account_for(key)
    client.headers["Authorization"] = f"Bearer {auth.mint_dev_token(account.email, account.name)}"


async def searches(client: AsyncClient, key: demo.Stage) -> list[dict[str, object]]:
    as_account(client, key)
    r = await client.get("/api/searches")
    assert r.status_code == 200, r.text
    rows: list[dict[str, object]] = r.json()
    return rows


async def test_each_account_signs_in_with_a_dev_token(
    client: AsyncClient, session: AsyncSession
) -> None:
    await demo.seed()
    for account in demo.ACCOUNTS:
        as_account(client, account.key)
        me = (await client.get("/api/me")).json()
        assert me["user"]["email"] == account.email, account.key
        assert me["user"]["name"] == account.name
    # Signing in found the seeded rows rather than creating new ones.
    assert await session.scalar(select(func.count()).select_from(User)) == len(demo.ACCOUNTS)


async def test_each_stage_has_the_searches_it_describes(client: AsyncClient) -> None:
    await demo.seed()
    assert await searches(client, "new") == []
    [drafting] = await searches(client, "drafting")
    assert drafting["status"] == "draft"
    [started] = await searches(client, "started")
    assert (started["status"], started["needs"]) == ("running", 0)
    wrapped = await searches(client, "wrapped")
    assert {s["status"] for s in wrapped} == {"closed", "paused"}
    assert all(s["needs"] == 0 for s in wrapped)


async def test_the_active_account_has_work_waiting(client: AsyncClient) -> None:
    await demo.seed()
    rows = await searches(client, "active")
    assert {s["status"] for s in rows} == {"running", "paused", "closed"}
    payments = next(s for s in rows if s["status"] == "running")
    # Two proposed people, Priya's intro, Hannah's reply with its answer and Sofia's hand-off.
    assert payments["needs"] == 5
    needs = (await client.get("/api/needs")).json()
    groups = {g["key"]: g for g in needs["groups"]}
    assert [i["data"]["name"] for i in groups["handoffs"]["items"]] == ["Sofia Rossi"]
    [reply] = groups["replies"]["items"]
    assert reply["data"]["candidate"]["name"] == "Hannah Lee"
    assert reply["data"]["answer"]["body"].startswith("Thanks Hannah.")
    assert {i["data"]["name"] for i in groups["people"]["items"]} == {
        "Maya Okafor",
        "Daniel Reyes",
    }
    # The closed search keeps the plan card it ran from, which now reads as closed.
    closed = next(s for s in rows if s["status"] == "closed")
    thread = (await client.get("/api/turns", params={"search": str(closed["id"])})).json()
    [planned] = [m for m in thread["turns"] if m["cards"]]
    assert planned["cards"] == [{"type": "plan", "ref": f"search:{closed['id']}"}]
    [plan] = (await client.get("/api/cards", params={"ref": f"plan:search:{closed['id']}"})).json()
    assert (plan["status"], plan["can_start"]) == ("closed", False)
    me = (await client.get("/api/me")).json()
    assert {c["provider"] for c in me["connections"]} == {"gmail"}
    never = (await client.get("/api/never-contact")).json()
    assert {e["reason"] for e in never} == {"opted_out", "bounced"}


async def test_seeding_again_replaces_the_accounts(
    client: AsyncClient, session: AsyncSession
) -> None:
    await demo.seed()
    counts = {
        table.__tablename__: await session.scalar(select(func.count()).select_from(table))
        for table in (User, Search, Person, Candidate, Connection, Decision)
    }
    await demo.seed()
    again = {
        table.__tablename__: await session.scalar(select(func.count()).select_from(table))
        for table in (User, Search, Person, Candidate, Connection, Decision)
    }
    assert again == counts
    assert counts["user"] == 7
    assert counts["search"] == 10
    assert counts["connection"] == 4
    # Ines is one person in two of the outreach account's searches.
    people, in_searches = counts["person"] or 0, counts["candidate"] or 0
    assert in_searches > people - 2


async def test_seed_stage_makes_a_separate_copy(session: AsyncSession) -> None:
    await demo.seed()
    copy = await demo.seed_stage(session, "active", email="copy@example.com", name="Copy")
    await session.commit()
    assert copy.auth_id == auth.dev_sub("copy@example.com")
    owned = await session.scalar(
        select(func.count()).select_from(Search).where(Search.user_id == copy.id)
    )
    assert owned == 3
    # Seeding the same address again replaces it rather than failing on the unique auth id.
    again = await demo.seed_stage(session, "new", email="copy@example.com", name="Copy")
    await session.commit()
    assert again.id != copy.id
    assert await session.scalar(select(func.count()).select_from(User)) == 8


async def test_the_outreach_account_has_drafts_to_approve(client: AsyncClient) -> None:
    await demo.seed()
    rows = await searches(client, "outreach")
    assert sorted(str(s["status"]) for s in rows) == ["closed", "running"]
    search = next(s for s in rows if s["status"] == "running")
    # Five proposed people and three drafts (the approved follow-up doesn't wait on anyone).
    assert search["needs"] == 8
    thread = (await client.get("/api/turns", params={"search": str(search["id"])})).json()
    keys = [f"{c['type']}:{c['ref']}" for m in thread["turns"] for c in m["cards"]]
    drafts = [k for k in keys if k.startswith("draft:")]
    cards = (await client.get("/api/cards", params=[("ref", k) for k in drafts])).json()
    assert [(c["channel"], c["status"], c["step"]) for c in cards] == [
        ("email", "approved", "Follow-up"),
        ("email", "draft", "Intro"),
        ("linkedin", "draft", "Intro"),
        ("email", "draft", "Intro"),
    ]
    assert all(c["problem"] == "" for c in cards)
    assert cards[1]["from"] == "demo.outreach@example.com"
    assert cards[1]["can_approve"]
    assert cards[2]["can_copy_open"]
    assert cards[2]["can_mark_sent"]
    assert cards[1]["candidate"]["email_status"] == "verified"
    one = (await client.get(f"/api/searches/{search['id']}")).json()
    assert one["next_step"]["kind"] == "send"
    assert one["next_step"]["label"] == "Follow-up to Tomás"


async def test_the_replies_account_has_replies_in_every_state(
    client: AsyncClient, session: AsyncSession
) -> None:
    await demo.seed()
    [search] = await searches(client, "replies")
    assert search["status"] == "running"
    # Daniel's question with an answer drafted, and Maya handed over by the pay rule.
    assert search["needs"] == 2
    needs = (await client.get("/api/needs")).json()
    groups = {g["key"]: g for g in needs["groups"]}
    [reply] = groups["replies"]["items"]
    data = reply["data"]
    assert data["candidate"]["name"] == "Daniel Reyes"
    assert (data["state"], data["intent"]) == ("open", "question")
    assert data["answer"]["status"] == "draft"
    assert data["can_send_answer"] is True
    [handed] = groups["handoffs"]["items"]
    assert handed["data"]["name"] == "Maya Okafor"

    thread = (await client.get("/api/turns", params={"search": str(search["id"])})).json()
    keys = [f"{c['type']}:{c['ref']}" for m in thread["turns"] for c in m["cards"]]
    replies = [k for k in keys if k.startswith("reply:")]
    cards = (await client.get("/api/cards", params=[("ref", k) for k in replies])).json()
    states = {c["candidate"]["name"]: c["state"] for c in cards}
    assert states == {
        "Owen Grant": "closed",
        "Elena Petrova": "answered",
        "Maya Okafor": "open",
        "Daniel Reyes": "open",
    }
    # Seeded replies are already read, so no workflow would read them again.
    unread = await session.scalar(
        select(func.count())
        .select_from(Message)
        .where(Message.direction == "in", Message.intent.is_(None))
    )
    assert unread == 0


async def test_accounts_with_an_open_search_have_this_mornings_brief(
    client: AsyncClient, session: AsyncSession
) -> None:
    await demo.seed()
    for account in demo.ACCOUNTS:
        as_account(client, account.key)
        today = (await client.get("/api/today")).json()
        if account.key == "new":
            assert today["summary"] is None
            assert today["has_searches"] is False
            continue
        summary = today["summary"]
        assert summary is not None, account.key
        assert [c["type"] for c in summary["cards"]] == ["needs", "stats"]
        assert summary["body"].endswith("this morning.") or "came in" in summary["body"]
        assert today["started"] is False
    # Marked as written today, so the day's run leaves them until tomorrow, even late tonight.
    zone = ZoneInfo("America/Toronto")
    tonight = datetime.combine(datetime.now(zone).date(), time(23, 58), tzinfo=zone)
    for user in (await session.scalars(select(User))).all():
        assert await day.brief(DayIn(user_id=str(user.id), at=tonight)) is None, user.email
