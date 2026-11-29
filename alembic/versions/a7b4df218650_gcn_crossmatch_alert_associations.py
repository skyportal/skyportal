"""Persist the alert that establishes a GCN crossmatch."""

import sqlalchemy as sa

from alembic import op

revision = "a7b4df218650"
down_revision = "6ded63ba3f9e"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "gcn_crossmatch_alert_associations",
        sa.Column(
            "state_id",
            sa.Integer,
            sa.ForeignKey("gcnevent_crossmatch_states.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("count_field", sa.String, primary_key=True),
        sa.Column("detection_number", sa.Integer, primary_key=True),
        sa.Column("object_id", sa.String, primary_key=True),
        sa.Column("alert_jd", sa.Float, nullable=False),
        sa.Column("ra", sa.Float, nullable=False),
        sa.Column("dec", sa.Float, nullable=False),
        sa.Column("credible_level", sa.Float, nullable=False),
    )


def downgrade():
    op.drop_table("gcn_crossmatch_alert_associations")
