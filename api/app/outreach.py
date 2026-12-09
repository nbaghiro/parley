"""Outreach shared by the Writer, the draft card and sending (`.docs/data-model.md` sections
2.6 and 4.3).

- **The sequence** is the effective rules' `sequence`. Each outbound message has a `key` that
  makes it exactly-once: `step:0` is the intro, `step:2` the second follow-up, and
  `answer:{inbound id}` the answer to a reply. A retried draft finds the existing row.
- **Email status** lives on the person (`email_status`, `email_checked_at`). Cards show
  `missing` without an address and `found` for one that hasn't been checked.
- **Finding and verifying** a work address, through Findymail and MillionVerifier.
- **The email as sent**: the body, then the recruiter's footer with their postal address
  (CAN-SPAM) and an unsubscribe link, with `List-Unsubscribe` headers for one-click
  unsubscribe (RFC 8058). The unsubscribe link is signed, so it can't be forged.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.utils import format_datetime, formataddr
from typing import Literal

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crypto
from app.providers.findymail import EmailFinder
from app.providers.millionverifier import EmailVerifier, Verification
from app.settings import get_settings
from app.shapes import Rules, Step
from app.tables import Candidate, Message, Person, User

EmailStatus = Literal["missing", "found", "verified", "risky", "invalid"]
# Messages that haven't gone and are still the recruiter's (or the workflow's) to act on.
PENDING = ("draft", "approved", "failed")
# A verification older than this is done again before a send.
VERIFY_MAX_AGE = timedelta(days=30)
STEP_PREFIX = "step:"
ANSWER_PREFIX = "answer:"


def step_key(number: int) -> str:
    return f"{STEP_PREFIX}{number}"


def answer_key(reply_id: uuid.UUID) -> str:
    return f"{ANSWER_PREFIX}{reply_id}"


def step_number(key: str | None) -> int | None:
    if key and key.startswith(STEP_PREFIX):
        try:
            return int(key[len(STEP_PREFIX) :])
        except ValueError:
            return None
    return None


# The short note confirming an opt-out, keyed by the reply that asked for it.
CONFIRM_PREFIX = "confirm:"


def confirm_key(reply_id: uuid.UUID) -> str:
    return f"{CONFIRM_PREFIX}{reply_id}"


def answer_reply_id(key: str | None) -> uuid.UUID | None:
    """The reply an answer or an opt-out confirmation responds to, so it threads under it."""
    for prefix in (ANSWER_PREFIX, CONFIRM_PREFIX):
        if key and key.startswith(prefix):
            try:
                return uuid.UUID(key[len(prefix) :])
            except ValueError:
                return None
    return None


def is_answer(message: Message) -> bool:
    return bool(message.key and message.key.startswith(ANSWER_PREFIX))


def is_confirmation(message: Message) -> bool:
    return bool(message.key and message.key.startswith(CONFIRM_PREFIX))


# The note telling someone mid-conversation that the search closed, sent when the recruiter
# accepts the closing-note suggestion.
CLOSING_KEY = "closing"


def is_closing(message: Message) -> bool:
    return message.key == CLOSING_KEY


def is_final_note(message: Message) -> bool:
    """A fixed note that goes after Parley stopped working with the person."""
    return is_confirmation(message) or is_closing(message)


def steps_only() -> ColumnElement[bool]:
    return Message.key.like(f"{STEP_PREFIX}%")


async def sent_steps(session: AsyncSession, candidate_id: uuid.UUID) -> int:
    """How many sequence steps have gone to the candidate."""
    found = await session.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.candidate_id == candidate_id,
            Message.direction == "out",
            steps_only(),
            Message.status == "sent",
        )
    )
    return int(found or 0)


async def first_sent_at(session: AsyncSession, candidate_id: uuid.UUID) -> datetime | None:
    return await session.scalar(
        select(func.min(Message.sent_at)).where(
            Message.candidate_id == candidate_id,
            Message.direction == "out",
            steps_only(),
            Message.status == "sent",
        )
    )


async def pending_for(session: AsyncSession, candidate_id: uuid.UUID) -> Message | None:
    """A sequence message to the candidate that hasn't gone yet."""
    return await session.scalar(
        select(Message)
        .where(
            Message.candidate_id == candidate_id,
            Message.direction == "out",
            steps_only(),
            Message.status.in_((*PENDING, "sending")),
        )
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


def sequence_day(days: int) -> timedelta:
    """A sequence's day offset on the product's clock: `TIME_SCALE` shortens it."""
    return timedelta(days=days) / get_settings().time_scale


def step_info(sequence: list[Step], number: int) -> StepInfo | None:
    """The sequence step `number` (0 is the intro), or None past the end of the sequence."""
    if number < 0 or number >= len(sequence):
        return None
    step = sequence[number]
    label = step.label.strip() or ("Intro" if number == 0 else "Follow-up")
    return StepInfo(number, len(sequence), step.day, step.channel, label)


def label_of(message: Message, sequence: list[Step]) -> str:
    if is_answer(message):
        return "Answer"
    if is_confirmation(message):
        return "Opt-out confirmation"
    if is_closing(message):
        return "Closing note"
    number = step_number(message.key)
    info = step_info(sequence, number) if number is not None else None
    if info is not None:
        return info.label
    return "Intro" if number == 0 else "Follow-up"


async def due_for(
    session: AsyncSession, candidate_id: uuid.UUID, step: StepInfo, now: datetime | None = None
) -> datetime:
    """When a step should go: now for the intro, and the step's day counted from the intro
    for a follow-up (or now, when that's already passed)."""
    at = now or datetime.now(UTC)
    if step.number == 0:
        return at
    first = await first_sent_at(session, candidate_id)
    if first is None:
        return at
    return max(at, first + sequence_day(step.day))


# --- email status ----------------------------------------------------------------------------


def email_status(person: Person) -> EmailStatus:
    if not person.email:
        return "missing"
    if person.email_status == "unknown":
        return "found"
    status: EmailStatus = person.email_status  # type: ignore[assignment]
    return status


def needs_verifying(person: Person, now: datetime) -> bool:
    """The address hasn't been checked, or the last check is older than 30 days."""
    return person.email_checked_at is None or now - person.email_checked_at > VERIFY_MAX_AGE


async def find_email(session: AsyncSession, person: Person, finder: EmailFinder) -> str | None:
    """Look for the person's work address and store it. Returns it, or None when nobody was
    found or the address already belongs to another of the recruiter's people. Raises
    `ProviderError` when the finder fails."""
    company = str(person.profile.get("company", ""))
    found = await finder.find(name=person.name, company=company, linkedin=person.linkedin)
    if found is None:
        return None
    taken = await session.scalar(
        select(Person.id).where(
            Person.user_id == person.user_id,
            Person.id != person.id,
            Person.email == found.email,
        )
    )
    if taken is not None:
        return None
    person.email = found.email
    person.email_status = "unknown"
    person.email_checked_at = None
    await session.flush()
    return found.email


async def verify_email(
    person: Person, verifier: EmailVerifier, now: datetime | None = None
) -> Verification:
    """Check the person's address and store the result. Raises `ProviderError` when the
    verifier fails."""
    assert person.email
    verification = await verifier.verify(person.email)
    person.email_status = verification.result
    person.email_checked_at = now or datetime.now(UTC)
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
    """The RFC 2822 Message-ID Parley gives a message, so a follow-up can reply to it, and a
    send that stopped half way can be found in the Sent folder."""
    domain = sender.rsplit("@", 1)[-1] if "@" in sender else "parley.local"
    return f"<parley-{message_id}@{domain}>"


SEND_POLICY = policy.SMTP.clone(max_line_length=998)


def one_line(value: str) -> str:
    """A header value on one line: any run of whitespace, line breaks included, becomes a
    single space."""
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
    person: Person,
    message: Message,
    replying_to: Message | None = None,
    at: datetime | None = None,
    in_reply_to: str | None = None,
) -> Rendered:
    """The email exactly as Gmail is given it. `in_reply_to` is the Message-ID of the
    person's email an answer replies to; without it a follow-up replies to `replying_to`."""
    assert person.email
    unsubscribe = unsubscribe_url(user.id, candidate.id, person.email)
    text = f"{message.body.strip()}\n\n{footer_text(user, rules, unsubscribe)}\n"
    to = formataddr((one_line(person.name), person.email))
    redirect = get_settings().send_redirect.strip()
    if redirect:
        # Local testing (SEND_REDIRECT): the email goes to the tester, saying who it was for.
        text = f"[Local test: Parley would have sent this to {to}]\n\n{text}"
        to = formataddr((f"{one_line(person.name)} (test)", redirect))
    email = EmailMessage(policy=SEND_POLICY)
    email["From"] = formataddr((one_line(rules.footer.name) or one_line(user.name), sender))
    email["To"] = to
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
    return await session.scalar(
        select(Message)
        .where(
            Message.candidate_id == message.candidate_id,
            Message.channel == "email",
            Message.direction == "out",
            Message.status == "sent",
            Message.id != message.id,
        )
        .order_by(Message.sent_at.desc())
        .limit(1)
    )
