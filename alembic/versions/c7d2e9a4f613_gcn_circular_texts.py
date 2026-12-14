"""Add gcncirculars table

Revision ID: c7d2e9a4f613
Revises: 430bf3fed8b6
Create Date: 2026-12-08 00:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "c7d2e9a4f613"
down_revision = "430bf3fed8b6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "gcncirculars",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("dateobs", sa.DateTime(), nullable=False),
        sa.Column("circular_id", sa.Integer(), nullable=False),
        sa.Column("event_id", sa.String(), nullable=True),
        sa.Column("subject", sa.String(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("submitter", sa.String(), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("format", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["dateobs"], ["gcnevents.dateobs"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_gcncirculars_circular_id"),
        "gcncirculars",
        ["circular_id"],
        unique=True,
    )
    for column in ("created_at", "dateobs", "published_at"):
        op.create_index(
            op.f(f"ix_gcncirculars_{column}"),
            "gcncirculars",
            [column],
            unique=False,
        )


def downgrade():
    op.drop_table("gcncirculars")
