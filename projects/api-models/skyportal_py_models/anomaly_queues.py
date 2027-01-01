"""Request and response models for ``/api/groups/{id}/anomaly_queues``."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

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
CommenterIds = Annotated[
    list[int],
    Field(
        max_length=50,
        description="Group members whose comments can flag a source as unusual.",
    ),
    AfterValidator(lambda ids: sorted(set(ids))),
]
CommentTerm = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=2)
]
CommentTerms = Annotated[
    list[CommentTerm],
    Field(
        max_length=100,
        description="Words or word beginnings that flag a source in their comments.",
    ),
    AfterValidator(lambda terms: sorted(set(terms))),
]
# Light curves only: verdicts teach the queue which light curves to raise.
DEFAULT_COMMENT_TERMS = [
    "a bump",
    "back again",
    "brightening again",
    "bumps",
    "bumpy",
    "curious",
    "d rise",
    "day rise",
    "double peak",
    "double-peak",
    "dropped",
    "early bump",
    "erratic",
    "exceptional",
    "fast fade",
    "fast linear",
    "flatten",
    "funky",
    "it's back",
    "mag drop",
    "odd",
    "plateau drop",
    "precursor",
    "re bright",
    "re-bright",
    "rebrighten",
    "rising again",
    "second peak",
    "second plateau",
    "second rise",
    "slow rise",
    "still bright",
    "still rising",
    "strange",
    "unusual",
    "wacky",
    "weird",
    "wiggl",
    "wild",
]


class AnomalyCommentFlag(BaseModel):
    """A comment suggesting that a source is unusual."""

    model_config = ConfigDict(extra="forbid")

    obj_id: str
    comment_id: int
    author: str
    text: str


class AnomalyLookAlike(BaseModel):
    """A source resembling some marked interesting or flagged by a comment."""

    model_config = ConfigDict(extra="forbid")

    obj_id: str
    similar_to: list[str]


class AnomalyQueueResponse(BaseModel):
    """A group's anomaly review queue."""

    model_config = ConfigDict(extra="forbid")

    id: int
    group_id: int
    instrument_id: int
    instrument_name: str
    bands: list[str]
    days: int
    commenter_ids: list[int]
    comment_terms: list[str]
    flags: list[AnomalyCommentFlag] = Field(
        default_factory=list,
        description="Latest flagging comment per source, while the queue is on.",
    )
    look_alikes: list[AnomalyLookAlike] = Field(
        default_factory=list,
        description="Sources that a broker finds similar to at least two marked "
        "interesting or flagged by a comment.",
    )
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
    commenter_ids: CommenterIds = Field(default_factory=list)
    comment_terms: CommentTerms = Field(
        default_factory=lambda: list(DEFAULT_COMMENT_TERMS)
    )


class AnomalyQueuePatchBody(BaseModel):
    """Request body for editing a queue, or turning it on or off."""

    model_config = ConfigDict(extra="forbid")

    instrument_id: int | None = Field(
        default=None, description="Instrument whose photometry is scored."
    )
    bands: Bands | None = None
    days: Days | None = None
    commenter_ids: CommenterIds | None = None
    comment_terms: CommentTerms | None = None
    active: bool | None = Field(default=None, description="Whether the queue is on.")


class AnomalyReviewPutBody(BaseModel):
    """Request body for recording a group's verdict on a source."""

    model_config = ConfigDict(extra="forbid")

    verdict: Literal["interesting", "routine", "skip"] = Field(
        description="Interesting raises similar sources, routine lowers them, and "
        "skip only removes this one."
    )
