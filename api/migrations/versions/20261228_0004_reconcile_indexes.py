"""Two partial indexes on `message` for the worker's hourly reconcile (`app.reconcile`): replies
nobody has read (`ix_message_unread`) and approved messages that haven't gone
(`ix_message_approved`). Both hold only the few rows in flight.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-28 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_message_unread",
        "message",
        ["candidate_id"],
        postgresql_where=sa.text("direction = 'in' and intent is null"),
    )
    op.create_index(
        "ix_message_approved",
        "message",
        ["candidate_id"],
        postgresql_where=sa.text("status = 'approved'"),
    )


def downgrade() -> None:
    op.drop_index("ix_message_approved", table_name="message")
    op.drop_index("ix_message_unread", table_name="message")
