"""Rename the TNS source group ID of a sharing service to reporting group ID

Revision ID: b5e2d94c6f17
Revises: d6e0f3a4b5c6
Create Date: 2026-12-23 22:30:00.000000

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b5e2d94c6f17"
down_revision = "d6e0f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        "sharingservices",
        "tns_source_group_id",
        new_column_name="tns_reporting_group_id",
    )


def downgrade():
    op.alter_column(
        "sharingservices",
        "tns_reporting_group_id",
        new_column_name="tns_source_group_id",
    )
