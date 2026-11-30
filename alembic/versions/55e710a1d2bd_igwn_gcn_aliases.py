"""IGWN GCN event aliases

Revision ID: 55e710a1d2bd
Revises: 651b3445fc03
Create Date: 2026-11-29

Renames the LVC# prefix of gravitational-wave event aliases to IGWN#.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "55e710a1d2bd"
down_revision = "651b3445fc03"
branch_labels = None
depends_on = None


def rename_alias_prefix(old, new):
    # WITH ORDINALITY keeps each event's aliases in their stored order.
    op.execute(
        f"""
        UPDATE gcnevents
        SET aliases = ARRAY(
            SELECT regexp_replace(alias, '^{old}#', '{new}#')::varchar
            FROM unnest(aliases) WITH ORDINALITY AS a(alias, position)
            ORDER BY position
        )
        WHERE EXISTS (
            SELECT 1 FROM unnest(aliases) AS a(alias) WHERE alias LIKE '{old}#%'
        )
        """
    )


def upgrade():
    rename_alias_prefix("LVC", "IGWN")


def downgrade():
    rename_alias_prefix("IGWN", "LVC")
