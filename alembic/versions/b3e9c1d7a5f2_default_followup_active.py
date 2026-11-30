"""default follow-up request active flag

Revision ID: b3e9c1d7a5f2
Revises: 55e710a1d2bd
Create Date: 2026-11-30

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "b3e9c1d7a5f2"
down_revision = "55e710a1d2bd"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "defaultfollowuprequests",
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
    )


def downgrade():
    op.drop_column("defaultfollowuprequests", "active")
