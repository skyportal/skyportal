"""Helpers to dispatch survey-sim efficiency analyses and sync their results.

Bridges SkyPortal's legacy SurveyEfficiencyForObservationPlan /
SurveyEfficiencyForObservations endpoints, manual GCN event analyses, and
automated observing campaigns to a registered ``survey-sim`` AnalysisService
(e.g. ``SURVEY_SIM_OSG`` in ``osg-skyportal-plugin``).

Skymap arrays and normalized observations are inlined directly into the
outbound analysis payload (without bloating ``GcnEventAnalysis.analysis_parameters``
in Postgres), so the OSG plugin never needs a SkyPortal API token to fetch
data back from SkyPortal.
"""

from __future__ import annotations

import asyncio
import datetime
import functools
import json
import math
from typing import Any
from urllib.parse import urljoin

import numpy as np
import sqlalchemy as sa
from astropy.time import Time
from sqlalchemy.orm import joinedload, selectinload

from baselayer.app.env import load_env
from baselayer.app.models import new_session
from baselayer.log import make_log

from ..utils.naive_datetime import utcnow_naive

log = make_log("survey_sim")
_, cfg = load_env()

DEFAULT_INLINE_SKYMAP_NSIDE = 64
DEFAULT_OBSERVATION_DEPTH = 20.5
DEFAULT_OBSERVATION_WINDOW_DAYS = 3.0
DEFAULT_MAX_INLINE_OBSERVATIONS = 50000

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

_BAND_ALIASES = {
    "ztfg": "g",
    "ztfr": "r",
    "ztfi": "i",
    "sdssu": "u",
    "sdssg": "g",
    "sdssr": "r",
    "sdssi": "i",
    "sdssz": "z",
    "lsstu": "u",
    "lsstg": "g",
    "lsstr": "r",
    "lssti": "i",
    "lsstz": "z",
    "lssty": "y",
    "desg": "g",
    "desr": "r",
    "desi": "i",
    "desz": "z",
    "ps1g": "g",
    "ps1r": "r",
    "ps1i": "i",
    "ps1z": "z",
    "ps1y": "y",
    "argus_g": "g",
    "argus_r": "r",
}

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


def is_survey_sim_service(service) -> bool:
    """Return True if an AnalysisService points at survey-sim."""
    if service is None:
        return False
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
        if is_survey_sim_service(svc):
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
        if is_survey_sim_service(svc):
            return svc
    return None


def normalize_band_name(filt: Any) -> str:
    """Map SkyPortal filter names to short survey-sim band labels."""
    if not filt:
        return "r"
    raw = str(filt).strip()
    return _BAND_ALIASES.get(raw.lower(), raw)


def _to_mjd(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        val = float(value)
        return val if math.isfinite(val) else None
    if isinstance(value, datetime.datetime):
        return float(Time(value, format="datetime").mjd)
    text = str(value).strip()
    try:
        val = float(text)
        return val if math.isfinite(val) else None
    except ValueError:
        pass
    try:
        return float(Time(text).mjd)
    except Exception:
        return None


def _estimate_depth(
    row_limmag: Any,
    filt: Any,
    exposure_time: Any,
    sensitivity_data: dict | None,
    default_depth: float,
) -> float:
    if row_limmag is not None:
        try:
            val = float(row_limmag)
            if math.isfinite(val):
                return val
        except (TypeError, ValueError):
            pass
    if isinstance(sensitivity_data, dict) and filt in sensitivity_data:
        sens = sensitivity_data[filt] or {}
        base_lim = sens.get("limiting_magnitude")
        base_exp = sens.get("exposure_time")
        if base_lim is not None:
            try:
                depth = float(base_lim)
                exp = float(exposure_time) if exposure_time else None
                if exp and exp > 0 and base_exp and float(base_exp) > 0:
                    depth -= 2.5 * math.log10(math.sqrt(float(base_exp) / exp))
                if math.isfinite(depth):
                    return depth
            except (TypeError, ValueError):
                pass
    return float(default_depth)


def normalize_inline_observations(
    observations: list[Any],
    *,
    instrument=None,
    default_depth: float = DEFAULT_OBSERVATION_DEPTH,
) -> list[dict[str, Any]]:
    """Convert PlannedObservation / ExecutedObservation models or dicts to survey-sim JSON rows."""
    sensitivity_data = (
        getattr(instrument, "sensitivity_data", None)
        if instrument is not None
        else None
    )
    out: list[dict[str, Any]] = []
    for row in observations or []:
        if isinstance(row, dict):
            field = row.get("field") if isinstance(row.get("field"), dict) else {}
            ra = row.get("ra", field.get("ra"))
            dec = row.get("dec", field.get("dec"))
            mjd = _to_mjd(row.get("mjd", row.get("obstime")))
            filt = row.get("band", row.get("filt"))
            raw_limmag = row.get("five_sigma_depth", row.get("limmag"))
            exposure_time = row.get("exposure_time")
            seeing = row.get("seeing_fwhm", row.get("seeing"))
            airmass = row.get("airmass")
            sky_brightness = row.get("sky_brightness")
        else:
            field = getattr(row, "field", None)
            ra = getattr(row, "ra", None)
            dec = getattr(row, "dec", None)
            if ra is None and field is not None:
                ra = getattr(field, "ra", None)
            if dec is None and field is not None:
                dec = getattr(field, "dec", None)
            mjd = _to_mjd(getattr(row, "obstime", None))
            filt = getattr(row, "filt", None)
            raw_limmag = getattr(row, "limmag", None)
            exposure_time = getattr(row, "exposure_time", None)
            seeing = getattr(row, "seeing", None)
            airmass = getattr(row, "airmass", None)
            sky_brightness = getattr(row, "sky_brightness", None)

        if ra is None or dec is None or mjd is None:
            continue
        try:
            ra_f = float(ra)
            dec_f = float(dec)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(ra_f) and math.isfinite(dec_f)):
            continue

        depth = _estimate_depth(
            raw_limmag, filt, exposure_time, sensitivity_data, default_depth
        )
        out.append(
            {
                "ra": ra_f,
                "dec": dec_f,
                "mjd": mjd,
                "band": normalize_band_name(filt),
                "five_sigma_depth": round(depth, 4),
                "seeing_fwhm": float(seeing) if seeing else 1.5,
                "exposure_time": float(exposure_time) if exposure_time else 30.0,
                "airmass": float(airmass) if airmass else 1.2,
                "sky_brightness": float(sky_brightness) if sky_brightness else 21.0,
                "night": int(mjd),
            }
        )
    return out


def serialize_inline_skymap(
    localization, *, nside: int = DEFAULT_INLINE_SKYMAP_NSIDE
) -> dict[str, Any] | None:
    """Rasterize a SkyPortal Localization into NESTED arrays for inline survey-sim JSON.

    Non-finite distance values are replaced with ``0.0`` so strict JSON
    serialization succeeds and ``survey-sim`` cleanly skips invalid pixels.
    """
    if localization is None:
        return None
    nside = int(nside)
    if nside <= 0 or (nside & (nside - 1)) != 0:
        raise ValueError(f"skymap_nside must be a power of 2, got {nside}")

    from ligo.skymap.bayestar import rasterize

    order = int(round(math.log2(nside)))
    table = rasterize(localization.table, order=order)

    def _clean(col_name: str, decimals: int) -> list[float]:
        arr = np.asarray(table[col_name], dtype=np.float64)
        arr = np.where(np.isfinite(arr), arr, 0.0)
        return np.round(arr, decimals).tolist()

    out: dict[str, Any] = {
        "nside": nside,
        "prob": _clean("PROB", 10),
    }
    if {"DISTMU", "DISTSIGMA", "DISTNORM"}.issubset(set(table.colnames)):
        out["distmu"] = _clean("DISTMU", 4)
        out["distsigma"] = _clean("DISTSIGMA", 4)
        out["distnorm"] = _clean("DISTNORM", 8)
    return out


async def fetch_inline_observations_for_plan(
    session,
    observation_plan_request_id: int,
    *,
    default_depth: float = DEFAULT_OBSERVATION_DEPTH,
) -> tuple[list[dict[str, Any]], str | None]:
    """Load and normalize planned observations for an ObservationPlanRequest."""
    from ..models import (
        Allocation,
        EventObservationPlan,
        ObservationPlanRequest,
        PlannedObservation,
    )

    req = await session.scalar(
        sa.select(ObservationPlanRequest)
        .where(ObservationPlanRequest.id == int(observation_plan_request_id))
        .options(
            selectinload(ObservationPlanRequest.observation_plans)
            .selectinload(EventObservationPlan.planned_observations)
            .joinedload(PlannedObservation.field),
            selectinload(ObservationPlanRequest.allocation).selectinload(
                Allocation.instrument
            ),
        )
    )
    if req is None:
        return [], None
    instrument = req.allocation.instrument if req.allocation is not None else None
    planned = [
        obs
        for plan in (req.observation_plans or [])
        for obs in (plan.planned_observations or [])
    ]
    return (
        normalize_inline_observations(
            planned, instrument=instrument, default_depth=default_depth
        ),
        instrument.name if instrument is not None else None,
    )


async def fetch_inline_executed_observations(
    session,
    *,
    instrument_id: int | None = None,
    instrument_name: str | None = None,
    start_date: datetime.datetime | None = None,
    end_date: datetime.datetime | None = None,
    localization=None,
    localization_cumprob: float = 0.95,
    default_depth: float = DEFAULT_OBSERVATION_DEPTH,
    max_observations: int = DEFAULT_MAX_INLINE_OBSERVATIONS,
) -> tuple[list[dict[str, Any]], str | None]:
    """Query ExecutedObservation rows from Postgres and normalize for inline survey-sim."""
    from ..models import (
        ExecutedObservation,
        Instrument,
        InstrumentField,
        InstrumentFieldTile,
        LocalizationTile,
    )

    instrument = None
    if instrument_id is not None:
        instrument = await session.scalar(
            sa.select(Instrument).where(Instrument.id == int(instrument_id))
        )
    elif instrument_name:
        instrument = await session.scalar(
            sa.select(Instrument).where(
                sa.func.lower(Instrument.name) == str(instrument_name).strip().lower()
            )
        )
    if instrument is None:
        return [], instrument_name

    stmt = (
        sa.select(ExecutedObservation)
        .where(ExecutedObservation.instrument_id == instrument.id)
        .options(joinedload(ExecutedObservation.field))
        .order_by(ExecutedObservation.obstime.asc())
    )
    if start_date is not None:
        stmt = stmt.where(ExecutedObservation.obstime >= start_date)
    if end_date is not None:
        stmt = stmt.where(ExecutedObservation.obstime <= end_date)

    # Filter to fields overlapping the requested localization credible region
    # when localization tiles are populated.
    if localization is not None and localization_cumprob is not None:
        tile_ids_subq = (
            sa.select(
                LocalizationTile.id,
                sa.func.sum(LocalizationTile.probdensity * LocalizationTile.area)
                .over(order_by=LocalizationTile.probdensity.desc())
                .label("cumprob"),
            )
            .where(LocalizationTile.localization_id == localization.id)
            .subquery()
        )
        matching_fields = (
            sa.select(InstrumentFieldTile.instrument_field_id)
            .join(
                tile_ids_subq,
                InstrumentFieldTile.localizationtile_id == tile_ids_subq.c.id,
            )
            .where(tile_ids_subq.c.cumprob <= float(localization_cumprob))
            .distinct()
        )
        has_tiles = await session.scalar(
            sa.select(LocalizationTile.id)
            .where(LocalizationTile.localization_id == localization.id)
            .limit(1)
        )
        if has_tiles is not None:
            stmt = stmt.join(
                InstrumentField,
                ExecutedObservation.instrument_field_id == InstrumentField.id,
            ).where(InstrumentField.id.in_(matching_fields))

    rows = (await session.scalars(stmt.limit(int(max_observations)))).unique().all()
    return (
        normalize_inline_observations(
            rows, instrument=instrument, default_depth=default_depth
        ),
        instrument.name,
    )


async def populate_inline_survey_sim_inputs(
    session,
    inputs: dict[str, Any],
    *,
    event,
    localization,
    analysis_parameters: dict[str, Any],
) -> None:
    """Inline skymap + observations into outbound ``inputs`` for manual GCN survey-sim runs.

    Mutates ``inputs`` in place (leaving the persisted DB ``analysis_parameters``
    untouched) so ``osg-skyportal-plugin`` never needs a SkyPortal API token.
    """
    outbound = dict(analysis_parameters or {})
    mode = str(outbound.get("mode") or "auto").strip().lower()
    if mode == "population_sim" or outbound.get("survey"):
        return

    nside = int(outbound.get("skymap_nside") or DEFAULT_INLINE_SKYMAP_NSIDE)
    default_depth = float(outbound.get("default_depth") or DEFAULT_OBSERVATION_DEPTH)

    if not outbound.get("skymap") and localization is not None:
        try:
            skymap = serialize_inline_skymap(localization, nside=nside)
            if skymap is not None:
                outbound["skymap"] = skymap
        except Exception as exc:  # noqa: BLE001
            log(f"Could not inline skymap for survey-sim: {exc}")

    if not outbound.get("observations"):
        obs: list[dict[str, Any]] = []
        inst_name: str | None = None
        if outbound.get("observation_plan_id"):
            obs, inst_name = await fetch_inline_observations_for_plan(
                session,
                int(outbound["observation_plan_id"]),
                default_depth=default_depth,
            )
        elif outbound.get("instrument_name") or outbound.get("instrument"):
            inst_query = outbound.get("instrument_name") or outbound.get("instrument")
            start_offset = float(outbound.get("start_offset_days") or 0.0)
            window_days = float(
                outbound.get("window_days") or DEFAULT_OBSERVATION_WINDOW_DAYS
            )
            start_dt = event.dateobs + datetime.timedelta(days=start_offset)
            end_dt = start_dt + datetime.timedelta(days=window_days)
            if outbound.get("start_date"):
                start_dt = datetime.datetime.fromisoformat(
                    str(outbound["start_date"]).replace("Z", "+00:00")
                ).replace(tzinfo=None)
            if outbound.get("end_date"):
                end_dt = datetime.datetime.fromisoformat(
                    str(outbound["end_date"]).replace("Z", "+00:00")
                ).replace(tzinfo=None)
            obs, inst_name = await fetch_inline_executed_observations(
                session,
                instrument_name=str(inst_query),
                start_date=start_dt,
                end_date=end_dt,
                localization=localization,
                localization_cumprob=float(
                    outbound.get("localization_cumprob") or 0.95
                ),
                default_depth=default_depth,
            )
        if obs:
            outbound["observations"] = obs
            if inst_name and not outbound.get("instrument_name"):
                outbound["instrument_name"] = inst_name

    if outbound.get("skymap") and outbound.get("observations"):
        outbound["stage_from_skyportal"] = False
        gcn_payload = inputs.get("gcn_event")
        if isinstance(gcn_payload, dict):
            gcn_payload.pop("skymap_url", None)
        outbound.pop("skymap_url", None)

    inputs["analysis_parameters"] = outbound


def populate_inline_survey_sim_inputs_sync(
    session,
    inputs: dict[str, Any],
    *,
    event,
    localization,
    analysis_parameters: dict[str, Any],
) -> None:
    """Sync counterpart of ``populate_inline_survey_sim_inputs`` for sync callers."""
    from ..models import (
        Allocation,
        EventObservationPlan,
        ExecutedObservation,
        Instrument,
        ObservationPlanRequest,
        PlannedObservation,
    )

    outbound = dict(analysis_parameters or {})
    mode = str(outbound.get("mode") or "auto").strip().lower()
    if mode == "population_sim" or outbound.get("survey"):
        return

    nside = int(outbound.get("skymap_nside") or DEFAULT_INLINE_SKYMAP_NSIDE)
    default_depth = float(outbound.get("default_depth") or DEFAULT_OBSERVATION_DEPTH)

    if not outbound.get("skymap") and localization is not None:
        try:
            skymap = serialize_inline_skymap(localization, nside=nside)
            if skymap is not None:
                outbound["skymap"] = skymap
        except Exception as exc:  # noqa: BLE001
            log(f"Could not inline skymap for survey-sim: {exc}")

    if not outbound.get("observations"):
        obs: list[dict[str, Any]] = []
        inst_name: str | None = None
        if outbound.get("observation_plan_id"):
            req = session.scalars(
                sa.select(ObservationPlanRequest)
                .where(
                    ObservationPlanRequest.id == int(outbound["observation_plan_id"])
                )
                .options(
                    selectinload(ObservationPlanRequest.observation_plans)
                    .selectinload(EventObservationPlan.planned_observations)
                    .joinedload(PlannedObservation.field),
                    selectinload(ObservationPlanRequest.allocation).selectinload(
                        Allocation.instrument
                    ),
                )
            ).first()
            if req is not None:
                instrument = (
                    req.allocation.instrument if req.allocation is not None else None
                )
                planned = [
                    row
                    for plan in (req.observation_plans or [])
                    for row in (plan.planned_observations or [])
                ]
                obs = normalize_inline_observations(
                    planned, instrument=instrument, default_depth=default_depth
                )
                inst_name = instrument.name if instrument is not None else None
        elif outbound.get("instrument_name") or outbound.get("instrument"):
            inst_query = outbound.get("instrument_name") or outbound.get("instrument")
            instrument = session.scalars(
                sa.select(Instrument).where(
                    sa.func.lower(Instrument.name) == str(inst_query).strip().lower()
                )
            ).first()
            if instrument is not None:
                start_offset = float(outbound.get("start_offset_days") or 0.0)
                window_days = float(
                    outbound.get("window_days") or DEFAULT_OBSERVATION_WINDOW_DAYS
                )
                start_dt = event.dateobs + datetime.timedelta(days=start_offset)
                end_dt = start_dt + datetime.timedelta(days=window_days)
                rows = (
                    session.scalars(
                        sa.select(ExecutedObservation)
                        .where(
                            ExecutedObservation.instrument_id == instrument.id,
                            ExecutedObservation.obstime >= start_dt,
                            ExecutedObservation.obstime <= end_dt,
                        )
                        .options(joinedload(ExecutedObservation.field))
                        .order_by(ExecutedObservation.obstime.asc())
                        .limit(DEFAULT_MAX_INLINE_OBSERVATIONS)
                    )
                    .unique()
                    .all()
                )
                obs = normalize_inline_observations(
                    rows, instrument=instrument, default_depth=default_depth
                )
                inst_name = instrument.name
        if obs:
            outbound["observations"] = obs
            if inst_name and not outbound.get("instrument_name"):
                outbound["instrument_name"] = inst_name

    if outbound.get("skymap") and outbound.get("observations"):
        outbound["stage_from_skyportal"] = False
        gcn_payload = inputs.get("gcn_event")
        if isinstance(gcn_payload, dict):
            gcn_payload.pop("skymap_url", None)
        outbound.pop("skymap_url", None)

    inputs["analysis_parameters"] = outbound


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
    inline_skymap: dict[str, Any] | None = None,
    inline_observations: list[dict[str, Any]] | None = None,
    background: bool = True,
) -> int:
    """Create a GcnEventAnalysis row and dispatch it to the survey-sim service.

    ``inline_skymap`` and ``inline_observations`` are sent only in the outbound
    HTTP payload (not persisted in ``GcnEventAnalysis.analysis_parameters``),
    so the external service has everything it needs without calling back into
    SkyPortal or holding a SkyPortal API token.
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

    outbound_params = dict(analysis_parameters)
    if inline_skymap is not None:
        outbound_params["skymap"] = inline_skymap
    if inline_observations is not None:
        outbound_params["observations"] = inline_observations
    if inline_skymap is not None and inline_observations is not None:
        outbound_params["stage_from_skyportal"] = False

    loc_payload = _localization_payload(localization)
    if inline_skymap is not None:
        loc_payload.pop("skymap_url", None)

    inputs: dict[str, Any] = {
        "analysis_parameters": outbound_params,
        "gcn_event": {
            "dateobs": dateobs_iso,
            "gps": float(Time(event.dateobs).gps),
            **loc_payload,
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
