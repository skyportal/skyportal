"""team features

Revision ID: b5d2e8f1c3a7
Revises: e7a12c89f035
Create Date: 2026-12-13 00:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "b5d2e8f1c3a7"
down_revision = "e7a12c89f035"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "teams",
        sa.Column(
            "features",
            sa.ARRAY(sa.String()),
            server_default="{}",
            nullable=False,
        ),
    )


def downgrade():
    op.drop_column("teams", "features")
