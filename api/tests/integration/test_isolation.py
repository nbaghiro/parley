"""Recruiters can't see or change each other's rows. Every route that takes an id answers 404
for another recruiter's (the same as one that doesn't exist), every list leaves their rows out,
and nothing the intruder sends changes the owner's data.

`test_every_route_is_checked` fails when a route is added without a line here."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app import candidates, decisions, demo
from app.main import create_app
from app.settings import get_settings
from app.signals import RecordingClient
from app.tables import Candidate, Decision, Message, Person, Search
from tests import outreach
from tests.conftest import MakeUser
from tests.helpers import send, sign_in

# Routes that only ever read or change the signed-in recruiter's own account, or that are
# addressed by a signed token rather than an id.
OWN_ONLY = {
    "GET /api/health",
    "GET /api/me",
    "DELETE /api/me",
    "GET /api/settings/usage",
    "GET /api/settings",
    "PUT /api/settings",
    "POST /api/settings/pause",
    "POST /api/settings/resume",
    "GET /api/connections",
    "PUT /api/connections/{provider}",
    "DELETE /api/connections/{provider}",
    "GET /api/connections/gmail/start",
    "POST /api/connections/gmail/callback",
    "GET /api/files/raw/{token}",
    "GET /u/{token}",
    "POST /u/{token}",
    "POST /api/searches",
    "POST /api/files",
    "POST /api/never-contact",
    "POST /api/billing/checkout",
    "POST /api/billing/portal",
    # Signed by Stripe; it finds the account by the Stripe customer the event names.
    "POST /api/stripe/webhook",
}

# Signing in: these act on no recruiter's rows. They take an address, never an id, and answer
# for the session cookie the caller holds (`test_sign_in_routes_reach_no_one_elses_account`).
ANONYMOUS = {
    "POST /api/auth/sign-up",
    "POST /api/auth/verify",
    "POST /api/auth/sign-in",
    "POST /api/auth/code",
    "POST /api/auth/code/sign-in",
    "POST /api/auth/reset",
    "GET /api/auth/session",
    "POST /api/auth/sign-out",
    "GET /api/auth/google",
    "GET /api/auth/google/callback",
}

# Checked below with the owner's ids (404) or as lists (the owner's rows left out).
CHECKED = {
    "GET /api/searches",
    "GET /api/searches/{search_id}",
    "PATCH /api/searches/{search_id}",
    "POST /api/searches/{search_id}/pause",
    "POST /api/searches/{search_id}/resume",
    "POST /api/searches/{search_id}/close",
    "GET /api/turns",
    "POST /api/chat",
    "GET /api/people/{person_id}/timeline",
    "GET /api/cards",
    "POST /api/act",
    "GET /api/needs/count",
    "GET /api/needs",
    "GET /api/decisions",
    "POST /api/decisions/resolve",
    "GET /api/people",
    "GET /api/people/{person_id}",
    "GET /api/today",
    "GET /api/never-contact",
    "DELETE /api/never-contact/{person_id}",
    "GET /api/activity",
}


def test_every_route_is_checked() -> None:
    paths = create_app().openapi()["paths"]
    routes = {
        f"{method.upper()} {path}"
        for path, ops in paths.items()
        for method in ops
        if not path.startswith("/api/dev/")
    }
    assert routes - OWN_ONLY - CHECKED - ANONYMOUS == set()
    assert CHECKED - routes == set()
    assert ANONYMOUS - routes == set()


class Owner:
    def __init__(
        self, setup: outreach.Setup, c: Candidate, m: Message, d: Decision, file_key: str
    ) -> None:
        self.setup = setup
        self.search = setup.search
        self.candidate = c
        self.message = m
        self.decision = d
        self.file_key = file_key


@pytest.fixture
async def owner(client: AsyncClient, make_user: MakeUser, session: AsyncSession) -> Owner:
    setup = await outreach.ready(session, make_user)
    # A file sent in the search's thread, the way the app sends one: uploaded, then attached.
    sign_in(client, setup.user)
    r = await client.post(
        "/api/files",
        files={"file": ("jd.txt", b"Staff engineer, payments.", "text/plain")},
    )
    assert r.status_code == 201, r.text
    r, _ = await send(
        client, "A note for this search", search_id=str(setup.search.id), files=[r.json()["key"]]
    )
    assert r.status_code == 200, r.text
    turns = (await client.get("/api/turns", params={"search": str(setup.search.id)})).json()
    [key] = [a["key"] for t in turns["turns"] for a in t["attachments"]]
    talking = await outreach.candidate(session, setup, stage="contacted")
    m = await outreach.message(session, setup, talking, status="approved")
    waiting = await outreach.candidate(session, setup, name="Dan Ray", stage="new")
    await candidates.propose(
        session, setup.user, setup.search, waiting, await outreach.person_of(session, waiting)
    )
    await session.commit()
    d = await decisions.open_one(
        session, user_id=setup.user.id, kind="person", candidate_id=waiting.id
    )
    assert d is not None
    client.headers.pop("Authorization")
    return Owner(setup, talking, m, d, key)


async def _as_intruder(client: AsyncClient, make_user: MakeUser) -> None:
    sign_in(client, await make_user(email="blake@example.com", name="Blake Moss"))


async def test_ids_from_another_recruiter_answer_404(
    client: AsyncClient,
    make_user: MakeUser,
    session: AsyncSession,
    owner: Owner,
    sent: RecordingClient,
) -> None:
    await _as_intruder(client, make_user)
    sid, cid, pid = owner.search.id, owner.candidate.id, owner.candidate.person_id
    did, mid = owner.decision.id, owner.message.id
    requests: list[tuple[str, str, dict[str, Any]]] = [
        ("GET", f"/api/searches/{sid}", {}),
        ("PATCH", f"/api/searches/{sid}", {"json": {"rules": {"autonomy": "autopilot"}}}),
        ("POST", f"/api/searches/{sid}/pause", {}),
        ("POST", f"/api/searches/{sid}/resume", {}),
        ("POST", f"/api/searches/{sid}/close", {"json": {"reason": "filled"}}),
        ("POST", "/api/act", {"json": {"verb": "start", "ref": f"plan:search:{sid}"}}),
        (
            "POST",
            "/api/act",
            {
                "json": {
                    "verb": "edit_section",
                    "ref": f"plan:search:{sid}",
                    "args": {"section": "line", "value": 50},
                }
            },
        ),
        ("GET", "/api/turns", {"params": {"search": str(sid)}}),
        ("GET", f"/api/people/{pid}/timeline", {}),
        ("GET", f"/api/people/{pid}", {}),
        ("DELETE", f"/api/never-contact/{pid}", {}),
        ("POST", "/api/act", {"json": {"verb": "pause", "ref": f"person:candidate:{cid}"}}),
        ("POST", "/api/act", {"json": {"verb": "approve", "ref": f"person:candidate:{cid}"}}),
        ("POST", "/api/act", {"json": {"verb": "approve", "ref": f"draft:message:{mid}"}}),
        ("POST", "/api/act", {"json": {"verb": "discard", "ref": f"draft:message:{mid}"}}),
        ("GET", "/api/needs", {"params": {"search": str(sid)}}),
        ("GET", "/api/decisions", {"params": {"search": str(sid)}}),
        (
            "POST",
            "/api/decisions/resolve",
            {"json": {"decision_ids": [str(did)], "answer": "approve"}},
        ),
        ("GET", "/api/people", {"params": {"search": str(sid)}}),
        ("GET", "/api/activity", {"params": {"search": str(sid)}}),
        ("GET", "/api/activity", {"params": {"candidate": str(cid)}}),
        ("POST", "/api/act", {"json": {"verb": "open", "ref": f"file:file:{owner.file_key}"}}),
        *(
            ("POST", "/api/act", {"json": {"verb": verb, "ref": f"person:candidate:{cid}"}})
            for verb in ("resume", "send_now", "cancel", "take_over")
        ),
    ]
    for method, url, extra in requests:
        r = await client.request(method, url, **extra)
        assert r.status_code == 404, (method, url, r.status_code, r.text)
        assert r.json()["detail"]["code"] == "not_found", (method, url)

    r, _ = await send(client, "Pause it", search_id=str(sid))
    assert r.status_code == 404

    refs = [f"person:candidate:{cid}", f"draft:message:{mid}", f"stats:search:{sid}"]
    cards = (await client.get("/api/cards", params=[("ref", ref) for ref in refs])).json()
    assert [(c["type"], c["reason"]) for c in cards] == [("unavailable", "not_found")] * 3

    # Nothing of the owner's changed, and no workflow was told anything.
    await session.refresh(owner.search)
    await session.refresh(owner.decision)
    await session.refresh(owner.candidate)
    assert owner.search.status == "running"
    assert owner.decision.status == "open"
    assert owner.candidate.paused_at is None
    assert owner.candidate.stage == "contacted"
    await session.refresh(owner.message)
    assert owner.message.status == "approved"
    person = await session.get(Person, pid)
    assert person is not None
    await session.refresh(person)
    assert person.do_not_contact is None
    assert sent.sent == []


async def test_lists_leave_out_another_recruiters_rows(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, owner: Owner
) -> None:
    await _as_intruder(client, make_user)
    assert (await client.get("/api/searches")).json() == []
    assert (await client.get("/api/needs")).json()["total"] == 0
    assert (await client.get("/api/needs/count")).json() == {"total": 0}
    assert (await client.get("/api/decisions")).json()["decisions"] == []
    resolved = await client.get("/api/decisions", params={"status": "resolved"})
    assert resolved.json()["decisions"] == []
    people = (await client.get("/api/people")).json()
    assert people["people"] == []
    assert people["total"] == 0
    assert (await client.get("/api/activity")).json()["entries"] == []
    assert (await client.get("/api/never-contact")).json() == []
    assert (await client.get("/api/turns", params={"today": 1})).json()["turns"] == []
    today = (await client.get("/api/today")).json()
    assert today["needs_total"] == 0
    assert today["has_searches"] is False

    # The owner still sees their own.
    sign_in(client, owner.setup.user)
    assert [s["id"] for s in (await client.get("/api/searches")).json()] == [str(owner.search.id)]
    assert (await client.get("/api/needs/count")).json() == {"total": 1}
    assert (await client.get("/api/people")).json()["total"] == 2


async def test_a_batch_naming_another_recruiters_decision_changes_nothing(
    client: AsyncClient, make_user: MakeUser, session: AsyncSession, owner: Owner
) -> None:
    """Mixing one's own decision with someone else's is refused whole."""
    intruder = await make_user(email="blake@example.com", name="Blake Moss")
    search = Search(
        user_id=intruder.id, title="Mine", status="running", brief=demo.payments_brief()
    )
    session.add(search)
    await session.commit()
    setup = outreach.Setup(user=intruder, search=search, connection=None)
    mine = await outreach.candidate(session, setup, name="Ana Ruiz", stage="new")
    await candidates.propose(
        session, intruder, search, mine, await outreach.person_of(session, mine)
    )
    await session.commit()
    d = await decisions.open_one(session, user_id=intruder.id, kind="person", candidate_id=mine.id)
    assert d is not None
    sign_in(client, intruder)
    r = await client.post(
        "/api/decisions/resolve",
        json={"decision_ids": [str(d.id), str(owner.decision.id)], "answer": "approve"},
    )
    assert r.status_code == 404
    await session.refresh(d)
    assert d.status == "open"


async def test_sign_in_routes_reach_no_one_elses_account(
    client: AsyncClient,
    make_user: MakeUser,
    session: AsyncSession,
    owner: Owner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Signed in as the intruder, the sign-in routes say nothing about the owner and change
    nothing of theirs, and a stand-in session of the intruder's own sees only their rows."""

    monkeypatch.setattr(get_settings(), "auth_stand_in", True)
    origin = {"Origin": get_settings().app_url}
    owner_email = owner.setup.user.email
    await _as_intruder(client, make_user)

    # The session route answers for the cookie, not the bearer.
    r = await client.get("/api/auth/session")
    assert r.json() == {"user": None, "expired": False}
    r = await client.post(
        "/api/auth/sign-in", json={"email": owner_email, "password": "guessing-1"}, headers=origin
    )
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "wrong_password"
    for path in ("/api/auth/code", "/api/auth/reset"):
        r = await client.post(path, json={"email": owner_email}, headers=origin)
        assert r.status_code == 202
    r = await client.post("/api/auth/sign-out", headers=origin)
    assert r.status_code == 204

    # A session of the intruder's own, by code: their rows only.
    client.headers.pop("Authorization")
    r = await client.post("/api/auth/code", json={"email": "casey@example.com"}, headers=origin)
    r = await client.post(
        "/api/auth/code/sign-in",
        json={"email": "casey@example.com", "code": "000000"},
        headers=origin,
    )
    assert r.status_code == 200, r.text
    assert (await client.get("/api/searches")).json() == []
    r = await client.get(f"/api/searches/{owner.search.id}")
    assert r.status_code == 404

    await session.refresh(owner.search)
    assert owner.search.status == "running"
    sign_in(client, owner.setup.user)
    assert (await client.get("/api/needs/count")).json() == {"total": 1}
