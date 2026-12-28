"""Add the Roman forced photometry API

Revision ID: d8f2a6c41b93
Revises: c9d3e4f5a6b7
"""

from alembic import op

revision = "d8f2a6c41b93"
down_revision = "c9d3e4f5a6b7"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE followup_apis ADD VALUE IF NOT EXISTS 'ROMANAPI'")


def downgrade():
    pass
