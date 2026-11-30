"""Add the SALT follow-up API

Revision ID: e3a9c5f17b28
Revises: b7e2d4c91a05
"""

from alembic import op

revision = "e3a9c5f17b28"
down_revision = "b7e2d4c91a05"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE followup_apis ADD VALUE IF NOT EXISTS 'SALTAPI'")


def downgrade():
    pass
