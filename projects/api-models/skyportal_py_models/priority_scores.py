"""Request and response models for source priority metrics and scores."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from skyportal_py_models.groups import GroupResponse

MAX_PRIORITY_SCORES_BULK = 5000


class PriorityMetricResponse(BaseModel):
    """A registered science-priority metric."""

    model_config = ConfigDict(extra="forbid")

    id: int
    created_at: datetime | None = None
    modified: datetime | None = None
    origin: str
    name: str
    display_name: str
    description: str | None = None
    higher_is_better: bool = True
    author_id: int | None = None
    groups: list[GroupResponse] = Field(default_factory=list)


class PriorityMetricPostBody(BaseModel):
    """Request body for registering a priority metric."""

    model_config = ConfigDict(extra="forbid")

    origin: str = Field(
        min_length=1,
        max_length=128,
        description="Identifier of the model, script, or service producing this metric.",
    )
    name: str = Field(
        min_length=1,
        max_length=128,
        description="Machine-readable metric name, unique within an origin.",
    )
    display_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=256,
        description="Human-readable label shown in the Source List dropdown. "
        "Defaults to '<origin>: <name>'.",
    )
    description: str | None = Field(
        default=None,
        max_length=1024,
        description="Optional description of what this priority metric measures.",
    )
    higher_is_better: bool = Field(
        default=True,
        description="Whether larger scores indicate higher priority. Defaults to true.",
    )
    group_ids: list[int] | None = Field(
        default=None,
        description="Groups allowed to view this metric. Defaults to all of the "
        "requesting user's accessible groups.",
    )


class PriorityMetricPatchBody(BaseModel):
    """Request body for updating a priority metric."""

    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=256,
        description="Updated human-readable label.",
    )
    description: str | None = Field(
        default=None,
        max_length=1024,
        description="Updated description.",
    )
    higher_is_better: bool | None = Field(
        default=None,
        description="Whether larger scores indicate higher priority.",
    )
    group_ids: list[int] | None = Field(
        default=None,
        description="Updated list of group IDs allowed to view this metric.",
    )


class PriorityMetricPostResponse(BaseModel):
    """Data payload returned when registering a priority metric."""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(description="New priority metric ID.")


class ObjPriorityScoreItem(BaseModel):
    """A single object's priority score entry in a bulk upsert payload."""

    model_config = ConfigDict(extra="forbid")

    obj_id: str = Field(min_length=1, description="ID of the scored Obj.")
    score: float = Field(
        allow_inf_nan=False,
        description="Finite numeric priority score used for ordering.",
    )
    reason: str | None = Field(
        default=None,
        max_length=512,
        description="Short explanation of why the object received this score.",
    )
    expires_at: datetime | None = Field(
        default=None,
        description="Optional UTC timestamp after which this score is treated as expired.",
    )


class ObjPriorityScoreBulkPostBody(BaseModel):
    """Request body for bulk-upserting priority scores for a metric."""

    model_config = ConfigDict(extra="forbid")

    metric_id: int | None = Field(
        default=None,
        description="Existing PriorityMetric ID. Provide either metric_id or (origin, name).",
    )
    origin: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Metric origin (used with name; auto-registers metric if absent).",
    )
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Metric name (used with origin; auto-registers metric if absent).",
    )
    display_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=256,
        description="Human-readable label used if auto-registering the metric.",
    )
    description: str | None = Field(
        default=None,
        max_length=1024,
        description="Description used if auto-registering the metric.",
    )
    higher_is_better: bool = Field(
        default=True,
        description="Sort direction used if auto-registering the metric.",
    )
    group_ids: list[int] | None = Field(
        default=None,
        description="Group IDs used if auto-registering the metric. Defaults to all "
        "accessible groups.",
    )
    scores: list[ObjPriorityScoreItem] = Field(
        min_length=1,
        max_length=MAX_PRIORITY_SCORES_BULK,
        description=f"List of scores to upsert (1 to {MAX_PRIORITY_SCORES_BULK}).",
    )

    @model_validator(mode="after")
    def _require_metric_ref(self) -> ObjPriorityScoreBulkPostBody:
        has_id = self.metric_id is not None
        has_pair = self.origin is not None and self.name is not None
        if has_id and (self.origin is not None or self.name is not None):
            raise ValueError("Provide either metric_id or (origin, name), not both.")
        if not has_id and not has_pair:
            raise ValueError("Must provide either metric_id or both origin and name.")
        return self


class ObjPriorityScorePutBody(BaseModel):
    """Request body for upserting a single object's priority score."""

    model_config = ConfigDict(extra="forbid")

    metric_id: int | None = Field(
        default=None,
        description="Existing PriorityMetric ID. Provide either metric_id or (origin, name).",
    )
    origin: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Metric origin (used with name; auto-registers metric if absent).",
    )
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Metric name (used with origin; auto-registers metric if absent).",
    )
    display_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=256,
        description="Human-readable label used if auto-registering the metric.",
    )
    description: str | None = Field(
        default=None,
        max_length=1024,
        description="Description used if auto-registering the metric.",
    )
    higher_is_better: bool = Field(
        default=True,
        description="Sort direction used if auto-registering the metric.",
    )
    group_ids: list[int] | None = Field(
        default=None,
        description="Group IDs used if auto-registering the metric. Defaults to all "
        "accessible groups.",
    )
    score: float = Field(
        allow_inf_nan=False,
        description="Finite numeric priority score used for ordering.",
    )
    reason: str | None = Field(
        default=None,
        max_length=512,
        description="Short explanation of why the object received this score.",
    )
    expires_at: datetime | None = Field(
        default=None,
        description="Optional UTC timestamp after which this score is treated as expired.",
    )

    @model_validator(mode="after")
    def _require_metric_ref(self) -> ObjPriorityScorePutBody:
        has_id = self.metric_id is not None
        has_pair = self.origin is not None and self.name is not None
        if has_id and (self.origin is not None or self.name is not None):
            raise ValueError("Provide either metric_id or (origin, name), not both.")
        if not has_id and not has_pair:
            raise ValueError("Must provide either metric_id or both origin and name.")
        return self


class ObjPriorityScoreBulkPostResponse(BaseModel):
    """Summary returned after bulk-upserting priority scores."""

    model_config = ConfigDict(extra="forbid")

    metric_id: int = Field(description="ID of the PriorityMetric updated.")
    upserted: int = Field(description="Number of object scores created or updated.")


class ObjPriorityScoreResponse(BaseModel):
    """A stored priority score for an object under a metric."""

    model_config = ConfigDict(extra="forbid")

    id: int
    created_at: datetime | None = None
    modified: datetime | None = None
    obj_id: str
    metric_id: int
    score: float
    prev_score: float | None = None
    reason: str | None = None
    expires_at: datetime | None = None
    author_id: int | None = None
    metric: PriorityMetricResponse | None = None


class SourcePriorityScoreResponse(BaseModel):
    """Compact priority score attached to a SourceResponse when querying by priorityMetricId."""

    model_config = ConfigDict(extra="forbid")

    metric_id: int
    score: float
    prev_score: float | None = None
    reason: str | None = None
    modified: datetime | None = None
    expires_at: datetime | None = None


__all__ = [
    "MAX_PRIORITY_SCORES_BULK",
    "ObjPriorityScoreBulkPostBody",
    "ObjPriorityScoreBulkPostResponse",
    "ObjPriorityScoreItem",
    "ObjPriorityScorePutBody",
    "ObjPriorityScoreResponse",
    "PriorityMetricPatchBody",
    "PriorityMetricPostBody",
    "PriorityMetricPostResponse",
    "PriorityMetricResponse",
    "SourcePriorityScoreResponse",
]
