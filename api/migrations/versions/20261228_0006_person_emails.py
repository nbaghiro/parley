"""A person can hold several email addresses (`person_email`), each with its kind (personal or
work), where it came from and its own verification, and an outbound email keeps the address it
went to (`message.address`). Each person's single `email` moves to a `person_email` row with its
status and checked time, and emails already sent or under way get that address.

The downgrade puts one address back on each person: the first that didn't fail verification,
personal before work, as Parley would choose it.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-28 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `app.imports.FREE_MAIL` when this revision was written.
FREE_MAIL = (
    "aol.com",
    "att.net",
    "bell.net",
    "comcast.net",
    "fastmail.com",
    "gmail.com",
    "gmx.com",
    "gmx.net",
    "googlemail.com",
    "hey.com",
    "hotmail.ca",
    "hotmail.com",
    "icloud.com",
    "live.ca",
    "live.com",
    "mac.com",
    "mail.com",
    "me.com",
    "msn.com",
    "outlook.com",
    "proton.me",
    "protonmail.com",
    "rogers.com",
    "sbcglobal.net",
    "shaw.ca",
    "sympatico.ca",
    "telus.net",
    "verizon.net",
    "videotron.ca",
    "yahoo.ca",
    "yahoo.com",
    "yandex.com",
    "ymail.com",
    "zoho.com",
)
STATUSES = "'unknown', 'verified', 'risky', 'invalid'"
SOURCES = "'paste', 'pdf', 'export', 'pdl', 'findymail', 'you'"


def upgrade() -> None:
    op.create_table(
        "person_email",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'unknown'"), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("kind in ('personal', 'work')", name=op.f("ck_person_email_kind")),
        sa.CheckConstraint(f"source in ({SOURCES})", name=op.f("ck_person_email_source")),
        sa.CheckConstraint(f"status in ({STATUSES})", name=op.f("ck_person_email_status")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_person_email_user_id_user"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["person_id"],
            ["person.id"],
            name=op.f("fk_person_email_person_id_person"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_person_email")),
        sa.UniqueConstraint("user_id", "email", name=op.f("uq_person_email_user_id_email")),
    )
    op.create_index("ix_person_email_person_id", "person_email", ["person_id"])
    free = ", ".join(f"'{d}'" for d in FREE_MAIL)
    op.execute(
        f"""
        insert into person_email (user_id, person_id, email, kind, source, status, checked_at)
        select user_id, id, lower(email),
               case when lower(split_part(email, '@', 2)) in ({free})
                    then 'personal' else 'work' end,
               case when origin->>'kind' in ('paste', 'pdf', 'export', 'pdl')
                    then origin->>'kind' else 'paste' end,
               email_status, email_checked_at
        from person
        where email is not null
        """
    )
    op.add_column("message", sa.Column("address", postgresql.CITEXT(), nullable=True))
    op.execute(
        """
        update message m set address = p.email
        from candidate c join person p on p.id = c.person_id
        where c.id = m.candidate_id and m.channel = 'email' and m.direction = 'out'
          and m.status in ('sending', 'sent') and p.email is not null
        """
    )
    op.drop_constraint(op.f("uq_person_user_id_email"), "person", type_="unique")
    op.drop_constraint(op.f("ck_person_email_status"), "person", type_="check")
    op.drop_column("person", "email_checked_at")
    op.drop_column("person", "email_status")
    op.drop_column("person", "email")


def downgrade() -> None:
    op.add_column("person", sa.Column("email", postgresql.CITEXT(), nullable=True))
    op.add_column(
        "person",
        sa.Column("email_status", sa.Text(), server_default=sa.text("'unknown'"), nullable=False),
    )
    op.add_column("person", sa.Column("email_checked_at", sa.DateTime(timezone=True)))
    op.execute(
        """
        update person p set email = e.email, email_status = e.status,
               email_checked_at = e.checked_at
        from (
            select distinct on (person_id) person_id, email, status, checked_at
            from person_email
            order by person_id, status = 'invalid', kind = 'work', created_at, id
        ) e
        where e.person_id = p.id
        """
    )
    op.create_check_constraint(
        op.f("ck_person_email_status"), "person", f"email_status in ({STATUSES})"
    )
    op.create_unique_constraint(op.f("uq_person_user_id_email"), "person", ["user_id", "email"])
    op.drop_column("message", "address")
    op.drop_index("ix_person_email_person_id", table_name="person_email")
    op.drop_table("person_email")
