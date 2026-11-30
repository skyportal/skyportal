"""Add the manual follow-up API

Revision ID: b7e2d4c91a05
Revises: 55e710a1d2bd
"""

from alembic import op

revision = "b7e2d4c91a05"
down_revision = "55e710a1d2bd"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE followup_apis ADD VALUE IF NOT EXISTS 'MANUALAPI'")


def downgrade():
    pass
