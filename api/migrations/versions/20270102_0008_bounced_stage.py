"""A candidate whose every address bounced is `bounced`, a stage of its own, rather than
`declined`, which now means only that the person said no or opted out. The stage check
constraint takes the new value, and people a bounce declined before this move to it.

Revision ID: 0008
Revises: 0007
Create Date: 2027-01-02 12:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BEFORE = (
    "'new', 'approved', 'skipped', 'contacted', 'replied', 'interested', 'declined', 'handed_off'"
)
AFTER = (
    "'new', 'approved', 'skipped', 'contacted', 'replied', 'interested', 'declined', 'bounced', "
    "'handed_off'"
)


def upgrade() -> None:
    op.drop_constraint(op.f("ck_candidate_stage"), "candidate", type_="check")
    op.create_check_constraint(op.f("ck_candidate_stage"), "candidate", f"stage in ({AFTER})")
    op.execute(
        """
        update candidate set stage = 'bounced'
        where stage = 'declined' and exists (
            select 1 from activity
            where activity.candidate_id = candidate.id
              and activity.verb = 'candidate.declined'
              and activity.data ->> 'why' = 'Email bounced'
        )
        """
    )


def downgrade() -> None:
    op.execute("update candidate set stage = 'declined' where stage = 'bounced'")
    op.drop_constraint(op.f("ck_candidate_stage"), "candidate", type_="check")
    op.create_check_constraint(op.f("ck_candidate_stage"), "candidate", f"stage in ({BEFORE})")
