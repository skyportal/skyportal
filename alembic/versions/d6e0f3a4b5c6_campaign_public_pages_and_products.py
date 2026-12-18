"""Add public campaign pages, campaign data products with DOIs, and broker acknowledgment."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "d6e0f3a4b5c6"
down_revision = "c5d9e2f3a4b5"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "brokers",
        sa.Column("acknowledgment", sa.String(), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column(
            "is_public",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.create_index("ix_campaigns_is_public", "campaigns", ["is_public"])

    op.create_table(
        "campaigndataproducts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, index=True),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column(
            "campaign_id",
            sa.Integer(),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "step_id",
            sa.Integer(),
            sa.ForeignKey("campaignsteps.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column(
            "instrument_id",
            sa.Integer(),
            sa.ForeignKey("instruments.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("product_type", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("url", sa.String(), nullable=True),
        sa.Column("doi", sa.String(), nullable=True, index=True),
        sa.Column("archive_name", sa.String(), nullable=True),
        sa.Column("facility_credit", sa.String(), nullable=True),
        sa.Column("released_at", sa.DateTime(), nullable=False),
        sa.Column("attachment_name", sa.String(), nullable=True),
        sa.Column("attachment_bytes", sa.LargeBinary(), nullable=True),
        sa.Column("meta", JSONB(), nullable=True),
        sa.Column(
            "created_by_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )


def downgrade():
    op.drop_table("campaigndataproducts")
    op.drop_index("ix_campaigns_is_public", table_name="campaigns")
    op.drop_column("campaigns", "is_public")
    op.drop_column("brokers", "acknowledgment")
