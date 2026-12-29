import base64
import binascii
import os
from copy import deepcopy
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
    CampaignDataProduct,
    CampaignPlan,
    CampaignPlanSubscription,
    CampaignStep,
    CampaignStepFollowup,
    DefaultObservationPlanRequest,
    EventObservationPlan,
    Filter,
    FollowupRequest,
    GcnEvent,
    GcnEventObj,
    Group,
    Instrument,
    ObservationPlanRequest,
    User,
)
from ...utils.campaign import (
    DRY_RUN_SUBMITTED,
    MANAGE,
    REMOVED,
    SUBMITTED,
    _sync_step_execution,
    classify_followup_status,
    followup_payload,
    is_dry_run,
    observation_evidence,
    plan_payload,
)
from ...utils.campaign_counterpart import broker_counterpart
from ...utils.campaign_rules import (
    MAX_QUICKLOOK_BYTES,
    TERMINAL_STEPS,
    CampaignDataProductInput,
    CampaignDecision,
    CampaignPlanFromDefaultInput,
    CampaignPlanInput,
    CampaignPlanSubscriptionInput,
    CampaignStepInput,
    default_observation_plan_to_campaign_plan_payload,
)
from ...utils.naive_datetime import utcnow_naive
from ...utils.target_visibility import observability_inputs
from ..base import BaseHandler

_, cfg = load_env()


async def _validate_and_create_campaign_plan(
    handler, session, actor, group, body: CampaignPlanInput
):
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
            return (
                None,
                "Filters must belong to an active broker and be accessible in the campaign group",
            )

    is_rehearsal_dry_run = body.mode == "rehearsal" and body.dry_run
    for step in body.steps:
        allocation = await session.scalar(
            Allocation.select(actor)
            .where(
                Allocation.id == step.allocation_id,
                Allocation.group_id == group.id,
            )
            .options(
                selectinload(Allocation.instrument).selectinload(Instrument.telescope)
            )
        )
        if allocation is None:
            return None, f"{step.key} needs an allocation in the campaign group"
        instrument = allocation.instrument
        if step.check_observability and observability_inputs(instrument) is None:
            return (
                None,
                f"{step.key} needs an ACROSS mapping or a fixed ground site",
            )
        now = utcnow_naive()
        if step.request_kind == "followup":
            api = instrument.api_class if instrument.api_classname else None
            if api is None or not api.implements().get("submit"):
                return (
                    None,
                    f"{step.key} needs a facility that supports follow-up requests",
                )
            if (
                step.auto_send
                and not is_rehearsal_dry_run
                and not api.implements().get("delete")
            ):
                return (
                    None,
                    f"{step.key} needs a facility that supports canceling follow-up requests",
                )
            try:
                schema = await session.run_sync(
                    lambda _, api=api, instrument=instrument: api.custom_json_schema(
                        instrument, handler.associated_user_object
                    )
                )
            except AttributeError:
                schema = api.form_json_schema
            try:
                jsonschema.validate(
                    followup_payload(step, now, now + timedelta(hours=1), api, schema),
                    schema,
                )
            except (
                jsonschema.ValidationError,
                ValueError,
                KeyError,
                TypeError,
            ) as exc:
                detail = getattr(exc, "message", str(exc))
                return None, f"{step.key}: {detail}"
        else:
            if (
                step.counterpart
                and not cfg["app.observation_plan.use_skyportal_fields"]
            ):
                return None, f"{step.key} needs SkyPortal instrument fields"
            api = (
                instrument.api_class_obsplan
                if instrument.api_classname_obsplan
                else None
            )
            if api is None or not api.implements().get("submit"):
                return (
                    None,
                    f"{step.key} needs a facility that generates observation plans",
                )
            if (
                step.auto_send
                and not is_rehearsal_dry_run
                and not (
                    api.implements().get("send") and api.implements().get("remove")
                )
            ):
                return (
                    None,
                    f"{step.key} needs a facility that supports sending and removing plans",
                )
            try:
                schema = await session.run_sync(
                    lambda _, api=api, instrument=instrument: api.custom_json_schema(
                        instrument, handler.associated_user_object
                    )
                )
            except AttributeError:
                schema = api.form_json_schema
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
                return None, f"{step.key}: {exc.message}"

    await session.scalar(
        sa.select(Group.id).where(Group.id == group.id).with_for_update()
    )
    prev_plan = await session.scalar(
        sa.select(CampaignPlan)
        .where(
            CampaignPlan.group_id == group.id,
            CampaignPlan.trigger_type == body.trigger_type,
            CampaignPlan.mode == body.mode,
            CampaignPlan.plan_key == body.plan_key,
        )
        .order_by(CampaignPlan.version.desc())
        .limit(1)
    )
    plan = CampaignPlan(
        group_id=group.id,
        enabled=body.enabled,
        trigger_type=body.trigger_type,
        mode=body.mode,
        plan_key=body.plan_key,
        version=(prev_plan.version if prev_plan is not None else 0) + 1,
        definition=body.model_dump(mode="json"),
    )
    session.add(plan)
    if prev_plan is not None:
        await session.flush()
        prev_subs = (
            await session.scalars(
                sa.select(CampaignPlanSubscription).where(
                    CampaignPlanSubscription.plan_id == prev_plan.id
                )
            )
        ).all()
        for prev_sub in prev_subs:
            session.add(
                CampaignPlanSubscription(
                    plan_id=plan.id,
                    user_id=prev_sub.user_id,
                    notify_on=prev_sub.notify_on,
                )
            )
    await session.commit()
    return plan, None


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
            plan, err = await _validate_and_create_campaign_plan(
                self, session, actor, group, body
            )
            if err is not None:
                return self.error(err)
            return self.success(data=plan)


class CampaignPlanFromDefaultHandler(BaseHandler):
    @permissions([MANAGE])
    async def post(self, group_id: int, *, body: CampaignPlanFromDefaultInput = None):
        """
        ---
        summary: Create a coordinated campaign plan by copying an existing default observation plan
        tags:
          - gcn events
        responses:
          200:
            description: Saved campaign plan version copied from the default observation plan
        """
        body = self.parse_body(CampaignPlanFromDefaultInput)
        group_id_int = int(group_id)
        async with self.AsyncSession() as session:
            actor = session.user_or_token
            group = await session.scalar(
                Group.select(actor, mode="update").where(Group.id == group_id_int)
            )
            if group is None:
                return self.error("Group admin access required", status=403)

            default_plan = await session.scalar(
                DefaultObservationPlanRequest.select(actor)
                .where(
                    DefaultObservationPlanRequest.id == body.default_observation_plan_id
                )
                .options(selectinload(DefaultObservationPlanRequest.allocation))
            )
            if default_plan is None:
                return self.error("Default observation plan not found", status=404)
            if (
                default_plan.allocation is None
                or default_plan.allocation.group_id != group.id
            ):
                return self.error(
                    "Default observation plan allocation must belong to the campaign group",
                    status=400,
                )

            try:
                raw_plan = default_observation_plan_to_campaign_plan_payload(
                    default_plan,
                    group_id=group.id,
                    plan_key=body.plan_key,
                    trigger_type=body.trigger_type,
                    mode=body.mode,
                    dry_run=body.dry_run,
                    enabled=body.enabled,
                    phase=body.phase,
                    start_minute=body.start_minute,
                    end_minute=body.end_minute,
                    step_key=body.step_key,
                    auto_send=body.auto_send,
                    criteria_overrides=body.criteria,
                )
            except ValueError as e:
                return self.error(str(e))
            plan, err = await _validate_and_create_campaign_plan(
                self,
                session,
                actor,
                group,
                self._validate(CampaignPlanInput, raw_plan),
            )
            if err is not None:
                return self.error(err)
            return self.success(data=plan)


def serialize_data_product(product, is_public=False):
    return {
        "id": product.id,
        "campaign_id": product.campaign_id,
        "step_id": product.step_id,
        "step_key": product.step.key if product.step else None,
        "instrument_id": product.instrument_id,
        "instrument_name": product.instrument.name if product.instrument else None,
        "product_type": product.product_type,
        "title": product.title,
        "url": product.url,
        "doi": product.doi,
        "doi_url": f"https://doi.org/{product.doi}" if product.doi else None,
        "archive_name": product.archive_name,
        "facility_credit": product.facility_credit,
        "released_at": product.released_at.isoformat() if product.released_at else None,
        "attachment_name": product.attachment_name,
        "download_url": (
            f"/public/campaigns/{product.campaign_id}/products/{product.id}/download"
            if is_public and product.attachment_name
            else None
        ),
        "meta": product.meta,
    }


class CampaignHandler(BaseHandler):
    @auth_or_token
    async def get(self, event_id: int | None = None):
        """
        ---
        summary: List coordinated observing campaigns
        description: List visible coordinated observing campaigns across all events or for a specific GCN event
        tags:
          - gcn events
        parameters:
          - in: query
            name: state
            nullable: true
            schema:
              type: string
            description: Optional campaign state filter (e.g. pending, active, closed, stopped)
          - in: query
            name: trigger_type
            nullable: true
            schema:
              type: string
            description: Optional trigger type filter (e.g. gw, neutrino, grb, galactic_sn)
        responses:
          200:
            description: Visible campaigns and their facility steps
        """
        state_filter = self.get_query_argument("state", None)
        trigger_type_filter = self.get_query_argument("trigger_type", None)
        async with self.AsyncSession() as session:
            stmt = Campaign.select(session.user_or_token).options(
                selectinload(Campaign.event),
                selectinload(Campaign.group),
                selectinload(Campaign.plan),
                selectinload(Campaign.steps).selectinload(CampaignStep.request),
                selectinload(Campaign.steps).selectinload(
                    CampaignStep.followup_request
                ),
                selectinload(Campaign.steps)
                .selectinload(CampaignStep.followups)
                .selectinload(CampaignStepFollowup.followup_request),
                selectinload(Campaign.data_products).selectinload(
                    CampaignDataProduct.instrument
                ),
                selectinload(Campaign.data_products).selectinload(
                    CampaignDataProduct.step
                ),
            )
            if event_id is not None:
                stmt = stmt.where(Campaign.event_id == int(event_id))
            else:
                stmt = stmt.order_by(
                    Campaign.created_at.desc(), Campaign.id.desc()
                ).limit(200)
            if state_filter:
                stmt = stmt.where(Campaign.state == state_filter)
            if trigger_type_filter:
                stmt = stmt.where(Campaign.trigger_type == trigger_type_filter)
            result = await session.scalars(stmt)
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
            alloc_ids = {
                item["allocation_id"]
                for campaign in campaigns
                for item in (campaign.plan.definition or {}).get("steps", [])
                if "allocation_id" in item
            }
            instrument_names = {}
            instrument_ids = {}
            if alloc_ids:
                alloc_rows = (
                    await session.scalars(
                        Allocation.select(actor)
                        .where(Allocation.id.in_(alloc_ids))
                        .options(selectinload(Allocation.instrument))
                    )
                ).all()
                instrument_names = {
                    alloc.id: alloc.instrument.name
                    for alloc in alloc_rows
                    if alloc.instrument is not None
                }
                instrument_ids = {
                    alloc.id: alloc.instrument_id
                    for alloc in alloc_rows
                    if alloc.instrument_id is not None
                }
            adoptable_by_instrument: dict[tuple[int, int], list[dict]] = {}
            adoptable_followups_by_instrument: dict[tuple[int, int], list[dict]] = {}
            if event_id is not None and campaigns and admin_groups:
                already_linked = sa.select(CampaignStep.request_id).where(
                    CampaignStep.request_id.isnot(None)
                )
                event_obsplans = (
                    (
                        await session.scalars(
                            ObservationPlanRequest.select(actor)
                            .where(
                                ObservationPlanRequest.gcnevent_id == int(event_id),
                                ObservationPlanRequest.allocation_id.in_(
                                    sa.select(Allocation.id).where(
                                        Allocation.group_id.in_(admin_groups)
                                    )
                                ),
                                ObservationPlanRequest.id.notin_(already_linked),
                            )
                            .options(
                                selectinload(
                                    ObservationPlanRequest.allocation
                                ).selectinload(Allocation.instrument),
                                selectinload(ObservationPlanRequest.requester),
                            )
                            .order_by(ObservationPlanRequest.created_at.desc())
                        )
                    )
                    .unique()
                    .all()
                )
                for req in event_obsplans:
                    if (
                        req.status in REMOVED
                        or req.status == "failed to process"
                        or req.status.startswith("rejected")
                    ):
                        continue
                    inst = req.allocation.instrument if req.allocation else None
                    inst_id = req.allocation.instrument_id if req.allocation else None
                    if inst_id is None:
                        continue
                    adoptable_by_instrument.setdefault(
                        (inst_id, req.allocation.group_id), []
                    ).append(
                        {
                            "id": req.id,
                            "allocation_id": req.allocation_id,
                            "instrument_id": inst_id,
                            "instrument_name": inst.name if inst else None,
                            "status": req.status,
                            "queue_name": (req.payload or {}).get("queue_name"),
                            "requester_username": (
                                req.requester.username if req.requester else None
                            ),
                            "created_at": (
                                req.created_at.isoformat() if req.created_at else None
                            ),
                        }
                    )

                followup_inst_ids = {
                    instrument_ids.get(s.get("allocation_id"))
                    for campaign in campaigns
                    if campaign.group_id in admin_groups
                    for s in (campaign.plan.definition or {}).get("steps", [])
                    if s.get("request_kind") == "followup"
                } - {None}
                event_dateobs = (
                    campaigns[0].event.dateobs if campaigns[0].event else None
                )
                if followup_inst_ids and event_dateobs is not None:
                    already_linked_fup = sa.select(
                        CampaignStep.followup_request_id
                    ).where(CampaignStep.followup_request_id.isnot(None))
                    already_fanned_out = sa.select(
                        CampaignStepFollowup.followup_request_id
                    ).where(CampaignStepFollowup.followup_request_id.isnot(None))
                    event_obj_ids = sa.select(GcnEventObj.obj_id).where(
                        GcnEventObj.dateobs == event_dateobs
                    )
                    matching_fup_alloc_ids = sa.select(Allocation.id).where(
                        Allocation.instrument_id.in_(followup_inst_ids),
                        Allocation.group_id.in_(admin_groups),
                    )
                    event_followups = (
                        (
                            await session.scalars(
                                FollowupRequest.select(actor)
                                .where(
                                    FollowupRequest.allocation_id.in_(
                                        matching_fup_alloc_ids
                                    ),
                                    FollowupRequest.obj_id.in_(event_obj_ids),
                                    FollowupRequest.id.notin_(already_linked_fup),
                                    FollowupRequest.id.notin_(already_fanned_out),
                                )
                                .options(
                                    selectinload(
                                        FollowupRequest.allocation
                                    ).selectinload(Allocation.instrument),
                                    selectinload(FollowupRequest.requester),
                                )
                                .order_by(FollowupRequest.created_at.desc())
                                .limit(50)
                            )
                        )
                        .unique()
                        .all()
                    )
                    for fup in event_followups:
                        if classify_followup_status(fup.status) in {
                            "canceled",
                            "failed",
                        }:
                            continue
                        inst = fup.allocation.instrument if fup.allocation else None
                        inst_id = (
                            fup.allocation.instrument_id if fup.allocation else None
                        )
                        if inst_id is None:
                            continue
                        adoptable_followups_by_instrument.setdefault(
                            (inst_id, fup.allocation.group_id), []
                        ).append(
                            {
                                "id": fup.id,
                                "obj_id": fup.obj_id,
                                "allocation_id": fup.allocation_id,
                                "instrument_id": inst_id,
                                "instrument_name": inst.name if inst else None,
                                "status": fup.status,
                                "requester_username": (
                                    fup.requester.username if fup.requester else None
                                ),
                                "created_at": (
                                    fup.created_at.isoformat()
                                    if fup.created_at
                                    else None
                                ),
                            }
                        )
            plan_ids = {campaign.plan_id for campaign in campaigns}
            user_id = UserAccessControl.user_id_from_user_or_token(actor)
            my_subscriptions = {}
            if plan_ids and user_id is not None:
                sub_rows = (
                    await session.scalars(
                        sa.select(CampaignPlanSubscription).where(
                            CampaignPlanSubscription.plan_id.in_(plan_ids),
                            CampaignPlanSubscription.user_id == user_id,
                        )
                    )
                ).all()
                my_subscriptions = {sub.plan_id: sub.notify_on for sub in sub_rows}
            return self.success(
                data=[
                    {
                        **campaign.to_dict(),
                        "group_name": (
                            campaign.group.name
                            if campaign.group is not None
                            else f"Group {campaign.group_id}"
                        ),
                        "event_dateobs": (
                            campaign.event.dateobs.isoformat()
                            if campaign.event is not None
                            else None
                        ),
                        "event_aliases": (
                            list(campaign.event.aliases or [])
                            if campaign.event is not None
                            else []
                        ),
                        "plan_key": campaign.plan.plan_key,
                        "plan_version": campaign.plan.version,
                        "decision_mode": (campaign.plan.definition or {}).get(
                            "decision_mode", "execute"
                        ),
                        "dry_run": is_dry_run(campaign),
                        "can_manage": campaign.group_id in admin_groups,
                        "my_notification_subscription": my_subscriptions.get(
                            campaign.plan_id
                        ),
                        "public_url": (
                            f"/public/campaigns/{campaign.id}"
                            if campaign.is_public
                            else None
                        ),
                        "public_event_url": (
                            f"/public/gcn/{campaign.event.dateobs.isoformat()}"
                            if campaign.is_public and campaign.event
                            else None
                        ),
                        "data_products": [
                            serialize_data_product(
                                product, is_public=campaign.is_public
                            )
                            for product in campaign.data_products
                        ],
                        "adoptable_observation_plans": (
                            [
                                item
                                for inst_id in {
                                    instrument_ids.get(s.get("allocation_id"))
                                    for s in (campaign.plan.definition or {}).get(
                                        "steps", []
                                    )
                                    if s.get("request_kind", "observation_plan")
                                    == "observation_plan"
                                }
                                if inst_id is not None
                                for item in adoptable_by_instrument.get(
                                    (inst_id, campaign.group_id), []
                                )
                            ]
                            if campaign.group_id in admin_groups
                            else []
                        ),
                        "adoptable_followup_requests": (
                            [
                                item
                                for inst_id in {
                                    instrument_ids.get(s.get("allocation_id"))
                                    for s in (campaign.plan.definition or {}).get(
                                        "steps", []
                                    )
                                    if s.get("request_kind") == "followup"
                                }
                                if inst_id is not None
                                for item in adoptable_followups_by_instrument.get(
                                    (inst_id, campaign.group_id), []
                                )
                            ]
                            if campaign.group_id in admin_groups
                            else []
                        ),
                        "steps": [
                            {
                                **{
                                    key: value
                                    for key, value in step.to_dict().items()
                                    if key not in {"request", "followup_request"}
                                },
                                **{
                                    key: settings.get(key)
                                    for key in (
                                        "phase",
                                        "request_kind",
                                        "start_minute",
                                        "end_minute",
                                        "allocation_id",
                                        "start_after",
                                        "fallback_for",
                                        "cancel_if_observed",
                                        "auto_send",
                                        "require_approval",
                                        "approval_timeout_minutes",
                                        "counterpart",
                                        "max_candidates",
                                        "candidate_ranking",
                                        "cancel_on_confirmed_counterpart",
                                        "check_observability",
                                        "min_observed_fraction",
                                        "require_quality_check",
                                        "accepted_quality",
                                    )
                                },
                                "instrument_id": instrument_ids.get(
                                    settings.get("allocation_id")
                                ),
                                "instrument_name": instrument_names.get(
                                    settings.get("allocation_id")
                                ),
                                "request_status": (
                                    step.request.status if step.request else None
                                ),
                                "followup_request_status": (
                                    step.followup_request.status
                                    if step.followup_request
                                    else None
                                ),
                                "followups": [
                                    {
                                        "id": child.id,
                                        "obj_id": child.obj_id,
                                        "followup_request_id": child.followup_request_id,
                                        "state": child.state,
                                        "status": (
                                            child.followup_request.status
                                            if child.followup_request
                                            else None
                                        ),
                                        "message": child.message,
                                    }
                                    for child in step.followups
                                ],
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
        summary: Approve or stop a campaign, approve, reject, or send a step, record quality, or confirm execution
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
            step_defs = {
                item["key"]: CampaignStepInput.model_validate(item)
                for item in campaign.plan.definition["steps"]
            }

            if body.action == "approve":
                end = max(s.end_minute for s in step_defs.values())
                if (
                    campaign.state != "pending"
                    or campaign.stopped_at
                    or campaign.event.retracted
                    or campaign.localization_id is None
                    or now >= campaign.event.dateobs + timedelta(minutes=end)
                ):
                    return self.error("Campaign cannot be approved", status=409)
                definition = CampaignPlanInput.model_validate(campaign.plan.definition)
                if getattr(definition.criteria, "require_broker_match", False):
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
            elif body.action == "publish":
                campaign.is_public = True
            elif body.action == "unpublish":
                campaign.is_public = False
            elif body.action in {"approve_step", "reject_step", "send_step"}:
                if campaign.state != "active" or campaign.stopped_at:
                    return self.error(
                        "Campaign must be active to decide a step", status=409
                    )
                step = await session.scalar(
                    sa.select(CampaignStep).where(
                        CampaignStep.campaign_id == campaign.id,
                        CampaignStep.key == body.step,
                    )
                )
                if step is None or step.key not in step_defs:
                    return self.error("Campaign step not found", status=404)
                if body.action == "approve_step":
                    if step.state != "awaiting_approval":
                        return self.error(
                            "Step is not awaiting trigger advocate approval",
                            status=409,
                        )
                    step.approved_by_id = user_id
                    step.approved_at = now
                    step.state = "waiting"
                    step.message = None
                elif body.action == "send_step":
                    if step.state != "planned" or step.followup_request_id is None:
                        return self.error(
                            "Only a planned follow-up request can be sent",
                            status=409,
                        )
                    step.context = {
                        **(step.context or {}),
                        "send_requested": {
                            "by_id": user_id,
                            "at": now.isoformat(),
                        },
                    }
                    step.message = "Sending to the facility"
                else:
                    if step.state not in {"waiting", "awaiting_approval"}:
                        return self.error(
                            "Only waiting or awaiting-approval steps can be rejected",
                            status=409,
                        )
                    step.state = "canceled"
                    step.message = "Rejected by trigger advocate"
            elif body.action == "adopt_request":
                if campaign.state not in {"pending", "active"} or campaign.stopped_at:
                    return self.error(
                        "Campaign must be pending or active to adopt an existing request",
                        status=409,
                    )
                step = await session.scalar(
                    sa.select(CampaignStep)
                    .where(
                        CampaignStep.campaign_id == campaign.id,
                        CampaignStep.key == body.step,
                    )
                    .options(
                        selectinload(CampaignStep.request),
                        selectinload(CampaignStep.followup_request),
                    )
                )
                if step is None or step.key not in step_defs:
                    return self.error("Campaign step not found", status=404)
                if (
                    step.request_id is not None
                    or step.followup_request_id is not None
                    or step.state not in {"waiting", "awaiting_approval", "expired"}
                ):
                    return self.error(
                        "Only an unattached waiting, awaiting-approval, or expired step can adopt an existing request",
                        status=409,
                    )
                step_def = step_defs[step.key]
                if step_def.max_candidates > 1:
                    return self.error(
                        "A step with several candidates cannot adopt an existing request",
                        status=400,
                    )
                step_alloc = await session.scalar(
                    sa.select(Allocation).where(Allocation.id == step_def.allocation_id)
                )
                if step_alloc is None:
                    return self.error("Step allocation not found", status=404)

                if step_def.request_kind == "observation_plan":
                    if body.request_id is None:
                        return self.error(
                            "request_id is required to adopt an observation plan",
                            status=400,
                        )
                    obs_req = await session.scalar(
                        ObservationPlanRequest.select(actor)
                        .where(ObservationPlanRequest.id == body.request_id)
                        .options(
                            selectinload(ObservationPlanRequest.allocation),
                            selectinload(
                                ObservationPlanRequest.observation_plans
                            ).selectinload(EventObservationPlan.planned_observations),
                        )
                    )
                    if obs_req is None:
                        return self.error(
                            "Observation plan request not found", status=404
                        )
                    if obs_req.gcnevent_id != campaign.event_id:
                        return self.error(
                            "Observation plan request must belong to the same GCN event",
                            status=400,
                        )
                    if (
                        obs_req.allocation is None
                        or obs_req.allocation.instrument_id != step_alloc.instrument_id
                        or obs_req.allocation.group_id != campaign.group_id
                    ):
                        return self.error(
                            "Observation plan request must use the same instrument and group as the campaign step",
                            status=400,
                        )
                    existing_step_id = await session.scalar(
                        sa.select(CampaignStep.id).where(
                            CampaignStep.request_id == obs_req.id
                        )
                    )
                    if existing_step_id is not None:
                        return self.error(
                            "Observation plan request is already attached to a campaign step",
                            status=409,
                        )
                    if (
                        obs_req.status in REMOVED
                        or obs_req.status == "failed to process"
                        or obs_req.status.startswith("rejected")
                    ):
                        return self.error(
                            "Canceled or failed observation plans cannot be adopted",
                            status=409,
                        )
                    if is_dry_run(campaign) and obs_req.status in SUBMITTED - {
                        DRY_RUN_SUBMITTED
                    }:
                        return self.error(
                            "A dry-run campaign cannot adopt a request already sent to the facility",
                            status=409,
                        )
                    step.request_id = obs_req.id
                    step.request = obs_req
                    if obs_req.status in SUBMITTED:
                        step.state = "queued"
                    elif obs_req.status == "complete":
                        step.state = "planned"
                    else:
                        step.state = "planning"
                    step.context = {
                        **(step.context or {}),
                        "adopted_request": {
                            "request_id": obs_req.id,
                            "by_id": user_id,
                            "at": now.isoformat(),
                        },
                    }
                    step.message = f"Adopted existing observation plan #{obs_req.id}"
                    await session.run_sync(
                        lambda sync: _sync_step_execution(sync, step_def, step)
                    )
                else:
                    if body.followup_request_id is None:
                        return self.error(
                            "followup_request_id is required to adopt a follow-up request",
                            status=400,
                        )
                    fup_req = await session.scalar(
                        FollowupRequest.select(actor)
                        .where(FollowupRequest.id == body.followup_request_id)
                        .options(selectinload(FollowupRequest.allocation))
                    )
                    if fup_req is None:
                        return self.error("Follow-up request not found", status=404)
                    if (
                        fup_req.allocation is None
                        or fup_req.allocation.instrument_id != step_alloc.instrument_id
                        or fup_req.allocation.group_id != campaign.group_id
                    ):
                        return self.error(
                            "Follow-up request must use the same instrument and group as the campaign step",
                            status=400,
                        )
                    if fup_req.created_at < campaign.event.dateobs:
                        return self.error(
                            "Follow-up request was made before this GCN event",
                            status=400,
                        )
                    existing_step_id = await session.scalar(
                        sa.select(CampaignStep.id)
                        .outerjoin(
                            CampaignStepFollowup,
                            CampaignStepFollowup.step_id == CampaignStep.id,
                        )
                        .where(
                            sa.or_(
                                CampaignStep.followup_request_id == fup_req.id,
                                CampaignStepFollowup.followup_request_id == fup_req.id,
                            )
                        )
                        .limit(1)
                    )
                    if existing_step_id is not None:
                        return self.error(
                            "Follow-up request is already attached to a campaign step",
                            status=409,
                        )
                    kind = classify_followup_status(fup_req.status)
                    if kind in {"canceled", "failed"}:
                        return self.error(
                            "Canceled or failed follow-up requests cannot be adopted",
                            status=409,
                        )
                    if (
                        is_dry_run(campaign)
                        and kind in {"queued", "pending"}
                        and fup_req.status != DRY_RUN_SUBMITTED
                    ):
                        return self.error(
                            "A dry-run campaign cannot adopt a request already sent to the facility",
                            status=409,
                        )
                    step.followup_request_id = fup_req.id
                    step.followup_request = fup_req
                    if kind == "observed":
                        step.state = "observed"
                        step.evidence = {
                            "followup_request_id": fup_req.id,
                            "status": fup_req.status,
                            "source": "facility",
                        }
                    elif kind in {"queued", "pending"}:
                        step.state = "queued"
                    else:
                        step.state = "planned"
                    assoc = await session.scalar(
                        sa.select(GcnEventObj).where(
                            GcnEventObj.dateobs == campaign.event.dateobs,
                            GcnEventObj.obj_id == fup_req.obj_id,
                        )
                    )
                    counterpart_ctx = {"obj_id": fup_req.obj_id}
                    if assoc is not None and assoc.status in (
                        {"confirmed"}
                        if step_def.counterpart == "confirmed"
                        else {"pending", "confirmed"}
                    ):
                        counterpart_ctx["association_id"] = assoc.id
                    step.context = {
                        **(step.context or {}),
                        "counterpart": counterpart_ctx,
                        "adopted_request": {
                            "followup_request_id": fup_req.id,
                            "by_id": user_id,
                            "at": now.isoformat(),
                        },
                    }
                    step.message = f"Adopted existing follow-up request #{fup_req.id}"
            elif body.action == "detach_request":
                if campaign.state not in {"pending", "active"} or campaign.stopped_at:
                    return self.error(
                        "Campaign must be pending or active to detach an adopted request",
                        status=409,
                    )
                step = await session.scalar(
                    sa.select(CampaignStep).where(
                        CampaignStep.campaign_id == campaign.id,
                        CampaignStep.key == body.step,
                    )
                )
                if step is None or step.key not in step_defs:
                    return self.error("Campaign step not found", status=404)
                if not (step.context or {}).get("adopted_request"):
                    return self.error(
                        "Only manually adopted requests can be detached from a step",
                        status=409,
                    )
                if step.state in {"sending", "canceling"}:
                    return self.error(
                        "Wait for the facility to answer before detaching this request",
                        status=409,
                    )
                step.request_id = None
                step.followup_request_id = None
                step.state, step.message, step.context = "waiting", None, None
                step.approval_requested_at = step.approved_at = None
                step.approved_by_id = None
                step.evidence = None
                step.quality_state = None
                step.quality_report = None
            elif body.action == "record_quality":
                if body.quality_status is None:
                    return self.error("quality_status is required")
                step = await session.scalar(
                    sa.select(CampaignStep).where(
                        CampaignStep.campaign_id == campaign.id,
                        CampaignStep.key == body.step,
                    )
                )
                if step is None or step.state != "observed":
                    return self.error(
                        "Quality flags can only be recorded on an observed step",
                        status=409,
                    )
                step.quality_state = body.quality_status
                step.quality_report = {
                    "status": body.quality_status,
                    "flags": body.quality_flags or {},
                    "source": "operator",
                    "recorded_by_id": user_id,
                    "recorded_at": now.isoformat(),
                }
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
                step_def = step_defs[step.key]
                if body.outcome == "observed":
                    step.state = "observed"
                    step.message = "Simulated execution recorded during rehearsal"
                    step.evidence = {
                        "observations": [],
                        "source": "rehearsal",
                        "simulated_by_id": user_id,
                        "simulated_at": now.isoformat(),
                    }
                    if body.quality_status is not None:
                        step.quality_state = body.quality_status
                        step.quality_report = {
                            "status": body.quality_status,
                            "flags": body.quality_flags or {},
                            "source": "rehearsal",
                            "recorded_by_id": user_id,
                            "recorded_at": now.isoformat(),
                        }
                    elif step_def.require_quality_check:
                        step.quality_state = "pending"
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
                    .options(
                        selectinload(CampaignStep.request),
                        selectinload(CampaignStep.followup_request),
                    )
                )
                if step is None or step.key not in step_defs:
                    return self.error("Campaign step not found", status=404)
                step_def = step_defs[step.key]
                if step_def.request_kind == "followup":
                    if step.followup_request is None or step.state in (
                        TERMINAL_STEPS - {"expired", "observed"}
                    ) | {"sending", "canceling"}:
                        return self.error("A submitted follow-up step is required")
                    if step.state != "observed":
                        step.state = "observed"
                        step.evidence = {
                            "followup_request_id": step.followup_request.id,
                            "source": "operator",
                            "confirmed_by_id": user_id,
                            "confirmed_at": now.isoformat(),
                        }
                        if (
                            step_def.require_quality_check
                            and step.quality_state is None
                        ):
                            step.quality_state = "pending"
                else:
                    if (
                        step.request is None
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
                            sync,
                            step.request,
                            body.observation_ids,
                            min_observed_fraction=step_def.min_observed_fraction,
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
                        if (
                            step_def.require_quality_check
                            and step.quality_state is None
                        ):
                            step.quality_state = "pending"

            await session.commit()
            return self.success(
                data={
                    "id": campaign.id,
                    "state": campaign.state,
                    "is_public": campaign.is_public,
                }
            )


class CampaignDataProductHandler(BaseHandler):
    @auth_or_token
    async def get(self, campaign_id: int, product_id: int = None):
        """
        ---
        summary: List released data products linked to a campaign
        tags:
          - gcn events
        responses:
          200:
            description: Campaign data products and DOI links
        """
        async with self.AsyncSession() as session:
            campaign = await session.scalar(
                Campaign.select(session.user_or_token)
                .where(Campaign.id == int(campaign_id))
                .options(
                    selectinload(Campaign.data_products).selectinload(
                        CampaignDataProduct.instrument
                    ),
                    selectinload(Campaign.data_products).selectinload(
                        CampaignDataProduct.step
                    ),
                )
            )
            if campaign is None:
                return self.error("Campaign not found", status=404)
            products = campaign.data_products
            if product_id is not None:
                pid = int(str(product_id).lstrip("/"))
                product = next((p for p in products if p.id == pid), None)
                if product is None:
                    return self.error("Data product not found", status=404)
                return self.success(
                    data=serialize_data_product(product, is_public=campaign.is_public)
                )
            return self.success(
                data=[
                    serialize_data_product(product, is_public=campaign.is_public)
                    for product in products
                ]
            )

    @permissions([MANAGE])
    async def post(
        self,
        campaign_id: int,
        product_id: int = None,
        *,
        body: CampaignDataProductInput = None,
    ):
        """
        ---
        summary: Register a released archive link, DOI, or quick-look product for a campaign
        tags:
          - gcn events
        responses:
          200:
            description: Saved campaign data product
        """
        body = self.parse_body(CampaignDataProductInput)
        async with self.AsyncSession() as session:
            actor = session.user_or_token
            campaign = await session.scalar(
                Campaign.select(actor)
                .where(Campaign.id == int(campaign_id))
                .options(selectinload(Campaign.steps))
            )
            if campaign is None:
                return self.error("Campaign not found", status=404)
            group_id = await session.scalar(
                Group.select(actor, mode="update").where(Group.id == campaign.group_id)
            )
            if group_id is None:
                return self.error("Group admin access required", status=403)

            step_obj = None
            if body.step_key is not None:
                step_obj = next(
                    (s for s in campaign.steps if s.key == body.step_key), None
                )
                if step_obj is None:
                    return self.error(f"Unknown campaign step {body.step_key}")

            instrument_obj = None
            if body.instrument_id is not None:
                instrument_obj = await session.scalar(
                    Instrument.select(actor).where(Instrument.id == body.instrument_id)
                )
                if instrument_obj is None:
                    return self.error("Instrument not found", status=404)

            attachment_bytes = None
            attachment_name = None
            if body.attachment_base64 is not None:
                try:
                    attachment_bytes = base64.b64decode(
                        body.attachment_base64, validate=True
                    )
                except (binascii.Error, ValueError):
                    return self.error("Invalid base64 attachment payload")
                if len(attachment_bytes) > MAX_QUICKLOOK_BYTES:
                    return self.error("Quick-look attachment exceeds 10 MB limit")
                attachment_name = os.path.basename(body.attachment_name or "quicklook")

            user_id = UserAccessControl.user_id_from_user_or_token(actor)
            released_at = (
                body.released_at.replace(tzinfo=None)
                if body.released_at is not None
                else utcnow_naive()
            )
            product = CampaignDataProduct(
                campaign_id=campaign.id,
                step_id=step_obj.id if step_obj else None,
                instrument_id=instrument_obj.id if instrument_obj else None,
                product_type=body.product_type,
                title=body.title,
                url=body.url,
                doi=body.doi,
                archive_name=body.archive_name,
                facility_credit=body.facility_credit,
                released_at=released_at,
                attachment_name=attachment_name,
                attachment_bytes=attachment_bytes,
                meta=body.meta,
                created_by_id=user_id,
            )
            session.add(product)
            await session.commit()
            product.step = step_obj
            product.instrument = instrument_obj
            return self.success(
                data=serialize_data_product(product, is_public=campaign.is_public)
            )

    @permissions([MANAGE])
    async def delete(self, campaign_id: int, product_id: int = None):
        """
        ---
        summary: Remove a data product link from a campaign
        tags:
          - gcn events
        responses:
          200:
            description: Deleted product ID
        """
        if product_id is None:
            return self.error("product_id is required")
        pid = int(str(product_id).lstrip("/"))
        async with self.AsyncSession() as session:
            actor = session.user_or_token
            campaign = await session.scalar(
                Campaign.select(actor).where(Campaign.id == int(campaign_id))
            )
            if campaign is None:
                return self.error("Campaign not found", status=404)
            group_id = await session.scalar(
                Group.select(actor, mode="update").where(Group.id == campaign.group_id)
            )
            if group_id is None:
                return self.error("Group admin access required", status=403)
            product = await session.scalar(
                sa.select(CampaignDataProduct).where(
                    CampaignDataProduct.id == pid,
                    CampaignDataProduct.campaign_id == campaign.id,
                )
            )
            if product is None:
                return self.error("Data product not found", status=404)
            await session.delete(product)
            await session.commit()
            return self.success(data={"id": pid})


async def _resolve_target_user(session, actor, raw_user_id):
    actor_user_id = UserAccessControl.user_id_from_user_or_token(actor)
    if raw_user_id is None or str(raw_user_id) == "":
        target_id = actor_user_id
        own = True
    else:
        try:
            target_id = int(raw_user_id)
        except (TypeError, ValueError):
            return None, False, "Invalid user_id"
        own = target_id == actor_user_id
    if target_id is None:
        return None, False, "User authentication required"
    stmt = User.select(actor, mode="read" if own else "update").where(
        User.id == target_id
    )
    user = await session.scalar(stmt)
    if user is None:
        return None, own, "User not found or access denied"
    return user, own, None


class CampaignPlanSubscriptionListHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        """
        ---
        summary: List latest accessible campaign plans and the user's pass/fail notification subscriptions
        tags:
          - gcn events
        responses:
          200:
            description: Accessible campaign plans with current subscription state
        """
        raw_user_id = self.get_query_argument("user_id", None)
        async with self.AsyncSession() as session:
            target_user, _, err = await _resolve_target_user(
                session, session.user_or_token, raw_user_id
            )
            if err is not None:
                return self.error(err, status=403)
            visible_plans = (
                (
                    await session.scalars(
                        CampaignPlan.select(target_user)
                        .options(selectinload(CampaignPlan.group))
                        .order_by(CampaignPlan.version.desc())
                    )
                )
                .unique()
                .all()
            )
            latest_by_key = {}
            for plan in visible_plans:
                key = (plan.group_id, plan.trigger_type, plan.mode, plan.plan_key)
                if key not in latest_by_key:
                    latest_by_key[key] = plan
            latest_plans = list(latest_by_key.values())
            subs_by_plan = {}
            if latest_plans:
                sub_rows = (
                    await session.scalars(
                        sa.select(CampaignPlanSubscription).where(
                            CampaignPlanSubscription.user_id == target_user.id,
                            CampaignPlanSubscription.plan_id.in_(
                                [plan.id for plan in latest_plans]
                            ),
                        )
                    )
                ).all()
                subs_by_plan = {sub.plan_id: sub.notify_on for sub in sub_rows}
            items = [
                {
                    "plan_id": plan.id,
                    "group_id": plan.group_id,
                    "group_name": (
                        plan.group.name
                        if plan.group is not None
                        else f"Group {plan.group_id}"
                    ),
                    "trigger_type": plan.trigger_type,
                    "mode": plan.mode,
                    "plan_key": plan.plan_key,
                    "version": plan.version,
                    "enabled": plan.enabled,
                    "decision_mode": (plan.definition or {}).get(
                        "decision_mode", "execute"
                    ),
                    "dry_run": bool((plan.definition or {}).get("dry_run")),
                    "step_count": len((plan.definition or {}).get("steps") or []),
                    "criteria": (plan.definition or {}).get("criteria") or {},
                    "notify_on": subs_by_plan.get(plan.id),
                }
                for plan in latest_plans
            ]
            items.sort(
                key=lambda item: (
                    not item["enabled"],
                    item["group_name"].lower(),
                    item["trigger_type"],
                    item["mode"],
                    item["plan_key"],
                )
            )
            return self.success(data=items)


class CampaignPlanSubscriptionHandler(BaseHandler):
    @auth_or_token
    async def get(self, plan_id: int):
        """
        ---
        summary: Get the current user's pass/fail notification subscription for a campaign plan
        tags:
          - gcn events
        responses:
          200:
            description: Subscription state and subscriber counts by outcome mode
        """
        raw_user_id = self.get_query_argument("user_id", None)
        async with self.AsyncSession() as session:
            target_user, _, err = await _resolve_target_user(
                session, session.user_or_token, raw_user_id
            )
            if err is not None:
                return self.error(err, status=403)
            plan = await session.scalar(
                CampaignPlan.select(target_user).where(CampaignPlan.id == int(plan_id))
            )
            if plan is None:
                return self.error("Campaign plan not found", status=404)
            rows = (
                await session.scalars(
                    sa.select(CampaignPlanSubscription).where(
                        CampaignPlanSubscription.plan_id == plan.id
                    )
                )
            ).all()
            counts = {"pass": 0, "notify": 0, "fail": 0, "both": 0}
            mine = None
            for row in rows:
                if row.notify_on in counts:
                    counts[row.notify_on] += 1
                if row.user_id == target_user.id:
                    mine = row.notify_on
            return self.success(
                data={
                    "plan_id": plan.id,
                    "notify_on": mine,
                    "counts": counts,
                }
            )

    @auth_or_token
    async def put(self, plan_id: int, *, body: CampaignPlanSubscriptionInput = None):
        """
        ---
        summary: Subscribe to pass, fail, or both trigger notifications for a campaign plan
        tags:
          - gcn events
        responses:
          200:
            description: Updated subscription preference
        """
        body = self.parse_body(CampaignPlanSubscriptionInput)
        raw_user_id = self.get_query_argument("user_id", None)
        async with self.AsyncSession() as session:
            target_user, own, err = await _resolve_target_user(
                session, session.user_or_token, raw_user_id
            )
            if err is not None:
                return self.error(err, status=403)
            plan = await session.scalar(
                CampaignPlan.select(target_user).where(CampaignPlan.id == int(plan_id))
            )
            if plan is None:
                return self.error("Campaign plan not found", status=404)
            sub = await session.scalar(
                sa.select(CampaignPlanSubscription).where(
                    CampaignPlanSubscription.plan_id == plan.id,
                    CampaignPlanSubscription.user_id == target_user.id,
                )
            )
            if sub is None:
                sub = CampaignPlanSubscription(
                    plan_id=plan.id,
                    user_id=target_user.id,
                    notify_on=body.notify_on,
                )
                session.add(sub)
            else:
                sub.notify_on = body.notify_on
            user_prefs = deepcopy(target_user.preferences or {})
            campaigns_prefs = user_prefs.setdefault("notifications", {}).setdefault(
                "campaigns", {}
            )
            if campaigns_prefs.get("active") is not True:
                campaigns_prefs["active"] = True
                target_user.preferences = user_prefs
            await session.commit()
            if not own:
                self.flow.push(target_user.id, "skyportal/FETCH_USER_PROFILE", {})
            return self.success(
                data={"plan_id": plan.id, "notify_on": sub.notify_on},
                action="skyportal/FETCH_USER_PROFILE" if own else None,
            )

    @auth_or_token
    async def delete(self, plan_id: int):
        """
        ---
        summary: Unsubscribe from trigger notifications for a campaign plan
        tags:
          - gcn events
        responses:
          200:
            description: Unsubscribed
        """
        raw_user_id = self.get_query_argument("user_id", None)
        async with self.AsyncSession() as session:
            target_user, _, err = await _resolve_target_user(
                session, session.user_or_token, raw_user_id
            )
            if err is not None:
                return self.error(err, status=403)
            plan = await session.scalar(
                CampaignPlan.select(target_user).where(CampaignPlan.id == int(plan_id))
            )
            if plan is None:
                return self.error("Campaign plan not found", status=404)
            sub = await session.scalar(
                sa.select(CampaignPlanSubscription).where(
                    CampaignPlanSubscription.plan_id == plan.id,
                    CampaignPlanSubscription.user_id == target_user.id,
                )
            )
            if sub is not None:
                await session.delete(sub)
                await session.commit()
            return self.success(data={"plan_id": plan.id, "notify_on": None})
