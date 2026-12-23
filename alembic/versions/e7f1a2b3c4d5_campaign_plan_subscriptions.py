"""Add per-plan pass/fail notification subscriptions and trigger evaluation audit log."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "e7f1a2b3c4d5"
down_revision = "d6e0f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "campaignplansubscriptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, index=True),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column(
            "plan_id",
            sa.Integer(),
            sa.ForeignKey("campaignplans.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "notify_on",
            sa.String(),
            nullable=False,
            server_default="pass",
            index=True,
        ),
        sa.UniqueConstraint("plan_id", "user_id"),
    )

    op.create_table(
        "campaignevaluations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, index=True),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column(
            "plan_id",
            sa.Integer(),
            sa.ForeignKey("campaignplans.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "event_id",
            sa.Integer(),
            sa.ForeignKey("gcnevents.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "notice_id",
            sa.Integer(),
            sa.ForeignKey("gcnnotices.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("outcome", sa.String(), nullable=False, index=True),
        sa.Column("failed_gates", JSONB(), nullable=False),
        sa.Column("details", JSONB(), nullable=True),
        sa.UniqueConstraint("plan_id", "event_id", "notice_id", "outcome"),
    )


def downgrade():
    op.drop_table("campaignevaluations")
    op.drop_table("campaignplansubscriptions")
