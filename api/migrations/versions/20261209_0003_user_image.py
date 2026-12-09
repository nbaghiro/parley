"""A profile photo on the recruiter: `user.image`, the URL Neon Auth carries for a Google
sign-in (or a bundled photo for a demo account). Null shows initials, as before.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user", sa.Column("image", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("user", "image")
