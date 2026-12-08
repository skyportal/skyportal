"""group sync link + peer instance

Revision ID: b4e2c0a71f5d
Revises: 430bf3fed8b6
Create Date: 2026-12-07 15:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY as pg_array

from alembic import op

revision = "b4e2c0a71f5d"
down_revision = "430bf3fed8b6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "peer_instances",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "modified", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("_super_admin_token", sa.String(), nullable=False),
        sa.UniqueConstraint("name", name="peer_instances_name_key"),
    )

    op.create_table(
        "group_sync_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "modified", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "group_id",
            sa.Integer(),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "peer_instance_id",
            sa.Integer(),
            sa.ForeignKey("peer_instances.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("data_types", pg_array(sa.String), nullable=False),
        sa.Column("message", sa.String(), nullable=True),
        sa.Column("partner_group_id", sa.Integer(), nullable=False),
        sa.Column("partner_group_name", sa.String(), nullable=True),
        sa.Column("remote_link_id", sa.Integer(), nullable=True),
        sa.Column("_bot_token", sa.String(), nullable=True),
        sa.Column(
            "bot_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("rejection_reason", sa.String(512), nullable=True),
        sa.CheckConstraint(
            "direction IN ('outgoing', 'incoming')",
            name="group_sync_links_direction_check",
        ),
        sa.CheckConstraint(
            "state IN ('pending_outgoing', 'pending_incoming', 'active', 'rejected', 'removed')",
            name="group_sync_links_state_check",
        ),
    )
    op.create_index(
        op.f("ix_peer_instances_created_at"),
        "peer_instances",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_group_sync_links_created_at"),
        "group_sync_links",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "group_sync_links_outgoing_unique",
        "group_sync_links",
        ["group_id", "peer_instance_id", "partner_group_id"],
        unique=True,
        postgresql_where=sa.text(
            "direction = 'outgoing' AND state NOT IN ('removed', 'rejected')"
        ),
    )
    op.create_index(
        "group_sync_links_incoming_unique",
        "group_sync_links",
        ["peer_instance_id", "remote_link_id"],
        unique=True,
        postgresql_where=sa.text(
            "direction = 'incoming' AND state NOT IN ('removed', 'rejected')"
        ),
    )


def downgrade():
    op.drop_index("group_sync_links_incoming_unique", table_name="group_sync_links")
    op.drop_index("group_sync_links_outgoing_unique", table_name="group_sync_links")
    op.drop_index(op.f("ix_group_sync_links_created_at"), table_name="group_sync_links")
    op.drop_index(op.f("ix_peer_instances_created_at"), table_name="peer_instances")
    op.drop_table("group_sync_links")
    op.drop_table("peer_instances")
