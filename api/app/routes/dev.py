"""The development issuer (`.docs/auth.md` section 1): sign in without Neon Auth.

Every route here answers 404 unless `AUTH_DEV_ISSUER=true`, which production refuses at
startup. They're always mounted, so the OpenAPI schema and the web app's generated types
include them either way. With the flag on:

- `GET /api/dev/jwks.json` serves the local issuer's public key, in the same shape as Neon
  Auth's key set.
- `POST /api/dev/token {email, name}` mints a token for any address, shaped like a Neon Auth
  token. The recruiter row is created on the first call that uses it, as with Neon.
- `GET /api/dev/accounts` lists the demo accounts from `make seed`, for the web app's
  "Sign in as" list.
- `POST /api/dev/accounts {stage, brief?}` creates a fresh account at one of those stages under
  a new address and returns a token for it, so each Playwright spec gets rows of its own. With
  `brief: false` the account gets no seeded morning summary (and no record of today's), so the
  day's run writes it once `brief_at` has passed.
- `GET /api/dev/gmail/sent` (signed in, and only with `FAKE_PROVIDERS=true`) lists what the
  fake Gmail took from the signed-in recruiter's mailbox, newest first, read from the message
  it stored: the recipient, the sender, the subject, the body with the footer, the unsubscribe
  and threading headers, and the Parley message and candidate its Message-ID names (none for a
  note to the recruiter). The end-to-end specs count sends and follow unsubscribe links here.
- `GET /api/dev/gmail/expired-state` (signed in) answers a Gmail consent `state` for the
  signed-in recruiter that has already expired, so a spec can run the real callback on a stale
  link without waiting ten minutes.
- `POST /api/dev/gmail/inbox {kind, candidate_id?, body?, sync?, thread?, headers_only?}`
  (signed in, and only with `FAKE_PROVIDERS=true`) puts a message in the fake Gmail mailbox of
  the signed-in recruiter, as if it had arrived: a candidate's `reply` (or an `auto_reply`) on
  the thread of the last email sent to them, a `bounce` or a `complaint` about that email, or
  an `unrelated` email nobody at Parley should touch. `thread: false` files it off the thread,
  and `headers_only` leaves only the headers to say what it is (see `InboxRequest`). With
  `sync` (the default) the mailbox is read straight away, by catching up on the last week of
  Parley's threads, so the reply is recorded before the call returns (and anything recorded
  before isn't recorded again); the reply is then read as it would be for a real one. Mail off
  the thread is only found by the mailbox workflow's own reads, so send it with `sync: false`.
- `POST /api/dev/brief {allowance_spent?}` (signed in) writes the signed-in recruiter's
  morning brief now, as the day's run does once `brief_at` has passed, whatever the time and
  even if today's was already written. It records today's request first, so the worker doesn't
  write another one. With `allowance_spent` it first records a run that used the Today
  conversation's whole allowance for the day, so the summary is written from the facts without
  the model, as it is when the allowance has run out. The Today specs use it to see a summary
  written after the recruiter has already started the conversation, and that fallback.
- `POST /api/dev/day` (signed in) sets the signed-in recruiter's daily schedule in Temporal and
  triggers it now, so the worker runs their DayWorkflow as it would at `brief_at`: the morning
  brief, the digest, and the quiet-search and skip-pattern proposals.
- `PUT /api/dev/trial {ends_in_days}` (signed in) moves the signed-in recruiter's trial end to
  that many days from now. At zero or less the trial ends straight away, as the worker's hourly
  pass would end it: everything pauses for billing. The billing specs use it in place of
  waiting two weeks.
- `PUT /api/dev/people-search {mode}` (signed in) sets how the fake People Data Labs answers
  the signed-in recruiter's searches (`off`, `on`, `refused`, `unreachable`, `out-of-credits`,
  `rate-limited`, `empty`, `slow`; see `app.providers.fake_people`). Only with
  `FAKE_PROVIDERS=true`.
- `PUT /api/dev/temporal {reachable, slow}` (signed in) makes every start and signal the API
  sends to the signed-in recruiter's workflows fail as if Temporal couldn't be reached, until
  it's set back, and then answers what it refused (workflow types for starts, names for
  signals). With `slow` each one hangs for `SLOW` before it's refused, as a Temporal that's up
  but not answering does: the request answers at the API's deadline (`app.temporal.Bounded`)
  and the send goes on hanging in the background. The API logs and drops what's refused as it
  does in an outage, and the worker's reconcile (`app.reconcile`) is what recovers a lost
  start. The worker itself is untouched.
"""

import asyncio
import contextlib
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid, parseaddr
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import addresses, auth, billing, demo, mail, morning, signals, temporal
from app.activity import RUN_FINISHED
from app.billing import BillingOut, billing_out
from app.checks import gmail_connection
from app.db import Session, get_sessionmaker
from app.errors import errors, not_found, problem
from app.outreach import header_id
from app.providers import fake_outreach, fake_people
from app.routes.auth import EmailField
from app.routes.connections import gmail_state
from app.settings import get_settings
from app.signals import day_workflow
from app.tables import Activity, Candidate, Connection, Message, Person, Search


async def dev_only() -> None:
    if not get_settings().auth_dev_issuer:
        raise not_found("That page")


router = APIRouter(
    prefix="/api/dev", tags=["dev"], responses=errors(404), dependencies=[Depends(dev_only)]
)


class Jwk(BaseModel):
    kty: str
    crv: str
    x: str
    kid: str
    alg: str
    use: str


class Jwks(BaseModel):
    keys: list[Jwk]


class TokenRequest(BaseModel):
    email: EmailField
    name: str = Field("", max_length=100)
    # False mints a token for an unconfirmed address, which every private route refuses.
    verified: bool = True


class Token(BaseModel):
    token: str
    expires_in: int


class DemoAccount(BaseModel):
    key: demo.Stage
    email: str
    name: str
    stage: str
    lands: Literal["today", "search"]
    image: str


class NewAccount(BaseModel):
    stage: demo.Stage
    # False: no seeded morning summary, so the day's run writes today's.
    brief: bool = True


class SeededAccount(DemoAccount):
    token: str
    expires_in: int


@router.get("/jwks.json", response_model=Jwks)
async def dev_jwks() -> Jwks:
    return Jwks(keys=[Jwk.model_validate(auth.dev_jwk())])


@router.post("/token", response_model=Token)
async def dev_token(body: TokenRequest) -> Token:
    return Token(
        token=auth.mint_dev_token(body.email, body.name, verified=body.verified),
        expires_in=auth.DEV_TOKEN_TTL,
    )


@router.get("/accounts", response_model=list[DemoAccount])
async def dev_accounts() -> list[DemoAccount]:
    return [
        DemoAccount(
            key=a.key, email=a.email, name=a.name, stage=a.stage, lands=a.lands, image=a.image
        )
        for a in demo.ACCOUNTS
    ]


@router.post("/accounts", status_code=201, response_model=SeededAccount)
async def dev_seed_account(body: NewAccount, session: Session) -> SeededAccount:
    template = demo.account_for(body.stage)
    email = f"e2e.{body.stage}.{secrets.token_hex(4)}@{demo.DOMAIN}"
    user = await demo.seed_stage(
        session, body.stage, email=email, name=template.name, brief=body.brief
    )
    return SeededAccount(
        key=body.stage,
        email=user.email,
        name=user.name,
        stage=template.stage,
        lands=template.lands,
        image=template.image,
        token=auth.mint_dev_token(user.email, user.name),
        expires_in=auth.DEV_TOKEN_TTL,
    )


class GmailState(BaseModel):
    state: str


@router.get("/gmail/expired-state", response_model=GmailState)
async def dev_expired_gmail_state(user: auth.CurrentUser) -> GmailState:
    return GmailState(state=gmail_state(user, "/settings", ttl=-60))


class GmailSent(BaseModel):
    gmail_id: str
    thread_id: str
    to: str
    sender: str
    subject: str
    # The body as Gmail took it: the message, the footer and the unsubscribe link.
    text: str
    unsubscribe_url: str | None
    one_click: bool
    in_reply_to: str | None
    references: str | None
    # The Parley message its Message-ID names, and that message's candidate.
    message_id: str | None
    candidate_id: str | None
    sent_at: datetime


PARLEY_ID = re.compile(r"<parley-([0-9a-f-]{36})@")


def _header(email: EmailMessage, name: str) -> str | None:
    value = email.get(name)
    return str(value).strip() if value is not None else None


def _parley_id(email: EmailMessage) -> uuid.UUID | None:
    found = PARLEY_ID.match(_header(email, "Message-ID") or "")
    return uuid.UUID(found[1]) if found else None


@router.get("/gmail/sent", response_model=list[GmailSent], responses=errors(409))
async def dev_gmail_sent(user: auth.CurrentUser, session: Session) -> list[GmailSent]:
    if not get_settings().fakes("gmail"):
        raise problem(409, "not_fake", "What Gmail took is only kept by the fake Gmail.")
    connection = await gmail_connection(session, user.id)
    mailboxes = {user.email.lower(), *([connection.handle.lower()] if connection else [])}
    taken = [
        (m, message_from_bytes(m.raw, _class=EmailMessage, policy=policy.default))
        for box in sorted(mailboxes)
        for m in fake_outreach.mailbox_messages(box)
        if "SENT" in m.labels
    ]
    ids = {i for _, email in taken if (i := _parley_id(email)) is not None}
    rows = await session.execute(
        select(Message.id, Message.candidate_id).where(
            Message.user_id == user.id, Message.id.in_(ids)
        )
    )
    candidates = {row.id: row.candidate_id for row in rows}
    out: list[GmailSent] = []
    for m, email in taken:
        message_id = _parley_id(email)
        candidate_id = candidates.get(message_id) if message_id else None
        body = email.get_body(("plain",))
        out.append(
            GmailSent(
                gmail_id=m.id,
                thread_id=m.thread_id,
                to=parseaddr(_header(email, "To") or "")[1],
                sender=parseaddr(_header(email, "From") or "")[1],
                subject=_header(email, "Subject") or "",
                text=body.get_content() if isinstance(body, EmailMessage) else "",
                unsubscribe_url=(_header(email, "List-Unsubscribe") or "").strip("<>") or None,
                one_click=_header(email, "List-Unsubscribe-Post") == "List-Unsubscribe=One-Click",
                in_reply_to=_header(email, "In-Reply-To"),
                references=_header(email, "References"),
                message_id=str(message_id) if message_id else None,
                candidate_id=str(candidate_id) if candidate_id else None,
                sent_at=datetime.fromtimestamp((m.internal_date or 0) / 1000, UTC),
            )
        )
    return sorted(out, key=lambda e: e.sent_at, reverse=True)


InboxKind = Literal["reply", "auto_reply", "bounce", "complaint", "unrelated"]


class InboxRequest(BaseModel):
    kind: InboxKind = "reply"
    # The candidate whose last sent email it answers, or the email itself.
    candidate_id: uuid.UUID | None = None
    body: str = Field("", max_length=10_000)
    sync: bool = True
    # Off the thread, as Gmail files mail it can't thread (a bounce from another server).
    thread: bool = True
    # Only the headers say what it is: an out-of-office with an ordinary "Re:" subject, or a
    # bounce that names the email in `References` and returns none of its headers.
    headers_only: bool = False


class InboxDelivered(BaseModel):
    gmail_id: str
    thread_id: str
    # The replies the mailbox sync recorded (with `sync`), and how many people bounced.
    replies: list[str]
    bounces: int
    # The sync caught up, relisting the last week, rather than reading new history.
    caught_up: bool = False
    # How many messages that sync listed.
    seen: int = 0


DEFAULT_REPLY = (
    "Thanks for reaching out. This sounds interesting. Could you tell me more about the team?"
)


def inbox_mail(
    kind: InboxKind,
    *,
    candidate: Person,
    sent: Message,
    mailbox: str,
    body: str,
    headers_only: bool = False,
) -> bytes:
    """The message as it would arrive, as raw RFC 2822 bytes."""
    original = header_id(sent.id, mailbox)
    to = sent.address or next(iter(addresses.emails_of(candidate)), "")
    subject = sent.subject or "Your message"
    if kind in ("reply", "auto_reply", "unrelated"):
        mail = EmailMessage()
        mail["Date"] = format_datetime(datetime.now(UTC))
        mail["Message-ID"] = make_msgid(domain="mail.example")
        mail["To"] = mailbox
        if kind == "unrelated":
            mail["From"] = formataddr(("A newsletter", "news@newsletter.example"))
            mail["Subject"] = "This week's news"
            mail.set_content(body or "Nothing to do with any candidate.")
            return mail.as_bytes()
        mail["From"] = formataddr((candidate.name, to))
        mail["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
        mail["In-Reply-To"] = original
        mail["References"] = original
        if kind == "auto_reply":
            mail["Auto-Submitted"] = "auto-replied"
            if not headers_only:
                mail.replace_header("Subject", f"Automatic reply: {subject}")
        text = body or (
            "I'm out of the office until Monday." if kind == "auto_reply" else DEFAULT_REPLY
        )
        mail.set_content(f"{text}\n\nOn Monday, {mailbox} wrote:\n> {sent.body[:200]}\n")
        return mail.as_bytes()

    boundary = f"report-{secrets.token_hex(8)}"
    headers = f"Message-ID: {original}\r\nFrom: {mailbox}\r\nTo: {to}\r\n"
    if kind == "bounce":
        top = (
            "From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\r\n"
            "Subject: Delivery Status Notification (Failure)\r\n"
            f"X-Failed-Recipients: {to}\r\n"
            f"References: {original}\r\n"
        )
        report_type = "delivery-status"
        text = body or (f"Your message to {to} couldn't be delivered: the address doesn't exist.")
        report = (
            "Content-Type: message/delivery-status\r\n\r\n"
            "Reporting-MTA: dns; googlemail.com\r\n\r\n"
            f"Final-Recipient: rfc822; {to}\r\nAction: failed\r\nStatus: 5.1.1\r\n"
        )
    else:
        top = "From: Feedback Loop <fbl@isp.example>\r\nSubject: Complaint about your message\r\n"
        report_type = "feedback-report"
        text = body or "A recipient reported this message as spam."
        report = (
            "Content-Type: message/feedback-report\r\n\r\n"
            "Feedback-Type: abuse\r\nUser-Agent: fake-fbl/1.0\r\nVersion: 1\r\n"
            f"Original-Rcpt-To: {to}\r\n"
        )
    raw = (
        f"{top}To: {mailbox}\r\nDate: {format_datetime(datetime.now(UTC))}\r\n"
        f"Message-ID: {make_msgid(domain='mail.example')}\r\nMIME-Version: 1.0\r\n"
        f'Content-Type: multipart/report; report-type={report_type}; boundary="{boundary}"\r\n'
        f"\r\n--{boundary}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{text}\r\n"
        f"\r\n--{boundary}\r\n{report}"
        + (
            ""
            if headers_only
            else f"\r\n--{boundary}\r\nContent-Type: text/rfc822-headers\r\n\r\n{headers}"
        )
        + f"\r\n--{boundary}--\r\n"
    )
    return raw.encode()


@router.post("/gmail/inbox", response_model=InboxDelivered, responses=errors(409))
async def dev_gmail_inbox(
    body: InboxRequest, user: auth.CurrentUser, session: Session
) -> InboxDelivered:
    if not get_settings().fakes("gmail"):
        raise problem(409, "not_fake", "The fake inbox needs the fake Gmail (FAKE_PROVIDERS).")
    connection = await gmail_connection(session, user.id)
    if connection is None:
        raise problem(409, "no_gmail", "Connect Gmail first.")
    query = (
        select(Message, Person)
        .join(Candidate, Candidate.id == Message.candidate_id)
        .join(Person, Person.id == Candidate.person_id)
        .where(
            Message.user_id == user.id,
            Message.channel == "email",
            Message.direction == "out",
            Message.status == "sent",
        )
        .order_by(Message.sent_at.desc())
        .limit(1)
    )
    if body.candidate_id is not None:
        query = query.where(Message.candidate_id == body.candidate_id)
    found = (await session.execute(query)).first()
    if found is None:
        raise not_found("A sent email to that person")
    sent, candidate = found
    raw = inbox_mail(
        body.kind,
        candidate=candidate,
        sent=sent,
        mailbox=connection.handle,
        body=body.body,
        headers_only=body.headers_only,
    )
    threaded = body.thread and body.kind in ("reply", "auto_reply", "bounce")
    thread = sent.thread_id if threaded else None
    connection_id = connection.id
    # The mailbox is read with its own sessions; this request's rows are already committed or
    # read-only, so it sees the same database.
    await session.commit()
    delivered = fake_outreach.deliver(connection.handle, raw, thread_id=thread)
    result = mail.SyncResult()
    if body.sync:
        # A catch-up read: the last week on Parley's threads. What's recorded already isn't
        # recorded again.
        result = await mail.sync(connection_id, since=None)
    return InboxDelivered(
        gmail_id=delivered.id,
        thread_id=delivered.thread_id,
        replies=[str(r) for r in result.replies],
        bounces=result.bounces,
        caught_up=result.caught_up,
        seen=result.seen,
    )


class BriefRequest(BaseModel):
    # Use up the Today conversation's allowance first, so the model isn't called.
    allowance_spent: bool = False


class BriefWritten(BaseModel):
    turn_id: str


@router.post("/brief", response_model=BriefWritten)
async def dev_brief(
    user: auth.CurrentUser, session: Session, body: BriefRequest | None = None
) -> BriefWritten:
    if body is not None and body.allowance_spent:
        session.add(
            Activity(
                user_id=user.id,
                actor="parley",
                verb=RUN_FINISHED,
                data={"role": "planner", "tokens": get_settings().daily_tokens},
            )
        )
    await morning.claim(session, user)
    # The summary is written with its own session; this request's row is committed first.
    await session.commit()
    turn_id = await morning.write(user.id)
    if turn_id is None:
        raise not_found("That recruiter")
    return BriefWritten(turn_id=str(turn_id))


class DayStarted(BaseModel):
    schedule_id: str


@router.post("/day", response_model=DayStarted)
async def dev_day(user: auth.CurrentUser) -> DayStarted:
    """Run the recruiter's day now: set their daily schedule in Temporal and trigger it, so the
    worker runs DayWorkflow (the brief, the digest, the quiet-search and skip-pattern checks)
    the way it would at `brief_at`."""
    settings = get_settings()
    rules = user.rules
    client = await temporal.connect(settings)
    await temporal.set_day_schedule(
        client,
        user.id,
        rules.brief_at,
        rules.quiet_hours.tz,
        settings.temporal_task_queue,
        temporal.timing(settings),
    )
    schedule_id = day_workflow(user.id)
    await client.get_schedule_handle(schedule_id).trigger()
    return DayStarted(schedule_id=schedule_id)


class TrialClock(BaseModel):
    # Days until the trial ends; zero or less ends it now.
    ends_in_days: float = Field(ge=-30, le=30)


@router.put("/trial", response_model=BillingOut)
async def dev_trial(body: TrialClock, user: auth.CurrentUser, session: Session) -> BillingOut:
    """Move the signed-in recruiter's trial end, and end the trial as the worker's pass would
    when that's now or earlier."""
    now = datetime.now(UTC)
    user.trial_ends_at = now + timedelta(days=body.ends_in_days)
    await billing.settle(session, user)
    return billing_out(user, now)


class PeopleSearchMode(BaseModel):
    mode: fake_people.Mode


@router.put("/people-search", response_model=PeopleSearchMode)
async def dev_people_search(body: PeopleSearchMode, user: auth.CurrentUser) -> PeopleSearchMode:
    if not get_settings().fakes("pdl"):
        raise problem(409, "real_provider", "People search is the real People Data Labs here.")
    fake_people.set_mode(user.id, body.mode)
    return body


class TemporalReach(BaseModel):
    reachable: bool
    # Unreachable only: each start and signal hangs for `SLOW` before it's refused.
    slow: bool = False


class TemporalOutage(TemporalReach):
    # What the API couldn't deliver for the recruiter while it was unreachable: workflow types
    # for starts, names for signals. Answered when it's set reachable again.
    refused: list[str]


# Longer than a request's deadline on its sends, as an RPC to a Temporal that doesn't answer is.
SLOW = 30.0
_UNREACHABLE: dict[uuid.UUID, list[str]] = {}
# The recruiters in slow mode, each with the event `reachable: true` sets, so the sends still
# hanging for them stop at once and give their slots back.
_SLOW: dict[uuid.UUID, asyncio.Event] = {}
# The mailbox workflows of the recruiters in `_UNREACHABLE`, read when the outage starts: a
# disconnect signals `stop` after its connection row is gone.
_MAILBOXES: dict[str, uuid.UUID] = {}


async def _owner(workflow_id: str) -> uuid.UUID | None:
    if workflow_id in _MAILBOXES:
        return _MAILBOXES[workflow_id]
    kind, _, rest = workflow_id.partition(":")
    if kind == "user":
        return uuid.UUID(rest.split(":", 1)[0])
    row = uuid.UUID(rest)
    async with get_sessionmaker()() as session:
        if kind == "search":
            return await session.scalar(select(Search.user_id).where(Search.id == row))
        if kind == "candidate":
            return await session.scalar(select(Candidate.user_id).where(Candidate.id == row))
        if kind == "mailbox":
            return await session.scalar(select(Connection.user_id).where(Connection.id == row))
    return None


class _Outage:
    """The API's workflow client, failing every start and signal for a recruiter in
    `_UNREACHABLE` the way an unreachable Temporal does. For one in `_SLOW` it first hangs for
    `SLOW`, or until they're set reachable again, whichever comes first."""

    def __init__(self, inner: signals.WorkflowClient) -> None:
        self.inner = inner

    async def send(self, signal: signals.Signal) -> None:
        owner = await _owner(signal.workflow_id) if _UNREACHABLE else None
        if owner is not None:
            refused = _UNREACHABLE.get(owner)
            if refused is not None:
                refused.append(signal.name)
                reachable = _SLOW.get(owner)
                if reachable is not None:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(reachable.wait(), SLOW)
                raise ConnectionError("Temporal can't be reached (PUT /api/dev/temporal)")
        await self.inner.send(signal)


def _install_outage() -> None:
    """Put `_Outage` in front of Temporal, under the API's deadline when it has one, so a
    request during a slow outage answers the way it does in a real one."""
    current = signals.client()
    if isinstance(current, temporal.Bounded):
        if not isinstance(current.inner, _Outage):
            current.inner = _Outage(current.inner)
    elif not isinstance(current, _Outage):
        signals.use_client(_Outage(current))


@router.put("/temporal", response_model=TemporalOutage)
async def dev_temporal(body: TemporalReach, user: auth.CurrentUser) -> TemporalOutage:
    """Make Temporal unreachable from the API for the signed-in recruiter's workflows (slow to
    refuse, with `slow`), or reachable again, answering what was refused meanwhile. Only the
    API's starts and signals fail; the worker is untouched."""
    _install_outage()
    if body.reachable:
        if (slow := _SLOW.pop(user.id, None)) is not None:
            slow.set()
        for workflow_id in [w for w, owner in _MAILBOXES.items() if owner == user.id]:
            del _MAILBOXES[workflow_id]
        return TemporalOutage(reachable=True, refused=_UNREACHABLE.pop(user.id, []))
    async with get_sessionmaker()() as session:
        mine = await session.scalars(select(Connection.id).where(Connection.user_id == user.id))
        _MAILBOXES.update({signals.mailbox_workflow(c): user.id for c in mine})
    _UNREACHABLE.setdefault(user.id, [])
    if body.slow:
        _SLOW.setdefault(user.id, asyncio.Event())
    elif (slow := _SLOW.pop(user.id, None)) is not None:
        slow.set()
    return TemporalOutage(reachable=False, slow=body.slow, refused=[])
