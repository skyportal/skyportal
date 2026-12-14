"""merge team_features and track_known_object_checks

Two branches each added a migration straight onto e7a12c89f035, leaving
alembic with two heads. Nothing here changes the schema; the revision exists
to join them so there is one head again.

Revision ID: c1e4a7b92f58
Revises: 7556299896d3, b5d2e8f1c3a7
Create Date: 2026-12-14 00:00:00.000000

"""

# revision identifiers, used by Alembic.
revision = "c1e4a7b92f58"
down_revision = ("7556299896d3", "b5d2e8f1c3a7")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
