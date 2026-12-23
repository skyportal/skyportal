from math import isfinite
from typing import Annotated, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

GW_PHASES = {"prompt": (0, 60), "search": (60, 1440), "characterization": (1440, 20160)}


class CampaignInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GwTriggerCriteria(CampaignInput):
    max_area_deg2: float = Field(default=300, gt=0, allow_inf_nan=False)
    max_distance_mpc: float | None = Field(default=300, gt=0, allow_inf_nan=False)
    min_has_ns: float = Field(default=0.5, gt=0, le=1)
    require_grb: bool = False
    require_broker_match: bool = Field(
        default=False,
        validation_alias=AliasChoices("require_broker_match", "require_boom_match"),
    )


QualityStatus = Literal["pass", "warn", "fail"]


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
    enabled: bool = True
    trigger_type: Literal["gw"] = "gw"
    mode: Literal["production", "rehearsal"] = "production"
    dry_run: bool | None = None
    criteria: GwTriggerCriteria = Field(default_factory=GwTriggerCriteria)
    broker_filter_ids: list[Annotated[int, Field(gt=0)]] = Field(
        default_factory=list,
        max_length=30,
        validation_alias=AliasChoices("broker_filter_ids", "boom_filter_ids"),
    )
    steps: list[CampaignStepInput] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def validate_steps(self):
        if self.mode == "production":
            if self.dry_run is True:
                raise ValueError("Production plans cannot enable dry_run")
            self.dry_run = False
        elif self.dry_run is None:
            self.dry_run = True
        if self.enabled and not self.steps:
            raise ValueError("An enabled plan requires at least one step")
        if (
            self.criteria.require_broker_match
            or any(step.counterpart for step in self.steps)
        ) and not self.broker_filter_ids:
            raise ValueError(
                "Broker activation and counterpart steps require broker_filter_ids"
            )
        seen = set()
        for step in self.steps:
            window = GW_PHASES.get(step.phase)
            if window is None:
                raise ValueError(f"Unknown GW observing phase {step.phase}")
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


class CampaignDecision(CampaignInput):
    action: Literal[
        "approve",
        "stop",
        "confirm_execution",
        "simulate_execution",
        "approve_step",
        "reject_step",
        "send_step",
        "record_quality",
    ]
    step: str | None = None
    observation_ids: list[Annotated[int, Field(gt=0)]] = Field(
        default_factory=list, max_length=100
    )
    outcome: Literal["observed", "failed"] = "observed"
    quality_status: QualityStatus | None = None
    quality_flags: dict | None = None


def finite_number(value):
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
    ):
        return value
    return None


def matches_trigger(criteria, area, distance, has_ns, has_grb):
    area, distance, has_ns = map(finite_number, (area, distance, has_ns))
    return (
        area is not None
        and 0 < area <= criteria.max_area_deg2
        and has_ns is not None
        and criteria.min_has_ns <= has_ns <= 1
        and (
            criteria.max_distance_mpc is None
            or (distance is not None and 0 < distance <= criteria.max_distance_mpc)
        )
        and (not criteria.require_grb or has_grb)
    )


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
