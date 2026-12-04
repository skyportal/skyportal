"""Audit generic MCP API reads.

Revision ID: 378e2a91bd04
Revises: 9b7d4e21a6c3
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "378e2a91bd04"
down_revision = "9b7d4e21a6c3"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "mcpapireadaudits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("operation", sa.String(), nullable=False),
        sa.Column("parameters", postgresql.JSONB(), nullable=False),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
    )
    for column in ("created_at", "user_id"):
        op.create_index(
            op.f(f"ix_mcpapireadaudits_{column}"), "mcpapireadaudits", [column]
        )


def downgrade():
    op.drop_table("mcpapireadaudits")
