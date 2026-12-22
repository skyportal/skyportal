"""sync spectra

Revision ID: e5c8a1f7d3b6
Revises: b7e4c2a9f310
Create Date: 2026-12-22 16:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "e5c8a1f7d3b6"
down_revision = "b7e4c2a9f310"
branch_labels = None
depends_on = None

KINDS = "'comment', 'classification', 'filter', 'source', 'photometry'"


def upgrade():
    op.add_column("spectra", sa.Column("sync_marker", sa.String(), nullable=True))
    op.create_index(
        "ix_spectra_sync_marker",
        "spectra",
        ["sync_marker"],
        unique=True,
        postgresql_where=sa.text("sync_marker IS NOT NULL"),
    )
    op.drop_constraint("sync_queue_kind_check", "sync_queue", type_="check")
    op.create_check_constraint(
        "sync_queue_kind_check", "sync_queue", f"kind IN ({KINDS}, 'spectrum')"
    )


def downgrade():
    op.execute("DELETE FROM sync_queue WHERE kind = 'spectrum'")
    op.drop_constraint("sync_queue_kind_check", "sync_queue", type_="check")
    op.create_check_constraint(
        "sync_queue_kind_check", "sync_queue", f"kind IN ({KINDS})"
    )
    op.drop_index("ix_spectra_sync_marker", table_name="spectra")
    op.drop_column("spectra", "sync_marker")
