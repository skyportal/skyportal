"""Persist coordinated observing campaigns and versioned observing plans."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "e7a12c89f035"
down_revision = "b4e2c0a71f5d"
branch_labels = None
depends_on = None


def row_columns():
    return (
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, index=True),
        sa.Column("modified", sa.DateTime(), nullable=False),
    )


def upgrade():
    op.create_table(
        "campaignplans",
        *row_columns(),
        sa.Column(
            "group_id",
            sa.Integer(),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("trigger_type", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("definition", JSONB(), nullable=False),
        sa.UniqueConstraint("group_id", "trigger_type", "version"),
    )
    op.create_table(
        "campaigns",
        *row_columns(),
        sa.Column(
            "plan_id",
            sa.Integer(),
            sa.ForeignKey("campaignplans.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "group_id",
            sa.Integer(),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "event_id",
            sa.Integer(),
            sa.ForeignKey("gcnevents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "localization_id",
            sa.Integer(),
            sa.ForeignKey("localizations.id", ondelete="SET NULL"),
            index=True,
        ),
        sa.Column("trigger_type", sa.String(), nullable=False),
        sa.Column("activation", JSONB(), nullable=False),
        sa.Column("state", sa.String(), nullable=False, index=True),
        sa.Column(
            "approved_by_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            index=True,
        ),
        sa.Column("approved_at", sa.DateTime()),
        sa.Column(
            "stopped_by_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            index=True,
        ),
        sa.Column("stopped_at", sa.DateTime()),
        sa.Column("stop_reason", sa.String()),
        sa.UniqueConstraint("event_id", "group_id", "trigger_type"),
    )
    op.create_table(
        "campaignsteps",
        *row_columns(),
        sa.Column(
            "campaign_id",
            sa.Integer(),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("message", sa.String()),
        sa.Column(
            "request_id",
            sa.Integer(),
            sa.ForeignKey("observationplanrequests.id", ondelete="SET NULL"),
            unique=True,
        ),
        sa.Column("evidence", JSONB()),
        sa.Column("context", JSONB()),
        sa.UniqueConstraint("campaign_id", "key"),
    )


def downgrade():
    op.drop_table("campaignsteps")
    op.drop_table("campaigns")
    op.drop_table("campaignplans")
