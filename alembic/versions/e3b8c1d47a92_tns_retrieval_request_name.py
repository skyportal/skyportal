"""TNS retrieval request name

Revision ID: e3b8c1d47a92
Revises: b4e2c0a71f5d
Create Date: 2026-12-09 14:30:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "e3b8c1d47a92"
down_revision = "b4e2c0a71f5d"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "tnsretrievalrequests", sa.Column("tns_name", sa.String(), nullable=True)
    )


def downgrade():
    op.drop_column("tnsretrievalrequests", "tns_name")
