"""The ten tables from `.docs/data-model.md` section 2, as SQLAlchemy models.

The migration in `migrations/versions/` is the source of truth for the database; these models
mirror it column for column, and `tests/integration/test_schema.py` fails if the two drift.
Ids come from Postgres 18's built-in `uuidv7()`, so they sort by creation time.

Each enum column's values are a `Literal` here (or in `app.shapes`), and its check constraint is
built from the same `Literal`. JSON columns holding a shape from `app.shapes` are `Shaped`: they
validate what's written and read back the model, so rows can't hold a shape the code doesn't
expect. Free-form JSON (`decision.payload` and `answer`, `activity.data`) is `Json`.
"""

import uuid
from datetime import datetime
from typing import Literal, get_args

from pydantic import JsonValue, TypeAdapter
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Dialect,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from app.db import Base
from app.shapes import (
    Attachment,
    Brief,
    By,
    CardRef,
    Channel,
    DecisionKind,
    Intent,
    NextStep,
    Origin,
    Profile,
    Rules,
    SearchRules,
    Verdict,
)

Plan = Literal["trial", "monthly", "annual", "ended"]
# Who turned on "Pause everything": the recruiter, or billing when the trial or plan ended.
PausedBy = Literal["you", "billing"]
Provider = Literal["gmail", "linkedin", "calendar", "findymail", "millionverifier"]
ConnectionStatus = Literal["ok", "failed"]
SearchStatus = Literal["draft", "running", "paused", "closed"]
ClosedReason = Literal["filled", "cancelled"]
EmailStatus = Literal["unknown", "verified", "risky", "invalid"]
EmailKind = Literal["personal", "work"]
# Where an address came from: how the person was imported or found, or the email finder.
EmailSource = Literal["paste", "pdf", "export", "pdl", "findymail", "you"]
DoNotContact = Literal["opted_out", "bounced", "complained", "by_you"]
Stage = Literal[
    "new",
    "approved",
    "skipped",
    "contacted",
    "replied",
    "interested",
    "declined",
    "bounced",
    "handed_off",
]
Direction = Literal["out", "in"]
MessageStatus = Literal["draft", "approved", "sending", "sent", "failed", "cancelled", "received"]
TurnKind = Literal["message", "update", "summary"]
DecisionStatus = Literal["open", "resolved", "withdrawn"]
Actor = Literal["you", "parley", "system"]

STAGES: tuple[Stage, ...] = get_args(Stage)

Json = dict[str, JsonValue]


class Shaped[T](TypeDecorator[T]):
    """A `jsonb` column holding `T`: validated when written, read back as `T`.

    `exclude_none` stores only the keys that are set (`search.rules` holds overrides only).
    """

    impl = JSONB
    cache_ok = True

    def __init__(
        self, shape: TypeAdapter[T], *, none_as_null: bool = False, exclude_none: bool = False
    ) -> None:
        super().__init__(none_as_null=none_as_null)
        self.shape = shape
        self.exclude_none = exclude_none

    def process_bind_param(self, value: T | None, dialect: Dialect) -> JsonValue:
        if value is None:
            return None
        valid = self.shape.validate_python(value)
        dumped: JsonValue = self.shape.dump_python(
            valid, mode="json", by_alias=True, exclude_none=self.exclude_none
        )
        return dumped

    def process_result_value(self, value: object, dialect: Dialect) -> T | None:
        return None if value is None else self.shape.validate_python(value)


def _in(column: str, values: object) -> str:
    listed = ", ".join(f"'{v}'" for v in get_args(values))
    return f"{column} in ({listed})"


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, server_default=text("uuidv7()"))


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def _owner() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("user.id", ondelete="CASCADE"))


def _at() -> Mapped[datetime | None]:
    return mapped_column(DateTime(timezone=True))


def _shaped[T](shape: TypeAdapter[T], default: str, *, exclude_none: bool = False) -> Mapped[T]:
    return mapped_column(
        Shaped(shape, exclude_none=exclude_none), server_default=text(f"'{default}'")
    )


class User(Base):
    __tablename__ = "user"
    __table_args__ = (
        CheckConstraint(_in("plan", Plan), name="plan"),
        CheckConstraint(_in("paused_by", PausedBy), name="paused_by"),
    )

    id: Mapped[uuid.UUID] = _id()
    # The Neon Auth user id (the JWT's `sub`).
    auth_id: Mapped[str] = mapped_column(Text, unique=True)
    email: Mapped[str] = mapped_column(CITEXT)
    name: Mapped[str] = mapped_column(Text)
    # A profile photo URL: the one Neon Auth carries (Google's), or a bundled demo photo.
    image: Mapped[str | None] = mapped_column(Text)
    rules: Mapped[Rules] = _shaped(TypeAdapter(Rules), "{}")
    # "Pause everything": no sends, no new work.
    paused_at: Mapped[datetime | None] = _at()
    paused_by: Mapped[PausedBy | None] = mapped_column(Text)
    plan: Mapped[Plan] = mapped_column(Text, server_default=text("'trial'"))
    trial_ends_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now() + interval '14 days'")
    )
    # The end of the period Stripe says is paid for (or the trial it kept, `app.billing`).
    paid_until: Mapped[datetime | None] = _at()
    stripe_customer_id: Mapped[str | None] = mapped_column(Text, unique=True)
    # The subscription the plan comes from, and its Stripe status (`active`, `past_due`, ...).
    stripe_subscription_id: Mapped[str | None] = mapped_column(Text, unique=True)
    subscription_status: Mapped[str | None] = mapped_column(Text)
    # When a cancelled plan stops: the end of the period already paid for.
    cancels_at: Mapped[datetime | None] = _at()
    # The most recent refund of a payment for the plan, and all refunded of that payment, in
    # cents.
    refunded_at: Mapped[datetime | None] = _at()
    refunded_amount: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _created_at()

    def plan_ended(self, now: datetime) -> bool:
        """The trial ran out without a plan, or the plan ended (`app.billing`). True from the
        trial's last moment, before the pass that records it has run."""
        return self.plan == "ended" or (self.plan == "trial" and self.trial_ends_at <= now)


class Connection(Base):
    __tablename__ = "connection"
    __table_args__ = (
        UniqueConstraint("user_id", "provider"),
        CheckConstraint(_in("provider", Provider), name="provider"),
        CheckConstraint(_in("status", ConnectionStatus), name="status"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    provider: Mapped[Provider] = mapped_column(Text)
    # The address, profile or key label shown in Settings.
    handle: Mapped[str] = mapped_column(Text)
    # Sealed with `app.crypto.seal`; never returned by the API.
    secret: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[ConnectionStatus] = mapped_column(Text, server_default=text("'ok'"))
    # Why it failed, in words for the recruiter.
    failure: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime | None] = _at()
    created_at: Mapped[datetime] = _created_at()


class Search(Base):
    __tablename__ = "search"
    __table_args__ = (
        CheckConstraint(_in("status", SearchStatus), name="status"),
        CheckConstraint(_in("closed_reason", ClosedReason), name="closed_reason"),
        CheckConstraint("(status = 'closed') = (closed_reason is not null)", name="closed"),
        Index("ix_search_user_id_status", "user_id", "status"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[SearchStatus] = mapped_column(Text, server_default=text("'draft'"))
    # What the role is.
    brief: Mapped[Brief] = _shaped(TypeAdapter(Brief), "{}")
    # How Parley runs it; overrides user.rules.
    rules: Mapped[SearchRules] = _shaped(TypeAdapter(SearchRules), "{}", exclude_none=True)
    closed_reason: Mapped[ClosedReason | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = _at()
    closed_at: Mapped[datetime | None] = _at()
    created_at: Mapped[datetime] = _created_at()


class Person(Base):
    __tablename__ = "person"
    __table_args__ = (
        UniqueConstraint("user_id", "linkedin"),
        CheckConstraint(_in("do_not_contact", DoNotContact), name="do_not_contact"),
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
    # Every address Parley holds for them, loaded with the person (`app.addresses`).
    emails: Mapped[list["PersonEmail"]] = relationship(
        lazy="selectin",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by=lambda: (PersonEmail.created_at, PersonEmail.id),
    )
    # Normalised profile URL.
    linkedin: Mapped[str | None] = mapped_column(Text)
    profile: Mapped[Profile] = _shaped(TypeAdapter(Profile), "{}")
    # Where we first learned of them.
    origin: Mapped[Origin] = mapped_column(Shaped(TypeAdapter(Origin)))
    do_not_contact: Mapped[DoNotContact | None] = mapped_column(Text)
    do_not_contact_at: Mapped[datetime | None] = _at()
    last_contacted_at: Mapped[datetime | None] = _at()
    # The retention clock; null once they engage.
    delete_after: Mapped[datetime | None] = _at()
    created_at: Mapped[datetime] = _created_at()


@event.listens_for(Person, "init")
def _no_emails_yet(target: Person, args: tuple[object, ...], kwargs: dict[str, object]) -> None:
    """A new person starts with no addresses loaded, so adding one never reads the database."""
    kwargs.setdefault("emails", [])


class PersonEmail(Base):
    """One of a person's email addresses, unique per recruiter, with its own verification."""

    __tablename__ = "person_email"
    __table_args__ = (
        UniqueConstraint("user_id", "email"),
        CheckConstraint(_in("kind", EmailKind), name="kind"),
        CheckConstraint(_in("source", EmailSource), name="source"),
        CheckConstraint(_in("status", EmailStatus), name="status"),
        Index("ix_person_email_person_id", "person_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    person_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("person.id", ondelete="CASCADE"))
    email: Mapped[str] = mapped_column(CITEXT)
    kind: Mapped[EmailKind] = mapped_column(Text)
    source: Mapped[EmailSource] = mapped_column(Text)
    status: Mapped[EmailStatus] = mapped_column(Text, server_default=text("'unknown'"))
    checked_at: Mapped[datetime | None] = _at()
    created_at: Mapped[datetime] = _created_at()


class Candidate(Base):
    __tablename__ = "candidate"
    __table_args__ = (
        UniqueConstraint("search_id", "person_id"),
        CheckConstraint("fit between 0 and 100", name="fit"),
        CheckConstraint(_in("stage", Stage), name="stage"),
        Index("ix_candidate_search_id_stage_fit", "search_id", "stage", text("fit desc")),
        Index("ix_candidate_person_id", "person_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _owner()
    search_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("search.id", ondelete="CASCADE"))
    person_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("person.id", ondelete="CASCADE"))
    verdicts: Mapped[list[Verdict]] = _shaped(TypeAdapter(list[Verdict]), "[]")
    # Null until scored.
    fit: Mapped[int | None] = mapped_column(SmallInteger)
    # Change only through `app.stage.set_stage`, which writes the activity row with it.
    stage: Mapped[Stage] = mapped_column(Text, server_default=text("'new'"))
    # A display copy of the candidate workflow's current wait.
    next_step: Mapped[NextStep | None] = mapped_column(
        Shaped(TypeAdapter(NextStep), none_as_null=True)
    )
    paused_at: Mapped[datetime | None] = _at()
    created_at: Mapped[datetime] = _created_at()


class Message(Base):
    __tablename__ = "message"
    __table_args__ = (
        UniqueConstraint("candidate_id", "key"),
        CheckConstraint(_in("channel", Channel), name="channel"),
        CheckConstraint(_in("direction", Direction), name="direction"),
        CheckConstraint(_in("author", By), name="author"),
        CheckConstraint(_in("status", MessageStatus), name="status"),
        CheckConstraint(_in("intent", Intent), name="intent"),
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
        # Reconcile's hourly look for replies nobody read and final notes nobody sent.
        Index(
            "ix_message_unread",
            "candidate_id",
            postgresql_where=text("direction = 'in' and intent is null"),
        ),
        Index("ix_message_approved", "candidate_id", postgresql_where=text("status = 'approved'")),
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
    channel: Mapped[Channel] = mapped_column(Text)
    direction: Mapped[Direction] = mapped_column(Text)
    # The message's place in the conversation: `step:0`, `answer:{inbound id}`.
    key: Mapped[str | None] = mapped_column(Text)
    # Outbound only.
    author: Mapped[By | None] = mapped_column(Text)
    status: Mapped[MessageStatus] = mapped_column(Text)
    intent: Mapped[Intent | None] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, server_default=text("''"))
    # While sending, our Message-ID and sending address (`sending.attempt_id`); then Gmail's id.
    external_id: Mapped[str | None] = mapped_column(Text)
    thread_id: Mapped[str | None] = mapped_column(Text)
    # Email: the Gmail mailbox it was sent from or arrived in. A Gmail thread id means something
    # only in its own mailbox.
    mailbox: Mapped[str | None] = mapped_column(CITEXT)
    # Outbound email: the address it goes to, fixed when the send starts.
    address: Mapped[str | None] = mapped_column(CITEXT)
    due_at: Mapped[datetime | None] = _at()
    # When it was sent, or received.
    sent_at: Mapped[datetime | None] = _at()
    # Inbound email: its own Message-ID, which an answer to it names in In-Reply-To.
    rfc_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class Turn(Base):
    __tablename__ = "turn"
    __table_args__ = (
        CheckConstraint(_in("speaker", By), name="speaker"),
        CheckConstraint(_in("kind", TurnKind), name="kind"),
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
    speaker: Mapped[By] = mapped_column(Text)
    kind: Mapped[TurnKind] = mapped_column(Text, server_default=text("'message'"))
    body: Mapped[str] = mapped_column(Text, server_default=text("''"))
    cards: Mapped[list[CardRef]] = _shaped(TypeAdapter(list[CardRef]), "[]")
    attachments: Mapped[list[Attachment]] = _shaped(TypeAdapter(list[Attachment]), "[]")
    # The agent run that wrote it, for tracing.
    run_id: Mapped[uuid.UUID | None] = mapped_column()
    # Idempotency key for updates, unique per recruiter.
    key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class Decision(Base):
    __tablename__ = "decision"
    __table_args__ = (
        UniqueConstraint("workflow_id", "key"),
        CheckConstraint(_in("kind", DecisionKind), name="kind"),
        CheckConstraint(_in("status", DecisionStatus), name="status"),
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
    kind: Mapped[DecisionKind] = mapped_column(Text)
    status: Mapped[DecisionStatus] = mapped_column(Text, server_default=text("'open'"))
    # What's being decided.
    payload: Mapped[Json] = mapped_column(JSONB, server_default=text("'{}'"))
    # What was decided.
    answer: Mapped[Json | None] = mapped_column(JSONB(none_as_null=True))
    # Who is waiting.
    workflow_id: Mapped[str] = mapped_column(Text)
    # Unique per workflow, so a retry can't ask twice.
    key: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    resolved_at: Mapped[datetime | None] = _at()


class Activity(Base):
    __tablename__ = "activity"
    __table_args__ = (
        CheckConstraint(_in("actor", Actor), name="actor"),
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
    actor: Mapped[Actor] = mapped_column(Text)
    # `noun.past_tense`, for example `message.sent`, `candidate.skipped`, `rubric.changed`.
    verb: Mapped[str] = mapped_column(Text)
    # Details, including tokens and provider credits spent.
    data: Mapped[Json] = mapped_column(JSONB, server_default=text("'{}'"))
    run_id: Mapped[uuid.UUID | None] = mapped_column()
    created_at: Mapped[datetime] = _created_at()


class StripeEvent(Base):
    """Each Stripe webhook event handled, so a redelivery changes nothing (`app.billing`)."""

    __tablename__ = "stripe_event"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    type: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
