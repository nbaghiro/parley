"""The nine tables from `.docs/data-model.md` section 2, as SQLAlchemy models.

The migration in `migrations/versions/` is the source of truth for the database; these models
mirror it column for column, and `tests/integration/test_schema.py` fails if the two drift.
Ids come from Postgres 18's built-in `uuidv7()`, so they sort by creation time.

JSON columns hold the shapes in `app.shapes`, validated when written through `dump(...)`.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

PLANS = ("trial", "monthly", "annual", "ended")
PROVIDERS = ("gmail", "linkedin", "calendar", "findymail", "millionverifier")
CONNECTION_STATUSES = ("ok", "failed")
SEARCH_STATUSES = ("draft", "running", "paused", "closed")
CLOSED_REASONS = ("filled", "cancelled")
EMAIL_STATUSES = ("unknown", "verified", "risky", "invalid")
DO_NOT_CONTACT = ("opted_out", "bounced", "complained", "by_you")
STAGES = (
    "new",
    "approved",
    "skipped",
    "contacted",
    "replied",
    "interested",
    "declined",
    "handed_off",
)
CHANNELS = ("email", "linkedin")
DIRECTIONS = ("out", "in")
AUTHORS = ("parley", "you")
MESSAGE_STATUSES = ("draft", "approved", "sending", "sent", "failed", "cancelled", "received")
INTENTS = ("interested", "question", "not_now", "decline", "opt_out")
SPEAKERS = ("you", "parley")
TURN_KINDS = ("message", "update", "summary")
DECISION_KINDS = ("person", "message", "reply", "handoff", "proposal")
DECISION_STATUSES = ("open", "resolved", "withdrawn")
ACTORS = ("you", "parley", "system")


def _in(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{v}'" for v in values)
    return f"{column} in ({listed})"


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, server_default=text("uuidv7()"))


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def _owner() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("user.id", ondelete="CASCADE"))


def _at() -> Mapped[datetime | None]:
    return mapped_column(DateTime(timezone=True))


def _json(default: str) -> Any:
    return mapped_column(JSONB, server_default=text(f"'{default}'"))


class User(Base):
    __tablename__ = "user"
    __table_args__ = (CheckConstraint(_in("plan", PLANS), name="plan"),)

    id: Mapped[uuid.UUID] = _id()
    # The Neon Auth user id (the JWT's `sub`).
    auth_id: Mapped[str] = mapped_column(Text, unique=True)
    email: Mapped[str] = mapped_column(CITEXT)
    name: Mapped[str] = mapped_column(Text)
    # A profile photo URL: the one Neon Auth carries (Google's), or a bundled demo photo.
    image: Mapped[str | None] = mapped_column(Text)
    rules: Mapped[dict[str, Any]] = _json("{}")
    # "Pause everything": no sends, no new work.
    paused_at: Mapped[datetime | None] = _at()
    plan: Mapped[str] = mapped_column(Text, server_default=text("'trial'"))
    trial_ends_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now() + interval '14 days'")
    )
    paid_until: Mapped[datetime | None] = _at()
    stripe_customer_id: Mapped[str | None] = mapped_column(Text, unique=True)
    created_at: Mapped[datetime] = _created_at()


class Connection(Base):
    __tablename__ = "connection"
    __table_args__ = (
        UniqueConstraint("user_id", "provider"),
        CheckConstraint(_in("provider", PROVIDERS), name="provider"),
        CheckConstraint(_in("status", CONNECTION_STATUSES), name="status"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    provider: Mapped[str] = mapped_column(Text)
    # The address, profile or key label shown in Settings.
    handle: Mapped[str] = mapped_column(Text)
    # Sealed with `app.crypto.seal`; never returned by the API.
    secret: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(Text, server_default=text("'ok'"))
    # Why it failed, in words for the recruiter.
    failure: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime | None] = _at()
    created_at: Mapped[datetime] = _created_at()


class Search(Base):
    __tablename__ = "search"
    __table_args__ = (
        CheckConstraint(_in("status", SEARCH_STATUSES), name="status"),
        CheckConstraint(_in("closed_reason", CLOSED_REASONS), name="closed_reason"),
        CheckConstraint("(status = 'closed') = (closed_reason is not null)", name="closed"),
        Index("ix_search_user_id_status", "user_id", "status"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"))
    # What the role is.
    brief: Mapped[dict[str, Any]] = _json("{}")
    # How Parley runs it; overrides user.rules.
    rules: Mapped[dict[str, Any]] = _json("{}")
    closed_reason: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = _at()
    closed_at: Mapped[datetime | None] = _at()
    created_at: Mapped[datetime] = _created_at()


class Person(Base):
    __tablename__ = "person"
    __table_args__ = (
        UniqueConstraint("user_id", "email"),
        UniqueConstraint("user_id", "linkedin"),
        CheckConstraint(_in("email_status", EMAIL_STATUSES), name="email_status"),
        CheckConstraint(_in("do_not_contact", DO_NOT_CONTACT), name="do_not_contact"),
        CheckConstraint(
            "(do_not_contact is null) = (do_not_contact_at is null)", name="do_not_contact_at"
        ),
        Index(
            "ix_person_delete_after",
            "delete_after",
            postgresql_where=text("delete_after is not null"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    name: Mapped[str] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(CITEXT)
    email_status: Mapped[str] = mapped_column(Text, server_default=text("'unknown'"))
    email_checked_at: Mapped[datetime | None] = _at()
    # Normalised profile URL.
    linkedin: Mapped[str | None] = mapped_column(Text)
    profile: Mapped[dict[str, Any]] = _json("{}")
    # Where we first learned of them.
    origin: Mapped[dict[str, Any]] = mapped_column(JSONB)
    do_not_contact: Mapped[str | None] = mapped_column(Text)
    do_not_contact_at: Mapped[datetime | None] = _at()
    last_contacted_at: Mapped[datetime | None] = _at()
    # The retention clock; null once they engage.
    delete_after: Mapped[datetime | None] = _at()
    created_at: Mapped[datetime] = _created_at()


class Candidate(Base):
    __tablename__ = "candidate"
    __table_args__ = (
        UniqueConstraint("search_id", "person_id"),
        CheckConstraint("fit between 0 and 100", name="fit"),
        CheckConstraint(_in("stage", STAGES), name="stage"),
        Index("ix_candidate_search_id_stage_fit", "search_id", "stage", text("fit desc")),
        Index("ix_candidate_person_id", "person_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    search_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("search.id", ondelete="CASCADE"))
    person_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("person.id", ondelete="CASCADE"))
    verdicts: Mapped[list[dict[str, Any]]] = _json("[]")
    # Null until scored.
    fit: Mapped[int | None] = mapped_column(SmallInteger)
    # Change only through `app.stage.set_stage`, which writes the activity row with it.
    stage: Mapped[str] = mapped_column(Text, server_default=text("'new'"))
    # A display copy of the candidate workflow's current wait.
    next_step: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    paused_at: Mapped[datetime | None] = _at()
    created_at: Mapped[datetime] = _created_at()


class Message(Base):
    __tablename__ = "message"
    __table_args__ = (
        UniqueConstraint("candidate_id", "key"),
        CheckConstraint(_in("channel", CHANNELS), name="channel"),
        CheckConstraint(_in("direction", DIRECTIONS), name="direction"),
        CheckConstraint(_in("author", AUTHORS), name="author"),
        CheckConstraint(_in("status", MESSAGE_STATUSES), name="status"),
        CheckConstraint(_in("intent", INTENTS), name="intent"),
        CheckConstraint("(direction = 'in') = (status = 'received')", name="received"),
        CheckConstraint("direction = 'in' or intent is null", name="intent_inbound"),
        Index(
            "ix_message_user_id_external_id",
            "user_id",
            "external_id",
            unique=True,
            postgresql_where=text("external_id is not null"),
        ),
        Index(
            "ix_message_user_id_thread_id",
            "user_id",
            "thread_id",
            postgresql_where=text("thread_id is not null"),
        ),
        Index("ix_message_candidate_id_created_at", "candidate_id", "created_at"),
        Index(
            "ix_message_user_id_sent_at",
            "user_id",
            "sent_at",
            postgresql_where=text("direction = 'out' and status = 'sent'"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidate.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(Text)
    direction: Mapped[str] = mapped_column(Text)
    # The message's place in the conversation: `step:0`, `answer:{inbound id}`.
    key: Mapped[str | None] = mapped_column(Text)
    # Outbound only.
    author: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    intent: Mapped[str | None] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, server_default=text("''"))
    # Our Message-ID before sending; Gmail's id after.
    external_id: Mapped[str | None] = mapped_column(Text)
    thread_id: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime | None] = _at()
    # When it was sent, or received.
    sent_at: Mapped[datetime | None] = _at()
    created_at: Mapped[datetime] = _created_at()


class Turn(Base):
    __tablename__ = "turn"
    __table_args__ = (
        CheckConstraint(_in("speaker", SPEAKERS), name="speaker"),
        CheckConstraint(_in("kind", TURN_KINDS), name="kind"),
        Index("ix_turn_user_id_search_id_created_at", "user_id", "search_id", "created_at"),
        Index(
            "ix_turn_user_id_key",
            "user_id",
            "key",
            unique=True,
            postgresql_where=text("key is not null"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    # Null: the Today conversation.
    search_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("search.id", ondelete="CASCADE"))
    speaker: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text, server_default=text("'message'"))
    body: Mapped[str] = mapped_column(Text, server_default=text("''"))
    cards: Mapped[list[dict[str, Any]]] = _json("[]")
    attachments: Mapped[list[dict[str, Any]]] = _json("[]")
    # The agent run that wrote it, for tracing.
    run_id: Mapped[uuid.UUID | None] = mapped_column()
    # Idempotency key for updates, unique per recruiter.
    key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class Decision(Base):
    __tablename__ = "decision"
    __table_args__ = (
        UniqueConstraint("workflow_id", "key"),
        CheckConstraint(_in("kind", DECISION_KINDS), name="kind"),
        CheckConstraint(_in("status", DECISION_STATUSES), name="status"),
        CheckConstraint("(status = 'open') = (resolved_at is null)", name="resolved_at"),
        Index(
            "ix_decision_user_id_created_at",
            "user_id",
            "created_at",
            postgresql_where=text("status = 'open'"),
        ),
        Index(
            "ix_decision_user_id_resolved_at",
            "user_id",
            "resolved_at",
            postgresql_where=text("status = 'resolved'"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    search_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("search.id", ondelete="CASCADE"))
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("candidate.id", ondelete="CASCADE")
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("message.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    # What's being decided.
    payload: Mapped[dict[str, Any]] = _json("{}")
    # What was decided.
    answer: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Who is waiting.
    workflow_id: Mapped[str] = mapped_column(Text)
    # Unique per workflow, so a retry can't ask twice.
    key: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    resolved_at: Mapped[datetime | None] = _at()


class Activity(Base):
    __tablename__ = "activity"
    __table_args__ = (
        CheckConstraint(_in("actor", ACTORS), name="actor"),
        Index("ix_activity_user_id_created_at", "user_id", "created_at"),
        Index(
            "ix_activity_search_id_created_at",
            "search_id",
            "created_at",
            postgresql_where=text("search_id is not null"),
        ),
        Index(
            "ix_activity_candidate_id_created_at",
            "candidate_id",
            "created_at",
            postgresql_where=text("candidate_id is not null"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    search_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("search.id", ondelete="CASCADE"))
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("candidate.id", ondelete="CASCADE")
    )
    actor: Mapped[str] = mapped_column(Text)
    # `noun.past_tense`, for example `message.sent`, `candidate.skipped`, `rubric.changed`.
    verb: Mapped[str] = mapped_column(Text)
    # Details, including tokens and provider credits spent.
    data: Mapped[dict[str, Any]] = _json("{}")
    run_id: Mapped[uuid.UUID | None] = mapped_column()
    created_at: Mapped[datetime] = _created_at()


class InviteRequest(Base):
    """Someone asking to try Parley from the public site, while sign-up is invite-only. Not owned
    by a recruiter: the person has no account yet. Asking again with the same address updates
    the row, so there's one per address."""

    __tablename__ = "invite_request"

    id: Mapped[uuid.UUID] = _id()
    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    name: Mapped[str] = mapped_column(Text)
    company: Mapped[str] = mapped_column(Text, server_default=text("''"))
    # What they hire for, in their words.
    hiring: Mapped[str] = mapped_column(Text, server_default=text("''"))
    # Roughly how many hires in the next six months, one of the form's choices.
    volume: Mapped[str] = mapped_column(Text, server_default=text("''"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = _created_at()
    # When an invite went out (set by hand for now).
    invited_at: Mapped[datetime | None] = _at()
