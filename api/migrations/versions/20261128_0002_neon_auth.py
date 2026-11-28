"""Neon Auth: link users by `auth_id` and drop the columns our own auth needed.

Plan section 13, M1a. Sign-in, verification and password reset move to Neon Auth, so `user`
loses `password_hash`, `verified_at` and `session_epoch`, and the email is no longer unique
here (Neon Auth owns that; the column is a copy of the token's claim). Rows that exist before
this migration get a placeholder `legacy:<id>` auth id, which no token can carry, so they stay
in the database but nobody signs in as them.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-28 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user", sa.Column("auth_id", sa.Text(), nullable=True))
    op.execute("""update "user" set auth_id = 'legacy:' || id::text where auth_id is null""")
    op.alter_column("user", "auth_id", nullable=False)
    op.create_unique_constraint(op.f("uq_user_auth_id"), "user", ["auth_id"])
    op.drop_constraint(op.f("uq_user_email"), "user", type_="unique")
    op.drop_column("user", "session_epoch")
    op.drop_column("user", "verified_at")
    op.drop_column("user", "password_hash")


def downgrade() -> None:
    # The old columns come back empty: nobody can sign in with a password until they reset it.
    op.add_column("user", sa.Column("password_hash", sa.Text(), server_default="", nullable=False))
    op.alter_column("user", "password_hash", server_default=None)
    op.add_column("user", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "user",
        sa.Column("session_epoch", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.create_unique_constraint(op.f("uq_user_email"), "user", ["email"])
    op.drop_constraint(op.f("uq_user_auth_id"), "user", type_="unique")
    op.drop_column("user", "auth_id")
