"""Lease catalog uploads and record their progress

Revision ID: 5e2525cd536c
Revises: b3e9c1d7a5f2
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "5e2525cd536c"
down_revision = "b3e9c1d7a5f2"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("catalog_uploads", sa.Column("progress", JSONB))
    op.add_column("catalog_uploads", sa.Column("lease_token", sa.String(36)))
    op.add_column(
        "catalog_uploads", sa.Column("lease_until", sa.DateTime(timezone=True))
    )


def downgrade():
    op.drop_column("catalog_uploads", "lease_until")
    op.drop_column("catalog_uploads", "lease_token")
    op.drop_column("catalog_uploads", "progress")
