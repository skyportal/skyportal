"""Mark existing users as welcomed

Revision ID: 430bf3fed8b6
Revises: a9c4e7f2b108

"""

from alembic import op

revision = "430bf3fed8b6"
down_revision = "a9c4e7f2b108"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        UPDATE users
        SET preferences = COALESCE(preferences, '{}'::jsonb) || '{"welcomeDone": true}'::jsonb
        """
    )


def downgrade():
    op.execute(
        """
        UPDATE users
        SET preferences = preferences - 'welcomeDone'
        WHERE preferences ? 'welcomeDone'
        """
    )
