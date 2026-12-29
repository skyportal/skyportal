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
    CampaignStepFollowup,
    DBSession,
    ExecutedObservation,
    FollowupRequest,
    GcnEvent,
    GcnEventObj,
    GcnNotice,
    Group,
    InstrumentField,
    Localization,
    Obj,
    ObservationPlanRequest,
    User,
)
from .campaign_counterpart import (
    broker_counterpart,
    broker_counterparts,
    confirmed_counterpart_for_event,
    fields_covering_counterpart,
    saved_counterparts,
)
from .campaign_rules import (
    TERMINAL_STEPS,
    CampaignStepInput,
    effective_survey_sim_config,
    step_dependency_outcome,
    step_is_complete,
    waiting_step_state,
)
from .campaign_trigger import NOTICE_TYPES_BY_TRIGGER, discover_campaigns
from .naive_datetime import utcnow_naive
from .survey_sim import (
    DEFAULT_INLINE_SKYMAP_NSIDE,
    build_survey_sim_parameters,
    dispatch_survey_sim_analysis,
    fetch_inline_executed_observations,
    find_survey_sim_service,
    normalize_inline_observations,
    serialize_inline_skymap,
)
from .target_visibility import observability_inputs, observability_window

log = make_log("campaign")
DRY_RUN_SUBMITTED = "submitted to telescope queue (rehearsal)"
DRY_RUN_REMOVED = "deleted from telescope queue (rehearsal)"
SUBMITTED = {"submitted", "submitted to telescope queue", DRY_RUN_SUBMITTED}
REMOVED = {"deleted", "deleted from telescope queue", DRY_RUN_REMOVED}
FOLLOWUP_POLL_INTERVAL = timedelta(minutes=5)
FOLLOWUP_SUBMITTED = {
    "submitted",
    "queued",
    "running",
    "in progress",
    "approved",
    "scheduled",
    "active",
    DRY_RUN_SUBMITTED,
}
FOLLOWUP_SUBMITTED_PREFIXES = (
    "submitted",
    "queued",
    "running",
    "in progress",
    "pending:",
    "number of observations:",
)
FOLLOWUP_REMOVED = {"deleted", "canceled", "cancelled", "withdrawn", DRY_RUN_REMOVED}
FOLLOWUP_REMOVED_PREFIXES = ("deleted:", "canceled:", "cancelled:")
FOLLOWUP_OBSERVED = {
    "complete",
    "completed",
    "observed",
    "result posted as comment",
    "photometry committed to database",
}
FOLLOWUP_OBSERVED_PREFIXES = ("complete", "observed", "photometry committed")
FOLLOWUP_FAILED = {
    "not observed",
    "expired",
    "window_expired",
    "unschedulable",
    "failure_limit_reached",
    "aborted",
    "inactive",
    "not approved",
    "denied",
}
FOLLOWUP_FAILED_PREFIXES = (
    "rejected",
    "failed to submit",
    "not observed",
    "expired",
    "window_expired",
    "no photometry to commit",
)
MANAGE = "Manage observation plans"


def followup_was_observed(status):
    raw = (status or "").strip().lower()
    return (
        raw in FOLLOWUP_OBSERVED
        or raw.startswith(FOLLOWUP_OBSERVED_PREFIXES)
        or raw.endswith("posted as comment")
    )


def classify_followup_status(status):
    """Map facility FollowupRequest.status strings into campaign lifecycle buckets."""
    raw = (status or "").strip().lower()
    if not raw:
        return "unknown"
    if raw == "pending":
        return "pending"
    if raw in FOLLOWUP_REMOVED or raw.startswith(FOLLOWUP_REMOVED_PREFIXES):
        return "canceled"
    if followup_was_observed(raw):
        return "observed"
    if raw in FOLLOWUP_FAILED or raw.startswith(FOLLOWUP_FAILED_PREFIXES):
        return "failed"
    if raw in FOLLOWUP_SUBMITTED or raw.startswith(FOLLOWUP_SUBMITTED_PREFIXES):
        return "queued"
    return "unknown"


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


def aggregate_quality_status(statuses):
    if not statuses:
        return None
    if any(status == "fail" for status in statuses):
        return "fail"
    if any(status is None for status in statuses):
        return "pending"
    if any(status == "warn" for status in statuses):
        return "warn"
    return "pass"


def _parse_naive_iso(value):
    if not value:
        return None
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt


def observation_evidence(
    session, request, observation_ids=None, min_observed_fraction=None
):
    payload = request.payload or {}
    start = _parse_naive_iso(payload.get("start_date"))
    end = _parse_naive_iso(payload.get("end_date"))
    if start is None or end is None:
        return []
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
        queue = payload.get("queue_name")
        named = (
            query.where(ExecutedObservation.target_name.in_([queue, f"ToO_{queue}"]))
            if queue
            else None
        )
        if named is not None and session.scalar(named.limit(1)) is not None:
            query = named
            if min_observed_fraction is not None:
                covered = session.execute(
                    query.with_only_columns(
                        ExecutedObservation.instrument_field_id,
                        ExecutedObservation.filt,
                    ).distinct()
                ).all()
                if len(covered) / len(planned) < min_observed_fraction:
                    return []
        else:
            query = query.where(ExecutedObservation.target_name.is_(None))
            covered = session.execute(
                query.with_only_columns(
                    ExecutedObservation.instrument_field_id, ExecutedObservation.filt
                ).distinct()
            ).all()
            threshold = 1.0 if min_observed_fraction is None else min_observed_fraction
            if len(covered) / len(planned) < threshold:
                return []
    return [
        {
            "observation_id": exposure.observation_id,
            "field_id": exposure.instrument_field_id,
            **(
                {"quality_status": exposure.quality_status}
                if getattr(exposure, "quality_status", None)
                else {}
            ),
        }
        for exposure in session.scalars(query.limit(100))
    ]


def sync_step_quality(session, step_def, row):
    if row.state != "observed":
        return
    report = getattr(row, "quality_report", None) or {}
    if report.get("source") == "operator":
        return
    observations = (row.evidence or {}).get("observations") or []
    if observations and session is not None and row.request is not None:
        obs_ids = [item["observation_id"] for item in observations]
        rows = session.scalars(
            sa.select(ExecutedObservation).where(
                ExecutedObservation.instrument_id
                == row.request.allocation.instrument_id,
                ExecutedObservation.observation_id.in_(obs_ids),
            )
        ).all()
        if rows:
            statuses = [obs.quality_status for obs in rows]
            if any(status is not None for status in statuses):
                quality = aggregate_quality_status(statuses)
                row.quality_state = quality
                row.quality_report = {
                    "source": "facility",
                    "status": quality,
                    "flags": {
                        str(obs.observation_id): obs.quality_flags
                        for obs in rows
                        if obs.quality_flags is not None
                    },
                }
                return
    elif observations:
        statuses = [item.get("quality_status") for item in observations]
        if any(status is not None for status in statuses):
            quality = aggregate_quality_status(statuses)
            row.quality_state = quality
            row.quality_report = {"source": "facility", "status": quality}
            return
    if step_def.require_quality_check and getattr(row, "quality_state", None) is None:
        row.quality_state = "pending"


def plan_payload(step, start, end, queue):
    return {
        **step.payload,
        "queue_name": queue,
        "start_date": start.isoformat(sep=" ", timespec="seconds"),
        "end_date": end.isoformat(sep=" ", timespec="seconds"),
    }


def followup_payload(step, start, end, api, schema):
    payload = dict(step.payload)
    props = (schema or {}).get("properties") or {}
    last_day = end + timedelta(days=1) - timedelta(microseconds=1)
    for key, value, day in (
        ("start_date", start, start),
        ("end_date", end, last_day),
    ):
        if key not in props or key in payload:
            continue
        if props[key].get("format") == "date":
            payload[key] = day.date().isoformat()
        else:
            sep = "T" if "T" in str(props[key].get("default")) else " "
            payload[key] = value.isoformat(sep=sep, timespec="seconds")
    if api.implements().get("prepare_payload"):
        payload = api.prepare_payload(payload)
    return payload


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


def _step_window(campaign, row, step, now):
    end = campaign.event.dateobs + timedelta(minutes=step.end_minute)
    context = row.context or {}
    start = now
    window = (context.get("visibility") or context.get("across") or {}).get("window")
    if window:
        start = max(now, datetime.fromisoformat(window[0]))
        end = min(end, datetime.fromisoformat(window[1]))
        if end <= start:
            raise ValueError("Observing window ended")
    return start, end


def unobserved_field_ids_for_step(session, campaign, allocation, step):
    """Return (remaining_field_ids, observed_count) excluding fields observed since T0."""
    observed = set(
        session.scalars(
            sa.select(InstrumentField.field_id)
            .join(
                ExecutedObservation,
                ExecutedObservation.instrument_field_id == InstrumentField.id,
            )
            .where(
                ExecutedObservation.instrument_id == allocation.instrument_id,
                ExecutedObservation.obstime >= campaign.event.dateobs,
            )
            .distinct()
        ).all()
    )
    if not observed:
        return None, 0
    explicit = step.payload.get("field_ids")
    if explicit:
        candidates = [int(f) for f in explicit]
    else:
        candidates = list(
            session.scalars(
                sa.select(InstrumentField.field_id)
                .where(InstrumentField.instrument_id == allocation.instrument_id)
                .distinct()
            ).all()
        )
    remaining = sorted(set(candidates) - observed)
    return remaining, len(observed)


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
    start, end = _step_window(campaign, row, step, now)
    context = dict(row.context or {})
    adapted_loc = context.get("adapted_localization_id")
    queue_suffix = f"-loc{adapted_loc}" if adapted_loc is not None else ""
    payload = plan_payload(
        step, start, end, f"campaign-{campaign.id}-{step.key}{queue_suffix}"
    )
    if "field_ids" in context:
        payload["field_ids"] = context["field_ids"]
    elif context.get("exclude_observed_since_t0"):
        remaining, n_obs = unobserved_field_ids_for_step(
            session, campaign, allocation, step
        )
        if n_obs > 0 and remaining:
            payload["field_ids"] = remaining
            context["skipped_observed_fields"] = n_obs
            row.context = context
        elif n_obs > 0 and remaining == []:
            row.state = "observed"
            row.message = (
                f"All candidate fields already observed ({n_obs} fields since T0)"
            )
            return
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


def _create_followup_for_obj(session, campaign, row, step, operator, now, obj_id):
    from ..handlers.api.followup_request import check_validity_ranges

    allocation = session.scalar(
        Allocation.select(operator).where(
            Allocation.id == step.allocation_id,
            Allocation.group_id == campaign.group_id,
        )
    )
    if allocation is None:
        raise ValueError("Allocation is no longer accessible in the campaign group")
    obj = session.get(Obj, obj_id)
    if obj is None:
        raise ValueError("Counterpart object is no longer available")
    group = session.get(Group, campaign.group_id)
    start, end = _step_window(campaign, row, step, now)
    check_validity_ranges(allocation, start, end)
    instrument = allocation.instrument
    if not instrument.api_classname:
        raise ValueError("Instrument has no remote API")
    api = instrument.api_class
    try:
        schema = api.custom_json_schema(instrument, operator)
    except AttributeError:
        schema = api.form_json_schema
    payload = followup_payload(step, start, end, api, schema)
    followup_request = FollowupRequest(
        obj_id=obj.id,
        allocation_id=allocation.id,
        requester_id=operator.id,
        last_modified_by_id=operator.id,
        payload=payload,
        status="pending",
        target_groups=[group] if group is not None else [],
    )
    session.add(followup_request)
    session.flush()
    return followup_request


def create_followup_step_request(session, campaign, row, step, operator, now, dry_run):
    counterpart = (row.context or {}).get("counterpart")
    if not counterpart:
        raise ValueError("Follow-up step requires a counterpart target")
    followup_request = _create_followup_for_obj(
        session, campaign, row, step, operator, now, counterpart["obj_id"]
    )
    row.followup_request = followup_request
    if step.auto_send:
        if dry_run:
            record_dry_run_action(row, followup_request, "send", now)
            return None
        row.state = "sending"
        return ("send_followup", row.id, followup_request.id)
    row.state = "planned"
    return None


def _sync_multi_candidate_followups(row):
    for child in getattr(row, "followups", None) or []:
        if child.state in TERMINAL_STEPS:
            continue
        req = getattr(child, "followup_request", None)
        if req is None:
            child.state = (
                "canceled"
                if child.state in {"canceling", "review_cancel"}
                else "failed"
            )
            child.message = "Follow-up request was removed"
            continue
        kind = classify_followup_status(req.status)
        if kind == "canceled":
            child.state = "canceled"
        elif kind == "observed":
            child.state = "observed"
        elif kind == "failed":
            child.state = "failed"
            child.message = req.status
        elif kind == "queued" and child.state not in {"canceling", "review_cancel"}:
            child.state = "queued"
    if row.state == "expired" and any(c.state == "observed" for c in row.followups):
        row.state = "observed"


def _advance_multi_candidate_step(
    session,
    campaign,
    row,
    step,
    operator,
    now,
    minute,
    dry_run,
    stop_step,
    confirmed_cp,
    outcomes,
    steps,
    action,
):
    """Advance a multi-candidate triage follow-up step (max_candidates > 1)."""
    children = list(getattr(row, "followups", None) or [])
    tracked = {c.obj_id for c in children} | set(
        (row.context or {}).get("candidates") or []
    )
    standing = (
        dict(
            session.execute(
                sa.select(GcnEventObj.obj_id, GcnEventObj.status).where(
                    GcnEventObj.dateobs == campaign.event.dateobs,
                    GcnEventObj.obj_id.in_(tracked),
                )
            ).all()
        )
        if tracked
        else {}
    )

    confirmed_obj_id = (
        confirmed_cp["obj_id"]
        if step.cancel_on_confirmed_counterpart and confirmed_cp is not None
        else None
    )

    for child in children:
        if child.state in {"sending", "canceling"} and now - child.modified > timedelta(
            minutes=2
        ):
            child.state = "review_send" if child.state == "sending" else "review_cancel"
            child.message = "Verify request status with the facility"
        if child.state in TERMINAL_STEPS or child.state in {
            "sending",
            "canceling",
            "review_send",
            "review_cancel",
        }:
            continue
        if stop_step:
            reason = "Canceled (rehearsal)" if dry_run else None
        elif confirmed_obj_id is not None and standing.get(child.obj_id) != "confirmed":
            reason = f"Canceled: counterpart {confirmed_obj_id} confirmed"
        elif standing.get(child.obj_id) not in {"pending", "confirmed"}:
            reason = "Counterpart association no longer meets the campaign rule"
        else:
            continue
        req = getattr(child, "followup_request", None)
        if child.state == "queued" and req is not None:
            if dry_run:
                req.status = DRY_RUN_REMOVED
                child.state = "canceled"
                child.message = reason
            elif action is None:
                inst = getattr(getattr(req, "allocation", None), "instrument", None)
                api = inst.api_class if inst and inst.api_classname else None
                if api is None or not api.implements().get("delete"):
                    child.state = "review_cancel"
                    child.message = "Facility queue requires manual cancellation"
                else:
                    child.state = "canceling"
                    child.message = reason
                    action = ("cancel_step_followup", child.id, req.id)
        else:
            child.state = "canceled"
            child.message = reason

    live = [c for c in children if c.state not in TERMINAL_STEPS]
    if stop_step or (
        confirmed_obj_id is not None
        and all(standing.get(c.obj_id) != "confirmed" for c in live)
    ):
        if not live:
            if any(c.state == "observed" for c in children):
                row.state = "observed"
            else:
                row.state = "canceled"
                if not stop_step:
                    row.message = f"Canceled: counterpart {confirmed_obj_id} confirmed"
        return action

    if minute >= step.end_minute:
        row.state = (
            "observed" if any(c.state == "observed" for c in children) else "expired"
        )
        return action

    if row.state == "awaiting_approval":
        if getattr(row, "approved_at", None) is None:
            requested_at = getattr(row, "approval_requested_at", None)
            if (
                step.approval_timeout_minutes is not None
                and requested_at is not None
                and now - requested_at
                >= timedelta(minutes=step.approval_timeout_minutes)
            ):
                row.state = "expired"
                row.message = "Trigger advocate approval timed out"
            return action
        row.state = "waiting"
        row.message = None

    dep_state = waiting_step_state(
        step,
        {key: other.state for key, other in steps.items()},
        minute,
        outcomes=outcomes,
    )
    if dep_state != "ready":
        if not children:
            row.state = dep_state
        return action

    send_requested = (row.context or {}).get("send_requested")
    remaining_slots = step.max_candidates - len(children)
    if remaining_slots > 0 and confirmed_obj_id is None and not send_requested:
        existing_objs = {c.obj_id for c in children}
        approved = step.require_approval and getattr(row, "approved_at", None)
        if approved:
            new_candidates = [
                {"obj_id": obj_id}
                for obj_id in row.context["candidates"]
                if obj_id not in existing_objs
                and standing.get(obj_id) in {"pending", "confirmed"}
            ]
            if not new_candidates and not children:
                row.approved_at = row.approval_requested_at = None
                row.approved_by_id = None
        elif step.counterpart == "saved":
            new_candidates = saved_counterparts(
                session,
                campaign.group_id,
                campaign.event.dateobs,
                campaign.localization_id,
                limit=remaining_slots,
                exclude_obj_ids=existing_objs,
                ranking=step.candidate_ranking,
            )
        else:
            new_candidates = broker_counterparts(
                session,
                campaign.plan.definition.get(
                    "broker_filter_ids", campaign.plan.definition.get("boom_filter_ids")
                ),
                campaign.group_id,
                campaign.event.dateobs,
                campaign.localization_id,
                confirmed=False,
                limit=remaining_slots,
                exclude_obj_ids=existing_objs,
                ranking=step.candidate_ranking,
            )
        if new_candidates:
            if step.require_approval and not approved:
                row.context = {
                    **(row.context or {}),
                    "counterpart": new_candidates[0],
                    "candidates": [c["obj_id"] for c in new_candidates],
                }
                row.state = "awaiting_approval"
                row.approval_requested_at = (
                    getattr(row, "approval_requested_at", None) or now
                )
                row.message = "Waiting for trigger advocate approval"
                return action
            for cand in new_candidates:
                try:
                    with session.begin_nested():
                        req = _create_followup_for_obj(
                            session,
                            campaign,
                            row,
                            step,
                            operator,
                            now,
                            cand["obj_id"],
                        )
                        child = CampaignStepFollowup(
                            step_id=row.id,
                            obj_id=cand["obj_id"],
                            followup_request_id=req.id,
                            followup_request=req,
                            state="planned",
                        )
                        session.add(child)
                        session.flush()
                        if row.followup_request_id is None:
                            row.followup_request = req
                except (
                    AttributeError,
                    ValueError,
                    TypeError,
                    PayloadValidationError,
                    PlanValidationError,
                ) as exc:
                    log(
                        f"Campaign {campaign.id} step {row.key} candidate {cand['obj_id']} failed: {type(exc).__name__}"
                    )
                    child = CampaignStepFollowup(
                        step_id=row.id,
                        obj_id=cand["obj_id"],
                        state="failed",
                        message="Follow-up request could not be created",
                    )
                    session.add(child)
                children.append(child)
            row.context = {
                **(row.context or {}),
                "counterpart": (row.context or {}).get("counterpart")
                or new_candidates[0],
                "candidates": [c.obj_id for c in children],
            }

    for child in children:
        if (
            child.state == "planned"
            and (step.auto_send or send_requested)
            and child.followup_request
        ):
            if dry_run:
                child.followup_request.status = DRY_RUN_SUBMITTED
                child.state = "queued"
                child.message = "Dry-run dispatch recorded (not sent to facility)"
            elif action is None:
                child.state = "sending"
                action = ("send_step_followup", child.id, child.followup_request_id)
                break

    if action is None and not dry_run:
        polled = (row.context or {}).get("polled") or {}
        for child in sorted(children, key=lambda c: polled.get(str(c.id), "")):
            last_polled = polled.get(str(child.id))
            if child.state != "queued" or (
                last_polled is not None
                and now - datetime.fromisoformat(last_polled) < FOLLOWUP_POLL_INTERVAL
            ):
                continue
            inst = child.followup_request.allocation.instrument
            if inst.api_classname and inst.api_class.implements().get("get"):
                row.context = {
                    **row.context,
                    "polled": {**polled, str(child.id): now.isoformat()},
                }
                action = ("poll_followup", row.id, child.followup_request_id)
                break

    has_planned = any(c.state == "planned" for c in children)
    if send_requested and not has_planned:
        row.context = {
            key: value for key, value in row.context.items() if key != "send_requested"
        }

    if not children:
        row.state = "waiting"
        row.message = (
            "Waiting for a saved source match in this group"
            if step.counterpart == "saved"
            else "Waiting for broker candidate matches"
        )
    elif has_planned and not step.auto_send:
        row.state = "planned"
        row.message = f"{len(children)}/{step.max_candidates} candidates planned"
    elif any(c.state not in TERMINAL_STEPS | {"planned"} for c in children):
        row.state = "queued"
        row.message = f"{len(children)}/{step.max_candidates} candidates dispatched"
    elif has_planned:
        row.state = "planned"
        row.message = f"{len(children)}/{step.max_candidates} candidates planned"
    elif any(c.state == "observed" for c in children):
        row.state = "observed"
        row.message = f"{sum(1 for c in children if c.state == 'observed')}/{len(children)} candidates observed"
    elif len(children) >= step.max_candidates:
        row.state = "failed"
    if confirmed_obj_id is not None:
        continuing = [c.obj_id for c in live if standing.get(c.obj_id) == "confirmed"]
        row.message = (
            f"Halted unconfirmed candidates; continuing {', '.join(continuing)}"
        )
    return action


def prepare_counterpart(session, campaign, row, step, now, allow_check):
    if row.approval_requested_at:
        counterpart = row.context["counterpart"]
    elif step.counterpart == "saved":
        matches = saved_counterparts(
            session,
            campaign.group_id,
            campaign.event.dateobs,
            campaign.localization_id,
            limit=1,
            ranking=step.candidate_ranking,
        )
        counterpart = matches[0] if matches else None
    else:
        counterpart = broker_counterpart(
            session,
            campaign.plan.definition.get(
                "broker_filter_ids", campaign.plan.definition.get("boom_filter_ids")
            ),
            campaign.group_id,
            campaign.event.dateobs,
            campaign.localization_id,
            confirmed=step.counterpart == "confirmed",
            ranking=step.candidate_ranking,
        )
    if counterpart is None:
        row.message = (
            "Waiting for a saved source match in this group"
            if step.counterpart == "saved"
            else "Waiting for a broker counterpart match"
        )
        return False, None

    allocation = session.get(Allocation, step.allocation_id)
    if allocation is None or allocation.group_id != campaign.group_id:
        row.state, row.message = "failed", "Campaign allocation is no longer available"
        return False, None

    field_ids = None
    if step.request_kind == "observation_plan":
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
    new_context = {
        **context,
        "counterpart": counterpart,
        "visibility": check,
    }
    if field_ids is not None:
        new_context["field_ids"] = field_ids
    row.context = new_context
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


def _sync_step_execution(session, step_def, row):
    followup_req = getattr(row, "followup_request", None)
    if row.state == "observed":
        sync_step_quality(session, step_def, row)
        return
    if row.state in TERMINAL_STEPS - {"expired"}:
        return
    if step_def.max_candidates > 1:
        _sync_multi_candidate_followups(row)
        return
    if followup_req is not None:
        kind = classify_followup_status(followup_req.status)
        if kind == "canceled":
            row.state = "canceled"
        elif kind == "observed":
            row.state = "observed"
            row.evidence = {
                "followup_request_id": followup_req.id,
                "status": followup_req.status,
                "source": "facility",
            }
            sync_step_quality(session, step_def, row)
        elif kind == "failed":
            row.state = "failed"
            row.message = followup_req.status
        elif kind == "queued" and row.state not in {
            "canceling",
            "review_cancel",
            "expired",
        }:
            row.state = "queued"
        return

    if row.request is None:
        return
    status = row.request.status
    if status in REMOVED:
        row.state = "canceled"
    elif status in SUBMITTED or row.state in {
        "queued",
        "canceling",
        "review_cancel",
    }:
        evidence = (
            observation_evidence(
                session,
                row.request,
                min_observed_fraction=step_def.min_observed_fraction,
            )
            if step_def.min_observed_fraction is not None
            else observation_evidence(session, row.request)
        )
        if evidence:
            row.state = "observed"
            row.evidence = {"observations": evidence, "source": "facility"}
            sync_step_quality(session, step_def, row)
        elif status in SUBMITTED and row.state not in {
            "canceling",
            "review_cancel",
            "expired",
        }:
            row.state = "queued"
    elif status == "failed to process" or (
        status == "complete"
        and not any(plan.planned_observations for plan in row.request.observation_plans)
    ):
        row.state = "failed"
        row.message = "Planner failed or produced no exposures"


def advance_campaign(session, campaign, now):
    settings = [
        CampaignStepInput.model_validate(step)
        for step in campaign.plan.definition["steps"]
    ]
    settings_by_key = {step.key: step for step in settings}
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
        _sync_step_execution(session, settings_by_key[row.key], row)

    dry_run = is_dry_run(campaign)
    confirmed_cp = (
        confirmed_counterpart_for_event(
            session, campaign.event.dateobs, campaign.group_id
        )
        if any(s.cancel_on_confirmed_counterpart for s in settings)
        else None
    )
    action = None
    for step in settings:
        outcomes = {
            s.key: step_dependency_outcome(
                s, steps[s.key].state, getattr(steps[s.key], "quality_state", None)
            )
            for s in settings
        }
        row = steps[step.key]
        if row.state in TERMINAL_STEPS:
            continue
        if step.max_candidates > 1:
            base_stop = (
                bool(campaign.stopped_at)
                or bool(
                    step.cancel_if_observed
                    and outcomes[step.cancel_if_observed] == "satisfied"
                )
                or bool(
                    step.fallback_for and outcomes[step.fallback_for] == "satisfied"
                )
            )
            action = _advance_multi_candidate_step(
                session,
                campaign,
                row,
                step,
                operator,
                now,
                minute,
                dry_run,
                base_stop,
                confirmed_cp,
                outcomes,
                steps,
                action,
            )
            continue
        request = row.request
        followup_req = getattr(row, "followup_request", None)
        linked_request = followup_req if step.request_kind == "followup" else request
        counterpart = (
            (row.context or {}).get("counterpart")
            if linked_request is not None or row.approval_requested_at
            else None
        )
        withdrawn = False
        match = None
        if counterpart and counterpart.get("association_id") is not None:
            match = session.get(GcnEventObj, counterpart["association_id"])
            allowed = (
                {"confirmed"}
                if step.counterpart == "confirmed"
                else {"pending", "confirmed"}
            )
            withdrawn = match is None or match.status not in allowed
            if withdrawn and row.state in {"waiting", "awaiting_approval"}:
                withdrawn = False
                row.state, row.message, row.context = "waiting", None, None
                row.approval_requested_at = row.approved_at = None
                row.approved_by_id = None
        confirmed_pivot = (
            step.cancel_on_confirmed_counterpart
            and step.counterpart != "confirmed"
            and confirmed_cp is not None
            and (
                step.request_kind == "observation_plan"
                or match is None
                or match.status != "confirmed"
            )
        )
        stop_step = (
            withdrawn
            or confirmed_pivot
            or campaign.stopped_at
            or (
                step.cancel_if_observed
                and outcomes[step.cancel_if_observed] == "satisfied"
            )
            or (step.fallback_for and outcomes[step.fallback_for] == "satisfied")
        )
        if row.state in {"sending", "canceling"} and now - row.modified > timedelta(
            minutes=2
        ):
            row.state = "review_send" if row.state == "sending" else "review_cancel"
            row.message = "Verify request status with the facility"
        if row.state in {"sending", "canceling", "review_send", "review_cancel"}:
            continue
        if withdrawn:
            row.message = "Counterpart association no longer meets the campaign rule"
        elif confirmed_pivot:
            row.message = f"Canceled: counterpart {confirmed_cp['obj_id']} confirmed"
        if linked_request is not None and row.state == "queued":
            skymap_updated = (
                step.adapt_on_skymap_update
                and step.request_kind == "observation_plan"
                and "adopted_request" not in (row.context or {})
                and not stop_step
                and minute < step.end_minute
                and campaign.localization_id is not None
                and linked_request.localization_id != campaign.localization_id
            )
            if stop_step:
                if campaign.state == "pending":
                    row.state = "canceled"
                    row.message = (
                        "Campaign was not approved: the request stays in the queue"
                    )
                elif dry_run:
                    record_dry_run_action(row, linked_request, "cancel", now)
                elif action is None:
                    if step.request_kind == "followup":
                        inst = linked_request.allocation.instrument
                        api = inst.api_class if inst.api_classname else None
                        if api is None or not api.implements().get("delete"):
                            row.state = "review_cancel"
                            row.message = "Facility queue requires manual cancellation"
                        else:
                            row.state = "canceling"
                            action = ("cancel_followup", row.id, linked_request.id)
                    else:
                        api = (
                            linked_request.instrument.api_class_obsplan
                            if linked_request.instrument.api_classname_obsplan
                            else None
                        )
                        if api is None or not api.implements().get("remove"):
                            row.state = "review_cancel"
                            row.message = "Facility queue requires manual cancellation"
                        else:
                            row.state = "canceling"
                            action = ("cancel", row.id, linked_request.id)
            elif skymap_updated:
                if dry_run:
                    linked_request.status = DRY_RUN_REMOVED
                    prev = list((row.context or {}).get("previous_request_ids") or [])
                    if linked_request.id not in prev:
                        prev.append(linked_request.id)
                    row.context = {
                        **(row.context or {}),
                        "previous_request_ids": prev,
                        "exclude_observed_since_t0": True,
                        "adapted_localization_id": campaign.localization_id,
                    }
                    row.request = None
                    row.state = "waiting"
                    row.message = "Adapting plan to updated skymap (skipping already-observed fields)"
                elif action is None:
                    api = (
                        linked_request.instrument.api_class_obsplan
                        if linked_request.instrument.api_classname_obsplan
                        else None
                    )
                    if api is not None and api.implements().get("remove"):
                        row.context = {
                            **(row.context or {}),
                            "replan_for_localization_id": campaign.localization_id,
                        }
                        row.state = "canceling"
                        row.message = (
                            "Canceling previous queue to adapt to updated skymap"
                        )
                        action = ("cancel", row.id, linked_request.id)
            elif minute >= step.end_minute:
                row.state = "expired"
            elif step.request_kind == "followup" and not dry_run and action is None:
                inst = getattr(
                    getattr(linked_request, "allocation", None), "instrument", None
                )
                api = (
                    inst.api_class
                    if inst is not None and getattr(inst, "api_classname", None)
                    else None
                )
                if api is not None and api.implements().get("get"):
                    last_polled = (row.context or {}).get("last_polled_at")
                    if last_polled is None or (
                        now - datetime.fromisoformat(last_polled)
                        >= FOLLOWUP_POLL_INTERVAL
                    ):
                        action = ("poll_followup", row.id, linked_request.id)
            continue
        if stop_step or minute >= step.end_minute:
            row.state = "canceled" if stop_step else "expired"
            continue
        if linked_request is None and row.state not in {"waiting", "awaiting_approval"}:
            row.state = "failed"
            row.message = (
                "Follow-up request was removed"
                if step.request_kind == "followup"
                else "Observation plan request was removed"
            )
            continue
        if linked_request is None:
            if row.state == "awaiting_approval":
                if getattr(row, "approved_at", None) is None:
                    requested_at = getattr(row, "approval_requested_at", None)
                    if (
                        step.approval_timeout_minutes is not None
                        and requested_at is not None
                        and now - requested_at
                        >= timedelta(minutes=step.approval_timeout_minutes)
                    ):
                        row.state = "expired"
                        row.message = "Trigger advocate approval timed out"
                    continue
                row.state = "waiting"
                row.message = None
            state = waiting_step_state(
                step,
                {key: other.state for key, other in steps.items()},
                minute,
                outcomes=outcomes,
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
                if step.require_approval and getattr(row, "approved_at", None) is None:
                    row.state = "awaiting_approval"
                    row.approval_requested_at = (
                        getattr(row, "approval_requested_at", None) or now
                    )
                    row.message = "Waiting for trigger advocate approval"
                    continue
                try:
                    with session.begin_nested():
                        if step.request_kind == "followup":
                            if step.auto_send and not dry_run and action is not None:
                                continue
                            dispatch = create_followup_step_request(
                                session, campaign, row, step, operator, now, dry_run
                            )
                            if dispatch is not None:
                                action = dispatch
                        else:
                            create_step_request(
                                session, campaign, row, step, operator, now
                            )
                except (
                    AttributeError,
                    ValueError,
                    TypeError,
                    PayloadValidationError,
                    PlanValidationError,
                ) as exc:
                    row.state = "failed"
                    row.message = (
                        "Follow-up request could not be created"
                        if step.request_kind == "followup"
                        else "Observation plan could not be created"
                    )
                    log(
                        f"Campaign {campaign.id} step {row.key} could not be created: {type(exc).__name__}"
                    )
            else:
                row.state = state
        elif step.request_kind == "followup":
            if (row.context or {}).get("send_requested"):
                if dry_run:
                    record_dry_run_action(row, followup_req, "send", now)
                elif action is None:
                    row.state, row.message = "sending", None
                    action = ("send_followup", row.id, followup_req.id)
        elif request.status == "complete":
            if (
                step.adapt_on_skymap_update
                and "adopted_request" not in (row.context or {})
                and campaign.localization_id is not None
                and request.localization_id != campaign.localization_id
            ):
                prev = list((row.context or {}).get("previous_request_ids") or [])
                if request.id not in prev:
                    prev.append(request.id)
                row.context = {
                    **(row.context or {}),
                    "previous_request_ids": prev,
                    "exclude_observed_since_t0": True,
                    "adapted_localization_id": campaign.localization_id,
                }
                row.request = None
                row.state = "waiting"
                row.message = (
                    "Re-planning on updated skymap (skipping already-observed fields)"
                )
            else:
                row.state = "planned"
                if step.auto_send:
                    if dry_run:
                        record_dry_run_action(row, request, "send", now)
                    elif action is None:
                        row.state = "sending"
                        action = ("send", row.id, request.id)

    if action is None:
        action = next_campaign_survey_sim_action(
            session, campaign, settings, steps, now
        )

    if all(
        step_is_complete(
            s, steps[s.key].state, getattr(steps[s.key], "quality_state", None), minute
        )
        for s in settings
    ):
        campaign.state = "stopped" if campaign.stopped_at else "closed"
    return action


def next_campaign_survey_sim_action(session, campaign, settings, steps, now):
    """Return a ('survey_sim', row.id, spec) action if a step needs efficiency evaluation."""
    if session is None or not hasattr(session, "scalars"):
        return None
    if campaign.stopped_at or campaign.localization_id is None:
        return None

    plan_def = getattr(campaign.plan, "definition", None) or {}
    service_cache = {}

    def _get_service(service_name):
        if service_name not in service_cache:
            try:
                service_cache[service_name] = find_survey_sim_service(
                    session, service_name=service_name
                )
            except Exception:
                service_cache[service_name] = None
        return service_cache[service_name]

    for step in settings:
        sim_cfg = effective_survey_sim_config(plan_def, step)
        if sim_cfg is None:
            continue
        row = steps[step.key]
        existing = dict((row.context or {}).get("survey_sim") or {})

        # 1. Executed observations efficiency once a step has been observed.
        if (
            sim_cfg.on_observed
            and row.state == "observed"
            and (row.evidence or {}).get("source") != "rehearsal"
            and "observed" not in existing
        ):
            service = _get_service(sim_cfg.service_name)
            if service is None:
                continue
            existing["observed"] = {
                "status": "queued",
                "request_id": row.request.id if row.request is not None else None,
                "queued_at": now.isoformat(),
            }
            row.context = {**(row.context or {}), "survey_sim": existing}
            return (
                "survey_sim",
                row.id,
                {
                    "stage": "observed",
                    "service_id": service.id,
                    "request_id": row.request.id if row.request is not None else None,
                    "allocation_id": step.allocation_id,
                    "config": sim_cfg.model_dump(mode="json"),
                },
            )

        # 2. Planned schedule efficiency once an observation plan completes.
        request = row.request
        if (
            sim_cfg.on_planned
            and request is not None
            and request.status in ({"complete"} | SUBMITTED)
            and any(
                getattr(plan, "planned_observations", None)
                for plan in (getattr(request, "observation_plans", None) or [])
            )
            and (existing.get("planned") or {}).get("request_id") != request.id
        ):
            service = _get_service(sim_cfg.service_name)
            if service is None:
                continue
            existing["planned"] = {
                "status": "queued",
                "request_id": request.id,
                "queued_at": now.isoformat(),
            }
            row.context = {**(row.context or {}), "survey_sim": existing}
            return (
                "survey_sim",
                row.id,
                {
                    "stage": "planned",
                    "service_id": service.id,
                    "request_id": request.id,
                    "allocation_id": step.allocation_id,
                    "config": sim_cfg.model_dump(mode="json"),
                },
            )

    return None


async def run_campaign_survey_sim(campaign_id, row_id, spec):
    """Dispatch an automated survey-sim GcnEventAnalysis for a campaign step."""
    from ..models import (
        AnalysisService,
        EventObservationPlan,
        PlannedObservation,
        SurveyEfficiencyForObservationPlan,
        SurveyEfficiencyForObservations,
    )

    stage = spec["stage"]
    sim_cfg = spec.get("config") or {}
    async with models.async_plain_session_factory() as session:
        campaign = await session.scalar(
            sa.select(Campaign)
            .where(Campaign.id == campaign_id)
            .options(
                selectinload(Campaign.event),
                selectinload(Campaign.group),
            )
        )
        step = await session.scalar(
            sa.select(CampaignStep)
            .where(CampaignStep.id == row_id)
            .options(
                selectinload(CampaignStep.request)
                .selectinload(ObservationPlanRequest.observation_plans)
                .selectinload(EventObservationPlan.planned_observations)
                .joinedload(PlannedObservation.field),
                selectinload(CampaignStep.request)
                .selectinload(ObservationPlanRequest.allocation)
                .selectinload(Allocation.instrument)
                .selectinload(models.Instrument.telescope),
            )
        )
        service = await session.get(AnalysisService, spec["service_id"])
        if campaign is None or step is None or service is None:
            return
        localization = (
            await session.get(Localization, campaign.localization_id)
            if campaign.localization_id is not None
            else None
        )
        if localization is None:
            return

        author = (
            await session.get(User, campaign.approved_by_id)
            if campaign.approved_by_id is not None
            else None
        )
        if author is None:
            author = await session.scalar(sa.select(User).order_by(User.id.asc()))
        if author is None:
            return

        instrument = None
        if step.request is not None and step.request.allocation is not None:
            instrument = step.request.allocation.instrument
        elif spec.get("allocation_id") is not None:
            alloc = await session.scalar(
                sa.select(Allocation)
                .where(Allocation.id == spec["allocation_id"])
                .options(
                    selectinload(Allocation.instrument).selectinload(
                        models.Instrument.telescope
                    )
                )
            )
            if alloc is not None:
                instrument = alloc.instrument

        inline_skymap = serialize_inline_skymap(
            localization, nside=DEFAULT_INLINE_SKYMAP_NSIDE
        )
        inline_obs = []
        if stage == "planned" and step.request is not None:
            planned = [
                obs
                for plan in (step.request.observation_plans or [])
                for obs in (plan.planned_observations or [])
            ]
            inline_obs = normalize_inline_observations(planned, instrument=instrument)
        elif stage == "observed" and instrument is not None:
            window_days = float(sim_cfg.get("window_days", 3.0))
            inline_obs, _ = await fetch_inline_executed_observations(
                session,
                instrument_id=instrument.id,
                start_date=campaign.event.dateobs,
                end_date=campaign.event.dateobs + timedelta(days=window_days),
                localization=localization,
            )

        if not inline_obs:
            ctx = dict(step.context or {})
            sim_ctx = dict(ctx.get("survey_sim") or {})
            entry = dict(sim_ctx.get(stage) or {})
            entry["status"] = "skipped"
            entry["message"] = "No matching observations available for survey-sim"
            sim_ctx[stage] = entry
            ctx["survey_sim"] = sim_ctx
            step.context = ctx
            await session.commit()
            return

        optional_params = {
            "model": sim_cfg.get("model", "auto"),
            "min_bands": sim_cfg.get("min_bands", 1),
        }
        if sim_cfg.get("peak_abs_mag") is not None:
            optional_params["peak_abs_mag"] = sim_cfg["peak_abs_mag"]
        if sim_cfg.get("fade_rate_mag_per_day") is not None:
            optional_params["fade_rate_mag_per_day"] = sim_cfg["fade_rate_mag_per_day"]

        eff_id = None
        eff_type = None
        eff_row = None
        groups = [campaign.group] if campaign.group is not None else []
        eff_payload = {
            "backend": "survey-sim",
            "campaign_id": campaign.id,
            "campaign_step_key": step.key,
            "stage": stage,
            "model_name": sim_cfg.get("population", "kilonova"),
            "number_of_injections": sim_cfg.get("n_transients", 10000),
            "number_of_detections": sim_cfg.get("min_detections", 2),
            "detection_threshold": sim_cfg.get("snr_threshold", 5.0),
            "optional_injection_parameters": optional_params,
        }

        if stage == "planned" and step.request is not None:
            obs_plans = step.request.observation_plans or []
            if obs_plans:
                eff_row = SurveyEfficiencyForObservationPlan(
                    requester_id=author.id,
                    observation_plan_id=obs_plans[0].id,
                    payload=eff_payload,
                    groups=groups,
                    status="running",
                )
                session.add(eff_row)
                await session.flush()
                eff_id = eff_row.id
                eff_type = "SurveyEfficiencyForObservationPlan"
        elif stage == "observed" and instrument is not None:
            eff_row = SurveyEfficiencyForObservations(
                requester_id=author.id,
                instrument_id=instrument.id,
                gcnevent_id=campaign.event_id,
                localization_id=localization.id,
                payload={
                    **eff_payload,
                    "instrument_name": instrument.name,
                    "window_days": sim_cfg.get("window_days", 3.0),
                },
                groups=groups,
                status="running",
            )
            session.add(eff_row)
            await session.flush()
            eff_id = eff_row.id
            eff_type = "SurveyEfficiencyForObservations"

        analysis_params = build_survey_sim_parameters(
            model_name=sim_cfg.get("population", "kilonova"),
            number_of_injections=sim_cfg.get("n_transients", 10000),
            number_of_detections=sim_cfg.get("min_detections", 2),
            detection_threshold=sim_cfg.get("snr_threshold", 5.0),
            maximum_phase=sim_cfg.get("window_days", 3.0),
            optional_injection_parameters=optional_params,
            observation_plan_request_id=(
                step.request_id if stage == "planned" else None
            ),
            instrument_name=instrument.name if instrument is not None else None,
            telescope_name=(
                instrument.telescope.name
                if instrument is not None and getattr(instrument, "telescope", None)
                else None
            ),
            window_days=(
                sim_cfg.get("window_days", 3.0) if stage == "observed" else None
            ),
            survey_efficiency_id=eff_id,
            survey_efficiency_type=eff_type,
            campaign_step_id=step.id,
            campaign_stage=stage,
            campaign_request_id=spec.get("request_id"),
        )

        analysis_id = await dispatch_survey_sim_analysis(
            session,
            analysis_service=service,
            event=campaign.event,
            localization=localization,
            author=author,
            groups=groups,
            analysis_parameters=analysis_params,
            inline_skymap=inline_skymap,
            inline_observations=inline_obs,
            background=False,
        )

        if eff_row is not None:
            eff_row.payload = {
                **(eff_row.payload or {}),
                "survey_sim_analysis_id": analysis_id,
            }

        ctx = dict(step.context or {})
        sim_ctx = dict(ctx.get("survey_sim") or {})
        entry = dict(sim_ctx.get(stage) or {})
        entry["analysis_id"] = analysis_id
        if eff_id is not None:
            entry["survey_efficiency_id"] = eff_id
        analysis_row = await session.get(models.GcnEventAnalysis, analysis_id)
        entry["status"] = analysis_row.status if analysis_row is not None else "pending"
        if analysis_row is not None and analysis_row.status_message:
            entry["message"] = analysis_row.status_message
        sim_ctx[stage] = entry
        ctx["survey_sim"] = sim_ctx
        step.context = ctx
        await session.commit()


async def perform_facility_action(action, request_id):
    from ..handlers.api.observation_plan import send_observation_plan

    async with models.async_plain_session_factory() as session:
        if action == "send":
            result = await send_observation_plan(
                request_id, session, campaign_dispatch=True
            )
            if isinstance(result, Exception):
                raise result
        elif action == "cancel":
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
        elif action in {"send_followup", "send_step_followup"}:
            request = await session.scalar(
                sa.select(FollowupRequest)
                .where(FollowupRequest.id == request_id)
                .options(
                    selectinload(FollowupRequest.allocation).selectinload(
                        Allocation.instrument
                    ),
                    selectinload(FollowupRequest.obj),
                )
            )
            if request is not None:
                await request.allocation.instrument.api_class.submit(request, session)
                await session.commit()
        elif action in {"cancel_followup", "cancel_step_followup"}:
            request = await session.scalar(
                sa.select(FollowupRequest)
                .where(FollowupRequest.id == request_id)
                .options(
                    selectinload(FollowupRequest.allocation).selectinload(
                        Allocation.instrument
                    ),
                    selectinload(FollowupRequest.obj),
                )
            )
            if request is not None:
                await request.allocation.instrument.api_class.delete(request, session)
                await session.commit()
        elif action == "poll_followup":
            request = await session.scalar(
                sa.select(FollowupRequest)
                .where(FollowupRequest.id == request_id)
                .options(
                    selectinload(FollowupRequest.allocation).selectinload(
                        Allocation.instrument
                    ),
                    selectinload(FollowupRequest.obj),
                )
            )
            if request is not None:
                await request.allocation.instrument.api_class.get(
                    request, session, notify=False
                )
                await session.commit()


def run_campaigns(runner):
    with DBSession() as session:
        discover_campaigns(session, utcnow_naive())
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
                notice_types = NOTICE_TYPES_BY_TRIGGER.get(campaign.trigger_type)
                loc_stmt = (
                    sa.select(Localization.id)
                    .join(GcnNotice, Localization.notice_id == GcnNotice.id)
                    .where(
                        Localization.dateobs == campaign.event.dateobs,
                        Localization.contour.isnot(None),
                    )
                )
                if notice_types:
                    loc_stmt = loc_stmt.where(GcnNotice.notice_type.in_(notice_types))
                campaign.localization_id = (
                    session.scalar(
                        loc_stmt.order_by(
                            GcnNotice.date.desc(), Localization.id.desc()
                        ).limit(1)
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
                if kind == "poll_followup":
                    try:
                        runner.run(
                            asyncio.wait_for(
                                perform_facility_action(kind, request_id), 45
                            )
                        )
                    except Exception as exc:  # noqa: BLE001
                        log(
                            f"Campaign {campaign_id} follow-up status poll failed: {type(exc).__name__}"
                        )
                    with DBSession() as session:
                        camp = session.scalar(
                            sa.select(Campaign)
                            .where(Campaign.id == campaign_id)
                            .with_for_update()
                        )
                        row = session.get(CampaignStep, row_id)
                        if camp is not None and row is not None:
                            row.context = {
                                **(row.context or {}),
                                "last_polled_at": utcnow_naive().isoformat(),
                            }
                            step_def = next(
                                (
                                    CampaignStepInput.model_validate(s)
                                    for s in camp.plan.definition.get("steps", [])
                                    if s.get("key") == row.key
                                ),
                                None,
                            )
                            if step_def is not None:
                                _sync_step_execution(session, step_def, row)
                            session.commit()
                    continue
                if kind == "survey_sim":
                    try:
                        runner.run(
                            asyncio.wait_for(
                                run_campaign_survey_sim(
                                    campaign_id, row_id, request_id
                                ),
                                45,
                            )
                        )
                    except Exception as exc:  # noqa: BLE001
                        log(
                            f"Campaign {campaign_id} survey-sim dispatch failed: {type(exc).__name__}"
                        )
                        with DBSession() as session:
                            row = session.get(CampaignStep, row_id)
                            if row is not None:
                                stage = request_id.get("stage", "planned")
                                ctx = dict(row.context or {})
                                sim_ctx = dict(ctx.get("survey_sim") or {})
                                entry = dict(sim_ctx.get(stage) or {})
                                entry["status"] = "failure"
                                entry["message"] = (
                                    f"Dispatch failed: {type(exc).__name__}"
                                )
                                sim_ctx[stage] = entry
                                ctx["survey_sim"] = sim_ctx
                                row.context = ctx
                                session.commit()
                    continue
                cancel_not_supported = False
                try:
                    runner.run(
                        asyncio.wait_for(perform_facility_action(kind, request_id), 45)
                    )
                except NotImplementedError:
                    cancel_not_supported = kind in {
                        "cancel_followup",
                        "cancel_step_followup",
                    }
                    log(f"Campaign {campaign_id} {kind} requires manual cancellation")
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
                    if kind in {"send_step_followup", "cancel_step_followup"}:
                        child = session.get(CampaignStepFollowup, row_id)
                        is_send = kind == "send_step_followup"
                        expected = "sending" if is_send else "canceling"
                        if child is None or child.state != expected:
                            continue
                        fkind = (
                            classify_followup_status(child.followup_request.status)
                            if child.followup_request
                            else ""
                        )
                        if is_send and fkind == "queued":
                            child.state = "queued"
                        elif is_send and fkind == "observed":
                            child.state = "observed"
                        elif is_send and fkind == "failed":
                            child.state = "failed"
                            child.message = child.followup_request.status
                        elif not is_send and (
                            fkind == "canceled" or child.followup_request is None
                        ):
                            child.state = "canceled"
                        else:
                            child.state = "review_send" if is_send else "review_cancel"
                            child.message = (
                                "Facility queue requires manual cancellation"
                                if cancel_not_supported
                                else "Verify request status with the facility"
                            )
                        session.commit()
                        continue
                    row = session.get(CampaignStep, row_id)
                    is_send = kind in {"send", "send_followup"}
                    expected = "sending" if is_send else "canceling"
                    if row is None or row.state != expected:
                        continue
                    if kind in {"send_followup", "cancel_followup"}:
                        fkind = (
                            classify_followup_status(row.followup_request.status)
                            if row.followup_request
                            else ""
                        )
                        if is_send and fkind == "queued":
                            row.state = "queued"
                        elif is_send and fkind == "observed":
                            row.state = "observed"
                        elif is_send and fkind == "failed":
                            row.state = "failed"
                            row.message = row.followup_request.status
                        elif not is_send and (
                            fkind == "canceled" or row.followup_request is None
                        ):
                            row.state = "canceled"
                        else:
                            row.state = "review_send" if is_send else "review_cancel"
                            row.message = (
                                "Facility queue requires manual cancellation"
                                if cancel_not_supported
                                else "Verify request status with the facility"
                            )
                    else:
                        status = row.request.status if row.request else None
                        if is_send and status in SUBMITTED:
                            row.state = "queued"
                        elif not is_send and (status in REMOVED or row.request is None):
                            replan_loc = (row.context or {}).get(
                                "replan_for_localization_id"
                            )
                            camp = session.get(Campaign, campaign_id)
                            if (
                                replan_loc is not None
                                and camp is not None
                                and not camp.stopped_at
                            ):
                                prev = list(
                                    (row.context or {}).get("previous_request_ids")
                                    or []
                                )
                                if (
                                    row.request_id is not None
                                    and row.request_id not in prev
                                ):
                                    prev.append(row.request_id)
                                ctx = {
                                    **(row.context or {}),
                                    "previous_request_ids": prev,
                                    "exclude_observed_since_t0": True,
                                    "adapted_localization_id": replan_loc,
                                }
                                ctx.pop("replan_for_localization_id", None)
                                row.context = ctx
                                row.request_id = None
                                row.state = "waiting"
                                row.message = "Adapting plan to updated skymap (skipping already-observed fields)"
                            else:
                                row.state = "canceled"
                        else:
                            row.state = "review_send" if is_send else "review_cancel"
                            row.message = "Verify request status with the facility"
                    session.commit()
        except Exception as exc:  # noqa: BLE001
            log(f"Could not advance campaign {campaign_id}: {type(exc).__name__}")
