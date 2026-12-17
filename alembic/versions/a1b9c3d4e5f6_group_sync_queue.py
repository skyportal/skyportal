"""group sync queue

Revision ID: a1b9c3d4e5f6
Revises: d4e8f1a2c3b5
Create Date: 2026-12-14 16:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "a1b9c3d4e5f6"
down_revision = "d4e8f1a2c3b5"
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
    op.drop_index("ix_sources_sync_marker", table_name="sources")
    op.create_index(
        "ix_sources_sync_marker",
        "sources",
        ["sync_marker", "group_id"],
        unique=True,
        postgresql_where=sa.text("sync_marker IS NOT NULL"),
    )


def downgrade():
    op.drop_index("ix_sources_sync_marker", table_name="sources")
    op.create_index(
        "ix_sources_sync_marker",
        "sources",
        ["sync_marker"],
        unique=True,
        postgresql_where=sa.text("sync_marker IS NOT NULL"),
    )
    op.drop_index("sync_queue_pending_unique", table_name="sync_queue")
    op.drop_index(op.f("ix_sync_queue_created_at"), table_name="sync_queue")
    op.drop_table("sync_queue")
