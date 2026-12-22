"""ASKAP 855, 887, 1367 and 1655 MHz bandpasses

Revision ID: e3b7d15a9c42
Revises: b7e4c2a9f310
Create Date: 2026-12-22 21:00:00.000000

"""

from alembic import op

revision = "e3b7d15a9c42"
down_revision = "b7e4c2a9f310"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        for frequency in (855, 887, 1367, 1655):
            op.execute(
                f"ALTER TYPE bandpasses ADD VALUE IF NOT EXISTS 'askap-{frequency}MHz'"
            )


def downgrade():
    pass
