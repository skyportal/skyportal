"""Add campaignstepfollowups table for multi-candidate triage follow-up fan-out."""

import sqlalchemy as sa

from alembic import op

revision = "c9d3e4f5a6b7"
down_revision = "e7f1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "campaignstepfollowups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, index=True),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column(
            "step_id",
            sa.Integer(),
            sa.ForeignKey("campaignsteps.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "obj_id",
            sa.String(),
            sa.ForeignKey("objs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "followup_request_id",
            sa.Integer(),
            sa.ForeignKey("followuprequests.id", ondelete="SET NULL"),
            unique=True,
            nullable=True,
        ),
        sa.Column(
            "state",
            sa.String(),
            nullable=False,
            server_default="planned",
        ),
        sa.Column("message", sa.String(), nullable=True),
        sa.UniqueConstraint("step_id", "obj_id"),
    )


def downgrade():
    op.drop_table("campaignstepfollowups")
