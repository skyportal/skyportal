"""Request and response models for ``/api/groups/{id}/anomaly_queues``."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

Bands = Annotated[
    list[str],
    Field(min_length=1, description="Filters whose detections are pooled."),
    AfterValidator(lambda bands: sorted(set(bands))),
]
Days = Annotated[
    int,
    Field(
        ge=1,
        le=3650,
        description="How many days back to look for saved sources and photometry.",
    ),
]


class AnomalyQueueResponse(BaseModel):
    """A group's anomaly review queue."""

    model_config = ConfigDict(extra="forbid")

    id: int
    group_id: int
    instrument_id: int
    instrument_name: str
    bands: list[str]
    days: int
    active: bool
    metric_id: int | None = None
    last_run: datetime | None = None
    last_error: str | None = None
    num_scored: int | None = None


class AnomalyQueuePostBody(BaseModel):
    """Request body for creating an anomaly review queue."""

    model_config = ConfigDict(extra="forbid")

    instrument_id: int = Field(description="Instrument whose photometry is scored.")
    bands: Bands
    days: Days = 90


class AnomalyQueuePatchBody(BaseModel):
    """Request body for editing a queue, or turning it on or off."""

    model_config = ConfigDict(extra="forbid")

    instrument_id: int | None = Field(
        default=None, description="Instrument whose photometry is scored."
    )
    bands: Bands | None = None
    days: Days | None = None
    active: bool | None = Field(default=None, description="Whether the queue is on.")


class AnomalyReviewPutBody(BaseModel):
    """Request body for recording a group's verdict on a source."""

    model_config = ConfigDict(extra="forbid")

    verdict: Literal["interesting", "routine", "skip"] = Field(
        description="Interesting raises similar sources, routine lowers them, and "
        "skip only removes this one."
    )
