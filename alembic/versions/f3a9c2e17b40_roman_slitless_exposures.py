"""roman slitless exposures

Revision ID: f3a9c2e17b40
Revises: a6d2f94c1e37
Create Date: 2026-12-15

"""

import sqlalchemy as sa

from alembic import op

revision = "f3a9c2e17b40"
down_revision = "a6d2f94c1e37"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "roman_slitless_exposures",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, index=True),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("obs_id", sa.String(), nullable=False),
        sa.Column(
            "obj_id",
            sa.String(),
            sa.ForeignKey("objs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("element", sa.String(), nullable=False),
        sa.Column("mjd", sa.Float(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "queued",
                "posted",
                "refused",
                "failed",
                "no_spectrum",
                name="roman_slitless_status",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("message", sa.String(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column(
            "analysis_id",
            sa.Integer(),
            sa.ForeignKey("obj_analyses.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "spectrum_id",
            sa.Integer(),
            sa.ForeignKey("spectra.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("obs_id", "obj_id"),
    )


def downgrade():
    op.drop_table("roman_slitless_exposures")
    op.execute('DROP TYPE "public"."roman_slitless_status"')
