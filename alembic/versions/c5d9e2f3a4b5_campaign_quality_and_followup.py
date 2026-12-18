"""Add quality flags, point-target follow-up links, and per-step approval to campaigns."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "c5d9e2f3a4b5"
down_revision = "b4c8d1e2f3a4"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "executedobservations",
        sa.Column("quality_status", sa.String(), nullable=True),
    )
    op.add_column(
        "executedobservations",
        sa.Column("quality_flags", JSONB(), nullable=True),
    )

    op.add_column(
        "campaignsteps",
        sa.Column(
            "followup_request_id",
            sa.Integer(),
            sa.ForeignKey("followuprequests.id", ondelete="SET NULL"),
            unique=True,
        ),
    )
    op.add_column(
        "campaignsteps",
        sa.Column("quality_state", sa.String(), nullable=True),
    )
    op.add_column(
        "campaignsteps",
        sa.Column("quality_report", JSONB(), nullable=True),
    )
    op.add_column(
        "campaignsteps",
        sa.Column(
            "approved_by_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            index=True,
        ),
    )
    op.add_column(
        "campaignsteps",
        sa.Column("approved_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "campaignsteps",
        sa.Column("approval_requested_at", sa.DateTime(), nullable=True),
    )


def downgrade():
    op.drop_column("campaignsteps", "approval_requested_at")
    op.drop_column("campaignsteps", "approved_at")
    op.drop_column("campaignsteps", "approved_by_id")
    op.drop_column("campaignsteps", "quality_report")
    op.drop_column("campaignsteps", "quality_state")
    op.drop_column("campaignsteps", "followup_request_id")

    op.drop_column("executedobservations", "quality_flags")
    op.drop_column("executedobservations", "quality_status")
