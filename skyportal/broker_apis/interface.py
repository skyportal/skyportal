from ..utils.survey import survey_from_object_id
from ._base import _Base


def normalize_module_streams(payload):
    """Store the bare survey token in a custom module's ``streams``.

    The builder posts full stream names ("ZTF Alerts", "ZTF (1, 2)") but filters
    saved modules on the survey token alone, so a module saved verbatim would be
    invisible in the builder that wrote it.
    """
    streams = payload.get("streams")
    if not isinstance(streams, list):
        return payload
    tokens = []
    for stream in streams:
        token = (
            stream.split()[0] if isinstance(stream, str) and stream.split() else stream
        )
        if token not in tokens:
            tokens.append(token)
    return {**payload, "streams": tokens}


def survey_permissions(streams):
    """Map survey -> sorted programids the given Streams grant, read from each
    Stream's altdata ``{collection, selector}`` (``ZTF_alerts``/``[1, 2]`` ->
    ``{"ZTF": [1, 2]}``). Providers scope alert queries to this so a user only
    ever sees the alerts their streams cover.
    """
    permissions: dict = {}
    for stream in streams:
        altdata = stream.altdata or {}
        collection, selector = altdata.get("collection"), altdata.get("selector")
        if not collection or not selector:
            continue
        survey = str(collection).split("_")[0].upper()
        permissions.setdefault(survey, set()).update(int(s) for s in selector)
    return {survey: sorted(programids) for survey, programids in permissions.items()}


def altdata_filter_modules(broker, elements, name=None):
    """Read custom filter modules from a broker's ``altdata`` (the default store).

    Returns the list for ``elements``, or — when ``name`` is given — the single
    matching module, or ``None`` if there is no such module.
    """
    modules = (broker.altdata or {}).get("filter_modules") or {}
    items = modules.get(elements, [])
    if name is None:
        return items
    return next((i for i in items if i.get("name") == name), None)


def collect_found_by(filters, brokers_by_id, obj_id):
    """Build deduplicated ``found_by`` credits for an object across filters.

    Shared by candidate scanning and source detail handlers so both endpoints
    credit every broker consistently.
    """
    credits = []
    seen = set()
    for f in filters:
        if f is None or f.broker_id is None:
            continue
        broker = brokers_by_id.get(f.broker_id)
        if broker is None:
            continue
        credit = broker.broker_class.found_by(broker, f, obj_id)
        if not credit:
            continue
        key = (credit.get("broker"), credit.get("filter"))
        if key in seen:
            continue
        seen.add(key)
        credits.append(credit)
    return credits


class BrokerAPI(_Base):
    """An interface that broker providers must implement.

    A "broker" is an external source of alerts (e.g. BOOM, Fink, Lasair). A provider is a registered class that knows how to talk to one
    broker; a configured instance lives in the ``Broker`` model, which supplies
    per-instance credentials/endpoints via its encrypted ``altdata``.

    Providers override only the operations they support. Every stub below
    raises ``NotImplementedError``; ``implements()`` (in ``_base``) reports which
    were overridden so handlers and the frontend can gate features. Each method
    is a ``staticmethod`` taking the configured ``broker`` (a ``Broker`` model
    instance) plus a DB ``session`` and operation-specific keyword arguments.
    """

    # Safe to run in multiple broker_ingest processes at once? True only for
    # providers that consume via a shared Kafka consumer group (Kafka rebalances
    # partitions across them); False for REST pollers, which would duplicate.
    parallel_ingestion = False

    # ------------------------------------------------------------------ #
    # Interactive operations (skyportal -> broker)                       #
    # ------------------------------------------------------------------ #

    @staticmethod
    def query_alerts(broker, session, **kwargs):
        """Search/list alerts (by object id, candid, or cone search).

        Parameters
        ----------
        broker: skyportal.models.Broker
            The configured broker instance (credentials in ``broker.altdata``).
        session: sqlalchemy.orm.Session
            A database session.
        kwargs: dict
            Query parameters (e.g. ``objectId``, ``candid``, ``ra``, ``dec``,
            ``radius``), plus ``permissions``: the requester's survey ->
            programids scope (see ``survey_permissions``), which handlers always
            inject and providers serving restricted data must honour. ``None``
            means unrestricted; a missing key must grant nothing.

            Optionally ``jd_start`` / ``jd_end``: bound the alert JD, either
            bound alone being valid. Callers matching against a transient event
            need alerts near it in time, and an unbounded cone search returns
            every alert ever recorded at that position. Honouring these is
            best-effort -- a provider whose backend cannot express it may ignore
            them, so callers that require the window must still enforce it on
            the returned alerts.

        Returns
        -------
        list
            A list of alert records (provider-specific dicts).
        """
        raise NotImplementedError

    @staticmethod
    def query_alerts_batch(broker, session, positions, radius, **kwargs):
        """Cone-search alerts around many positions in one request to the broker.

        Parameters
        ----------
        broker: skyportal.models.Broker
            The configured broker instance.
        session: sqlalchemy.orm.Session
            A database session.
        positions: dict
            ``{name: (ra, dec)}``, in degrees.
        radius: float
            Search radius around each position, in ``radius_units``.
        kwargs: dict
            ``radius_units`` (default arcsec), ``survey``, ``jd_start`` /
            ``jd_end`` and ``permissions``, as for ``query_alerts``.

        Returns
        -------
        dict
            ``{name: [alert, ...]}`` with an entry for every position, empty when
            no alert falls within the radius.
        """
        raise NotImplementedError

    @staticmethod
    def query_skymap(broker, session, localization, **kwargs):
        """Search alerts inside a GCN localization skymap.

        Parameters
        ----------
        broker: skyportal.models.Broker
            The configured broker instance.
        session: sqlalchemy.orm.Session
            A database session.
        localization: skyportal.models.Localization
            The loaded localization whose probability map defines the search
            region.
        kwargs: dict
            ``credible_level`` (float in ``(0, 1]``, default ``0.9``),
            ``jd_start`` / ``jd_end``, ``event_jd``, ``graceid``, ``survey``,
            and ``permissions``, as for ``query_alerts``.

        Returns
        -------
        list
            A list of alert records in the standard ``{objectId, candidate,
            prv_candidates}`` shape.
        """
        raise NotImplementedError

    @staticmethod
    def get_alert(broker, alert_id, session, **kwargs):
        """Return one object (``alert_id`` = objectId), with its detection
        history if available."""
        raise NotImplementedError

    @staticmethod
    def get_hosts(broker, object_ids, session, **kwargs):
        """The best host galaxy the broker associated with each object, as
        ``{object_id: host}``, leaving out objects without one."""
        raise NotImplementedError

    @staticmethod
    def object_url(broker, obj_id):
        """Public web URL for ``obj_id`` on this broker, or None if there is none."""
        return None

    @classmethod
    def found_by(cls, broker, filter_row, obj_id):
        """Credit for an object one of this broker's filters passed, as
        ``{broker, filter, url, filter_id, broker_id}`` (with ``url`` None if
        the broker has no public object page)."""
        return {
            "broker": broker.name,
            "filter": filter_row.name,
            "url": cls.object_url(broker, obj_id),
            "filter_id": filter_row.id,
            "broker_id": broker.id,
        }

    @staticmethod
    def get_cutouts(broker, alert_id, session, **kwargs):
        """Return the science/template/difference cutouts for an alert, keyed by
        the candid or the objectId depending on the provider."""
        raise NotImplementedError

    @staticmethod
    def cone_search(broker, ra, dec, radius, session, **kwargs):
        """Cross-match a position against the broker's archival catalogs."""
        raise NotImplementedError

    @staticmethod
    def similar_objects(broker, object_id, session, top_k=10, **kwargs):
        """Nearest neighbors of an object in the broker's embedding space, as
        dicts with ``object_id``, ``score`` and optionally ``jd``,
        ``model_label`` and ``model_probability``, best first. None when the
        object has no embedding."""
        raise NotImplementedError

    # Surveys whose objects similar_objects can search.
    similarity_surveys = ()

    @staticmethod
    def gaia_cone_search(broker, ra, dec, radius_degrees, columns):
        """Gaia DR4 sources within ``radius_degrees`` of a position, as dicts with
        the Gaia ``source_id`` as ``_id`` and the requested ``columns``."""
        raise NotImplementedError

    @classmethod
    async def save_as_source(cls, broker, alert_id, session, user, group_ids, **kwargs):
        """Ingest an object (``alert_id`` = objectId) as an Obj/Source + photometry.

        Default implementation, free to any provider that implements
        ``get_alert``: fetch the object (and cutouts via ``get_cutouts`` if
        available), then hand off to the shared, survey-keyed writer
        (``_save.save_object_as_source``). Override only for a non-standard
        alert shape.

        The survey is inferred from the object id before falling back to the
        broker's ``altdata`` default, which names a single survey: a multi-survey
        broker would otherwise ingest an LSST object's bands as ZTF ones.
        """
        from ._save import save_object_as_source

        kwargs["survey"] = kwargs.get("survey") or survey_from_object_id(
            alert_id, cls.surveys
        )
        data = cls.get_alert(broker, alert_id, session, **kwargs)
        survey = (
            kwargs["survey"]
            or (data.get("survey") if isinstance(data, dict) else None)
            or (broker.altdata or {}).get("survey")
        )
        kwargs["survey"] = survey
        cutouts = None
        candid = None
        if isinstance(data, dict):
            candid = data.get("candid") or (data.get("candidate") or {}).get("candid")
        if candid is not None and cls.implements().get("get_cutouts"):
            try:
                cutouts = cls.get_cutouts(broker, candid, session, **kwargs)
            except Exception:
                cutouts = None
        return await save_object_as_source(
            data, survey, session, user, group_ids, cutouts=cutouts
        )

    @classmethod
    async def get_photometry(cls, broker, alert_id, session, user, **kwargs):
        """Display-only photometry for an object (``alert_id`` = objectId): the
        access-controlled DB photometry merged with photometry fetched on demand
        from the broker, never written to Postgres. Free to any provider that
        implements ``get_alert``; override only for a non-standard alert shape.
        """
        from ._photometry import display_photometry

        return await display_photometry(cls, broker, alert_id, session, user, **kwargs)

    @staticmethod
    def get_filters(broker, session, **kwargs):
        """Retrieve broker-side filter(s) and their status."""
        raise NotImplementedError

    @staticmethod
    def create_filter(broker, session, **kwargs):
        """Create a filter (version) on the broker."""
        raise NotImplementedError

    @staticmethod
    def update_filter(broker, session, **kwargs):
        """Update a filter's state on the broker (active/version/flags)."""
        raise NotImplementedError

    @staticmethod
    def validate_filter(broker, session, **kwargs):
        """Validate a filter version for activation without changing state."""
        raise NotImplementedError

    @staticmethod
    def delete_filter(broker, session, **kwargs):
        """Delete a filter on the broker."""
        raise NotImplementedError

    @staticmethod
    def test_filter(broker, session, **kwargs):
        """Run/preview a filter (count or paginated results)."""
        raise NotImplementedError

    @staticmethod
    def filter_modules(broker, session, **kwargs):
        """Return the pipeline stages/modules the broker's filters support."""
        raise NotImplementedError

    @staticmethod
    def write_filter_module(broker, session, name, elements, payload, insert):
        """Persist one custom filter module (variable/listVariable/switchCase/block).

        Concrete default — not a stub — storing modules broker-scoped in
        ``altdata``; providers owning a separate module store override it. It is
        deliberately left out of ``_base._methods`` so capability gating stays on
        ``filter_modules`` (same pattern as ``save_as_source``).

        Raises ``ValueError`` when updating (``insert=False``) a name that does
        not exist.
        """
        payload = normalize_module_streams(payload)
        altdata = broker.altdata or {}
        modules = altdata.setdefault("filter_modules", {})
        items = modules.setdefault(elements, [])
        existing = next((i for i in items if i.get("name") == name), None)
        if insert:
            item = {"name": name, **payload}
            if existing is not None:
                items[items.index(existing)] = item
            else:
                items.append(item)
        elif existing is None:
            raise ValueError(f"No {elements} named '{name}'.")
        else:
            existing.update(payload)
        # Round-trip the whole altdata (credentials preserved, never exposed);
        # only the filter_modules sub-key is mutated.
        broker.altdata = altdata
        session.commit()

    # ------------------------------------------------------------------ #
    # Ingestion (broker -> skyportal). Implemented in a later stage on    #
    # top of the shared ETL helpers; declared here to keep the contract   #
    # unified.                                                            #
    # ------------------------------------------------------------------ #

    @staticmethod
    def run_ingestion(broker, stop=None, **kwargs):
        """Run the long-lived ingestion loop for this broker (consumer/poller).

        The broker_ingest service calls it as ``run_ingestion(broker, stop=stop)``
        and stops a broker by setting ``stop`` (an asyncio.Event), so the loop
        must return once it is set.
        """
        raise NotImplementedError

    @staticmethod
    async def run_backfill(broker, filter_row, token=None, stop=None, **kwargs):
        """Ingest once whatever the broker already holds for one filter.

        Where run_ingestion follows a live stream, this reaches back into the
        broker's own store for what the stream no longer carries. The
        broker_backfill service calls it for providers that set
        ``supports_backfill``. Returns (ingested, failed, found).
        """
        raise NotImplementedError

    @staticmethod
    def backfill_query(filter_row):
        """The query a backfill of this filter runs, or None when it holds none."""
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # Configuration / UI                                                  #
    # ------------------------------------------------------------------ #

    @staticmethod
    def validate_config(altdata):
        """Validate a broker instance's ``altdata`` (credentials/endpoints)."""
        raise NotImplementedError

    @staticmethod
    def test_connection(broker):
        """Reach the broker with its stored credentials, raising on failure.
        Implemented by providers that need credentials; skyportal runs it before
        activating a broker."""
        raise NotImplementedError

    # jsonschema for the "configure this broker" frontend form (react-jsonschema-form).
    # Contains the fields stored (encrypted) in ``Broker.altdata``.
    form_json_schema_config = None

    # ui-schema overrides for the config form.
    ui_json_schema = None

    # mapping of jsonschema property names to display labels on the frontend.
    alias_lookup = {}

    # surveys this broker serves (e.g. ["ZTF", "LSST"]); advertised to the frontend.
    surveys = []

    # how this broker models filters, so the frontend can pick an editor:
    #   "pipeline" (BOOM: server-side aggregation stages, versioned)
    #   "query"    (Lasair: a SQL-style query)
    #   "tags"     (Fink: select from a fixed menu of topics/classifications)
    #   "none"     (no custom filtering)
    filter_kind = "none"

    # whether cone_search returns reference/cross-match catalogs (Gaia/PS1/AllWISE,
    # ...) keyed by catalog name — i.e. usable for the source-page centroid
    # cross-match overlay. Providers whose cone_search returns their own alert
    # objects (Lasair, Fink) leave this False so the overlay doesn't query them.
    cross_match_catalogs = False

    # False where get_alert is too slow or too costly to run on every page view.
    photometry_passthrough = True

    # whether run_backfill is implemented, so the frontend only offers it where
    # the broker can reach past what its stream still retains.
    supports_backfill = False

    # whether ingestion reads ``stream_epoch``, so a replay restarts the stream.
    supports_replay = False

    # Dialect ``test_filter`` expects its ``pipeline`` in, or None if it takes no
    # pipeline at all. A provider backed by SQL (Lasair) silently ignores a Mongo
    # pipeline and runs an unconstrained query instead of erroring, so callers
    # that build one must check this rather than the test_filter capability.
    filter_pipeline = None
