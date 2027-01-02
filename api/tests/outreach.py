"""Rows for the outreach tests: a recruiter ready to send, a running search, and candidates."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app import addresses, demo, drafts, scoring
from app.providers import gmail
from app.shapes import Footer, Origin, Profile, QuietHours, Rules, Step, Verdict
from app.tables import Candidate, Connection, Message, Person, PersonEmail, Search, User
from tests.conftest import MakeUser

ORIGIN = Origin(kind="paste", fetched_at=datetime(2026, 11, 1, tzinfo=UTC))
VERDICTS = [
    Verdict(line="Payments or ledger experience", result="met", evidence="Ledger work."),
    Verdict(line="Go or Java in production", result="met", evidence="Go services."),
    Verdict(line="Seniority and scope", result="met", evidence="Staff engineer."),
    Verdict(line="Location fit", result="met", evidence="Toronto."),
]
SEQUENCE = [
    Step(day=0, channel="email", label="Intro"),
    Step(day=4, channel="email", label="Follow-up"),
]


def rules(**changes: object) -> Rules:
    """Rules that never hold a send back: no quiet hours, a postal address in the footer, and
    every message approved by the recruiter."""
    base = Rules(
        autonomy="everything",
        sequence=SEQUENCE,
        quiet_hours=QuietHours(**{"from": "00:00", "to": "00:00", "tz": "America/Toronto"}),
        footer=Footer(name="Avery Chen, Chen Talent", address="100 King St W, Toronto ON"),
    )
    return base.model_copy(update=changes)


def quiet_now() -> tuple[QuietHours, datetime]:
    """Quiet hours in UTC from the hour before now to two hours after it, and when they end. A
    test inside them stays inside them whatever the time of day, midnight included."""
    hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    start, end = hour - timedelta(hours=1), hour + timedelta(hours=2)
    quiet = QuietHours(**{"from": f"{start:%H:%M}", "to": f"{end:%H:%M}", "tz": "UTC"})
    return quiet, end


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
    **rule_changes: object,
) -> Setup:
    made = await make_user(email=email)
    user = await session.get(User, made.id)
    assert user is not None
    user.rules = rules(**rule_changes)
    search = Search(
        user_id=user.id,
        title="Senior Backend Engineer, Payments",
        brief=demo.payments_brief(),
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
    verdicts: list[Verdict] | None = None,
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
        emails=[address(setup.user, email, verified)] if email else [],
        linkedin=linkedin if isinstance(linkedin, str) else None,
        profile=Profile(title="Staff Engineer, Payments", company=company, location="Toronto"),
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
        fit=scoring.fit(found, chosen.brief.rubric.value),
        stage=stage,
    )
    session.add(c)
    await session.commit()
    return c


def address(user: User, email: str, verified: str | None = "verified") -> PersonEmail:
    """One address for a new person: `verified` is its status (checked a moment ago), or None
    for one nobody has checked."""
    return PersonEmail(
        user_id=user.id,
        email=email.lower(),
        kind=addresses.kind_of(email),
        source="paste",
        status=verified or "unknown",
        checked_at=datetime.now(UTC) if verified else None,
    )


def email_of(person: Person) -> PersonEmail:
    """The person's only address."""
    [row] = person.emails
    return row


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
    if channel == "email" and status in ("sending", "sent"):
        person = await person_of(session, c)
        first = addresses.first_choice(person.emails, datetime.now(UTC))
        m.address = first.email if first else None
    session.add(m)
    await session.commit()
    return m


async def drafted(session: AsyncSession, setup: Setup, c: Candidate) -> Message:
    """The intro drafted and gated through `app.drafts`, not inserted as a row like `message`."""
    person = await person_of(session, c)
    m = await drafts.draft_step(
        session,
        setup.user,
        setup.search,
        c,
        person,
        channel="email",
        subject_line="Payments at Northwind",
        body="Hi Maya, your ledger work stood out.",
    )
    await drafts.gate(session, setup.user, setup.search, c, person, m)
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
