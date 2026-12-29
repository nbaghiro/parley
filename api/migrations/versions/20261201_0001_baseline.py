"""Baseline: the nine tables from `.docs/data-model.md` section 2.

user, connection, search, person, candidate, message, turn, decision and activity, with their
constraints and indexes. Ids default to Postgres 18's built-in `uuidv7()`; emails are `citext`.
This replaces the earlier chain: there was no production data to carry over.

Revision ID: 0001
Revises:
Create Date: 2026-12-01 12:00:00
"""

import uuid
from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _id() -> sa.Column[uuid.UUID]:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False)


def _created_at() -> sa.Column[datetime]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _at(name: str) -> sa.Column[datetime]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _json(name: str, default: str) -> sa.Column[object]:
    return sa.Column(
        name,
        postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text(f"'{default}'"),
        nullable=False,
    )


def _owner(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["user_id"], ["user.id"], name=op.f(f"fk_{table}_user_id_user"), ondelete="CASCADE"
    )


def _fk(table: str, column: str, target: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column],
        [f"{target}.id"],
        name=op.f(f"fk_{table}_{column}_{target}"),
        ondelete="CASCADE",
    )


def _in(
    table: str, column: str, values: tuple[str, ...], name: str | None = None
) -> sa.CheckConstraint:
    listed = ", ".join(f"'{v}'" for v in values)
    return sa.CheckConstraint(f"{column} in ({listed})", name=op.f(f"ck_{table}_{name or column}"))


def upgrade() -> None:
    op.execute("create extension if not exists citext")

    op.create_table(
        "user",
        _id(),
        sa.Column("auth_id", sa.Text(), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        _json("rules", "{}"),
        _at("paused_at"),
        sa.Column("plan", sa.Text(), server_default=sa.text("'trial'"), nullable=False),
        sa.Column(
            "trial_ends_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now() + interval '14 days'"),
            nullable=False,
        ),
        _at("paid_until"),
        sa.Column("stripe_customer_id", sa.Text(), nullable=True),
        _created_at(),
        _in("user", "plan", ("trial", "monthly", "annual", "ended")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user")),
        sa.UniqueConstraint("auth_id", name=op.f("uq_user_auth_id")),
        sa.UniqueConstraint("stripe_customer_id", name=op.f("uq_user_stripe_customer_id")),
    )

    op.create_table(
        "connection",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("handle", sa.Text(), nullable=False),
        sa.Column("secret", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'ok'"), nullable=False),
        sa.Column("failure", sa.Text(), nullable=True),
        _at("checked_at"),
        _created_at(),
        _in(
            "connection",
            "provider",
            ("gmail", "linkedin", "calendar", "pdl", "apollo", "findymail", "millionverifier"),
        ),
        _in("connection", "status", ("ok", "failed")),
        _owner("connection"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_connection")),
        sa.UniqueConstraint("user_id", "provider", name=op.f("uq_connection_user_id_provider")),
    )

    op.create_table(
        "search",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'draft'"), nullable=False),
        _json("brief", "{}"),
        _json("rules", "{}"),
        sa.Column("closed_reason", sa.Text(), nullable=True),
        _at("started_at"),
        _at("closed_at"),
        _created_at(),
        _in("search", "status", ("draft", "running", "paused", "closed")),
        _in("search", "closed_reason", ("filled", "cancelled")),
        sa.CheckConstraint(
            "(status = 'closed') = (closed_reason is not null)", name=op.f("ck_search_closed")
        ),
        _owner("search"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search")),
    )
    op.create_index("ix_search_user_id_status", "search", ["user_id", "status"])

    op.create_table(
        "person",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=True),
        sa.Column("email_status", sa.Text(), server_default=sa.text("'unknown'"), nullable=False),
        _at("email_checked_at"),
        sa.Column("linkedin", sa.Text(), nullable=True),
        _json("profile", "{}"),
        sa.Column("origin", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("do_not_contact", sa.Text(), nullable=True),
        _at("do_not_contact_at"),
        _at("last_contacted_at"),
        _at("delete_after"),
        _created_at(),
        _in("person", "email_status", ("unknown", "verified", "risky", "invalid")),
        _in("person", "do_not_contact", ("opted_out", "bounced", "complained", "by_you")),
        sa.CheckConstraint(
            "(do_not_contact is null) = (do_not_contact_at is null)",
            name=op.f("ck_person_do_not_contact_at"),
        ),
        _owner("person"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_person")),
        sa.UniqueConstraint("user_id", "email", name=op.f("uq_person_user_id_email")),
        sa.UniqueConstraint("user_id", "linkedin", name=op.f("uq_person_user_id_linkedin")),
    )
    op.create_index(
        "ix_person_delete_after",
        "person",
        ["delete_after"],
        postgresql_where=sa.text("delete_after is not null"),
    )

    op.create_table(
        "candidate",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("search_id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        _json("verdicts", "[]"),
        sa.Column("fit", sa.SmallInteger(), nullable=True),
        sa.Column("stage", sa.Text(), server_default=sa.text("'new'"), nullable=False),
        sa.Column("next_step", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        _at("paused_at"),
        _created_at(),
        sa.CheckConstraint("fit between 0 and 100", name=op.f("ck_candidate_fit")),
        _in(
            "candidate",
            "stage",
            (
                "new",
                "approved",
                "skipped",
                "contacted",
                "replied",
                "interested",
                "declined",
                "handed_off",
            ),
        ),
        _owner("candidate"),
        _fk("candidate", "search_id", "search"),
        _fk("candidate", "person_id", "person"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidate")),
        sa.UniqueConstraint(
            "search_id", "person_id", name=op.f("uq_candidate_search_id_person_id")
        ),
    )
    op.create_index(
        "ix_candidate_search_id_stage_fit",
        "candidate",
        ["search_id", "stage", sa.text("fit desc")],
    )
    op.create_index("ix_candidate_person_id", "candidate", ["person_id"])

    op.create_table(
        "message",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("key", sa.Text(), nullable=True),
        sa.Column("author", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("intent", sa.Text(), nullable=True),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("thread_id", sa.Text(), nullable=True),
        _at("due_at"),
        _at("sent_at"),
        _created_at(),
        _in("message", "channel", ("email", "linkedin")),
        _in("message", "direction", ("out", "in")),
        _in("message", "author", ("parley", "you")),
        _in(
            "message",
            "status",
            ("draft", "approved", "sending", "sent", "failed", "cancelled", "received"),
        ),
        _in("message", "intent", ("interested", "question", "not_now", "decline", "opt_out")),
        sa.CheckConstraint(
            "(direction = 'in') = (status = 'received')", name=op.f("ck_message_received")
        ),
        sa.CheckConstraint(
            "direction = 'in' or intent is null", name=op.f("ck_message_intent_inbound")
        ),
        _owner("message"),
        _fk("message", "candidate_id", "candidate"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_message")),
        sa.UniqueConstraint("candidate_id", "key", name=op.f("uq_message_candidate_id_key")),
    )
    op.create_index(
        "ix_message_user_id_external_id",
        "message",
        ["user_id", "external_id"],
        unique=True,
        postgresql_where=sa.text("external_id is not null"),
    )
    op.create_index(
        "ix_message_user_id_thread_id",
        "message",
        ["user_id", "thread_id"],
        postgresql_where=sa.text("thread_id is not null"),
    )
    op.create_index("ix_message_candidate_id_created_at", "message", ["candidate_id", "created_at"])
    op.create_index(
        "ix_message_user_id_sent_at",
        "message",
        ["user_id", "sent_at"],
        postgresql_where=sa.text("direction = 'out' and status = 'sent'"),
    )

    op.create_table(
        "turn",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("search_id", sa.Uuid(), nullable=True),
        sa.Column("speaker", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), server_default=sa.text("'message'"), nullable=False),
        sa.Column("body", sa.Text(), server_default=sa.text("''"), nullable=False),
        _json("cards", "[]"),
        _json("attachments", "[]"),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("key", sa.Text(), nullable=True),
        _created_at(),
        _in("turn", "speaker", ("you", "parley")),
        _in("turn", "kind", ("message", "update", "summary")),
        _owner("turn"),
        _fk("turn", "search_id", "search"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_turn")),
    )
    op.create_index(
        "ix_turn_user_id_search_id_created_at", "turn", ["user_id", "search_id", "created_at"]
    )
    op.create_index(
        "ix_turn_user_id_key",
        "turn",
        ["user_id", "key"],
        unique=True,
        postgresql_where=sa.text("key is not null"),
    )

    op.create_table(
        "decision",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("search_id", sa.Uuid(), nullable=True),
        sa.Column("candidate_id", sa.Uuid(), nullable=True),
        sa.Column("message_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'open'"), nullable=False),
        _json("payload", "{}"),
        sa.Column("answer", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("workflow_id", sa.Text(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        _created_at(),
        _at("resolved_at"),
        _in("decision", "kind", ("person", "message", "reply", "handoff", "proposal")),
        _in("decision", "status", ("open", "resolved", "withdrawn")),
        sa.CheckConstraint(
            "(status = 'open') = (resolved_at is null)", name=op.f("ck_decision_resolved_at")
        ),
        _owner("decision"),
        _fk("decision", "search_id", "search"),
        _fk("decision", "candidate_id", "candidate"),
        _fk("decision", "message_id", "message"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decision")),
        sa.UniqueConstraint("workflow_id", "key", name=op.f("uq_decision_workflow_id_key")),
    )
    op.create_index(
        "ix_decision_user_id_created_at",
        "decision",
        ["user_id", "created_at"],
        postgresql_where=sa.text("status = 'open'"),
    )
    op.create_index(
        "ix_decision_user_id_resolved_at",
        "decision",
        ["user_id", "resolved_at"],
        postgresql_where=sa.text("status = 'resolved'"),
    )

    op.create_table(
        "activity",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("search_id", sa.Uuid(), nullable=True),
        sa.Column("candidate_id", sa.Uuid(), nullable=True),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("verb", sa.Text(), nullable=False),
        _json("data", "{}"),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        _created_at(),
        _in("activity", "actor", ("you", "parley", "system")),
        _owner("activity"),
        _fk("activity", "search_id", "search"),
        _fk("activity", "candidate_id", "candidate"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_activity")),
    )
    op.create_index("ix_activity_user_id_created_at", "activity", ["user_id", "created_at"])
    op.create_index(
        "ix_activity_search_id_created_at",
        "activity",
        ["search_id", "created_at"],
        postgresql_where=sa.text("search_id is not null"),
    )
    op.create_index(
        "ix_activity_candidate_id_created_at",
        "activity",
        ["candidate_id", "created_at"],
        postgresql_where=sa.text("candidate_id is not null"),
    )


def downgrade() -> None:
    # Dropping a table drops its indexes. The citext extension stays: other databases on the
    # server may use it, and leaving it is harmless.
    for table in (
        "activity",
        "decision",
        "turn",
        "message",
        "candidate",
        "person",
        "search",
        "connection",
        "user",
    ):
        op.drop_table(table)
