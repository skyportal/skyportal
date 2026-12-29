"""Add astronote_highlights and gcn_event_highlights tables

Revision ID: a8c4e2f91b3d
Revises: f3a9d8c2e1b4
Create Date: 2026-12-28 22:05:00.000000

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "a8c4e2f91b3d"
down_revision = "f3a9d8c2e1b4"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "astronote_highlights",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("astronote_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["astronote_id"], ["tns_astronotes.astronote_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "astronote_id",
            "user_id",
            name="astronote_highlights_astronote_user_uniq",
        ),
    )
    for column in ("created_at", "astronote_id", "user_id"):
        op.create_index(
            op.f(f"ix_astronote_highlights_{column}"),
            "astronote_highlights",
            [column],
            unique=False,
        )

    op.create_table(
        "gcn_event_highlights",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("dateobs", sa.DateTime(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["dateobs"], ["gcnevents.dateobs"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "dateobs",
            "user_id",
            name="gcn_event_highlights_dateobs_user_uniq",
        ),
    )
    for column in ("created_at", "dateobs", "user_id"):
        op.create_index(
            op.f(f"ix_gcn_event_highlights_{column}"),
            "gcn_event_highlights",
            [column],
            unique=False,
        )


def downgrade():
    op.drop_table("gcn_event_highlights")
    op.drop_table("astronote_highlights")
