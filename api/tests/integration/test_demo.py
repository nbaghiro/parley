"""The demo accounts (`make seed`) land in the stages they claim, and seeding twice is safe."""

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth, demo
from app.tables import Candidate, Connection, Message, Search, User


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
    assert (started["status"], started["needs"]) == ("live", 0)
    wrapped = await searches(client, "wrapped")
    assert {s["status"] for s in wrapped} == {"closed", "paused"}
    assert all(s["needs"] == 0 for s in wrapped)


async def test_the_active_account_has_work_waiting(client: AsyncClient) -> None:
    await demo.seed()
    rows = await searches(client, "active")
    assert {s["status"] for s in rows} == {"live", "paused", "closed"}
    payments = next(s for s in rows if s["status"] == "live")
    # Two proposed candidates, a draft, a reply with its answer drafted and one handed-off
    # candidate.
    assert payments["needs"] == 5
    paused = next(s for s in rows if s["status"] == "paused")
    assert paused["needs"] == 1  # the failed reply's notice
    thread = (await client.get("/api/messages", params={"search": str(paused["id"])})).json()
    [failed] = [m for m in thread["messages"] if m["cards"]]
    [card] = failed["cards"]
    key = f"{card['type']}:{card['ref']}"
    [notice] = (await client.get("/api/cards", params={"ref": key})).json()
    assert notice["fix"]["verb"] == "retry" and notice["resolved"] is False
    assert notice["message_id"] == thread["messages"][0]["id"]
    # The closed search keeps the plan card it ran from, which now reads as closed.
    closed = next(s for s in rows if s["status"] == "closed")
    thread = (await client.get("/api/messages", params={"search": str(closed["id"])})).json()
    [planned] = [m for m in thread["messages"] if m["cards"]]
    assert planned["cards"] == [{"type": "plan", "ref": f"search:{closed['id']}"}]
    [plan] = (await client.get("/api/cards", params={"ref": f"plan:search:{closed['id']}"})).json()
    assert (plan["status"], plan["can_start"]) == ("closed", False)
    me = (await client.get("/api/me")).json()
    assert {c["provider"] for c in me["connections"]} == {"gmail", "pdl"}


async def test_seeding_again_replaces_the_accounts(
    client: AsyncClient, session: AsyncSession
) -> None:
    await demo.seed()
    await demo.seed()
    assert await session.scalar(select(func.count()).select_from(User)) == 7
    assert await session.scalar(select(func.count()).select_from(Search)) == 10
    assert await session.scalar(select(func.count()).select_from(Candidate)) == 32
    assert await session.scalar(select(func.count()).select_from(Connection)) == 5
    assert (
        await session.scalar(
            select(func.count()).select_from(Message).where(Message.status == "draft")
        )
        == 6
    )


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
    assert sorted(str(s["status"]) for s in rows) == ["closed", "live"]
    search = next(s for s in rows if s["status"] == "live")
    # Five proposed people and three drafts (the approved follow-up doesn't wait on anyone).
    assert search["needs"] == 8
    thread = (await client.get("/api/messages", params={"search": str(search["id"])})).json()
    keys = [f"{c['type']}:{c['ref']}" for m in thread["messages"] for c in m["cards"]]
    drafts = [k for k in keys if k.startswith("draft:")]
    cards = (await client.get("/api/cards", params=[("ref", k) for k in drafts])).json()
    assert [(c["channel"], c["status"], c["step"]) for c in cards] == [
        ("email", "approved", "Follow-up"),
        ("email", "draft", "Intro"),
        ("linkedin", "draft", "Intro"),
        ("email", "draft", "Intro"),
    ]
    assert all(c["problem"] == "" for c in cards[:3])
    # Ines was written to from the closed ledger search three weeks ago.
    assert cards[3]["problem"] == "Ines was contacted from another search in the last 90 days."
    assert cards[3]["can_approve"] is False
    assert cards[1]["from"] == "demo.outreach@example.com" and cards[1]["can_approve"]
    assert cards[2]["can_copy_open"] and cards[2]["can_mark_sent"]
    assert cards[1]["candidate"]["email_status"] == "verified"


async def test_the_replies_account_has_replies_in_every_state(client: AsyncClient) -> None:
    from app import worker

    await demo.seed()
    [search] = await searches(client, "replies")
    assert search["status"] == "live"
    # Daniel's question with an answer drafted, and Maya handed over by the pay rule.
    assert search["needs"] == 2
    needs = (await client.get("/api/needs")).json()
    groups = {g["key"]: g for g in needs["groups"]}
    [reply] = groups["replies"]["items"]
    data = reply["data"]
    assert data["candidate"]["name"] == "Daniel Reyes"
    assert (data["state"], data["intent"]) == ("open", "question")
    assert data["answer"]["status"] == "draft" and data["can_send_answer"] is True
    [handed] = groups["handoffs"]["items"]
    assert handed["data"]["name"] == "Maya Okafor"

    thread = (await client.get("/api/messages", params={"search": str(search["id"])})).json()
    keys = [f"{c['type']}:{c['ref']}" for m in thread["messages"] for c in m["cards"]]
    replies = [k for k in keys if k.startswith("reply:")]
    cards = (await client.get("/api/cards", params=[("ref", k) for k in replies])).json()
    states = {c["candidate"]["name"]: (c["state"], c["handoff"]) for c in cards}
    assert states == {
        "Owen Grant": ("closed", None),
        "Elena Petrova": ("answered", None),
        "Maya Okafor": ("open", "asks about pay"),
        "Daniel Reyes": ("open", None),
    }
    # Seeded replies are already read, and nothing is due to send or draft for them.
    assert await worker.run_job(worker.REPLY) == 0
    assert await worker.run_job(worker.WRITE) == 0
    assert await worker.run_job(worker.SEND) == 0


async def test_the_active_accounts_replies_are_already_read(client: AsyncClient) -> None:
    from app import worker

    await demo.seed()
    assert await worker.run_job(worker.REPLY) == 0
    as_account(client, "active")
    needs = (await client.get("/api/needs")).json()
    [reply] = next(g for g in needs["groups"] if g["key"] == "replies")["items"]
    assert reply["data"]["candidate"]["name"] == "Hannah Lee"
    assert reply["data"]["answer"]["body"].startswith("Thanks Hannah.")


async def test_accounts_with_an_open_search_have_this_mornings_summary(
    client: AsyncClient, session: AsyncSession
) -> None:
    from datetime import UTC, datetime, time
    from zoneinfo import ZoneInfo

    from app import morning

    await demo.seed()
    for account in demo.ACCOUNTS:
        as_account(client, account.key)
        today = (await client.get("/api/today")).json()
        if account.key == "new":
            assert today["summary"] is None and today["has_searches"] is False
            continue
        summary = today["summary"]
        assert summary is not None, account.key
        assert [c["type"] for c in summary["cards"]] == ["needs", "stats"]
        assert summary["body"].endswith("yesterday.") or "came in" in summary["body"]
        assert today["started"] is False
    # Marked as written today, so the worker leaves them until tomorrow, even late tonight.
    zone = ZoneInfo("America/Toronto")
    tonight = datetime.combine(datetime.now(zone).date(), time(23, 58), tzinfo=zone)
    assert (await session.scalars(morning.due_query(tonight.astimezone(UTC)))).all() == []
