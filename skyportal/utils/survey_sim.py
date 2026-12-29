"""Helpers to dispatch survey-sim efficiency analyses and sync their results.

Bridges SkyPortal's legacy SurveyEfficiencyForObservationPlan /
SurveyEfficiencyForObservations endpoints and automated observing campaigns
to a registered ``survey-sim`` AnalysisService (e.g. ``SURVEY_SIM_OSG`` in
``osg-skyportal-plugin``), offloading efficiency simulations from the web
worker onto OSG while keeping the existing efficiency models, APIs, and UI
working seamlessly.
"""

from __future__ import annotations

import asyncio
import datetime
import functools
import json
from typing import Any
from urllib.parse import urljoin

import sqlalchemy as sa
from astropy.time import Time
from sqlalchemy.orm import selectinload

from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.app.models import new_session
from baselayer.log import make_log

from ..utils.naive_datetime import utcnow_naive

log = make_log("survey_sim")
_, cfg = load_env()

SURVEY_SIM_POPULATIONS = (
    "kilonova",
    "fixed_metzger_kn",
    "snia",
    "snii",
    "sniib",
    "sniax",
    "csm",
    "cocoon",
    "tde",
    "fbot",
)

LEGACY_SIMSURVEY_MODELS = ("kilonova", "afterglow", "linear")

ALL_EFFICIENCY_MODEL_NAMES = tuple(
    dict.fromkeys((*LEGACY_SIMSURVEY_MODELS, *SURVEY_SIM_POPULATIONS))
)

# Optional analysis_parameters keys forwarded verbatim when supplied in
# optional_injection_parameters.
_FORWARDED_SURVEY_SIM_KEYS = (
    "population",
    "populations",
    "model",
    "radiation_model",
    "mej",
    "vej",
    "kappa",
    "peak_abs_mag",
    "fade_rate_mag_per_day",
    "min_bands",
    "min_per_band",
    "hw_ra",
    "hw_dec",
    "nside",
    "skymap_nside",
    "seed",
    "rate",
    "z_max",
    "default_depth",
    "n_samples_3d",
    "analyze_imposters",
    "signal_type",
    "imposter_sys_err",
    "followup_budget",
    "require_fast_transient",
    "window_days",
    "start_offset_days",
    "observation_status",
    "max_observations",
)

# Internal tracking keys tucked inside GcnEventAnalysis.analysis_parameters so
# the webhook handler can update the originating efficiency row or campaign step.
_KEY_EFF_ID = "_skyportal_survey_efficiency_id"
_KEY_EFF_TYPE = "_skyportal_survey_efficiency_type"
_KEY_STEP_ID = "_skyportal_campaign_step_id"
_KEY_STEP_STAGE = "_skyportal_campaign_stage"
_KEY_STEP_REQUEST_ID = "_skyportal_campaign_request_id"


def _configured_service_name() -> str | None:
    try:
        name = cfg.get("analysis_services.survey_sim.service_name")
    except Exception:
        name = None
    if isinstance(name, str) and name.strip():
        return name.strip()
    return None


def _is_survey_sim_service(service) -> bool:
    haystack = f"{service.name or ''} {service.url or ''}".lower()
    return any(tok in haystack for tok in ("survey_sim", "survey-sim", "surveysim"))


def _service_query(current_user=None, service_name: str | None = None):
    from ..models import AnalysisService

    stmt = (
        AnalysisService.select(current_user)
        if current_user is not None
        else sa.select(AnalysisService)
    )
    stmt = stmt.where(AnalysisService.enabled.is_(True))
    target_name = service_name or _configured_service_name()
    if target_name:
        stmt = stmt.where(sa.func.lower(AnalysisService.name) == target_name.lower())
    return stmt.order_by(AnalysisService.id.asc())


def find_survey_sim_service(
    session, current_user=None, service_name: str | None = None
):
    """Return the enabled survey-sim AnalysisService, or None if not configured."""
    stmt = _service_query(current_user=current_user, service_name=service_name)
    target_name = service_name or _configured_service_name()
    services = session.scalars(stmt).unique().all()
    if target_name:
        return services[0] if services else None
    for svc in services:
        if _is_survey_sim_service(svc):
            return svc
    return None


async def find_survey_sim_service_async(
    session, current_user=None, service_name: str | None = None
):
    """Async counterpart of ``find_survey_sim_service``."""
    stmt = _service_query(current_user=current_user, service_name=service_name)
    target_name = service_name or _configured_service_name()
    result = await session.scalars(stmt)
    services = result.unique().all()
    if target_name:
        return services[0] if services else None
    for svc in services:
        if _is_survey_sim_service(svc):
            return svc
    return None


def map_model_to_survey_sim(
    model_name: str, optional_injection_parameters: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Translate a SkyPortal efficiency model name and options to survey-sim params."""
    opts = dict(optional_injection_parameters or {})
    key = (model_name or "kilonova").strip().lower()
    params: dict[str, Any] = {}

    if key == "kilonova":
        params["population"] = "kilonova"
        params["model"] = "metzger_kn"
    elif key == "afterglow":
        params["population"] = "kilonova"
        params["model"] = "blastwave"
    elif key == "linear":
        params["population"] = "kilonova"
        params["model"] = "parametric"
        if opts.get("mag") is not None:
            params["peak_abs_mag"] = float(opts["mag"])
        if opts.get("dmag") is not None:
            params["fade_rate_mag_per_day"] = float(opts["dmag"])
    elif key in SURVEY_SIM_POPULATIONS:
        params["population"] = key
        params["model"] = "auto"
    else:
        raise ValueError(
            f"Unsupported model {model_name!r}; expected one of {ALL_EFFICIENCY_MODEL_NAMES}"
        )

    for k in _FORWARDED_SURVEY_SIM_KEYS:
        if k in opts and opts[k] is not None:
            params[k] = opts[k]
    return params


def build_survey_sim_parameters(
    *,
    model_name: str = "kilonova",
    number_of_injections: int = 10000,
    number_of_detections: int = 2,
    detection_threshold: float = 5.0,
    maximum_phase: float | None = 3.0,
    optional_injection_parameters: dict[str, Any] | None = None,
    observation_plan_request_id: int | None = None,
    instrument_name: str | None = None,
    telescope_name: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    window_days: float | None = None,
    localization_cumprob: float | None = None,
    skymap_url: str | None = None,
    hw_ra: float | None = None,
    hw_dec: float | None = None,
    survey_efficiency_id: int | None = None,
    survey_efficiency_type: str | None = None,
    campaign_step_id: int | None = None,
    campaign_stage: str | None = None,
    campaign_request_id: int | None = None,
) -> dict[str, Any]:
    """Assemble ``analysis_parameters`` for ``survey-sim`` ``gcn_efficiency`` mode."""
    params: dict[str, Any] = {
        "mode": "gcn_efficiency",
        **map_model_to_survey_sim(model_name, optional_injection_parameters),
        "n_transients": int(number_of_injections),
        "min_detections": int(number_of_detections),
        "snr_threshold": float(detection_threshold),
        "run_simulation": True,
    }
    if maximum_phase is not None and float(maximum_phase) > 0:
        params["max_timespan_days"] = float(maximum_phase)
    if observation_plan_request_id is not None:
        params["observation_plan_id"] = int(observation_plan_request_id)
    if instrument_name:
        params["instrument_name"] = str(instrument_name)
    if telescope_name:
        params["telescope_name"] = str(telescope_name)
    if start_date:
        params["start_date"] = str(start_date)
    if end_date:
        params["end_date"] = str(end_date)
    if window_days is not None:
        params["window_days"] = float(window_days)
    if localization_cumprob is not None:
        params["localization_cumprob"] = float(localization_cumprob)
    if skymap_url:
        params["skymap_url"] = str(skymap_url)
    if hw_ra is not None and hw_dec is not None:
        params["hw_ra"] = float(hw_ra)
        params["hw_dec"] = float(hw_dec)
    if survey_efficiency_id is not None and survey_efficiency_type:
        params[_KEY_EFF_ID] = int(survey_efficiency_id)
        params[_KEY_EFF_TYPE] = str(survey_efficiency_type)
    if campaign_step_id is not None and campaign_stage:
        params[_KEY_STEP_ID] = int(campaign_step_id)
        params[_KEY_STEP_STAGE] = str(campaign_stage)
        if campaign_request_id is not None:
            params[_KEY_STEP_REQUEST_ID] = int(campaign_request_id)
    return params


def extract_survey_sim_summary(
    results: dict[str, Any] | None,
    *,
    analysis_id: int | None = None,
    status: str = "completed",
    message: str = "",
) -> dict[str, Any]:
    """Extract normalized kilonova recovery & coverage metrics from a survey-sim webhook."""
    raw = results if isinstance(results, dict) else {}
    inner = raw.get("results")
    if isinstance(inner, dict) and isinstance(inner.get("data"), dict):
        payload = inner["data"]
    elif isinstance(inner, dict):
        payload = inner
    else:
        payload = raw

    coverage = (
        payload.get("coverage") if isinstance(payload.get("coverage"), dict) else {}
    )
    sim = (
        payload.get("simulation") if isinstance(payload.get("simulation"), dict) else {}
    )

    # Fallback to annotations when only annotation scalars are present.
    ann_data: dict[str, Any] = {}
    for ann in raw.get("annotations") or []:
        if isinstance(ann, dict) and isinstance(ann.get("data"), dict):
            ann_data.update(ann["data"])

    def _int_or_none(val):
        return int(val) if val is not None else None

    def _float_or_none(val):
        return float(val) if val is not None else None

    n_simulated = _int_or_none(
        sim.get(
            "n_simulated",
            payload.get("n_simulated", ann_data.get("survey_sim_n_simulated")),
        )
    )
    n_detected = _int_or_none(
        sim.get(
            "n_detected",
            payload.get("n_detected", ann_data.get("survey_sim_n_detected")),
        )
    )
    efficiency = _float_or_none(
        sim.get(
            "efficiency",
            payload.get("efficiency", ann_data.get("survey_sim_efficiency")),
        )
    )
    if efficiency is None and n_simulated and n_detected is not None:
        efficiency = n_detected / n_simulated

    prob_2d = _float_or_none(
        coverage.get("prob_2d", ann_data.get("survey_sim_prob_2d"))
    )
    prob_3d = _float_or_none(
        coverage.get("prob_3d", ann_data.get("survey_sim_prob_3d"))
    )
    area_deg2 = _float_or_none(
        coverage.get("area_deg2", ann_data.get("survey_sim_area_deg2"))
    )
    n_observations = _int_or_none(
        payload.get("n_observations", ann_data.get("survey_sim_n_observations"))
    )
    n_in_covered = (
        int(round(n_simulated * prob_2d))
        if n_simulated is not None and prob_2d is not None
        else None
    )

    summary: dict[str, Any] = {
        "backend": "survey-sim",
        "analysis_id": analysis_id,
        "status": status,
        "message": message,
        "n_simulated": n_simulated,
        "n_in_covered": n_in_covered,
        "n_detected": n_detected,
        "efficiency": efficiency,
        "prob_2d": prob_2d,
        "prob_3d": prob_3d,
        "area_deg2": area_deg2,
        "n_observations": n_observations,
    }
    if sim.get("populations"):
        summary["populations"] = list(sim["populations"])
    if coverage.get("skymap_area_90_deg2") is not None:
        summary["skymap_area_90_deg2"] = float(coverage["skymap_area_90_deg2"])
    return summary


async def dispatch_survey_sim_analysis(
    session,
    *,
    analysis_service,
    event,
    localization,
    author,
    groups,
    analysis_parameters: dict[str, Any],
    background: bool = True,
) -> int:
    """Create a GcnEventAnalysis row and dispatch it to the survey-sim service.

    When ``background=True`` (web handlers running under Tornado), the HTTP
    handoff to the external service runs in Tornado's executor so the request
    returns immediately. When ``background=False`` (background campaign daemon
    running under ``asyncio.Runner``), the handoff is awaited via
    ``asyncio.to_thread``.
    """
    from ..handlers.api.analysis import (
        _localization_payload,
        _record_service_response,
        call_external_analysis_service,
    )
    from ..models import GcnEventAnalysis
    from ..utils.services import get_app_base_url

    invalid_after = utcnow_naive() + datetime.timedelta(
        seconds=analysis_service.timeout
    )
    analysis = GcnEventAnalysis(
        dateobs=event.dateobs,
        author=author,
        groups=list(groups),
        analysis_service=analysis_service,
        show_parameters=True,
        show_plots=True,
        show_corner=False,
        analysis_parameters=analysis_parameters,
        status="queued",
        handled_by_url="api/webhook/gcn_event_analysis",
        invalid_after=invalid_after,
    )
    session.add(analysis)
    await session.commit()

    analysis_id = analysis.id
    analysis_token = analysis.token
    handled_by_url = analysis.handled_by_url
    service_id = analysis_service.id
    service_url = analysis_service.url
    auth_type = analysis_service.authentication_type
    auth_info = analysis_service.authinfo
    dateobs_iso = event.dateobs.isoformat()

    inputs: dict[str, Any] = {
        "analysis_parameters": analysis_parameters,
        "gcn_event": {
            "dateobs": dateobs_iso,
            "gps": float(Time(event.dateobs).gps),
            **_localization_payload(localization),
        },
    }
    callback_url = urljoin(get_app_base_url(), f"{handled_by_url}/{analysis_token}")

    runner = functools.partial(
        call_external_analysis_service,
        service_url,
        callback_url,
        inputs=inputs,
        authentication_type=auth_type,
        authinfo=auth_info,
        callback_method="POST",
        invalid_after=invalid_after,
        analysis_resource_type="gcn_event",
        resource_id=dateobs_iso,
    )

    if background:
        from tornado.ioloop import IOLoop

        done_cb = functools.partial(
            _record_service_response,
            new_session,
            analysis_id=analysis_id,
            analysis_service_id=service_id,
            analysis_resource_type="gcn_event",
        )
        fut = IOLoop.current().run_in_executor(None, runner)
        fut.add_done_callback(done_cb)
    else:
        status_text = "pending"
        message = ""
        try:
            resp = await asyncio.to_thread(runner)
            status_code = getattr(resp, "status_code", None)
            if status_code is not None and status_code >= 400:
                status_text = "failure"
                message = (
                    f"survey-sim service returned HTTP {status_code}: "
                    f"{getattr(resp, 'text', '')[:200]}"
                )
        except Exception as exc:  # noqa: BLE001
            status_text = "failure"
            message = f"Failed to contact survey-sim service: {exc}"

        row = await session.get(GcnEventAnalysis, analysis_id)
        if row is not None and row.status == "queued":
            row.status = status_text
            if message:
                row.status_message = message
            row.last_activity = utcnow_naive()
            await session.commit()

    return analysis_id


async def sync_survey_sim_webhook_results(
    session,
    analysis,
    results: dict[str, Any] | None,
    *,
    succeeded: bool,
) -> list[tuple[str, dict[str, Any]]]:
    """Update any SurveyEfficiency* row or CampaignStep linked to ``analysis``.

    Returns a list of ``(ws_action, payload)`` pairs to push over Flow.
    """
    from ..models import (
        CampaignStep,
        SurveyEfficiencyForObservationPlan,
        SurveyEfficiencyForObservations,
    )

    params = (
        analysis.analysis_parameters
        if isinstance(analysis.analysis_parameters, dict)
        else {}
    )
    eff_id = params.get(_KEY_EFF_ID)
    eff_type = params.get(_KEY_EFF_TYPE)
    step_id = params.get(_KEY_STEP_ID)
    step_stage = params.get(_KEY_STEP_STAGE)
    step_req_id = params.get(_KEY_STEP_REQUEST_ID)

    if not eff_id and not step_id:
        return []

    summary = (
        extract_survey_sim_summary(
            results,
            analysis_id=analysis.id,
            status="completed",
            message=analysis.status_message or "",
        )
        if succeeded
        else {
            "backend": "survey-sim",
            "analysis_id": analysis.id,
            "status": "failure",
            "message": analysis.status_message or "survey-sim analysis failed",
        }
    )

    notifications: list[tuple[str, dict[str, Any]]] = []
    dateobs_iso = (
        analysis.dateobs.isoformat() if getattr(analysis, "dateobs", None) else None
    )

    if eff_id and eff_type:
        model_cls = (
            SurveyEfficiencyForObservationPlan
            if eff_type == "SurveyEfficiencyForObservationPlan"
            else SurveyEfficiencyForObservations
            if eff_type == "SurveyEfficiencyForObservations"
            else None
        )
        if model_cls is not None:
            eff_row = await session.get(model_cls, int(eff_id))
            if eff_row is not None:
                if succeeded:
                    eff_row.lightcurves = json.dumps(summary)
                    eff_row.status = "complete"
                else:
                    msg = analysis.status_message or "survey-sim analysis failed"
                    eff_row.status = f"failed: {msg}"[:255]
                if dateobs_iso:
                    notifications.append(
                        (
                            "skyportal/REFRESH_GCNEVENT_SURVEY_EFFICIENCY",
                            {"gcnEvent_dateobs": dateobs_iso},
                        )
                    )
                    if eff_type == "SurveyEfficiencyForObservationPlan":
                        notifications.append(
                            (
                                "skyportal/REFRESH_GCNEVENT_OBSERVATION_PLAN_REQUESTS",
                                {"gcnEvent_dateobs": dateobs_iso},
                            )
                        )

    if step_id and step_stage:
        step = await session.scalar(
            sa.select(CampaignStep)
            .where(CampaignStep.id == int(step_id))
            .options(selectinload(CampaignStep.campaign))
        )
        if step is not None:
            ctx = dict(step.context or {})
            survey_sim_ctx = dict(ctx.get("survey_sim") or {})
            entry = dict(summary)
            if step_req_id is not None:
                entry["request_id"] = int(step_req_id)
            entry["completed_at"] = utcnow_naive().isoformat()
            survey_sim_ctx[str(step_stage)] = entry
            ctx["survey_sim"] = survey_sim_ctx
            step.context = ctx
            if dateobs_iso:
                notifications.append(
                    (
                        "skyportal/REFRESH_GCNEVENT",
                        {"gcnEvent_dateobs": dateobs_iso},
                    )
                )

    return notifications
