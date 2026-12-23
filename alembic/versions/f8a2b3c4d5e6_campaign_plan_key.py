"""Add plan_key to campaignplans and campaigns so groups can run multiple distinct GW plans/tiers."""

import sqlalchemy as sa

from alembic import op

revision = "f8a2b3c4d5e6"
down_revision = "e7f1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "campaignplans",
        sa.Column(
            "plan_key",
            sa.String(),
            nullable=False,
            server_default="default",
        ),
    )
    op.drop_constraint(
        "campaignplans_group_id_trigger_type_mode_version_key",
        "campaignplans",
        type_="unique",
    )
    op.create_unique_constraint(
        "campaignplans_group_id_trigger_type_mode_plan_key_version_key",
        "campaignplans",
        ["group_id", "trigger_type", "mode", "plan_key", "version"],
    )

    op.add_column(
        "campaigns",
        sa.Column(
            "plan_key",
            sa.String(),
            nullable=False,
            server_default="default",
        ),
    )
    op.drop_constraint(
        "campaigns_event_id_group_id_trigger_type_mode_key",
        "campaigns",
        type_="unique",
    )
    op.create_unique_constraint(
        "campaigns_event_id_group_id_trigger_type_mode_plan_key_key",
        "campaigns",
        ["event_id", "group_id", "trigger_type", "mode", "plan_key"],
    )


def downgrade():
    op.drop_constraint(
        "campaigns_event_id_group_id_trigger_type_mode_plan_key_key",
        "campaigns",
        type_="unique",
    )
    op.create_unique_constraint(
        "campaigns_event_id_group_id_trigger_type_mode_key",
        "campaigns",
        ["event_id", "group_id", "trigger_type", "mode"],
    )
    op.drop_column("campaigns", "plan_key")

    op.drop_constraint(
        "campaignplans_group_id_trigger_type_mode_plan_key_version_key",
        "campaignplans",
        type_="unique",
    )
    op.create_unique_constraint(
        "campaignplans_group_id_trigger_type_mode_version_key",
        "campaignplans",
        ["group_id", "trigger_type", "mode", "version"],
    )
    op.drop_column("campaignplans", "plan_key")
