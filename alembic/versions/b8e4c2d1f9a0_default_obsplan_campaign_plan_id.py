"""Add optional campaign_plan_id to default observation plan and follow-up requests.

Revision ID: b8e4c2d1f9a0
Revises: e7f1a2b3c4d5
Create Date: 2026-12-24 12:10:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "b8e4c2d1f9a0"
down_revision = "e7f1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("defaultobservationplanrequests", "defaultfollowuprequests"):
        op.add_column(
            table,
            sa.Column(
                "campaign_plan_id",
                sa.Integer(),
                sa.ForeignKey("campaignplans.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        op.create_index(
            op.f(f"ix_{table}_campaign_plan_id"),
            table,
            ["campaign_plan_id"],
            unique=False,
        )


def downgrade():
    for table in ("defaultfollowuprequests", "defaultobservationplanrequests"):
        op.drop_index(
            op.f(f"ix_{table}_campaign_plan_id"),
            table_name=table,
        )
        op.drop_column(table, "campaign_plan_id")
