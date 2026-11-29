"""Demo accounts for trying Parley locally, one per stage a recruiter passes through.

Run with `make seed` (or `uv run python -m app.demo`). Running it again deletes the demo
accounts and everything they own, then creates them fresh, so it is safe to repeat. It refuses
to run in production.

Sign-in belongs to Neon Auth, so these accounts have no password. Each row's `auth_id` is the
`sub` a development token carries for its address (`app.auth.dev_sub`), so with
`AUTH_DEV_ISSUER=true` the web app's dev adapter signs in as them through `POST /api/dev/token`.
The addresses are on example.com, so nothing can reach a real person.

The stages, in the order a recruiter meets them:

- `new`      first sign-in: default rules, no searches, nothing connected
- `drafting` first search drafted from a pasted job description, plan not started yet
- `started`  first search just started: live, nothing sourced yet, nothing waiting
- `active`   a few weeks in: Gmail and People Data Labs connected, searches live, paused and
             closed, candidates at every stage with scores and reasons (two proposed, one below
             the bar, one added this morning and not scored yet), drafts waiting for approval, a
             reply, a hand-off, a block list, and a reply on the paused search that failed (a
             notice with Try again)
- `outreach` writing to people (M4): Gmail connected, no quiet hours, a live search with an
             intro email and a LinkedIn note waiting for approval, a follow-up approved for
             later, an intro to someone written to from an earlier (closed) search last month,
             and proposed people to approve whom the Writer then drafts for: one whose address
             Findymail finds, one at a company with no domain to find (so the Writer writes on
             LinkedIn), one whose address fails verification, one whose address can't be
             checked and who has no LinkedIn (so the Writer can't draft until asked again),
             and one at a domain that accepts any address (risky)
- `replies`  replies coming in (M5): Gmail connected, no quiet hours, a live search where one
             person asked a question and has an answer drafted, one asked about pay and was
             handed over by the hand-off rules, one opted out, one is interested and was
             answered, and two are waiting on the intro (one with a follow-up approved for
             later) for an end-to-end spec to have reply or bounce through the fake inbox;
             the one written to five days ago also had a LinkedIn note in between
- `wrapped`  between roles: one search closed with a hire in progress, one paused, nothing
             waiting

`seed_stage` builds one stage for any address, which `POST /api/dev/accounts` uses to give each
Playwright spec its own account, so specs running in parallel never share rows.

Every account with an open search also gets this morning's summary in its Today conversation
(`_brief_today`), written from the facts without a model, as the brief job does when the model
can't be used, and marked as today's so the worker doesn't write another. Without it, whether
Today showed a summary would depend on the time of day the seed ran.

Candidates are created at their stage directly rather than walked through `set_stage`: this is
seed data describing a history, and the log rows below record the parts of it the app shows.
"""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import product
from typing import Any, Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crypto
from app.auth import dev_sub
from app.db import dispose_engine, get_sessionmaker
from app.log import subject
from app.providers import gmail, storage
from app.settings import get_settings
from app.shapes import (
    Brief,
    CareerItem,
    Criteria,
    Footer,
    Origin,
    Profile,
    QuietHours,
    Role,
    RubricLine,
    Rules,
    Section,
    Source,
    Step,
    Verdict,
    dump,
)
from app.tables import Block, Candidate, Connection, Log, Message, Search, User

DOMAIN = "example.com"

Landing = Literal["today", "search"]
Stage = Literal["new", "drafting", "started", "active", "outreach", "replies", "wrapped"]


@dataclass(frozen=True)
class Account:
    key: Stage
    email: str
    name: str
    stage: str
    # Where the app should open after signing in: Today, or the account's newest search.
    lands: Landing


ACCOUNTS = [
    Account("new", f"demo.new@{DOMAIN}", "Avery Chen", "First sign-in, nothing set up", "today"),
    Account(
        "drafting",
        f"demo.drafting@{DOMAIN}",
        "Jordan Reyes",
        "First search drafted, plan not started",
        "search",
    ),
    Account(
        "started",
        f"demo.started@{DOMAIN}",
        "Riley Morgan",
        "First search live, nothing sourced yet",
        "search",
    ),
    Account(
        "active", f"demo.active@{DOMAIN}", "Sam Patel", "A few weeks in, searches running", "today"
    ),
    Account(
        "outreach",
        f"demo.outreach@{DOMAIN}",
        "Casey Brooks",
        "Writing to people, drafts waiting",
        # Two searches (the live one and an earlier closed one), so the app opens on Today.
        "today",
    ),
    Account(
        "replies",
        f"demo.replies@{DOMAIN}",
        "Morgan Ellis",
        "Replies coming in, answers to send",
        "search",
    ),
    Account(
        "wrapped",
        f"demo.wrapped@{DOMAIN}",
        "Noor Haddad",
        "Between roles, nothing waiting",
        "today",
    ),
]


def _now() -> datetime:
    return datetime.now(UTC)


def _gmail(user: User, address: str) -> Connection:
    """A Gmail connection holding a sealed grant that isn't real. The fake Gmail sends with it;
    the real one would refuse it and ask the recruiter to reconnect."""
    grant = gmail.Grant(refresh_token="demo-not-a-real-token", scopes=gmail.SCOPES, email=address)
    return Connection(
        user_id=user.id, provider="gmail", handle=address, secret=gmail.secret_for(grant)
    )


def _verified(user: User, c: Candidate, result: str = "verified", *, days_ago: float = 1) -> Log:
    return _log(
        user,
        "email.verified",
        subject("candidate", c.id),
        {"email": c.email, "result": result, "detail": "ok", "provider": "millionverifier"},
        actor="writer",
        ago=timedelta(days=days_ago),
    )


def _origin(kind: str, days_ago: float) -> Any:
    return dump(Origin(kind=kind, fetched_at=_now() - timedelta(days=days_ago)))


PAYMENTS_JD = (
    "Senior Backend Engineer, Payments. Northwind is hiring a senior backend engineer to own "
    "our ledger and payouts services. You'll design idempotent payment flows, run Postgres at "
    "scale and mentor two engineers. Toronto or remote in Canada. Go or Java, six or more years."
)


def _payments_brief(by: str = "planner") -> Any:
    at = _now() - timedelta(days=20)
    return dump(
        Brief(
            role=Section[Role](
                value=Role(
                    title="Senior Backend Engineer, Payments",
                    company="Northwind",
                    location="Toronto or remote in Canada",
                    level="Senior",
                    salary="$170k to $195k CAD",
                ),
                by=by,
                at=at,
            ),
            objective=Section[str](
                value="Hire one engineer to own the ledger and payouts services this quarter.",
                by="planner",
                at=at,
            ),
            criteria=Section[Criteria](
                value=Criteria(
                    must=["Payments or ledger systems", "Go or Java", "6+ years backend"],
                    nice=["Postgres at scale", "Mentoring"],
                    titles=["Senior Backend Engineer", "Staff Engineer", "Backend Lead"],
                    locations=["Toronto", "Remote, Canada"],
                ),
                by="planner",
                at=at,
            ),
            rubric=Section[list[RubricLine]](
                value=[
                    RubricLine(line="Payments or ledger experience", weight=35),
                    RubricLine(line="Go or Java in production", weight=25),
                    RubricLine(line="Seniority and scope", weight=25),
                    RubricLine(line="Location fit", weight=15),
                ],
                by="planner",
                at=at,
            ),
            line=Section[int](value=80, by="user", at=at),
            sequence=Section[list[Step]](
                value=[
                    Step(day=0, channel="email", label="Intro"),
                    Step(day=4, channel="email", label="Follow-up"),
                ],
                by="planner",
                at=at,
            ),
            handoff=Section[list[str]](value=["asks about pay"], by="user", at=at),
            source=Section[Source](value=Source(kind="paste", text=PAYMENTS_JD)),
        )
    )


def _brief(title: str, company: str, location: str, must: list[str]) -> Any:
    return dump(
        Brief(
            role=Section[Role](value=Role(title=title, company=company, location=location)),
            criteria=Section[Criteria](value=Criteria(must=must, titles=[title])),
            rubric=Section[list[RubricLine]](
                value=[RubricLine(line=m, weight=100 // len(must)) for m in must]
            ),
        )
    )


@dataclass(frozen=True)
class Person:
    name: str
    title: str
    company: str
    location: str
    years: float
    stage: str
    score: int
    email: str | None = None
    # Seeded people have a LinkedIn profile unless this says otherwise.
    linkedin: bool = True


PAYMENTS_PEOPLE = [
    Person("Maya Okafor", "Staff Engineer, Payments", "Lumen Pay", "Toronto", 9, "new", 92),
    Person("Daniel Reyes", "Senior Backend Engineer", "Brightledger", "Remote", 7, "new", 87),
    Person(
        "Priya Natarajan",
        "Backend Lead, Fintech",
        "Coastline",
        "Vancouver",
        8,
        "approved",
        81,
        "priya.natarajan@example.com",
    ),
    Person(
        "Tomás Alvarez",
        "Senior Software Engineer",
        "Harbour Bank",
        "Toronto",
        6,
        "contacted",
        84,
        "tomas.alvarez@example.com",
    ),
    Person(
        "Hannah Lee",
        "Senior Backend Engineer",
        "Fernpay",
        "Ottawa",
        7,
        "replied",
        88,
        "hannah.lee@example.com",
    ),
    Person(
        "Kwame Mensah",
        "Staff Engineer",
        "Trellis Payments",
        "Toronto",
        10,
        "interested",
        90,
        "kwame.mensah@example.com",
    ),
    Person(
        "Sofia Rossi",
        "Senior Engineer, Billing",
        "Quill",
        "Montreal",
        6,
        "handed_off",
        83,
        "sofia.rossi@example.com",
    ),
    Person("Ethan Brooks", "Backend Engineer", "Pinecrest", "Calgary", 4, "skipped", 58),
    Person("Leah Park", "Software Engineer", "Northbeam", "Waterloo", 5, "new", 64),
    Person(
        "Grace Kim",
        "Senior Backend Engineer",
        "Northbeam",
        "Toronto",
        8,
        "declined",
        79,
        "grace.kim@example.com",
    ),
]


def _profile(p: Person) -> Any:
    return dump(
        Profile(
            title=p.title,
            company=p.company,
            location=p.location,
            years=p.years,
            summary=f"{p.title} at {p.company}, {int(p.years)} years building backend systems.",
            skills=["Go", "Postgres", "Kafka"] if p.score >= 80 else ["Python", "Django"],
            career=[
                CareerItem(**{"from": "2021", "to": None, "title": p.title, "company": p.company}),
            ],
        )
    )


PAYMENTS_RUBRIC = [
    ("Payments or ledger experience", 35),
    ("Go or Java in production", 25),
    ("Seniority and scope", 25),
    ("Location fit", 15),
]


def _results_for(score: int) -> tuple[str, ...]:
    """The verdicts on the payments rubric whose fit comes closest to `score`, preferring
    met on the heavier lines, so the seeded fits read like real ones."""
    points = {"met": 1.0, "partial": 0.5, "missed": 0.0}
    best: tuple[str, ...] = ("missed",) * 4
    best_gap = 1000.0
    for combo in product(("met", "partial", "missed"), repeat=4):
        fit = sum(w * points[r] for (_, w), r in zip(PAYMENTS_RUBRIC, combo, strict=True))
        gap = abs(fit - score)
        if gap < best_gap:
            best, best_gap = combo, gap
    return best


def _verdicts(p: Person) -> Any:
    results = _results_for(p.score)
    evidence = {
        "Payments or ledger experience": {
            "met": f"{p.title} at {p.company}, working on payments.",
            "partial": f"{p.title} at {p.company}; billing work, not payments.",
            "missed": "No payments or ledger work in the profile.",
        },
        "Go or Java in production": {
            "met": "Lists Go and Postgres; Go services in production.",
            "partial": "Lists Go as a skill, no production work described.",
            "missed": "Python and Django; no Go or Java.",
        },
        "Seniority and scope": {
            "met": f"{int(p.years)} years, currently {p.title}.",
            "partial": f"{int(p.years)} years, below senior scope.",
            "missed": "Early career.",
        },
        "Location fit": {
            "met": f"Based in {p.location}.",
            "partial": f"Based in {p.location}, open to remote.",
            "missed": f"Based in {p.location}.",
        },
    }
    return dump(
        [
            Verdict(line=line, result=result, evidence=evidence[line][result])
            for (line, _), result in zip(PAYMENTS_RUBRIC, results, strict=True)
        ]
    )


def _linkedin(name: str) -> str:
    return "https://www.linkedin.com/in/" + name.lower().replace(" ", "-").replace("á", "a")


async def _clear(session: AsyncSession, emails: list[str]) -> None:
    # Deleting the user cascades to everything they own; their uploaded files go with them.
    subs = [dev_sub(e) for e in emails]
    for user_id in (await session.scalars(select(User.id).where(User.auth_id.in_(subs)))).all():
        storage.delete_user(user_id)
    await session.execute(delete(User).where(User.auth_id.in_(subs)))


async def _user(session: AsyncSession, account: Account, *, rules: Rules) -> User:
    user = User(
        auth_id=dev_sub(account.email),
        email=account.email,
        name=account.name,
        rules=dump(rules),
        created_at=_now() - timedelta(days=30),
    )
    session.add(user)
    await session.flush()
    return user


def _log(
    user: User,
    verb: str,
    subj: str,
    data: dict[str, Any] | None = None,
    *,
    actor: str = "user",
    ago: timedelta = timedelta(),
) -> Log:
    return Log(
        user_id=user.id,
        actor=actor,
        verb=verb,
        subject=subj,
        data=data or {},
        created_at=_now() - ago,
    )


async def _seed_new(session: AsyncSession, account: Account) -> None:
    await _user(session, account, rules=Rules(footer=Footer(name=account.name)))


async def _seed_drafting(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        footer=Footer(
            name=f"{account.name}, Talent at Northwind", address="200 King St W, Toronto ON"
        )
    )
    user = await _user(session, account, rules=rules)
    search = Search(
        user_id=user.id,
        title="Senior Backend Engineer, Payments",
        brief=_payments_brief(by="planner"),
        status="draft",
    )
    session.add(search)
    await session.flush()
    session.add_all(
        [
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="user",
                body=PAYMENTS_JD,
                created_at=_now() - timedelta(minutes=12),
            ),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="planner",
                body="Here's the plan. Change anything before I start.",
                cards=[{"type": "plan", "ref": f"search:{search.id}"}],
                created_at=_now() - timedelta(minutes=11),
            ),
            _log(user, "search.created", subject("search", search.id), ago=timedelta(minutes=12)),
        ]
    )


async def _seed_active(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        # Sam answers pay questions himself, so only these two hand a conversation over.
        handoff=["asks to speak to a person", "wants to reschedule"],
        approval="intro_only",
        daily_limit=30,
        quiet_hours=QuietHours(**{"from": "18:30", "to": "08:30", "tz": "America/Toronto"}),
        footer=Footer(name=f"{account.name}, Patel Talent", address="100 Queen St W, Toronto ON"),
        brief_at="07:30",
    )
    user = await _user(session, account, rules=rules)

    # Fake credentials, sealed like real ones. Nothing calls a provider with them.
    session.add_all(
        [
            _gmail(user, account.email),
            Connection(
                user_id=user.id,
                provider="pdl",
                handle="People Data Labs key ending 7f2a",
                secret=crypto.seal("demo-not-a-real-key"),
            ),
        ]
    )

    payments = Search(
        user_id=user.id,
        title="Senior Backend Engineer, Payments",
        brief=_payments_brief(),
        status="live",
        next_source_at=_now() + timedelta(hours=6),
        created_at=_now() - timedelta(days=21),
    )
    designer = Search(
        user_id=user.id,
        title="Staff Product Designer",
        brief=_brief(
            "Staff Product Designer", "Northwind", "Toronto", ["Design systems", "B2B SaaS"]
        ),
        status="paused",
        created_at=_now() - timedelta(days=14),
    )
    data = Search(
        user_id=user.id,
        title="Data Engineer",
        brief=_brief(
            "Data Engineer", "Coastline", "Remote, Canada", ["dbt", "Airflow", "Snowflake"]
        ),
        status="closed",
        created_at=_now() - timedelta(days=40),
    )
    session.add_all([payments, designer, data])
    await session.flush()

    people: dict[str, Candidate] = {}
    for i, p in enumerate(PAYMENTS_PEOPLE):
        c = Candidate(
            search_id=payments.id,
            name=p.name,
            email=p.email,
            linkedin=_linkedin(p.name),
            profile=_profile(p),
            origin=_origin("pdl" if i % 3 else "export", 20 - i),
            verdicts=_verdicts(p),
            stage=p.stage,
            created_at=_now() - timedelta(days=20 - i),
        )
        session.add(c)
        people[p.name] = c
    # Added from LinkedIn this morning and not scored yet.
    session.add(
        Candidate(
            search_id=payments.id,
            name="Victor Lim",
            linkedin=_linkedin("Victor Lim"),
            profile=dump(Profile(title="Senior Backend Engineer", company="Quill")),
            origin=_origin("paste", 0.05),
            stage="new",
            created_at=_now() - timedelta(hours=1),
        )
    )
    for name, title in [
        ("Lena Fischer", "Senior Product Designer"),
        ("Omar Haddad", "Design Lead"),
    ]:
        session.add(
            Candidate(
                search_id=designer.id,
                name=name,
                linkedin=_linkedin(name),
                profile=dump(Profile(title=title, location="Toronto")),
                origin=_origin("paste", 12),
                stage="new",
            )
        )
    await session.flush()

    # The closed search's thread: the description and the plan card it was run from, which now
    # reads as closed and can't be edited or started.
    session.add_all(
        [
            Message(
                user_id=user.id,
                search_id=data.id,
                channel="chat",
                speaker="user",
                body="Data Engineer at Coastline, remote in Canada. Needs dbt, Airflow and "
                "Snowflake.",
                created_at=_now() - timedelta(days=40, minutes=2),
            ),
            Message(
                user_id=user.id,
                search_id=data.id,
                channel="chat",
                speaker="planner",
                body="Here's the plan. Change anything before I start.",
                cards=[{"type": "plan", "ref": f"search:{data.id}"}],
                created_at=_now() - timedelta(days=40, minutes=1),
            ),
        ]
    )

    # A reply on the paused design search that didn't finish, waiting with Try again.
    ask = Message(
        user_id=user.id,
        search_id=designer.id,
        channel="chat",
        speaker="user",
        body="Can you tighten the rubric so design systems work counts for more?",
        created_at=_now() - timedelta(days=3, minutes=5),
    )
    session.add(ask)
    await session.flush()
    failed = _log(
        user,
        "notice.raised",
        subject("search", designer.id),
        {
            "level": "error",
            "text": "Parley couldn't finish this reply. Your message is saved, so you can try "
            "again.",
            "fix": "retry",
            "search_id": str(designer.id),
            "message_id": str(ask.id),
        },
        actor="planner",
        ago=timedelta(days=3, minutes=4),
    )
    session.add(failed)
    await session.flush()
    session.add(
        Message(
            user_id=user.id,
            search_id=designer.id,
            channel="chat",
            speaker="planner",
            body="",
            cards=[{"type": "notice", "ref": f"log:{failed.id}"}],
            created_at=_now() - timedelta(days=3, minutes=4),
        )
    )

    def email(
        c: Candidate,
        speaker: str,
        body: str,
        *,
        days_ago: float,
        status: str | None = None,
        sent: bool = False,
        intent: str | None = None,
        subject_line: str | None = None,
    ) -> Message:
        at = _now() - timedelta(days=days_ago)
        return Message(
            user_id=user.id,
            search_id=payments.id,
            candidate_id=c.id,
            channel="email",
            speaker=speaker,
            subject=subject_line,
            body=body,
            status=status,
            intent=intent,
            thread_id=f"demo-thread-{c.id}",
            external_id=f"demo-{uuid.uuid4()}" if (sent or speaker == "candidate") else None,
            sent_at=at if sent else None,
            created_at=at,
        )

    intro = "Senior backend role on payments at Northwind"
    priya, tomas, hannah = people["Priya Natarajan"], people["Tomás Alvarez"], people["Hannah Lee"]
    kwame, sofia, grace = people["Kwame Mensah"], people["Sofia Rossi"], people["Grace Kim"]
    session.add_all(
        [
            # Waiting on Sam: two drafts to approve (they count in Needs you).
            email(
                priya,
                "writer",
                "Hi Priya, your work leading the backend team at Coastline is close to what "
                "Northwind needs for its ledger and payouts services. Open to a short call?",
                days_ago=0.1,
                status="draft",
                subject_line=intro,
            ),
            email(
                hannah,
                "writer",
                "Thanks Hannah. The range is set by the hiring manager; I'll ask Sam to share it "
                "with you directly. Would Thursday work for a first conversation?",
                days_ago=0.05,
                status="draft",
                subject_line=f"Re: {intro}",
            ),
            # History.
            email(
                tomas,
                "writer",
                "Hi Tomás, I'm recruiting for a senior backend engineer on payments at Northwind.",
                days_ago=6,
                status="sent",
                sent=True,
                subject_line=intro,
            ),
            # Both steps of the sequence have gone to Tomás, so nothing more is drafted.
            email(
                tomas,
                "writer",
                "Hi Tomás, following up on my note about the payments role at Northwind. Would a "
                "short call next week work?",
                days_ago=2,
                status="sent",
                sent=True,
                subject_line=f"Re: {intro}",
            ),
            email(
                hannah,
                "writer",
                "Hi Hannah, I'm recruiting for a senior backend engineer on payments at Northwind.",
                days_ago=8,
                status="sent",
                sent=True,
                subject_line=intro,
            ),
            email(
                hannah,
                "candidate",
                "Thanks for reaching out. What's the salary range for this one?",
                days_ago=0.2,
                intent="question",
                subject_line=f"Re: {intro}",
            ),
            email(
                kwame,
                "writer",
                "Hi Kwame, I'm recruiting for a staff-level payments engineer at Northwind.",
                days_ago=10,
                status="sent",
                sent=True,
                subject_line=intro,
            ),
            email(
                kwame,
                "candidate",
                "This sounds interesting. Happy to talk next week.",
                days_ago=7,
                intent="interested",
                subject_line=f"Re: {intro}",
            ),
            email(
                sofia,
                "writer",
                "Hi Sofia, I'm recruiting for a senior engineer on payments at Northwind.",
                days_ago=9,
                status="sent",
                sent=True,
                subject_line=intro,
            ),
            email(
                sofia,
                "candidate",
                "Could I speak with someone on the team directly about the role?",
                days_ago=2,
                intent="question",
                subject_line=f"Re: {intro}",
            ),
            email(
                grace,
                "writer",
                "Hi Grace, I'm recruiting for a senior backend engineer on payments at Northwind.",
                days_ago=12,
                status="sent",
                sent=True,
                subject_line=intro,
            ),
            email(
                grace,
                "candidate",
                "Thanks, but I'm not looking right now.",
                days_ago=11,
                intent="not_now",
                subject_line=f"Re: {intro}",
            ),
            # The search conversation.
            Message(
                user_id=user.id,
                search_id=payments.id,
                channel="chat",
                speaker="user",
                body=PAYMENTS_JD,
                created_at=_now() - timedelta(days=21),
            ),
            Message(
                user_id=user.id,
                search_id=payments.id,
                channel="chat",
                speaker="planner",
                body="Here's the plan. Change anything before I start.",
                cards=[{"type": "plan", "ref": f"search:{payments.id}"}],
                created_at=_now() - timedelta(days=21) + timedelta(minutes=1),
            ),
            Message(
                user_id=user.id,
                search_id=payments.id,
                channel="chat",
                speaker="sourcer",
                body="I scored 38 people overnight. These two clear your bar.",
                cards=[{"type": "people", "ref": f"search:{payments.id}:proposed"}],
                created_at=_now() - timedelta(hours=3),
            ),
        ]
    )

    session.add_all([_verified(user, c, days_ago=12) for c in people.values() if c.email])
    session.add_all(
        [
            Block(user_id=user.id, value="ethan.brooks@example.com", reason="opt_out"),
            Block(user_id=user.id, value="bounced.address@example.com", reason="bounce"),
            _log(user, "search.created", subject("search", payments.id), ago=timedelta(days=21)),
            _log(user, "search.started", subject("search", payments.id), ago=timedelta(days=21)),
            _log(
                user,
                "search.status_changed",
                subject("search", designer.id),
                {"from": "live", "to": "paused"},
                ago=timedelta(days=3),
            ),
            _log(
                user,
                "search.status_changed",
                subject("search", data.id),
                {"from": "live", "to": "closed", "why": "Role filled"},
                ago=timedelta(days=5),
            ),
            _log(
                user,
                "stage.changed",
                subject("candidate", sofia.id),
                {
                    "from": "replied",
                    "to": "handed_off",
                    "why": "Asked to speak to a person",
                    "search_id": str(sofia.search_id),
                    "name": sofia.name,
                },
                actor="writer",
                ago=timedelta(days=2),
            ),
            _log(
                user,
                "stage.changed",
                subject("candidate", grace.id),
                {
                    "from": "replied",
                    "to": "declined",
                    "why": "Not looking right now",
                    "search_id": str(grace.search_id),
                    "name": grace.name,
                },
                actor="writer",
                ago=timedelta(days=11),
            ),
        ]
    )
    await _route_active(session, user, payments, people)


async def _replies_of(session: AsyncSession, c: Candidate) -> list[Message]:
    rows = await session.scalars(
        select(Message)
        .where(Message.candidate_id == c.id, Message.speaker == "candidate")
        .order_by(Message.created_at)
    )
    return list(rows.all())


def _routed(
    user: User,
    search: Search,
    c: Candidate,
    reply: Message,
    *,
    intent: str,
    summary: str,
    handoff: str | None = None,
    answer: Message | None = None,
) -> list[Log]:
    """The log rows a reply the mail job recorded and the reply job read leaves behind, so the
    worker doesn't read a seeded reply again."""
    at = _now() - reply.created_at
    ids = {"candidate_id": str(c.id), "search_id": str(search.id)}
    rows = [
        _log(
            user,
            "reply.received",
            subject("message", reply.id),
            {**ids, "from": c.email, "gmail_id": reply.external_id, "rfc_id": None},
            actor="candidate",
            ago=at,
        ),
        _log(user, "reply.requested", subject("message", reply.id), ids, actor="worker", ago=at),
        _log(
            user,
            "reply.classified",
            subject("message", reply.id),
            {**ids, "intent": intent, "summary": summary, "handoff": handoff},
            actor="writer",
            ago=at - timedelta(seconds=30),
        ),
    ]
    if answer is not None:
        rows.append(
            _log(
                user,
                "answer.drafted",
                subject("message", answer.id),
                {**ids, "reply_id": str(reply.id)},
                actor="writer",
                ago=_now() - answer.created_at,
            )
        )
    return rows


async def _route_active(
    session: AsyncSession, user: User, payments: Search, people: dict[str, Candidate]
) -> None:
    await session.flush()
    hannah, kwame = people["Hannah Lee"], people["Kwame Mensah"]
    sofia, grace = people["Sofia Rossi"], people["Grace Kim"]
    [hannah_reply] = await _replies_of(session, hannah)
    [kwame_reply] = await _replies_of(session, kwame)
    [sofia_reply] = await _replies_of(session, sofia)
    [grace_reply] = await _replies_of(session, grace)
    hannah_answer = await session.scalar(
        select(Message).where(Message.candidate_id == hannah.id, Message.status == "draft")
    )
    assert hannah_answer is not None
    sent_at = _now() - timedelta(days=6, hours=20)
    kwame_answer = Message(
        user_id=user.id,
        search_id=payments.id,
        candidate_id=kwame.id,
        channel="email",
        speaker="writer",
        subject="Re: Senior backend role on payments at Northwind",
        body="Thanks Kwame, glad to hear it. Would Tuesday or Wednesday afternoon work for a "
        "20 minute call?\n\nSam",
        status="sent",
        thread_id=f"demo-thread-{kwame.id}",
        external_id=f"demo-{uuid.uuid4()}",
        due_at=sent_at,
        sent_at=sent_at,
        created_at=sent_at - timedelta(minutes=30),
    )
    session.add(kwame_answer)
    await session.flush()
    session.add_all(
        [
            *_routed(
                user,
                payments,
                hannah,
                hannah_reply,
                intent="question",
                summary="Asks about the salary range.",
                answer=hannah_answer,
            ),
            *_routed(
                user,
                payments,
                kwame,
                kwame_reply,
                intent="interested",
                summary="Says they're interested and free to talk next week.",
                answer=kwame_answer,
            ),
            *_routed(
                user,
                payments,
                sofia,
                sofia_reply,
                intent="question",
                summary="Asks to speak with someone on the team directly.",
                handoff="asks to speak to a person",
            ),
            *_routed(
                user,
                payments,
                grace,
                grace_reply,
                intent="not_now",
                summary="Says they're not looking right now.",
            ),
            Message(
                user_id=user.id,
                search_id=payments.id,
                channel="chat",
                speaker="writer",
                body="Hannah asked about the salary range. Here's an answer to check before it "
                "goes.",
                cards=[{"type": "reply", "ref": f"message:{hannah_reply.id}"}],
                created_at=_now() - timedelta(days=0.05),
            ),
        ]
    )
    for reply in (hannah_reply, kwame_reply, sofia_reply, grace_reply):
        reply.cards = [{"type": "reply", "ref": f"message:{reply.id}"}]


async def _seed_started(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        footer=Footer(name=f"{account.name}, Morgan Search", address="1 Yonge St, Toronto ON")
    )
    user = await _user(session, account, rules=rules)
    search = Search(
        user_id=user.id,
        title="Senior Backend Engineer, Payments",
        brief=_payments_brief(by="planner"),
        status="live",
        next_source_at=_now() + timedelta(hours=10),
        created_at=_now() - timedelta(minutes=40),
    )
    session.add(search)
    await session.flush()
    session.add_all(
        [
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="user",
                body=PAYMENTS_JD,
                created_at=_now() - timedelta(minutes=40),
            ),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="planner",
                body="Here's the plan. Change anything before I start.",
                cards=[{"type": "plan", "ref": f"search:{search.id}"}],
                created_at=_now() - timedelta(minutes=39),
            ),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="user",
                body="Looks good, start it.",
                created_at=_now() - timedelta(minutes=30),
            ),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="planner",
                body="Started. I'll look for people overnight and show you who clears your bar "
                "in the morning.",
                created_at=_now() - timedelta(minutes=29),
            ),
            _log(user, "search.created", subject("search", search.id), ago=timedelta(minutes=40)),
            _log(user, "search.started", subject("search", search.id), ago=timedelta(minutes=30)),
        ]
    )


async def _seed_wrapped(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        approval="intro_only",
        footer=Footer(name=f"{account.name}, Haddad Recruiting", address="5 Bay St, Toronto ON"),
    )
    user = await _user(session, account, rules=rules)
    gmail = _gmail(user, account.email)
    data = Search(
        user_id=user.id,
        title="Data Engineer",
        brief=_brief(
            "Data Engineer", "Coastline", "Remote, Canada", ["dbt", "Airflow", "Snowflake"]
        ),
        status="closed",
        created_at=_now() - timedelta(days=45),
    )
    designer = Search(
        user_id=user.id,
        title="Staff Product Designer",
        brief=_brief(
            "Staff Product Designer", "Northwind", "Toronto", ["Design systems", "B2B SaaS"]
        ),
        status="paused",
        created_at=_now() - timedelta(days=20),
    )
    session.add_all([gmail, data, designer])
    await session.flush()
    for i, (name, title, stage) in enumerate(
        [
            ("Ines Duarte", "Senior Data Engineer", "interested"),
            ("Marcus Webb", "Data Engineer", "declined"),
            ("Yuki Tanaka", "Analytics Engineer", "contacted"),
        ]
    ):
        session.add(
            Candidate(
                search_id=data.id,
                name=name,
                linkedin=_linkedin(name),
                profile=dump(Profile(title=title, location="Remote, Canada")),
                origin=_origin("export", 40 - i),
                stage=stage,
                created_at=_now() - timedelta(days=40 - i),
            )
        )
    session.add_all(
        [
            _log(user, "search.created", subject("search", data.id), ago=timedelta(days=45)),
            _log(
                user,
                "search.status_changed",
                subject("search", data.id),
                {"from": "live", "to": "closed", "why": "Role filled"},
                ago=timedelta(days=4),
            ),
            _log(
                user,
                "search.status_changed",
                subject("search", designer.id),
                {"from": "live", "to": "paused"},
                ago=timedelta(days=6),
            ),
        ]
    )


OUTREACH_PEOPLE = [
    # Approved, an intro email waiting for approval.
    Person(
        "Daniel Reyes",
        "Senior Backend Engineer",
        "Brightledger",
        "Toronto",
        7,
        "approved",
        87,
        "daniel.reyes@brightledger.example",
    ),
    # Approved, no email: a LinkedIn note waiting to be copied and marked sent.
    Person("Leah Park", "Staff Engineer, Payments", "Northbeam", "Waterloo", 9, "approved", 84),
    # Contacted two days ago, a follow-up approved for later.
    Person(
        "Tomás Alvarez",
        "Senior Software Engineer",
        "Harbour Bank",
        "Toronto",
        6,
        "contacted",
        84,
        "tomas.alvarez@harbourbank.example",
    ),
    # Proposed, no email yet: Findymail finds maya.okafor@lumenpay.example.
    Person("Maya Okafor", "Staff Engineer, Payments", "Lumen Pay", "Toronto", 9, "new", 92),
    # Proposed, at a company with no domain to find: the Writer writes on LinkedIn.
    Person("Owen Grant", "Senior Backend Engineer", "Stealth Startup", "Toronto", 8, "new", 88),
    # Proposed, with an address that fails verification: the Writer writes on LinkedIn.
    Person(
        "Nina Volkova",
        "Senior Backend Engineer",
        "Fernpay",
        "Ottawa",
        7,
        "new",
        86,
        "nina.volkova@invalid.fernpay.example",
    ),
    # Proposed, with an address MillionVerifier can't check right now and no LinkedIn profile:
    # the Writer can't draft until the recruiter asks it to try again.
    Person(
        "Ravi Shah",
        "Senior Backend Engineer",
        "Quarry Pay",
        "Toronto",
        8,
        "new",
        85,
        "ravi.shah@unverifiable.quarrypay.example",
        linkedin=False,
    ),
    # Proposed, at a domain that accepts any address: the Writer drafts to a risky address.
    Person(
        "Elena Petrova",
        "Senior Software Engineer, Payments",
        "Tallypay",
        "Toronto",
        6,
        "new",
        83,
        "elena.petrova@catchall.tallypay.example",
    ),
    # Approved with an intro waiting, but written to from another search last month, so it
    # can't be sent from this one.
    Person(
        "Ines Moreau",
        "Senior Backend Engineer",
        "Coastline",
        "Toronto",
        7,
        "approved",
        82,
        "ines.moreau@coastline.example",
    ),
]


async def _seed_outreach(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        approval="every_message",
        daily_limit=40,
        # The same start and end mean no quiet hours, so sends never wait on the clock.
        quiet_hours=QuietHours(**{"from": "00:00", "to": "00:00", "tz": "America/Toronto"}),
        footer=Footer(name=f"{account.name}, Brooks Talent", address="80 Spadina Ave, Toronto ON"),
    )
    user = await _user(session, account, rules=rules)
    session.add(_gmail(user, account.email))
    search = Search(
        user_id=user.id,
        title="Senior Backend Engineer, Payments",
        brief=_payments_brief(),
        status="live",
        next_source_at=_now() + timedelta(hours=8),
        created_at=_now() - timedelta(days=5),
    )
    session.add(search)
    await session.flush()
    people: dict[str, Candidate] = {}
    for i, p in enumerate(OUTREACH_PEOPLE):
        c = Candidate(
            search_id=search.id,
            name=p.name,
            email=p.email,
            linkedin=_linkedin(p.name) if p.linkedin else None,
            profile=_profile(p),
            origin=_origin("pdl", 4 - i * 0.1),
            verdicts=_verdicts(p),
            stage=p.stage,
            created_at=_now() - timedelta(days=4, minutes=-i),
        )
        session.add(c)
        people[p.name] = c
    await session.flush()
    daniel, leah, tomas = people["Daniel Reyes"], people["Leah Park"], people["Tomás Alvarez"]
    ines = people["Ines Moreau"]
    session.add_all(
        [_verified(user, daniel), _verified(user, tomas, days_ago=3), _verified(user, ines)]
    )

    # An earlier search, closed, in which Ines was written to three weeks ago.
    earlier = Search(
        user_id=user.id,
        title="Backend Engineer, Ledger",
        brief=_brief("Backend Engineer", "Northwind", "Toronto", ["Ledger systems", "Python"]),
        status="closed",
        created_at=_now() - timedelta(days=40),
    )
    session.add(earlier)
    await session.flush()
    ines_before = Candidate(
        search_id=earlier.id,
        name=ines.name,
        email=ines.email,
        linkedin=ines.linkedin,
        profile=ines.profile,
        origin=_origin("pdl", 35),
        verdicts=[],
        stage="contacted",
        created_at=_now() - timedelta(days=35),
    )
    session.add(ines_before)
    await session.flush()
    earlier_sent = _now() - timedelta(days=21)

    intro = "Senior Backend Engineer, Payments at Northwind"
    sent_at = _now() - timedelta(days=2)
    daniel_intro = Message(
        user_id=user.id,
        search_id=search.id,
        candidate_id=daniel.id,
        channel="email",
        speaker="writer",
        subject=intro,
        body="Hi Daniel,\n\nI'm hiring a senior backend engineer for Northwind's payments team. "
        "Your work on Brightledger's ledger services stood out to me.\n\nWould you be open to a "
        "short call next week?\n\nCasey",
        status="draft",
        due_at=_now() - timedelta(hours=1),
        created_at=_now() - timedelta(hours=1),
    )
    leah_note = Message(
        user_id=user.id,
        search_id=search.id,
        candidate_id=leah.id,
        channel="linkedin",
        speaker="writer",
        body="Hi Leah, I'm hiring a senior backend engineer for Northwind's payments team and your "
        "payments work at Northbeam stood out. Open to a short chat?",
        status="draft",
        due_at=_now() - timedelta(minutes=50),
        created_at=_now() - timedelta(minutes=50),
    )
    tomas_intro = Message(
        user_id=user.id,
        search_id=search.id,
        candidate_id=tomas.id,
        channel="email",
        speaker="writer",
        subject=intro,
        body="Hi Tomás,\n\nI'm hiring a senior backend engineer for Northwind's payments team. "
        "Would you be open to a short call?\n\nCasey",
        status="sent",
        thread_id=f"demo-thread-{tomas.id}",
        external_id=f"demo-{uuid.uuid4()}",
        due_at=sent_at,
        sent_at=sent_at,
        created_at=sent_at,
    )
    tomas_follow_up = Message(
        user_id=user.id,
        search_id=search.id,
        candidate_id=tomas.id,
        channel="email",
        speaker="writer",
        subject=f"Re: {intro}",
        body="Hi Tomás,\n\nI wanted to follow up on my note about the payments role at "
        "Northwind. Would a short call next week work?\n\nCasey",
        status="approved",
        due_at=sent_at + timedelta(days=4),
        created_at=_now() - timedelta(hours=2),
    )
    ines_intro = Message(
        user_id=user.id,
        search_id=search.id,
        candidate_id=ines.id,
        channel="email",
        speaker="writer",
        subject=intro,
        body="Hi Ines,\n\nI'm hiring a senior backend engineer for Northwind's payments team. "
        "Your ledger work at Coastline stood out to me.\n\nWould you be open to a short call "
        "next week?\n\nCasey",
        status="draft",
        due_at=_now() - timedelta(minutes=40),
        created_at=_now() - timedelta(minutes=40),
    )
    ines_earlier = Message(
        user_id=user.id,
        search_id=earlier.id,
        candidate_id=ines_before.id,
        channel="email",
        speaker="writer",
        subject="Backend Engineer, Ledger at Northwind",
        body="Hi Ines,\n\nI'm hiring a backend engineer for Northwind's ledger team. Would you "
        "be open to a short call?\n\nCasey",
        status="sent",
        thread_id=f"demo-thread-{ines_before.id}",
        external_id=f"demo-{uuid.uuid4()}",
        due_at=earlier_sent,
        sent_at=earlier_sent,
        created_at=earlier_sent,
    )
    session.add_all([daniel_intro, leah_note, tomas_intro, tomas_follow_up, ines_intro])
    session.add(ines_earlier)
    await session.flush()
    session.add_all(
        [
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="user",
                body=PAYMENTS_JD,
                created_at=_now() - timedelta(days=5),
            ),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="planner",
                body="Here's the plan. Change anything before I start.",
                cards=[{"type": "plan", "ref": f"search:{search.id}"}],
                created_at=_now() - timedelta(days=5) + timedelta(minutes=1),
            ),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="sourcer",
                body="I scored 9 people. These five clear your bar.",
                cards=[{"type": "people", "ref": f"search:{search.id}:proposed"}],
                created_at=_now() - timedelta(days=4),
            ),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="writer",
                body="Here's the follow-up to Tomás. It goes out in two days unless you change it.",
                cards=[{"type": "draft", "ref": f"message:{tomas_follow_up.id}"}],
                created_at=_now() - timedelta(hours=2),
            ),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="writer",
                body="Here's an intro for Daniel. Daniel's work email is verified.",
                cards=[{"type": "draft", "ref": f"message:{daniel_intro.id}"}],
                created_at=_now() - timedelta(hours=1),
            ),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="writer",
                body="I couldn't find a work email for Leah, so I wrote a LinkedIn note instead.",
                cards=[{"type": "draft", "ref": f"message:{leah_note.id}"}],
                created_at=_now() - timedelta(minutes=50),
            ),
            Message(
                user_id=user.id,
                search_id=search.id,
                channel="chat",
                speaker="writer",
                body="Here's an intro for Ines. You wrote to her from your ledger search last "
                "month, so it can't go yet.",
                cards=[{"type": "draft", "ref": f"message:{ines_intro.id}"}],
                created_at=_now() - timedelta(minutes=40),
            ),
            _log(user, "search.created", subject("search", search.id), ago=timedelta(days=5)),
            _log(user, "search.started", subject("search", search.id), ago=timedelta(days=5)),
            _log(
                user,
                "message.sent",
                subject("message", tomas_intro.id),
                {"candidate_id": str(tomas.id), "channel": "email", "step": 0},
                actor="worker",
                ago=timedelta(days=2),
            ),
            # The worker asked the Writer for each message above, as a real run records, so
            # discarding one of them doesn't have the next tick draft it again.
            *(
                _log(
                    user,
                    "draft.requested",
                    subject("candidate", c.id),
                    {"step": step, "search_id": str(search.id)},
                    actor="worker",
                    ago=ago,
                )
                for c, step, ago in (
                    (tomas, 0, timedelta(days=2, minutes=5)),
                    (tomas, 1, timedelta(hours=2, minutes=1)),
                    (daniel, 0, timedelta(hours=1, minutes=1)),
                    (leah, 0, timedelta(minutes=51)),
                    (ines, 0, timedelta(minutes=41)),
                )
            ),
        ]
    )


REPLY_PEOPLE = [
    # Asked whether the team is remote; the Writer drafted an answer to send.
    Person(
        "Daniel Reyes",
        "Senior Backend Engineer",
        "Brightledger",
        "Toronto",
        7,
        "replied",
        87,
        "daniel.reyes@brightledger.example",
    ),
    # Asked about pay, which the hand-off rules leave to the recruiter.
    Person(
        "Maya Okafor",
        "Staff Engineer, Payments",
        "Lumen Pay",
        "Toronto",
        9,
        "handed_off",
        92,
        "maya.okafor@lumenpay.example",
    ),
    # Interested, and answered yesterday.
    Person(
        "Elena Petrova",
        "Senior Software Engineer, Payments",
        "Tallypay",
        "Toronto",
        6,
        "interested",
        83,
        "elena.petrova@tallypay.example",
    ),
    # Asked to be taken off the list.
    Person(
        "Owen Grant",
        "Senior Backend Engineer",
        "Harbour Bank",
        "Toronto",
        8,
        "declined",
        88,
        "owen.grant@harbourbank.example",
    ),
    # Written to two days ago, a follow-up approved for later: a reply stops it.
    Person(
        "Tomás Alvarez",
        "Senior Software Engineer",
        "Harbour Bank",
        "Toronto",
        6,
        "contacted",
        84,
        "tomas.alvarez@harbourbank.example",
    ),
    # Written to five days ago with both steps gone: a spec can have the address bounce.
    Person(
        "Leah Park",
        "Staff Engineer, Payments",
        "Northbeam",
        "Waterloo",
        9,
        "contacted",
        84,
        "leah.park@northbeam.example",
    ),
]


async def _seed_replies(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        approval="every_message",
        daily_limit=40,
        quiet_hours=QuietHours(**{"from": "00:00", "to": "00:00", "tz": "America/Toronto"}),
        footer=Footer(name=f"{account.name}, Ellis Search", address="22 Front St W, Toronto ON"),
    )
    user = await _user(session, account, rules=rules)
    session.add(_gmail(user, account.email))
    search = Search(
        user_id=user.id,
        title="Senior Backend Engineer, Payments",
        brief=_payments_brief(),
        status="live",
        next_source_at=_now() + timedelta(hours=8),
        created_at=_now() - timedelta(days=8),
    )
    session.add(search)
    await session.flush()
    people: dict[str, Candidate] = {}
    for i, p in enumerate(REPLY_PEOPLE):
        c = Candidate(
            search_id=search.id,
            name=p.name,
            email=p.email,
            linkedin=_linkedin(p.name),
            profile=_profile(p),
            origin=_origin("pdl", 7 - i * 0.1),
            verdicts=_verdicts(p),
            stage=p.stage,
            created_at=_now() - timedelta(days=7, minutes=-i),
        )
        session.add(c)
        people[p.name] = c
    await session.flush()
    session.add_all([_verified(user, c, days_ago=6) for c in people.values()])
    first = account.name.split()[0]
    intro = "Senior Backend Engineer, Payments at Northwind"

    def mail(
        c: Candidate,
        speaker: str,
        body: str,
        *,
        days_ago: float,
        status: str | None = "sent",
        subject_line: str | None = intro,
        intent: str | None = None,
    ) -> Message:
        at = _now() - timedelta(days=days_ago)
        sent = speaker == "candidate" or status == "sent"
        return Message(
            user_id=user.id,
            search_id=search.id,
            candidate_id=c.id,
            channel="email",
            speaker=speaker,
            subject=subject_line,
            body=body,
            status=None if speaker == "candidate" else status,
            intent=intent,
            thread_id=f"demo-thread-{c.id}" if sent else None,
            external_id=f"demo-{uuid.uuid4()}" if sent else None,
            due_at=at if speaker != "candidate" else None,
            sent_at=at if sent else None,
            created_at=at,
        )

    daniel, maya, elena = people["Daniel Reyes"], people["Maya Okafor"], people["Elena Petrova"]
    owen, tomas, leah = people["Owen Grant"], people["Tomás Alvarez"], people["Leah Park"]

    def hello(c: Candidate) -> str:
        return (
            f"Hi {c.name.split()[0]},\n\nI'm hiring a senior backend engineer for Northwind's "
            f"payments team. Would you be open to a short call next week?\n\n{first}"
        )

    intros = {
        c.name: mail(c, "writer", hello(c), days_ago=d)
        for c, d in ((daniel, 3), (maya, 2), (elena, 4), (owen, 3.5), (tomas, 2), (leah, 5))
    }
    leah_follow_up = mail(
        leah,
        "writer",
        f"Hi Leah,\n\nI wanted to follow up on my note about the payments role. Would a short "
        f"call next week work?\n\n{first}",
        days_ago=1,
        subject_line=f"Re: {intro}",
    )
    tomas_follow_up = mail(
        tomas,
        "writer",
        f"Hi Tomás,\n\nI wanted to follow up on my note about the payments role at Northwind. "
        f"Would a short call next week work?\n\n{first}",
        days_ago=0.1,
        status="approved",
        subject_line=f"Re: {intro}",
    )
    tomas_follow_up.due_at = _now() + timedelta(days=2)
    daniel_reply = mail(
        daniel,
        "candidate",
        "Thanks for reaching out. This sounds interesting. Is the team fully remote, or is there "
        "an office in Toronto?",
        days_ago=0.04,
        subject_line=f"Re: {intro}",
        intent="question",
    )
    maya_reply = mail(
        maya,
        "candidate",
        "Happy to chat. What's the salary range for the role?",
        days_ago=0.08,
        subject_line=f"Re: {intro}",
        intent="question",
    )
    elena_reply = mail(
        elena,
        "candidate",
        "Sounds good, I'm interested. I'm free most afternoons.",
        days_ago=1.2,
        subject_line=f"Re: {intro}",
        intent="interested",
    )
    owen_reply = mail(
        owen,
        "candidate",
        "Please take me off your list.",
        days_ago=2,
        subject_line=f"Re: {intro}",
        intent="opt_out",
    )
    daniel_answer = mail(
        daniel,
        "writer",
        f"Thanks for the question, Daniel. The role is based in Toronto with two days a week in "
        f"the office. Would a short call this week help?\n\n{first}",
        days_ago=0.03,
        status="draft",
        subject_line=f"Re: {intro}",
    )
    elena_answer = mail(
        elena,
        "writer",
        f"Thanks Elena, glad to hear it. Would Tuesday or Wednesday afternoon work for a 20 "
        f"minute call?\n\n{first}",
        days_ago=1.1,
        subject_line=f"Re: {intro}",
    )
    # Between Leah's two emails, a LinkedIn note the recruiter sent by hand and marked sent, so
    # her conversation switches channel and back.
    leah_note_at = _now() - timedelta(days=3)
    leah_note = Message(
        user_id=user.id,
        search_id=search.id,
        candidate_id=leah.id,
        channel="linkedin",
        speaker="writer",
        body=f"Hi Leah, I sent you an email about a payments role at Northwind. Happy to share "
        f"more here if LinkedIn is easier.\n\n{first}",
        status="sent",
        due_at=leah_note_at,
        sent_at=leah_note_at,
        created_at=leah_note_at,
    )
    rows = [
        *intros.values(),
        leah_follow_up,
        leah_note,
        tomas_follow_up,
        daniel_reply,
        maya_reply,
        elena_reply,
        owen_reply,
        daniel_answer,
        elena_answer,
    ]
    session.add_all(rows)
    await session.flush()
    for reply in (daniel_reply, maya_reply, elena_reply, owen_reply):
        reply.cards = [{"type": "reply", "ref": f"message:{reply.id}"}]

    def chat(speaker: str, body: str, *, ago: timedelta, cards: list[Any] | None = None) -> Message:
        return Message(
            user_id=user.id,
            search_id=search.id,
            channel="chat",
            speaker=speaker,
            body=body,
            cards=cards or [],
            created_at=_now() - ago,
        )

    def card(reply: Message) -> list[Any]:
        return [{"type": "reply", "ref": f"message:{reply.id}"}]

    session.add_all(
        [
            chat("user", PAYMENTS_JD, ago=timedelta(days=8)),
            chat(
                "planner",
                "Here's the plan. Change anything before I start.",
                ago=timedelta(days=8) - timedelta(minutes=1),
                cards=[{"type": "plan", "ref": f"search:{search.id}"}],
            ),
            chat(
                "writer",
                "Owen asked not to be contacted again, so I added them to your never-contact "
                "list and stopped everything to them.",
                ago=timedelta(days=2) - timedelta(minutes=1),
                cards=card(owen_reply),
            ),
            chat(
                "writer",
                "Elena is interested. Here's an answer proposing a call.",
                ago=timedelta(days=1.2) - timedelta(minutes=1),
                cards=card(elena_reply),
            ),
            chat(
                "writer",
                "Maya asks about pay, so this one is yours. I haven't drafted an answer.",
                ago=timedelta(days=0.08) - timedelta(minutes=1),
                cards=card(maya_reply),
            ),
            chat(
                "writer",
                "Daniel asked a question. Here's an answer to check before it goes.",
                ago=timedelta(days=0.03),
                cards=card(daniel_reply),
            ),
            Block(user_id=user.id, value=owen.email or "", reason="opt_out"),
            Block(user_id=user.id, value=owen.linkedin or "", reason="opt_out"),
            _log(user, "search.created", subject("search", search.id), ago=timedelta(days=8)),
            _log(user, "search.started", subject("search", search.id), ago=timedelta(days=8)),
            *_routed(
                user,
                search,
                daniel,
                daniel_reply,
                intent="question",
                summary="Asks whether the team is remote or has a Toronto office.",
                answer=daniel_answer,
            ),
            *_routed(
                user,
                search,
                maya,
                maya_reply,
                intent="question",
                summary="Asks about the salary range.",
                handoff="asks about pay",
            ),
            *_routed(
                user,
                search,
                elena,
                elena_reply,
                intent="interested",
                summary="Says they're interested and free most afternoons.",
                answer=elena_answer,
            ),
            *_routed(
                user,
                search,
                owen,
                owen_reply,
                intent="opt_out",
                summary="Asks not to be contacted again.",
            ),
            # Each sent message's step, and the Writer's requests, as a real run records them.
            *(
                _log(
                    user,
                    "draft.requested",
                    subject("candidate", c.id),
                    {"step": step, "search_id": str(search.id)},
                    actor="worker",
                    ago=timedelta(days=d),
                )
                for c, step, d in (
                    (daniel, 0, 3.01),
                    (maya, 0, 2.01),
                    (elena, 0, 4.01),
                    (owen, 0, 3.51),
                    (tomas, 0, 2.01),
                    (tomas, 1, 0.11),
                    (leah, 0, 5.01),
                    (leah, 1, 1.01),
                )
            ),
        ]
    )


SEEDERS = {
    "new": _seed_new,
    "drafting": _seed_drafting,
    "started": _seed_started,
    "active": _seed_active,
    "outreach": _seed_outreach,
    "replies": _seed_replies,
    "wrapped": _seed_wrapped,
}


def account_for(key: Stage) -> Account:
    return next(a for a in ACCOUNTS if a.key == key)


async def seed_stage(
    session: AsyncSession, key: Stage, *, email: str, name: str, brief: bool = True
) -> User:
    """Create one account at stage `key` for `email`, replacing any earlier one. Flushed, not
    committed. With `brief=False` it gets no seeded morning summary, so the brief job writes
    today's."""
    template = account_for(key)
    account = Account(key, email, name or template.name, template.stage, template.lands)
    await _clear(session, [email])
    return await _seed_one(session, account, brief=brief)


async def _seed_one(session: AsyncSession, account: Account, *, brief: bool = True) -> User:
    await SEEDERS[account.key](session, account)
    await session.flush()
    user = await session.scalar(select(User).where(User.auth_id == dev_sub(account.email)))
    assert user is not None
    if brief:
        await _brief_today(session, user)
    return user


async def _brief_today(session: AsyncSession, user: User) -> None:
    """This morning's summary, when the account has a search still open."""
    from app import morning
    from app.cards import needs as needs_card
    from app.cards import stats as stats_card

    has_open = await session.scalar(
        select(Search.id).where(Search.user_id == user.id, Search.status != "closed").limit(1)
    )
    if has_open is None:
        return
    facts = await morning.gather(session, user)
    day = facts.day.isoformat()
    message = Message(
        user_id=user.id,
        channel="chat",
        speaker="planner",
        body=morning.plain_summary(facts),
        cards=[
            {"type": needs_card.TYPE, "ref": needs_card.ref_of(user)},
            {"type": stats_card.TYPE, "ref": stats_card.ref_of_user(user)},
        ],
    )
    session.add(message)
    await session.flush()
    session.add_all(
        [
            Log(
                user_id=user.id,
                actor="worker",
                verb=morning.REQUESTED,
                subject=subject("user", user.id),
                data={"date": day, "seeded": True},
            ),
            Log(
                user_id=user.id,
                actor="planner",
                verb=morning.POSTED,
                subject=subject("message", message.id),
                data={"date": day, "status": "seeded"},
            ),
        ]
    )
    await session.flush()


async def seed() -> list[Account]:
    """Recreate every demo account. Returns them in stage order."""
    if get_settings().environment == "production":
        raise SystemExit("Refusing to create demo accounts in production.")
    async with get_sessionmaker()() as session:
        await _clear(session, [a.email for a in ACCOUNTS])
        for account in ACCOUNTS:
            await _seed_one(session, account)
        await session.commit()
        # Read back, so the summary reflects what's actually stored.
        found = set(
            await session.scalars(
                select(User.email).where(User.auth_id.in_([dev_sub(a.email) for a in ACCOUNTS]))
            )
        )
    return [a for a in ACCOUNTS if a.email in found]


async def _main() -> None:
    try:
        accounts = await seed()
    finally:
        await dispose_engine()
    print("Demo accounts (sign in as them with AUTH_DEV_ISSUER=true and VITE_AUTH_PROVIDER=dev)\n")
    width = max(len(a.email) for a in accounts)
    for a in accounts:
        print(f"  {a.email.ljust(width)}  {a.stage}")


if __name__ == "__main__":
    asyncio.run(_main())
