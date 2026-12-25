"""Add reasoning_steps and reasoning_dependencies tables for agent provenance."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "f3a9d8c2e1b4"
down_revision = "e7f1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "reasoning_steps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("trace_id", sa.String(), nullable=False),
        sa.Column("seq_no", sa.Integer(), nullable=False),
        sa.Column("prev_hash", sa.String(length=64), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("tool_name", sa.String(), nullable=False),
        sa.Column(
            "is_write",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column(
            "ok",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
        sa.Column("arguments_hash", sa.String(length=64), nullable=False),
        sa.Column("input_policy", postgresql.JSONB(), nullable=False),
        sa.Column("effective_policy", postgresql.JSONB(), nullable=False),
        sa.Column("artifact_type", sa.String(), nullable=True),
        sa.Column("artifact_id", sa.String(), nullable=True),
        sa.Column(
            "status",
            sa.String(),
            nullable=False,
            server_default="valid",
        ),
        sa.Column("stale_reason", sa.String(), nullable=True),
        sa.Column("stale_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint(
            "trace_id", "seq_no", name="reasoning_steps_trace_seq_uniq"
        ),
    )
    for column in (
        "created_at",
        "trace_id",
        "record_hash",
        "user_id",
        "tool_name",
        "artifact_type",
        "artifact_id",
        "status",
    ):
        op.create_index(
            op.f(f"ix_reasoning_steps_{column}"), "reasoning_steps", [column]
        )

    op.create_table(
        "reasoning_dependencies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column(
            "step_id",
            sa.Integer(),
            sa.ForeignKey("reasoning_steps.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("trace_id", sa.String(), nullable=False),
        sa.Column("source_type", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("source_version", sa.String(), nullable=True),
    )
    for column in ("created_at", "step_id", "trace_id", "source_type", "source_id"):
        op.create_index(
            op.f(f"ix_reasoning_dependencies_{column}"),
            "reasoning_dependencies",
            [column],
        )
    op.create_index(
        "ix_reasoning_dependencies_source",
        "reasoning_dependencies",
        ["source_type", "source_id"],
    )


def downgrade():
    op.drop_table("reasoning_dependencies")
    op.drop_table("reasoning_steps")
