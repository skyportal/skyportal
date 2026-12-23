"""Turn watchlist listings into favorites

Revision ID: a8c3f51d7e24
Revises: d6e0f3a4b5c6
Create Date: 2026-12-23 22:30:00.000000

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a8c3f51d7e24"
down_revision = "d6e0f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        DELETE FROM listings w
        USING listings f
        WHERE w.list_name = 'watchlist'
          AND f.list_name = 'favorites'
          AND f.user_id = w.user_id
          AND f.obj_id = w.obj_id
        """
    )
    op.execute(
        "UPDATE listings SET list_name = 'favorites' WHERE list_name = 'watchlist'"
    )


def downgrade():
    pass
