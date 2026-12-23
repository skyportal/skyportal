import asyncio
from datetime import datetime, timedelta

import aiohttp
import sqlalchemy as sa
from jsonschema import ValidationError as PayloadValidationError
from marshmallow import ValidationError as PlanValidationError
from sqlalchemy.orm import selectinload

from baselayer.app import models
from baselayer.log import make_log

from ..models import (
    Allocation,
    Campaign,
    CampaignStep,
    DBSession,
    ExecutedObservation,
    GcnEvent,
    GcnEventObj,
    GcnNotice,
    Group,
    Localization,
    ObservationPlanRequest,
    User,
)
from .campaign_counterpart import broker_counterpart, fields_covering_counterpart
from .campaign_rules import (
    TERMINAL_STEPS,
    CampaignStepInput,
    waiting_step_state,
)
from .gw_campaign_trigger import NOTICE_TYPES, discover_gw_campaigns
from .naive_datetime import utcnow_naive
from .target_visibility import observability_inputs, observability_window

log = make_log("campaign")
DRY_RUN_SUBMITTED = "submitted to telescope queue (rehearsal)"
DRY_RUN_REMOVED = "deleted from telescope queue (rehearsal)"
SUBMITTED = {"submitted", "submitted to telescope queue", DRY_RUN_SUBMITTED}
REMOVED = {"deleted", "deleted from telescope queue", DRY_RUN_REMOVED}
MANAGE = "Manage observation plans"


def is_dry_run(campaign):
    return getattr(campaign, "mode", "production") == "rehearsal" and bool(
        campaign.plan.definition.get("dry_run", True)
    )


def record_dry_run_action(step, request, kind, now):
    rehearsal = dict((step.context or {}).get("rehearsal") or {})
    if kind == "send":
        request.status = DRY_RUN_SUBMITTED
        step.state = "queued"
        step.message = "Dry-run dispatch recorded (not sent to facility)"
        rehearsal["simulated_send_at"] = now.isoformat()
    else:
        request.status = DRY_RUN_REMOVED
        step.state = "canceled"
        step.message = "Dry-run cancellation recorded (not sent to facility)"
        rehearsal["simulated_cancel_at"] = now.isoformat()
    step.context = {**(step.context or {}), "rehearsal": rehearsal}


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
    if observation_ids is not None:
        query = query.where(ExecutedObservation.observation_id.in_(observation_ids))
    else:
        queue = request.payload["queue_name"]
        named = query.where(
            ExecutedObservation.target_name.in_([queue, f"ToO_{queue}"])
        )
        if session.scalar(named.limit(1)) is not None:
            query = named
        else:
            query = query.where(ExecutedObservation.target_name.is_(None))
            covered = session.execute(
                query.with_only_columns(
                    ExecutedObservation.instrument_field_id, ExecutedObservation.filt
                ).distinct()
            ).all()
            if len(covered) < len(planned):
                return []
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
    context = row.context or {}
    start = now
    window = (context.get("visibility") or context.get("across") or {}).get("window")
    if window:
        start = max(now, datetime.fromisoformat(window[0]))
        end = min(end, datetime.fromisoformat(window[1]))
        if end <= start:
            raise ValueError("Observing window ended")
    payload = plan_payload(step, start, end, f"campaign-{campaign.id}-{step.key}")
    if "field_ids" in context:
        payload["field_ids"] = context["field_ids"]
    request = build_observation_plan(
        {
            "gcnevent_id": campaign.event_id,
            "localization_id": campaign.localization_id,
            "allocation_id": allocation.id,
            "payload": payload,
        },
        operator.id,
        session,
    )
    row.request = request
    row.state = "planning"


def prepare_counterpart(session, campaign, row, step, now, allow_check):
    counterpart = broker_counterpart(
        session,
        campaign.plan.definition.get(
            "broker_filter_ids", campaign.plan.definition.get("boom_filter_ids")
        ),
        campaign.group_id,
        campaign.event.dateobs,
        campaign.localization_id,
        confirmed=step.counterpart == "confirmed",
    )
    if counterpart is None:
        row.message = "Waiting for a broker counterpart match"
        return False, None

    allocation = session.get(Allocation, step.allocation_id)
    if allocation is None or allocation.group_id != campaign.group_id:
        row.state, row.message = "failed", "Campaign allocation is no longer available"
        return False, None
    field_ids = fields_covering_counterpart(
        session,
        allocation.instrument_id,
        counterpart["healpix"],
        step.payload.get("field_ids"),
    )
    if not field_ids:
        row.state, row.message = (
            "failed",
            "No allowed instrument field covers the counterpart",
        )
        return False, None

    context = row.context or {}
    previous = context.get("counterpart", {})
    check = (
        context.get("visibility", {})
        if previous.get("obj_id") == counterpart["obj_id"]
        and (previous.get("ra"), previous.get("dec"))
        == (counterpart["ra"], counterpart["dec"])
        else {}
    )
    row.context = {
        "counterpart": counterpart,
        "field_ids": field_ids,
        "visibility": check,
    }
    if not step.check_observability:
        row.message = None
        return True, None

    inputs = observability_inputs(allocation.instrument)
    if inputs is None:
        row.state, row.message = (
            "failed",
            "No ACROSS mapping or fixed ground site available",
        )
        return False, None
    window = check.get("window")
    if (
        window
        and datetime.fromisoformat(window[1]) > now
        and check.get("inputs") == inputs
    ):
        row.message = None
        return True, None

    if not allow_check or (
        check.get("requested_at")
        and now - datetime.fromisoformat(check["requested_at"]) < timedelta(minutes=1)
    ):
        return False, None

    requested_at = now.isoformat()
    row.context = {
        **row.context,
        "visibility": {"requested_at": requested_at, "inputs": inputs},
    }
    row.message = "Checking target observability"
    return False, (
        "visibility",
        row.id,
        {
            "requested_at": requested_at,
            "inputs": inputs,
            "ra": counterpart["ra"],
            "dec": counterpart["dec"],
            "start": now,
            "end": campaign.event.dateobs + timedelta(minutes=step.end_minute),
            "duration_seconds": step.payload.get("exposure_time", 0),
            "max_airmass": step.payload.get("maximum_airmass"),
        },
    )


async def fetch_step_visibility(params):
    return await observability_window(
        **{key: value for key, value in params.items() if key != "requested_at"}
    )


def finish_visibility_check(session, row_id, params, window, failed):
    row = session.get(CampaignStep, row_id)
    if row is None or row.state != "waiting":
        return
    context = row.context or {}
    check = context.get("visibility", {})
    if check.get("requested_at") != params["requested_at"]:
        return
    if failed:
        row.message = "Observability check unavailable. Waiting to retry."
    elif window is None:
        row.state, row.message = (
            "failed",
            (
                "No visible window outside the published schedule"
                if "across_id" in params["inputs"]
                else "No visible window at the ground site"
            ),
        )
    else:
        row.context = {
            **context,
            "visibility": {
                **check,
                "window": [t.replace(tzinfo=None).isoformat() for t in window],
            },
        }
        row.message = None


def advance_campaign(session, campaign, now):
    settings = [
        CampaignStepInput.model_validate(step)
        for step in campaign.plan.definition["steps"]
    ]
    minute = (now - campaign.event.dateobs).total_seconds() / 60
    if campaign.event.retracted or campaign.localization_id is None:
        campaign.stop_reason = (
            "GCN retraction" if campaign.event.retracted else "Localization removed"
        )
        campaign.stopped_at = campaign.stopped_at or now
    if campaign.state == "pending" and minute >= max(s.end_minute for s in settings):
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

    dry_run = is_dry_run(campaign)
    action = None
    for step in settings:
        row = steps[step.key]
        if row.state in TERMINAL_STEPS:
            continue
        request = row.request
        counterpart = (
            (row.context or {}).get("counterpart") if request is not None else None
        )
        withdrawn = False
        if counterpart:
            match = session.get(GcnEventObj, counterpart["association_id"])
            allowed = (
                {"confirmed"}
                if step.counterpart == "confirmed"
                else {"pending", "confirmed"}
            )
            withdrawn = match is None or match.status not in allowed
            if withdrawn:
                row.message = (
                    "Counterpart association no longer meets the campaign rule"
                )
        stop_step = (
            withdrawn
            or campaign.stopped_at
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
            if stop_step:
                if dry_run:
                    record_dry_run_action(row, request, "cancel", now)
                elif action is None:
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
            elif minute >= step.end_minute:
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
                if step.counterpart:
                    ready, check_action = prepare_counterpart(
                        session, campaign, row, step, now, allow_check=action is None
                    )
                    if check_action is not None:
                        action = check_action
                    if not ready:
                        continue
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
            if step.auto_send:
                if dry_run:
                    record_dry_run_action(row, request, "send", now)
                elif action is None:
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
        discover_gw_campaigns(session, utcnow_naive())
        session.commit()
        campaign_ids = session.scalars(
            sa.select(Campaign.id).where(Campaign.state.in_(["pending", "active"]))
        ).all()
    for campaign_id in campaign_ids:
        try:
            with DBSession() as session:
                campaign = session.scalar(
                    sa.select(Campaign)
                    .where(
                        Campaign.id == campaign_id,
                        Campaign.state.in_(["pending", "active"]),
                    )
                    .with_for_update(skip_locked=True)
                )
                if campaign is None:
                    continue
                campaign.localization_id = (
                    session.scalar(
                        sa.select(Localization.id)
                        .join(GcnNotice, Localization.notice_id == GcnNotice.id)
                        .where(
                            Localization.dateobs == campaign.event.dateobs,
                            Localization.contour.isnot(None),
                            GcnNotice.notice_type.in_(NOTICE_TYPES),
                        )
                        .order_by(GcnNotice.date.desc(), Localization.id.desc())
                        .limit(1)
                    )
                    or campaign.localization_id
                )
                action = advance_campaign(session, campaign, utcnow_naive())
                session.commit()
            if action is not None:
                kind, row_id, request_id = action
                if kind == "visibility":
                    try:
                        window = runner.run(fetch_step_visibility(request_id))
                        failed = False
                    except (
                        aiohttp.ClientError,
                        TimeoutError,
                        ValueError,
                        KeyError,
                        TypeError,
                        AttributeError,
                    ):
                        window, failed = None, True
                    with DBSession() as session:
                        session.scalar(
                            sa.select(Campaign.id)
                            .where(Campaign.id == campaign_id)
                            .with_for_update()
                        )
                        finish_visibility_check(
                            session, row_id, request_id, window, failed
                        )
                        session.commit()
                    continue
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
                        sa.select(Campaign.id)
                        .where(Campaign.id == campaign_id)
                        .with_for_update()
                    )
                    row = session.get(CampaignStep, row_id)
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
            log(f"Could not advance campaign {campaign_id}: {type(exc).__name__}")
