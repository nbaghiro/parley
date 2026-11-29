"""The `stats` and `needs` cards (plan sections 4.3, 5 and 13, M6)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app import stats
from app.cards import MODULES
from app.cards.base import CARD_TYPES
from app.cards.notice import raise_notice
from app.tables import Message, Search, User
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import sign_in

MISSED = [
    {"line": line["line"], "result": "missed", "evidence": "No sign of it."}
    for line in outreach.VERDICTS
]


async def card(client: AsyncClient, key: str) -> dict[str, Any]:
    [found] = (await client.get("/api/cards", params={"ref": key})).json()
    return found  # type: ignore[no-any-return]


async def reply_from(
    session: AsyncSession, setup: outreach.Setup, c: Any, *, at: datetime, intent: str | None
) -> Message:
    m = Message(
        user_id=setup.user.id,
        search_id=c.search_id,
        candidate_id=c.id,
        channel="email",
        speaker="candidate",
        body="Sounds good.",
        intent=intent,
        sent_at=at,
        external_id=f"in-{uuid.uuid4()}",
    )
    session.add(m)
    await session.commit()
    return m


def test_every_card_type_in_the_plan_has_a_module() -> None:
    assert set(MODULES) == set(CARD_TYPES)


async def test_a_new_recruiter_has_empty_stats(client: AsyncClient, make_user: MakeUser) -> None:
    user = await make_user()
    sign_in(client, user)
    data = await card(client, f"stats:user:{user.id}")
    assert data["type"] == "stats" and data["scope"] == "user"
    assert data["title"] == "All searches" and data["search_id"] is None
    assert data["funnel"] == {
        "sourced": 0,
        "qualified": 0,
        "contacted": 0,
        "replied": 0,
        "interested": 0,
        "handed_off": 0,
    }
    assert data["reply_rate"] is None and data["since"] is None
    assert len(data["days"]) == stats.TREND_DAYS == len(data["trend"]) == len(data["sent_trend"])
    assert data["trend"] == [0] * stats.TREND_DAYS
    assert data["searches"] == []


async def test_the_funnel_reply_rate_and_trend(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    now = datetime.now(UTC)
    # Waiting and above the bar, waiting and below it, and skipped.
    await outreach.candidate(session, setup, name="Priya Raman", stage="new", email=None)
    low = await outreach.candidate(session, setup, name="Omar Haddad", stage="new", email=None)
    low.verdicts = MISSED
    await session.commit()
    await outreach.candidate(session, setup, name="Leo Kim", stage="skipped", email=None)
    # Contacted yesterday, no answer.
    quiet = await outreach.candidate(
        session, setup, name="Grace Novak", stage="contacted", email="grace@x.example"
    )
    await outreach.message(session, setup, quiet, status="sent", sent_at=now - timedelta(days=1))
    # Contacted two days ago and replied today, interested.
    keen = await outreach.candidate(
        session, setup, name="Maya Okafor", stage="replied", email="maya@x.example"
    )
    await outreach.message(session, setup, keen, status="sent", sent_at=now - timedelta(days=2))
    await reply_from(session, setup, keen, at=now, intent="interested")
    # Handed over after a reply yesterday.
    handed = await outreach.candidate(
        session, setup, name="Noah Diallo", stage="handed_off", email="noah@x.example"
    )
    await outreach.message(session, setup, handed, status="sent", sent_at=now - timedelta(days=3))
    await reply_from(session, setup, handed, at=now - timedelta(days=1), intent="question")

    data = await card(client, f"stats:search:{setup.search.id}")
    assert data["scope"] == "search" and data["search_id"] == str(setup.search.id)
    assert data["title"] == setup.search.title and data["status"] == "live"
    assert data["funnel"] == {
        "sourced": 6,
        "qualified": 4,  # Priya above the bar, and the three the recruiter chose
        "contacted": 3,
        "replied": 2,
        "interested": 1,
        "handed_off": 1,
    }
    assert data["reply_rate"] == 67
    assert data["trend"][-1] == 1 and data["trend"][-2] == 1 and sum(data["trend"]) == 2
    assert data["sent_trend"][-2] == 1 and data["sent_trend"][-3] == 1
    assert data["sent_trend"][-4] == 1 and sum(data["sent_trend"]) == 3
    today = now.astimezone(ZoneInfo("America/Toronto")).date()
    assert data["days"][-1] == today.isoformat()
    assert data["today"] == {"sent": 0, "replies": 1, "added": 6}
    assert data["searches"] == []

    mine = await card(client, f"stats:user:{setup.user.id}")
    assert mine["funnel"] == data["funnel"]
    assert [s["search_id"] for s in mine["searches"]] == [str(setup.search.id)]
    assert mine["searches"][0]["reply_rate"] == 67


async def test_closed_searches_leave_the_recruiters_stats(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    await outreach.candidate(session, setup, stage="new", email=None)
    setup.search.status = "closed"
    await session.commit()
    mine = await card(client, f"stats:user:{setup.user.id}")
    assert mine["funnel"]["sourced"] == 0 and mine["searches"] == []
    # The search's own card still counts it.
    assert (await card(client, f"stats:search:{setup.search.id}"))["funnel"]["sourced"] == 1


async def test_stats_have_no_actions(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    r = await client.post(
        "/api/act",
        json={"verb": "open", "ref": f"stats:search:{setup.search.id}", "args": {}},
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "unknown_action"


async def test_the_needs_card_counts_and_describes_each_group(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    user = setup.user
    sign_in(client, user)
    key = f"needs:user:{user.id}"
    empty = await card(client, key)
    assert empty["type"] == "needs" and empty["total"] == 0
    assert [g["key"] for g in empty["groups"]] == [
        "replies",
        "people",
        "drafts",
        "handoffs",
        "notices",
    ]
    assert all(g["count"] == 0 and g["line"] == "" and g["first"] is None for g in empty["groups"])

    priya = await outreach.candidate(session, setup, name="Priya Raman", stage="new", email=None)
    omar = await outreach.candidate(session, setup, name="Omar Haddad", stage="new", email=None)
    maya = await outreach.candidate(session, setup, name="Maya Okafor")
    draft = await outreach.message(session, setup, maya)
    await outreach.candidate(session, setup, name="Noah Diallo", stage="handed_off", email=None)
    loaded = await session.get(User, user.id)
    assert loaded is not None
    await raise_notice(session, loaded, level="error", text="Gmail stopped working.")
    await session.commit()

    data = await card(client, key)
    groups = {g["key"]: g for g in data["groups"]}
    assert data["total"] == 5
    assert groups["people"]["count"] == 2
    assert groups["people"]["line"] in (
        "Priya Raman and Omar Haddad",
        "Omar Haddad and Priya Raman",
    )
    assert groups["people"]["first"] in (
        f"person:candidate:{priya.id}",
        f"person:candidate:{omar.id}",
    )
    assert groups["drafts"] == {
        "key": "drafts",
        "label": "Messages to approve",
        "count": 1,
        "line": "For Maya",
        "first": f"draft:message:{draft.id}",
    }
    assert groups["handoffs"]["line"] == "Noah Diallo"
    assert groups["notices"]["line"] == "Gmail stopped working."
    assert groups["replies"]["count"] == 0

    # Narrowed to the search: the notice that belongs to no search drops out.
    scoped = await card(client, f"needs:user:{user.id}:{setup.search.id}")
    assert scoped["search_id"] == str(setup.search.id)
    assert scoped["search_title"] == setup.search.title and scoped["total"] == 4

    r = await client.post(
        "/api/act", json={"verb": "open", "ref": key, "args": {"group": "drafts"}}
    )
    assert r.status_code == 200 and r.json()["total"] == 5
    r = await client.post("/api/act", json={"verb": "open", "ref": key, "args": {"group": "x"}})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_args"


async def test_a_needs_card_cant_narrow_to_someone_elses_search(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    other = await outreach.ready(session, make_user, email="other@example.com")
    me = await make_user(email="me@example.com")
    sign_in(client, me)
    data = await card(client, f"needs:user:{me.id}:{other.search.id}")
    assert data["type"] == "unavailable" and data["reason"] == "not_found"
    data = await card(client, f"needs:user:{me.id}:not-a-uuid")
    assert data["reason"] == "not_found"


async def test_the_needs_line_names_search_titles_across_searches(
    client: AsyncClient, session: AsyncSession, make_user: MakeUser
) -> None:
    setup = await outreach.ready(session, make_user)
    sign_in(client, setup.user)
    second = Search(
        user_id=setup.user.id,
        title="Engineering Manager, Fraud",
        brief=setup.search.brief,
        status="live",
    )
    session.add(second)
    await session.commit()
    await outreach.candidate(session, setup, name="Priya Raman", stage="new", email=None)
    await outreach.candidate(
        session, setup, name="Omar Haddad", stage="new", email=None, search=second
    )
    data = await card(client, f"needs:user:{setup.user.id}")
    [people] = [g for g in data["groups"] if g["key"] == "people"]
    assert people["line"].startswith("In ")
    assert setup.search.title in people["line"] and "Engineering Manager, Fraud" in people["line"]
