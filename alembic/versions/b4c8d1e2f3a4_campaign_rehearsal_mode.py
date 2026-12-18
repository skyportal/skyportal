"""Add rehearsal mode to coordinated observing campaign plans and campaigns."""

import sqlalchemy as sa

from alembic import op

revision = "b4c8d1e2f3a4"
down_revision = "d5a2008c9117"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "campaignplans",
        sa.Column("mode", sa.String(), nullable=False, server_default="production"),
    )
    op.drop_constraint(
        "campaignplans_group_id_trigger_type_version_key",
        "campaignplans",
        type_="unique",
    )
    op.create_unique_constraint(
        "campaignplans_group_id_trigger_type_mode_version_key",
        "campaignplans",
        ["group_id", "trigger_type", "mode", "version"],
    )

    op.add_column(
        "campaigns",
        sa.Column("mode", sa.String(), nullable=False, server_default="production"),
    )
    op.drop_constraint(
        "campaigns_event_id_group_id_trigger_type_key",
        "campaigns",
        type_="unique",
    )
    op.create_unique_constraint(
        "campaigns_event_id_group_id_trigger_type_mode_key",
        "campaigns",
        ["event_id", "group_id", "trigger_type", "mode"],
    )


def downgrade():
    op.drop_constraint(
        "campaigns_event_id_group_id_trigger_type_mode_key",
        "campaigns",
        type_="unique",
    )
    op.create_unique_constraint(
        "campaigns_event_id_group_id_trigger_type_key",
        "campaigns",
        ["event_id", "group_id", "trigger_type"],
    )
    op.drop_column("campaigns", "mode")

    op.drop_constraint(
        "campaignplans_group_id_trigger_type_mode_version_key",
        "campaignplans",
        type_="unique",
    )
    op.create_unique_constraint(
        "campaignplans_group_id_trigger_type_version_key",
        "campaignplans",
        ["group_id", "trigger_type", "version"],
    )
    op.drop_column("campaignplans", "mode")
