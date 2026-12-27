"""Response models for ``/api/brokers``."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, model_validator

from skyportal_py_models.streams import StreamResponse

#: How a provider models filters, so a client can pick an editor.
BrokerFilterKind = Literal["pipeline", "query", "tags", "none"]


class BrokerCapabilitiesResponse(BaseModel):
    """What a broker's provider class implements (see ``implements()``)."""

    model_config = ConfigDict(extra="forbid")

    query_alerts: bool | None = None
    query_alerts_batch: bool | None = None
    get_alert: bool | None = None
    get_hosts: bool | None = None
    get_cutouts: bool | None = None
    cone_search: bool | None = None
    gaia_cone_search: bool | None = None
    get_filters: bool | None = None
    create_filter: bool | None = None
    update_filter: bool | None = None
    delete_filter: bool | None = None
    test_filter: bool | None = None
    validate_filter: bool | None = None
    filter_modules: bool | None = None
    run_ingestion: bool | None = None
    validate_config: bool | None = None
    test_connection: bool | None = None
    save_as_source: bool | None = None
    get_photometry: bool | None = None
    similar_objects: bool | None = None
    # Data-semantics flags rather than methods: whether ``cone_search``
    # returns reference catalogs, and the dialect ``test_filter`` expects its
    # pipeline in (``None`` when the provider takes no pipeline at all).
    cross_match_catalogs: bool | None = None
    backfill: bool | None = None
    replay: bool | None = None
    filter_pipeline: str | None = None


class BrokerResponse(BaseModel):
    """A configured connection to an external alert broker.

    ``broker_to_dict`` hand-builds this payload rather than calling
    ``to_dict()``, so ``created_at``/``modified`` are never returned even though
    the row carries them. ``altdata`` is only present for system admins, with
    the provider's secret config fields stripped out and reported by path in
    ``secrets_set``.
    """

    model_config = ConfigDict(extra="forbid")

    id: int
    name: str | None = None
    acknowledgment: str | None = None
    broker_classname: (
        Literal[
            "GENERICBROKER",
            "LASAIRBROKER",
            "BABAMULBROKER",
            "BOOMBROKER",
            "FINKBROKER",
            "ALERCEBROKER",
            "ANTARESBROKER",
            "PITTGOOGLEBROKER",
            "AMPELBROKER",
        ]
        | None
    ) = None
    active: bool | None = None
    ingest: bool | None = None
    default_alert_search: bool | None = None
    default_crossmatch: bool | None = None
    default_photometry: bool | None = None
    capabilities: BrokerCapabilitiesResponse | None = None
    surveys: list[str] = Field(default_factory=list)
    filter_kind: BrokerFilterKind | None = None
    # Free-form per-instance provider configuration (endpoints, credentials).
    altdata: dict[str, Any] | None = None
    secrets_set: list[str] = Field(default_factory=list)


class BrokerPostResponse(BaseModel):
    """Result of registering a broker."""

    model_config = ConfigDict(extra="forbid")

    id: int


class BrokerAlertSaveResponse(BaseModel):
    """Result of saving a broker alert as a source."""

    model_config = ConfigDict(extra="forbid")

    id: str


class BrokerCredentialResponse(BaseModel):
    """A user's stored credentials for a broker.

    Hand-built, so ``created_at``/``modified`` are never returned. The secret
    config fields are reported by name only in ``secrets_set``; their values
    are stripped from ``credentials``. The whole payload is ``null`` when the
    caller has no stored row.
    """

    model_config = ConfigDict(extra="forbid")

    id: int
    broker_id: int
    topics: list[str] = Field(default_factory=list)
    # Topic name -> the skyportal filter IDs fed from it.
    topic_filter_ids: dict[str, list[int]] = Field(default_factory=dict)
    # Topic name -> what ingestion last saw of it; absent until something is
    # consumed from that topic.
    topic_status: dict[str, Any] = Field(default_factory=dict)
    stream_epoch: int = Field(
        default=0,
        description="Suffixes the consumer group; a higher value replays the "
        "stream from its earliest retained offset.",
    )
    credentials: dict[str, Any] = Field(default_factory=dict)
    secrets_set: list[str] = Field(default_factory=list)


class BrokerCredentialTopicsResponse(BaseModel):
    """The topics the broker offers the caller's credentials."""

    model_config = ConfigDict(extra="forbid")

    topics: list[str] = Field(default_factory=list)


class BrokerCredentialPutResponse(BaseModel):
    """Result of storing broker credentials."""

    model_config = ConfigDict(extra="forbid")

    id: int


class BrokerFilterValidationResponse(BaseModel):
    """Verdict of a broker filter version validation."""

    model_config = ConfigDict(extra="forbid")

    fid: str | int | None = None
    passed: bool | None = None
    message: str | None = None


class BrokerFilterVersionResponse(BaseModel):
    """One editable version of a broker filter, as stored on the filter row."""

    model_config = ConfigDict(extra="forbid")

    fid: str | int | None = None
    # The version tree the broker's own filter language defines; skyportal
    # stores it verbatim, so its shape is the provider's, not skyportal's.
    version: Any = None


class BrokerFilterResponse(BaseModel):
    """A skyportal ``Filter`` as listed by the broker endpoints.

    The handlers hand-build this payload, so it carries a strict subset of the
    ``Filter`` columns and never ``created_at``/``modified``. ``altdata`` stays
    free-form: it holds the broker-side ids and the compiled native filter,
    whose shape the broker defines.
    """

    model_config = ConfigDict(extra="forbid")

    id: int
    name: str | None = None
    group_id: int | None = None
    stream_id: int | None = None
    broker_id: int | None = None
    autosave: bool | None = None
    altdata: dict[str, Any] | None = None
    active: bool | None = None


class BrokerFilterDetailResponse(BaseModel):
    """A broker filter enriched with its broker-side versions and state.

    ``stream`` is trimmed by the handler to the stream's ``id`` and ``name``.
    ``fv`` comes straight back from the broker, so its entries are shaped by
    the provider rather than by skyportal. The ``fv``/``active_fid``/
    ``active``/``filters`` block is dropped entirely when the broker is
    unreachable or the filter has no broker-side counterpart.
    """

    model_config = ConfigDict(extra="forbid")

    id: int
    name: str | None = None
    group_id: int | None = None
    broker_id: int | None = None
    autosave: bool | None = None
    stream: StreamResponse | None = None
    altdata: dict[str, Any] | None = None
    fv: list[dict[str, Any]] | None = None
    active_fid: str | int | None = None
    active: bool | None = None
    filters: list[BrokerFilterVersionResponse] | None = None


class BrokerFilterPostResponse(BaseModel):
    """Result of creating a broker filter version."""

    model_config = ConfigDict(extra="forbid")

    id: int
    altdata: dict[str, Any] | None = None
    autosave: bool | None = None


class BrokerFiltersPageResponse(BaseModel):
    """One page of results from the broker filter catalog."""

    model_config = ConfigDict(extra="forbid", validate_by_name=True)

    filters: list[BrokerFilterResponse] = Field(default_factory=list)
    total_matches: int = Field(alias="totalMatches", default=0)


class BrokerFilterAttachResponse(BaseModel):
    """Result of attaching a filter to a broker."""

    model_config = ConfigDict(extra="forbid")

    id: int
    broker_id: int | None = None


#: The registered ``BrokerAPI`` provider classes (upstream ``BROKERS``).
BrokerClassname = Literal[
    "GENERICBROKER",
    "LASAIRBROKER",
    "BABAMULBROKER",
    "BOOMBROKER",
    "FINKBROKER",
    "ALERCEBROKER",
    "ANTARESBROKER",
    "PITTGOOGLEBROKER",
    "AMPELBROKER",
]


class BrokerPost(BaseModel):
    """Payload for registering a broker."""

    model_config = ConfigDict(extra="forbid")

    name: str
    broker_classname: BrokerClassname
    altdata: dict[str, Any] | None = None
    active: bool | None = None
    ingest: bool | None = None
    default_alert_search: bool | None = None
    default_crossmatch: bool | None = None
    default_photometry: bool | None = None


class BrokerFilterQuery(BaseModel):
    """A saved query for a broker whose ``filter_kind`` is ``"query"``."""

    model_config = ConfigDict(extra="forbid")

    selected: str
    tables: str
    conditions: str | None = None


# Custom filter-module element types; the store is provider-owned.
_FILTER_MODULE_ELEMENTS = ("variables", "listVariables", "switchCases", "blocks")


DEFAULT_FILTERS_PER_PAGE = 25


MAX_FILTERS_PER_PAGE = 100


class BrokerPostBody(BaseModel):
    """Request body for creating a broker."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, description="Name of the broker connection.")
    broker_classname: str | None = Field(
        default=None, description="A registered BrokerAPI provider class name."
    )
    altdata: dict[str, Any] = Field(
        default_factory=dict,
        description="Endpoints/credentials for this broker instance.",
    )
    active: bool = Field(
        default=True, description="Whether the broker connection is active."
    )
    ingest: bool = Field(
        default=False,
        description="Have the ingestion service consume this broker's stream.",
    )
    default_alert_search: bool = Field(
        default=False,
        description="Make this the broker the source page searches alerts on.",
    )
    default_crossmatch: bool = Field(
        default=False, description="Make this the broker cross-matches are run against."
    )
    default_photometry: bool = Field(
        default=False,
        description="Make this the broker serving the source page's photometry.",
    )
    acknowledgment: str | None = Field(
        default=None,
        description="Acknowledgment sentence for papers citing this broker.",
    )


class BrokerPatchBody(BaseModel):
    """Request body for updating a broker."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, description="Name of the broker connection.")
    acknowledgment: str | None = Field(
        default=None,
        description="Acknowledgment sentence for papers citing this broker.",
    )
    active: bool | None = Field(
        default=None, description="Whether the broker connection is active."
    )
    ingest: bool | None = Field(
        default=None,
        description="Have the ingestion service consume this broker's stream.",
    )
    altdata: dict[str, Any] | None = Field(
        default=None, description="Endpoints/credentials for this broker instance."
    )
    default_alert_search: bool | None = Field(
        default=None,
        description="Make this the broker the source page searches alerts on.",
    )
    default_crossmatch: bool | None = Field(
        default=None, description="Make this the broker cross-matches are run against."
    )
    default_photometry: bool | None = Field(
        default=None,
        description="Make this the broker serving the source page's photometry.",
    )


class BrokerSaveBody(BaseModel):
    """Request body for saving a broker alert as a source."""

    model_config = ConfigDict(extra="forbid")

    group_ids: list[int] | None = Field(
        default=None, description="Group IDs the saved source should belong to."
    )


class BrokerCredentialBody(BaseModel):
    """A user's own credentials for a broker. ``credentials`` holds whatever the
    provider's ``user_credential_schema`` declares."""

    model_config = ConfigDict(extra="forbid")

    credentials: dict[str, Any] | None = Field(
        default=None, description="Values for the provider's credential fields."
    )
    replace_credentials: bool = Field(
        default=False,
        description=(
            "Overwrite all stored credentials. When false, only the fields sent "
            "are updated, so a client that never receives secrets can still edit "
            "the rest."
        ),
    )
    topics: list[str] | None = Field(
        default=None,
        description="Stream topics this account can read (e.g. private filters).",
    )
    topic_filter_ids: dict[str, list[int]] | None = Field(
        default=None,
        description="Maps a topic to the skyportal Filter ids to route it to.",
    )


class BrokerFilterTestBody(RootModel[dict[str, Any]]):
    """Filter parameters specific to the broker's filter_kind, passed through to
    the provider (e.g. Lasair's selected/tables/conditions, BOOM's pipeline)."""


class BrokerFilterValidateBody(BaseModel):
    """Request body for validating a broker filter version for activation."""

    model_config = ConfigDict(extra="forbid")

    # BOOM issues string fids; Lasair-style numeric ones are also accepted.
    fid: int | str | None = Field(
        default=None, description="Filter version id (fid) to validate."
    )


class BrokerFilterModuleWriteBody(BaseModel):
    """Request body for creating/updating a broker custom filter module."""

    model_config = ConfigDict(extra="forbid")

    elements: str | None = Field(
        default=None,
        description="Custom filter-module element type "
        "(one of variables/listVariables/switchCases/blocks).",
    )
    data: dict[str, Any] | None = Field(
        default=None, description="The module payload to store."
    )


class BrokerFiltersPostBody(BaseModel):
    """Request body for creating a broker filter version."""

    model_config = ConfigDict(extra="forbid")

    query: dict[str, Any] | None = Field(
        default=None,
        description="Query-kind (e.g. Lasair) filter with selected/tables/conditions.",
    )
    altdata: list[Any] | None = Field(
        default=None,
        description="Compiled native filter forwarded to the broker, as an "
        "aggregation pipeline: a list of stages, not a mapping.",
    )
    filters: Any = Field(
        default=None,
        description="Editable version tree stored alongside the broker filter id.",
    )
    name: str | None = Field(
        default=None,
        description="Filter name (informational; the skyportal Filter name is "
        "used server-side).",
    )
    autosave: bool | None = Field(
        default=None,
        description="Whether candidates passing the filter are auto-saved as sources.",
    )
    comment: str | None = Field(
        default=None,
        description="Why this version was made, shown in the filter's version history.",
    )
    set_as_active: bool = Field(
        default=False,
        description="Make the new version the active one. On an active filter, "
        "the switch happens once that version passes validation, and the "
        "current version keeps running until then.",
    )


class BrokerFiltersPatchBody(BaseModel):
    """Request body for updating a broker filter."""

    model_config = ConfigDict(extra="forbid")

    active: bool | None = Field(
        default=None, description="Whether the selected filter version is active."
    )
    active_fid: int | str | None = Field(
        default=None, description="Filter version id (fid) to activate."
    )
    previous_active_fid: int | str | None = Field(
        default=None,
        description="Active version before this change, as the client last saw "
        "it. Read from the broker when omitted.",
    )
    previous_active: bool | None = Field(
        default=None,
        description="Whether the filter was active before this change, as the "
        "client last saw it. Read from the broker when omitted.",
    )
    autoAnnotate: bool | None = Field(
        default=None, description="Whether to auto-annotate on filter passage."
    )
    autoSave: bool | None = Field(
        default=None, description="Whether to auto-save on filter passage."
    )
    autoFollowup: bool | None = Field(
        default=None, description="Whether to auto-trigger followup on filter passage."
    )
    movingObjects: bool | None = Field(
        default=None,
        description="Whether the scanning page opens on the moving objects view "
        "for this filter.",
    )
    autoSaveIgnoreGroupIds: list[int] | None = Field(
        default=None,
        description="Groups whose members are not auto-saved (e.g. junk).",
    )
    autoSaveIgnoreRadius: float | str | None = Field(
        default=None,
        description="Skip auto-save if a junk-group source lies within this "
        "many arcsec. Null or empty string clears it.",
    )
    autoSaveSaverId: int | str | None = Field(
        default=None,
        description="User the auto-saves are attributed to; must be a member "
        "of the filter's group. Null or empty string clears it.",
    )
    autoSaveComment: str | None = Field(
        default=None,
        description="Comment posted on each auto-save. Null or empty string clears it.",
    )
    autoFollowupDefaultId: int | str | None = Field(
        default=None,
        description="DefaultFollowupRequest the filter's auto-followup uses. "
        "Null or empty string clears it.",
    )
    fid: str | None = Field(
        default=None, description="Filter version (fid) that `comment` applies to."
    )
    comment: str | None = Field(
        default=None,
        description="Comment on version `fid`, shown in the filter's version "
        "history. Null or empty string clears it.",
    )


class BrokerFilterAttachBody(BaseModel):
    """Request body for attaching a filter to a broker."""

    model_config = ConfigDict(extra="forbid")

    broker_id: int = Field(description="ID of the broker to attach the filter to.")


class BrokerFilterBackfillBody(BaseModel):
    """Request body for backfilling a filter from a broker's own store."""

    model_config = ConfigDict(extra="forbid")

    limit: int | None = Field(
        default=None,
        description="Objects to pull at most. Defaults to the instance's "
        "`brokers.backfill.limit`, which also caps this.",
    )


class BrokerCredentialReplayResponse(BaseModel):
    """The replay epoch a stream will next be consumed under."""

    model_config = ConfigDict(extra="forbid")

    stream_epoch: int = Field(
        description="Suffixes the consumer group, so a higher value reads the "
        "stream from its earliest retained offset."
    )
    scope: Literal["user", "broker"] = Field(
        description="Whose stream was reset: the caller's own account, or the "
        "broker's shared one."
    )


MAX_ALERT_SEARCH_RADIUS_ARCSEC = 3600.0


class BrokerAlertsGetQuery(BaseModel):
    """Query parameters for searching a broker's alerts. Provider-specific ones
    (e.g. Lasair's requestType) pass through to the provider."""

    model_config = ConfigDict(extra="allow")

    objectId: str | None = Field(default=None, description="Survey object id.")
    candid: str | None = Field(default=None, description="Id of a single alert.")
    designation: str | None = Field(
        default=None,
        description="Solar system object designation, as the survey writes it (e.g. 6993, 10P).",
    )
    ra: float | None = Field(default=None, description="RA in degrees.")
    dec: float | None = Field(default=None, description="Declination in degrees.")
    radius: float | None = Field(
        default=None,
        description=f"Search radius, at most {MAX_ALERT_SEARCH_RADIUS_ARCSEC:g} arcsec.",
    )
    radius_units: Literal["deg", "arcmin", "arcsec"] | None = Field(
        default=None, description="Units of `radius`. Defaults to arcsec."
    )
    jd_start: float | None = Field(default=None, description="Earliest alert JD.")
    jd_end: float | None = Field(default=None, description="Latest alert JD.")
    survey: str | None = Field(default=None, description="Survey to query.")
    dateobs: str | None = Field(
        default=None,
        description=(
            "GCN event dateobs whose localization skymap bounds the search "
            "(for brokers supporting query_skymap), instead of an object or a "
            "position. Without jd_start and jd_end it covers 1 day before to 6 "
            "days after the event."
        ),
    )
    localization_name: str | None = Field(
        default=None,
        description=(
            "Specific localization name for `dateobs`; defaults to the newest "
            "localization."
        ),
    )
    credible_level: float | None = Field(
        default=None,
        gt=0,
        le=100,
        description=(
            "Credible region for skymap search: fraction in (0, 1] or "
            "percentage in (1, 100] (default 0.9)."
        ),
    )

    @model_validator(mode="after")
    def _check_radius(self):
        if (
            self.radius is not None
            and self.radius * _ARCSEC_PER_UNIT[self.radius_units or "arcsec"]
            > MAX_ALERT_SEARCH_RADIUS_ARCSEC
        ):
            raise ValueError(
                f"radius must be at most {MAX_ALERT_SEARCH_RADIUS_ARCSEC:g} arcsec."
            )
        return self

    @model_validator(mode="after")
    def _check_skymap(self):
        if self.dateobs is not None and any(
            value is not None
            for value in (self.objectId, self.candid, self.designation, self.ra)
        ):
            raise ValueError("Give dateobs or an object or position, not both.")
        return self


#: Positions one multi-position alert search may carry.
MAX_ALERT_POSITIONS = 100
#: Largest radius of a multi-position alert search, in arcseconds.
MAX_ALERT_POSITIONS_RADIUS_ARCSEC = 60.0
_ARCSEC_PER_UNIT = {"deg": 3600.0, "arcmin": 60.0, "arcsec": 1.0}


class BrokerAlertPosition(BaseModel):
    """One named position of a multi-position alert search."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        min_length=1, description="Key the position's alerts are returned under."
    )
    ra: float = Field(ge=0, lt=360, description="RA in degrees.")
    dec: float = Field(ge=-90, le=90, description="Declination in degrees.")


class BrokerAlertsPostBody(BaseModel):
    """Request body for searching a broker's alerts around many positions."""

    model_config = ConfigDict(extra="forbid")

    positions: list[BrokerAlertPosition] = Field(
        min_length=1,
        max_length=MAX_ALERT_POSITIONS,
        description=f"Up to {MAX_ALERT_POSITIONS} positions with unique names.",
    )
    radius: float = Field(
        gt=0,
        description=(
            "Search radius around each position, at most "
            f"{MAX_ALERT_POSITIONS_RADIUS_ARCSEC:g} arcsec."
        ),
    )
    radius_units: Literal["deg", "arcmin", "arcsec"] = Field(
        default="arcsec", description="Units of `radius`. Defaults to arcsec."
    )
    jd_start: float | None = Field(default=None, description="Earliest alert JD.")
    jd_end: float | None = Field(default=None, description="Latest alert JD.")
    survey: str | None = Field(default=None, description="Survey to query.")

    @model_validator(mode="after")
    def _check_positions(self):
        names = [p.name for p in self.positions]
        if len(set(names)) != len(names):
            raise ValueError("Position names must be unique.")
        if (
            self.radius * _ARCSEC_PER_UNIT[self.radius_units]
            > MAX_ALERT_POSITIONS_RADIUS_ARCSEC
        ):
            raise ValueError(
                f"radius must be at most {MAX_ALERT_POSITIONS_RADIUS_ARCSEC:g} arcsec."
            )
        return self


class BrokerConeSearchGetQuery(BaseModel):
    """Query parameters for a broker cone search."""

    model_config = ConfigDict(extra="forbid")

    ra: float = Field(description="RA in degrees (0 <= ra < 360).")
    dec: float = Field(description="Declination in degrees (-90 <= dec <= 90).")
    radius: float = Field(description="Search radius, in `radius_units`.")
    radius_units: Literal["deg", "arcmin", "arcsec"] = Field(
        default="arcsec",
        description="Units of `radius`. Defaults to arcsec.",
    )

    include_catalog_status: bool = Field(
        default=False,
        description="Include catalog coverage and up to five ranked matches per reference catalog.",
    )


class BrokerPhotometryGetQuery(BaseModel):
    """Query parameters for displaying an object's photometry via a broker."""

    model_config = ConfigDict(extra="forbid")

    survey: str | None = Field(
        default=None,
        description="Survey the photometry is fetched for.",
    )
    format: Literal["mag", "flux", "both"] = Field(
        default="mag", description="Photometry format."
    )
    magsys: Literal["jla1", "ab", "vega", "bd17", "csp", "ab-b12"] = Field(
        default="ab", description="Magnitude system."
    )
    includeSuperObjsPhotometry: bool = Field(
        default=False,
        description="Also serve the objs sharing a SuperObj with this one.",
    )
    includeOwnerInfo: bool = Field(
        default=False, description="Include each saved point's owner."
    )
    includeStreamInfo: bool = Field(
        default=False, description="Include each saved point's streams."
    )
    includeValidationInfo: bool = Field(
        default=False, description="Include each saved point's validations."
    )
    includeAnnotationInfo: bool = Field(
        default=False, description="Include each saved point's annotations."
    )
    includeExtinction: bool = Field(
        default=False,
        description="Include Galactic extinction and extinction-corrected values.",
    )


class BrokerHostsGetQuery(BaseModel):
    """Query parameters for reading the host galaxies of objects."""

    model_config = ConfigDict(extra="forbid")

    objectIds: str = Field(description="Comma-separated object ids.")


class BrokerFilterModulesGetQuery(BaseModel):
    """Query parameters for reading a broker's filter-building vocabulary."""

    model_config = ConfigDict(extra="forbid")

    survey: str | None = Field(
        default=None,
        description="Survey whose filter modules to return.",
    )
    elements: Literal["schema", *_FILTER_MODULE_ELEMENTS] = Field(
        default="schema",
        description="Element type to return. Defaults to the alert schema.",
    )


class BrokerFilterCatalogGetQuery(BaseModel):
    """Query parameters for listing filters and their broker."""

    model_config = ConfigDict(extra="forbid")

    pageNumber: int = Field(
        default=1,
        description="Page number for paginated query results. Defaults to 1.",
    )
    numPerPage: int = Field(
        default=DEFAULT_FILTERS_PER_PAGE,
        description=(
            f"Number of filters to return per paginated request. Defaults to "
            f"{DEFAULT_FILTERS_PER_PAGE}. Capped at {MAX_FILTERS_PER_PAGE}."
        ),
    )
    name: str | None = Field(
        default=None,
        description="Case-insensitive substring of the filter name.",
    )
    groupID: int | None = Field(default=None, description="Filter by group ID.")
    streamID: int | None = Field(default=None, description="Filter by stream ID.")
    # not an int: the handler also accepts the literal "none" for unattached filters
    brokerID: str | None = Field(
        default=None,
        description='A broker id, or "none" for filters attached to no broker.',
    )
    sortBy: Literal["name", "active"] = Field(
        default="name",
        description=(
            "Field to sort by. Options are 'name' (default) or 'active' (the "
            "broker-side state, filters the broker can't report last)."
        ),
    )
    sortOrder: Literal["asc", "desc"] = Field(
        default="asc",
        description="Sort order - 'asc' for ascending (default) or 'desc' for descending.",
    )


__all__ = [
    "BrokerAlertPosition",
    "BrokerAlertSaveResponse",
    "BrokerAlertsGetQuery",
    "BrokerAlertsPostBody",
    "BrokerCapabilitiesResponse",
    "BrokerClassname",
    "BrokerConeSearchGetQuery",
    "BrokerCredentialBody",
    "BrokerCredentialPutResponse",
    "BrokerCredentialResponse",
    "BrokerCredentialReplayResponse",
    "BrokerCredentialTopicsResponse",
    "BrokerFilterAttachBody",
    "BrokerFilterAttachResponse",
    "BrokerFilterBackfillBody",
    "BrokerFilterCatalogGetQuery",
    "BrokerFilterDetailResponse",
    "BrokerFilterKind",
    "BrokerFilterModuleWriteBody",
    "BrokerFilterModulesGetQuery",
    "BrokerFilterPostResponse",
    "BrokerFilterQuery",
    "BrokerFilterResponse",
    "BrokerFilterTestBody",
    "BrokerFilterValidateBody",
    "BrokerFilterValidationResponse",
    "BrokerFilterVersionResponse",
    "BrokerFiltersPageResponse",
    "BrokerFiltersPatchBody",
    "BrokerFiltersPostBody",
    "BrokerPatchBody",
    "BrokerPhotometryGetQuery",
    "BrokerPost",
    "BrokerPostBody",
    "BrokerPostResponse",
    "BrokerResponse",
    "BrokerSaveBody",
    "DEFAULT_FILTERS_PER_PAGE",
    "MAX_ALERT_POSITIONS",
    "MAX_ALERT_POSITIONS_RADIUS_ARCSEC",
    "MAX_ALERT_SEARCH_RADIUS_ARCSEC",
    "MAX_FILTERS_PER_PAGE",
]
