import json
from datetime import timedelta

import sqlalchemy as sa
from lxml import etree
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload

from baselayer.app.env import load_env

from ..models import (
    Campaign,
    CampaignEvaluation,
    CampaignPlan,
    CampaignPlanSubscription,
    CampaignStep,
    GcnEvent,
    GcnEventAssociation,
    GcnNotice,
    Group,
    Localization,
    LocalizationProperty,
    UserNotification,
)
from .campaign_counterpart import broker_counterpart
from .campaign_rules import CampaignPlanInput, evaluate_gw_trigger, finite_number

_, cfg = load_env()
NOTICE_TYPES = ("LVC_PRELIMINARY", "LVC_INITIAL", "LVC_UPDATE")


def gw_notice_properties(notice_type, notice_format, content, mode="production"):
    if notice_type not in NOTICE_TYPES:
        return None
    if notice_format == "json":
        data = json.loads(content)
        superevent_id = str(data.get("superevent_id") or "")
        if mode == "production":
            if not superevent_id.startswith("S"):
                return None
        elif mode == "rehearsal":
            if not superevent_id.startswith("M"):
                return None
        else:
            return None
        event = data.get("event") or {}
        if event.get("significant") is False:
            return None
        props = dict(event.get("properties") or {})
        if event.get("far") is not None:
            props["FAR"] = event["far"]
        classification = event.get("classification") or {}
        if "BNS" in classification or "NSBH" in classification:
            props["BNS_NSBH"] = float(classification.get("BNS") or 0.0) + float(
                classification.get("NSBH") or 0.0
            )
        return props
    if notice_format == "voevent":
        root = etree.fromstring(content)
        grace_id = root.find(".//Param[@name='GraceID']")
        significant = root.find(".//Param[@name='Significant']")
        if grace_id is None or (
            significant is not None and significant.get("value") == "0"
        ):
            return None
        grace_value = grace_id.get("value", "")
        if mode == "production":
            if root.get("role") != "observation" or not grace_value.startswith("S"):
                return None
        elif mode == "rehearsal":
            if root.get("role") != "test" and not grace_value.startswith("M"):
                return None
        else:
            return None
        props = {}
        for name in ("HasNS", "HasRemnant", "FAR", "BNS", "NSBH"):
            node = root.find(f".//Param[@name='{name}']")
            if node is not None and node.get("value") is not None:
                props[name] = float(node.get("value"))
        if "BNS" in props or "NSBH" in props:
            props["BNS_NSBH"] = props.get("BNS", 0.0) + props.get("NSBH", 0.0)
        return props
    return None


def production_notice_properties(notice_type, notice_format, content):
    return gw_notice_properties(notice_type, notice_format, content, mode="production")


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


def record_and_notify_campaign_evaluation(
    session,
    plan,
    event,
    passed: bool,
    failed_reasons: list[str] | None = None,
    *,
    notice_id: int | None = None,
    details: dict | None = None,
):
    """Record a deduped pass/fail evaluation and notify subscribed users for this plan."""
    outcome = "pass" if passed else "fail"
    reasons = list(failed_reasons or [])

    existing_eval = session.scalar(
        sa.select(CampaignEvaluation.id).where(
            CampaignEvaluation.plan_id == plan.id,
            CampaignEvaluation.event_id == event.id,
            CampaignEvaluation.notice_id == notice_id
            if notice_id is not None
            else CampaignEvaluation.notice_id.is_(None),
            CampaignEvaluation.outcome == outcome,
        )
    )
    if existing_eval is not None:
        return []

    session.add(
        CampaignEvaluation(
            plan_id=plan.id,
            event_id=event.id,
            notice_id=notice_id,
            outcome=outcome,
            failed_gates=reasons,
            details=details,
        )
    )

    matching_modes = ("pass", "both") if passed else ("fail", "both")
    subscriptions = session.scalars(
        sa.select(CampaignPlanSubscription).where(
            CampaignPlanSubscription.plan_id == plan.id,
            CampaignPlanSubscription.notify_on.in_(matching_modes),
        )
    ).all()
    if not subscriptions:
        return []

    event_label = (
        event.aliases[0] if getattr(event, "aliases", None) else None
    ) or event.dateobs.isoformat()
    plan_label = (
        f"Group {plan.group_id} {plan.trigger_type.upper()} {plan.mode} v{plan.version}"
    )
    if passed:
        text = f"Campaign trigger PASSED ({plan_label}) for {event_label}."
    else:
        reason_str = "; ".join(reasons) if reasons else "trigger criteria not met"
        text = (
            f"Campaign trigger FAILED ({plan_label}) for {event_label}: {reason_str}."
        )
    url = f"/gcn_events/{event.dateobs.isoformat()}"

    notifications = [
        UserNotification(
            user_id=sub.user_id,
            text=text,
            notification_type="campaign_evaluation",
            url=url,
        )
        for sub in subscriptions
    ]
    session.add_all(notifications)
    return notifications


def discover_gw_campaigns(session, now):
    versions = (
        sa.select(
            CampaignPlan.group_id,
            CampaignPlan.mode,
            CampaignPlan.plan_key,
            sa.func.max(CampaignPlan.version).label("version"),
        )
        .where(CampaignPlan.trigger_type == "gw")
        .group_by(CampaignPlan.group_id, CampaignPlan.mode, CampaignPlan.plan_key)
        .subquery()
    )
    plans = session.scalars(
        sa.select(CampaignPlan)
        .join(
            versions,
            sa.and_(
                versions.c.group_id == CampaignPlan.group_id,
                versions.c.mode == CampaignPlan.mode,
                versions.c.plan_key == CampaignPlan.plan_key,
                versions.c.version == CampaignPlan.version,
            ),
        )
        .where(CampaignPlan.enabled, CampaignPlan.trigger_type == "gw")
    ).all()
    if not plans:
        return

    public_group_id = session.scalar(
        sa.select(Group.id).where(Group.name == cfg["misc.public_group_name"])
    )
    existing = sa.select(Campaign.event_id, Campaign.group_id).where(
        Campaign.event_id == GcnEvent.id, Campaign.trigger_type == "gw"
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
                ~existing.where(
                    Campaign.group_id == plan.group_id,
                    Campaign.mode == plan.mode,
                    Campaign.plan_key == plan.plan_key,
                ).exists(),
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
                gw_properties = gw_notice_properties(
                    notice.notice_type,
                    notice.notice_format,
                    notice.content,
                    mode=plan.mode,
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
            has_remnant = finite_number(gw_properties.get("HasRemnant"))
            far_hz = finite_number(gw_properties.get("FAR"))
            bns_nsbh_prob = finite_number(gw_properties.get("BNS_NSBH"))
            gal_lat = finite_number(properties.data.get("galactic_latitude_deg"))
            has_grb = has_confirmed_grb(session, event, allowed_groups)
            passed, failed_reasons = evaluate_gw_trigger(
                definition.criteria,
                area,
                distance,
                has_ns,
                has_grb,
                far_hz=far_hz,
                bns_nsbh_prob=bns_nsbh_prob,
                has_remnant=has_remnant,
                galactic_latitude_deg=gal_lat,
            )
            if not passed:
                record_and_notify_campaign_evaluation(
                    session,
                    plan,
                    event,
                    passed=False,
                    failed_reasons=failed_reasons,
                    notice_id=notice.id,
                    details={
                        "area_90_deg2": area,
                        "distance_mpc": distance,
                        "has_ns": has_ns,
                        "confirmed_grb": has_grb,
                    },
                )
                continue
            counterpart = None
            if definition.criteria.require_broker_match:
                counterpart = broker_counterpart(
                    session,
                    definition.broker_filter_ids,
                    plan.group_id,
                    event.dateobs,
                    localization.id,
                )
                if counterpart is None:
                    record_and_notify_campaign_evaluation(
                        session,
                        plan,
                        event,
                        passed=False,
                        failed_reasons=[
                            "require_broker_match: no matching broker candidate in localization"
                        ],
                        notice_id=notice.id,
                        details={
                            "area_90_deg2": area,
                            "distance_mpc": distance,
                            "has_ns": has_ns,
                            "confirmed_grb": has_grb,
                        },
                    )
                    continue
            campaign_id = session.scalar(
                insert(Campaign)
                .values(
                    plan_id=plan.id,
                    group_id=plan.group_id,
                    event_id=event.id,
                    trigger_type=plan.trigger_type,
                    mode=plan.mode,
                    plan_key=plan.plan_key,
                    is_public=bool(
                        definition.auto_publish and plan.mode == "production"
                    ),
                    localization_id=localization.id,
                    activation={
                        "notice_id": notice.id,
                        "area_90_deg2": area,
                        "distance_mpc": distance,
                        "has_ns": has_ns,
                        "confirmed_grb": has_grb,
                        **({"broker_match": counterpart} if counterpart else {}),
                    },
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        "event_id",
                        "group_id",
                        "trigger_type",
                        "mode",
                        "plan_key",
                    ]
                )
                .returning(Campaign.id)
            )
            if campaign_id is not None:
                session.add_all(
                    CampaignStep(campaign_id=campaign_id, key=step.key)
                    for step in definition.steps
                )
                record_and_notify_campaign_evaluation(
                    session,
                    plan,
                    event,
                    passed=True,
                    notice_id=notice.id,
                    details={
                        "campaign_id": campaign_id,
                        "area_90_deg2": area,
                        "distance_mpc": distance,
                        "has_ns": has_ns,
                        "confirmed_grb": has_grb,
                    },
                )
