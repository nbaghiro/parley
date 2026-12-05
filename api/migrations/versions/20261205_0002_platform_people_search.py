"""People search on Parley's own People Data Labs key: recruiters no longer connect PDL or Apollo.

Removes any `pdl` and `apollo` connections (their sealed keys go with them) and narrows the
connection provider check. People already found through either keep their origin.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-05 16:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BEFORE = ("gmail", "linkedin", "calendar", "pdl", "apollo", "findymail", "millionverifier")
AFTER = ("gmail", "linkedin", "calendar", "findymail", "millionverifier")


def _check(values: tuple[str, ...]) -> None:
    # `op.f` keeps the naming convention from prefixing the name a second time.
    op.drop_constraint(op.f("ck_connection_provider"), "connection", type_="check")
    listed = ", ".join(f"'{v}'" for v in values)
    op.create_check_constraint(
        op.f("ck_connection_provider"), "connection", f"provider in ({listed})"
    )


def upgrade() -> None:
    op.execute("delete from connection where provider in ('pdl', 'apollo')")
    _check(AFTER)


def downgrade() -> None:
    _check(BEFORE)
