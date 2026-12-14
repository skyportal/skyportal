"""Keep the JPL verdict on each checked track."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "7556299896d3"
down_revision = "e7a12c89f035"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "track_known_object_checks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, index=True),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column(
            "broker_id",
            sa.Integer(),
            sa.ForeignKey("brokers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("survey", sa.String(), nullable=False),
        sa.Column("track_id", sa.String(), nullable=False),
        sa.Column("candids", JSONB(), nullable=False),
        sa.Column("verdict", JSONB(), nullable=False),
        sa.UniqueConstraint("broker_id", "survey", "track_id"),
    )


def downgrade():
    op.drop_table("track_known_object_checks")
