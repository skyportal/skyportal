"""Add the SPHEREx follow-up API

Revision ID: a6d3f81c2e94
Revises: c71a5e2d9b8f
"""

from alembic import op

revision = "a6d3f81c2e94"
down_revision = "c71a5e2d9b8f"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE followup_apis ADD VALUE IF NOT EXISTS 'SPHEREXAPI'")


def downgrade():
    pass
