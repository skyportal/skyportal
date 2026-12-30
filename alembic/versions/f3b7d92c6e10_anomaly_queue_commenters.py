"""Add commenter_ids, comment_terms and look_alikes to anomaly_queues

Revision ID: f3b7d92c6e10
Revises: a8c4e2f91b3d
Create Date: 2026-12-29 23:30:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision = "f3b7d92c6e10"
down_revision = "a8c4e2f91b3d"
branch_labels = None
depends_on = None


def upgrade():
    for name, item_type in (
        ("commenter_ids", sa.Integer),
        ("comment_terms", sa.String),
    ):
        op.add_column(
            "anomaly_queues",
            sa.Column(
                name, postgresql.ARRAY(item_type()), nullable=False, server_default="{}"
            ),
        )
    op.add_column(
        "anomaly_queues",
        sa.Column(
            "look_alikes", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
    )


def downgrade():
    op.drop_column("anomaly_queues", "look_alikes")
    op.drop_column("anomaly_queues", "comment_terms")
    op.drop_column("anomaly_queues", "commenter_ids")
