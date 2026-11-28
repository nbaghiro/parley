"""The seven tables from plan section 4.1, as SQLAlchemy models.

The migration in `migrations/versions/` is the source of truth for the database; these models
mirror it column for column, and `tests/integration/test_schema.py` fails if the two drift.
Ids come from Postgres 18's built-in `uuidv7()`, so they sort by creation time.

JSON columns hold the shapes in `app.shapes`. They are validated when written through the
helpers there; the columns themselves stay plain `jsonb`.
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
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

PROVIDERS = ("gmail", "pdl", "apollo", "findymail", "millionverifier")
CONNECTION_STATUSES = ("ok", "failed")
SEARCH_STATUSES = ("draft", "live", "paused", "closed")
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
CHANNELS = ("chat", "email", "linkedin")
SPEAKERS = ("user", "planner", "sourcer", "writer", "candidate")
MESSAGE_STATUSES = ("draft", "approved", "sent", "failed")
INTENTS = ("interested", "question", "not_now", "decline", "opt_out")
BLOCK_REASONS = ("opt_out", "bounce", "complaint", "manual")


def _in(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{v}'" for v in values)
    return f"{column} in ({listed})"


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, server_default=text("uuidv7()"))


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def _owner() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("user.id", ondelete="CASCADE"))


class User(Base):
    __tablename__ = "user"

    id: Mapped[uuid.UUID] = _id()
    # The Neon Auth user id (the JWT's `sub`). No foreign key: in development the auth users
    # live in Neon while app data stays in the Docker Postgres (plan section 13, M1a).
    auth_id: Mapped[str] = mapped_column(Text, unique=True)
    # Copied from the token on every request, so it follows a change made in Neon Auth.
    email: Mapped[str] = mapped_column(CITEXT)
    name: Mapped[str] = mapped_column(Text)
    rules: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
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
    handle: Mapped[str] = mapped_column(Text)
    # Sealed with `app.crypto.seal`; never returned by the API.
    secret: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(Text, server_default=text("'ok'"))
    created_at: Mapped[datetime] = _created_at()


class Search(Base):
    __tablename__ = "search"
    __table_args__ = (
        CheckConstraint(_in("status", SEARCH_STATUSES), name="status"),
        Index(
            "ix_search_next_source_at",
            "next_source_at",
            postgresql_where=text("status = 'live'"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    title: Mapped[str] = mapped_column(Text)
    brief: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"))
    next_source_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()


class Candidate(Base):
    __tablename__ = "candidate"
    __table_args__ = (
        UniqueConstraint("search_id", "linkedin"),
        UniqueConstraint("search_id", "email"),
        CheckConstraint(_in("stage", STAGES), name="stage"),
        Index("ix_candidate_email", "email"),
        Index("ix_candidate_linkedin", "linkedin"),
    )

    id: Mapped[uuid.UUID] = _id()
    search_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("search.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(CITEXT)
    linkedin: Mapped[str | None] = mapped_column(Text)
    profile: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    origin: Mapped[dict[str, Any]] = mapped_column(JSONB)
    verdicts: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'"))
    # Change only through `app.stage.set_stage`, which writes the log row with it.
    stage: Mapped[str] = mapped_column(Text, server_default=text("'new'"))
    created_at: Mapped[datetime] = _created_at()


class Message(Base):
    __tablename__ = "message"
    __table_args__ = (
        CheckConstraint(_in("channel", CHANNELS), name="channel"),
        CheckConstraint(_in("speaker", SPEAKERS), name="speaker"),
        CheckConstraint(_in("status", MESSAGE_STATUSES), name="status"),
        CheckConstraint(_in("intent", INTENTS), name="intent"),
        Index(
            "ix_message_user_id_external_id",
            "user_id",
            "external_id",
            unique=True,
            postgresql_where=text("external_id is not null"),
        ),
        Index("ix_message_due_at", "due_at", postgresql_where=text("status = 'approved'")),
        Index("ix_message_search_id_created_at", "search_id", "created_at"),
        Index("ix_message_candidate_id_created_at", "candidate_id", "created_at"),
        Index(
            "ix_message_user_id_thread_id",
            "user_id",
            "thread_id",
            postgresql_where=text("thread_id is not null"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    search_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("search.id", ondelete="CASCADE"))
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("candidate.id", ondelete="CASCADE")
    )
    channel: Mapped[str] = mapped_column(Text)
    speaker: Mapped[str] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, server_default=text("''"))
    cards: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'"))
    status: Mapped[str | None] = mapped_column(Text)
    intent: Mapped[str | None] = mapped_column(Text)
    external_id: Mapped[str | None] = mapped_column(Text)
    thread_id: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()


class Log(Base):
    __tablename__ = "log"
    __table_args__ = (
        Index("ix_log_user_id_created_at", "user_id", "created_at"),
        Index("ix_log_subject_created_at", "subject", "created_at"),
        Index("ix_log_run_id", "run_id", postgresql_where=text("run_id is not null")),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    run_id: Mapped[uuid.UUID | None] = mapped_column()
    actor: Mapped[str] = mapped_column(Text)
    verb: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    created_at: Mapped[datetime] = _created_at()


class Block(Base):
    __tablename__ = "block"
    __table_args__ = (
        CheckConstraint(_in("reason", BLOCK_REASONS), name="reason"),
        # One list per recruiter, plus a platform-wide list (user_id null).
        Index(
            "ix_block_user_id_value",
            "user_id",
            "value",
            unique=True,
            postgresql_where=text("user_id is not null"),
        ),
        Index(
            "ix_block_value",
            "value",
            unique=True,
            postgresql_where=text("user_id is null"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    value: Mapped[str] = mapped_column(CITEXT)
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
