"""Add source_highlights table

Revision ID: e7b4c2d9a103
Revises: d5a2008c9117
Create Date: 2026-12-18 19:52:00.000000

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "e7b4c2d9a103"
down_revision = "d5a2008c9117"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "source_highlights",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("obj_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["obj_id"], ["objs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "obj_id", "user_id", name="source_highlights_obj_user_uniq"
        ),
    )
    for column in ("created_at", "obj_id", "user_id"):
        op.create_index(
            op.f(f"ix_source_highlights_{column}"),
            "source_highlights",
            [column],
            unique=False,
        )

    op.create_table(
        "source_reactions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("reaction", sa.String(length=16), nullable=False),
        sa.Column("obj_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["obj_id"], ["objs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "obj_id",
            "user_id",
            "reaction",
            name="source_reactions_obj_user_reaction_uniq",
        ),
    )
    for column in ("created_at", "obj_id", "reaction", "user_id"):
        op.create_index(
            op.f(f"ix_source_reactions_{column}"),
            "source_reactions",
            [column],
            unique=False,
        )

    op.create_table(
        "source_predictions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("prediction", sa.String(length=32), nullable=False),
        sa.Column("obj_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["obj_id"], ["objs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "obj_id",
            "user_id",
            name="source_predictions_obj_user_uniq",
        ),
    )
    for column in ("created_at", "obj_id", "prediction", "user_id"):
        op.create_index(
            op.f(f"ix_source_predictions_{column}"),
            "source_predictions",
            [column],
            unique=False,
        )

    op.create_table(
        "tns_astronotes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified", sa.DateTime(), nullable=False),
        sa.Column("astronote_id", sa.String(), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("note_type", sa.String(), nullable=True),
        sa.Column("authors", sa.String(), nullable=True),
        sa.Column("abstract", sa.String(), nullable=True),
        sa.Column(
            "keywords",
            sa.ARRAY(sa.String()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "related_tns_names",
            sa.ARRAY(sa.String()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("released_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_tns_astronotes_astronote_id"),
        "tns_astronotes",
        ["astronote_id"],
        unique=True,
    )
    for column in ("created_at", "released_at"):
        op.create_index(
            op.f(f"ix_tns_astronotes_{column}"),
            "tns_astronotes",
            [column],
            unique=False,
        )


def downgrade():
    op.drop_table("tns_astronotes")
    op.drop_table("source_predictions")
    op.drop_table("source_reactions")
    op.drop_table("source_highlights")
