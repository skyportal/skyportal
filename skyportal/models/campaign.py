__all__ = [
    "Campaign",
    "CampaignDataProduct",
    "CampaignEvaluation",
    "CampaignPlan",
    "CampaignPlanSubscription",
    "CampaignStep",
    "CampaignStepFollowup",
]

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import deferred, relationship

from baselayer.app.models import (
    AccessibleIfRelatedRowsAreAccessible,
    AccessibleIfUserMatches,
    Base,
    restricted,
)

from ..utils.naive_datetime import utcnow_naive
from .group import accessible_by_group_admins, accessible_by_group_members


class CampaignPlan(Base):
    read = accessible_by_group_members
    create = accessible_by_group_admins
    update = delete = restricted

    group_id = sa.Column(sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False)
    group = relationship("Group")
    trigger_type = sa.Column(sa.String, nullable=False)
    mode = sa.Column(
        sa.String, nullable=False, default="production", server_default="production"
    )
    plan_key = sa.Column(
        sa.String, nullable=False, default="default", server_default="default"
    )
    version = sa.Column(sa.Integer, nullable=False)
    enabled = sa.Column(sa.Boolean, nullable=False)
    definition = sa.Column(JSONB, nullable=False)

    __table_args__ = (
        sa.UniqueConstraint("group_id", "trigger_type", "mode", "plan_key", "version"),
    )


class Campaign(Base):
    read = AccessibleIfRelatedRowsAreAccessible(plan="read", event="read")
    update = accessible_by_group_admins & read
    create = delete = restricted

    plan_id = sa.Column(
        sa.ForeignKey("campaignplans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan = relationship("CampaignPlan")
    group_id = sa.Column(sa.ForeignKey("groups.id", ondelete="CASCADE"), nullable=False)
    group = relationship("Group")
    event_id = sa.Column(
        sa.ForeignKey("gcnevents.id", ondelete="CASCADE"), nullable=False
    )
    event = relationship("GcnEvent")
    localization_id = sa.Column(
        sa.ForeignKey("localizations.id", ondelete="SET NULL"), index=True
    )
    trigger_type = sa.Column(sa.String, nullable=False)
    mode = sa.Column(
        sa.String, nullable=False, default="production", server_default="production"
    )
    plan_key = sa.Column(
        sa.String, nullable=False, default="default", server_default="default"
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
    is_public = sa.Column(
        sa.Boolean,
        nullable=False,
        default=False,
        server_default="false",
        index=True,
    )
    steps = relationship(
        "CampaignStep", order_by="CampaignStep.id", passive_deletes=True
    )
    data_products = relationship(
        "CampaignDataProduct",
        order_by="CampaignDataProduct.released_at.desc()",
        passive_deletes=True,
    )

    __table_args__ = (
        sa.UniqueConstraint("event_id", "group_id", "trigger_type", "mode", "plan_key"),
    )


class CampaignStep(Base):
    read = AccessibleIfRelatedRowsAreAccessible(campaign="read")
    update = AccessibleIfRelatedRowsAreAccessible(campaign="update")
    create = delete = restricted

    campaign_id = sa.Column(
        sa.ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False
    )
    campaign = relationship("Campaign", overlaps="steps")
    key = sa.Column(sa.String, nullable=False)
    state = sa.Column(sa.String, nullable=False, default="waiting")
    message = sa.Column(sa.String)
    request_id = sa.Column(
        sa.ForeignKey("observationplanrequests.id", ondelete="SET NULL"), unique=True
    )
    request = relationship("ObservationPlanRequest")
    followup_request_id = sa.Column(
        sa.ForeignKey("followuprequests.id", ondelete="SET NULL"), unique=True
    )
    followup_request = relationship("FollowupRequest")
    quality_state = sa.Column(sa.String)
    quality_report = sa.Column(JSONB)
    approved_by_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    approved_at = sa.Column(sa.DateTime)
    approval_requested_at = sa.Column(sa.DateTime)
    evidence = sa.Column(JSONB)
    context = sa.Column(JSONB)
    followups = relationship(
        "CampaignStepFollowup",
        order_by="CampaignStepFollowup.id",
        passive_deletes=True,
    )

    __table_args__ = (sa.UniqueConstraint("campaign_id", "key"),)


class CampaignStepFollowup(Base):
    """Individual candidate FollowupRequest tracked under a multi-candidate campaign triage step."""

    read = AccessibleIfRelatedRowsAreAccessible(step="read")
    update = AccessibleIfRelatedRowsAreAccessible(step="update")
    create = delete = restricted

    step_id = sa.Column(
        sa.ForeignKey("campaignsteps.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step = relationship("CampaignStep", overlaps="followups")
    obj_id = sa.Column(
        sa.ForeignKey("objs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    obj = relationship("Obj")
    followup_request_id = sa.Column(
        sa.ForeignKey("followuprequests.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
    )
    followup_request = relationship("FollowupRequest")
    state = sa.Column(
        sa.String, nullable=False, default="planned", server_default="planned"
    )
    message = sa.Column(sa.String)

    __table_args__ = (sa.UniqueConstraint("step_id", "obj_id"),)


class CampaignDataProduct(Base):
    read = AccessibleIfRelatedRowsAreAccessible(campaign="read")
    create = update = delete = AccessibleIfRelatedRowsAreAccessible(campaign="update")

    campaign_id = sa.Column(
        sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    campaign = relationship("Campaign", overlaps="data_products")
    step_id = sa.Column(
        sa.ForeignKey("campaignsteps.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    step = relationship("CampaignStep")
    instrument_id = sa.Column(
        sa.ForeignKey("instruments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    instrument = relationship("Instrument")
    product_type = sa.Column(sa.String, nullable=False, default="archive_link")
    title = sa.Column(sa.String, nullable=False)
    url = sa.Column(sa.String)
    doi = sa.Column(sa.String, index=True)
    archive_name = sa.Column(sa.String)
    facility_credit = sa.Column(sa.String)
    released_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    attachment_name = sa.Column(sa.String)
    attachment_bytes = deferred(sa.Column(sa.LargeBinary))
    meta = sa.Column(JSONB)
    created_by_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )


class CampaignPlanSubscription(Base):
    """Per-user opt-in notification preference for pass, notify (human decision), fail, or both outcomes on a campaign plan."""

    read = AccessibleIfRelatedRowsAreAccessible(plan="read")
    create = update = delete = AccessibleIfUserMatches(
        "user"
    ) & AccessibleIfRelatedRowsAreAccessible(plan="read")

    plan_id = sa.Column(
        sa.ForeignKey("campaignplans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan = relationship("CampaignPlan")
    user_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user = relationship("User")
    notify_on = sa.Column(
        sa.String,
        nullable=False,
        default="pass",
        server_default="pass",
        index=True,
    )

    __table_args__ = (sa.UniqueConstraint("plan_id", "user_id"),)


class CampaignEvaluation(Base):
    """Audit record of a campaign plan's trigger pass/notify/fail evaluation for a GCN event."""

    read = AccessibleIfRelatedRowsAreAccessible(plan="read", event="read")
    create = update = delete = restricted

    plan_id = sa.Column(
        sa.ForeignKey("campaignplans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan = relationship("CampaignPlan")
    event_id = sa.Column(
        sa.ForeignKey("gcnevents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event = relationship("GcnEvent")
    notice_id = sa.Column(
        sa.ForeignKey("gcnnotices.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    outcome = sa.Column(sa.String, nullable=False, index=True)
    failed_gates = sa.Column(JSONB, nullable=False, default=list)
    details = sa.Column(JSONB, nullable=True)

    __table_args__ = (
        sa.UniqueConstraint("plan_id", "event_id", "notice_id", "outcome"),
    )
