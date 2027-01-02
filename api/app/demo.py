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
- `started`  first search just started: running, nothing sourced yet, nothing waiting
- `active`   a few weeks in: Gmail connected, searches running, paused and closed,
             candidates at every stage with fits and reasons (two proposed, one below the
             line, one added this morning and not scored yet), an intro waiting for approval,
             a reply with its answer drafted, a hand-off, and a never-contact list
- `outreach` writing to people: Gmail connected, no quiet hours, Review everything, a running
             search with an intro email and a LinkedIn note waiting for approval, a follow-up
             approved for later, and five proposed people to approve whom the Writer then
             drafts for (one whose address Findymail finds, one at a company with no domain to
             find, one whose address fails verification, one whose address can't be checked
             and who has no LinkedIn, one at a domain that accepts any address)
- `replies`  replies coming in: a question with an answer drafted, a pay question handed over,
             an opt-out, an interested person already answered, and two people waiting on the
             intro for an end-to-end spec to have reply or bounce through the fake inbox
- `wrapped`  between roles: one search closed with a hire in progress, one paused, nothing
             waiting

`seed_stage` builds one stage for any address, which `POST /api/dev/accounts` uses to give each
Playwright spec its own account, so specs running in parallel never share rows.

Every account with an open search also gets this morning's brief in its Today conversation
(`_brief_today`), written from the facts without a model, and marked as today's so the worker
doesn't write another.

Rows are created at their stage directly rather than walked through the workflows: this is seed
data describing a history. What Needs you shows comes from the open decisions seeded with it.
An account seeded with an open search is marked (`app.reconcile.SEEDED`), so the worker's
reconcile doesn't start workflows for that history.
"""

import asyncio
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import product
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import addresses, morning, outreach, reconcile, scoring, signals
from app.auth import dev_sub
from app.cards import needs as needs_card
from app.cards import stats as stats_card
from app.db import dispose_engine, get_sessionmaker
from app.providers import fake_people, gmail, storage
from app.settings import get_settings
from app.shapes import (
    Brief,
    By,
    CardRef,
    CareerItem,
    Channel,
    Criteria,
    DecisionKind,
    Exclude,
    Footer,
    Intent,
    NextStep,
    Origin,
    OriginKind,
    Profile,
    QuietHours,
    Role,
    RubricLine,
    Rules,
    SearchRules,
    Section,
    Source,
    Step,
    Verdict,
)
from app.status import first_name
from app.tables import (
    Activity,
    Actor,
    Candidate,
    ClosedReason,
    Connection,
    Decision,
    Direction,
    DoNotContact,
    EmailStatus,
    Json,
    Message,
    MessageStatus,
    Person,
    Search,
    SearchStatus,
    Turn,
    User,
)
from app.tables import Stage as CandidateStage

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

    @property
    def image(self) -> str:
        """The account's profile photo, bundled with the web app (`web/public/avatars`)."""
        return f"/avatars/{self.key}.jpg"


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
        "First search running, nothing sourced yet",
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
        # Two searches (the running one and an earlier closed one), so the app opens on Today.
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


def _origin(kind: OriginKind, days_ago: float) -> Origin:
    return Origin(kind=kind, fetched_at=_now() - timedelta(days=days_ago))


PAYMENTS_JD = (
    "Senior Backend Engineer, Payments. Northwind is hiring a senior backend engineer to own "
    "our ledger and payouts services. You'll design idempotent payment flows, run Postgres at "
    "scale and mentor two engineers. Toronto or remote in Canada. Go or Java, six or more years."
)


def payments_brief(by: By = "parley") -> Brief:
    at = _now() - timedelta(days=20)
    return Brief(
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
            by="parley",
            at=at,
        ),
        criteria=Section[Criteria](
            value=Criteria(
                must=["Payments or ledger systems", "Go or Java", "6+ years backend"],
                nice=["Postgres at scale", "Mentoring"],
                titles=[
                    "Senior Backend Engineer",
                    "Senior Software Engineer",
                    "Staff Engineer",
                    "Backend Lead",
                ],
                locations=["Toronto", "Remote, Canada"],
            ),
            by="parley",
            at=at,
        ),
        rubric=Section[list[RubricLine]](
            value=[
                RubricLine(line="Payments or ledger experience", weight=35),
                RubricLine(line="Go or Java in production", weight=25),
                RubricLine(line="Seniority and scope", weight=25),
                RubricLine(line="Location fit", weight=15),
            ],
            by="parley",
            at=at,
        ),
        line=Section[int](value=80, by="you", at=at),
        source=Section[Source](value=Source(kind="paste", text=PAYMENTS_JD)),
    )


def _brief(title: str, company: str, location: str, must: list[str]) -> Brief:
    return Brief(
        role=Section[Role](value=Role(title=title, company=company, location=location)),
        criteria=Section[Criteria](value=Criteria(must=must, titles=[title])),
        rubric=Section[list[RubricLine]](
            value=[RubricLine(line=m, weight=100 // len(must)) for m in must]
        ),
    )


@dataclass(frozen=True)
class Sketch:
    """Someone in a demo search."""

    name: str
    title: str
    company: str
    location: str
    years: float
    stage: CandidateStage
    score: int
    email: str | None = None
    # Seeded people have a LinkedIn profile unless this says otherwise.
    linkedin: bool = True


PAYMENTS_PEOPLE = [
    Sketch("Maya Okafor", "Staff Engineer, Payments", "Lumen Pay", "Toronto", 9, "new", 92),
    Sketch("Daniel Reyes", "Senior Backend Engineer", "Brightledger", "Remote", 7, "new", 87),
    Sketch(
        "Priya Natarajan",
        "Backend Lead, Fintech",
        "Coastline",
        "Vancouver",
        8,
        "approved",
        81,
        "priya.natarajan@example.com",
    ),
    Sketch(
        "Tomás Alvarez",
        "Senior Software Engineer",
        "Harbour Bank",
        "Toronto",
        6,
        "contacted",
        84,
        "tomas.alvarez@example.com",
    ),
    Sketch(
        "Hannah Lee",
        "Senior Backend Engineer",
        "Fernpay",
        "Ottawa",
        7,
        "replied",
        88,
        "hannah.lee@example.com",
    ),
    Sketch(
        "Kwame Mensah",
        "Staff Engineer",
        "Trellis Payments",
        "Toronto",
        10,
        "interested",
        90,
        "kwame.mensah@example.com",
    ),
    Sketch(
        "Sofia Rossi",
        "Senior Engineer, Billing",
        "Quill",
        "Montreal",
        6,
        "handed_off",
        83,
        "sofia.rossi@example.com",
    ),
    Sketch("Ethan Brooks", "Backend Engineer", "Pinecrest", "Calgary", 4, "skipped", 58),
    Sketch("Leah Park", "Software Engineer", "Northbeam", "Waterloo", 5, "new", 64),
    Sketch(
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


def _profile(p: Sketch) -> Profile:
    return Profile(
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


INTRO_AND_FOLLOW_UP = [
    Step(day=0, channel="email", label="Intro"),
    Step(day=4, channel="email", label="Follow-up"),
]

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


def _verdicts(p: Sketch) -> list[Verdict]:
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
    return [
        Verdict(line=line, result=result, evidence=evidence[line][result])
        for (line, _), result in zip(PAYMENTS_RUBRIC, results, strict=True)
    ]


def _linkedin(name: str) -> str:
    return "https://www.linkedin.com/in/" + name.lower().replace(" ", "-").replace("á", "a")


OUTREACH_PEOPLE = [
    # Approved, an intro email waiting for approval.
    Sketch(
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
    Sketch("Leah Park", "Staff Engineer, Payments", "Northbeam", "Waterloo", 9, "approved", 84),
    # Contacted two days ago, a follow-up approved for later.
    Sketch(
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
    Sketch("Maya Okafor", "Staff Engineer, Payments", "Lumen Pay", "Toronto", 9, "new", 92),
    # Proposed, at a company with no domain to find: the Writer writes on LinkedIn.
    Sketch("Owen Grant", "Senior Backend Engineer", "Stealth Startup", "Toronto", 8, "new", 88),
    # Proposed, with an address that fails verification: the Writer writes on LinkedIn.
    Sketch(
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
    Sketch(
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
    Sketch(
        "Elena Petrova",
        "Senior Software Engineer, Payments",
        "Tallypay",
        "Toronto",
        6,
        "new",
        83,
        "elena.petrova@catchall.tallypay.example",
    ),
    # Approved with an intro waiting, and written to from an earlier search four months ago, past
    # the 90 days before another search may write to her. Her sheet shows both searches.
    Sketch(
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


REPLY_PEOPLE = [
    # Asked whether the team is remote; the Writer drafted an answer to send.
    Sketch(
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
    Sketch(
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
    Sketch(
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
    Sketch(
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
    Sketch(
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
    Sketch(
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
        image=account.image,
        rules=rules,
        created_at=_now() - timedelta(days=30),
    )
    session.add(user)
    await session.flush()
    return user


class Seed:
    def __init__(self, session: AsyncSession, user: User) -> None:
        self.session = session
        self.user = user

    async def search(
        self,
        title: str,
        brief: Brief,
        status: SearchStatus,
        *,
        days_ago: float,
        rules: SearchRules | None = None,
        closed_reason: ClosedReason | None = None,
    ) -> Search:
        at = _now() - timedelta(days=days_ago)
        search = Search(
            user_id=self.user.id,
            title=title,
            brief=brief,
            status=status,
            rules=rules or SearchRules(),
            closed_reason=closed_reason if status == "closed" else None,
            started_at=at if status != "draft" else None,
            closed_at=_now() - timedelta(days=4) if status == "closed" else None,
            created_at=at,
        )
        self.session.add(search)
        await self.session.flush()
        return search

    async def person(
        self,
        name: str,
        *,
        email: str | None = None,
        linkedin: str | None = None,
        profile: Profile | None = None,
        origin: Origin | None = None,
        email_status: EmailStatus = "unknown",
    ) -> Person:
        found = None
        if linkedin:
            found = await self.session.scalar(
                select(Person).where(Person.user_id == self.user.id, Person.linkedin == linkedin)
            )
        if found is not None:
            return found
        person = Person(
            user_id=self.user.id,
            name=name,
            linkedin=linkedin,
            profile=profile or Profile(),
            origin=origin or _origin("paste", 1),
        )
        self.session.add(person)
        await self.session.flush()
        if email:
            await self.add_email(person, email, email_status)
        return person

    async def add_email(self, person: Person, email: str, status: EmailStatus = "unknown") -> None:
        row = await addresses.add(self.session, person, email, source=person.origin.kind)
        assert row is not None
        row.status = status
        row.checked_at = _now() - timedelta(days=1) if status != "unknown" else None

    async def candidate(
        self,
        search: Search,
        person: Person,
        *,
        stage: CandidateStage,
        verdicts: list[Verdict] | None = None,
        days_ago: float = 1,
    ) -> Candidate:
        found = verdicts or []
        c = Candidate(
            user_id=self.user.id,
            search_id=search.id,
            person_id=person.id,
            verdicts=found,
            fit=scoring.fit(found, search.brief.rubric.value),
            stage=stage,
            created_at=_now() - timedelta(days=days_ago),
        )
        self.session.add(c)
        await self.session.flush()
        if stage != "new" and person.delete_after is not None:
            person.delete_after = None
        return c

    async def sketch(
        self,
        search: Search,
        p: Sketch,
        *,
        kind: OriginKind,
        days_ago: float,
        stage: CandidateStage | None = None,
        email_status: EmailStatus = "verified",
    ) -> tuple[Candidate, Person]:
        person = await self.person(
            p.name,
            email=p.email,
            linkedin=_linkedin(p.name) if p.linkedin else None,
            profile=_profile(p),
            origin=_origin(kind, days_ago),
            email_status=email_status,
        )
        c = await self.candidate(
            search, person, stage=stage or p.stage, verdicts=_verdicts(p), days_ago=days_ago
        )
        return c, person

    def turn(
        self,
        search: Search | None,
        speaker: By,
        body: str,
        *,
        ago: timedelta,
        cards: list[CardRef] | None = None,
    ) -> Turn:
        row = Turn(
            user_id=self.user.id,
            search_id=search.id if search else None,
            speaker=speaker,
            body=body,
            cards=cards or [],
            created_at=_now() - ago,
        )
        self.session.add(row)
        return row

    async def message(
        self,
        c: Candidate,
        body: str,
        *,
        days_ago: float,
        direction: Direction = "out",
        status: MessageStatus = "sent",
        key: str | None = None,
        channel: Channel = "email",
        subject_line: str | None = None,
        intent: Intent | None = None,
        due_at: datetime | None = None,
    ) -> Message:
        at = _now() - timedelta(days=days_ago)
        inbound = direction == "in"
        sent = inbound or status == "sent"
        row = Message(
            user_id=self.user.id,
            candidate_id=c.id,
            channel=channel,
            direction=direction,
            key=key,
            author=None if inbound else "parley",
            status="received" if inbound else status,
            intent=intent if inbound else None,
            subject=subject_line if channel == "email" else None,
            body=body,
            thread_id=f"demo-thread-{c.id}" if sent and channel == "email" else None,
            external_id=f"demo-{uuid.uuid4()}" if sent and channel == "email" else None,
            due_at=due_at if due_at is not None else (None if inbound else at),
            sent_at=at if sent else None,
            created_at=at,
        )
        self.session.add(row)
        await self.session.flush()
        if sent and not inbound:
            # As sending does: the address it went to, and the person's last contact is the
            # newest thing sent to them.
            person = await self.session.get(Person, c.person_id)
            if person is not None and channel == "email":
                first = addresses.first_choice(person.emails, _now())
                row.address = first.email if first else None
            if person is not None and (
                person.last_contacted_at is None or person.last_contacted_at < at
            ):
                person.last_contacted_at = at
        return row

    async def ask(
        self,
        kind: DecisionKind,
        *,
        search: Search,
        candidate: Candidate,
        message: Message | None = None,
        payload: Json | None = None,
        key: str | None = None,
        ago: timedelta = timedelta(hours=1),
    ) -> Decision:
        workflow = (
            signals.search_workflow(search.id)
            if kind == "person"
            else signals.candidate_workflow(candidate.id)
        )
        row = Decision(
            user_id=self.user.id,
            search_id=search.id,
            candidate_id=candidate.id,
            message_id=message.id if message else None,
            kind=kind,
            payload=payload or {},
            workflow_id=workflow,
            key=key or f"{kind}:{candidate.id}",
            created_at=_now() - ago,
        )
        self.session.add(row)
        await self.session.flush()
        if kind != "person":
            candidate.next_step = NextStep(
                kind="wait_you",
                label="Waiting for you",
                decision_id=str(row.id),
                message_id=str(message.id) if message else None,
            )
        return row

    async def propose_all(self, search: Search, people: list[Candidate]) -> int:
        """A person decision for every new candidate at or above the line."""
        line = search.brief.line.value
        asked = 0
        for c in people:
            if scoring.proposed(c.stage, c.fit, line):
                await self.ask("person", search=search, candidate=c, ago=timedelta(hours=3))
                asked += 1
        return asked

    def activity(
        self,
        verb: str,
        *,
        actor: Actor = "you",
        search: Search | None = None,
        candidate: Candidate | None = None,
        data: Json | None = None,
        ago: timedelta = timedelta(),
    ) -> None:
        self.session.add(
            Activity(
                user_id=self.user.id,
                actor=actor,
                verb=verb,
                search_id=search.id if search else None,
                candidate_id=candidate.id if candidate else None,
                data=data or {},
                created_at=_now() - ago,
            )
        )

    def do_not_contact(self, person: Person, reason: DoNotContact, *, days_ago: float = 2) -> None:
        person.do_not_contact = reason
        person.do_not_contact_at = _now() - timedelta(days=days_ago)
        person.delete_after = None

    def plan_turns(self, search: Search, *, ago: timedelta, jd: str = PAYMENTS_JD) -> None:
        self.turn(search, "you", jd, ago=ago)
        self.turn(
            search,
            "parley",
            "Here's the plan. Change anything before I start.",
            ago=ago - timedelta(minutes=1),
            cards=[CardRef(type="plan", ref=f"search:{search.id}")],
        )


INTRO = "Senior backend role on payments at Northwind"


async def _seed_new(session: AsyncSession, account: Account) -> None:
    await _user(session, account, rules=Rules(footer=Footer(name=account.name)))


async def _seed_drafting(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        footer=Footer(
            name=f"{account.name}, Talent at Northwind", address="200 King St W, Toronto ON"
        )
    )
    user = await _user(session, account, rules=rules)
    seed = Seed(session, user)
    search = await seed.search(
        "Senior Backend Engineer, Payments", payments_brief(), "draft", days_ago=0.01
    )
    seed.plan_turns(search, ago=timedelta(minutes=12))
    seed.activity("search.created", search=search, ago=timedelta(minutes=12))


async def _seed_started(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        footer=Footer(name=f"{account.name}, Morgan Search", address="1 Yonge St, Toronto ON")
    )
    user = await _user(session, account, rules=rules)
    seed = Seed(session, user)
    search = await seed.search(
        "Senior Backend Engineer, Payments", payments_brief(), "running", days_ago=0.03
    )
    seed.plan_turns(search, ago=timedelta(minutes=40))
    seed.turn(search, "you", "Looks good, start it.", ago=timedelta(minutes=30))
    seed.turn(
        search,
        "parley",
        "Started. I'll look for people overnight and show you who clears your fit line in the "
        "morning.",
        ago=timedelta(minutes=29),
    )
    seed.activity("search.created", search=search, ago=timedelta(minutes=40))
    seed.activity("search.started", search=search, ago=timedelta(minutes=30))


async def _seed_active(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        autonomy="intros",
        # Sam answers pay questions himself, so only these two hand a conversation over.
        handoff=["asks to speak to a person", "wants to reschedule"],
        daily_limit=30,
        quiet_hours=QuietHours(**{"from": "18:30", "to": "08:30", "tz": "America/Toronto"}),
        exclude=Exclude(companies=["Acme"], domains=["acme.example"]),
        footer=Footer(name=f"{account.name}, Patel Talent", address="100 Queen St W, Toronto ON"),
        brief_at="07:30",
    )
    user = await _user(session, account, rules=rules)
    seed = Seed(session, user)
    session.add(_gmail(user, account.email))
    # With FAKE_PROVIDERS, this account's searches find people in the fake pool.
    fake_people.set_mode(user.id, "on")
    payments = await seed.search(
        "Senior Backend Engineer, Payments",
        payments_brief(),
        "running",
        days_ago=21,
        rules=SearchRules(sequence=INTRO_AND_FOLLOW_UP),
    )
    designer = await seed.search(
        "Staff Product Designer",
        _brief("Staff Product Designer", "Northwind", "Toronto", ["Design systems", "B2B SaaS"]),
        "paused",
        days_ago=14,
    )
    data = await seed.search(
        "Data Engineer",
        _brief("Data Engineer", "Coastline", "Remote, Canada", ["dbt", "Airflow", "Snowflake"]),
        "closed",
        days_ago=40,
        closed_reason="filled",
    )
    people: dict[str, Candidate] = {}
    for i, p in enumerate(PAYMENTS_PEOPLE):
        # Sofia's hand-off waits on Sam, so she's still `replied` until he marks it handled.
        stage: CandidateStage | None = "replied" if p.name == "Sofia Rossi" else None
        c, _ = await seed.sketch(
            payments, p, kind="pdl" if i % 3 else "export", days_ago=20 - i, stage=stage
        )
        people[p.name] = c
    # Added from LinkedIn this morning and not scored yet.
    victor = await seed.person(
        "Victor Lim",
        linkedin=_linkedin("Victor Lim"),
        profile=Profile(title="Senior Backend Engineer", company="Quill"),
        origin=_origin("paste", 0.05),
    )
    await seed.candidate(payments, victor, stage="new", days_ago=0.04)
    for name, title in [
        ("Lena Fischer", "Senior Product Designer"),
        ("Omar Haddad", "Design Lead"),
    ]:
        found = await seed.person(
            name,
            linkedin=_linkedin(name),
            profile=Profile(title=title, location="Toronto"),
            origin=_origin("paste", 12),
        )
        await seed.candidate(designer, found, stage="new", days_ago=12)
    await seed.propose_all(payments, list(people.values()))

    seed.plan_turns(
        data,
        ago=timedelta(days=40, minutes=2),
        jd="Data Engineer at Coastline, remote in Canada. Needs dbt, Airflow and Snowflake.",
    )
    seed.turn(
        designer,
        "you",
        "Can you tighten the rubric so design systems work counts for more?",
        ago=timedelta(days=3, minutes=5),
    )
    seed.turn(
        designer,
        "parley",
        "Parley couldn't finish this reply. Your message is saved, so you can try again.",
        ago=timedelta(days=3, minutes=4),
    )

    priya, tomas, hannah = people["Priya Natarajan"], people["Tomás Alvarez"], people["Hannah Lee"]
    kwame, sofia, grace = people["Kwame Mensah"], people["Sofia Rossi"], people["Grace Kim"]
    # Waiting on Sam: Priya's intro.
    priya_intro = await seed.message(
        priya,
        "Hi Priya, your work leading the backend team at Coastline is close to what Northwind "
        "needs for its ledger and payouts services. Open to a short call?",
        days_ago=0.1,
        status="draft",
        key="step:0",
        subject_line=INTRO,
    )
    await seed.ask("message", search=payments, candidate=priya, message=priya_intro)
    # Tomás: both steps gone.
    await seed.message(
        tomas,
        "Hi Tomás, I'm recruiting for a senior backend engineer on payments at Northwind.",
        days_ago=6,
        key="step:0",
        subject_line=INTRO,
    )
    await seed.message(
        tomas,
        "Hi Tomás, following up on my note about the payments role at Northwind. Would a short "
        "call next week work?",
        days_ago=2,
        key="step:1",
        subject_line=f"Re: {INTRO}",
    )
    tomas.next_step = NextStep(
        kind="wait_reply", label="Waiting for a reply", at=_now() + timedelta(days=5)
    )

    # Hannah asked about pay, which Sam answers himself: an answer drafted for him to send.
    await seed.message(
        hannah,
        "Hi Hannah, I'm recruiting for a senior backend engineer on payments at Northwind.",
        days_ago=8,
        key="step:0",
        subject_line=INTRO,
    )
    hannah_reply = await seed.message(
        hannah,
        "Thanks for reaching out. What's the salary range for this one?",
        days_ago=0.2,
        direction="in",
        intent="question",
        subject_line=f"Re: {INTRO}",
    )
    hannah_answer = await seed.message(
        hannah,
        "Thanks Hannah. The range is set by the hiring manager; I'll ask Sam to share it with you "
        "directly. Would Thursday work for a first conversation?",
        days_ago=0.05,
        status="draft",
        key=outreach.answer_key(hannah_reply.id),
        subject_line=f"Re: {INTRO}",
    )
    await seed.ask(
        "reply",
        search=payments,
        candidate=hannah,
        message=hannah_answer,
        key=f"reply:{hannah_reply.id}",
        payload={
            "reply_id": str(hannah_reply.id),
            "intent": "question",
            "summary": "Asks about the salary range.",
        },
    )
    # Kwame is interested and was answered.
    await seed.message(
        kwame,
        "Hi Kwame, I'm recruiting for a staff-level payments engineer at Northwind.",
        days_ago=10,
        key="step:0",
        subject_line=INTRO,
    )
    kwame_reply = await seed.message(
        kwame,
        "This sounds interesting. Happy to talk next week.",
        days_ago=7,
        direction="in",
        intent="interested",
        subject_line=f"Re: {INTRO}",
    )
    await seed.message(
        kwame,
        "Thanks Kwame, glad to hear it. Would Tuesday or Wednesday afternoon work for a 20 "
        "minute call?\n\nSam",
        days_ago=6.8,
        key=outreach.answer_key(kwame_reply.id),
        subject_line=f"Re: {INTRO}",
    )
    # Sofia asked to speak to someone: handed to Sam.
    await seed.message(
        sofia,
        "Hi Sofia, I'm recruiting for a senior engineer on payments at Northwind.",
        days_ago=9,
        key="step:0",
        subject_line=INTRO,
    )
    sofia_reply = await seed.message(
        sofia,
        "Could I speak with someone on the team directly about the role?",
        days_ago=2,
        direction="in",
        intent="question",
        subject_line=f"Re: {INTRO}",
    )
    await seed.ask(
        "handoff",
        search=payments,
        candidate=sofia,
        key=f"handoff:{sofia_reply.id}",
        payload={"why": "Sofia asks to speak to a person"},
        ago=timedelta(days=2),
    )
    # Grace said not now.
    await seed.message(
        grace,
        "Hi Grace, I'm recruiting for a senior backend engineer on payments at Northwind.",
        days_ago=12,
        key="step:0",
        subject_line=INTRO,
    )
    await seed.message(
        grace,
        "Thanks, but I'm not looking right now.",
        days_ago=11,
        direction="in",
        intent="not_now",
        subject_line=f"Re: {INTRO}",
    )

    seed.plan_turns(payments, ago=timedelta(days=21))
    seed.turn(
        payments,
        "parley",
        "I scored 38 people overnight. These two clear your fit line.",
        ago=timedelta(hours=3),
        cards=[CardRef(type="people", ref=f"search:{payments.id}:proposed")],
    )
    seed.turn(
        payments,
        "parley",
        "Hannah asked about the salary range. Here's an answer to check before it goes.",
        ago=timedelta(days=0.05),
        cards=[CardRef(type="reply", ref=f"message:{hannah_reply.id}")],
    )

    ethan = await session.scalar(
        select(Person).where(Person.user_id == user.id, Person.name == "Ethan Brooks")
    )
    assert ethan is not None
    await seed.add_email(ethan, "ethan.brooks@example.com")
    seed.do_not_contact(ethan, "opted_out")
    bounced = await seed.person(
        "Bounced Address", email="bounced.address@example.com", origin=_origin("paste", 9)
    )
    seed.do_not_contact(bounced, "bounced", days_ago=9)

    seed.activity("search.created", search=payments, ago=timedelta(days=21))
    seed.activity("search.started", search=payments, ago=timedelta(days=21))
    seed.activity("search.paused", search=designer, ago=timedelta(days=3))
    seed.activity("search.closed", search=data, data={"reason": "filled"}, ago=timedelta(days=5))
    seed.activity(
        "candidate.declined",
        actor="parley",
        search=payments,
        candidate=grace,
        data={"from": "replied", "why": "Not looking right now"},
        ago=timedelta(days=11),
    )
    seed.activity(
        "message.sent",
        actor="parley",
        search=payments,
        candidate=tomas,
        data={"channel": "email", "label": "Follow-up"},
        ago=timedelta(days=2),
    )


async def _seed_outreach(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        autonomy="everything",
        daily_limit=40,
        # The same start and end mean no quiet hours, so sends never wait on the clock.
        quiet_hours=QuietHours(**{"from": "00:00", "to": "00:00", "tz": "America/Toronto"}),
        footer=Footer(name=f"{account.name}, Brooks Talent", address="80 Spadina Ave, Toronto ON"),
    )
    user = await _user(session, account, rules=rules)
    seed = Seed(session, user)
    session.add(_gmail(user, account.email))
    search = await seed.search(
        "Senior Backend Engineer, Payments",
        payments_brief(),
        "running",
        days_ago=5,
        rules=SearchRules(sequence=INTRO_AND_FOLLOW_UP),
    )
    people: dict[str, Candidate] = {}
    for i, p in enumerate(OUTREACH_PEOPLE):
        verified: EmailStatus = (
            "verified" if p.name in ("Daniel Reyes", "Tomás Alvarez", "Ines Moreau") else "unknown"
        )
        c, _ = await seed.sketch(
            search, p, kind="pdl", days_ago=4 - i * 0.01, email_status=verified
        )
        people[p.name] = c
    await seed.propose_all(search, list(people.values()))
    daniel, leah, tomas = people["Daniel Reyes"], people["Leah Park"], people["Tomás Alvarez"]
    ines = people["Ines Moreau"]
    intro = "Senior Backend Engineer, Payments at Northwind"

    # An earlier search, closed, in which Ines was written to four months ago.
    earlier = await seed.search(
        "Backend Engineer, Ledger",
        _brief("Backend Engineer", "Northwind", "Toronto", ["Ledger systems", "Python"]),
        "closed",
        days_ago=150,
        closed_reason="cancelled",
    )
    seed.plan_turns(
        earlier,
        ago=timedelta(days=150),
        jd="Backend Engineer at Northwind in Toronto. Ledger systems and Python.",
    )
    ines_person = await session.get(Person, ines.person_id)
    assert ines_person is not None
    ines_before = await seed.candidate(earlier, ines_person, stage="contacted", days_ago=140)
    await seed.message(
        ines_before,
        "Hi Ines,\n\nI'm hiring a backend engineer for Northwind's ledger team. Would you be "
        "open to a short call?\n\nCasey",
        days_ago=120,
        key="step:0",
        subject_line="Backend Engineer, Ledger at Northwind",
    )
    ines_person.last_contacted_at = _now() - timedelta(days=120)

    daniel_intro = await seed.message(
        daniel,
        "Hi Daniel,\n\nI'm hiring a senior backend engineer for Northwind's payments team. "
        "Your work on Brightledger's ledger services stood out to me.\n\nWould you be open to "
        "a short call next week?\n\nCasey",
        days_ago=0.04,
        status="draft",
        key="step:0",
        subject_line=intro,
    )
    leah_note = await seed.message(
        leah,
        "Hi Leah, I'm hiring a senior backend engineer for Northwind's payments team and your "
        "payments work at Northbeam stood out. Open to a short chat?",
        days_ago=0.035,
        status="draft",
        key="step:0",
        channel="linkedin",
    )
    await seed.message(
        tomas,
        "Hi Tomás,\n\nI'm hiring a senior backend engineer for Northwind's payments team. "
        "Would you be open to a short call?\n\nCasey",
        days_ago=2,
        key="step:0",
        subject_line=intro,
    )
    tomas_follow_up = await seed.message(
        tomas,
        "Hi Tomás,\n\nI wanted to follow up on my note about the payments role at Northwind. "
        "Would a short call next week work?\n\nCasey",
        days_ago=0.08,
        status="approved",
        key="step:1",
        subject_line=f"Re: {intro}",
        due_at=_now() + timedelta(days=2),
    )
    tomas.next_step = NextStep(
        kind="send",
        label="Follow-up to Tomás",
        at=_now() + timedelta(days=2),
        message_id=str(tomas_follow_up.id),
    )

    ines_intro = await seed.message(
        ines,
        "Hi Ines,\n\nI'm hiring a senior backend engineer for Northwind's payments team. Your "
        "ledger work at Coastline stood out to me.\n\nWould you be open to a short call next "
        "week?\n\nCasey",
        days_ago=0.03,
        status="draft",
        key="step:0",
        subject_line=intro,
    )
    for c, m in ((daniel, daniel_intro), (leah, leah_note), (ines, ines_intro)):
        await seed.ask("message", search=search, candidate=c, message=m)

    seed.plan_turns(search, ago=timedelta(days=5))
    seed.turn(
        search,
        "parley",
        "I scored 9 people. These five clear your fit line.",
        ago=timedelta(days=4),
        cards=[CardRef(type="people", ref=f"search:{search.id}:proposed")],
    )
    for body, message, ago in (
        (
            "Here's the follow-up to Tomás. It goes out in two days unless you change it.",
            tomas_follow_up,
            timedelta(hours=2),
        ),
        (
            "Here's an intro for Daniel. Daniel's email address is verified.",
            daniel_intro,
            timedelta(hours=1),
        ),
        (
            "I couldn't find an email address for Leah, so I wrote a LinkedIn note instead.",
            leah_note,
            timedelta(minutes=50),
        ),
        (
            "Here's an intro for Ines. You wrote to her from your ledger search four months ago.",
            ines_intro,
            timedelta(minutes=40),
        ),
    ):
        seed.turn(
            search,
            "parley",
            body,
            ago=ago,
            cards=[CardRef(type="draft", ref=f"message:{message.id}")],
        )
    seed.activity("search.created", search=search, ago=timedelta(days=5))
    seed.activity("search.started", search=search, ago=timedelta(days=5))
    seed.activity(
        "message.sent",
        actor="parley",
        search=search,
        candidate=tomas,
        data={"channel": "email", "label": "Intro"},
        ago=timedelta(days=2),
    )


async def _seed_replies(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        autonomy="everything",
        daily_limit=40,
        quiet_hours=QuietHours(**{"from": "00:00", "to": "00:00", "tz": "America/Toronto"}),
        footer=Footer(name=f"{account.name}, Ellis Search", address="22 Front St W, Toronto ON"),
    )
    user = await _user(session, account, rules=rules)
    seed = Seed(session, user)
    session.add(_gmail(user, account.email))
    search = await seed.search(
        "Senior Backend Engineer, Payments",
        payments_brief(),
        "running",
        days_ago=8,
        rules=SearchRules(sequence=INTRO_AND_FOLLOW_UP, handoff=["asks about pay"]),
    )
    people: dict[str, Candidate] = {}
    persons: dict[str, Person] = {}
    for i, p in enumerate(REPLY_PEOPLE):
        # Maya's hand-off waits on Morgan, so she's still `replied` until it's marked handled.
        stage: CandidateStage | None = "replied" if p.name == "Maya Okafor" else None
        c, person = await seed.sketch(search, p, kind="pdl", days_ago=7 - i * 0.01, stage=stage)
        people[p.name] = c
        persons[p.name] = person
    first = first_name(account.name)
    intro = "Senior Backend Engineer, Payments at Northwind"
    daniel, maya, elena = people["Daniel Reyes"], people["Maya Okafor"], people["Elena Petrova"]
    owen, tomas, leah = people["Owen Grant"], people["Tomás Alvarez"], people["Leah Park"]

    def hello(name: str) -> str:
        return (
            f"Hi {first_name(name)},\n\nI'm hiring a senior backend engineer for Northwind's "
            f"payments team. Would you be open to a short call next week?\n\n{first}"
        )

    for name, c, d in (
        ("Daniel Reyes", daniel, 3),
        ("Maya Okafor", maya, 2),
        ("Elena Petrova", elena, 4),
        ("Owen Grant", owen, 3.5),
        ("Tomás Alvarez", tomas, 2),
        ("Leah Park", leah, 5),
    ):
        await seed.message(c, hello(name), days_ago=d, key="step:0", subject_line=intro)
        persons[name].last_contacted_at = _now() - timedelta(days=d)
    await seed.message(
        leah,
        f"Hi Leah, I sent you an email about a payments role at Northwind. Happy to share more "
        f"here if LinkedIn is easier.\n\n{first}",
        days_ago=3,
        channel="linkedin",
        key="note:linkedin",
    )
    await seed.message(
        leah,
        f"Hi Leah,\n\nI wanted to follow up on my note about the payments role. Would a short "
        f"call next week work?\n\n{first}",
        days_ago=1,
        key="step:1",
        subject_line=f"Re: {intro}",
    )
    tomas_follow_up = await seed.message(
        tomas,
        f"Hi Tomás,\n\nI wanted to follow up on my note about the payments role at Northwind. "
        f"Would a short call next week work?\n\n{first}",
        days_ago=0.1,
        status="approved",
        key="step:1",
        subject_line=f"Re: {intro}",
        due_at=_now() + timedelta(days=2),
    )
    tomas.next_step = NextStep(
        kind="send",
        label="Follow-up to Tomás",
        at=_now() + timedelta(days=2),
        message_id=str(tomas_follow_up.id),
    )

    daniel_reply = await seed.message(
        daniel,
        "Thanks for reaching out. This sounds interesting. Is the team fully remote, or is there "
        "an office in Toronto?",
        days_ago=0.04,
        direction="in",
        intent="question",
        subject_line=f"Re: {intro}",
    )
    maya_reply = await seed.message(
        maya,
        "Happy to chat. What's the salary range for the role?",
        days_ago=0.08,
        direction="in",
        intent="question",
        subject_line=f"Re: {intro}",
    )
    elena_reply = await seed.message(
        elena,
        "Sounds good, I'm interested. I'm free most afternoons.",
        days_ago=1.2,
        direction="in",
        intent="interested",
        subject_line=f"Re: {intro}",
    )
    owen_reply = await seed.message(
        owen,
        "Please take me off your list.",
        days_ago=2,
        direction="in",
        intent="opt_out",
        subject_line=f"Re: {intro}",
    )
    daniel_answer = await seed.message(
        daniel,
        f"Thanks for the question, Daniel. The role is based in Toronto with two days a week in "
        f"the office. Would a short call this week help?\n\n{first}",
        days_ago=0.03,
        status="draft",
        key=outreach.answer_key(daniel_reply.id),
        subject_line=f"Re: {intro}",
    )
    await seed.message(
        elena,
        f"Thanks Elena, glad to hear it. Would Tuesday or Wednesday afternoon work for a 20 "
        f"minute call?\n\n{first}",
        days_ago=1.1,
        key=outreach.answer_key(elena_reply.id),
        subject_line=f"Re: {intro}",
    )
    await seed.ask(
        "reply",
        search=search,
        candidate=daniel,
        message=daniel_answer,
        key=f"reply:{daniel_reply.id}",
        payload={
            "reply_id": str(daniel_reply.id),
            "intent": "question",
            "summary": "Asks whether the team is remote or has a Toronto office.",
        },
    )
    await seed.ask(
        "handoff",
        search=search,
        candidate=maya,
        key=f"handoff:{maya_reply.id}",
        payload={"why": "Maya asks about pay"},
    )
    seed.do_not_contact(persons["Owen Grant"], "opted_out")

    def card(reply: Message) -> list[CardRef]:
        return [CardRef(type="reply", ref=f"message:{reply.id}")]

    seed.plan_turns(search, ago=timedelta(days=8))
    seed.turn(
        search,
        "parley",
        "Owen asked not to be contacted again, so I added them to your never-contact list and "
        "stopped everything to them.",
        ago=timedelta(days=2) - timedelta(minutes=1),
        cards=card(owen_reply),
    )
    seed.turn(
        search,
        "parley",
        "Elena is interested. I answered proposing a call.",
        ago=timedelta(days=1.2) - timedelta(minutes=1),
        cards=card(elena_reply),
    )
    seed.turn(
        search,
        "parley",
        "Maya asks about pay, so this one is yours. I haven't drafted an answer.",
        ago=timedelta(days=0.08) - timedelta(minutes=1),
        cards=card(maya_reply),
    )
    seed.turn(
        search,
        "parley",
        "Daniel asked a question. Here's an answer to check before it goes.",
        ago=timedelta(days=0.03),
        cards=card(daniel_reply),
    )
    seed.activity("search.created", search=search, ago=timedelta(days=8))
    seed.activity("search.started", search=search, ago=timedelta(days=8))
    seed.activity(
        "person.do_not_contact",
        actor="parley",
        data={"reason": "opted_out", "name": "Owen Grant"},
        ago=timedelta(days=2),
    )


async def _seed_wrapped(session: AsyncSession, account: Account) -> None:
    rules = Rules(
        autonomy="intros",
        footer=Footer(name=f"{account.name}, Haddad Recruiting", address="5 Bay St, Toronto ON"),
    )
    user = await _user(session, account, rules=rules)
    seed = Seed(session, user)
    session.add(_gmail(user, account.email))
    data = await seed.search(
        "Data Engineer",
        _brief("Data Engineer", "Coastline", "Remote, Canada", ["dbt", "Airflow", "Snowflake"]),
        "closed",
        days_ago=45,
        closed_reason="filled",
    )
    designer = await seed.search(
        "Staff Product Designer",
        _brief("Staff Product Designer", "Northwind", "Toronto", ["Design systems", "B2B SaaS"]),
        "paused",
        days_ago=20,
    )
    # Found on LinkedIn with no address, so each was written to there. Ines said yes and is
    # the hire in progress, Marcus said no, and Yuki never answered before the search closed.
    replies: dict[str, tuple[Intent, str]] = {
        "Ines Duarte": ("interested", "Thanks Noor, yes, I'd like to hear more. Free Thursday?"),
        "Marcus Webb": ("decline", "Appreciate it, but I'm happy where I am for now."),
    }
    hires: list[tuple[str, str, CandidateStage]] = [
        ("Ines Duarte", "Senior Data Engineer", "interested"),
        ("Marcus Webb", "Data Engineer", "declined"),
        ("Yuki Tanaka", "Analytics Engineer", "contacted"),
    ]
    for i, (name, title, stage) in enumerate(hires):
        person = await seed.person(
            name,
            linkedin=_linkedin(name),
            profile=Profile(title=title, location="Remote, Canada"),
            origin=_origin("export", 40 - i),
        )
        c = await seed.candidate(data, person, stage=stage, days_ago=40 - i)
        await seed.message(
            c,
            f"Hi {first_name(name)}, I'm hiring a data engineer at Coastline, remote in Canada, "
            "on dbt, Airflow and Snowflake. Open to a short call?",
            days_ago=38 - i,
            key="step:0",
            channel="linkedin",
        )
        if name in replies:
            intent, body = replies[name]
            await seed.message(
                c, body, days_ago=36 - i, direction="in", channel="linkedin", intent=intent
            )
    seed.plan_turns(
        data,
        ago=timedelta(days=45),
        jd="Data Engineer at Coastline, remote in Canada. Needs dbt, Airflow and Snowflake.",
    )
    seed.plan_turns(
        designer,
        ago=timedelta(days=20),
        jd="Staff Product Designer at Northwind in Toronto. Design systems and B2B SaaS.",
    )
    seed.activity("search.created", search=data, ago=timedelta(days=45))
    seed.activity("search.closed", search=data, data={"reason": "filled"}, ago=timedelta(days=4))
    seed.activity("search.paused", search=designer, ago=timedelta(days=6))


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
    committed. With `brief=False` it gets no seeded morning brief, so the worker writes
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
    open_search = await session.scalar(
        select(Search.id)
        .where(Search.user_id == user.id, Search.status.in_(reconcile.OPEN))
        .limit(1)
    )
    if open_search is not None:
        session.add(
            Activity(
                user_id=user.id, actor="system", verb=reconcile.SEEDED, created_at=user.created_at
            )
        )
    if brief:
        await _brief_today(session, user)
    return user


async def _brief_today(session: AsyncSession, user: User) -> None:
    """This morning's brief, when the account has a search still open."""
    has_open = await session.scalar(
        select(Search.id).where(Search.user_id == user.id, Search.status != "closed").limit(1)
    )
    if has_open is None:
        return
    facts = await morning.gather(session, user)
    day = facts.day.isoformat()
    turn = Turn(
        user_id=user.id,
        speaker="parley",
        body=morning.plain_summary(facts),
        cards=[
            CardRef(type=needs_card.TYPE, ref=needs_card.ref_of(user)),
            CardRef(type=stats_card.TYPE, ref=stats_card.ref_of_user(user)),
        ],
    )
    session.add(turn)
    await session.flush()
    session.add_all(
        [
            Activity(
                user_id=user.id,
                actor="system",
                verb=morning.REQUESTED,
                data={"date": day, "seeded": True},
            ),
            Activity(
                user_id=user.id,
                actor="parley",
                verb=morning.POSTED,
                data={"date": day, "status": "seeded", "turn_id": str(turn.id)},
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
    width = max(len(a.email) for a in accounts)
    lines = [f"  {a.email.ljust(width)}  {a.stage}" for a in accounts]
    sys.stdout.write(
        "Demo accounts (sign in as them with AUTH_DEV_ISSUER=true and VITE_AUTH_PROVIDER=dev)\n\n"
        + "\n".join(lines)
        + "\n"
    )


if __name__ == "__main__":
    asyncio.run(_main())
