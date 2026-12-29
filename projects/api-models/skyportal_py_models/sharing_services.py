"""Response models for ``/api/sharing_service``."""

from __future__ import annotations

from datetime import datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from skyportal_py_models.instruments import InstrumentResponse
from skyportal_py_models.sources import SourceResponse
from skyportal_py_models.streams import StreamResponse


class PhotometryOptionsResponse(BaseModel):
    """Which photometry a sharing service publishes (``PHOTOMETRY_OPTIONS``).

    The server fills in every option it knows about, defaulting each to true,
    so a stored value always carries the full set.
    """

    model_config = ConfigDict(extra="forbid")

    first_and_last_detections: bool | None = None
    auto_sharing_allow_archival: bool | None = None


class SharingServiceCoauthorResponse(BaseModel):
    """A coauthor of a service's submissions (``SharingServiceCoauthor``)."""

    model_config = ConfigDict(extra="forbid")

    id: int
    created_at: datetime | None = None
    modified: datetime | None = None
    sharing_service_id: int | None = None
    user_id: int | None = None


class SharingServiceGroupAutoPublisherResponse(BaseModel):
    """An auto-publisher (``SharingServiceGroupAutoPublisher``).

    ``user_id`` is a column property derived from ``group_user_id`` rather
    than a stored column.
    """

    model_config = ConfigDict(extra="forbid")

    id: int
    created_at: datetime | None = None
    modified: datetime | None = None
    sharing_service_group_id: int | None = None
    group_user_id: int | None = None
    user_id: int | None = None


class SharingServiceGroupResponse(BaseModel):
    """A group's access to a service (``SharingServiceGroup``).

    The ``group`` and ``sharing_service`` relationships are never eager-loaded
    by the endpoints, so they never appear and are not declared.
    """

    model_config = ConfigDict(extra="forbid")

    id: int
    created_at: datetime | None = None
    modified: datetime | None = None
    sharing_service_id: int | None = None
    group_id: int | None = None
    owner: bool | None = None
    auto_share_to_tns: bool | None = None
    auto_share_classifications_to_tns: bool | None = None
    auto_share_classifications_delay_hours: int | None = None
    auto_share_to_hermes: bool | None = None
    auto_share_to_trove: bool | None = None
    auto_sharing_allow_bots: bool | None = None
    auto_publishers: list[SharingServiceGroupAutoPublisherResponse] = Field(
        default_factory=list
    )


class SharingServiceResponse(BaseModel):
    """A service publishing objects externally (``SharingService``).

    ``owner_group_ids`` is not a column: the endpoint derives it from the
    owning entries of ``groups`` and injects it. The encrypted TNS and TROVE
    credentials (``_tns_altdata``, ``_trove_altdata``) are never serialized,
    and the ``submissions`` relationship is never eager-loaded, so neither is
    declared.
    """

    model_config = ConfigDict(extra="forbid")

    id: int
    created_at: datetime | None = None
    modified: datetime | None = None
    name: str | None = None
    acknowledgments: str | None = None
    testing: bool | None = None
    photometry_options: PhotometryOptionsResponse | None = None
    enable_sharing_with_tns: bool | None = None
    enable_sharing_with_hermes: bool | None = None
    enable_sharing_with_trove: bool | None = None
    enable_sharing_with_mpc: bool | None = None
    tns_bot_name: str | None = None
    tns_bot_id: int | None = None
    tns_reporting_group_id: int | None = None
    publish_existing_tns_objects: bool | None = None
    owner_group_ids: list[int] = Field(default_factory=list)
    groups: list[SharingServiceGroupResponse] = Field(default_factory=list)
    coauthors: list[SharingServiceCoauthorResponse] = Field(default_factory=list)
    instruments: list[InstrumentResponse] = Field(default_factory=list)
    streams: list[StreamResponse] = Field(default_factory=list)


class SharingServiceAutoPublishersPostResponse(BaseModel):
    """Result of adding auto-publishers to a sharing service group."""

    model_config = ConfigDict(extra="forbid")

    ids: list[int] = Field(default_factory=list)


class SharingServiceSubmissionResponse(BaseModel):
    """A publication request (``SharingServiceSubmission``).

    ``tns_name`` is not a column: the endpoint copies it off the submitted
    object. The payload and response columns are deferred and only appear
    when explicitly requested. The ``user`` and
    ``sharing_service`` relationships are never eager-loaded, so they are
    not declared.
    """

    model_config = ConfigDict(extra="forbid")

    id: int
    created_at: datetime | None = None
    modified: datetime | None = None
    sharing_service_id: int | None = None
    obj_id: str | None = None
    obj: SourceResponse | None = None
    tns_name: str | None = None
    user_id: int | None = None
    custom_publishing_string: str | None = None
    custom_remarks_string: str | None = None
    publish_to_tns: bool | None = None
    tns_report_type: str | None = None
    tns_report_spectrum_id: int | None = None
    tns_report_classification_id: int | None = None
    tns_status: str | None = None
    tns_send_after: datetime | None = None
    tns_submission_id: int | None = None
    tns_payload: dict[str, Any] | None = None
    tns_response: dict[str, Any] | None = None
    publish_to_mpc: bool | None = None
    mpc_status: str | None = None
    mpc_submission_id: str | None = None
    mpc_response: dict[str, Any] | None = None
    mpc_payload: dict[str, Any] | None = None
    publish_to_hermes: bool | None = None
    hermes_status: str | None = None
    hermes_response: dict[str, Any] | None = None
    publish_to_trove: bool | None = None
    trove_status: str | None = None
    trove_response: dict[str, Any] | None = None
    trove_payload: dict[str, Any] | None = None
    archival: bool | None = None
    archival_comment: str | None = None
    auto_submission: bool | None = None
    instrument_ids: list[int] | None = None
    stream_ids: list[int] | None = None
    photometry_options: PhotometryOptionsResponse | None = None


class SharingServiceSubmissionsPageResponse(BaseModel):
    """One page of results from a sharing service submissions query."""

    model_config = ConfigDict(extra="forbid", validate_by_name=True)

    sharing_service_id: int | None = None
    submissions: list[SharingServiceSubmissionResponse] = Field(default_factory=list)
    total_matches: int = Field(alias="totalMatches", default=0)
    page_number: int = Field(alias="pageNumber", default=1)
    num_per_page: int = Field(alias="numPerPage", default=100)


class PhotometryOptions(BaseModel):
    """Which photometry a sharing service publishes (upstream ``PHOTOMETRY_OPTIONS``).

    The server fills in every option it knows about, defaulting each to true,
    so a stored value always carries the full set.
    """

    model_config = ConfigDict(extra="forbid")

    first_and_last_detections: bool | None = None
    auto_sharing_allow_archival: bool | None = None


class SharingServicePost(BaseModel):
    """Payload for creating or updating a sharing service."""

    model_config = ConfigDict(extra="forbid", validate_by_name=True)

    name: str
    owner_group_ids: list[int] | None = None
    instrument_ids: list[int] | None = None
    stream_ids: list[int] | None = None
    acknowledgments: str | None = None
    testing: bool | None = None
    photometry_options: PhotometryOptions | None = None
    enable_sharing_with_tns: bool | None = None
    enable_sharing_with_hermes: bool | None = None
    enable_sharing_with_trove: bool | None = None
    enable_sharing_with_mpc: bool | None = None
    tns_bot_name: str | None = None
    tns_bot_id: int | None = None
    tns_reporting_group_id: int | None = None
    tns_altdata: dict[str, Any] | None = Field(default=None, alias="_tns_altdata")
    trove_altdata: dict[str, Any] | None = Field(default=None, alias="_trove_altdata")
    mpc_altdata: dict[str, Any] | None = Field(default=None, alias="_mpc_altdata")
    publish_existing_tns_objects: bool | None = None


class SharingServiceSubmissionPost(BaseModel):
    """Payload for requesting the publication of an object."""

    model_config = ConfigDict(extra="forbid")

    obj_id: str
    sharing_service_id: int
    publishers: str
    remarks: str | None = None
    archival: bool | None = None
    archival_comment: str | None = None
    instrument_ids: list[int] | None = None
    stream_ids: list[int] | None = None
    photometry_options: PhotometryOptions | None = None
    publish_to_tns: bool | None = None
    publish_to_hermes: bool | None = None
    publish_to_trove: bool | None = None


class SharingServicePutBody(BaseModel):
    """Request body for creating or updating a sharing service. On update, only
    the provided fields are changed."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, description="Sharing service name.")
    owner_group_ids: list[int] | str | None = Field(
        default=None,
        description="IDs of the groups that will own the sharing service (used "
        "on creation).",
    )
    instrument_ids: list[int] | str | None = Field(
        default=None,
        description="IDs of the instruments to restrict the photometry to when "
        "publishing.",
    )
    stream_ids: list[int] | str | None = Field(
        default=None,
        description="IDs of the streams to restrict the photometry to when publishing.",
    )
    acknowledgments: str | None = Field(
        default=None, description="Acknowledgments to use for sharing."
    )
    testing: bool | str | None = Field(
        default=None,
        description="If true, nothing will be shared but the request's payload "
        "will be stored.",
    )
    photometry_options: dict[str, Any] | None = Field(
        default=None,
        description="Photometry options to make some data optional or mandatory "
        "for manual and auto-publishing.",
    )
    enable_sharing_with_hermes: bool | None = Field(
        default=None, description="Whether to enable publishing to Hermes or not."
    )
    enable_sharing_with_trove: bool | None = Field(
        default=None, description="Whether to enable publishing to TROVE or not."
    )
    enable_sharing_with_tns: bool | None = Field(
        default=None, description="Whether to enable publishing to TNS or not."
    )
    enable_sharing_with_mpc: bool | None = Field(
        default=None,
        description="Whether to enable submitting moving-object tracks to the MPC or not.",
    )
    tns_bot_name: str | None = Field(default=None, description="Name of the TNS bot.")
    tns_bot_id: int | None = Field(default=None, description="ID of the TNS bot.")
    tns_reporting_group_id: int | None = Field(
        default=None, description="Reporting group ID of the TNS bot."
    )
    tns_altdata: dict | str | None = Field(
        default=None,
        alias="_tns_altdata",
        description="TNS altdata (e.g. the API key), as a JSON object or string.",
    )
    trove_altdata: dict | str | None = Field(
        default=None,
        alias="_trove_altdata",
        description="TROVE altdata (the account username and password), as a "
        "JSON object or string.",
    )
    mpc_altdata: dict | str | None = Field(
        default=None,
        alias="_mpc_altdata",
        description="MPC submission header: observatory_code, observers, "
        "measurers, telescope_name, telescope_design, telescope_aperture, "
        "telescope_detector and an optional ack_email used when the reviewer "
        "has none, as a JSON object or string.",
    )
    publish_existing_tns_objects: bool | str | None = Field(
        default=None,
        description="Whether to publish objects that already exist in TNS but "
        "not reported under this internal name.",
    )


class SharingServicePutResponse(BaseModel):
    """Data payload returned when creating or updating a sharing service."""

    id: int = Field(description="New Sharing Service ID")


class SharingServiceCoauthorPostBody(BaseModel):
    """Request body for adding a coauthor to an external sharing service."""

    model_config = ConfigDict(extra="forbid")

    user_id: int | None = Field(
        default=None,
        description="ID of the user to add as a coauthor, if not specified in the URL",
    )


class SharingServiceCoauthorPostResponse(BaseModel):
    """Data payload returned when adding a coauthor."""

    id: int = Field(description="New SharingServiceCoauthor ID")


class SharingServiceCoauthorPatchBody(BaseModel):
    """Request body for reordering the coauthors of an external sharing service."""

    model_config = ConfigDict(extra="forbid")

    user_ids: list[int] = Field(
        description="IDs of all the coauthors of the sharing service, in the order they should be published"
    )


class SharingServiceGroupPutBody(BaseModel):
    """Request body for adding or editing a group of an external sharing service."""

    model_config = ConfigDict(extra="forbid")

    group_id: int | None = Field(default=None, description="ID of the group to add")
    auto_share_to_tns: bool | str | None = Field(
        default=None, description="Whether to automatically publish to TNS"
    )
    auto_share_classifications_to_tns: bool | str | None = Field(
        default=None,
        description="Whether to automatically report classifications of this "
        "group's sources to TNS",
    )
    auto_share_classifications_delay_hours: int | str | None = Field(
        default=None,
        description="Hours an automatic classification report waits before it is sent",
    )
    auto_share_to_hermes: bool | str | None = Field(
        default=None, description="Whether to automatically publish to Hermes"
    )
    auto_share_to_trove: bool | str | None = Field(
        default=None, description="Whether to automatically publish to TROVE"
    )
    auto_sharing_allow_bots: bool | str | None = Field(
        default=None, description="Whether to allow bots to automatically publish"
    )
    owner: bool | str | None = Field(
        default=None,
        description="Whether this group is the owner of the external sharing service",
    )


class SharingServiceGroupPutResponse(BaseModel):
    """Data payload returned when adding or editing a sharing service group."""

    id: int = Field(description="SharingServiceGroup ID")


class SharingServiceGroupAutoPublisherPostBody(BaseModel):
    """Request body for adding auto_publisher(s) to a SharingServiceGroup."""

    model_config = ConfigDict(extra="forbid")

    user_ids: list[int] | str | None = Field(
        default_factory=list,
        description="An array of user IDs to add as auto_publishers. If a "
        "string is provided, it will be split by commas.",
    )
    user_id: int | None = Field(
        default=None,
        description="ID of the user to add as an auto_publisher, used if "
        "user_ids is empty and no user_id is given in the URL.",
    )


class SharingServiceGroupAutoPublisherPostResponse(BaseModel):
    """Data payload returned when adding auto_publisher(s)."""

    ids: list[int] = Field(
        description="IDs of the new SharingServiceGroupAutoPublishers"
    )


class SharingServiceGroupAutoPublisherDeleteBody(BaseModel):
    """Request body for removing auto_publisher(s) from a SharingServiceGroup."""

    model_config = ConfigDict(extra="forbid")

    user_id: int | None = Field(
        default=None, description="The ID of the User to remove as an auto_publisher"
    )
    user_ids: list[int] | str | None = Field(
        default_factory=list,
        description="The IDs of the Users to remove as auto_publishers, overrides user_id",
    )


class SharingServiceSubmissionGetQuery(BaseModel):
    """Query parameters for retrieving sharing service submissions."""

    model_config = ConfigDict(extra="forbid")

    single_fields: ClassVar[frozenset[str]] = frozenset({"sharing_service_id"})

    sharing_service_id: int | None = Field(
        default=None,
        description=(
            "The ID of the external sharing service to which the submissions "
            "belong. Omitted, a list spans every sharing service you can read."
        ),
    )
    pageNumber: int = Field(
        default=1,
        description="The page number to retrieve, starting at 1",
    )
    numPerPage: int = Field(
        default=100,
        description="The number of results per page, defaults to 100",
    )
    include_payload: bool = Field(
        default=False,
        description="Whether to include the payload in the response",
    )
    include_response: bool = Field(
        default=False,
        description="Whether to include the response in the response",
    )
    objectID: str | None = Field(
        default=None,
        description="The object ID of the submission",
    )


class SharingServiceSubmissionPostBody(BaseModel):
    """Request body for publishing an Obj to TNS or Hermes via a sharing service."""

    model_config = ConfigDict(extra="forbid")

    obj_id: str | None = Field(default=None, description="ID of the object to publish")
    sharing_service_id: int | None = Field(
        default=None,
        description="ID of the external sharing service to use for submission",
    )
    publishers: str | None = Field(
        default="", description="Custom string for publishers"
    )
    remarks: str | None = Field(default="", description="Custom remarks string")
    archival: bool | None = Field(
        default=False, description="Flag to indicate if the source is archival"
    )
    archival_comment: str | None = Field(
        default="",
        description="Comment for archival sources (required if archival is True)",
    )
    instrument_ids: list[int] | None = Field(
        default_factory=list,
        description="List of instrument IDs to associate with the submission",
    )
    stream_ids: list[int] | None = Field(
        default_factory=list,
        description="List of stream IDs to associate with the submission",
    )
    photometry_options: dict[str, Any] | None = Field(
        default_factory=dict, description="Options for photometry processing"
    )
    publish_to_tns: bool | None = Field(
        default=False,
        description="Flag to indicate if the submission should be published to TNS",
    )
    tns_report_type: Literal["at_report", "classification_report"] | None = Field(
        default="at_report",
        description="Which TNS report to file: 'at_report' announces a "
        "discovery, 'classification_report' classifies an object already on "
        "TNS and requires it to have a classification and a spectrum.",
    )
    tns_report_spectrum_id: int | None = Field(
        default=None,
        description="Spectrum to report the classification against. Omit to "
        "use the object's most recent spectrum, preferring a source spectrum.",
    )
    tns_report_classification_id: int | None = Field(
        default=None,
        description="Classification to report. Omit to use the object's most "
        "recent human classification.",
    )
    publish_to_hermes: bool | None = Field(
        default=False,
        description="Flag to indicate if the submission should be published to Hermes",
    )
    publish_to_trove: bool | None = Field(
        default=False,
        description="Flag to indicate if the submission should be published to TROVE",
    )


__all__ = [
    "PhotometryOptions",
    "PhotometryOptionsResponse",
    "SharingServiceAutoPublishersPostResponse",
    "SharingServiceCoauthorPatchBody",
    "SharingServiceCoauthorPostBody",
    "SharingServiceCoauthorPostResponse",
    "SharingServiceCoauthorResponse",
    "SharingServiceGroupAutoPublisherDeleteBody",
    "SharingServiceGroupAutoPublisherPostBody",
    "SharingServiceGroupAutoPublisherPostResponse",
    "SharingServiceGroupAutoPublisherResponse",
    "SharingServiceGroupPutBody",
    "SharingServiceGroupPutResponse",
    "SharingServiceGroupResponse",
    "SharingServicePost",
    "SharingServicePutBody",
    "SharingServicePutResponse",
    "SharingServiceResponse",
    "SharingServiceSubmissionGetQuery",
    "SharingServiceSubmissionPost",
    "SharingServiceSubmissionPostBody",
    "SharingServiceSubmissionResponse",
    "SharingServiceSubmissionsPageResponse",
]


class TNSClassificationsGetQuery(BaseModel):
    """Query parameters for the TNS classifications overview."""

    model_config = ConfigDict(extra="forbid")

    days: int = Field(
        default=30,
        ge=1,
        le=365,
        description="How many days back to look for reports and classifications",
    )


class TNSClassificationReportResponse(BaseModel):
    """A classification report filed to TNS."""

    model_config = ConfigDict(extra="forbid")

    id: int
    created_at: datetime | None = None
    obj_id: str
    tns_name: str | None = None
    sharing_service: str | None = None
    user_id: int | None = None
    auto_submission: bool = False
    tns_status: str | None = None
    tns_submission_id: int | None = None
    classification: str | None = None
    redshift: float | None = None
    instrument: str | None = None
    authors: str | None = None


class TNSClassificationNotReportedResponse(BaseModel):
    """A recent classification that is not on TNS yet, and why."""

    model_config = ConfigDict(extra="forbid")

    obj_id: str
    tns_name: str | None = None
    tns_classification: str | None = None
    classification_id: int
    classification: str
    classified_by: str | None = None
    classified_at: datetime | None = None
    redshift: float | None = None
    spectrum_id: int | None = None
    instrument: str | None = None
    reason_code: Literal[
        "queued",
        "held",
        "failed",
        "no_tns_name",
        "no_spectrum",
        "no_tns_type",
        "missing_credits",
        "manual",
    ]
    reason: str
    tns_send_after: datetime | None = None
    submission_id: int | None = None


class TNSClassificationsResponse(BaseModel):
    """Classification reports sent to TNS, and recent classifications not sent."""

    model_config = ConfigDict(extra="forbid")

    reported: list[TNSClassificationReportResponse] = Field(default_factory=list)
    not_reported: list[TNSClassificationNotReportedResponse] = Field(
        default_factory=list
    )


class TNSValuesGetQuery(BaseModel):
    """Query parameters for the TNS lists of IDs."""

    model_config = ConfigDict(extra="forbid")

    refresh_cache: bool = Field(
        default=False,
        description="Fetch the lists from TNS again instead of using the cached copy",
    )


class TNSValuesResponse(BaseModel):
    """TNS lists of IDs, each mapping a TNS ID to its name."""

    model_config = ConfigDict(extra="forbid")

    groups: dict[str, str] = Field(default_factory=dict)
    instruments: dict[str, str] = Field(default_factory=dict)
    filters: dict[str, str] = Field(default_factory=dict)
    objtypes: dict[str, str] = Field(default_factory=dict)
