import re
from datetime import datetime
from math import inf, isfinite
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

GW_PHASES = {
    "prompt": (0, 60),
    "search": (60, 1440),
    "characterization": (1440, 20160),
    "monitoring": (1440, 86400),
}
NEUTRINO_PHASES = {
    "prompt": (0, 1440),
    "search": (0, 14400),
    "early_followup": (0, 4320),
    "characterization": (0, 43200),
    "monitoring": (0, 43200),
}
GRB_PHASES = {
    "prompt": (0, 1440),
    "search": (0, 2880),
    "early_followup": (0, 4320),
    "characterization": (0, 10080),
    "monitoring": (0, 43200),
    "late_time": (0, 262800),
}
GALACTIC_SN_PHASES = {
    "prompt": (0, 1440),
    "search": (0, 4320),
    "characterization": (0, 43200),
}
PHASES_BY_TRIGGER = {
    "gw": GW_PHASES,
    "neutrino": NEUTRINO_PHASES,
    "grb": GRB_PHASES,
    "galactic_sn": GALACTIC_SN_PHASES,
}
GW_STAGE_BY_NOTICE_TYPE = {
    "LVC_EARLY_WARNING": "early_warning",
    "LVC_PRELIMINARY": "preliminary",
    "LVC_INITIAL": "initial",
    "LVC_UPDATE": "update",
}
NEUTRINO_NOTICE_TYPES = (
    "ICECUBE_ASTROTRACK_GOLD",
    "ICECUBE_ASTROTRACK_BRONZE",
    "ICECUBE_CASCADE",
)
GW_CRITERION_BY_PROPERTY = {
    ("hasns", "g"): "min_has_ns",
    ("hasns", "l"): "max_has_ns",
    ("hasremnant", "g"): "min_has_remnant",
    ("far", "l"): "max_far_hz",
    ("area_90", "g"): "min_area_deg2",
    ("area_90", "l"): "max_area_deg2",
    ("distmean", "l"): "max_distance_mpc",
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
    area_metric: Literal["full_90", "observable_90", "full_50", "observable_50"] = (
        "full_90"
    )
    min_area_deg2: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    max_area_deg2: float = Field(default=300, gt=0, allow_inf_nan=False)
    min_observable_probability: float | None = Field(default=None, gt=0, le=1)
    max_distance_mpc: float | None = Field(default=300, gt=0, allow_inf_nan=False)
    min_has_ns: float | None = Field(default=0.5, ge=0, le=1)
    max_has_ns: float | None = Field(default=None, ge=0, le=1)
    max_far_hz: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    min_bns_nsbh_prob: float | None = Field(default=None, ge=0, le=1)
    min_has_remnant: float | None = Field(default=None, ge=0, le=1)
    min_has_ssm: float | None = Field(default=None, ge=0, le=1)
    min_has_mass_gap: float | None = Field(default=None, ge=0, le=1)
    max_nsbh_prob: float | None = Field(default=None, ge=0, le=1)
    min_galactic_latitude_deg: float | None = Field(default=None, ge=0, le=90)
    chirp_mass_solar: ChirpMassRange | None = None
    notice_stage: list[Literal["early_warning", "preliminary", "initial", "update"]] = (
        Field(default_factory=list)
    )
    alert_group: list[Literal["CBC", "Burst"]] = Field(default_factory=list)
    alert_search: list[str] = Field(default_factory=list)
    min_instruments: int | None = Field(default=None, ge=1)
    require_grb: bool = False
    require_broker_match: bool = Field(
        default=False,
        validation_alias=AliasChoices("require_broker_match", "require_boom_match"),
    )
    require_confirmed_counterpart: bool = False

    @model_validator(mode="before")
    @classmethod
    def default_burst_optional_cbc_fields(cls, data):
        """Unmodeled Burst alerts are 2D-only and carry no HasNS or distance."""
        if isinstance(data, dict):
            groups = data.get("alert_group") or []
            if (
                isinstance(groups, list)
                and groups
                and all(str(g).lower() == "burst" for g in groups)
            ):
                updated = dict(data)
                updated.setdefault("min_has_ns", None)
                updated.setdefault("max_distance_mpc", None)
                return updated
        return data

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
NotificationOutcome = Literal["pass", "notify", "fail", "both"]
CampaignDecisionMode = Literal["execute", "advisory", "notify_only"]


class CampaignPlanSubscriptionInput(CampaignInput):
    notify_on: NotificationOutcome = "pass"


class DurationRange(CampaignInput):
    min: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    max: float | None = Field(default=None, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_bounds(self):
        if self.min is not None and self.max is not None and self.min >= self.max:
            raise ValueError("duration_t90_sec.min must be less than max")
        return self


class MultiMessengerCoincidenceCriteria(CampaignInput):
    required: bool = False
    partner_messengers: list[str] = Field(default_factory=list)
    max_dt_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    require_spatial_overlap: bool = True
    min_overlap_sigma: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    max_joint_far_hz: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    exclude_if_arcmin_localized: bool = False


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
    multi_messenger_coincidence: MultiMessengerCoincidenceCriteria | None = None


class GrbTriggerCriteria(CampaignInput):
    area_metric: Literal["full_90", "observable_90", "full_50", "observable_50"] = (
        "full_50"
    )
    min_area_deg2: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    max_area_deg2: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    min_observable_probability: float | None = Field(default=None, gt=0, le=1)
    min_galactic_latitude_deg: float | None = Field(default=None, ge=0, le=90)
    max_airmass: float | None = Field(default=None, ge=1.0, le=5.0)
    max_moon_illumination: float | None = Field(default=None, ge=0, le=1)
    max_extinction_av_mag: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    max_redshift: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    observable_within_hours: float | None = Field(
        default=None, gt=0, allow_inf_nan=False
    )
    duration_t90_sec: DurationRange | None = None
    min_ep_z_mev: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    min_ml_merger_probability: float | None = Field(default=None, ge=0, le=1)
    require_high_polarization_flag: bool = False
    require_repeated_flaring: bool = False
    min_cluster_overlap_fraction: float | None = Field(default=None, gt=0, le=1)
    min_local_galaxy_overlap_fraction: float | None = Field(default=None, gt=0, le=1)
    multi_messenger_coincidence: MultiMessengerCoincidenceCriteria | None = None
    require_not_retracted: bool = True

    @model_validator(mode="after")
    def validate_ranges(self):
        if (
            self.min_area_deg2 is not None
            and self.max_area_deg2 is not None
            and self.min_area_deg2 >= self.max_area_deg2
        ):
            raise ValueError("min_area_deg2 must be less than max_area_deg2")
        return self


class GalacticSnTriggerCriteria(CampaignInput):
    max_galactic_latitude_deg: float | None = Field(default=None, ge=0, le=90)
    max_airmass: float | None = Field(default=2.5, ge=1.0, le=5.0)
    require_not_retracted: bool = True


class SurveySimCheckInput(CampaignInput):
    enabled: bool = True
    on_planned: bool = True
    on_observed: bool = True
    population: str = "kilonova"
    model: str = "auto"
    n_transients: int = Field(default=10000, ge=100, le=1000000)
    min_detections: int = Field(default=2, ge=1)
    min_bands: int = Field(default=1, ge=1)
    snr_threshold: float = Field(default=5.0, gt=0, allow_inf_nan=False)
    peak_abs_mag: float | None = Field(default=None, allow_inf_nan=False)
    fade_rate_mag_per_day: float | None = Field(default=None, allow_inf_nan=False)
    window_days: float = Field(default=3.0, gt=0, le=30.0, allow_inf_nan=False)
    service_name: str | None = None


def effective_survey_sim_config(
    plan_definition: dict | None, step: "CampaignStepInput"
) -> SurveySimCheckInput | None:
    """Resolve the active survey-sim efficiency check config for a campaign step.

    Observation-plan steps in GW campaigns default to automatic survey-sim runs
    whenever a survey-sim AnalysisService is configured, unless explicitly
    disabled with ``survey_sim: {"enabled": false}``. Other trigger types are
    opt-in via ``survey_sim`` on the plan or step.
    """
    if step.request_kind != "observation_plan":
        return None
    if step.survey_sim is not None:
        return step.survey_sim if step.survey_sim.enabled else None
    plan_def = plan_definition or {}
    if plan_def.get("survey_sim") is not None:
        plan_cfg = SurveySimCheckInput.model_validate(plan_def["survey_sim"])
        return plan_cfg if plan_cfg.enabled else None
    if plan_def.get("trigger_type", "gw") == "gw":
        return SurveySimCheckInput()
    return None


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
    counterpart: Literal["candidate", "saved", "confirmed"] | None = None
    max_candidates: int = Field(default=1, ge=1, le=50)
    candidate_ranking: Literal["most_recent", "skymap_probability", "brightest"] = (
        "most_recent"
    )
    cancel_on_confirmed_counterpart: bool = False
    adapt_on_skymap_update: bool = False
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
    survey_sim: SurveySimCheckInput | None = None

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
        if self.max_candidates > 1 and (
            self.request_kind != "followup"
            or self.counterpart not in {"candidate", "saved"}
        ):
            raise ValueError(
                "max_candidates > 1 requires a candidate or saved-source follow-up step"
            )
        if self.max_candidates > 1 and self.check_observability:
            raise ValueError("check_observability requires max_candidates = 1")
        if self.adapt_on_skymap_update and self.request_kind != "observation_plan":
            raise ValueError(
                "adapt_on_skymap_update applies only to observation_plan steps"
            )
        if self.survey_sim is not None and self.request_kind != "observation_plan":
            raise ValueError("survey_sim applies only to observation_plan steps")
        if self.start_after and self.fallback_for:
            raise ValueError("Use either start_after or fallback_for")
        return self


class CampaignPlanInput(CampaignInput):
    group_id: int = Field(gt=0)
    plan_key: str = Field(default="default", pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    enabled: bool = True
    trigger_type: Literal["gw", "neutrino", "grb", "galactic_sn"] = "gw"
    mode: Literal["production", "rehearsal"] = "production"
    decision_mode: CampaignDecisionMode = "execute"
    dry_run: bool | None = None
    auto_publish: bool = False
    criteria: (
        GwTriggerCriteria
        | NeutrinoTriggerCriteria
        | GrbTriggerCriteria
        | GalacticSnTriggerCriteria
    ) = Field(default_factory=GwTriggerCriteria)
    broker_filter_ids: list[Annotated[int, Field(gt=0)]] = Field(
        default_factory=list,
        max_length=30,
        validation_alias=AliasChoices("broker_filter_ids", "boom_filter_ids"),
    )
    steps: list[CampaignStepInput] = Field(default_factory=list, max_length=30)
    survey_sim: SurveySimCheckInput | None = None

    @model_validator(mode="before")
    @classmethod
    def coerce_criteria_for_trigger_type(cls, data):
        if not isinstance(data, dict):
            return data
        trigger_type = data.get("trigger_type", "gw")
        raw_criteria = data.get("criteria")
        criteria_cls_map = {
            "gw": GwTriggerCriteria,
            "neutrino": NeutrinoTriggerCriteria,
            "grb": GrbTriggerCriteria,
            "galactic_sn": GalacticSnTriggerCriteria,
        }
        criteria_cls = criteria_cls_map.get(trigger_type)
        if criteria_cls is not None:
            if raw_criteria is None:
                return {**data, "criteria": criteria_cls()}
            if isinstance(raw_criteria, dict):
                return {
                    **data,
                    "criteria": criteria_cls.model_validate(raw_criteria),
                }
        return data

    @model_validator(mode="after")
    def validate_steps(self):
        expected_cls = {
            "gw": GwTriggerCriteria,
            "neutrino": NeutrinoTriggerCriteria,
            "grb": GrbTriggerCriteria,
            "galactic_sn": GalacticSnTriggerCriteria,
        }[self.trigger_type]
        if not isinstance(self.criteria, expected_cls):
            raise ValueError(
                f"{self.trigger_type} plans require {expected_cls.__name__}"
            )
        if self.mode == "production":
            if self.dry_run is True:
                raise ValueError("Production plans cannot enable dry_run")
            self.dry_run = False
        else:
            if self.dry_run is None:
                self.dry_run = True
            if self.auto_publish:
                raise ValueError("Rehearsal plans cannot enable auto_publish")
        if self.enabled and self.decision_mode != "notify_only" and not self.steps:
            raise ValueError(
                "An enabled plan requires at least one step unless decision_mode is notify_only"
            )
        needs_broker_filters = (
            getattr(self.criteria, "require_broker_match", False)
            or any(step.counterpart == "candidate" for step in self.steps)
            or (
                not getattr(self.criteria, "require_confirmed_counterpart", False)
                and any(step.counterpart == "confirmed" for step in self.steps)
            )
        )
        if needs_broker_filters and not self.broker_filter_ids:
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


def _extract_criteria_from_default_filters(filters: dict, trigger_type: str) -> dict:
    """Raises ValueError if the campaign would trigger on events the default plan skips."""
    if trigger_type == "neutrino":
        known, event_tags = NEUTRINO_NOTICE_TYPES, {"Neutrino", "IceCube"}
        criterion_by_property = {}
    else:
        known, event_tags = tuple(GW_STAGE_BY_NOTICE_TYPE), {"GW"}
        criterion_by_property = GW_CRITERION_BY_PROPERTY
    criteria: dict = {}
    uncopied: list[str] = []

    wanted = filters.get("notice_types") or known
    excluded = filters.get("excluded_notice_types") or []
    notice_types = [nt for nt in known if nt in wanted and nt not in excluded]
    if not notice_types:
        uncopied.append("notice types")
    elif len(notice_types) < len(known):
        if trigger_type == "neutrino":
            criteria["alert_streams"] = notice_types
        else:
            criteria["notice_stage"] = [
                GW_STAGE_BY_NOTICE_TYPE[nt] for nt in notice_types
            ]

    gcn_tags = filters.get("gcn_tags") or []
    if gcn_tags and event_tags.isdisjoint(gcn_tags):
        uncopied.append(f"GCN tags {', '.join(gcn_tags)}")
    if localization_tags := filters.get("localization_tags"):
        uncopied.append(f"localization tags {', '.join(localization_tags)}")

    for raw_filt in [
        *(filters.get("gcn_properties") or []),
        *(filters.get("localization_properties") or []),
    ]:
        try:
            prop, value, op = (part.strip().lower() for part in raw_filt.split(":"))
            criteria[criterion_by_property[prop, op[:1]]] = float(value)
        except (KeyError, ValueError):
            uncopied.append(raw_filt)
    if "max_has_ns" in criteria:
        criteria.setdefault("min_has_ns", None)

    if uncopied:
        raise ValueError(
            "A campaign cannot apply these filters of the default plan: "
            + "; ".join(uncopied)
        )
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
    has_ssm=None,
    has_mass_gap=None,
    nsbh_prob=None,
    galactic_latitude_deg=None,
    chirp_mass_prob=None,
    observable_probability=None,
    notice_stage=None,
    alert_group=None,
    alert_search=None,
    n_instruments=None,
):
    """Evaluate GW trigger criteria, returning (passed, failed_reasons)."""
    (
        area,
        distance,
        has_ns,
        far_hz,
        bns_nsbh_prob,
        has_remnant,
        has_ssm,
        has_mass_gap,
        nsbh_prob,
        galactic_latitude_deg,
        observable_probability,
    ) = map(
        finite_number,
        (
            area,
            distance,
            has_ns,
            far_hz,
            bns_nsbh_prob,
            has_remnant,
            has_ssm,
            has_mass_gap,
            nsbh_prob,
            galactic_latitude_deg,
            observable_probability,
        ),
    )
    chirp_mass_prob = finite_number(chirp_mass_prob)
    n_instruments = finite_number(n_instruments)
    failed = []
    allowed_stages = getattr(criteria, "notice_stage", None) or []
    if (
        allowed_stages
        and notice_stage is not None
        and notice_stage not in allowed_stages
    ):
        failed.append(f"notice_stage: stage={notice_stage} not in {allowed_stages}")

    allowed_groups = getattr(criteria, "alert_group", None) or []
    if allowed_groups:
        norm_groups = {str(g).lower() for g in allowed_groups}
        if alert_group is None or str(alert_group).lower() not in norm_groups:
            failed.append(f"alert_group: group={alert_group} not in {allowed_groups}")

    allowed_searches = getattr(criteria, "alert_search", None) or []
    if allowed_searches:
        norm_searches = {str(s).lower() for s in allowed_searches}
        if alert_search is None or str(alert_search).lower() not in norm_searches:
            failed.append(
                f"alert_search: search={alert_search} not in {allowed_searches}"
            )

    min_instruments = getattr(criteria, "min_instruments", None)
    if min_instruments is not None and (
        n_instruments is None or n_instruments < min_instruments
    ):
        failed.append(
            f"min_instruments: instruments={n_instruments} < {min_instruments}"
        )

    min_area = getattr(criteria, "min_area_deg2", None)
    if area is None or not (0 < area <= criteria.max_area_deg2):
        failed.append(f"max_area_deg2: area={area} > {criteria.max_area_deg2}")
    elif min_area is not None and not (area > min_area):
        failed.append(f"min_area_deg2: area={area} <= {min_area}")

    min_pobs = getattr(criteria, "min_observable_probability", None)
    if min_pobs is not None and (
        observable_probability is None or observable_probability < min_pobs
    ):
        failed.append(
            f"min_observable_probability: P_obs={observable_probability} < {min_pobs}"
        )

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

    min_ssm = getattr(criteria, "min_has_ssm", None)
    if min_ssm is not None and (has_ssm is None or has_ssm < min_ssm):
        failed.append(f"min_has_ssm: HasSSM={has_ssm} < {min_ssm}")

    min_mass_gap = getattr(criteria, "min_has_mass_gap", None)
    if min_mass_gap is not None and (
        has_mass_gap is None or has_mass_gap < min_mass_gap
    ):
        failed.append(f"min_has_mass_gap: HasMassGap={has_mass_gap} < {min_mass_gap}")

    max_nsbh = getattr(criteria, "max_nsbh_prob", None)
    if max_nsbh is not None and (nsbh_prob is None or nsbh_prob > max_nsbh):
        failed.append(f"max_nsbh_prob: P(NSBH)={nsbh_prob} > {max_nsbh}")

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


def _coincidence_failures(mm, coinc):
    if mm is None or not mm.required:
        return []
    prefix = "multi_messenger_coincidence:"
    if not isinstance(coinc, dict):
        return [f"{prefix} no coincident external trigger present"]
    failed = []
    if mm.partner_messengers and coinc.get("messenger") not in mm.partner_messengers:
        failed.append(
            f"{prefix} partner={coinc.get('messenger')} not in {mm.partner_messengers}"
        )
    dt = finite_number(coinc.get("dt_seconds"))
    if mm.max_dt_seconds is not None and (dt is None or abs(dt) > mm.max_dt_seconds):
        failed.append(f"{prefix} dt={dt}s outside {mm.max_dt_seconds:g}s")
    if mm.require_spatial_overlap and not coinc.get("spatial_overlap_90"):
        failed.append(f"{prefix} 90% contours do not overlap")
    sigma = finite_number(coinc.get("overlap_sigma"))
    if mm.min_overlap_sigma is not None and (
        sigma is None or sigma < mm.min_overlap_sigma
    ):
        failed.append(f"{prefix} overlap_sigma={sigma} < {mm.min_overlap_sigma:g}")
    far = finite_number(coinc.get("joint_far_hz"))
    if mm.max_joint_far_hz is not None and (far is None or far > mm.max_joint_far_hz):
        failed.append(f"{prefix} joint_far_hz={far} > {mm.max_joint_far_hz:g}")
    if mm.exclude_if_arcmin_localized and coinc.get("arcmin_localized"):
        failed.append(f"{prefix} counterpart already arcmin-localized")
    return failed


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

    failed.extend(
        _coincidence_failures(
            criteria.multi_messenger_coincidence, alert.get("coincident_trigger")
        )
    )
    return (not failed), failed


def _enrich_point_observability(
    alert, site, max_airmass, twilight="nautical", window_hours=24.0
):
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
        from .target_visibility import assess_ground_observability

        vis = assess_ground_observability(
            site,
            alert["ra_deg"],
            alert["dec_deg"],
            alert["event_time_utc"],
            max_airmass=float(max_airmass or 2.0),
            twilight=twilight,
            window_hours=float(window_hours or 24.0),
        )
        effective.setdefault("min_airmass", vis.get("min_airmass"))
        effective.setdefault(
            "observable_duration_minutes", vis.get("observable_duration_minutes")
        )
        effective.setdefault("galactic_latitude_deg", vis.get("galactic_latitude_deg"))
        if effective.get("observable_probability") is None:
            vis_dur = finite_number(vis.get("observable_duration_minutes"))
            vis_am = finite_number(vis.get("min_airmass"))
            limit_am = float(max_airmass or 2.0)
            effective["observable_probability"] = (
                1.0
                if (
                    vis_dur is not None
                    and vis_dur > 0.0
                    and vis_am is not None
                    and vis_am < limit_am
                )
                else 0.0
            )
    return effective


def evaluate_grb_trigger(
    criteria: GrbTriggerCriteria,
    alert: dict,
    *,
    site: dict | None = None,
    twilight: str = "nautical",
):
    """Evaluate a GRB alert snapshot against GrbTriggerCriteria, returning (passed, failed_reasons)."""
    if (
        criteria.min_observable_probability is not None
        or criteria.min_galactic_latitude_deg is not None
        or criteria.max_airmass is not None
        or criteria.observable_within_hours is not None
    ):
        alert = _enrich_point_observability(
            alert,
            site,
            criteria.max_airmass or 2.0,
            twilight=twilight,
            window_hours=criteria.observable_within_hours or 24.0,
        )
    failed = []
    if criteria.require_not_retracted and bool(alert.get("retracted", False)):
        failed.append("not_retracted: alert was retracted")

    area = finite_number(alert.get("area_deg2"))
    if criteria.min_area_deg2 is not None and (
        area is None or area < criteria.min_area_deg2
    ):
        failed.append(f"min_area_deg2: area={area} < {criteria.min_area_deg2}")
    if criteria.max_area_deg2 is not None and (
        area is None or area > criteria.max_area_deg2
    ):
        failed.append(f"max_area_deg2: area={area} > {criteria.max_area_deg2}")

    if criteria.min_observable_probability is not None:
        p_obs = finite_number(alert.get("observable_probability"))
        if p_obs is None or p_obs < criteria.min_observable_probability:
            failed.append(
                f"min_observable_probability: P_obs={p_obs} < {criteria.min_observable_probability:g}"
            )

    if criteria.min_galactic_latitude_deg is not None:
        b_gal = finite_number(alert.get("galactic_latitude_deg"))
        if b_gal is None or abs(b_gal) <= criteria.min_galactic_latitude_deg:
            failed.append(
                f"min_galactic_latitude_deg: |b|={abs(b_gal) if b_gal is not None else None} <= {criteria.min_galactic_latitude_deg:g}"
            )

    if criteria.max_airmass is not None:
        min_am = finite_number(alert.get("min_airmass"))
        if min_am is None or min_am >= criteria.max_airmass:
            failed.append(
                f"max_airmass: min_airmass={min_am} >= {criteria.max_airmass:g}"
            )

    if criteria.observable_within_hours is not None and not finite_number(
        alert.get("observable_duration_minutes")
    ):
        failed.append(
            f"observable_within_hours: not observable within {criteria.observable_within_hours:g} h"
        )

    if criteria.max_moon_illumination is not None:
        moon = finite_number(alert.get("moon_illumination"))
        if moon is None or moon > criteria.max_moon_illumination:
            failed.append(
                f"max_moon_illumination: moon={moon} > {criteria.max_moon_illumination:g}"
            )

    if criteria.max_extinction_av_mag is not None:
        av = finite_number(alert.get("extinction_av_mag"))
        if av is None or av >= criteria.max_extinction_av_mag:
            failed.append(
                f"max_extinction_av_mag: A_V={av} >= {criteria.max_extinction_av_mag:g}"
            )

    if criteria.max_redshift is not None:
        z = finite_number(alert.get("redshift"))
        if z is None or z > criteria.max_redshift:
            failed.append(f"max_redshift: z={z} > {criteria.max_redshift:g}")

    t90 = finite_number(alert.get("duration_t90_sec"))
    repeated = bool(alert.get("repeated_flaring", False))
    if criteria.duration_t90_sec is not None:
        t90_ok = True
        if criteria.duration_t90_sec.min is not None and (
            t90 is None or t90 < criteria.duration_t90_sec.min
        ):
            t90_ok = False
        if criteria.duration_t90_sec.max is not None and (
            t90 is None or t90 > criteria.duration_t90_sec.max
        ):
            t90_ok = False
        if not t90_ok and not (criteria.require_repeated_flaring and repeated):
            failed.append(
                f"duration_t90_sec: T90={t90}s outside [{criteria.duration_t90_sec.min}, {criteria.duration_t90_sec.max}]"
            )
    elif criteria.require_repeated_flaring and not repeated:
        failed.append("require_repeated_flaring: no repeated flaring overlap")

    if criteria.min_ep_z_mev is not None:
        ep_z = finite_number(alert.get("ep_z_mev"))
        if ep_z is None or ep_z < criteria.min_ep_z_mev:
            failed.append(f"min_ep_z_mev: E_p,z={ep_z} < {criteria.min_ep_z_mev:g} MeV")

    if criteria.min_ml_merger_probability is not None:
        ml_p = finite_number(alert.get("ml_merger_probability"))
        if ml_p is None or ml_p < criteria.min_ml_merger_probability:
            failed.append(
                f"min_ml_merger_probability: P_merger={ml_p} < {criteria.min_ml_merger_probability:g}"
            )

    if criteria.require_high_polarization_flag and not bool(
        alert.get("high_polarization_flag", False)
    ):
        failed.append("require_high_polarization_flag: high-polarization flag not set")

    if (
        criteria.min_cluster_overlap_fraction is not None
        or criteria.min_local_galaxy_overlap_fraction is not None
    ):
        c_ov = finite_number(alert.get("cluster_overlap_fraction"))
        g_ov = finite_number(alert.get("local_galaxy_overlap_fraction"))
        c_ok = (
            criteria.min_cluster_overlap_fraction is not None
            and c_ov is not None
            and c_ov >= criteria.min_cluster_overlap_fraction
        )
        g_ok = (
            criteria.min_local_galaxy_overlap_fraction is not None
            and g_ov is not None
            and g_ov >= criteria.min_local_galaxy_overlap_fraction
        )
        if not (c_ok or g_ok):
            failed.append(
                f"local_overlap: cluster_overlap={c_ov}, galaxy_overlap={g_ov}"
            )

    failed.extend(
        _coincidence_failures(
            criteria.multi_messenger_coincidence, alert.get("coincident_trigger")
        )
    )
    return (not failed), failed


def evaluate_galactic_sn_trigger(
    criteria: GalacticSnTriggerCriteria,
    alert: dict,
    *,
    site: dict | None = None,
    twilight: str = "nautical",
):
    """Evaluate a Galactic supernova (SNEWS) alert against GalacticSnTriggerCriteria."""
    alert = _enrich_point_observability(
        alert, site, criteria.max_airmass or 2.5, twilight=twilight
    )
    failed = []
    if criteria.require_not_retracted and bool(alert.get("retracted", False)):
        failed.append("not_retracted: SNEWS alert was retracted")
    if criteria.max_galactic_latitude_deg is not None:
        b_gal = finite_number(alert.get("galactic_latitude_deg"))
        if b_gal is not None and abs(b_gal) > criteria.max_galactic_latitude_deg:
            failed.append(
                f"max_galactic_latitude_deg: |b|={abs(b_gal):.2f} > {criteria.max_galactic_latitude_deg:g}"
            )
    if criteria.max_airmass is not None:
        min_am = finite_number(alert.get("min_airmass"))
        if min_am is not None and min_am >= criteria.max_airmass:
            failed.append(
                f"max_airmass: min_airmass={min_am} >= {criteria.max_airmass:g}"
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
