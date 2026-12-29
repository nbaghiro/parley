"""A `resume` decision: the people a lifted exclusion had stopped, offered back in one Needs you
card (`app.people.ask_to_resume`). The decision kinds' check constraint takes the new kind.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-28 18:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BEFORE = "'person', 'message', 'reply', 'handoff', 'proposal'"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_decision_kind"), "decision", type_="check")
    op.create_check_constraint(
        op.f("ck_decision_kind"), "decision", f"kind in ({BEFORE}, 'resume')"
    )


def downgrade() -> None:
    op.execute("delete from decision where kind = 'resume'")
    op.drop_constraint(op.f("ck_decision_kind"), "decision", type_="check")
    op.create_check_constraint(op.f("ck_decision_kind"), "decision", f"kind in ({BEFORE})")
