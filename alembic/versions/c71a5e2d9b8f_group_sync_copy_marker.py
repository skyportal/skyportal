"""group sync copy marker

Revision ID: c71a5e2d9b8f
Revises: f3a9c2e17b40
Create Date: 2026-12-08 18:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "c71a5e2d9b8f"
down_revision = "f3a9c2e17b40"
branch_labels = None
depends_on = None


# Tables that gain the inline sync_marker column. Photometry is handled
# separately via a side table (photometry_sync_copies) to keep its row layout
# untouched (it is the largest table in SkyPortal by far).
INLINE_TARGETS = ("comments", "classifications", "filters", "sources")


def upgrade():
    for table in INLINE_TARGETS:
        op.add_column(
            table,
            sa.Column("sync_marker", sa.String(), nullable=True),
        )
        # Partial unique index: only non-NULL markers are indexed, so the
        # index tracks copy volume, not table size.
        op.create_index(
            f"ix_{table}_sync_marker",
            table,
            ["sync_marker"],
            unique=True,
            postgresql_where=sa.text("sync_marker IS NOT NULL"),
        )

    # Side table for photometry copies — keeps the main photometry row layout
    # untouched. One row per sync copy; absent for locally-authored points.
    op.create_table(
        "photometry_sync_copies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column(
            "photometry_id",
            sa.BigInteger(),
            sa.ForeignKey("photometry.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sync_marker", sa.String(), nullable=False),
        sa.UniqueConstraint(
            "photometry_id", name="uq_photometry_sync_copies_photometry_id"
        ),
        sa.UniqueConstraint(
            "sync_marker", name="uq_photometry_sync_copies_sync_marker"
        ),
    )
    op.create_index(
        op.f("ix_photometry_sync_copies_created_at"),
        "photometry_sync_copies",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_photometry_sync_copies_photometry_id",
        "photometry_sync_copies",
        ["photometry_id"],
    )


def downgrade():
    op.drop_index(
        "ix_photometry_sync_copies_photometry_id",
        table_name="photometry_sync_copies",
    )
    op.drop_index(
        op.f("ix_photometry_sync_copies_created_at"),
        table_name="photometry_sync_copies",
    )
    op.drop_table("photometry_sync_copies")

    for table in INLINE_TARGETS:
        op.drop_index(f"ix_{table}_sync_marker", table_name=table)
        op.drop_column(table, "sync_marker")
