"""Add the Roman forced photometry API

Revision ID: d8f2a6c41b93
Revises: e7f1a2b3c4d5
"""

from alembic import op

revision = "d8f2a6c41b93"
down_revision = "e7f1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE followup_apis ADD VALUE IF NOT EXISTS 'ROMANAPI'")


def downgrade():
    pass
