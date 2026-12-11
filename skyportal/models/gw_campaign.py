__all__ = ["GwCampaign", "GwCampaignPlan", "GwCampaignStep"]

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from baselayer.app.models import AccessibleIfRelatedRowsAreAccessible, Base, restricted

from .group import accessible_by_group_admins, accessible_by_group_members


class GwCampaignPlan(Base):
    read = accessible_by_group_members
    create = accessible_by_group_admins
    update = delete = restricted

    group_id = sa.Column(sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False)
    group = relationship("Group")
    version = sa.Column(sa.Integer, nullable=False)
    enabled = sa.Column(sa.Boolean, nullable=False)
    definition = sa.Column(JSONB, nullable=False)

    __table_args__ = (sa.UniqueConstraint("group_id", "version"),)


class GwCampaign(Base):
    read = AccessibleIfRelatedRowsAreAccessible(plan="read", event="read")
    update = accessible_by_group_admins & read
    create = delete = restricted

    plan_id = sa.Column(
        sa.ForeignKey("gwcampaignplans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan = relationship("GwCampaignPlan")
    group_id = sa.Column(sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False)
    group = relationship("Group")
    event_id = sa.Column(
        sa.ForeignKey("gcnevents.id", ondelete="CASCADE"), nullable=False
    )
    event = relationship("GcnEvent")
    localization_id = sa.Column(
        sa.ForeignKey("localizations.id", ondelete="SET NULL"), index=True
    )
    activation = sa.Column(JSONB, nullable=False)
    state = sa.Column(sa.String, nullable=False, index=True, default="pending")
    approved_by_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    approved_at = sa.Column(sa.DateTime)
    stopped_by_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    stopped_at = sa.Column(sa.DateTime)
    stop_reason = sa.Column(sa.String)
    steps = relationship(
        "GwCampaignStep", order_by="GwCampaignStep.id", passive_deletes=True
    )

    __table_args__ = (sa.UniqueConstraint("event_id", "group_id"),)


class GwCampaignStep(Base):
    read = AccessibleIfRelatedRowsAreAccessible(campaign="read")
    update = AccessibleIfRelatedRowsAreAccessible(campaign="update")
    create = delete = restricted

    campaign_id = sa.Column(
        sa.ForeignKey("gwcampaigns.id", ondelete="CASCADE"), nullable=False
    )
    campaign = relationship("GwCampaign", overlaps="steps")
    key = sa.Column(sa.String, nullable=False)
    state = sa.Column(sa.String, nullable=False, default="waiting")
    message = sa.Column(sa.String)
    request_id = sa.Column(
        sa.ForeignKey("observationplanrequests.id", ondelete="SET NULL"), unique=True
    )
    request = relationship("ObservationPlanRequest")
    evidence = sa.Column(JSONB)

    __table_args__ = (sa.UniqueConstraint("campaign_id", "key"),)
