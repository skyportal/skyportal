"""roman pointings

Revision ID: ddf78e7698ca
Revises: d5a2008c9117
Create Date: 2026-12-20

"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "ddf78e7698ca"
down_revision = "d5a2008c9117"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "roman_pointings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("obs_id", sa.String(), nullable=False, unique=True),
        sa.Column("program", sa.Integer(), nullable=True, index=True),
        sa.Column("element", sa.String(), nullable=False, index=True),
        sa.Column("detector", sa.String(), nullable=True),
        sa.Column("t_min", sa.Float(), nullable=False, index=True),
        sa.Column("t_exptime", sa.Float(), nullable=False),
        sa.Column("s_ra", sa.Float(), nullable=False),
        sa.Column("s_dec", sa.Float(), nullable=False),
        sa.Column("vertices", JSONB(), nullable=False),
    )
    op.create_index(
        "ix_roman_pointings_s_dec_s_ra", "roman_pointings", ["s_dec", "s_ra"]
    )


def downgrade():
    op.drop_index("ix_roman_pointings_s_dec_s_ra", table_name="roman_pointings")
    op.drop_table("roman_pointings")
