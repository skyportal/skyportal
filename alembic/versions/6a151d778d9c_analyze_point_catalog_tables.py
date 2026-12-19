"""analyze point catalog tables

Revision ID: 6a151d778d9c
Revises: d5a2008c9117
Create Date: 2026-12-19 10:00:00.000000

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "6a151d778d9c"
down_revision = "d5a2008c9117"
branch_labels = None
depends_on = None


def upgrade():
    # Name lookups only use the lookup index once each release has statistics.
    op.execute("ANALYZE catalog_points, catalog_identifiers")


def downgrade():
    pass
