"""An email keeps the Gmail mailbox it was sent from or arrived in (`message.mailbox`). A Gmail
thread id means something only in its own mailbox, so after the recruiter reconnects Gmail the
mailbox sync reads the threads that mailbox started, and a follow-up starts a new thread when it
goes from another mailbox. Emails already sent take the address their `message.sent` activity
row names.

Revision ID: 0009
Revises: 0008
Create Date: 2027-01-02 13:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("message", sa.Column("mailbox", postgresql.CITEXT(), nullable=True))
    op.execute(
        """
        update message set mailbox = activity.data ->> 'from'
        from activity
        where activity.verb = 'message.sent'
          and activity.data ->> 'message_id' = message.id::text
          and activity.data ->> 'from' is not null
          and message.channel = 'email'
          and message.direction = 'out'
        """
    )


def downgrade() -> None:
    op.drop_column("message", "mailbox")
