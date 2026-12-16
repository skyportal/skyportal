"""thumbnail field_of_view

Revision ID: b3e8f1c2d4a6
Revises: ad9f6d95c5ae
Create Date: 2026-12-14

"""

import sqlalchemy as sa

from alembic import op

revision = "b3e8f1c2d4a6"
down_revision = "ad9f6d95c5ae"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("thumbnails", sa.Column("field_of_view", sa.Float(), nullable=True))


def downgrade():
    op.drop_column("thumbnails", "field_of_view")
