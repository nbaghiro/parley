"""An inbound email keeps its own Message-ID (`message.rfc_id`), so an answer to it says in
In-Reply-To and References that it replies to the person's email, not to Parley's last one.
Replies recorded before this have none, and their answers thread under Parley's email as before.

Revision ID: 0007
Revises: 0006
Create Date: 2027-01-01 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("message", sa.Column("rfc_id", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("message", "rfc_id")
