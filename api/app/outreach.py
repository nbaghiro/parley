"""Outreach shared by the Writer, the draft card and the send job (plan sections 4.3 and 8).

- **Where a candidate is in the sequence**, derived, never stored: the step is the number of
  outbound messages already sent to them, and the brief's `sequence` says what that step is.
- **Answers** (M5): a message that answers a candidate's reply is an outbound email like any
  other, marked by an `answer.drafted` log row (subject `message:<answer id>`, `reply_id` in its
  data) written in the same transaction that creates it. Answers aren't steps of the sequence,
  so `outbound` leaves them out of everything that counts steps.
- **Email status** (`reach.email_status`): `missing` without an address, `found` with one, and
  from M4 the result of the latest `email.verified` log row on the candidate (`verified`,
  `risky` or `invalid`) while it's for the address the candidate still has.
- **Finding and verifying** a work address, through Findymail and MillionVerifier, logged as
  `email.found` / `email.not_found` and `email.verified`.
- **The email as sent**: the body, then the recruiter's footer with their postal address
  (CAN-SPAM) and an unsubscribe link, with `List-Unsubscribe` headers for one-click
  unsubscribe (RFC 8058). The unsubscribe link is signed (`app.crypto.sign`), so it can't be
  forged for someone else's address.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.utils import format_datetime, formataddr
from typing import Any, Literal

from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crypto
from app.log import subject, write_log
from app.providers.findymail import EmailFinder
from app.providers.millionverifier import EmailVerifier, Verification
from app.settings import get_settings
from app.shapes import Brief, Rules, Step
from app.tables import Candidate, Log, Message, User

EmailStatus = Literal["missing", "found", "verified", "risky", "invalid"]
OUTBOUND_CHANNELS = ("email", "linkedin")
# Messages that haven't gone and are still the recruiter's to act on. A failed one counts: it
# waits to be approved again or discarded, so the Writer doesn't draft the same step twice.
PENDING = ("draft", "approved", "failed")
VERIFIED = "email.verified"
# The log row that marks an outbound message as the answer to a candidate's reply.
ANSWER = "answer.drafted"
# A verification older than this is done again before a send.
VERIFY_MAX_AGE = timedelta(days=30)


# --- the sequence ----------------------------------------------------------------------------


def not_answer(message: Any = Message) -> ColumnElement[bool]:
    """The message (or an alias of `Message`) isn't an answer to a reply."""
    return ~exists().where(Log.verb == ANSWER, Log.subject == func.concat("message:", message.id))


def outbound(candidate_id: uuid.UUID) -> list[ColumnElement[bool]]:
    """Conditions for the sequence messages Parley or the recruiter sent (or will send) to the
    candidate. Answers to their replies aren't part of the sequence and are left out."""
    return [
        Message.candidate_id == candidate_id,
        Message.channel.in_(OUTBOUND_CHANNELS),
        Message.speaker != "candidate",
        not_answer(),
    ]


async def answer_marker(session: AsyncSession, message_id: uuid.UUID) -> Log | None:
    """The `answer.drafted` row when the message answers a reply, else None."""
    return await session.scalar(
        select(Log)
        .where(Log.verb == ANSWER, Log.subject == subject("message", message_id))
        .order_by(Log.created_at.desc())
        .limit(1)
    )


async def is_answer(session: AsyncSession, message_id: uuid.UUID) -> bool:
    return await answer_marker(session, message_id) is not None


async def sent_count(session: AsyncSession, candidate_id: uuid.UUID) -> int:
    found = await session.scalar(
        select(func.count())
        .select_from(Message)
        .where(*outbound(candidate_id), Message.status == "sent")
    )
    return int(found or 0)


async def first_sent_at(session: AsyncSession, candidate_id: uuid.UUID) -> datetime | None:
    return await session.scalar(
        select(func.min(Message.sent_at)).where(*outbound(candidate_id), Message.status == "sent")
    )


async def pending_for(session: AsyncSession, candidate_id: uuid.UUID) -> Message | None:
    """A draft, approved or failed message to the candidate that hasn't gone yet."""
    return await session.scalar(
        select(Message)
        .where(*outbound(candidate_id), Message.status.in_(PENDING))
        .order_by(Message.created_at)
        .limit(1)
    )


@dataclass(frozen=True)
class StepInfo:
    number: int  # 0 for the intro
    total: int
    day: int
    channel: Literal["email", "linkedin"]
    label: str


def step_info(brief: Brief, number: int) -> StepInfo | None:
    """The sequence step `number` (0 is the intro), or None past the end of the sequence."""
    steps: list[Step] = brief.sequence.value
    if number >= len(steps):
        return None
    step = steps[number]
    label = step.label.strip() or ("Intro" if number == 0 else "Follow-up")
    return StepInfo(number, len(steps), step.day, step.channel, label)


async def step_of(session: AsyncSession, message: Message) -> int:
    """Which step a message is: its place among the candidate's sent messages, or the next
    step for one that hasn't gone yet."""
    assert message.candidate_id is not None
    query = (
        select(func.count())
        .select_from(Message)
        .where(*outbound(message.candidate_id), Message.status == "sent", Message.id != message.id)
    )
    if message.status == "sent" and message.sent_at is not None:
        query = query.where(Message.sent_at < message.sent_at)
    return int(await session.scalar(query) or 0)


async def due_for(session: AsyncSession, candidate_id: uuid.UUID, step: StepInfo) -> datetime:
    """When a step should go: now for the intro, and the step's day counted from the intro
    for a follow-up (or now, when that's already passed)."""
    now = datetime.now(UTC)
    if step.number == 0:
        return now
    first = await first_sent_at(session, candidate_id)
    if first is None:
        return now
    return max(now, first + timedelta(days=step.day))


# --- email status ----------------------------------------------------------------------------


async def email_statuses(
    session: AsyncSession, user_id: uuid.UUID, candidates: Sequence[Candidate]
) -> dict[uuid.UUID, EmailStatus]:
    """Each candidate's email status, in one query for the lot."""
    out: dict[uuid.UUID, EmailStatus] = {
        c.id: ("found" if c.email else "missing") for c in candidates
    }
    with_email = {subject("candidate", c.id): c for c in candidates if c.email}
    if not with_email:
        return out
    rows = await session.execute(
        select(Log.subject, Log.data)
        .where(Log.user_id == user_id, Log.verb == VERIFIED, Log.subject.in_(list(with_email)))
        .order_by(Log.created_at.desc(), Log.id.desc())
    )
    seen: set[str] = set()
    for subj, data in rows.all():
        if subj in seen:
            continue
        seen.add(subj)
        c = with_email[subj]
        result = data.get("result")
        if str(data.get("email", "")).lower() == (c.email or "").lower() and result in (
            "verified",
            "risky",
            "invalid",
        ):
            out[c.id] = result
    return out


async def email_status(session: AsyncSession, user_id: uuid.UUID, c: Candidate) -> EmailStatus:
    return (await email_statuses(session, user_id, [c]))[c.id]


async def last_verified_at(
    session: AsyncSession, user_id: uuid.UUID, c: Candidate
) -> datetime | None:
    row = await session.scalar(
        select(Log)
        .where(
            Log.user_id == user_id,
            Log.verb == VERIFIED,
            Log.subject == subject("candidate", c.id),
        )
        .order_by(Log.created_at.desc(), Log.id.desc())
        .limit(1)
    )
    if row is None or str(row.data.get("email", "")).lower() != (c.email or "").lower():
        return None
    return row.created_at


async def find_email(
    session: AsyncSession,
    user: User,
    c: Candidate,
    finder: EmailFinder,
    *,
    actor: str,
    run_id: uuid.UUID | None = None,
) -> str | None:
    """Look for the candidate's work address and store it. Returns it, or None when nobody was
    found or the address already belongs to someone else in the search. Raises
    `ProviderError` when the finder fails."""
    profile_company = str(c.profile.get("company", "")) if isinstance(c.profile, dict) else ""
    found = await finder.find(name=c.name, company=profile_company, linkedin=c.linkedin)
    taken = False
    if found is not None:
        taken = (
            await session.scalar(
                select(Candidate.id).where(
                    Candidate.search_id == c.search_id,
                    Candidate.id != c.id,
                    Candidate.email == found.email,
                )
            )
            is not None
        )
    if found is None or taken:
        await write_log(
            session,
            user_id=user.id,
            actor=actor,
            verb="email.not_found",
            subject=subject("candidate", c.id),
            run_id=run_id,
            data={"provider": finder.name, "taken": taken},
        )
        return None
    c.email = found.email
    await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb="email.found",
        subject=subject("candidate", c.id),
        run_id=run_id,
        data={"email": found.email, "provider": found.provider},
    )
    return found.email


async def verify_email(
    session: AsyncSession,
    user: User,
    c: Candidate,
    verifier: EmailVerifier,
    *,
    actor: str,
    run_id: uuid.UUID | None = None,
) -> Verification:
    """Check the candidate's address and log the result. Raises `ProviderError` when the
    verifier fails."""
    assert c.email
    verification = await verifier.verify(c.email)
    await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb=VERIFIED,
        subject=subject("candidate", c.id),
        run_id=run_id,
        data={
            "email": c.email,
            "result": verification.result,
            "detail": verification.detail,
            "provider": verification.provider,
        },
    )
    return verification


# --- unsubscribe -----------------------------------------------------------------------------

UNSUBSCRIBE_PREFIX = "u1"


def unsubscribe_token(user_id: uuid.UUID, candidate_id: uuid.UUID, email: str) -> str:
    return crypto.sign(f"{UNSUBSCRIBE_PREFIX}|{user_id}|{candidate_id}|{email.lower()}")


@dataclass(frozen=True)
class Unsubscribe:
    user_id: uuid.UUID
    candidate_id: uuid.UUID
    email: str


def parse_unsubscribe(token: str) -> Unsubscribe | None:
    payload = crypto.verify(token)
    if not payload:
        return None
    parts = payload.split("|")
    if len(parts) != 4 or parts[0] != UNSUBSCRIBE_PREFIX or "@" not in parts[3]:
        return None
    try:
        return Unsubscribe(uuid.UUID(parts[1]), uuid.UUID(parts[2]), parts[3])
    except ValueError:
        return None


def unsubscribe_url(user_id: uuid.UUID, candidate_id: uuid.UUID, email: str) -> str:
    base = get_settings().api_url.rstrip("/")
    return f"{base}/u/{unsubscribe_token(user_id, candidate_id, email)}"


# --- the email as sent -----------------------------------------------------------------------


def footer_text(user: User, rules: Rules, unsubscribe: str) -> str:
    name = rules.footer.name.strip() or user.name
    lines = ["--", name]
    if rules.footer.address.strip():
        lines.append(rules.footer.address.strip())
    lines += ["", f"If you'd rather not hear from me again, unsubscribe here: {unsubscribe}"]
    return "\n".join(lines)


def header_id(message_id: uuid.UUID, sender: str) -> str:
    """The RFC 2822 Message-ID Parley gives a message, so a follow-up can reply to it."""
    domain = sender.rsplit("@", 1)[-1] if "@" in sender else "parley.local"
    return f"<parley-{message_id}@{domain}>"


SEND_POLICY = policy.SMTP.clone(max_line_length=998)


def one_line(value: str) -> str:
    """A header value on one line: any run of whitespace, line breaks included, becomes a
    single space. A name imported with a line break in it, or an old draft's subject, can't
    then break the email apart."""
    return " ".join(value.split())


@dataclass(frozen=True)
class Rendered:
    email: EmailMessage
    text: str
    unsubscribe: str

    def raw(self) -> bytes:
        return self.email.as_bytes()


def render(
    *,
    user: User,
    rules: Rules,
    sender: str,
    candidate: Candidate,
    message: Message,
    replying_to: Message | None = None,
    at: datetime | None = None,
    in_reply_to: str | None = None,
) -> Rendered:
    """The email exactly as Gmail is given it. `in_reply_to` is the Message-ID of the
    candidate's email an answer replies to; without it a follow-up replies to `replying_to`."""
    assert candidate.email
    unsubscribe = unsubscribe_url(user.id, candidate.id, candidate.email)
    text = f"{message.body.strip()}\n\n{footer_text(user, rules, unsubscribe)}\n"
    # Headers aren't folded or encoded below the 998-character limit, so the unsubscribe link
    # stays readable to mail clients.
    email = EmailMessage(policy=SEND_POLICY)
    email["From"] = formataddr((one_line(rules.footer.name) or one_line(user.name), sender))
    email["To"] = formataddr((one_line(candidate.name), candidate.email))
    email["Subject"] = one_line(message.subject or "")
    email["Date"] = format_datetime(at or datetime.now(UTC))
    email["Message-ID"] = header_id(message.id, sender)
    if in_reply_to:
        email["In-Reply-To"] = one_line(in_reply_to)
        refs = [header_id(replying_to.id, sender)] if replying_to is not None else []
        email["References"] = " ".join([*refs, one_line(in_reply_to)])
    elif replying_to is not None:
        parent = header_id(replying_to.id, sender)
        email["In-Reply-To"] = parent
        email["References"] = parent
    email["List-Unsubscribe"] = f"<{unsubscribe}>"
    email["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    email.set_content(text)
    return Rendered(email=email, text=text, unsubscribe=unsubscribe)


async def thread_parent(session: AsyncSession, message: Message) -> Message | None:
    """The latest email already sent to the same candidate, which a follow-up threads under."""
    assert message.candidate_id is not None
    return await session.scalar(
        select(Message)
        .where(
            Message.candidate_id == message.candidate_id,
            Message.channel == "email",
            Message.speaker != "candidate",
            Message.status == "sent",
            Message.id != message.id,
        )
        .order_by(Message.sent_at.desc())
        .limit(1)
    )
