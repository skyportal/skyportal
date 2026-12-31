"""JWST NIRCam F150W2 and F322W2 bandpasses

Revision ID: e7b25c90d4f1
Revises: f3b7d92c6e10
Create Date: 2026-12-31 16:30:00.000000

"""

from alembic import op

revision = "e7b25c90d4f1"
down_revision = "f3b7d92c6e10"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        for bandpass in ("f150w2", "f322w2"):
            op.execute(f"ALTER TYPE bandpasses ADD VALUE IF NOT EXISTS '{bandpass}'")


def downgrade():
    pass
