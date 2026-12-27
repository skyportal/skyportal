"""Widen sync_queue.local_id to BigInteger for photometry PKs.

Revision ID: f3a7b9c2d1e4
Revises: e7f1a2b3c4d5
Create Date: 2026-12-27 10:40:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "f3a7b9c2d1e4"
down_revision = "e7f1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        "sync_queue",
        "local_id",
        existing_type=sa.Integer(),
        type_=sa.BigInteger(),
        existing_nullable=False,
    )


def downgrade():
    op.alter_column(
        "sync_queue",
        "local_id",
        existing_type=sa.BigInteger(),
        type_=sa.Integer(),
        existing_nullable=False,
    )
