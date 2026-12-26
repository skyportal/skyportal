import re
from datetime import datetime
from math import inf, isfinite
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

GW_PHASES = {"prompt": (0, 60), "search": (60, 1440), "characterization": (1440, 20160)}
NEUTRINO_PHASES = {
    "prompt": (0, 1440),
    "search": (0, 14400),
    "characterization": (0, 43200),
}
PHASES_BY_TRIGGER = {
    "gw": GW_PHASES,
    "neutrino": NEUTRINO_PHASES,
}
DOI_PATTERN = re.compile(r"^10\.\d{4,9}/\S+$")
MAX_QUICKLOOK_BYTES = 10 * 1024 * 1024


def normalize_doi(value):
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    for prefix in (
        "https://doi.org/",
        "http://doi.org/",
        "https://dx.doi.org/",
        "http://dx.doi.org/",
        "doi:",
    ):
        if cleaned.lower().startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
            break
    if not DOI_PATTERN.match(cleaned):
        raise ValueError("Invalid DOI format (expected 10.xxxx/...)")
    return cleaned


class CampaignInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChirpMassRange(CampaignInput):
    min: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    max: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    min_probability: float = Field(default=0.9, gt=0, le=1)

    @model_validator(mode="after")
    def validate_bounds(self):
        if self.min is not None and self.max is not None and self.min >= self.max:
            raise ValueError("chirp_mass_solar.min must be less than max")
        return self


class GwTriggerCriteria(CampaignInput):
    min_area_deg2: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    max_area_deg2: float = Field(default=300, gt=0, allow_inf_nan=False)
    max_distance_mpc: float | None = Field(default=300, gt=0, allow_inf_nan=False)
    min_has_ns: float | None = Field(default=0.5, ge=0, le=1)
    max_has_ns: float | None = Field(default=None, ge=0, le=1)
    max_far_hz: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    min_bns_nsbh_prob: float | None = Field(default=None, ge=0, le=1)
    min_has_remnant: float | None = Field(default=None, ge=0, le=1)
    min_galactic_latitude_deg: float | None = Field(default=None, ge=0, le=90)
    chirp_mass_solar: ChirpMassRange | None = None
    require_grb: bool = False
    require_broker_match: bool = Field(
        default=False,
        validation_alias=AliasChoices("require_broker_match", "require_boom_match"),
    )

    @model_validator(mode="after")
    def validate_ranges(self):
        if self.min_area_deg2 is not None and self.min_area_deg2 >= self.max_area_deg2:
            raise ValueError("min_area_deg2 must be less than max_area_deg2")
        if (
            self.min_has_ns is not None
            and self.max_has_ns is not None
            and self.min_has_ns > self.max_has_ns
        ):
            raise ValueError("min_has_ns cannot exceed max_has_ns")
        return self


QualityStatus = Literal["pass", "warn", "fail"]
NotificationOutcome = Literal["pass", "fail", "both"]


class CampaignPlanSubscriptionInput(CampaignInput):
    notify_on: NotificationOutcome = "pass"


class NeutrinoTriggerCriteria(CampaignInput):
    min_p_astro: float = Field(default=0.4, ge=0, le=1)
    p_astro_metric: Literal["p_astro", "signalness"] = "p_astro"
    min_energy_tev: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    min_observable_probability: float = Field(default=0.9, gt=0, le=1)
    min_galactic_latitude_deg: float = Field(default=10.0, ge=0, le=90)
    max_airmass: float = Field(default=2.0, ge=1.0, le=5.0)
    min_observable_duration_minutes: float | None = Field(
        default=20.0, gt=0, allow_inf_nan=False
    )
    alert_streams: list[str] = Field(default_factory=list)
    exclude_data_quality_issues: bool = True
    require_not_retracted: bool = True


class CampaignStepInput(CampaignInput):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,23}$")
    phase: str = Field(min_length=1, max_length=40)
    allocation_id: int = Field(gt=0)
    request_kind: Literal["observation_plan", "followup"] = "observation_plan"
    start_minute: int
    end_minute: int
    payload: dict
    auto_send: bool = False
    require_approval: bool = False
    approval_timeout_minutes: int | None = Field(default=None, gt=0)
    counterpart: Literal["candidate", "confirmed"] | None = None
    check_observability: bool = Field(
        default=False,
        validation_alias=AliasChoices("check_observability", "across_visibility"),
    )
    min_observed_fraction: float | None = Field(default=None, gt=0, le=1)
    require_quality_check: bool = False
    accepted_quality: list[Literal["pass", "warn"]] = Field(
        default_factory=lambda: ["pass"]
    )
    start_after: str | None = None
    cancel_if_observed: str | None = None
    fallback_for: str | None = None

    @model_validator(mode="after")
    def validate_step(self):
        if "default" in self.payload:
            raise ValueError("The default template marker is reserved")
        if not 0 <= self.start_minute < self.end_minute:
            raise ValueError("Step windows require a nonnegative start before the end")
        if self.approval_timeout_minutes is not None and not self.require_approval:
            raise ValueError("approval_timeout_minutes requires require_approval")
        if self.require_quality_check and not self.accepted_quality:
            raise ValueError(
                "require_quality_check requires at least one accepted_quality status"
            )
        if self.request_kind == "followup":
            if not self.counterpart:
                raise ValueError("Follow-up steps require a counterpart target")
            if self.min_observed_fraction is not None:
                raise ValueError(
                    "min_observed_fraction applies only to observation_plan steps"
                )
        else:
            if self.counterpart and (
                self.payload.get("scheduler", "gwemopt") != "gwemopt"
                or self.payload.get("schedule_strategy") != "tiling"
            ):
                raise ValueError("Counterpart steps require gwemopt tiling")
        if self.check_observability and not self.counterpart:
            raise ValueError("Observability checks require a counterpart target")
        if self.start_after and self.fallback_for:
            raise ValueError("Use either start_after or fallback_for")
        return self


class CampaignPlanInput(CampaignInput):
    group_id: int = Field(gt=0)
    plan_key: str = Field(default="default", pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    enabled: bool = True
    trigger_type: Literal["gw", "neutrino"] = "gw"
    mode: Literal["production", "rehearsal"] = "production"
    dry_run: bool | None = None
    auto_publish: bool = False
    criteria: GwTriggerCriteria | NeutrinoTriggerCriteria = Field(
        default_factory=GwTriggerCriteria
    )
    broker_filter_ids: list[Annotated[int, Field(gt=0)]] = Field(
        default_factory=list,
        max_length=30,
        validation_alias=AliasChoices("broker_filter_ids", "boom_filter_ids"),
    )
    steps: list[CampaignStepInput] = Field(default_factory=list, max_length=30)

    @model_validator(mode="before")
    @classmethod
    def coerce_criteria_for_trigger_type(cls, data):
        if not isinstance(data, dict):
            return data
        trigger_type = data.get("trigger_type", "gw")
        raw_criteria = data.get("criteria")
        if trigger_type == "neutrino":
            if raw_criteria is None:
                return {**data, "criteria": NeutrinoTriggerCriteria()}
            if isinstance(raw_criteria, dict):
                return {
                    **data,
                    "criteria": NeutrinoTriggerCriteria.model_validate(raw_criteria),
                }
        elif trigger_type == "gw" and isinstance(raw_criteria, dict):
            return {
                **data,
                "criteria": GwTriggerCriteria.model_validate(raw_criteria),
            }
        return data

    @model_validator(mode="after")
    def validate_steps(self):
        if self.trigger_type == "gw" and not isinstance(
            self.criteria, GwTriggerCriteria
        ):
            raise ValueError("GW plans require GwTriggerCriteria")
        if self.trigger_type == "neutrino" and not isinstance(
            self.criteria, NeutrinoTriggerCriteria
        ):
            raise ValueError("Neutrino plans require NeutrinoTriggerCriteria")
        if self.mode == "production":
            if self.dry_run is True:
                raise ValueError("Production plans cannot enable dry_run")
            self.dry_run = False
        else:
            if self.dry_run is None:
                self.dry_run = True
            if self.auto_publish:
                raise ValueError("Rehearsal plans cannot enable auto_publish")
        if self.enabled and not self.steps:
            raise ValueError("An enabled plan requires at least one step")
        if (
            getattr(self.criteria, "require_broker_match", False)
            or any(step.counterpart for step in self.steps)
        ) and not self.broker_filter_ids:
            raise ValueError(
                "Broker activation and counterpart steps require broker_filter_ids"
            )
        phases = PHASES_BY_TRIGGER[self.trigger_type]
        seen = set()
        for step in self.steps:
            window = phases.get(step.phase)
            if window is None:
                raise ValueError(
                    f"Unknown {self.trigger_type} observing phase {step.phase}"
                )
            start, end = window
            if not start <= step.start_minute < step.end_minute <= end:
                raise ValueError(
                    f"{step.phase} windows must be within minutes {start}–{end}"
                )
            if step.key in seen:
                raise ValueError(f"Duplicate step key {step.key}")
            for dependency in (
                step.start_after,
                step.cancel_if_observed,
                step.fallback_for,
            ):
                if dependency is not None and dependency not in seen:
                    raise ValueError(
                        f"{step.key} must refer to an earlier step: {dependency}"
                    )
            seen.add(step.key)
        return self


class CampaignPlanFromDefaultInput(CampaignInput):
    default_observation_plan_id: int = Field(gt=0)
    plan_key: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    trigger_type: Literal["gw", "neutrino"] | None = None
    mode: Literal["production", "rehearsal"] = "rehearsal"
    dry_run: bool | None = None
    enabled: bool = True
    phase: str = Field(default="search", min_length=1, max_length=40)
    start_minute: int | None = None
    end_minute: int | None = None
    step_key: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,23}$")
    auto_send: bool | None = None
    criteria: dict | None = None


def slugify_campaign_key(
    name: str | None, *, max_length: int = 64, fallback: str = "default"
) -> str:
    raw = re.sub(r"[^a-z0-9_-]+", "-", str(name or "").strip().lower()).strip("-_")
    raw = re.sub(r"-{2,}", "-", raw)
    if not raw or not raw[0].isalnum():
        return fallback[:max_length]
    return raw[:max_length]


def _extract_criteria_from_default_filters(
    filters: dict | None, trigger_type: str
) -> dict:
    if not isinstance(filters, dict):
        return {}
    criteria: dict = {}
    if trigger_type == "neutrino":
        streams = [
            nt
            for nt in (filters.get("notice_types") or [])
            if isinstance(nt, str) and "ICECUBE" in nt.upper()
        ]
        if streams:
            criteria["alert_streams"] = streams
        return criteria

    for raw_filt in list(filters.get("gcn_properties") or []) + list(
        filters.get("localization_properties") or []
    ):
        if not isinstance(raw_filt, str):
            continue
        parts = [p.strip() for p in raw_filt.split(":")]
        if len(parts) != 3:
            continue
        prop, raw_val, op = parts
        try:
            val = float(raw_val)
        except ValueError:
            continue
        if not isfinite(val):
            continue
        low = prop.lower()
        op_low = op.lower()
        if low == "hasns" and 0 <= val <= 1:
            if op_low in {"ge", "gt"}:
                criteria["min_has_ns"] = val
            elif op_low in {"le", "lt"}:
                criteria["max_has_ns"] = val
                criteria.setdefault("min_has_ns", None)
        elif low == "hasremnant" and 0 <= val <= 1 and op_low in {"ge", "gt"}:
            criteria["min_has_remnant"] = val
        elif low == "far" and val > 0 and op_low in {"le", "lt"}:
            criteria["max_far_hz"] = val
        elif low in {"area_90", "area_50"} and val > 0:
            if op_low in {"le", "lt"}:
                criteria["max_area_deg2"] = val
                if low == "area_50":
                    criteria["area_metric"] = "full_50"
            elif op_low in {"ge", "gt"}:
                criteria["min_area_deg2"] = val
        elif low == "distmean" and val > 0 and op_low in {"le", "lt"}:
            criteria["max_distance_mpc"] = val
    return criteria


def default_observation_plan_to_campaign_plan_payload(
    default_plan,
    *,
    group_id: int,
    plan_key: str | None = None,
    trigger_type: str | None = None,
    mode: str = "rehearsal",
    dry_run: bool | None = None,
    enabled: bool = True,
    phase: str = "search",
    start_minute: int | None = None,
    end_minute: int | None = None,
    step_key: str | None = None,
    auto_send: bool | None = None,
    criteria_overrides: dict | None = None,
) -> dict:
    """Build a standalone CampaignPlanInput dict from a snapshot of a DefaultObservationPlanRequest."""
    filters = default_plan.filters if isinstance(default_plan.filters, dict) else {}
    if trigger_type is None:
        tags = {str(t).lower() for t in (filters.get("gcn_tags") or [])}
        notice_types = {str(nt).upper() for nt in (filters.get("notice_types") or [])}
        if "icecube" in tags or any("ICECUBE" in nt for nt in notice_types):
            trigger_type = "neutrino"
        else:
            trigger_type = "gw"

    phases = PHASES_BY_TRIGGER.get(trigger_type, GW_PHASES)
    default_start, default_end = phases.get(phase, (60, 1440))
    resolved_start = default_start if start_minute is None else int(start_minute)
    resolved_end = default_end if end_minute is None else int(end_minute)

    resolved_plan_key = plan_key or slugify_campaign_key(
        default_plan.default_plan_name, max_length=64, fallback="default"
    )
    resolved_step_key = step_key or slugify_campaign_key(
        default_plan.default_plan_name, max_length=24, fallback=phase[:24]
    )

    cleaned_payload = {
        k: v
        for k, v in (default_plan.payload or {}).items()
        if k not in {"queue_name", "start_date", "end_date", "default"}
    }

    criteria = _extract_criteria_from_default_filters(filters, trigger_type)
    if isinstance(criteria_overrides, dict):
        criteria.update(criteria_overrides)

    resolved_dry_run = (
        False if mode == "production" else (True if dry_run is None else bool(dry_run))
    )
    resolved_auto_send = (
        bool(default_plan.auto_send) if auto_send is None else bool(auto_send)
    )

    return {
        "group_id": int(group_id),
        "plan_key": resolved_plan_key,
        "enabled": bool(enabled),
        "trigger_type": trigger_type,
        "mode": mode,
        "dry_run": resolved_dry_run,
        "criteria": criteria,
        "steps": [
            {
                "key": resolved_step_key,
                "phase": phase,
                "allocation_id": int(default_plan.allocation_id),
                "request_kind": "observation_plan",
                "start_minute": resolved_start,
                "end_minute": resolved_end,
                "payload": cleaned_payload,
                "auto_send": resolved_auto_send,
            }
        ],
    }


class CampaignDecision(CampaignInput):
    action: Literal[
        "approve",
        "stop",
        "confirm_execution",
        "simulate_execution",
        "approve_step",
        "reject_step",
        "send_step",
        "adopt_request",
        "detach_request",
        "record_quality",
        "publish",
        "unpublish",
    ]
    step: str | None = None
    request_id: int | None = Field(default=None, gt=0)
    followup_request_id: int | None = Field(default=None, gt=0)
    observation_ids: list[Annotated[int, Field(gt=0)]] = Field(
        default_factory=list, max_length=100
    )
    outcome: Literal["observed", "failed"] = "observed"
    quality_status: QualityStatus | None = None
    quality_flags: dict | None = None


class CampaignDataProductInput(CampaignInput):
    title: str = Field(min_length=1, max_length=200)
    product_type: Literal["archive_link", "quicklook_hosted"] = "archive_link"
    step_key: str | None = None
    instrument_id: int | None = Field(default=None, gt=0)
    url: str | None = None
    doi: str | None = None
    archive_name: str | None = Field(default=None, max_length=120)
    facility_credit: str | None = Field(default=None, max_length=300)
    released_at: datetime | None = None
    attachment_name: str | None = Field(default=None, max_length=200)
    attachment_base64: str | None = None
    meta: dict | None = None

    @model_validator(mode="after")
    def validate_product(self):
        self.doi = normalize_doi(self.doi)
        if self.url is not None:
            self.url = self.url.strip() or None
        if self.url is not None:
            parsed = urlparse(self.url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("url must use http or https with a valid host")
        if self.product_type == "archive_link":
            if not self.url and not self.doi:
                raise ValueError("archive_link products require a url or doi")
        else:
            if bool(self.attachment_name) != bool(self.attachment_base64):
                raise ValueError(
                    "quicklook_hosted attachments require both attachment_name and attachment_base64"
                )
            if not self.attachment_base64 and not self.url:
                raise ValueError(
                    "quicklook_hosted products require an attachment or url"
                )
        return self


def finite_number(value):
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
    ):
        return value
    return None


def evaluate_gw_trigger(
    criteria,
    area,
    distance,
    has_ns,
    has_grb,
    *,
    far_hz=None,
    bns_nsbh_prob=None,
    has_remnant=None,
    galactic_latitude_deg=None,
    chirp_mass_prob=None,
):
    """Evaluate GW trigger criteria, returning (passed, failed_reasons)."""
    (
        area,
        distance,
        has_ns,
        far_hz,
        bns_nsbh_prob,
        has_remnant,
        galactic_latitude_deg,
    ) = map(
        finite_number,
        (
            area,
            distance,
            has_ns,
            far_hz,
            bns_nsbh_prob,
            has_remnant,
            galactic_latitude_deg,
        ),
    )
    chirp_mass_prob = finite_number(chirp_mass_prob)
    failed = []
    min_area = getattr(criteria, "min_area_deg2", None)
    if area is None or not (0 < area <= criteria.max_area_deg2):
        failed.append(f"max_area_deg2: area={area} > {criteria.max_area_deg2}")
    elif min_area is not None and not (area > min_area):
        failed.append(f"min_area_deg2: area={area} <= {min_area}")

    if criteria.min_has_ns is not None and (
        has_ns is None or not (criteria.min_has_ns <= has_ns <= 1)
    ):
        failed.append(f"min_has_ns: HasNS={has_ns} < {criteria.min_has_ns}")
    max_has_ns = getattr(criteria, "max_has_ns", None)
    if max_has_ns is not None and (has_ns is None or not (0 <= has_ns <= max_has_ns)):
        failed.append(f"max_has_ns: HasNS={has_ns} > {max_has_ns}")

    if criteria.max_distance_mpc is not None and (
        distance is None or not (0 < distance <= criteria.max_distance_mpc)
    ):
        failed.append(
            f"max_distance_mpc: distance={distance} > {criteria.max_distance_mpc}"
        )

    max_far = getattr(criteria, "max_far_hz", None)
    if max_far is not None and (far_hz is None or far_hz > max_far):
        failed.append(f"max_far_hz: FAR={far_hz} > {max_far}")

    min_bns_nsbh = getattr(criteria, "min_bns_nsbh_prob", None)
    if min_bns_nsbh is not None and (
        bns_nsbh_prob is None or bns_nsbh_prob < min_bns_nsbh
    ):
        failed.append(
            f"min_bns_nsbh_prob: P(BNS+NSBH)={bns_nsbh_prob} < {min_bns_nsbh}"
        )

    min_remnant = getattr(criteria, "min_has_remnant", None)
    if min_remnant is not None and (has_remnant is None or has_remnant < min_remnant):
        failed.append(f"min_has_remnant: HasRemnant={has_remnant} < {min_remnant}")

    min_b = getattr(criteria, "min_galactic_latitude_deg", None)
    if min_b is not None and (
        galactic_latitude_deg is None or abs(galactic_latitude_deg) <= min_b
    ):
        failed.append(
            f"min_galactic_latitude_deg: |b|={abs(galactic_latitude_deg) if galactic_latitude_deg is not None else None} <= {min_b}"
        )

    chirp_cfg = getattr(criteria, "chirp_mass_solar", None)
    if chirp_cfg is not None and (
        chirp_mass_prob is None or chirp_mass_prob < chirp_cfg.min_probability
    ):
        failed.append(
            f"chirp_mass_solar: P(in_mass_bin)={chirp_mass_prob} < {chirp_cfg.min_probability}"
        )

    if criteria.require_grb and not has_grb:
        failed.append("require_grb: no confirmed coincident GRB")
    return (not failed), failed


def chirp_mass_probability(bin_edges, probabilities, mass_range):
    """Probability that the chirp mass is within the range, from LVK's binned estimate."""
    low = mass_range.min or 0
    high = mass_range.max or inf
    return sum(
        probability * max(0, min(high, right) - max(low, left)) / (right - left)
        for left, right, probability in zip(bin_edges, bin_edges[1:], probabilities)
    )


def matches_trigger(criteria, area, distance, has_ns, has_grb):
    passed, _ = evaluate_gw_trigger(criteria, area, distance, has_ns, has_grb)
    return passed


def evaluate_neutrino_trigger(
    criteria: NeutrinoTriggerCriteria,
    alert: dict,
    *,
    site: dict | None = None,
    m4opt_mission: str | None = None,
    twilight: str = "nautical",
):
    """Evaluate a high-energy neutrino alert snapshot against criteria, returning (passed, failed_reasons).

    ``criteria.p_astro_metric`` picks between ``p_astro`` and ``signalness`` when an
    alert carries both. GCN Classic notices only carry ``signalness``, the former name
    of ``p_astro``, so an alert with a single value is judged on that one.

    Stage 1 observability: if ``site`` is provided and ``alert`` carries ``ra_deg``,
    ``dec_deg``, and ``event_time_utc`` without pre-computed ``min_airmass`` /
    ``observable_duration_minutes`` / ``galactic_latitude_deg``, queries the optional
    remote M4OPT Stage 1 visibility hook and falls back to ``astroplan`` twilight+airmass.
    """
    effective = dict(alert)
    if (
        site is not None
        and "ra_deg" in alert
        and "dec_deg" in alert
        and "event_time_utc" in alert
        and (
            "min_airmass" not in alert
            or "observable_duration_minutes" not in alert
            or "galactic_latitude_deg" not in alert
        )
    ):
        from .target_visibility import (
            assess_ground_observability,
            try_m4opt_visibility,
        )

        vis = (
            try_m4opt_visibility(
                m4opt_mission,
                alert["ra_deg"],
                alert["dec_deg"],
                alert["event_time_utc"],
                max_airmass=criteria.max_airmass,
            )
            if m4opt_mission
            else None
        )
        if vis is None:
            vis = assess_ground_observability(
                site,
                alert["ra_deg"],
                alert["dec_deg"],
                alert["event_time_utc"],
                max_airmass=criteria.max_airmass,
                twilight=twilight,
            )
        effective.setdefault("min_airmass", vis.get("min_airmass"))
        effective.setdefault(
            "observable_duration_minutes", vis.get("observable_duration_minutes")
        )
        effective.setdefault("galactic_latitude_deg", vis.get("galactic_latitude_deg"))
        if effective.get("observable_probability") is None:
            vis_dur = finite_number(vis.get("observable_duration_minutes"))
            vis_am = finite_number(vis.get("min_airmass"))
            effective["observable_probability"] = (
                1.0
                if (
                    vis_dur is not None
                    and vis_dur > 0.0
                    and vis_am is not None
                    and vis_am < criteria.max_airmass
                )
                else 0.0
            )
    alert = effective

    failed = []
    if criteria.require_not_retracted and bool(alert.get("retracted", False)):
        failed.append("not_retracted: alert was retracted")
    if criteria.exclude_data_quality_issues and bool(
        alert.get("has_data_quality_issues", False)
    ):
        failed.append("data_quality: alert flagged with data-quality issues")
    if criteria.alert_streams and "alert_stream" in alert:
        stream = str(alert["alert_stream"])
        allowed_lower = {s.lower() for s in criteria.alert_streams}
        if stream.lower() not in allowed_lower:
            failed.append(f"alert_stream: {stream} not in {criteria.alert_streams}")

    metric = criteria.p_astro_metric
    other_metric = "signalness" if metric == "p_astro" else "p_astro"
    val = finite_number(alert.get(metric))
    other_val = finite_number(alert.get(other_metric))
    if val is None and other_val is not None:
        metric, val, other_val = other_metric, other_val, None
    note = (
        f" ({other_metric}={other_val:g} ignored per p_astro_metric='{metric}')"
        if other_val is not None
        else ""
    )
    if val is None or val < criteria.min_p_astro:
        failed.append(
            f"min_p_astro[{metric}]: {metric}={val} < {criteria.min_p_astro:g}{note}"
        )

    if criteria.min_energy_tev is not None:
        energy = finite_number(alert.get("energy_tev"))
        if energy is None or energy < criteria.min_energy_tev:
            failed.append(
                f"min_energy_tev: energy={energy} TeV < {criteria.min_energy_tev:g} TeV"
            )

    p_obs = finite_number(alert.get("observable_probability"))
    if p_obs is None or p_obs < criteria.min_observable_probability:
        failed.append(
            f"min_observable_probability: P_obs={p_obs} < {criteria.min_observable_probability:g}"
        )

    b_gal = finite_number(alert.get("galactic_latitude_deg"))
    if b_gal is None or abs(b_gal) <= criteria.min_galactic_latitude_deg:
        failed.append(
            f"min_galactic_latitude_deg: |b|={abs(b_gal) if b_gal is not None else None} <= {criteria.min_galactic_latitude_deg:g}"
        )

    min_am = finite_number(alert.get("min_airmass"))
    if min_am is None or min_am >= criteria.max_airmass:
        failed.append(f"max_airmass: min_airmass={min_am} >= {criteria.max_airmass:g}")

    if criteria.min_observable_duration_minutes is not None:
        dur = finite_number(alert.get("observable_duration_minutes"))
        if dur is None or dur < criteria.min_observable_duration_minutes:
            failed.append(
                f"min_observable_duration_minutes: duration={dur} min < {criteria.min_observable_duration_minutes:g} min"
            )

    return (not failed), failed


TERMINAL_STEPS = frozenset({"observed", "skipped", "expired", "failed", "canceled"})


def step_dependency_outcome(step_def, state, quality_state=None):
    """Resolve a step's dependency status: 'satisfied', 'failed', or 'pending'."""
    if state == "observed":
        if not step_def.require_quality_check:
            return "satisfied"
        if quality_state in step_def.accepted_quality:
            return "satisfied"
        if quality_state == "fail":
            return "failed"
        return "pending"
    if state in TERMINAL_STEPS:
        return "failed"
    return "pending"


def step_is_complete(step_def, state, quality_state, minute):
    if state not in TERMINAL_STEPS:
        return False
    if state != "observed" or not step_def.require_quality_check:
        return True
    return quality_state in {"pass", "warn", "fail"} or minute >= step_def.end_minute


def waiting_step_state(step, steps, minute, outcomes=None):
    def outcome(key):
        if outcomes is not None:
            return outcomes[key]
        state = steps[key]
        if state == "observed":
            return "satisfied"
        return "failed" if state in TERMINAL_STEPS else "pending"

    if minute >= step.end_minute:
        return "expired"
    if step.cancel_if_observed and outcome(step.cancel_if_observed) == "satisfied":
        return "skipped"
    if step.start_after:
        previous = outcome(step.start_after)
        if previous == "failed":
            return "skipped"
        if previous != "satisfied":
            return "waiting"
    if step.fallback_for:
        primary = outcome(step.fallback_for)
        if primary == "satisfied":
            return "skipped"
        if primary != "failed":
            return "waiting"
    return "ready" if minute >= step.start_minute else "waiting"
