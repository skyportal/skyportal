"""Per-user encrypted publication credentials (NASA GCN OAuth2, etc.)

Revision ID: a9c4e7f2b108
Revises: 378e2a91bd04
Create Date: 2026-12-06 07:30:00.000000

"""

import sqlalchemy as sa
import sqlalchemy_utils

from alembic import op

# revision identifiers, used by Alembic.
revision = "a9c4e7f2b108"
down_revision = "378e2a91bd04"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "publicationcredentials",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("account_username", sa.String(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column(
            "_altdata",
            sqlalchemy_utils.types.encrypted.encrypted_type.StringEncryptedType(),
            nullable=True,
        ),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "provider"),
    )
    op.create_index(
        op.f("ix_publicationcredentials_created_at"),
        "publicationcredentials",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_publicationcredentials_user_id"),
        "publicationcredentials",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_publicationcredentials_provider"),
        "publicationcredentials",
        ["provider"],
        unique=False,
    )


def downgrade():
    op.drop_index(
        op.f("ix_publicationcredentials_provider"),
        table_name="publicationcredentials",
    )
    op.drop_index(
        op.f("ix_publicationcredentials_user_id"),
        table_name="publicationcredentials",
    )
    op.drop_index(
        op.f("ix_publicationcredentials_created_at"),
        table_name="publicationcredentials",
    )
    op.drop_table("publicationcredentials")
