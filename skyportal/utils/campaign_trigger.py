import json
from datetime import timedelta
from functools import lru_cache

import requests
import sqlalchemy as sa
from astropy.coordinates import SkyCoord
from lxml import etree
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload

from baselayer.app.env import load_env

from ..models import (
    Allocation,
    Campaign,
    CampaignEvaluation,
    CampaignPlan,
    CampaignStep,
    GcnEvent,
    GcnEventAssociation,
    GcnNotice,
    Group,
    Instrument,
    Localization,
    LocalizationProperty,
)
from .campaign_counterpart import broker_counterpart, confirmed_counterpart_for_event
from .campaign_rules import (
    GW_STAGE_BY_NOTICE_TYPE,
    NEUTRINO_NOTICE_TYPES,
    CampaignPlanInput,
    chirp_mass_probability,
    evaluate_galactic_sn_trigger,
    evaluate_grb_trigger,
    evaluate_gw_trigger,
    evaluate_neutrino_trigger,
    finite_number,
)
from .gcn import is_retraction

_, cfg = load_env()
GW_NOTICE_TYPES = tuple(GW_STAGE_BY_NOTICE_TYPE)
GRB_NOTICE_TYPES = (
    "FERMI_GBM_FLT_POS",
    "FERMI_GBM_GND_POS",
    "FERMI_GBM_FIN_POS",
    "FERMI_LAT_POS_INI",
    "FERMI_LAT_POS_UPD",
    "FERMI_LAT_POS_DIAG",
    "FERMI_LAT_GND",
    "svom.voevent.eclairs",
    "svom.voevent.grm",
    "einstein_probe.wxt.alert",
    "SWIFT_BAT_GRB_POS_ACK",
    "COSI_GRB",
    "GLINT_LENSED_GRB",
)
GALACTIC_SN_NOTICE_TYPES = ("SNEWS", "SNEWS_TEST", "snews2.coincidence")
NOTICE_TYPES = GW_NOTICE_TYPES
NOTICE_TYPES_BY_TRIGGER = {
    "gw": GW_NOTICE_TYPES,
    "neutrino": NEUTRINO_NOTICE_TYPES,
    "grb": GRB_NOTICE_TYPES,
    "galactic_sn": GALACTIC_SN_NOTICE_TYPES,
}
_ICECUBE_STREAM_NAMES = {
    "ICECUBE_ASTROTRACK_GOLD": "ICECUBE_Astrotrack_GOLD",
    "ICECUBE_ASTROTRACK_BRONZE": "ICECUBE_Astrotrack_BRONZE",
    "ICECUBE_CASCADE": "ICECUBE_Cascade",
}
CHIRP_MASS_WAIT_MINUTES = 60


def gw_notice_properties(notice_type, notice_format, content, mode="production"):
    if notice_type not in GW_NOTICE_TYPES:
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
        if event.get("group"):
            props["Group"] = str(event["group"])
        if event.get("search"):
            props["Search"] = str(event["search"])
        instruments = event.get("instruments")
        if isinstance(instruments, list):
            props["Instruments"] = [str(i) for i in instruments if i]
        classification = event.get("classification") or {}
        if "BNS" in classification or "NSBH" in classification:
            props["BNS_NSBH"] = float(classification.get("BNS") or 0.0) + float(
                classification.get("NSBH") or 0.0
            )
        if "NSBH" in classification:
            props["NSBH"] = float(classification.get("NSBH") or 0.0)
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
        for name in (
            "HasNS",
            "HasRemnant",
            "HasMassGap",
            "HasSSM",
            "FAR",
            "BNS",
            "NSBH",
        ):
            node = root.find(f".//Param[@name='{name}']")
            if node is not None and node.get("value") is not None:
                props[name] = float(node.get("value"))
        if "BNS" in props or "NSBH" in props:
            props["BNS_NSBH"] = props.get("BNS", 0.0) + props.get("NSBH", 0.0)
        for text_name in ("Group", "Search"):
            node = root.find(f".//Param[@name='{text_name}']")
            if node is not None and node.get("value"):
                props[text_name] = node.get("value").strip()
        inst_node = root.find(".//Param[@name='Instruments']")
        if inst_node is not None and inst_node.get("value"):
            props["Instruments"] = [
                s.strip() for s in inst_node.get("value").split(",") if s.strip()
            ]
        return props
    return None


def production_notice_properties(notice_type, notice_format, content):
    return gw_notice_properties(notice_type, notice_format, content, mode="production")


def _parse_float(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip().lstrip(">=").strip()
        if not value:
            return None
    try:
        return finite_number(float(value))
    except (TypeError, ValueError):
        return None


def _energy_to_tev(value, unit=None):
    num = _parse_float(value)
    if num is None:
        return None
    u = str(unit or "TeV").strip().lower()
    if u == "pev":
        return num * 1000.0
    if u == "gev":
        return num / 1000.0
    if u == "mev":
        return num / 1e6
    if u == "ev":
        return num / 1e12
    return num


def neutrino_notice_properties(notice_type, notice_format, content, mode="production"):
    """Extract normalized neutrino alert fields from IceCube VOEvent XML or GCN JSON."""
    if notice_type not in NEUTRINO_NOTICE_TYPES:
        return None
    stream_default = _ICECUBE_STREAM_NAMES.get(notice_type, notice_type)
    if notice_format == "json":
        data = json.loads(content)
        simulated = data.get("alert_tense") in {"test", "injection"}
        if mode == "production" and simulated:
            return None
        if mode == "rehearsal" and not simulated:
            return None
        if mode not in ("production", "rehearsal"):
            return None
        ra = _parse_float(data.get("ra"))
        dec = _parse_float(data.get("dec"))
        props = {
            "alert_stream": stream_default,
            "retracted": is_retraction(data),
            "has_data_quality_issues": bool(data.get("has_data_quality_issues", False)),
        }
        if ra is not None:
            props["ra_deg"] = ra
        if dec is not None:
            props["dec_deg"] = dec
        if (err := _parse_float(data.get("ra_dec_error"))) is not None:
            props["error_radius_deg"] = err
        if (p_astro := _parse_float(data.get("p_astro"))) is not None:
            props["p_astro"] = p_astro
        if (sig := _parse_float(data.get("signalness"))) is not None:
            props["signalness"] = sig
        if (energy_tev := _parse_float(data.get("nu_energy"))) is not None:
            props["energy_tev"] = energy_tev
        if (p_obs := _parse_float(data.get("observable_probability"))) is not None:
            props["observable_probability"] = p_obs
        if (b_gal := _parse_float(data.get("galactic_latitude_deg"))) is not None:
            props["galactic_latitude_deg"] = b_gal
        return props

    if notice_format == "voevent":
        root = etree.fromstring(content)
        role = (root.get("role") or "").lower()
        if mode == "production" and role != "observation":
            return None
        if mode == "rehearsal" and role != "test":
            return None
        if mode not in ("production", "rehearsal"):
            return None
        props = {
            "alert_stream": stream_default,
            "retracted": is_retraction(root),
            "has_data_quality_issues": False,
        }
        loc = root.find("./WhereWhen/ObsDataLocation/ObservationLocation")
        if loc is not None:
            ra_el = loc.find(".//Position2D/Value2/C1")
            dec_el = loc.find(".//Position2D/Value2/C2")
            err_el = loc.find(".//Position2D/Error2Radius")
            if ra_el is not None and (ra_val := _parse_float(ra_el.text)) is not None:
                props["ra_deg"] = ra_val
            if (
                dec_el is not None
                and (dec_val := _parse_float(dec_el.text)) is not None
            ):
                props["dec_deg"] = dec_val
            if (
                err_el is not None
                and (err_val := _parse_float(err_el.text)) is not None
            ):
                props["error_radius_deg"] = err_val
        for param in root.findall(".//Param"):
            name = (param.get("name") or "").strip()
            val = param.get("value")
            if not name or val is None:
                continue
            low = name.lower()
            if low == "signalness":
                num = _parse_float(val)
                if num is not None:
                    props["signalness"] = num
            elif low == "p_astro":
                num = _parse_float(val)
                if num is not None:
                    props["p_astro"] = num
            elif low == "energy":
                num = _energy_to_tev(val, unit=param.get("unit"))
                if num is not None:
                    props["energy_tev"] = num
            elif low in {"has_data_quality_issues", "data_quality_issue"}:
                props["has_data_quality_issues"] = str(val).strip().lower() in {
                    "1",
                    "true",
                    "yes",
                }
            elif low in {"alert_stream", "stream"} and str(val).strip():
                # Keep canonical GCN notice type when VOEvent stream param is numeric (e.g. "24")
                if not str(val).strip().isdigit():
                    props["alert_stream"] = str(val).strip()
        return props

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


@lru_cache(maxsize=512)
def fetch_chirp_mass_bins(superevent_id, _notice_id, _minute):
    """LVK's binned chirp mass estimate from GraceDB, or None while it is not there."""
    try:
        response = requests.get(
            f"{cfg['app.gracedb_endpoint']}superevents/{superevent_id}/files/mchirp_source.json",
            timeout=5,
        )
        response.raise_for_status()
        data = response.json()
        return data["bin_edges"], data["probabilities"]
    except (requests.RequestException, KeyError, ValueError):
        return None


def _plan_max_minutes(definition):
    return max((step.end_minute for step in definition.steps), default=1440)


def _passed_outcome_for_definition(definition):
    return (
        "notify"
        if getattr(definition, "decision_mode", "execute")
        in {"advisory", "notify_only"}
        else "pass"
    )


def record_and_notify_campaign_evaluation(
    session,
    plan,
    event,
    passed: bool,
    failed_reasons: list[str] | None = None,
    *,
    outcome: str | None = None,
    notice_id: int | None = None,
    details: dict | None = None,
):
    """Record a deduped pass/notify/fail evaluation; after-insert dispatches notifications via notification_queue."""
    resolved_outcome = (
        outcome
        if outcome in {"pass", "notify", "fail"}
        else ("pass" if passed else "fail")
    )
    reasons = list(failed_reasons or [])

    existing_eval = session.scalar(
        sa.select(CampaignEvaluation.id).where(
            CampaignEvaluation.plan_id == plan.id,
            CampaignEvaluation.event_id == event.id,
            CampaignEvaluation.notice_id == notice_id
            if notice_id is not None
            else CampaignEvaluation.notice_id.is_(None),
            CampaignEvaluation.outcome == resolved_outcome,
        )
    )
    if existing_eval is not None:
        return None

    evaluation = CampaignEvaluation(
        plan_id=plan.id,
        event_id=event.id,
        notice_id=notice_id,
        outcome=resolved_outcome,
        failed_gates=reasons,
        details=details,
    )
    session.add(evaluation)
    return evaluation


def latest_active_plans(session, trigger_type):
    """Return the latest enabled CampaignPlan per (group_id, mode, plan_key) for a trigger type."""
    versions = (
        sa.select(
            CampaignPlan.group_id,
            CampaignPlan.mode,
            CampaignPlan.plan_key,
            sa.func.max(CampaignPlan.version).label("version"),
        )
        .where(CampaignPlan.trigger_type == trigger_type)
        .group_by(CampaignPlan.group_id, CampaignPlan.mode, CampaignPlan.plan_key)
        .subquery()
    )
    return session.scalars(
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
        .where(CampaignPlan.enabled, CampaignPlan.trigger_type == trigger_type)
    ).all()


def discover_gw_campaigns(session, now):
    plans = latest_active_plans(session, "gw")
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
        max_minutes = _plan_max_minutes(definition)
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
                GcnNotice.notice_type.in_(GW_NOTICE_TYPES),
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
            area_key = (
                "area_50"
                if definition.criteria.area_metric in {"full_50", "observable_50"}
                else "area_90"
            )
            area = finite_number(
                properties.data.get(area_key)
                if properties.data.get(area_key) is not None
                else properties.data.get("area_90")
            )
            distance = finite_number(properties.data.get("distmean"))
            if distance is None and definition.criteria.max_distance_mpc is not None:
                distance = finite_number(localization.marginal_moments[0])
            has_ns = finite_number(gw_properties.get("HasNS"))
            has_remnant = finite_number(gw_properties.get("HasRemnant"))
            has_ssm = finite_number(gw_properties.get("HasSSM"))
            has_mass_gap = finite_number(gw_properties.get("HasMassGap"))
            nsbh_prob = finite_number(gw_properties.get("NSBH"))
            far_hz = finite_number(gw_properties.get("FAR"))
            bns_nsbh_prob = finite_number(gw_properties.get("BNS_NSBH"))
            alert_group = gw_properties.get("Group")
            alert_search = gw_properties.get("Search")
            instruments = gw_properties.get("Instruments")
            n_instruments = len(instruments) if isinstance(instruments, list) else None
            notice_stage = GW_STAGE_BY_NOTICE_TYPE.get(notice.notice_type)
            has_grb = has_confirmed_grb(session, event, allowed_groups)
            waiting_for = {"require_grb"}
            if notice_stage in {"early_warning", "preliminary"} and "initial" in (
                definition.criteria.notice_stage or []
            ):
                waiting_for.add("notice_stage")
            gal_lat = None
            obs_prob = finite_number(properties.data.get("observable_probability"))
            if (
                definition.criteria.min_galactic_latitude_deg is not None
                or definition.criteria.min_observable_probability is not None
            ) and localization.contour:
                ra, dec = localization.contour["features"][0]["geometry"]["coordinates"]
                gal_lat = float(SkyCoord(ra, dec, unit="deg").galactic.b.deg)
                if (
                    obs_prob is None
                    and definition.criteria.min_observable_probability is not None
                ):
                    site = _plan_observatory_site(session, definition)
                    if site is not None:
                        from .target_visibility import assess_ground_observability

                        vis = assess_ground_observability(
                            site,
                            float(ra),
                            float(dec),
                            event.dateobs.isoformat() + "Z",
                            max_airmass=2.0,
                            twilight="nautical",
                        )
                        vis_dur = finite_number(vis.get("observable_duration_minutes"))
                        vis_am = finite_number(vis.get("min_airmass"))
                        obs_prob = (
                            1.0
                            if (
                                vis_dur is not None
                                and vis_dur > 0
                                and vis_am is not None
                                and vis_am < 2.0
                            )
                            else 0.0
                        )
            chirp_mass_prob = None
            if definition.criteria.chirp_mass_solar is not None:
                minute = min(
                    int((now - notice.date).total_seconds() // 60),
                    CHIRP_MASS_WAIT_MINUTES,
                )
                bins = fetch_chirp_mass_bins(
                    next(
                        (
                            alias.removeprefix("IGWN#")
                            for alias in event.aliases or []
                            if alias.startswith("IGWN#")
                        ),
                        None,
                    ),
                    notice.id,
                    minute,
                )
                if bins is not None:
                    chirp_mass_prob = chirp_mass_probability(
                        *bins, definition.criteria.chirp_mass_solar
                    )
                elif minute < CHIRP_MASS_WAIT_MINUTES:
                    waiting_for.add("chirp_mass_solar")
            passed, failed_reasons = evaluate_gw_trigger(
                definition.criteria,
                area,
                distance,
                has_ns,
                has_grb,
                far_hz=far_hz,
                bns_nsbh_prob=bns_nsbh_prob,
                has_remnant=has_remnant,
                has_ssm=has_ssm,
                has_mass_gap=has_mass_gap,
                nsbh_prob=nsbh_prob,
                galactic_latitude_deg=gal_lat,
                chirp_mass_prob=chirp_mass_prob,
                observable_probability=obs_prob,
                notice_stage=notice_stage,
                alert_group=alert_group,
                alert_search=alert_search,
                n_instruments=n_instruments,
            )
            if not passed:
                if all(
                    reason.partition(":")[0] in waiting_for for reason in failed_reasons
                ):
                    continue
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
                        **(
                            {"alert_group": alert_group}
                            if alert_group is not None
                            else {}
                        ),
                    },
                )
                continue
            counterpart = None
            if definition.criteria.require_confirmed_counterpart:
                counterpart = confirmed_counterpart_for_event(
                    session, event.dateobs, plan.group_id
                )
                if counterpart is None:
                    record_and_notify_campaign_evaluation(
                        session,
                        plan,
                        event,
                        passed=False,
                        failed_reasons=[
                            "require_confirmed_counterpart: no confirmed counterpart on event yet"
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
            elif definition.criteria.require_broker_match:
                counterpart = broker_counterpart(
                    session,
                    definition.broker_filter_ids,
                    plan.group_id,
                    event.dateobs,
                    localization.id,
                )
                if counterpart is None:
                    continue
            pass_outcome = _passed_outcome_for_definition(definition)
            if definition.decision_mode == "notify_only":
                record_and_notify_campaign_evaluation(
                    session,
                    plan,
                    event,
                    passed=True,
                    outcome="notify",
                    notice_id=notice.id,
                    details={
                        "decision_mode": "notify_only",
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
                        **(
                            {"decision_mode": definition.decision_mode}
                            if definition.decision_mode != "execute"
                            else {}
                        ),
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
                    outcome=pass_outcome,
                    notice_id=notice.id,
                    details={
                        "campaign_id": campaign_id,
                        "decision_mode": definition.decision_mode,
                        "area_90_deg2": area,
                        "distance_mpc": distance,
                        "has_ns": has_ns,
                        "confirmed_grb": has_grb,
                    },
                )


def _plan_observatory_site(session, definition):
    """Resolve the primary ground observatory site (lat, lon, elevation) from plan step allocations."""
    alloc_ids = [step.allocation_id for step in definition.steps if step.allocation_id]
    if not alloc_ids:
        return None
    allocs = session.scalars(
        sa.select(Allocation)
        .where(Allocation.id.in_(alloc_ids))
        .options(selectinload(Allocation.instrument).selectinload(Instrument.telescope))
    ).all()
    alloc_by_id = {alloc.id: alloc for alloc in allocs}
    for alloc_id in alloc_ids:
        alloc = alloc_by_id.get(alloc_id)
        telescope = (
            alloc.instrument.telescope
            if alloc is not None and alloc.instrument is not None
            else None
        )
        if (
            telescope is not None
            and telescope.fixed_location
            and finite_number(telescope.lat) is not None
            and finite_number(telescope.lon) is not None
        ):
            return {
                "lat": float(telescope.lat),
                "lon": float(telescope.lon),
                "elevation": float(telescope.elevation or 0.0),
            }
    return None


def discover_neutrino_campaigns(session, now):
    """Evaluate active neutrino campaign plans against recent IceCube GCN notices."""
    plans = latest_active_plans(session, "neutrino")
    if not plans:
        return

    public_group_id = session.scalar(
        sa.select(Group.id).where(Group.name == cfg["misc.public_group_name"])
    )
    existing = sa.select(Campaign.event_id, Campaign.group_id).where(
        Campaign.event_id == GcnEvent.id, Campaign.trigger_type == "neutrino"
    )
    for plan in plans:
        definition = CampaignPlanInput.model_validate(plan.definition)
        max_minutes = _plan_max_minutes(definition)
        allowed_groups = {plan.group_id, public_group_id} - {None}
        site = _plan_observatory_site(session, definition)
        candidates = session.execute(
            sa.select(GcnEvent, GcnNotice, Localization)
            .join(GcnNotice, GcnNotice.dateobs == GcnEvent.dateobs)
            .outerjoin(Localization, Localization.notice_id == GcnNotice.id)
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
                GcnNotice.notice_type.in_(NEUTRINO_NOTICE_TYPES),
                GcnEvent.localizations.any(Localization.contour.isnot(None)),
            )
            .distinct(GcnEvent.id)
            .order_by(
                GcnEvent.id,
                GcnNotice.date.desc(),
                Localization.id.desc(),
            )
        ).all()
        for event, notice, localization in candidates:
            try:
                alert = neutrino_notice_properties(
                    notice.notice_type,
                    notice.notice_format,
                    notice.content,
                    mode=plan.mode,
                )
            except (ValueError, TypeError, etree.XMLSyntaxError):
                continue
            if alert is None:
                continue
            alert["event_time_utc"] = event.dateobs.isoformat() + "Z"
            if event.retracted:
                alert["retracted"] = True
            passed, failed_reasons = evaluate_neutrino_trigger(
                definition.criteria,
                alert,
                site=site,
                twilight="nautical",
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
                        "alert_stream": alert.get("alert_stream"),
                        "p_astro": alert.get("p_astro"),
                        "signalness": alert.get("signalness"),
                        "energy_tev": alert.get("energy_tev"),
                        "ra_deg": alert.get("ra_deg"),
                        "dec_deg": alert.get("dec_deg"),
                    },
                )
                continue
            pass_outcome = _passed_outcome_for_definition(definition)
            if definition.decision_mode == "notify_only":
                record_and_notify_campaign_evaluation(
                    session,
                    plan,
                    event,
                    passed=True,
                    outcome="notify",
                    notice_id=notice.id,
                    details={
                        "decision_mode": "notify_only",
                        "alert_stream": alert.get("alert_stream"),
                        "p_astro": alert.get("p_astro"),
                        "signalness": alert.get("signalness"),
                        "energy_tev": alert.get("energy_tev"),
                        "ra_deg": alert.get("ra_deg"),
                        "dec_deg": alert.get("dec_deg"),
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
                    localization_id=localization.id if localization else None,
                    activation={
                        "notice_id": notice.id,
                        "alert_stream": alert.get("alert_stream"),
                        "p_astro": alert.get("p_astro"),
                        "signalness": alert.get("signalness"),
                        "energy_tev": alert.get("energy_tev"),
                        "ra_deg": alert.get("ra_deg"),
                        "dec_deg": alert.get("dec_deg"),
                        **(
                            {"decision_mode": definition.decision_mode}
                            if definition.decision_mode != "execute"
                            else {}
                        ),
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
                    outcome=pass_outcome,
                    notice_id=notice.id,
                    details={
                        "campaign_id": campaign_id,
                        "decision_mode": definition.decision_mode,
                        "alert_stream": alert.get("alert_stream"),
                        "p_astro": alert.get("p_astro"),
                        "signalness": alert.get("signalness"),
                        "energy_tev": alert.get("energy_tev"),
                        "ra_deg": alert.get("ra_deg"),
                        "dec_deg": alert.get("dec_deg"),
                    },
                )


def grb_notice_properties(notice_type, notice_format, content, mode="production"):
    """Extract normalized GRB alert fields from GCN JSON or VOEvent XML notices."""
    if notice_type not in GRB_NOTICE_TYPES:
        return None
    if notice_format == "json":
        data = json.loads(content)
        simulated = data.get("alert_tense") in {"test", "injection"}
        if mode == "production" and simulated:
            return None
        if mode == "rehearsal" and not simulated:
            return None
        if mode not in ("production", "rehearsal"):
            return None
        props = {
            "notice_type": notice_type,
            "retracted": is_retraction(data),
        }
        for src, dst in (
            ("ra", "ra_deg"),
            ("dec", "dec_deg"),
            ("duration_t90_sec", "duration_t90_sec"),
            ("t90", "duration_t90_sec"),
            ("ep_z_mev", "ep_z_mev"),
            ("ml_merger_probability", "ml_merger_probability"),
            ("redshift", "redshift"),
            ("extinction_av_mag", "extinction_av_mag"),
            ("moon_illumination", "moon_illumination"),
            ("observable_probability", "observable_probability"),
            ("galactic_latitude_deg", "galactic_latitude_deg"),
            ("cluster_overlap_fraction", "cluster_overlap_fraction"),
            ("local_galaxy_overlap_fraction", "local_galaxy_overlap_fraction"),
        ):
            if (val := _parse_float(data.get(src))) is not None:
                props.setdefault(dst, val)
        for bkey in ("high_polarization_flag", "repeated_flaring"):
            if bkey in data:
                props[bkey] = bool(data[bkey])
        if isinstance(data.get("coincident_trigger"), dict):
            props["coincident_trigger"] = data["coincident_trigger"]
        return props

    if notice_format == "voevent":
        root = etree.fromstring(content)
        role = (root.get("role") or "").lower()
        if mode == "production" and role not in {"observation", ""}:
            return None
        if mode == "rehearsal" and role != "test":
            return None
        if mode not in ("production", "rehearsal"):
            return None
        props = {
            "notice_type": notice_type,
            "retracted": is_retraction(root),
        }
        loc = root.find("./WhereWhen/ObsDataLocation/ObservationLocation")
        if loc is not None:
            ra_el = loc.find(".//Position2D/Value2/C1")
            dec_el = loc.find(".//Position2D/Value2/C2")
            err_el = loc.find(".//Position2D/Error2Radius")
            if ra_el is not None and (ra_val := _parse_float(ra_el.text)) is not None:
                props["ra_deg"] = ra_val
            if (
                dec_el is not None
                and (dec_val := _parse_float(dec_el.text)) is not None
            ):
                props["dec_deg"] = dec_val
            if (
                err_el is not None
                and (err_val := _parse_float(err_el.text)) is not None
                and err_val > 0
            ):
                props["area_deg2"] = 3.141592653589793 * err_val * err_val
        for param in root.findall(".//Param"):
            name = (param.get("name") or "").strip().lower()
            val = param.get("value")
            if not name or val is None:
                continue
            if name in {"t90", "duration_t90", "long_short"}:
                if name == "long_short":
                    if "short" in str(val).lower():
                        props.setdefault("duration_t90_sec", 1.0)
                    elif "long" in str(val).lower():
                        props.setdefault("duration_t90_sec", 10.0)
                elif (num := _parse_float(val)) is not None:
                    props["duration_t90_sec"] = num
            elif name == "ep_z_mev" and (num := _parse_float(val)) is not None:
                props["ep_z_mev"] = num
            elif (
                name == "ml_merger_probability"
                and (num := _parse_float(val)) is not None
            ):
                props["ml_merger_probability"] = num
            elif name == "redshift" and (num := _parse_float(val)) is not None:
                props["redshift"] = num
        return props

    return None


def galactic_sn_notice_properties(
    notice_type, notice_format, content, mode="production"
):
    """Extract normalized Galactic supernova (SNEWS) alert fields."""
    if notice_type not in GALACTIC_SN_NOTICE_TYPES:
        return None
    if notice_format == "json":
        data = json.loads(content)
        simulated = data.get("alert_tense") in {"test", "injection"}
        if (simulated or notice_type == "SNEWS_TEST") != (mode == "rehearsal"):
            return None
        props = {"notice_type": notice_type, "retracted": is_retraction(data)}
        if (ra := _parse_float(data.get("ra"))) is not None:
            props["ra_deg"] = ra
        if (dec := _parse_float(data.get("dec"))) is not None:
            props["dec_deg"] = dec
        return props
    if notice_format == "voevent":
        root = etree.fromstring(content)
        simulated = (root.get("role") or "").lower() == "test"
        if (simulated or notice_type == "SNEWS_TEST") != (mode == "rehearsal"):
            return None
        props = {"notice_type": notice_type, "retracted": is_retraction(root)}
        loc = root.find("./WhereWhen/ObsDataLocation/ObservationLocation")
        if loc is not None:
            ra_el = loc.find(".//Position2D/Value2/C1")
            dec_el = loc.find(".//Position2D/Value2/C2")
            if ra_el is not None and (ra_val := _parse_float(ra_el.text)) is not None:
                props["ra_deg"] = ra_val
            if (
                dec_el is not None
                and (dec_val := _parse_float(dec_el.text)) is not None
            ):
                props["dec_deg"] = dec_val
        return props
    return None


def discover_grb_campaigns(session, now):
    """Evaluate active GRB campaign plans against recent Fermi/SVOM/EP/COSI/GLINT GCN notices."""
    plans = latest_active_plans(session, "grb")
    if not plans:
        return

    public_group_id = session.scalar(
        sa.select(Group.id).where(Group.name == cfg["misc.public_group_name"])
    )
    existing = sa.select(Campaign.event_id, Campaign.group_id).where(
        Campaign.event_id == GcnEvent.id, Campaign.trigger_type == "grb"
    )
    for plan in plans:
        definition = CampaignPlanInput.model_validate(plan.definition)
        max_minutes = _plan_max_minutes(definition)
        allowed_groups = {plan.group_id, public_group_id} - {None}
        site = _plan_observatory_site(session, definition)
        candidates = session.execute(
            sa.select(GcnEvent, GcnNotice, Localization, LocalizationProperty)
            .join(GcnNotice, GcnNotice.dateobs == GcnEvent.dateobs)
            .join(Localization, Localization.notice_id == GcnNotice.id)
            .join(
                LocalizationProperty,
                LocalizationProperty.localization_id == Localization.id,
            )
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
                GcnNotice.notice_type.in_(GRB_NOTICE_TYPES),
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
        for event, notice, localization, loc_prop in candidates:
            try:
                alert = grb_notice_properties(
                    notice.notice_type,
                    notice.notice_format,
                    notice.content,
                    mode=plan.mode,
                )
            except (ValueError, TypeError, etree.XMLSyntaxError):
                continue
            if alert is None:
                continue
            alert["event_time_utc"] = event.dateobs.isoformat() + "Z"
            if event.retracted:
                alert["retracted"] = True
            if isinstance(loc_prop.data, dict):
                area_key = (
                    "area_50"
                    if definition.criteria.area_metric in {"full_50", "observable_50"}
                    else "area_90"
                )
                area = finite_number(
                    loc_prop.data.get(area_key)
                    if loc_prop.data.get(area_key) is not None
                    else loc_prop.data.get("area_90")
                )
                if area is not None:
                    alert["area_deg2"] = area
            if "ra_deg" not in alert:
                ra, dec = localization.contour["features"][0]["geometry"]["coordinates"]
                alert["ra_deg"] = float(ra)
                alert["dec_deg"] = float(dec)
            passed, failed_reasons = evaluate_grb_trigger(
                definition.criteria, alert, site=site, twilight="nautical"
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
                        "notice_type": notice.notice_type,
                        "area_deg2": alert.get("area_deg2"),
                        "duration_t90_sec": alert.get("duration_t90_sec"),
                    },
                )
                continue
            pass_outcome = _passed_outcome_for_definition(definition)
            if definition.decision_mode == "notify_only":
                record_and_notify_campaign_evaluation(
                    session,
                    plan,
                    event,
                    passed=True,
                    outcome="notify",
                    notice_id=notice.id,
                    details={
                        "decision_mode": "notify_only",
                        "notice_type": notice.notice_type,
                        "area_deg2": alert.get("area_deg2"),
                        "duration_t90_sec": alert.get("duration_t90_sec"),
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
                        "notice_type": notice.notice_type,
                        "area_deg2": alert.get("area_deg2"),
                        "duration_t90_sec": alert.get("duration_t90_sec"),
                        **(
                            {"decision_mode": definition.decision_mode}
                            if definition.decision_mode != "execute"
                            else {}
                        ),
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
                    outcome=pass_outcome,
                    notice_id=notice.id,
                    details={
                        "campaign_id": campaign_id,
                        "decision_mode": definition.decision_mode,
                        "notice_type": notice.notice_type,
                        "area_deg2": alert.get("area_deg2"),
                    },
                )


def discover_galactic_sn_campaigns(session, now):
    """Evaluate active Galactic supernova (SNEWS) campaign plans against recent SNEWS notices."""
    plans = latest_active_plans(session, "galactic_sn")
    if not plans:
        return

    public_group_id = session.scalar(
        sa.select(Group.id).where(Group.name == cfg["misc.public_group_name"])
    )
    existing = sa.select(Campaign.event_id, Campaign.group_id).where(
        Campaign.event_id == GcnEvent.id, Campaign.trigger_type == "galactic_sn"
    )
    for plan in plans:
        definition = CampaignPlanInput.model_validate(plan.definition)
        max_minutes = _plan_max_minutes(definition)
        allowed_groups = {plan.group_id, public_group_id} - {None}
        site = _plan_observatory_site(session, definition)
        candidates = session.execute(
            sa.select(GcnEvent, GcnNotice, Localization)
            .join(GcnNotice, GcnNotice.dateobs == GcnEvent.dateobs)
            .outerjoin(Localization, Localization.notice_id == GcnNotice.id)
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
                GcnNotice.notice_type.in_(GALACTIC_SN_NOTICE_TYPES),
            )
            .distinct(GcnEvent.id)
            .order_by(GcnEvent.id, GcnNotice.date.desc(), Localization.id.desc())
        ).all()
        for event, notice, localization in candidates:
            try:
                alert = galactic_sn_notice_properties(
                    notice.notice_type,
                    notice.notice_format,
                    notice.content,
                    mode=plan.mode,
                )
            except (ValueError, TypeError, etree.XMLSyntaxError):
                continue
            if alert is None:
                continue
            alert["event_time_utc"] = event.dateobs.isoformat() + "Z"
            if event.retracted:
                alert["retracted"] = True
            passed, failed_reasons = evaluate_galactic_sn_trigger(
                definition.criteria, alert, site=site, twilight="nautical"
            )
            if not passed:
                record_and_notify_campaign_evaluation(
                    session,
                    plan,
                    event,
                    passed=False,
                    failed_reasons=failed_reasons,
                    notice_id=notice.id,
                    details={"notice_type": notice.notice_type},
                )
                continue
            pass_outcome = _passed_outcome_for_definition(definition)
            if (
                definition.decision_mode == "notify_only"
                or localization is None
                or localization.contour is None
            ):
                record_and_notify_campaign_evaluation(
                    session,
                    plan,
                    event,
                    passed=True,
                    outcome="notify",
                    notice_id=notice.id,
                    details={
                        "decision_mode": definition.decision_mode,
                        "notice_type": notice.notice_type,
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
                        "notice_type": notice.notice_type,
                        **(
                            {"decision_mode": definition.decision_mode}
                            if definition.decision_mode != "execute"
                            else {}
                        ),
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
                    outcome=pass_outcome,
                    notice_id=notice.id,
                    details={
                        "campaign_id": campaign_id,
                        "decision_mode": definition.decision_mode,
                        "notice_type": notice.notice_type,
                    },
                )


def discover_campaigns(session, now):
    """Discover and instantiate campaigns across all supported trigger types."""
    discover_gw_campaigns(session, now)
    discover_neutrino_campaigns(session, now)
    discover_grb_campaigns(session, now)
    discover_galactic_sn_campaigns(session, now)
