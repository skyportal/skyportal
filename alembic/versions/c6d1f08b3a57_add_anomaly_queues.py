"""Add anomaly_queues table

Revision ID: c6d1f08b3a57
Revises: e5c8a1f7d3b6
Create Date: 2026-12-23 16:30:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision = "c6d1f08b3a57"
down_revision = "e5c8a1f7d3b6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "anomaly_queues",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("metric_id", sa.Integer(), nullable=True),
        sa.Column("bands", postgresql.ARRAY(sa.String()), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column(
            "active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("last_run", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("num_scored", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["instrument_id"], ["instruments.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["metric_id"], ["priority_metrics.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("metric_id"),
    )
    for column in ("author_id", "created_at", "group_id", "instrument_id"):
        op.create_index(
            op.f(f"ix_anomaly_queues_{column}"),
            "anomaly_queues",
            [column],
            unique=False,
        )


def downgrade():
    op.drop_table("anomaly_queues")
