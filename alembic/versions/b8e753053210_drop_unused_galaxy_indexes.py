"""Drop Galaxy indexes that queries do not use

Revision ID: b8e753053210
Revises: 5e2525cd536c
"""

from alembic import op

revision = "b8e753053210"
down_revision = "5e2525cd536c"
branch_labels = None
depends_on = None

COLUMNS = ("created_at", "distmpc", "redshift", "sfr_fuv", "mstar", "magb", "magk")


def upgrade():
    with op.get_context().autocommit_block():
        for column in COLUMNS:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS ix_galaxys_{column}")


def downgrade():
    with op.get_context().autocommit_block():
        for column in COLUMNS:
            op.execute(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_galaxys_{column} "
                f"ON galaxys ({column})"
            )
