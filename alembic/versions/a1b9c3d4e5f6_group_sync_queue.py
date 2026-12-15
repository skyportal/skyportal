"""group sync queue

Revision ID: a1b9c3d4e5f6
Revises: c71a5e2d9b8f
Create Date: 2026-12-14 16:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "a1b9c3d4e5f6"
down_revision = "c71a5e2d9b8f"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "sync_queue",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column(
            "link_id",
            sa.Integer(),
            sa.ForeignKey("group_sync_links.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("local_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True, index=True),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('comment', 'classification', 'filter', 'source', 'photometry')",
            name="sync_queue_kind_check",
        ),
        sa.CheckConstraint(
            "action IN ('changed', 'deleted')",
            name="sync_queue_action_check",
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'sending')",
            name="sync_queue_state_check",
        ),
    )
    op.create_index(
        op.f("ix_sync_queue_created_at"),
        "sync_queue",
        ["created_at"],
        unique=False,
    )
    # One pending row per record+action per link. 'sending' rows are excluded
    # so a change made while an attempt is in flight produces a fresh pending
    # row rather than racing the one being sent.
    op.create_index(
        "sync_queue_pending_unique",
        "sync_queue",
        ["link_id", "kind", "local_id", "action"],
        unique=True,
        postgresql_where=sa.text("state = 'pending'"),
    )


def downgrade():
    op.drop_index("sync_queue_pending_unique", table_name="sync_queue")
    op.drop_index(op.f("ix_sync_queue_created_at"), table_name="sync_queue")
    op.drop_table("sync_queue")
