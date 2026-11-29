"""The development issuer (plan section 13, M1a): sign in without Neon Auth.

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
  worker's brief job writes it once `brief_at` has passed.
- `GET /api/dev/outbox` (signed in) lists the emails sent for the signed-in recruiter, newest
  first, rendered as Gmail was given them: the body with the footer and the unsubscribe link.
  The end-to-end specs read the link from here and follow it.
- `GET /api/dev/gmail/expired-state` (signed in) answers a Gmail consent `state` for the
  signed-in recruiter that has already expired, so a spec can run the real callback on a stale
  link without waiting ten minutes.
- `POST /api/dev/gmail/inbox {kind, candidate_id?, message_id?, body?, sender?, sync?}`
  (signed in, and only with `FAKE_PROVIDERS=true`) puts a message in the fake Gmail mailbox
  of the signed-in recruiter, as if it had arrived: a candidate's `reply` (or an
  `auto_reply`) on the thread of the last email sent to them (from `sender` instead, for
  someone else writing on the thread), a `bounce` or a `complaint` about that email, or an
  `unrelated` email nobody at Parley should touch. With `sync` (the default) the mail job
  reads the mailbox straight away, so the reply is recorded before the call returns; the
  worker reads it and drafts the answer on its next tick, as it would for a real reply.
  With `catch_up`, the mail job's place in the mailbox is first set to history Gmail no
  longer keeps, so that sync catches up instead: it lists the last week of mail on Parley's
  threads again, including what it has already recorded, as it would after a long gap.
- `POST /api/dev/brief {allowance_spent?}` (signed in) writes the signed-in recruiter's
  morning summary now, as the brief job does once `brief_at` has passed, whatever the time and
  even if today's was already written. It records today's request first, so the worker doesn't
  write another one. With `allowance_spent` it first records a run that used the Today
  conversation's whole allowance for the day, so the summary is written from the facts without
  the model, as it is when the allowance has run out. The Today specs use it to see a summary
  written after the recruiter has already started the conversation, and that fallback.
"""

import secrets
import uuid
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth, demo
from app.checks import gmail_connection
from app.db import Session
from app.errors import errors, not_found, problem
from app.outreach import header_id, render
from app.settings import get_settings
from app.shapes import Rules
from app.tables import Candidate, Message

router = APIRouter(prefix="/api/dev", tags=["dev"], responses=errors(404))


async def dev_only() -> None:
    if not get_settings().auth_dev_issuer:
        raise not_found("That page")


DevOnly = Depends(dev_only)


def _email(value: str) -> str:
    value = auth.normalize_email(value)
    local, at, domain = value.partition("@")
    if not (local and at and "." in domain) or len(value) > 320 or " " in value:
        raise ValueError("Enter a valid email address")
    return value


EmailField = Annotated[str, AfterValidator(_email)]
Stage = demo.Stage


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
    key: Stage
    email: str
    name: str
    stage: str
    lands: Literal["today", "search"]


class NewAccount(BaseModel):
    stage: Stage
    # False: no seeded morning summary, so the brief job writes today's.
    brief: bool = True


class SeededAccount(DemoAccount):
    token: str
    expires_in: int


@router.get("/jwks.json", response_model=Jwks, dependencies=[DevOnly])
async def dev_jwks() -> Jwks:
    return Jwks(keys=[Jwk.model_validate(auth.dev_jwk())])


@router.post("/token", response_model=Token, dependencies=[DevOnly])
async def dev_token(body: TokenRequest) -> Token:
    return Token(
        token=auth.mint_dev_token(body.email, body.name, verified=body.verified),
        expires_in=auth.DEV_TOKEN_TTL,
    )


@router.get("/accounts", response_model=list[DemoAccount], dependencies=[DevOnly])
async def dev_accounts() -> list[DemoAccount]:
    return [
        DemoAccount(key=a.key, email=a.email, name=a.name, stage=a.stage, lands=a.lands)
        for a in demo.ACCOUNTS
    ]


@router.post("/accounts", status_code=201, response_model=SeededAccount, dependencies=[DevOnly])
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
        token=auth.mint_dev_token(user.email, user.name),
        expires_in=auth.DEV_TOKEN_TTL,
    )


class OutboxEmail(BaseModel):
    message_id: str
    candidate_id: str
    to: str
    sender: str
    subject: str
    # The body as sent: the message, the footer and the unsubscribe link.
    text: str
    unsubscribe_url: str
    thread_id: str | None
    sent_at: datetime


class GmailState(BaseModel):
    state: str


@router.get("/gmail/expired-state", response_model=GmailState, dependencies=[DevOnly])
async def dev_expired_gmail_state(user: auth.CurrentUser) -> GmailState:
    from app.routes.connections import gmail_state

    return GmailState(state=gmail_state(user, "/settings", ttl=-60))


@router.get("/outbox", response_model=list[OutboxEmail], dependencies=[DevOnly])
async def dev_outbox(user: auth.CurrentUser, session: Session) -> list[OutboxEmail]:
    rows = (
        await session.execute(
            select(Message, Candidate)
            .join(Candidate, Candidate.id == Message.candidate_id)
            .where(
                Message.user_id == user.id,
                Message.channel == "email",
                Message.speaker != "candidate",
                Message.status == "sent",
                Candidate.email.is_not(None),
            )
            .order_by(Message.sent_at.desc())
            .limit(50)
        )
    ).all()
    connection = await gmail_connection(session, user)
    sender = connection.handle if connection else user.email
    rules = Rules.model_validate(user.rules)
    out: list[OutboxEmail] = []
    for message, candidate in rows:
        rendered = render(
            user=user, rules=rules, sender=sender, candidate=candidate, message=message
        )
        out.append(
            OutboxEmail(
                message_id=str(message.id),
                candidate_id=str(candidate.id),
                to=candidate.email or "",
                sender=sender,
                subject=message.subject or "",
                text=rendered.text,
                unsubscribe_url=rendered.unsubscribe,
                thread_id=message.thread_id,
                sent_at=message.sent_at or message.created_at,
            )
        )
    return out


# --- the fake inbox --------------------------------------------------------------------------

InboxKind = Literal["reply", "auto_reply", "bounce", "complaint", "unrelated"]


class InboxRequest(BaseModel):
    kind: InboxKind = "reply"
    # The candidate whose last sent email it answers, or the email itself.
    candidate_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    body: str = Field("", max_length=10_000)
    # For a reply: the address it comes from when someone other than the candidate writes on
    # the thread (a colleague, someone copied in). The candidate's own address by default.
    sender: EmailField | None = None
    sync: bool = True
    # Make the sync catch up (relist the last week) rather than read the history since the last
    # one, so a spec can see that what's listed again isn't recorded again.
    catch_up: bool = False


class InboxDelivered(BaseModel):
    gmail_id: str
    thread_id: str
    # The replies the mail job recorded (with `sync`), and how many people bounced.
    replies: list[str]
    bounces: int
    # The sync caught up, relisting the last week, rather than reading new history.
    caught_up: bool = False
    # How many messages that sync listed.
    seen: int = 0


DEFAULT_REPLY = (
    "Thanks for reaching out. This sounds interesting. Could you tell me more about the team?"
)


def _inbox_mail(
    kind: InboxKind,
    *,
    candidate: Candidate,
    sent: Message,
    mailbox: str,
    body: str,
    sender: str | None = None,
) -> bytes:
    """The message as it would arrive, as raw RFC 2822 bytes."""
    original = header_id(sent.id, mailbox)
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
        mail["From"] = (
            formataddr(("", sender))
            if sender
            else formataddr((candidate.name, candidate.email or ""))
        )
        mail["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
        mail["In-Reply-To"] = original
        mail["References"] = original
        if kind == "auto_reply":
            mail["Auto-Submitted"] = "auto-replied"
            mail.replace_header("Subject", f"Automatic reply: {subject}")
        text = body or (
            "I'm out of the office until Monday." if kind == "auto_reply" else DEFAULT_REPLY
        )
        mail.set_content(f"{text}\n\nOn Monday, {mailbox} wrote:\n> {sent.body[:200]}\n")
        return mail.as_bytes()

    boundary = f"report-{secrets.token_hex(8)}"
    headers = f"Message-ID: {original}\r\nFrom: {mailbox}\r\nTo: {candidate.email}\r\n"
    if kind == "bounce":
        top = (
            "From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\r\n"
            "Subject: Delivery Status Notification (Failure)\r\n"
            f"X-Failed-Recipients: {candidate.email}\r\n"
            f"References: {original}\r\n"
        )
        report_type = "delivery-status"
        text = body or (
            f"Your message to {candidate.email} couldn't be delivered: the address doesn't exist."
        )
        report = (
            "Content-Type: message/delivery-status\r\n\r\n"
            "Reporting-MTA: dns; googlemail.com\r\n\r\n"
            f"Final-Recipient: rfc822; {candidate.email}\r\nAction: failed\r\nStatus: 5.1.1\r\n"
        )
    else:
        top = "From: Feedback Loop <fbl@isp.example>\r\nSubject: Complaint about your message\r\n"
        report_type = "feedback-report"
        text = body or "A recipient reported this message as spam."
        report = (
            "Content-Type: message/feedback-report\r\n\r\n"
            "Feedback-Type: abuse\r\nUser-Agent: fake-fbl/1.0\r\nVersion: 1\r\n"
            f"Original-Rcpt-To: {candidate.email}\r\n"
        )
    raw = (
        f"{top}To: {mailbox}\r\nDate: {format_datetime(datetime.now(UTC))}\r\n"
        f"Message-ID: {make_msgid(domain='mail.example')}\r\nMIME-Version: 1.0\r\n"
        f'Content-Type: multipart/report; report-type={report_type}; boundary="{boundary}"\r\n'
        f"\r\n--{boundary}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{text}\r\n"
        f"\r\n--{boundary}\r\n{report}"
        f"\r\n--{boundary}\r\nContent-Type: text/rfc822-headers\r\n\r\n{headers}"
        f"\r\n--{boundary}--\r\n"
    )
    return raw.encode()


@router.post(
    "/gmail/inbox", response_model=InboxDelivered, dependencies=[DevOnly], responses=errors(409)
)
async def dev_gmail_inbox(
    body: InboxRequest, user: auth.CurrentUser, session: Session
) -> InboxDelivered:
    from app import mail
    from app.providers import fake_outreach

    if not get_settings().fake_providers:
        raise problem(409, "not_fake", "The fake inbox needs FAKE_PROVIDERS=true.")
    connection = await gmail_connection(session, user)
    if connection is None:
        raise problem(409, "no_gmail", "Connect Gmail first.")
    query = (
        select(Message, Candidate)
        .join(Candidate, Candidate.id == Message.candidate_id)
        .where(
            Message.user_id == user.id,
            Message.channel == "email",
            Message.speaker != "candidate",
            Message.status == "sent",
        )
        .order_by(Message.sent_at.desc())
        .limit(1)
    )
    if body.message_id is not None:
        query = query.where(Message.id == body.message_id)
    elif body.candidate_id is not None:
        query = query.where(Message.candidate_id == body.candidate_id)
    found = (await session.execute(query)).first()
    if found is None:
        raise not_found("A sent email to that person")
    sent, candidate = found
    raw = _inbox_mail(
        body.kind,
        candidate=candidate,
        sent=sent,
        mailbox=connection.handle,
        body=body.body,
        sender=body.sender,
    )
    thread = sent.thread_id if body.kind in ("reply", "auto_reply", "bounce") else None
    connection_id = connection.id
    first = await mail.last_history_id(session, connection) is None
    # The mail job reads with its own sessions; this request's rows are already committed or
    # read-only, so it sees the same database.
    await session.commit()
    if body.sync and first:
        # As if the worker had been reading this mailbox all along: the message arrives after
        # the first sync, so it's read as new mail rather than caught up on.
        await mail.sync(connection_id)
    delivered = fake_outreach.deliver(connection.handle, raw, thread_id=thread)
    result = mail.SyncResult()
    if body.sync and body.catch_up:
        result = await _catch_up(session, user.id, connection_id)
    elif body.sync:
        result = await mail.sync(connection_id)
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
    message_id: str


@router.post("/brief", response_model=BriefWritten, dependencies=[DevOnly])
async def dev_brief(
    user: auth.CurrentUser, session: Session, body: BriefRequest | None = None
) -> BriefWritten:
    from app import morning
    from app.agents.runtime import run_subject
    from app.log import write_log

    if body is not None and body.allowance_spent:
        await write_log(
            session,
            user_id=user.id,
            actor="planner",
            verb="run.step",
            subject=run_subject(user, None),
            data={"tokens": get_settings().search_daily_tokens},
        )
    await morning.claim(session, user)
    # The summary is written with its own session; this request's row is committed first.
    await session.commit()
    message_id = await morning.write(user.id)
    if message_id is None:
        raise not_found("That recruiter")
    return BriefWritten(message_id=str(message_id))


async def _catch_up(session: AsyncSession, user_id: uuid.UUID, connection_id: uuid.UUID) -> Any:
    """Sync after setting the mail job's place to history the fake Gmail no longer keeps, until
    this route's own sync is the one that catches up (the worker may read the mailbox in
    between and move the place on)."""
    from app import mail
    from app.log import subject, write_log
    from app.providers import fake_outreach

    result = mail.SyncResult()
    for _ in range(5):
        await write_log(
            session,
            user_id=user_id,
            actor="worker",
            verb=mail.SYNCED,
            subject=subject("connection", connection_id),
            data={"history_id": str(fake_outreach.FIRST_HISTORY - 1), "rewound": True},
        )
        await session.commit()
        result = await mail.sync(connection_id)
        if result.caught_up:
            break
    return result
