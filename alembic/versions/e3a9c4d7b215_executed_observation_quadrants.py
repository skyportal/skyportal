"""executed observation processed quadrants

Revision ID: e3a9c4d7b215
Revises: f4a29ef87c51
Create Date: 2026-12-12 12:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "e3a9c4d7b215"
down_revision = "f4a29ef87c51"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "executedobservations",
        sa.Column(
            "processed_quadrants",
            sa.ARRAY(sa.Integer()),
            nullable=True,
            comment="ZTF readout quadrants (rcid 0-63) processed successfully",
        ),
    )


def downgrade():
    op.drop_column("executedobservations", "processed_quadrants")
