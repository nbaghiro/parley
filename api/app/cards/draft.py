"""The `draft` card (plan section 5): one outbound message to a candidate, before and after it
goes.

Ref: `message:<id>`, an email or LinkedIn message Parley wrote. Data: the candidate (id, name,
fit, LinkedIn URL), the channel, the sequence step it is ("Intro", "Follow-up"), the Gmail
address it sends from and the address or profile it goes to, the subject and body, its status
and `due_at`, and `problem`: why it couldn't go as things stand (a send check that wouldn't
pass, or why a send failed), empty when nothing is in the way.

Actions:

- `approve` (email): the draft is approved and `due_at` set to now, or to the step's day for a
  follow-up that's due later. The worker sends it once the send checks pass. Refused, with the
  reason, when a check that doesn't depend on the time would fail (no address, blocked, Gmail
  not connected). A message that failed to send can be approved again.
- `edit {subject?, body?}`: replace the text of a draft, an approved email that hasn't gone, or
  one that failed (which goes back to being a draft). The before and after are logged, since
  the recruiter's edits are what the Writer is measured against.
- `discard`: delete the message that hasn't gone. A `draft.discarded` log row keeps what it
  said, so the card still shows it (status `discarded`) after a reload.
- `copy_open` (LinkedIn): Parley doesn't send on LinkedIn. The web app copies the note and opens
  the profile; this records when (`opened_at`).
- `mark_sent` (LinkedIn): the recruiter sent it themselves. It becomes `sent` and the candidate
  moves to `contacted`, which schedules the next step.

`create` is how the Writer's `draft_message` tool adds one.
"""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import checks, outreach, scoring
from app.cards.base import ActionRefused, Args, BadArgs, CardData, CardNotFound, Ref, key_of
from app.log import subject, write_log
from app.outreach import EmailStatus
from app.shapes import Brief, Rules
from app.stage import set_stage
from app.tables import Candidate, Log, Message, Search, User

TYPE = "draft"
DISCARDED = "draft.discarded"
COPIED = "draft.copied"

Channel = Literal["email", "linkedin"]
DraftStatus = Literal["draft", "approved", "sent", "failed", "discarded"]

SUBJECT_MAX = 200
BODY_MAX = 10_000
# LinkedIn caps a connection request note at 300 characters, and a message in a conversation
# (an answer to someone who replied there) at 8,000.
LINKEDIN_MAX = 300
LINKEDIN_MESSAGE_MAX = 8_000


class DraftCandidate(BaseModel):
    id: str
    name: str
    fit: int | None
    linkedin: str | None
    email_status: EmailStatus


class DraftCard(CardData):
    model_config = ConfigDict(
        json_schema_serialization_defaults_required=True, populate_by_name=True
    )

    type: Literal["draft"] = "draft"
    message_id: str
    search_id: str | None
    candidate: DraftCandidate
    channel: Channel
    # The sequence step's label ("Intro", "Follow-up") and its place (0 is the intro).
    step: str
    step_number: int
    # The Gmail address an email goes from; null for LinkedIn or while Gmail isn't connected.
    from_: str | None = Field(alias="from")
    # The email address or LinkedIn profile it goes to.
    to: str | None
    subject: str
    body: str
    status: DraftStatus
    due_at: datetime | None
    sent_at: datetime | None
    # When the recruiter last copied a LinkedIn note and opened the profile.
    opened_at: datetime | None
    # Why it can't go as things stand, written for the recruiter; empty when nothing's wrong.
    # For a failed message, why it didn't send (or what still stands in the way).
    problem: str
    # What an approved email is waiting on, while the worker holds it: `quiet_hours`,
    # `daily_limit`, `gmail`, `address` (the address couldn't be checked), `schedule`, or
    # `retry` (Gmail didn't answer and is tried again). Null when it isn't held.
    held: str | None
    created_at: datetime
    can_approve: bool
    can_edit: bool
    can_discard: bool
    can_copy_open: bool
    can_mark_sent: bool


def ref_of(message: Message | uuid.UUID) -> str:
    return f"message:{message.id if isinstance(message, Message) else message}"


def _message_id(ref: Ref) -> uuid.UUID:
    if ref.kind != "message":
        raise CardNotFound
    try:
        return uuid.UUID(ref.id)
    except ValueError:
        raise CardNotFound from None


async def _owned(
    session: AsyncSession, user: User, message_id: uuid.UUID
) -> tuple[Message, Candidate, Search] | None:
    found = (
        await session.execute(
            select(Message, Candidate, Search)
            .join(Candidate, Candidate.id == Message.candidate_id)
            .join(Search, Search.id == Candidate.search_id)
            .where(
                Message.id == message_id,
                Message.user_id == user.id,
                Search.user_id == user.id,
                Message.channel.in_(outreach.OUTBOUND_CHANNELS),
                Message.speaker != "candidate",
            )
        )
    ).first()
    return (found[0], found[1], found[2]) if found else None


async def _latest(
    session: AsyncSession, user: User, subj: str, verbs: tuple[str, ...]
) -> Log | None:
    return await session.scalar(
        select(Log)
        .where(Log.user_id == user.id, Log.subject == subj, Log.verb.in_(verbs))
        .order_by(Log.created_at.desc(), Log.id.desc())
        .limit(1)
    )


async def card(session: AsyncSession, user: User, m: Message, c: Candidate, s: Search) -> DraftCard:
    brief = Brief.model_validate(s.brief)
    number = await outreach.step_of(session, m)
    info = outreach.step_info(brief, number)
    label = info.label if info else ("Intro" if number == 0 else "Follow-up")
    if await outreach.is_answer(session, m.id):
        # An answer to the candidate's reply (M5), not a step of the sequence.
        label = "Answer"
    status = await outreach.email_status(session, user.id, c)
    connection = await checks.gmail_connection(session, user) if m.channel == "email" else None
    subj = subject("message", m.id)
    copied = await _latest(session, user, subj, (COPIED,)) if m.channel == "linkedin" else None

    problem = ""
    # What stands in the way right now; a failed message can be approved again once it's clear.
    standing = ""
    if m.status in ("draft", "approved", "failed"):
        standing = await checks.problem(session, message=m, candidate=c, search=s, user=user)
        problem = standing
    if m.status == "failed":
        # Why it didn't send comes first; Approve comes back once nothing stands in the way.
        failed = await _latest(session, user, subj, ("send.failed",))
        reason = str(failed.data.get("reason", "")) if failed else ""
        problem = reason or standing or "This didn't send. Check it and approve it again."
    # Imported here: the send job imports the Writer, whose tools import this module.
    from app.sending import held_by

    held = await held_by(session, m) if m.channel == "email" else None

    closed = s.status == "closed"
    open_ = m.status in ("draft", "failed") and not closed
    pending = (open_ or m.status == "approved") and not closed
    email = m.channel == "email"
    ref = ref_of(m)
    return DraftCard(
        key=key_of(TYPE, ref),
        ref=ref,
        message_id=str(m.id),
        search_id=str(s.id),
        candidate=DraftCandidate(
            id=str(c.id),
            name=c.name,
            fit=scoring.score(c.stage, c.verdicts, brief).fit,
            linkedin=c.linkedin,
            email_status=status,
        ),
        channel=m.channel,
        step=label,
        step_number=number,
        from_=connection.handle if connection else None,
        to=c.email if email else c.linkedin,
        subject=m.subject or "",
        body=m.body,
        status=m.status or "draft",
        due_at=m.due_at,
        sent_at=m.sent_at,
        opened_at=copied.created_at if copied else None,
        problem=problem,
        held=held,
        created_at=m.created_at,
        can_approve=email and open_ and not standing,
        can_edit=pending if email else open_,
        can_discard=pending if email else open_,
        can_copy_open=(not email) and open_ and bool(c.linkedin) and not problem,
        can_mark_sent=(not email) and open_,
    )


def _discarded(ref: Ref, row: Log) -> DraftCard:
    d = row.data
    c = d.get("candidate") or {}
    return DraftCard(
        key=key_of(TYPE, str(ref)),
        ref=str(ref),
        message_id=str(d.get("message_id", ref.id)),
        search_id=d.get("search_id"),
        candidate=DraftCandidate(
            id=str(c.get("id", "")),
            name=str(c.get("name", "")),
            fit=c.get("fit"),
            linkedin=c.get("linkedin"),
            email_status=c.get("email_status", "missing"),
        ),
        channel=d.get("channel", "email"),
        step=str(d.get("step", "")),
        step_number=int(d.get("step_number", 0)),
        from_=d.get("from"),
        to=d.get("to"),
        subject=str(d.get("subject") or ""),
        body=str(d.get("body", "")),
        status="discarded",
        due_at=None,
        sent_at=None,
        opened_at=None,
        problem="",
        held=None,
        created_at=datetime.fromisoformat(d["created_at"])
        if d.get("created_at")
        else row.created_at,
        can_approve=False,
        can_edit=False,
        can_discard=False,
        can_copy_open=False,
        can_mark_sent=False,
    )


async def load(session: AsyncSession, user: User, ref: Ref) -> DraftCard:
    message_id = _message_id(ref)
    found = await _owned(session, user, message_id)
    if found is not None:
        return await card(session, user, *found)
    gone = await _latest(session, user, subject("message", message_id), (DISCARDED,))
    if gone is None:
        raise CardNotFound
    return _discarded(Ref("message", str(message_id)), gone)


async def _get(session: AsyncSession, user: User, ref: Ref) -> tuple[Message, Candidate, Search]:
    message_id = _message_id(ref)
    found = await _owned(session, user, message_id)
    if found is None:
        if await _latest(session, user, subject("message", message_id), (DISCARDED,)):
            raise ActionRefused("This draft was discarded.")
        raise CardNotFound
    # Hold the row, so the worker can't send it while it's being changed.
    await session.refresh(found[0], with_for_update=True)
    return found


def _first(name: str) -> str:
    return name.split()[0] if name.split() else name


# --- creating one ----------------------------------------------------------------------------


def check_text(
    channel: str, subject_line: str, body: str, *, note: bool = True
) -> tuple[str | None, str]:
    """The subject and body, trimmed, or `BadArgs` saying what's wrong. On LinkedIn, `note` is a
    first note (300 characters); an answer in a conversation already going is a message."""
    body = body.strip()
    if not body:
        raise BadArgs("The message is empty. Write something or discard the draft.")
    if channel == "linkedin":
        if note and len(body) > LINKEDIN_MAX:
            raise BadArgs(
                f"LinkedIn notes are limited to {LINKEDIN_MAX} characters. This one has "
                f"{len(body)}."
            )
        if len(body) > LINKEDIN_MESSAGE_MAX:
            raise BadArgs(
                f"LinkedIn messages are limited to {LINKEDIN_MESSAGE_MAX:,} characters. This one "
                f"has {len(body):,}."
            )
        return None, body
    # A subject is one header line: a newline or tab in it (from the Writer or an edit) is
    # folded to a single space, since a line break can't go in an email header.
    subject_line = " ".join(subject_line.split())
    if not subject_line:
        raise BadArgs("Add a subject line.")
    if len(subject_line) > SUBJECT_MAX:
        raise BadArgs(f"Keep the subject under {SUBJECT_MAX} characters.")
    if len(body) > BODY_MAX:
        raise BadArgs("This message is too long to send. Shorten it.")
    return subject_line, body


async def create(
    session: AsyncSession,
    user: User,
    search: Search,
    candidate: Candidate,
    *,
    channel: Channel,
    subject_line: str,
    body: str,
    actor: str,
    run_id: uuid.UUID | None = None,
) -> Message:
    """Add the next message in the candidate's sequence as a draft. Under `intro_only`, a
    follow-up email is approved straight away for its day. Raises `ActionRefused` or `BadArgs`
    with a reason."""
    if search.status != "live":
        raise ActionRefused("The search isn't running, so Parley doesn't write to anyone for it.")
    # The stage as it is now, locked until this commits: a Writer run loads the candidate when it
    # starts, and the recruiter may have moved them back (or declined them) since. A move that
    # commits first is seen here; one that comes after waits, then discards this draft.
    await session.flush()
    await session.refresh(candidate, with_for_update=True)
    if candidate.stage not in checks.SENDABLE_STAGES:
        words = checks.STAGE_WORDS.get(candidate.stage, candidate.stage)
        raise ActionRefused(f"{candidate.name} is {words}, so Parley won't write to them.")
    if await outreach.pending_for(session, candidate.id) is not None:
        raise ActionRefused(f"There's already a message to {candidate.name} waiting to go.")
    brief = Brief.model_validate(search.brief)
    number = await outreach.sent_count(session, candidate.id)
    info = outreach.step_info(brief, number)
    if info is None:
        raise ActionRefused(f"Every step of the sequence has gone to {candidate.name}.")
    if channel == "email":
        if not candidate.email:
            raise ActionRefused(f"There's no work email for {_first(candidate.name)}.")
        if await outreach.email_status(session, user.id, candidate) == "invalid":
            raise ActionRefused(f"{candidate.email} didn't pass verification.")
    elif not candidate.linkedin:
        raise ActionRefused(f"There's no LinkedIn profile for {_first(candidate.name)}.")
    if number > 0 and channel == "email" and not subject_line.strip():
        parent = await session.scalar(
            select(Message.subject)
            .where(*outreach.outbound(candidate.id), Message.channel == "email")
            .where(Message.status == "sent", Message.subject.is_not(None))
            .order_by(Message.sent_at)
            .limit(1)
        )
        if parent:
            subject_line = parent if parent.lower().startswith("re:") else f"Re: {parent}"
    subject_text, body_text = check_text(channel, subject_line, body)
    rules = Rules.model_validate(user.rules)
    auto = rules.approval == "intro_only" and number > 0 and channel == "email"
    message = Message(
        user_id=user.id,
        search_id=search.id,
        candidate_id=candidate.id,
        channel=channel,
        speaker="writer",
        subject=subject_text,
        body=body_text,
        status="approved" if auto else "draft",
        due_at=await outreach.due_for(session, candidate.id, info),
    )
    session.add(message)
    await session.flush()
    await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb="draft.written",
        subject=subject("message", message.id),
        run_id=run_id,
        data={
            "candidate_id": str(candidate.id),
            "search_id": str(search.id),
            "channel": channel,
            "step": number,
            "status": message.status,
        },
    )
    return message


async def discard_message(
    session: AsyncSession,
    user: User,
    m: Message,
    c: Candidate,
    s: Search,
    *,
    actor: str,
    why: str,
) -> DraftCard:
    """Delete a message that hasn't gone, keeping what it said in the log. Returns the card as
    it now reads."""
    before = await card(session, user, m, c, s)
    data: dict[str, Any] = before.model_dump(mode="json", by_alias=True)
    keep = {
        k: data[k]
        for k in (
            "message_id",
            "search_id",
            "candidate",
            "channel",
            "step",
            "step_number",
            "from",
            "to",
            "subject",
            "body",
            "created_at",
        )
    }
    row = await write_log(
        session,
        user_id=user.id,
        actor=actor,
        verb=DISCARDED,
        subject=subject("message", m.id),
        data={**keep, "status": m.status, "why": why},
    )
    await session.delete(m)
    await session.flush()
    return _discarded(Ref("message", str(m.id)), row)


# --- actions ---------------------------------------------------------------------------------


async def approve(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    m, c, s = await _get(session, user, ref)
    if m.channel != "email":
        raise ActionRefused(
            "Parley doesn't send on LinkedIn. Copy the note, send it there, then mark it sent."
        )
    if m.status == "approved":
        return
    if m.status not in ("draft", "failed"):
        raise ActionRefused("This message has already gone.")
    reason = await checks.problem(session, message=m, candidate=c, search=s, user=user)
    if reason:
        raise ActionRefused(reason)
    before = m.status
    m.status = "approved"
    # Now for the intro, the step's day for a follow-up. Worked out afresh rather than kept, so
    # a failed send that was held off for a while goes as soon as it's approved again.
    info = None
    if not await outreach.is_answer(session, m.id):
        info = outreach.step_info(Brief.model_validate(s.brief), await outreach.step_of(session, m))
    m.due_at = await outreach.due_for(session, c.id, info) if info else datetime.now(UTC)
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="draft.approved",
        subject=subject("message", m.id),
        data={"candidate_id": str(c.id), "search_id": str(s.id), "from": before},
    )


async def edit(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    m, c, s = await _get(session, user, ref)
    if "body" not in args and "subject" not in args:
        raise BadArgs("Send the new body, the new subject, or both.")
    allowed = ("draft", "approved", "failed") if m.channel == "email" else ("draft", "failed")
    if s.status == "closed":
        raise ActionRefused("This search is closed, so its messages can't change.")
    if m.status not in allowed:
        raise ActionRefused(
            "This message has already gone." if m.status == "sent" else "This can't be edited."
        )
    new_subject = str(args.get("subject", m.subject or ""))
    new_body = str(args.get("body", m.body))
    answer = await outreach.is_answer(session, m.id)
    subject_text, body_text = check_text(m.channel, new_subject, new_body, note=not answer)
    before = {"subject": m.subject, "body": m.body}
    m.subject, m.body = subject_text, body_text
    if m.status == "failed":
        m.status = "draft"
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="draft.edited",
        subject=subject("message", m.id),
        data={
            "candidate_id": str(c.id),
            "search_id": str(s.id),
            "before": before,
            "after": {"subject": m.subject, "body": m.body},
        },
    )


async def discard(session: AsyncSession, user: User, ref: Ref, args: Args) -> DraftCard:
    m, c, s = await _get(session, user, ref)
    if m.status == "sent":
        raise ActionRefused("This message has already gone, so it can't be discarded.")
    if s.status == "closed":
        raise ActionRefused("This search is closed, so its messages can't change.")
    return await discard_message(session, user, m, c, s, actor="user", why="Discarded")


async def copy_open(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    m, c, s = await _get(session, user, ref)
    if m.channel != "linkedin":
        raise ActionRefused("Only a LinkedIn note is copied and opened.")
    if m.status not in ("draft", "failed"):
        raise ActionRefused("This note is already marked sent.")
    if not c.linkedin:
        raise ActionRefused(f"There's no LinkedIn profile for {_first(c.name)}.")
    reason = await checks.problem(session, message=m, candidate=c, search=s, user=user)
    if reason:
        raise ActionRefused(reason)
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb=COPIED,
        subject=subject("message", m.id),
        data={"candidate_id": str(c.id), "search_id": str(s.id)},
    )


async def mark_sent(session: AsyncSession, user: User, ref: Ref, args: Args) -> None:
    m, c, s = await _get(session, user, ref)
    if m.channel != "linkedin":
        raise ActionRefused("Emails are sent by Parley once you approve them.")
    if m.status == "sent":
        return
    if m.status not in ("draft", "failed"):
        raise ActionRefused("This note can't be marked sent.")
    answer = await outreach.is_answer(session, m.id)
    if c.stage not in (checks.ANSWERABLE_STAGES if answer else checks.SENDABLE_STAGES):
        words = checks.STAGE_WORDS.get(c.stage, c.stage)
        raise ActionRefused(f"{c.name} is {words}, so this can't be marked sent.")
    now = datetime.now(UTC)
    m.status = "sent"
    m.sent_at = now
    await write_log(
        session,
        user_id=user.id,
        actor="user",
        verb="message.sent",
        subject=subject("message", m.id),
        data={
            "candidate_id": str(c.id),
            "search_id": str(s.id),
            "channel": "linkedin",
            "by": "recruiter",
        },
    )
    if c.stage == "approved":
        await set_stage(session, c, "contacted", actor="user", why="Sent a LinkedIn note")


ACTIONS = {
    "approve": approve,
    "edit": edit,
    "discard": discard,
    "copy_open": copy_open,
    "mark_sent": mark_sent,
}
