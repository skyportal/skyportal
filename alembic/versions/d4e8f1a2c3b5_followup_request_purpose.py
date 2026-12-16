"""Follow-up request purpose

Revision ID: d4e8f1a2c3b5
Revises: a6d3f81c2e94
Create Date: 2026-12-16 09:28:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "d4e8f1a2c3b5"
down_revision = "a6d3f81c2e94"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("followuprequests", sa.Column("purpose", sa.String(), nullable=True))
    op.add_column(
        "defaultfollowuprequests", sa.Column("purpose", sa.String(), nullable=True)
    )
    op.execute(
        "UPDATE followuprequests "
        "SET purpose = LOWER(payload->>'purpose') "
        "WHERE purpose IS NULL "
        "AND LOWER(payload->>'purpose') IN ('classification', 'follow-up')"
    )
    op.execute(
        "UPDATE defaultfollowuprequests "
        "SET purpose = LOWER(payload->>'purpose') "
        "WHERE purpose IS NULL "
        "AND LOWER(payload->>'purpose') IN ('classification', 'follow-up')"
    )


def downgrade():
    op.drop_column("defaultfollowuprequests", "purpose")
    op.drop_column("followuprequests", "purpose")
