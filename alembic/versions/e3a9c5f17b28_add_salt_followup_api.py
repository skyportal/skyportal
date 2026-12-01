"""Add the SALT follow-up API

Revision ID: e3a9c5f17b28
Revises: 71217adc4ed0
"""

from alembic import op

revision = "e3a9c5f17b28"
down_revision = "71217adc4ed0"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE followup_apis ADD VALUE IF NOT EXISTS 'SALTAPI'")


def downgrade():
    pass
