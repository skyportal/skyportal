import asyncio
import json
from datetime import datetime, timedelta

import sqlalchemy as sa
from jsonschema import ValidationError as PayloadValidationError
from lxml import etree
from marshmallow import ValidationError as PlanValidationError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload

from baselayer.app import models
from baselayer.app.env import load_env
from baselayer.log import make_log

from ..models import (
    Allocation,
    DBSession,
    ExecutedObservation,
    GcnEvent,
    GcnEventAssociation,
    GcnNotice,
    Group,
    GwCampaign,
    GwCampaignPlan,
    GwCampaignStep,
    Localization,
    LocalizationProperty,
    ObservationPlanRequest,
    User,
)
from .gw_campaign_rules import (
    TERMINAL_STEPS,
    CampaignPlanInput,
    finite_number,
    matches_trigger,
    waiting_step_state,
)
from .naive_datetime import utcnow_naive

log = make_log("gw_campaign")
_, cfg = load_env()
NOTICE_TYPES = ("LVC_PRELIMINARY", "LVC_INITIAL", "LVC_UPDATE")
SUBMITTED = {"submitted", "submitted to telescope queue"}
REMOVED = {"deleted", "deleted from telescope queue"}
MANAGE = "Manage observation plans"


def production_notice_properties(notice_type, notice_format, content):
    if notice_type not in NOTICE_TYPES:
        return None
    if notice_format == "json":
        data = json.loads(content)
        if not str(data.get("superevent_id") or "").startswith("S"):
            return None
        event = data.get("event") or {}
        if event.get("significant") is False:
            return None
        return event.get("properties") or {}
    if notice_format == "voevent":
        root = etree.fromstring(content)
        grace_id = root.find(".//Param[@name='GraceID']")
        significant = root.find(".//Param[@name='Significant']")
        if (
            root.get("role") != "observation"
            or grace_id is None
            or not grace_id.get("value", "").startswith("S")
            or (significant is not None and significant.get("value") == "0")
        ):
            return None
        has_ns = root.find(".//Param[@name='HasNS']")
        return {"HasNS": float(has_ns.get("value"))} if has_ns is not None else {}
    return None


def has_confirmed_grb(session, event, allowed_groups):
    associations = session.scalars(
        sa.select(GcnEventAssociation)
        .where(
            GcnEventAssociation.status == "confirmed",
            sa.or_(
                GcnEventAssociation.dateobs_1 == event.dateobs,
                GcnEventAssociation.dateobs_2 == event.dateobs,
            ),
        )
        .options(
            selectinload(GcnEventAssociation.gcnevent_1),
            selectinload(GcnEventAssociation.gcnevent_2),
        )
    )
    for association in associations:
        partner = (
            association.gcnevent_2
            if event.dateobs == association.dateobs_1
            else association.gcnevent_1
        )
        if (
            "GRB" in partner.tags
            and not partner.retracted
            and any(group.id in allowed_groups for group in partner.groups)
        ):
            return True
    return False


def discover_campaigns(session, now):
    versions = (
        sa.select(
            GwCampaignPlan.group_id,
            sa.func.max(GwCampaignPlan.version).label("version"),
        )
        .group_by(GwCampaignPlan.group_id)
        .subquery()
    )
    plans = session.scalars(
        sa.select(GwCampaignPlan)
        .join(
            versions,
            sa.and_(
                versions.c.group_id == GwCampaignPlan.group_id,
                versions.c.version == GwCampaignPlan.version,
            ),
        )
        .where(GwCampaignPlan.enabled)
    ).all()
    if not plans:
        return

    public_group_id = session.scalar(
        sa.select(Group.id).where(Group.name == cfg["misc.public_group_name"])
    )
    existing = sa.select(GwCampaign.event_id, GwCampaign.group_id).where(
        GwCampaign.event_id == GcnEvent.id
    )
    for plan in plans:
        definition = CampaignPlanInput.model_validate(plan.definition)
        max_minutes = max(step.end_minute for step in definition.steps)
        allowed_groups = {plan.group_id, public_group_id} - {None}
        candidate_maps = session.execute(
            sa.select(GcnEvent, Localization, LocalizationProperty, GcnNotice)
            .join(Localization, Localization.dateobs == GcnEvent.dateobs)
            .join(
                LocalizationProperty,
                LocalizationProperty.localization_id == Localization.id,
            )
            .join(GcnNotice, Localization.notice_id == GcnNotice.id)
            .where(
                GcnEvent.dateobs
                >= max(plan.created_at, now - timedelta(minutes=max_minutes)),
                GcnEvent.dateobs <= now,
                GcnEvent.groups.any(Group.id.in_(allowed_groups)),
                ~GcnEvent.retracted,
                ~existing.where(GwCampaign.group_id == plan.group_id).exists(),
                GcnNotice.notice_type.in_(NOTICE_TYPES),
                Localization.contour.isnot(None),
            )
            .distinct(GcnEvent.id)
            .order_by(
                GcnEvent.id,
                GcnNotice.date.desc(),
                Localization.id.desc(),
                LocalizationProperty.id.desc(),
            )
        ).all()
        for event, localization, properties, notice in candidate_maps:
            try:
                gw_properties = production_notice_properties(
                    notice.notice_type, notice.notice_format, notice.content
                )
            except (ValueError, TypeError, etree.XMLSyntaxError):
                continue
            if gw_properties is None:
                continue
            area = finite_number(properties.data.get("area_90"))
            distance = finite_number(properties.data.get("distmean"))
            if distance is None and definition.criteria.max_distance_mpc is not None:
                distance = finite_number(localization.marginal_moments[0])
            has_ns = finite_number(gw_properties.get("HasNS"))
            has_grb = has_confirmed_grb(session, event, allowed_groups)
            if not matches_trigger(
                definition.criteria, area, distance, has_ns, has_grb
            ):
                continue
            campaign_id = session.scalar(
                insert(GwCampaign)
                .values(
                    plan_id=plan.id,
                    group_id=plan.group_id,
                    event_id=event.id,
                    localization_id=localization.id,
                    activation={
                        "notice_id": notice.id,
                        "area_90_deg2": area,
                        "distance_mpc": distance,
                        "has_ns": has_ns,
                        "confirmed_grb": has_grb,
                    },
                )
                .on_conflict_do_nothing(index_elements=["event_id", "group_id"])
                .returning(GwCampaign.id)
            )
            if campaign_id is not None:
                session.add_all(
                    GwCampaignStep(campaign_id=campaign_id, key=step.key)
                    for step in definition.steps
                )


def observation_evidence(session, request, observation_ids=None):
    start = datetime.fromisoformat(request.payload["start_date"])
    end = datetime.fromisoformat(request.payload["end_date"])
    planned = {
        (exposure.field_id, exposure.filt)
        for plan in request.observation_plans
        for exposure in plan.planned_observations
    }
    if not planned:
        return []
    query = sa.select(ExecutedObservation).where(
        ExecutedObservation.instrument_id == request.allocation.instrument_id,
        ExecutedObservation.obstime >= start,
        ExecutedObservation.obstime < end,
        sa.tuple_(
            ExecutedObservation.instrument_field_id, ExecutedObservation.filt
        ).in_(planned),
    )
    if observation_ids is None:
        queue = request.payload["queue_name"]
        query = query.where(
            ExecutedObservation.target_name.in_([queue, f"ToO_{queue}"])
        )
    else:
        query = query.where(ExecutedObservation.observation_id.in_(observation_ids))
    return [
        {
            "observation_id": exposure.observation_id,
            "field_id": exposure.instrument_field_id,
        }
        for exposure in session.scalars(query.limit(100))
    ]


def plan_payload(step, start, end, queue):
    return {
        **step.payload,
        "queue_name": queue,
        "start_date": start.isoformat(sep=" ", timespec="seconds"),
        "end_date": end.isoformat(sep=" ", timespec="seconds"),
    }


def approved_operator(session, campaign):
    operator = (
        session.get(User, campaign.approved_by_id) if campaign.approved_by_id else None
    )
    if operator is None or not ({MANAGE, "System admin"} & set(operator.permissions)):
        return None
    if (
        session.scalar(
            Group.select(operator, mode="update").where(Group.id == campaign.group_id)
        )
        is None
    ):
        return None
    if (
        session.scalar(
            GcnEvent.select(operator).where(GcnEvent.id == campaign.event_id)
        )
        is None
    ):
        return None
    return operator


def create_step_request(session, campaign, row, step, operator, now):
    from ..handlers.api.observation_plan import build_observation_plan

    allocation = session.scalar(
        Allocation.select(operator).where(
            Allocation.id == step.allocation_id,
            Allocation.group_id == campaign.group_id,
        )
    )
    if allocation is None:
        raise ValueError("Allocation is no longer accessible in the campaign group")
    end = campaign.event.dateobs + timedelta(minutes=step.end_minute)
    request = build_observation_plan(
        {
            "gcnevent_id": campaign.event_id,
            "localization_id": campaign.localization_id,
            "allocation_id": allocation.id,
            "payload": plan_payload(step, now, end, f"gw-{campaign.id}-{step.key}"),
        },
        operator.id,
        session,
    )
    row.request = request
    row.state = "planning"


def advance_campaign(session, campaign, now):
    definition = CampaignPlanInput.model_validate(campaign.plan.definition)
    minute = (now - campaign.event.dateobs).total_seconds() / 60
    if campaign.event.retracted or campaign.localization_id is None:
        campaign.stop_reason = (
            "GCN retraction" if campaign.event.retracted else "Localization removed"
        )
        campaign.stopped_at = campaign.stopped_at or now
    if campaign.state == "pending" and minute >= max(
        s.end_minute for s in definition.steps
    ):
        campaign.stop_reason = "Approval window expired"
        campaign.stopped_at = now
    if campaign.state == "pending" and not campaign.stopped_at:
        return None
    operator = None
    if not campaign.stopped_at:
        operator = approved_operator(session, campaign)
        if operator is None:
            campaign.stop_reason = "Approver no longer has campaign access"
            campaign.stopped_at = now

    steps = {row.key: row for row in campaign.steps}
    for row in steps.values():
        if row.state in TERMINAL_STEPS - {"expired"} or row.request is None:
            continue
        status = row.request.status
        if status in REMOVED:
            row.state = "canceled"
        elif status in SUBMITTED or row.state in {
            "queued",
            "canceling",
            "review_cancel",
        }:
            evidence = observation_evidence(session, row.request)
            if evidence:
                row.state = "observed"
                row.evidence = {"observations": evidence, "source": "facility"}
            elif status in SUBMITTED and row.state not in {
                "canceling",
                "review_cancel",
                "expired",
            }:
                row.state = "queued"
        elif status == "failed to process" or (
            status == "complete"
            and not any(
                plan.planned_observations for plan in row.request.observation_plans
            )
        ):
            row.state = "failed"
            row.message = "Planner failed or produced no exposures"

    action = None
    for step in definition.steps:
        row = steps[step.key]
        if row.state in TERMINAL_STEPS:
            continue
        request = row.request
        stop_step = (
            campaign.stopped_at
            or (
                step.cancel_if_observed
                and steps[step.cancel_if_observed].state == "observed"
            )
            or (step.fallback_for and steps[step.fallback_for].state == "observed")
        )
        if row.state in {"sending", "canceling"} and now - row.modified > timedelta(
            minutes=2
        ):
            row.state = "review_send" if row.state == "sending" else "review_cancel"
            row.message = "Verify request status with the facility"
        if row.state in {"sending", "canceling", "review_send", "review_cancel"}:
            continue
        if request is not None and row.state == "queued":
            if stop_step and action is None:
                api = (
                    request.instrument.api_class_obsplan
                    if request.instrument.api_classname_obsplan
                    else None
                )
                if api is None or not api.implements().get("remove"):
                    row.state = "review_cancel"
                    row.message = "Facility queue requires manual cancellation"
                else:
                    row.state = "canceling"
                    action = ("cancel", row.id, request.id)
            elif not stop_step and minute >= step.end_minute:
                row.state = "expired"
            continue
        if stop_step or minute >= step.end_minute:
            row.state = "canceled" if stop_step else "expired"
            continue
        if request is None and row.state != "waiting":
            row.state = "failed"
            row.message = "Observation plan request was removed"
            continue
        if request is None:
            state = waiting_step_state(
                step, {key: other.state for key, other in steps.items()}, minute
            )
            if state == "ready":
                try:
                    with session.begin_nested():
                        create_step_request(session, campaign, row, step, operator, now)
                except (
                    AttributeError,
                    ValueError,
                    TypeError,
                    PayloadValidationError,
                    PlanValidationError,
                ) as exc:
                    row.state = "failed"
                    row.message = "Observation plan could not be created"
                    log(
                        f"Campaign {campaign.id} step {row.key} could not be created: {type(exc).__name__}"
                    )
            else:
                row.state = state
        elif request.status == "complete":
            row.state = "planned"
            if step.auto_send and action is None:
                row.state = "sending"
                action = ("send", row.id, request.id)

    if all(row.state in TERMINAL_STEPS for row in steps.values()):
        campaign.state = "stopped" if campaign.stopped_at else "closed"
    return action


async def perform_facility_action(action, request_id):
    from ..handlers.api.observation_plan import send_observation_plan

    async with models.async_plain_session_factory() as session:
        if action == "send":
            result = await send_observation_plan(
                request_id, session, campaign_dispatch=True
            )
            if isinstance(result, Exception):
                raise result
        else:
            request = await session.scalar(
                sa.select(ObservationPlanRequest)
                .where(ObservationPlanRequest.id == request_id)
                .options(
                    selectinload(ObservationPlanRequest.allocation).selectinload(
                        Allocation.instrument
                    )
                )
            )
            if request is not None and request.status in SUBMITTED:
                await request.instrument.api_class_obsplan.remove(request)
                await session.commit()


def run_campaigns(runner):
    with DBSession() as session:
        discover_campaigns(session, utcnow_naive())
        session.commit()
        campaign_ids = session.scalars(
            sa.select(GwCampaign.id).where(GwCampaign.state.in_(["pending", "active"]))
        ).all()
    for campaign_id in campaign_ids:
        try:
            with DBSession() as session:
                campaign = session.scalar(
                    sa.select(GwCampaign)
                    .where(
                        GwCampaign.id == campaign_id,
                        GwCampaign.state.in_(["pending", "active"]),
                    )
                    .with_for_update(skip_locked=True)
                )
                if campaign is None:
                    continue
                action = advance_campaign(session, campaign, utcnow_naive())
                session.commit()
            if action is not None:
                kind, row_id, request_id = action
                try:
                    runner.run(
                        asyncio.wait_for(perform_facility_action(kind, request_id), 45)
                    )
                except Exception as exc:  # noqa: BLE001
                    log(
                        f"Campaign {campaign_id} {kind} outcome requires review: {type(exc).__name__}"
                    )
                with DBSession() as session:
                    session.scalar(
                        sa.select(GwCampaign.id)
                        .where(GwCampaign.id == campaign_id)
                        .with_for_update()
                    )
                    row = session.get(GwCampaignStep, row_id)
                    expected = "sending" if kind == "send" else "canceling"
                    if row is None or row.state != expected:
                        continue
                    status = row.request.status if row.request else None
                    if kind == "send" and status in SUBMITTED:
                        row.state = "queued"
                    elif kind == "cancel" and (
                        status in REMOVED or row.request is None
                    ):
                        row.state = "canceled"
                    else:
                        row.state = f"review_{kind}"
                        row.message = "Verify request status with the facility"
                    session.commit()
        except Exception as exc:  # noqa: BLE001
            log(f"Could not advance GW campaign {campaign_id}: {type(exc).__name__}")
