"""Index Obj hosts so deleting Galaxy rows does not scan every Obj

Revision ID: dcad8c1ea8af
Revises: b8e753053210
"""

from alembic import op

revision = "dcad8c1ea8af"
down_revision = "b8e753053210"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_objs_host_id ON objs (host_id) "
            "WHERE host_id IS NOT NULL"
        )


def downgrade():
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_objs_host_id")
