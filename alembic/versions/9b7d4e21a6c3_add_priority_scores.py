"""Add priority_metrics, group_priority_metrics, and obj_priority_scores tables

Revision ID: 9b7d4e21a6c3
Revises: e3a9c5f17b28
Create Date: 2026-12-02 15:50:00.000000

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "9b7d4e21a6c3"
down_revision = "e3a9c5f17b28"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "priority_metrics",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column(
            "higher_is_better",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("origin", "name"),
    )
    for column in ("author_id", "created_at", "name", "origin"):
        op.create_index(
            op.f(f"ix_priority_metrics_{column}"),
            "priority_metrics",
            [column],
            unique=False,
        )

    op.create_table(
        "group_priority_metrics",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("priority_metric_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["priority_metric_id"], ["priority_metrics.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "group_priority_metrics_forward_ind",
        "group_priority_metrics",
        ["group_id", "priority_metric_id"],
        unique=True,
    )
    op.create_index(
        "group_priority_metrics_reverse_ind",
        "group_priority_metrics",
        ["priority_metric_id", "group_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_group_priority_metrics_created_at"),
        "group_priority_metrics",
        ["created_at"],
        unique=False,
    )

    op.create_table(
        "obj_priority_scores",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("obj_id", sa.String(), nullable=False),
        sa.Column("metric_id", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("prev_score", sa.Float(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["metric_id"], ["priority_metrics.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["obj_id"], ["objs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("obj_id", "metric_id"),
    )
    for column in ("author_id", "created_at", "expires_at", "metric_id", "obj_id"):
        op.create_index(
            op.f(f"ix_obj_priority_scores_{column}"),
            "obj_priority_scores",
            [column],
            unique=False,
        )
    op.create_index(
        "ix_obj_priority_scores_metric_score_obj",
        "obj_priority_scores",
        ["metric_id", "score", "obj_id"],
        unique=False,
    )


def downgrade():
    op.drop_table("obj_priority_scores")
    op.drop_table("group_priority_metrics")
    op.drop_table("priority_metrics")
