"""Clear Obj.host_id instead of deleting the source when its galaxy is deleted

Revision ID: 71217adc4ed0
Revises: dcad8c1ea8af
Create Date: 2026-11-30

"""

from alembic import op

revision = "71217adc4ed0"
down_revision = "dcad8c1ea8af"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("objs_host_id_fkey", "objs", type_="foreignkey")
    op.create_foreign_key(
        "objs_host_id_fkey",
        "objs",
        "galaxys",
        ["host_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade():
    op.drop_constraint("objs_host_id_fkey", "objs", type_="foreignkey")
    op.create_foreign_key(
        "objs_host_id_fkey",
        "objs",
        "galaxys",
        ["host_id"],
        ["id"],
        ondelete="CASCADE",
    )
