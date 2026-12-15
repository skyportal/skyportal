"""thumbnail label

Revision ID: 41eeea672489
Revises: c1e4a7b92f58
Create Date: 2026-12-14

Adds an optional display label and widens the thumbnail unique key to
(obj_id, type, survey, coalesce(label, '')), so an object can carry several
labeled cutouts from one survey. Unlabeled rows keep their old uniqueness. The
index is built CONCURRENTLY, as in 02dff366befe, to avoid a table-wide lock.
"""

import sqlalchemy as sa

from alembic import op

revision = "41eeea672489"
down_revision = "c1e4a7b92f58"
branch_labels = None
depends_on = None

OLD_CONSTRAINT = "thumbnails_obj_id_type_survey_key"
NEW_INDEX = "thumbnails_obj_id_type_survey_label_key"


def upgrade():
    op.add_column(
        "thumbnails",
        sa.Column("label", sa.String(), nullable=True),
        if_not_exists=True,
    )

    conn = op.get_bind()
    with op.get_context().autocommit_block():
        # A failed CONCURRENTLY build leaves an invalid index that IF NOT EXISTS
        # would keep.
        if conn.execute(
            sa.text(
                "SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                "WHERE c.relname = :name AND NOT i.indisvalid"
            ),
            {"name": NEW_INDEX},
        ).scalar():
            conn.execute(sa.text(f"DROP INDEX CONCURRENTLY {NEW_INDEX}"))
        conn.execute(
            sa.text(
                f"CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS {NEW_INDEX} "
                "ON thumbnails (obj_id, type, survey, coalesce(label, ''))"
            )
        )

    op.drop_constraint(OLD_CONSTRAINT, "thumbnails", type_="unique")


def downgrade():
    # Labeled cutouts can share (obj_id, type, survey); keep the newest of each.
    op.execute(
        """
        DELETE FROM thumbnails t
        USING thumbnails newer
        WHERE t.obj_id = newer.obj_id
          AND t.type = newer.type
          AND t.survey = newer.survey
          AND (t.created_at, t.id) < (newer.created_at, newer.id)
        """
    )
    op.create_unique_constraint(
        OLD_CONSTRAINT, "thumbnails", ["obj_id", "type", "survey"]
    )
    op.drop_index(NEW_INDEX, table_name="thumbnails")
    op.drop_column("thumbnails", "label")
