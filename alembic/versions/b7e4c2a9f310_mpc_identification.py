"""Link the ITF tracklets of an MPC submission

Revision ID: b7e4c2a9f310
Revises: d5a2008c9117
Create Date: 2026-12-20

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision = "b7e4c2a9f310"
down_revision = "d5a2008c9117"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "sharingservicesubmissions",
        sa.Column("mpc_identification_status", sa.String(), nullable=True),
    )
    op.add_column(
        "sharingservicesubmissions",
        sa.Column(
            "mpc_identification",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade():
    op.drop_column("sharingservicesubmissions", "mpc_identification")
    op.drop_column("sharingservicesubmissions", "mpc_identification_status")
