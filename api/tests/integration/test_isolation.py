"""Recruiter isolation (plan section 10).

Two harness tests walk every route the app serves, so a new route is covered the day it's added:

- Without a bearer token, or with a bad one, every route outside `PUBLIC` answers 401.
- Signed in as recruiter B, every route that takes an id answers 404 for recruiter A's ids, and
  A's rows are unchanged afterwards.

A new route with an id needs an entry in `IDS` (which of A's rows to use for that path
parameter) and, if it takes a body, in `BODIES`. The harness fails until both are there, which is
the point: nobody can add an id route without saying how it's isolated.
"""

import re
import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import mint_dev_token
from app.tables import Search
from tests.conftest import MakeUser
from tests.helpers import sign_in

# Sign-in is Neon Auth's, so the only open routes are the health check and the development
# issuer's, which answer 404 unless AUTH_DEV_ISSUER is on (tests/integration/test_dev.py).
PUBLIC = {
    ("GET", "/api/health"),
    ("GET", "/api/dev/jwks.json"),
    ("POST", "/api/dev/token"),
    ("GET", "/api/dev/accounts"),
    ("POST", "/api/dev/accounts"),
}

# A valid body per route, so a 404 can't be a 422 in disguise.
BODIES: dict[tuple[str, str], dict[str, Any]] = {
    ("PATCH", "/api/searches/{search_id}"): {"status": "closed"},
}


@dataclass
class Owned:
    """Recruiter A's rows, which recruiter B tries to reach."""

    search: Search


# Path parameter name -> the id of A's row to put there.
IDS = {
    "search_id": lambda owned: owned.search.id,
}


def routes(app: FastAPI) -> list[tuple[str, str]]:
    """Every operation the app serves, read from its OpenAPI schema (which lists each route,
    however its router was included)."""
    return [
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    ]


def params(path: str) -> list[str]:
    return re.findall(r"{(\w+)}", path)


def fill(path: str, values: dict[str, Any]) -> str:
    return re.sub(r"{(\w+)}", lambda m: str(values[m.group(1)]), path)


BAD_TOKENS = {
    "none": None,
    "not a jwt": "Bearer not-a-jwt",
    "wrong scheme": f"Basic {mint_dev_token('b@example.com')}",
    "expired": f"Bearer {mint_dev_token('b@example.com', ttl=-120)}",
    "unverified": f"Bearer {mint_dev_token('b@example.com', verified=False)}",
}


@pytest.mark.parametrize("bad", BAD_TOKENS)
async def test_every_private_route_needs_a_valid_token(
    client: AsyncClient, app: FastAPI, bad: str
) -> None:
    private = [r for r in routes(app) if r not in PUBLIC]
    assert private, "no private routes found"
    header = BAD_TOKENS[bad]
    headers = {"Authorization": header} if header else {}
    for method, path in private:
        url = fill(path, {p: uuid.uuid4() for p in params(path)})
        r = await client.request(method, url, json=BODIES.get((method, path), {}), headers=headers)
        assert r.status_code == 401, f"{method} {path} answered {r.status_code} ({bad})"
        assert r.headers["www-authenticate"] == "Bearer"


@pytest.fixture
async def owned(session: AsyncSession, make_user: MakeUser) -> Owned:
    a = await make_user(email="a@example.com", name="Recruiter A")
    search = Search(user_id=a.id, title="A's search", brief={})
    session.add(search)
    await session.commit()
    await session.refresh(search)
    return Owned(search=search)


async def test_another_recruiters_ids_answer_404(
    client: AsyncClient, app: FastAPI, owned: Owned, make_user: MakeUser, session: AsyncSession
) -> None:
    sign_in(client, await make_user(email="b@example.com", name="Recruiter B"))
    with_ids = [(m, p) for m, p in routes(app) if params(p) and (m, p) not in PUBLIC]
    assert with_ids, "no routes with ids found"
    for method, path in with_ids:
        missing = [p for p in params(path) if p not in IDS]
        assert not missing, f"{method} {path}: add {missing} to IDS in this test"
        if method in {"POST", "PUT", "PATCH"}:
            assert (method, path) in BODIES, f"{method} {path}: add a valid body to BODIES"
        url = fill(path, {p: IDS[p](owned) for p in params(path)})
        r = await client.request(method, url, json=BODIES.get((method, path)))
        assert r.status_code == 404, f"{method} {path} answered {r.status_code} for A's id"

    await session.refresh(owned.search)
    assert owned.search.status == "draft"


async def test_lists_show_only_your_own_rows(
    client: AsyncClient, owned: Owned, make_user: MakeUser
) -> None:
    sign_in(client, await make_user(email="b@example.com", name="Recruiter B"))
    assert (await client.get("/api/searches")).json() == []
    mine = (await client.post("/api/searches", json={"title": "B's search"})).json()
    assert [s["id"] for s in (await client.get("/api/searches")).json()] == [mine["id"]]


async def test_ids_in_queries_and_bodies_answer_404(
    client: AsyncClient, owned: Owned, make_user: MakeUser, session: AsyncSession
) -> None:
    """Routes that take an id outside the path: messages by search, sending to a search, and
    card keys (cards and files have their own tests in test_cards.py and test_files.py)."""
    sign_in(client, await make_user(email="b@example.com", name="Recruiter B"))
    a = str(owned.search.id)
    r = await client.get("/api/messages", params={"search": a})
    assert r.status_code == 404
    r = await client.post("/api/messages", json={"search_id": a, "body": "hello"})
    assert r.status_code == 404
    r = await client.post("/api/act", json={"verb": "start", "ref": f"plan:search:{a}"})
    assert r.status_code == 404
    [card] = (await client.get("/api/cards", params={"ref": f"plan:search:{a}"})).json()
    assert card["type"] == "unavailable" and card["reason"] == "not_found"
    await session.refresh(owned.search)
    assert owned.search.status == "draft"
