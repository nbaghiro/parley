"""Rows for the outreach tests: a recruiter ready to send, a live search, and candidates."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import demo
from app.log import subject
from app.providers import gmail
from app.shapes import Footer, QuietHours, Rules, dump
from app.tables import Candidate, Connection, Log, Message, Search, User
from tests.conftest import MakeUser

ORIGIN = {"kind": "paste", "fetched_at": "2026-11-01T00:00:00Z"}
VERDICTS = [
    {"line": "Payments or ledger experience", "result": "met", "evidence": "Ledger work."},
    {"line": "Go or Java in production", "result": "met", "evidence": "Go services."},
    {"line": "Seniority and scope", "result": "met", "evidence": "Staff engineer."},
    {"line": "Location fit", "result": "met", "evidence": "Toronto."},
]


def rules(**changes: Any) -> Rules:
    """Rules that never hold a send back: no quiet hours, a postal address in the footer."""
    base = Rules(
        quiet_hours=QuietHours(**{"from": "00:00", "to": "00:00", "tz": "America/Toronto"}),
        footer=Footer(name="Avery Chen, Chen Talent", address="100 King St W, Toronto ON"),
    )
    return base.model_copy(update=changes)


@dataclass
class Setup:
    user: User
    search: Search
    connection: Connection | None


async def ready(
    session: AsyncSession,
    make_user: MakeUser,
    *,
    email: str = "avery@example.com",
    gmail_token: str | None = "fake-refresh-ok",
    **rule_changes: Any,
) -> Setup:
    made = await make_user(email=email)
    user = await session.get(User, made.id)
    assert user is not None
    user.rules = dump(rules(**rule_changes))
    search = Search(
        user_id=user.id,
        title="Senior Backend Engineer, Payments",
        brief=demo._payments_brief(),
        status="live",
        next_source_at=datetime.now(UTC) + timedelta(days=1),
    )
    session.add(search)
    connection = None
    if gmail_token is not None:
        grant = gmail.Grant(refresh_token=gmail_token, scopes=gmail.SCOPES, email=email)
        connection = Connection(
            user_id=user.id, provider="gmail", handle=email, secret=gmail.secret_for(grant)
        )
        session.add(connection)
    await session.commit()
    return Setup(user=user, search=search, connection=connection)


async def candidate(
    session: AsyncSession,
    setup: Setup,
    *,
    name: str = "Maya Okafor",
    stage: str = "approved",
    email: str | None = "maya@lumenpay.example",
    linkedin: str | object | None = ...,
    company: str = "Lumen Pay",
    verified: str | None = "verified",
    search: Search | None = None,
) -> Candidate:
    if linkedin is ...:
        linkedin = "https://www.linkedin.com/in/" + name.lower().replace(" ", "-")
    c = Candidate(
        search_id=(search or setup.search).id,
        name=name,
        email=email,
        linkedin=linkedin if isinstance(linkedin, str) else None,
        profile={"title": "Staff Engineer, Payments", "company": company, "location": "Toronto"},
        origin=ORIGIN,
        verdicts=VERDICTS,
        stage=stage,
    )
    session.add(c)
    await session.flush()
    if email and verified:
        session.add(
            Log(
                user_id=setup.user.id,
                actor="writer",
                verb="email.verified",
                subject=subject("candidate", c.id),
                data={"email": email, "result": verified},
            )
        )
    await session.commit()
    return c


async def message(
    session: AsyncSession,
    setup: Setup,
    c: Candidate,
    *,
    channel: str = "email",
    status: str = "draft",
    subject_line: str | None = "Senior Backend Engineer at Northwind",
    body: str = "Hi Maya,\n\nYour ledger work stood out to me. Open to a short call?\n\nAvery",
    due_at: datetime | None = None,
    sent_at: datetime | None = None,
    thread_id: str | None = None,
) -> Message:
    m = Message(
        user_id=setup.user.id,
        search_id=c.search_id,
        candidate_id=c.id,
        channel=channel,
        speaker="writer",
        subject=subject_line if channel == "email" else None,
        body=body,
        status=status,
        due_at=due_at or datetime.now(UTC) - timedelta(minutes=1),
        sent_at=sent_at,
        thread_id=thread_id,
        external_id=f"ext-{c.id}-{sent_at.timestamp()}" if sent_at else None,
    )
    session.add(m)
    await session.commit()
    return m
