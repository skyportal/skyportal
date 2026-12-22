from datetime import timedelta

import jsonschema
import sqlalchemy as sa
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.env import load_env
from baselayer.app.models import UserAccessControl

from ...models import (
    Allocation,
    Broker,
    Campaign,
    CampaignPlan,
    CampaignStep,
    Filter,
    GcnEvent,
    Group,
    Instrument,
)
from ...utils.campaign import (
    MANAGE,
    SUBMITTED,
    is_dry_run,
    observation_evidence,
    plan_payload,
)
from ...utils.campaign_counterpart import broker_counterpart
from ...utils.campaign_rules import (
    TERMINAL_STEPS,
    CampaignDecision,
    CampaignPlanInput,
    CampaignStepInput,
)
from ...utils.naive_datetime import utcnow_naive
from ...utils.target_visibility import observability_inputs
from ..base import BaseHandler

_, cfg = load_env()


class CampaignPlanHandler(BaseHandler):
    @auth_or_token
    async def get(self, group_id: int):
        """
        ---
        summary: List versions of a group's coordinated observing plan
        tags:
          - gcn events
        responses:
          200:
            description: Plan versions, most recent first
        """
        async with self.AsyncSession() as session:
            plans = await session.scalars(
                CampaignPlan.select(session.user_or_token)
                .where(CampaignPlan.group_id == int(group_id))
                .order_by(
                    CampaignPlan.trigger_type,
                    CampaignPlan.mode,
                    CampaignPlan.version.desc(),
                )
            )
            return self.success(data=plans.unique().all())

    @permissions([MANAGE])
    async def post(self, group_id: int, *, body: CampaignPlanInput = None):
        """
        ---
        summary: Publish a new version of a group's coordinated observing plan
        tags:
          - gcn events
        responses:
          200:
            description: Saved plan version
        """
        body = self.parse_body(CampaignPlanInput)
        if int(group_id) != body.group_id:
            return self.error("Plan group must match the URL")
        async with self.AsyncSession() as session:
            actor = session.user_or_token
            group = await session.scalar(
                Group.select(actor, mode="update").where(Group.id == body.group_id)
            )
            if group is None:
                return self.error("Group admin access required", status=403)

            if body.broker_filter_ids:
                configured_ids = set(
                    await session.scalars(
                        Filter.select(actor, columns=[Filter.id])
                        .join(Broker, Broker.id == Filter.broker_id)
                        .where(
                            Filter.group_id == group.id,
                            Filter.id.in_(body.broker_filter_ids),
                            Broker.active.is_(True),
                        )
                    )
                )
                if configured_ids != set(body.broker_filter_ids):
                    return self.error(
                        "Filters must belong to an active broker and be accessible in the campaign group"
                    )

            for step in body.steps:
                allocation = await session.scalar(
                    Allocation.select(actor)
                    .where(
                        Allocation.id == step.allocation_id,
                        Allocation.group_id == group.id,
                    )
                    .options(
                        selectinload(Allocation.instrument).selectinload(
                            Instrument.telescope
                        )
                    )
                )
                if allocation is None:
                    return self.error(
                        f"{step.key} needs an allocation in the campaign group"
                    )
                instrument = allocation.instrument
                if (
                    step.counterpart
                    and not cfg["app.observation_plan.use_skyportal_fields"]
                ):
                    return self.error(f"{step.key} needs SkyPortal instrument fields")
                if (
                    step.check_observability
                    and observability_inputs(instrument) is None
                ):
                    return self.error(
                        f"{step.key} needs an ACROSS mapping or a fixed ground site"
                    )
                api = (
                    instrument.api_class_obsplan
                    if instrument.api_classname_obsplan
                    else None
                )
                if api is None or not api.implements().get("submit"):
                    return self.error(
                        f"{step.key} needs a facility that generates observation plans"
                    )
                if (
                    step.auto_send
                    and not (body.mode == "rehearsal" and body.dry_run)
                    and not (
                        api.implements().get("send") and api.implements().get("remove")
                    )
                ):
                    return self.error(
                        f"{step.key} needs a facility that supports sending and removing plans"
                    )
                try:
                    schema = await session.run_sync(
                        lambda _, api=api, instrument=instrument: (
                            api.custom_json_schema(
                                instrument, self.associated_user_object
                            )
                        )
                    )
                except AttributeError:
                    schema = api.form_json_schema
                now = utcnow_naive()
                try:
                    jsonschema.validate(
                        plan_payload(
                            step,
                            now,
                            now + timedelta(hours=1),
                            f"campaign-1-{step.key}",
                        ),
                        schema,
                    )
                except jsonschema.ValidationError as exc:
                    return self.error(f"{step.key}: {exc.message}")

            await session.scalar(
                sa.select(Group.id).where(Group.id == group.id).with_for_update()
            )
            latest_version = await session.scalar(
                sa.select(sa.func.max(CampaignPlan.version)).where(
                    CampaignPlan.group_id == group.id,
                    CampaignPlan.trigger_type == body.trigger_type,
                    CampaignPlan.mode == body.mode,
                )
            )
            plan = CampaignPlan(
                group_id=group.id,
                enabled=body.enabled,
                trigger_type=body.trigger_type,
                mode=body.mode,
                version=(latest_version or 0) + 1,
                definition=body.model_dump(mode="json"),
            )
            session.add(plan)
            await session.commit()
            return self.success(data=plan)


class CampaignHandler(BaseHandler):
    @auth_or_token
    async def get(self, event_id: int):
        """
        ---
        summary: List coordinated campaigns for an event
        tags:
          - gcn events
        responses:
          200:
            description: Visible campaigns and their facility steps
        """
        async with self.AsyncSession() as session:
            result = await session.scalars(
                Campaign.select(session.user_or_token)
                .where(Campaign.event_id == int(event_id))
                .options(
                    selectinload(Campaign.plan),
                    selectinload(Campaign.steps).selectinload(CampaignStep.request),
                )
            )
            campaigns = result.unique().all()
            actor = session.user_or_token
            admin_groups = set()
            if campaigns and {MANAGE, "System admin"} & set(
                self.current_user.permissions
            ):
                admin_groups = set(
                    await session.scalars(
                        Group.select(actor, mode="update", columns=[Group.id]).where(
                            Group.id.in_({campaign.group_id for campaign in campaigns})
                        )
                    )
                )
            return self.success(
                data=[
                    {
                        **campaign.to_dict(),
                        "plan_version": campaign.plan.version,
                        "dry_run": is_dry_run(campaign),
                        "can_manage": campaign.group_id in admin_groups,
                        "steps": [
                            {
                                **step.to_dict(),
                                **{
                                    key: settings.get(key)
                                    for key in (
                                        "phase",
                                        "start_minute",
                                        "end_minute",
                                        "allocation_id",
                                        "start_after",
                                        "fallback_for",
                                        "cancel_if_observed",
                                        "auto_send",
                                        "counterpart",
                                        "check_observability",
                                    )
                                },
                                "request_status": (
                                    step.request.status if step.request else None
                                ),
                            }
                            for step, settings in zip(
                                campaign.steps,
                                (
                                    CampaignStepInput.model_validate(item).model_dump()
                                    for item in campaign.plan.definition["steps"]
                                ),
                                strict=True,
                            )
                        ],
                    }
                    for campaign in campaigns
                ]
            )


class CampaignDecisionHandler(BaseHandler):
    @permissions([MANAGE])
    async def post(self, campaign_id: int, *, body: CampaignDecision = None):
        """
        ---
        summary: Approve or stop a coordinated campaign, or confirm a facility execution
        tags:
          - gcn events
        responses:
          200:
            description: Campaign decision recorded
        """
        body = self.parse_body(CampaignDecision)
        async with self.AsyncSession() as session:
            actor = session.user_or_token
            campaign_id = int(campaign_id)
            visible = await session.scalar(
                Campaign.select(actor).where(Campaign.id == campaign_id)
            )
            if visible is None:
                return self.error("Campaign not found", status=404)
            group_id = await session.scalar(
                Group.select(actor, mode="update").where(Group.id == visible.group_id)
            )
            if group_id is None:
                return self.error("Group admin access required", status=403)
            campaign = await session.scalar(
                sa.select(Campaign)
                .where(Campaign.id == campaign_id)
                .options(
                    selectinload(Campaign.event).selectinload(GcnEvent._tags),
                    selectinload(Campaign.plan),
                )
                .execution_options(populate_existing=True)
                .with_for_update()
            )
            if campaign is None:
                return self.error("Campaign not found", status=404)
            now = utcnow_naive()
            user_id = UserAccessControl.user_id_from_user_or_token(actor)
            if body.action == "approve":
                end = max(
                    step["end_minute"] for step in campaign.plan.definition["steps"]
                )
                if (
                    campaign.state != "pending"
                    or campaign.stopped_at
                    or campaign.event.retracted
                    or campaign.localization_id is None
                    or now >= campaign.event.dateobs + timedelta(minutes=end)
                ):
                    return self.error("Campaign cannot be approved", status=409)
                definition = CampaignPlanInput.model_validate(campaign.plan.definition)
                if definition.criteria.require_broker_match:
                    match = await session.run_sync(
                        lambda sync: broker_counterpart(
                            sync,
                            definition.broker_filter_ids,
                            campaign.group_id,
                            campaign.event.dateobs,
                            campaign.localization_id,
                        )
                    )
                    if match is None:
                        return self.error(
                            "No eligible broker counterpart match remains", status=409
                        )
                campaign.state = "active"
                campaign.approved_by_id = user_id
                campaign.approved_at = now
            elif body.action == "stop":
                if campaign.state not in {"pending", "active"} or campaign.stopped_at:
                    return self.error(
                        "Campaign has already ended or is stopping", status=409
                    )
                campaign.stopped_by_id = user_id
                campaign.stopped_at = now
                campaign.stop_reason = "Stopped by an operator"
            elif body.action == "simulate_execution":
                if campaign.mode != "rehearsal":
                    return self.error(
                        "Execution simulation is only permitted for rehearsal campaigns",
                        status=400,
                    )
                if campaign.state != "active" or campaign.stopped_at:
                    return self.error(
                        "Campaign must be active to simulate execution", status=409
                    )
                step = await session.scalar(
                    sa.select(CampaignStep)
                    .where(
                        CampaignStep.campaign_id == campaign.id,
                        CampaignStep.key == body.step,
                    )
                    .options(selectinload(CampaignStep.request))
                )
                if step is None or step.state not in {"planned", "queued"}:
                    return self.error("A planned or queued rehearsal step is required")
                if not is_dry_run(campaign) and (
                    step.state == "queued"
                    or (step.request and step.request.status in SUBMITTED)
                ):
                    return self.error(
                        "This step is in the facility queue: stop the campaign or confirm the real execution",
                        status=409,
                    )
                if body.outcome == "observed":
                    step.state = "observed"
                    step.message = "Simulated execution recorded during rehearsal"
                    step.evidence = {
                        "observations": [],
                        "source": "rehearsal",
                        "simulated_by_id": user_id,
                        "simulated_at": now.isoformat(),
                    }
                else:
                    step.state = "failed"
                    step.message = "Simulated failure recorded during rehearsal"
                    step.evidence = {
                        "observations": [],
                        "source": "rehearsal",
                        "outcome": "failed",
                        "simulated_by_id": user_id,
                        "simulated_at": now.isoformat(),
                    }
            else:
                step = await session.scalar(
                    sa.select(CampaignStep)
                    .where(
                        CampaignStep.campaign_id == campaign.id,
                        CampaignStep.key == body.step,
                    )
                    .options(selectinload(CampaignStep.request))
                )
                if (
                    step is None
                    or step.request is None
                    or not body.observation_ids
                    or step.state
                    in (TERMINAL_STEPS - {"expired", "observed"})
                    | {"sending", "canceling"}
                    or step.request.status not in SUBMITTED
                ):
                    return self.error(
                        "A submitted step and executed observation IDs are required"
                    )
                evidence = await session.run_sync(
                    lambda sync: observation_evidence(
                        sync, step.request, body.observation_ids
                    )
                )
                if {item["observation_id"] for item in evidence} != set(
                    body.observation_ids
                ):
                    return self.error(
                        "Execution must match the instrument, planned fields, filters, and window"
                    )
                if step.state != "observed":
                    step.state = "observed"
                    step.evidence = {
                        "observations": evidence,
                        "source": "operator",
                        "confirmed_by_id": user_id,
                        "confirmed_at": now.isoformat(),
                    }

            await session.commit()
            return self.success(data={"id": campaign.id, "state": campaign.state})
