"""Site announcements and their email outbox.

Revision ID: f4a29ef87c51
Revises: b4e2c0a71f5d
"""

import sqlalchemy as sa

from alembic import op

revision = "f4a29ef87c51"
down_revision = "b4e2c0a71f5d"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "site_announcements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, index=True),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False, unique=True),
        sa.Column(
            "author_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
    )
    op.create_table(
        "site_announcement_emails",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, index=True),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column(
            "announcement_id",
            sa.Integer(),
            sa.ForeignKey("site_announcements.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("recipient", sa.String(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("timezone('UTC', now())"),
        ),
        sa.Column("sent_at", sa.DateTime()),
        sa.Column("failed_at", sa.DateTime()),
    )
    op.create_index(
        "ix_site_announcement_emails_pending",
        "site_announcement_emails",
        ["next_attempt_at", "id"],
        postgresql_where=sa.text("sent_at IS NULL AND failed_at IS NULL"),
    )


def downgrade():
    op.drop_table("site_announcement_emails")
    op.drop_table("site_announcements")
