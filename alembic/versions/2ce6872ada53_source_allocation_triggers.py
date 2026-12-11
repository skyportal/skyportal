"""Record trigger decisions on sources.

Revision ID: 2ce6872ada53
Revises: b4e2c0a71f5d
"""

import sqlalchemy as sa

from alembic import op

revision = "2ce6872ada53"
down_revision = "b4e2c0a71f5d"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "source_allocation_triggers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column(
            "obj_id",
            sa.String(),
            sa.ForeignKey("objs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "allocation_id",
            sa.Integer(),
            sa.ForeignKey("allocations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("triggered", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("obj_id", "allocation_id"),
    )
    op.create_index(
        op.f("ix_source_allocation_triggers_created_at"),
        "source_allocation_triggers",
        ["created_at"],
    )
    op.create_index(
        op.f("ix_source_allocation_triggers_allocation_id"),
        "source_allocation_triggers",
        ["allocation_id"],
    )


def downgrade():
    op.drop_table("source_allocation_triggers")
