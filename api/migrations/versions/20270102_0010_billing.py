"""Billing with Stripe (`.docs/billing.md`): the subscription a plan comes from, its Stripe
status, when a cancelled plan stops, the last refund, who turned on "Pause everything" (billing
pauses an account whose trial or plan ended and lifts only its own pause), and the Stripe events
already handled. Every account still on a trial gets a fresh 14 days from this deploy, so no one is
cut off by a trial clock they never saw.

Revision ID: 0010
Revises: 0009
Create Date: 2027-01-02 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user", sa.Column("paused_by", sa.Text(), nullable=True))
    op.add_column("user", sa.Column("stripe_subscription_id", sa.Text(), nullable=True))
    op.add_column("user", sa.Column("subscription_status", sa.Text(), nullable=True))
    op.add_column("user", sa.Column("cancels_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("user", sa.Column("refunded_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("user", sa.Column("refunded_amount", sa.Integer(), nullable=True))
    op.create_check_constraint(op.f("ck_user_paused_by"), "user", "paused_by in ('you', 'billing')")
    op.create_unique_constraint(
        op.f("uq_user_stripe_subscription_id"), "user", ["stripe_subscription_id"]
    )
    op.execute("update \"user\" set paused_by = 'you' where paused_at is not null")
    op.execute(
        """
        update "user" set trial_ends_at = greatest(trial_ends_at, now() + interval '14 days')
        where plan = 'trial'
        """
    )
    op.create_table(
        "stripe_event",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stripe_event")),
    )


def downgrade() -> None:
    op.drop_table("stripe_event")
    op.drop_constraint(op.f("uq_user_stripe_subscription_id"), "user", type_="unique")
    op.drop_constraint(op.f("ck_user_paused_by"), "user", type_="check")
    op.drop_column("user", "refunded_amount")
    op.drop_column("user", "refunded_at")
    op.drop_column("user", "cancels_at")
    op.drop_column("user", "subscription_status")
    op.drop_column("user", "stripe_subscription_id")
    op.drop_column("user", "paused_by")
