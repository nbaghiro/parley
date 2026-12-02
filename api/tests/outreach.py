"""Rows for the outreach tests: a recruiter ready to send, a running search, and candidates."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import demo, scoring
from app.providers import gmail
from app.shapes import Brief, Footer, QuietHours, Rules, Step, dump
from app.tables import Candidate, Connection, Message, Person, Search, User
from tests.conftest import MakeUser

ORIGIN = {"kind": "paste", "fetched_at": "2026-11-01T00:00:00Z"}
VERDICTS = [
    {"line": "Payments or ledger experience", "result": "met", "evidence": "Ledger work."},
    {"line": "Go or Java in production", "result": "met", "evidence": "Go services."},
    {"line": "Seniority and scope", "result": "met", "evidence": "Staff engineer."},
    {"line": "Location fit", "result": "met", "evidence": "Toronto."},
]
SEQUENCE = [
    Step(day=0, channel="email", label="Intro"),
    Step(day=4, channel="email", label="Follow-up"),
]


def rules(**changes: Any) -> Rules:
    """Rules that never hold a send back: no quiet hours, a postal address in the footer, and
    every message approved by the recruiter."""
    base = Rules(
        autonomy="everything",
        sequence=SEQUENCE,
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
        status="running",
        started_at=datetime.now(UTC) - timedelta(days=1),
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
    email: str | object | None = ...,
    linkedin: str | object | None = ...,
    company: str = "Lumen Pay",
    verified: str | None = "verified",
    search: Search | None = None,
    verdicts: list[dict[str, Any]] | None = None,
) -> Candidate:
    if linkedin is ...:
        linkedin = "https://www.linkedin.com/in/" + name.lower().replace(" ", "-")
    if email is ...:
        domain = company.lower().replace(" ", "")
        email = f"{name.split()[0].lower()}@{domain}.example"
    assert email is None or isinstance(email, str)
    chosen = search or setup.search
    person = Person(
        user_id=setup.user.id,
        name=name,
        email=email,
        email_status=verified if email and verified else "unknown",
        email_checked_at=datetime.now(UTC) if email and verified else None,
        linkedin=linkedin if isinstance(linkedin, str) else None,
        profile={"title": "Staff Engineer, Payments", "company": company, "location": "Toronto"},
        origin=ORIGIN,
    )
    session.add(person)
    await session.flush()
    found = VERDICTS if verdicts is None else verdicts
    c = Candidate(
        user_id=setup.user.id,
        search_id=chosen.id,
        person_id=person.id,
        verdicts=found,
        fit=scoring.fit(
            scoring.verdicts_of(found), Brief.model_validate(chosen.brief).rubric.value
        ),
        stage=stage,
    )
    session.add(c)
    await session.commit()
    return c


async def person_of(session: AsyncSession, c: Candidate) -> Person:
    p = await session.get(Person, c.person_id)
    assert p is not None
    return p


async def message(
    session: AsyncSession,
    setup: Setup,
    c: Candidate,
    *,
    channel: str = "email",
    status: str = "draft",
    key: str | None = "step:0",
    subject_line: str | None = "Senior Backend Engineer at Northwind",
    body: str = "Hi Maya,\n\nYour ledger work stood out to me. Open to a short call?\n\nAvery",
    due_at: datetime | None = None,
    sent_at: datetime | None = None,
    thread_id: str | None = None,
) -> Message:
    m = Message(
        user_id=setup.user.id,
        candidate_id=c.id,
        channel=channel,
        direction="out",
        key=key,
        author="parley",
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


async def reply(
    session: AsyncSession,
    setup: Setup,
    c: Candidate,
    *,
    body: str = "Thanks. What does on-call look like?",
    channel: str = "email",
    intent: str | None = None,
) -> Message:
    m = Message(
        user_id=setup.user.id,
        candidate_id=c.id,
        channel=channel,
        direction="in",
        status="received",
        intent=intent,
        subject="Re: Senior Backend Engineer at Northwind" if channel == "email" else None,
        body=body,
        sent_at=datetime.now(UTC),
    )
    session.add(m)
    await session.commit()
    return m
