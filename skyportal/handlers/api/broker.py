import copy
import datetime
from typing import Annotated, Any

import arrow
import requests
import sqlalchemy as sa
from astropy.time import Time
from pydantic import Field
from skyportal_py_models.brokers import (
    _FILTER_MODULE_ELEMENTS,
    MAX_FILTERS_PER_PAGE,
    BrokerAlertsGetQuery,
    BrokerAlertsPostBody,
    BrokerConeSearchGetQuery,
    BrokerCredentialBody,
    BrokerFilterAttachBody,
    BrokerFilterBackfillBody,
    BrokerFilterCatalogGetQuery,
    BrokerFilterModulesGetQuery,
    BrokerFilterModuleWriteBody,
    BrokerFiltersPatchBody,
    BrokerFiltersPostBody,
    BrokerFilterTestBody,
    BrokerFilterValidateBody,
    BrokerHostsGetQuery,
    BrokerPatchBody,
    BrokerPhotometryGetQuery,
    BrokerPostBody,
    BrokerSaveBody,
)
from sqlalchemy.orm import joinedload, undefer
from sqlalchemy.orm.attributes import flag_modified
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.env import load_env
from baselayer.app.models import new_session
from baselayer.log import make_log

from ...broker_apis._kafka import next_stream_epoch
from ...broker_apis._photometry import db_photometry_points, super_obj_obj_ids
from ...broker_apis.interface import survey_permissions
from ...enum_types import ALLOWED_BROKER_CLASSNAMES
from ...models import (
    Broker,
    BrokerCredential,
    Filter,
    GcnEvent,
    GroupUser,
    Instrument,
    Localization,
    Obj,
    Photometry,
    Stream,
)
from ...utils.broker_backfill import enqueue_backfill
from ...utils.calculations import separation_arcsec
from ...utils.gcn_crossmatch import (
    _event_graceid,
    crossmatch_enabled,
    requeue_crossmatch_for_filter,
)
from ...utils.survey import survey_from_instrument
from ..base import BaseHandler
from .filter import delete_filter_on_broker

_, cfg = load_env()
log = make_log("api/broker")

MAX_FILTER_ACTIVATIONS = 100

AlertId = Annotated[
    str,
    Field(
        description="Identifier the provider keys cutouts on: the candid for "
        "BOOM and Babamul, the objectId for ALeRCE, ANTARES, Fink and Lasair."
    ),
]
ObjectId = Annotated[
    str,
    Field(description="Survey object identifier, e.g. a ZTF objectId."),
]


def alert_permissions(user, session):
    """The requester's survey -> programids scope for alert queries, derived from
    the streams they can access. ``None`` means unrestricted (system admins).

    Handlers must always pass the result down to the provider: a provider that
    receives no scope denies everything.
    """
    if user.is_system_admin:
        return None
    return survey_permissions(session.scalars(Stream.select(user)).all())


async def alert_permissions_async(user, session):
    """``alert_permissions`` for the async handlers."""
    if user.is_system_admin:
        return None
    return survey_permissions((await session.scalars(Stream.select(user))).all())


def own_credential(session, broker_id, user_id):
    return session.scalar(
        sa.select(BrokerCredential).where(
            BrokerCredential.broker_id == broker_id,
            BrokerCredential.user_id == user_id,
        )
    )


def own_upstream_token(session, broker, user_id):
    """``{"token": ...}`` for a broker whose upstream accounts are personal, so a
    user's calls never run on the broker's shared account; ``{}`` for others."""
    if broker.broker_class.user_credential_schema is None:
        return {}
    row = own_credential(session, broker.id, user_id)
    token = row.altdata.get("token") if row is not None else None
    if not token:
        raise ValueError(
            f"Add your own {broker.name} API token on the broker's page first."
        )
    return {"token": token}


def strip_secrets(altdata, paths):
    """Drop the given dotted paths from a copy of ``altdata``."""
    data = copy.deepcopy(altdata or {})
    for path in paths:
        *parents, leaf = path.split(".")
        node = data
        for parent in parents:
            node = node.get(parent) if isinstance(node, dict) else None
        if isinstance(node, dict):
            node.pop(leaf, None)
    return data


def secrets_set(altdata, paths):
    """The given dotted paths that hold a non-empty value in ``altdata``."""
    found = []
    for path in paths:
        node = altdata or {}
        for key in path.split("."):
            node = node.get(key) if isinstance(node, dict) else None
        if node:
            found.append(path)
    return found


def merge_altdata(stored, incoming):
    """Overlay ``incoming`` on ``stored``; blank values keep what is stored.

    A client that never receives credentials
    can still edit the rest of the config without wiping them.
    """
    merged = dict(stored or {})
    for key, value in (incoming or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_altdata(merged[key], value)
        elif value is None or (isinstance(value, str) and not value.strip()):
            continue
        else:
            merged[key] = value
    return merged


DEFAULT_FIELDS = {
    "default_alert_search": "query_alerts",
    "default_crossmatch": "cross_match_catalogs",
    "default_photometry": "get_photometry",
}


async def get_gaia_broker(session):
    broker = await session.scalar(
        sa.select(Broker).where(
            Broker.active.is_(True), Broker.default_crossmatch.is_(True)
        )
    )
    if broker is None or not broker.broker_class.implements()["gaia_cone_search"]:
        return None
    # Handed to a worker thread, which must not lazy-load through this async session.
    session.expunge(broker)
    return broker


async def set_default(session, broker, field, value, *, check_connection=True):
    """Make ``broker`` the one holding ``field``, clearing it everywhere else.

    Raises ``ValueError`` if the provider cannot serve what the default targets,
    or if an active broker no longer answers with its stored credentials.
    """
    capability = DEFAULT_FIELDS[field]
    implements = broker.broker_class.implements()
    if value and not implements[capability]:
        raise ValueError(
            f"{broker.name} does not implement '{capability}' and cannot be the "
            f"'{field}' broker."
        )
    if value and check_connection and broker.active and implements["test_connection"]:
        try:
            broker.broker_class.test_connection(broker)
        except Exception as e:
            raise ValueError(
                f"{broker.name} cannot be reached and cannot be the '{field}' "
                f"broker: {e}"
            )
    if value:
        await session.execute(
            sa.update(Broker)
            .where(Broker.id != broker.id)
            .values(**{field: False})
            .execution_options(synchronize_session="fetch")
        )
    setattr(broker, field, value)


def broker_to_dict(broker, include_altdata=False):
    """Serialize a Broker, redacting encrypted credentials by default."""
    data = {
        "id": broker.id,
        "name": broker.name,
        "acknowledgment": broker.acknowledgment,
        "broker_classname": broker.broker_classname,
        "active": broker.active,
        "ingest": broker.ingest,
        "default_alert_search": broker.default_alert_search,
        "default_crossmatch": broker.default_crossmatch,
        "default_photometry": broker.default_photometry,
        "capabilities": broker.broker_class.implements(),
        # Per-record surveys (what THIS connection serves), so survey-based
        # routing is deterministic for one-deployment-per-survey providers.
        "surveys": broker.broker_class.configured_surveys(broker.altdata),
        "filter_kind": broker.broker_class.filter_kind,
    }
    if include_altdata:
        paths = broker.broker_class.secret_config_fields()
        data["altdata"] = strip_secrets(broker.altdata, paths)
        data["secrets_set"] = secrets_set(broker.altdata, paths)
    return data


class BrokerHandler(BaseHandler):
    @permissions(["System admin"])
    async def post(self, *, body: BrokerPostBody = None):
        """
        ---
        summary: Create a broker
        description: Register a configured connection to an external alert broker.
          A broker whose provider implements ``test_connection`` is always created
          inactive, since activating it is what checks its credentials.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema:
                  allOf:
                    - $ref: '#/components/schemas/Success'
                    - type: object
                      properties:
                        data:
                          type: object
                          properties:
                            id:
                              type: integer
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(BrokerPostBody)
        name = body.name
        broker_classname = body.broker_classname
        altdata = body.altdata

        if not name:
            return self.error("Missing required parameter: name")
        if broker_classname not in ALLOWED_BROKER_CLASSNAMES:
            return self.error(
                f"Invalid broker_classname. Must be one of: {ALLOWED_BROKER_CLASSNAMES}"
            )

        async with self.AsyncSession() as session:
            broker = Broker(
                name=name,
                acknowledgment=body.acknowledgment,
                broker_classname=broker_classname,
                active=body.active,
                ingest=body.ingest,
            )
            if broker.broker_class.implements()["test_connection"]:
                broker.active = False
            if broker.broker_class.implements()["validate_config"]:
                try:
                    broker.broker_class.validate_config(altdata)
                except Exception as e:
                    return self.error(f"Invalid broker configuration: {e}")
            broker.altdata = altdata

            session.add(broker)
            await session.flush()
            for field in DEFAULT_FIELDS:
                if getattr(body, field):
                    try:
                        await set_default(session, broker, field, True)
                    except ValueError as e:
                        return self.error(str(e))
            await session.commit()
            return self.success(data={"id": broker.id})

    @auth_or_token
    async def get(self, broker_id: int | None = None):
        """
        ---
        summary: Retrieve broker(s)
        description: Get one broker (by id) or all brokers. Credentials are
          only included for system admins.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        include_altdata = self.current_user.is_system_admin

        async with self.AsyncSession() as session:
            own_tokens = {
                row.broker_id
                for row in await session.scalars(
                    sa.select(BrokerCredential).where(
                        BrokerCredential.user_id == self.associated_user_object.id
                    )
                )
                if (row.altdata or {}).get("token")
            }

            def serialize(broker):
                data = broker_to_dict(broker, include_altdata)
                data["needs_own_token"] = (
                    broker.broker_class.user_credential_schema is not None
                    and broker.id not in own_tokens
                )
                return data

            if broker_id is not None:
                broker = (
                    await session.scalars(
                        Broker.select(self.current_user).where(
                            Broker.id == int(broker_id)
                        )
                    )
                ).first()
                if broker is None:
                    return self.error(f"No broker with id {broker_id}")
                return self.success(data=serialize(broker))

            brokers = (await session.scalars(Broker.select(self.current_user))).all()
            return self.success(data=[serialize(b) for b in brokers])

    @permissions(["System admin"])
    async def patch(self, broker_id: int, *, body: BrokerPatchBody = None):
        """
        ---
        summary: Update a broker
        description: Activating a broker whose provider implements
          ``test_connection``, or editing an active one's credentials, first
          reaches the broker, and fails if the credentials are refused.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(BrokerPatchBody)
        async with self.AsyncSession() as session:
            broker = (
                await session.scalars(
                    Broker.select(self.current_user, mode="update").where(
                        Broker.id == int(broker_id)
                    )
                )
            ).first()
            if broker is None:
                return self.error(f"No broker with id {broker_id}")

            checks_credentials = broker.broker_class.implements()["test_connection"]
            was_active = broker.active
            fields_set = body.model_fields_set
            if "name" in fields_set:
                broker.name = body.name
            if "acknowledgment" in fields_set:
                broker.acknowledgment = body.acknowledgment
            if "altdata" in fields_set:
                altdata = merge_altdata(broker.altdata, body.altdata)
                if broker.broker_class.implements()["validate_config"]:
                    try:
                        broker.broker_class.validate_config(altdata)
                    except Exception as e:
                        return self.error(f"Invalid broker configuration: {e}")
                broker.altdata = altdata
            if "active" in fields_set:
                broker.active = body.active
            if "ingest" in fields_set:
                broker.ingest = body.ingest
            tested = False
            if (
                checks_credentials
                and broker.active
                and ("altdata" in fields_set or not was_active)
            ):
                try:
                    broker.broker_class.test_connection(broker)
                except Exception as e:
                    action = "stay active" if was_active else "be activated"
                    return self.error(
                        f"Wrong {broker.name} credentials, it cannot {action}: {e}"
                    )
                tested = True
            for field in DEFAULT_FIELDS:
                if field in fields_set:
                    try:
                        await set_default(
                            session,
                            broker,
                            field,
                            bool(getattr(body, field)),
                            check_connection=not tested,
                        )
                    except ValueError as e:
                        return self.error(str(e))

            await session.commit()
            return self.success()

    @permissions(["System admin"])
    async def delete(self, broker_id: int):
        """
        ---
        summary: Delete a broker
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            broker = (
                await session.scalars(
                    Broker.select(self.current_user, mode="delete").where(
                        Broker.id == int(broker_id)
                    )
                )
            ).first()
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            await session.delete(broker)
            await session.commit()
            return self.success()


class BrokerObjectHandler(BaseHandler):
    @auth_or_token
    async def get(self, broker_id: int, object_id: ObjectId):
        """
        ---
        summary: Get an object from a broker
        description: Fetch one survey object as the broker's provider returns
          it, scoped to the programs the requester's streams grant.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        params: dict[str, Any] = {
            k: self.get_argument(k) for k in self.request.arguments
        }
        with self.Session() as session:
            broker = _get_broker(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if not broker.broker_class.implements()["get_alert"]:
                return self.error(f"Broker {broker.name} does not support 'get_alert'.")

            params["permissions"] = alert_permissions(self.current_user, session)
            try:
                data = await IOLoop.current().run_in_executor(
                    None,
                    lambda: broker.broker_class.get_alert(
                        broker, object_id, session, **params
                    ),
                )
            except NotImplementedError:
                return self.error(f"Broker {broker.name} does not support 'get_alert'.")
            except Exception as e:
                return self.error(f"Error querying broker {broker.name}: {e}")
            return self.success(data=data)


def query_broker_alerts(broker, session, accessor, user_id, params):
    return broker.broker_class.query_alerts(
        broker,
        session,
        **params,
        permissions=alert_permissions(accessor, session),
        **own_upstream_token(session, broker, user_id),
    )


def query_broker_skymap(broker, session, accessor, user_id, params):
    params = dict(params)
    raw_dateobs = params.pop("dateobs")
    localization_name = params.pop("localization_name", None)
    raw_level = params.pop("credible_level", None)

    dateobs = arrow.get(raw_dateobs).naive
    event = session.scalar(GcnEvent.select(accessor).where(GcnEvent.dateobs == dateobs))
    if event is None:
        raise ValueError(f"No GCN event for dateobs {raw_dateobs}.")

    loc_stmt = Localization.select(
        accessor,
        options=[
            undefer(Localization.uniq),
            undefer(Localization.probdensity),
            undefer(Localization.distmu),
            undefer(Localization.distsigma),
            undefer(Localization.distnorm),
        ],
    ).where(Localization.dateobs == dateobs)
    if localization_name:
        loc_stmt = loc_stmt.where(Localization.localization_name == localization_name)
    localization = session.scalar(loc_stmt.order_by(Localization.created_at.desc()))
    if localization is None:
        raise ValueError(f"No localization for GCN event {raw_dateobs}.")

    if raw_level is None:
        credible_level = 0.9
    else:
        credible_level = float(raw_level)
        if credible_level > 1.0:
            credible_level /= 100.0

    event_jd = float(Time(event.dateobs).jd)
    params.setdefault("jd_start", min(event_jd, params.get("jd_end", event_jd)) - 1.0)
    params.setdefault("jd_end", max(event_jd, params["jd_start"]) + 6.0)
    return broker.broker_class.query_skymap(
        broker,
        session,
        localization,
        **params,
        credible_level=credible_level,
        event_jd=event_jd,
        graceid=_event_graceid(event),
        permissions=alert_permissions(accessor, session),
        **own_upstream_token(session, broker, user_id),
    )


class BrokerAlertsHandler(BaseHandler):
    @auth_or_token
    async def get(self, broker_id: int, *, query: BrokerAlertsGetQuery = None):
        """
        ---
        summary: Query broker alerts
        description: Search a broker's alerts by objectId, candid, solar system
          object designation, ra/dec/radius, or GCN event skymap (dateobs).
          Records come back as the broker's provider returns them, and
          jd_start/jd_end apply only where the provider supports them.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        query = self.parse_query(BrokerAlertsGetQuery)
        params: dict[str, Any] = query.model_dump(exclude_none=True)
        is_skymap = "dateobs" in params

        with self.Session() as session:
            if is_skymap:
                # A skymap search can outlast pgbouncer's idle_transaction_timeout.
                session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
            broker = _get_broker(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")

            required_cap = "query_skymap" if is_skymap else "query_alerts"
            if not broker.broker_class.implements().get(required_cap):
                return self.error(
                    f"Broker {broker.name} does not support '{required_cap}'."
                )

            accessor = self.current_user
            user_id = self.associated_user_object.id
            runner = query_broker_skymap if is_skymap else query_broker_alerts
            try:
                data = await IOLoop.current().run_in_executor(
                    None,
                    lambda: runner(broker, session, accessor, user_id, params),
                )
            except NotImplementedError as e:
                return self.error(
                    str(e) or f"Broker {broker.name} does not support '{required_cap}'."
                )
            except Exception as e:
                return self.error(f"Error querying broker {broker.name}: {e}")

            return self.success(data=data)

    @auth_or_token
    async def post(self, broker_id: int, *, body: BrokerAlertsPostBody = None):
        """
        ---
        summary: Query broker alerts around many positions
        description: Cone-search a broker's alerts around up to 1000 named
          positions in one request to the broker, scoped to the programids of
          the requester's streams. Returns the alerts keyed by position name,
          with an empty list for a position without alerts.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(BrokerAlertsPostBody)
        positions = {p.name: (p.ra, p.dec) for p in body.positions}
        params = body.model_dump(exclude_none=True, exclude={"positions", "radius"})

        with self.Session() as session:
            broker = _get_broker(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if not broker.broker_class.implements()["query_alerts_batch"]:
                return self.error(
                    f"Broker {broker.name} does not support multi-position alert searches."
                )
            try:
                params["permissions"] = alert_permissions(self.current_user, session)
                params.update(
                    own_upstream_token(session, broker, self.associated_user_object.id)
                )
                data = await IOLoop.current().run_in_executor(
                    None,
                    lambda: broker.broker_class.query_alerts_batch(
                        broker, session, positions, body.radius, **params
                    ),
                )
            except Exception as e:
                return self.error(f"Error querying broker {broker.name}: {e}")

            return self.success(data=data)


class BrokerCutoutsHandler(BaseHandler):
    @auth_or_token
    def get(self, broker_id: int, alert_id: AlertId):
        """
        ---
        summary: Get an alert's cutouts from a broker
        description: Fetch science/template/difference cutouts for an alert,
          dispatched to the broker's provider.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        params: dict[str, Any] = {
            k: self.get_argument(k) for k in self.request.arguments
        }

        with self.Session() as session:
            broker = session.scalars(
                Broker.select(self.current_user).where(Broker.id == int(broker_id))
            ).first()
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if not broker.broker_class.implements()["get_cutouts"]:
                return self.error(f"Broker {broker.name} does not support cutouts.")
            params["permissions"] = alert_permissions(self.current_user, session)
            try:
                data = broker.broker_class.get_cutouts(
                    broker, alert_id, session, **params
                )
            except PermissionError as e:
                return self.error(str(e))
            except Exception as e:
                return self.error(f"Error fetching cutouts from {broker.name}: {e}")
            return self.success(data=data)


class PhotometryAlertHandler(BaseHandler):
    """The alert one photometry point came from.

    The lightcurve payload is deliberately slim and carries no alert id, so the
    point is identified by its own id and the alert resolved here. The caller
    then asks the broker for the cutouts, which is the expensive half and only
    worth paying for the point someone actually clicked.
    """

    @auth_or_token
    async def get(self, photometry_id: int | None = None):
        """
        ---
        summary: Get the alert a photometry point came from
        description: Return the alert id, survey and broker for the alert a
          photometry point was ingested from, enough to fetch its cutouts.
          Forced photometry has no alert behind it and reports that.
        tags:
          - brokers
          - photometry
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            phot = None
            if photometry_id is not None:
                phot = await session.scalar(
                    Photometry.select(self.current_user)
                    .options(joinedload(Photometry.instrument))
                    .where(Photometry.id == int(photometry_id))
                )
                if phot is None:
                    return self.error(f"No accessible photometry point {photometry_id}")
                candid = (phot.altdata or {}).get("candid")
            else:
                # A point the broker served that was never saved has no row to
                # look up, so it arrives carrying its own alert id. Only digits:
                # the id is echoed back and then used to address the broker.
                candid = self.get_argument("candid", None)
                if candid is not None and not str(candid).isdigit():
                    return self.error(f"{candid!r} is not an alert id")

            if candid in (None, ""):
                return self.error(
                    "This point carries no alert id, so it has no cutouts. Forced "
                    "photometry has no alert behind it, and points ingested before "
                    "alert ids were recorded do not carry one.",
                    status=404,
                )

            broker = await session.scalar(
                Broker.select(self.current_user).where(
                    Broker.active.is_(True), Broker.default_alert_search.is_(True)
                )
            )
            if broker is None or not broker.broker_class.implements()["get_cutouts"]:
                return self.error("No broker configured to serve cutouts.")

            survey = self.get_argument("survey", None)
            ra = dec = None
            if phot is not None:
                survey = (
                    survey_from_instrument(phot.instrument.name)
                    if phot.instrument
                    else survey
                )
                obj = await session.scalar(
                    Obj.select(self.current_user).where(Obj.id == phot.obj_id)
                )
                # The point's own position where it has one: a mover is somewhere
                # different at every epoch, and the object's position would send
                # the thumbnail's survey links to the wrong sky.
                ra = phot.ra if phot.ra is not None else (obj.ra if obj else None)
                dec = phot.dec if phot.dec is not None else (obj.dec if obj else None)
            return self.success(
                data={
                    "candid": str(candid),
                    "broker_id": broker.id,
                    "survey": survey,
                    "ra": ra,
                    "dec": dec,
                }
            )


def catalog_cone_details(data, broker_id, ra, dec, radius_arcsec):
    matches = {}
    for catalog, results in data["matches"].items():
        entries = []
        for row in results:
            entry = {
                **row,
                "separation_arcsec": separation_arcsec(
                    ra, dec, row.get("ra"), row.get("dec")
                ),
            }
            entries.append(entry)
        entries.sort(
            key=lambda row: (row["separation_arcsec"] is None, row["separation_arcsec"])
        )
        matches[catalog] = {"returned_count": len(entries), "entries": entries[:5]}
    return {
        **data,
        "broker_id": broker_id,
        "broker_url": f"/brokers/{broker_id}",
        "position": {"ra": ra, "dec": dec, "radius_arcsec": radius_arcsec},
        "matches": matches,
    }


class BrokerConeSearchHandler(BaseHandler):
    @auth_or_token
    async def get(self, broker_id: int, *, query: BrokerConeSearchGetQuery = None):
        """
        ---
        summary: Cross-match a position against a broker's archival catalogs
        description: Positional cone-search against a broker's reference catalogs
          (e.g. Gaia, PS1, AllWISE), dispatched to the broker's provider. Returns
          matched sources keyed by catalog name. With include_catalog_status it
          returns catalog coverage and up to five ranked entries per catalog.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        query = self.parse_query(BrokerConeSearchGetQuery)
        radius_arcsec = (
            query.radius * {"deg": 3600, "arcmin": 60, "arcsec": 1}[query.radius_units]
        )
        if query.include_catalog_status and not 0 < radius_arcsec <= 3600:
            return self.error(
                "Detailed catalog searches require a positive radius of at most one degree."
            )

        async with self.AsyncSession() as session:
            broker = await _get_broker_async(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if not broker.broker_class.implements()["cone_search"]:
                return self.error(f"Broker {broker.name} does not support cone_search.")
            options = {}
            if query.include_catalog_status:
                if not broker.broker_class.cross_match_catalogs:
                    return self.error(
                        "Broker does not support reference-catalog searches."
                    )
                options["include_catalog_status"] = True
            user_id = self.associated_user_object.id
            try:
                options |= await session.run_sync(
                    lambda sync_session: own_upstream_token(
                        sync_session, broker, user_id
                    )
                )
            except ValueError as e:
                return self.error(f"Error cross-matching with {broker.name}: {e}")
            session.expunge(broker)

        try:
            data = await IOLoop.current().run_in_executor(
                None,
                lambda: broker.broker_class.cone_search(
                    broker,
                    query.ra,
                    query.dec,
                    query.radius,
                    None,
                    radius_units=query.radius_units,
                    **options,
                ),
            )
        except Exception as e:
            return self.error(f"Error cross-matching with {broker.name}: {e}")
        if query.include_catalog_status:
            data = catalog_cone_details(
                data, broker_id, query.ra, query.dec, radius_arcsec
            )
        return self.success(data=data)


class BrokerSaveHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(
        self, broker_id: int, object_id: ObjectId, *, body: BrokerSaveBody = None
    ):
        """
        ---
        summary: Save a broker object as a source
        description: Ingest an object from a broker into skyportal as an
          Obj/Source with photometry, dispatched to the broker's provider.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(BrokerSaveBody)
        try:
            group_ids = [int(gid) for gid in body.group_ids or []]
        except (TypeError, ValueError):
            return self.error("`group_ids` must be a list of integers.")
        if not group_ids:
            return self.error("At least one group_id is required.")

        async with self.AsyncSession() as session:
            broker = await session.scalar(
                Broker.select(self.current_user).where(Broker.id == int(broker_id))
            )
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if not broker.broker_class.implements()["save_as_source"]:
                return self.error(
                    f"Broker {broker.name} does not support save_as_source."
                )
            # Same rule as POST /api/sources: membership with can_save, or admin.
            user = self.associated_user_object
            if not user.is_admin:
                savable_group_ids = set(
                    (
                        await session.scalars(
                            sa.select(GroupUser.group_id).where(
                                GroupUser.user_id == user.id,
                                GroupUser.group_id.in_(group_ids),
                                GroupUser.can_save.is_(True),
                            )
                        )
                    ).all()
                )
                if set(group_ids) - savable_group_ids:
                    return self.error(
                        "You can only save to groups you are a member of with "
                        "save permission."
                    )
            try:
                result = await broker.broker_class.save_as_source(
                    broker,
                    object_id,
                    session,
                    user,
                    group_ids,
                    permissions=await alert_permissions_async(
                        self.current_user, session
                    ),
                )
            except Exception as e:
                return self.error(f"Error saving alert as source: {e}")
            return self.success(data=result)


class BrokerPhotometryHandler(BaseHandler):
    @auth_or_token
    async def get(
        self,
        broker_id: int,
        object_id: ObjectId,
        *,
        query: BrokerPhotometryGetQuery = None,
    ):
        """
        ---
        summary: Display photometry for an object (DB + on-demand broker)
        description: |
          Return an object's photometry for display: the persisted,
          access-controlled photometry from the database merged with photometry
          fetched on demand from the broker (deduped by instrument/filter/mjd,
          so the broker only augments saved points). The broker half is cached
          per object and never written to the database. Returns a bare list of
          points, matching GET /sources/{id}/photometry.
        tags:
          - brokers
          - photometry
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
          403:
            content:
              application/json:
                schema: Error
        """
        query = self.parse_query(BrokerPhotometryGetQuery)

        async with self.AsyncSession() as session:
            broker = await session.scalar(
                Broker.select(self.current_user).where(Broker.id == int(broker_id))
            )
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if not broker.broker_class.implements()["get_photometry"]:
                return self.error(f"Broker {broker.name} does not support photometry.")
            return await self._respond_photometry(session, broker, object_id, query)

    async def _respond_photometry(
        self, session, broker, object_id, query, *, degrade=False
    ):
        """Serve merged DB + on-demand broker photometry, or the DB photometry alone
        when there is no broker or, with ``degrade``, when the broker fails."""
        user = self.associated_user_object
        if not await session.scalar(
            Obj.select(user, columns=[Obj.id]).where(Obj.id == object_id)
        ):
            return self.error(
                f"Insufficient permissions for User {self.current_user.id} to read "
                f"Obj {object_id}",
                status=403,
            )
        flags = {
            "owner": query.includeOwnerInfo,
            "stream": query.includeStreamInfo,
            "validation": query.includeValidationInfo,
            "annotations": query.includeAnnotationInfo,
            "extinction": query.includeExtinction,
        }
        if broker is not None:
            try:
                return self.success(
                    data=await broker.broker_class.get_photometry(
                        broker,
                        object_id,
                        session,
                        user,
                        survey=query.survey,
                        outsys=query.magsys,
                        fmt=query.format,
                        include_super_objs=query.includeSuperObjsPhotometry,
                        **flags,
                    )
                )
            except Exception as e:
                if not degrade:
                    return self.error(
                        f"Error fetching photometry from {broker.name}: {e}"
                    )
                log(
                    f"{broker.name} photometry failed for {object_id}, serving DB "
                    f"photometry only: {e}"
                )
                await session.rollback()
                # Rollback expired the accessor that load_readable_annotations reads
                session.user_or_token = await session.merge(
                    self.current_user, load=False
                )
        obj_ids = (
            await super_obj_obj_ids(object_id, user, session)
            if query.includeSuperObjsPhotometry
            else [object_id]
        )
        return self.success(
            data=await db_photometry_points(
                obj_ids,
                user,
                session,
                outsys=query.magsys,
                fmt=query.format,
                **flags,
            )
        )


class BrokerDefaultPhotometryHandler(BrokerPhotometryHandler):
    @auth_or_token
    async def get(self, object_id, *, query: BrokerPhotometryGetQuery = None):
        """
        ---
        summary: Display photometry for an object via the default broker
        description: |
          Broker-address-free variant of the photometry passthrough, backing the
          source page's lightcurve: the broker flagged ``default_photometry`` is
          resolved server-side, so the frontend does not pin a broker id. If no
          such broker is configured, or it cannot be reached, degrades to the
          object's DB photometry (the failure is logged, never returned as an
          error, so the lightcurve always renders). Returns a bare list of
          points, matching GET /sources/{id}/photometry.
        tags:
          - brokers
          - photometry
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
          403:
            content:
              application/json:
                schema: Error
        """
        query = self.parse_query(BrokerPhotometryGetQuery)

        async with self.AsyncSession() as session:
            broker = await session.scalar(
                Broker.select(self.current_user).where(
                    Broker.active.is_(True), Broker.default_photometry.is_(True)
                )
            )
            if (
                broker is not None
                and not broker.broker_class.implements()["get_photometry"]
            ):
                broker = None
            return await self._respond_photometry(
                session, broker, object_id, query, degrade=True
            )


class BrokerDefaultHostsHandler(BaseHandler):
    @auth_or_token
    async def get(self, *, query: BrokerHostsGetQuery = None):
        """
        ---
        summary: Get the host galaxies of objects via the default broker
        description: |
          Best host galaxy the broker flagged ``default_crossmatch`` associated
          with each object the requester can read, keyed by object id. Objects
          without a host are left out, and the result is null when no such
          broker serves hosts or it cannot be reached.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        query = self.parse_query(BrokerHostsGetQuery)
        object_ids = [i.strip() for i in query.objectIds.split(",") if i.strip()]

        async with self.AsyncSession() as session:
            broker = await session.scalar(
                Broker.select(self.current_user).where(
                    Broker.active.is_(True), Broker.default_crossmatch.is_(True)
                )
            )
            if broker is None or not broker.broker_class.implements()["get_hosts"]:
                return self.success(data=None)
            readable = (
                await session.scalars(
                    Obj.select(self.associated_user_object, columns=[Obj.id]).where(
                        Obj.id.in_(object_ids)
                    )
                )
            ).all()
            if not readable:
                return self.success(data={})
            session.expunge(broker)

        try:
            data = await IOLoop.current().run_in_executor(
                None,
                lambda: broker.broker_class.get_hosts(broker, readable, None),
            )
        except Exception as e:
            log(f"{broker.name} host lookup failed: {e}")
            data = None
        return self.success(data=data)


class BrokerFilterTestHandler(BaseHandler):
    @auth_or_token
    async def post(self, broker_id: int, *, body: BrokerFilterTestBody = None):
        """
        ---
        summary: Preview a broker filter
        description: Run/preview a filter against the broker and return matching
          alerts, dispatched to the broker's provider. The request body is
          filter parameters specific to the broker's filter_kind (e.g. Lasair's
          selected/tables/conditions, BOOM's pipeline).
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        params = self.parse_body(BrokerFilterTestBody).root

        with self.Session() as session:
            # The preview can outlast pgbouncer's idle_transaction_timeout.
            session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
            broker = session.scalars(
                Broker.select(self.current_user).where(Broker.id == int(broker_id))
            ).first()
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if not broker.broker_class.implements()["test_filter"]:
                return self.error(
                    f"Broker {broker.name} does not support filter preview."
                )
            # A windowless preview is rejected upstream as an opaque 400.
            if (
                broker.broker_class.filter_kind not in ("query", "tags")
                and not params.get("object_ids")
                and (params.get("start_jd") is None or params.get("end_jd") is None)
            ):
                return self.error("A filter preview needs both start_jd and end_jd.")
            params["permissions"] = alert_permissions(self.current_user, session)
            try:
                from ...utils.gcn_crossmatch import with_event_region

                params = with_event_region(session, self.current_user, params)
                event_region = params.pop("event_region", None)
                params.update(
                    own_upstream_token(session, broker, self.associated_user_object.id)
                )
            except ValueError as e:
                return self.error(str(e))
            try:
                data = await IOLoop.current().run_in_executor(
                    None,
                    lambda: broker.broker_class.test_filter(broker, session, **params),
                )
            except requests.ConnectionError:
                return self.error(
                    f"Could not reach {broker.name}. Check the endpoint in its settings."
                )
            except Exception as e:
                return self.error(f"Error running filter on {broker.name}: {e}")
            if event_region and isinstance(data, dict):
                data["event_region"] = event_region
            return self.success(data=data)


class BrokerFilterValidateHandler(BaseHandler):
    @auth_or_token
    def post(
        self, broker_id: int, filter_id: int, *, body: BrokerFilterValidateBody = None
    ):
        """
        ---
        summary: Validate a broker filter version for activation
        description: Start the broker's activation validation for a filter
          version in the background. The version is marked pending on the
          filter until the verdict is recorded there (skyportal gates
          activation on it).
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(BrokerFilterValidateBody)
        with self.Session() as session:
            broker = _get_broker(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if not broker.broker_class.implements()["validate_filter"]:
                return self.error(
                    f"Broker {broker.name} does not support filter validation."
                )
            f = session.scalars(
                Filter.select(self.current_user, mode="update").where(
                    Filter.id == int(filter_id)
                )
            ).first()
            if f is None or not isinstance(f.altdata, dict) or "boom" not in f.altdata:
                return self.error("Filter not found or not broker-managed.")
            if not body.fid:
                return self.error("fid is required.")
            _start_version_validation(session, broker, f, body.fid)
            return self.success(data={"fid": body.fid, "pending": True})


def _get_broker(handler, session, broker_id):
    return session.scalars(
        Broker.select(handler.current_user).where(Broker.id == int(broker_id))
    ).first()


async def _get_broker_async(handler, session, broker_id):
    """`_get_broker` for handlers on the async session."""
    return (
        await session.scalars(
            Broker.select(handler.current_user).where(Broker.id == int(broker_id))
        )
    ).first()


async def _broker_filter_states(handler, session, filters):
    by_broker = {}
    for f in filters:
        boom = f.altdata.get("boom") if isinstance(f.altdata, dict) else None
        if (
            f.broker_id is not None
            and isinstance(boom, dict)
            and boom.get("filter_id") is not None
        ):
            by_broker.setdefault(f.broker_id, {})[boom["filter_id"]] = f.id
    states = {}
    for broker_id, ids in by_broker.items():
        broker = await _get_broker_async(handler, session, broker_id)
        if (
            broker is None
            or not broker.active
            or not broker.broker_class.implements()["get_filters"]
        ):
            continue
        try:
            remote = await IOLoop.current().run_in_executor(
                None, broker.broker_class.get_filters, broker, session
            )
        except Exception as e:
            log(f"Could not list the filters of broker {broker.name}: {e}")
            continue
        for r in remote or []:
            if r.get("id") in ids:
                states[ids[r["id"]]] = bool(r.get("active"))
    return states


def _version_validation(altdata, fid):
    """The stored validation verdict for a filter version, or None.

    Reads the per-fid map, falling back to the legacy single-slot record so
    versions validated before the map existed still count.
    """
    boom = (altdata or {}).get("boom") or {}
    verdict = (boom.get("validations") or {}).get(fid)
    if verdict is None:
        legacy = boom.get("validation") or {}
        if legacy.get("fid") == fid:
            verdict = legacy
    return verdict or None


def _log_activation(altdata, fid, active, switched, username):
    activations = altdata.setdefault("boom", {}).setdefault("activations", [])
    activations.append(
        {
            "fid": fid,
            "active": active,
            "switched": switched,
            "by": username,
            "at": datetime.datetime.now(datetime.UTC).isoformat(),
        }
    )
    del activations[:-MAX_FILTER_ACTIVATIONS]


def _version_info(altdata, fid):
    return altdata.setdefault("boom", {}).setdefault("versions", {}).setdefault(fid, {})


def _store_version_validation(altdata, verdict):
    """Persist a BOOM validation verdict under its fid in the per-fid map."""
    boom = altdata.setdefault("boom", {})
    boom.setdefault("validations", {})[verdict.get("fid")] = {
        "passed": bool(verdict.get("passed")),
        "message": verdict.get("message"),
    }


def _start_version_validation(session, broker, f, fid):
    f.altdata["boom"].setdefault("validations", {})[fid] = {
        "passed": False,
        "message": None,
        "pending": True,
        "started_at": datetime.datetime.now(datetime.UTC).isoformat(),
    }
    flag_modified(f, "altdata")
    session.commit()
    # Replays a night of alerts, longer than the proxy timeout.
    IOLoop.current().run_in_executor(None, _validate_version, broker.id, f.id, fid)


def _validate_version(broker_id, filter_id, fid):
    # DBSession's scope is a contextvar, not propagated to executor threads.
    with new_session() as session:
        session.expire_on_commit = False
        broker = session.get(Broker, broker_id)
        f = session.get(Filter, filter_id)
        # The validation can outlast pgbouncer's idle_transaction_timeout.
        session.commit()
        try:
            verdict = broker.broker_class.validate_filter(
                broker,
                session,
                boom_filter_id=f.altdata["boom"]["filter_id"],
                fid=fid,
            )
        except Exception as e:
            log(f"Validation of filter {filter_id} version {fid}: {e}")
            verdict = {"fid": fid, "passed": False, "message": f"Error: {e}"}
        f = session.get(Filter, filter_id, populate_existing=True)
        if f is None:
            return
        _store_version_validation(f.altdata, verdict)
        _apply_pending_switch(broker, session, f, fid, bool(verdict.get("passed")))
        flag_modified(f, "altdata")
        session.commit()


def _requeue_crossmatch(session, f):
    """Re-search active events for this filter, now that its cuts have changed.

    Checked here rather than left to the UPDATE: a filter that never opted in
    has no state to match, and someone iterating on versions of one would pay
    for a window-wide statement on every save.
    """
    if not crossmatch_enabled(f):
        return
    try:
        requeue_crossmatch_for_filter(session, f.id, cfg.get("gcn_crossmatch") or {})
    except Exception as e:
        # A filter edit should not fail because the re-search could not be
        # scheduled; the next edit, or an explicit requeue, picks it up.
        log(f"Could not requeue the GCN crossmatch for filter {f.id}: {e}")


def _apply_pending_switch(broker, session, f, fid, passed):
    boom = f.altdata.get("boom") or {}
    pending = boom.get("pending_switch") or {}
    if pending.get("fid") != fid:
        return
    boom.pop("pending_switch")
    if not passed:
        return
    try:
        broker.broker_class.update_filter(
            broker,
            session,
            boom_filter_id=boom["filter_id"],
            active=True,
            active_fid=fid,
            skip_validation=True,
        )
    except Exception as e:
        log(f"Switching filter {f.id} to version {fid}: {e}")
        return
    _log_activation(f.altdata, fid, True, True, pending.get("by"))
    _requeue_crossmatch(session, f)


class BrokerFilterModulesHandler(BaseHandler):
    @auth_or_token
    def get(
        self, broker_id: int, name=None, *, query: BrokerFilterModulesGetQuery = None
    ):
        """
        ---
        summary: Broker filter-building vocabulary
        description: Return the filter modules/schema (fields, operators, and any
          broker-scoped custom variables) for a broker's survey, dispatched to the
          broker's provider. Drives the filter builder UI. With a ``name`` path
          segment, returns just that module (or null when there is no such module).
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        query = self.parse_query(BrokerFilterModulesGetQuery)
        survey, elements = query.survey, query.elements

        with self.Session() as session:
            broker = _get_broker(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if not broker.broker_class.implements()["filter_modules"]:
                return self.error(
                    f"Broker {broker.name} does not support filter modules."
                )
            kwargs = {"elements": elements}
            if survey:
                kwargs["survey"] = survey
            if name:
                kwargs["name"] = name
            try:
                data = broker.broker_class.filter_modules(broker, session, **kwargs)
            except Exception as e:
                return self.error(
                    f"Error fetching filter modules from {broker.name}: {e}"
                )
            return self.success(data=data)

    @permissions(["Upload data"])
    def post(self, broker_id: int, name, *, body: BrokerFilterModuleWriteBody = None):
        """
        ---
        summary: Create a broker custom filter module
        description: Store a broker-scoped custom filter-building element (a
          variable/listVariable/switchCase/block) named ``name``, for reuse by the
          filter builder. Where it is stored is up to the broker's provider.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(BrokerFilterModuleWriteBody)
        return self._write_module(broker_id, name, body, insert=True)

    @permissions(["Upload data"])
    def put(self, broker_id: int, name, *, body: BrokerFilterModuleWriteBody = None):
        """
        ---
        summary: Update a broker custom filter module
        description: Update an existing broker-scoped custom filter-building
          element named ``name``.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(BrokerFilterModuleWriteBody)
        return self._write_module(broker_id, name, body, insert=False)

    def _write_module(self, broker_id, name, body, insert):
        if not name:
            return self.error("A module name is required.")
        elements = body.elements
        payload = body.data
        if elements not in _FILTER_MODULE_ELEMENTS:
            return self.error(
                f"'elements' must be one of {list(_FILTER_MODULE_ELEMENTS)}."
            )
        if not isinstance(payload, dict):
            return self.error("Missing 'data' object.")
        with self.Session() as session:
            broker = _get_broker(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if not broker.broker_class.implements()["filter_modules"]:
                return self.error(
                    f"Broker {broker.name} does not support filter modules."
                )
            try:
                broker.broker_class.write_filter_module(
                    broker, session, name, elements, payload, insert
                )
            except ValueError as e:
                return self.error(str(e))
            return self.success()


class BrokerFiltersHandler(BaseHandler):
    """Manage a broker's filters, backed by a skyportal ``Filter`` row whose
    ``altdata`` stores the broker-side filter id + the editable version trees.
    The broker-side create/version/activate/delete is dispatched to the provider.
    """

    @auth_or_token
    def get(self, broker_id: int, filter_id: int | None = None):
        """
        ---
        summary: Get broker filter(s)
        description: List skyportal Filters, or get one enriched with the
          broker-side versions/active state (via the provider).
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        with self.Session() as session:
            broker = _get_broker(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if filter_id is None:
                # .unique(): the access-control join over group members returns a
                # row per member, so a filter would list once per user in its group.
                filters = (
                    session.scalars(
                        Filter.select(self.current_user).where(
                            Filter.broker_id == broker.id
                        )
                    )
                    .unique()
                    .all()
                )
                return self.success(
                    data=[
                        {
                            "id": f.id,
                            "name": f.name,
                            "group_id": f.group_id,
                            "stream_id": f.stream_id,
                            "broker_id": f.broker_id,
                            "autosave": f.autosave,
                            "altdata": f.altdata,
                        }
                        for f in filters
                    ]
                )
            f = session.scalars(
                Filter.select(
                    self.current_user, options=[joinedload(Filter.stream)]
                ).where(Filter.id == int(filter_id))
            ).first()
            if f is None:
                return self.error(f"Cannot find a filter with ID: {filter_id}.")
            result = {
                "id": f.id,
                "name": f.name,
                "group_id": f.group_id,
                "broker_id": f.broker_id,
                "autosave": f.autosave,
                "stream": {"id": f.stream.id, "name": f.stream.name}
                if f.stream
                else None,
                "altdata": f.altdata,
            }
            boom = (
                (f.altdata or {}).get("boom") if isinstance(f.altdata, dict) else None
            )
            if (
                isinstance(boom, dict)
                and boom.get("filter_id") is not None
                and broker.broker_class.implements()["get_filters"]
            ):
                try:
                    v = broker.broker_class.get_filters(
                        broker, session, boom_filter_id=boom["filter_id"]
                    )
                    result["fv"] = v.get("fv")
                    result["active_fid"] = v.get("active_fid")
                    result["active"] = v.get("active")
                    result["filters"] = f.altdata.get("filters")
                except Exception:
                    pass  # broker unreachable: return the local row without versions
            return self.success(data=result)

    @permissions(["Upload data"])
    def post(
        self,
        broker_id: int,
        filter_id: int | None = None,
        *,
        body: BrokerFiltersPostBody = None,
    ):
        """
        ---
        summary: Create a broker filter version
        description: Attach a broker-side filter/version to an existing skyportal
          Filter. The body carries the compiled native filter (``altdata``) and
          the editable version tree (``filters``); the provider forwards it to the
          broker and the broker-side ids are stored in the Filter's altdata.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(BrokerFiltersPostBody)
        if filter_id is None:
            return self.error("An existing skyportal filter_id is required.")
        with self.Session() as session:
            broker = _get_broker(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            # Tag-kind brokers (e.g. Fink): the "filter" is a single broker-side
            # tag/topic the SP Filter subscribes to, stored on the Filter itself
            # with no broker-side filter object to create.
            if broker.broker_class.filter_kind == "tags":
                f = session.scalars(
                    Filter.select(self.current_user, mode="update").where(
                        Filter.id == int(filter_id)
                    )
                ).first()
                if f is None:
                    return self.error(f"Cannot find a filter with ID: {filter_id}.")
                query = body.query or {}
                topic = (query.get("topic") or "").strip()
                if not topic:
                    return self.error("A tag filter requires 'topic'.")
                f.broker_id = broker.id
                if "autosave" in body.model_fields_set:
                    f.autosave = bool(body.autosave)
                ad = dict(f.altdata) if isinstance(f.altdata, dict) else {}
                ad["fink"] = {"topic": topic}
                f.altdata = ad
                flag_modified(f, "altdata")
                session.commit()
                return self.success(
                    data={"id": f.id, "altdata": f.altdata, "autosave": f.autosave}
                )
            # Query-kind brokers (e.g. Lasair): the "filter" is a saved SQL query
            # (selected/tables/conditions) stored on the skyportal Filter itself,
            # with no broker-side filter object to create.
            if broker.broker_class.filter_kind == "query":
                f = session.scalars(
                    Filter.select(self.current_user, mode="update").where(
                        Filter.id == int(filter_id)
                    )
                ).first()
                if f is None:
                    return self.error(f"Cannot find a filter with ID: {filter_id}.")
                query = broker.broker_class.compile_query(broker, body.query or {})
                selected = (query.get("selected") or "").strip()
                tables = (query.get("tables") or "").strip()
                conditions = (query.get("conditions") or "").strip()
                if not selected or not tables:
                    return self.error(
                        "A query filter requires 'selected' and 'tables'."
                    )
                f.broker_id = broker.id
                if "autosave" in body.model_fields_set:
                    f.autosave = bool(body.autosave)
                ad = dict(f.altdata) if isinstance(f.altdata, dict) else {}
                saved = {
                    "selected": selected,
                    "tables": tables,
                    "conditions": conditions,
                }
                if query.get("tree") is not None:
                    saved["tree"] = query["tree"]
                published = (ad.get("lasair") or {}).get("published")
                if query.get("publish") or query.get("topic"):
                    user_id = self.associated_user_object.id
                    try:
                        token = own_upstream_token(session, broker, user_id)
                        row = own_credential(session, broker.id, user_id)
                        if query.get("publish"):
                            published = broker.broker_class.publish_filter(
                                broker, f.name, saved, **token
                            )
                        else:
                            published = broker.broker_class.link_filter(
                                broker,
                                query.get("name") or f.name,
                                query["topic"],
                                row.as_credential_set(),
                            )
                    except Exception as e:
                        return self.error(f"Could not link the filter to Lasair: {e}")
                    topic = isinstance(published, dict) and published.get("topic")
                    if topic and row is not None:
                        row.topics = sorted({*(row.topics or []), topic})
                        routing = dict(row.topic_filter_ids or {})
                        routing[topic] = sorted({*routing.get(topic, []), f.id})
                        row.topic_filter_ids = routing
                if published:
                    saved["published"] = published
                ad["lasair"] = saved
                f.altdata = ad
                flag_modified(f, "altdata")
                session.commit()
                return self.success(
                    data={"id": f.id, "altdata": f.altdata, "autosave": f.autosave}
                )
            if not broker.broker_class.implements()["create_filter"]:
                return self.error(f"Broker {broker.name} does not support filters.")
            f = session.scalars(
                Filter.select(
                    self.current_user,
                    mode="update",
                    options=[joinedload(Filter.stream)],
                ).where(Filter.id == int(filter_id))
            ).first()
            if f is None:
                return self.error(f"Cannot find a filter with ID: {filter_id}.")
            if f.stream is None or not isinstance(f.stream.altdata, dict):
                return self.error(
                    "The filter's stream has no altdata (collection/selector)."
                )
            survey = f.stream.altdata["collection"].split("_")[0]
            perms = {survey: f.stream.altdata["selector"]}
            # A filter can already carry unrelated altdata (a gcn_crossmatch or
            # lasair block) and still have no broker-side filter, so branch on
            # the broker filter id rather than on altdata being empty.
            stored = dict(f.altdata) if isinstance(f.altdata, dict) else {}
            boom_filter_id = (stored.get("boom") or {}).get("filter_id")
            try:
                if boom_filter_id is None:
                    resp = broker.broker_class.create_filter(
                        broker,
                        session,
                        name=f.name,
                        pipeline=body.altdata,
                        survey=survey,
                        permissions=perms,
                    )
                    f.broker_id = broker.id
                    new_fid = resp["active_fid"]
                    # Merged, not replaced: assigning a fresh dict here would drop
                    # whatever else the filter was configured with.
                    stored.update(
                        {
                            "boom": {"filter_id": resp["id"]},
                            "autoAnnotate": stored.get("autoAnnotate", True),
                            "autoFollowup": stored.get("autoFollowup", False),
                            "filters": [{"fid": new_fid, "version": body.filters}],
                        }
                    )
                    f.altdata = stored
                    flag_modified(f, "altdata")
                else:
                    resp = broker.broker_class.create_filter(
                        broker,
                        session,
                        boom_filter_id=boom_filter_id,
                        pipeline=body.altdata,
                    )
                    new_fid = resp["fid"]
                    f.altdata.setdefault("filters", []).append(
                        {"fid": new_fid, "version": body.filters}
                    )
                    flag_modified(f, "altdata")
            except Exception as e:
                return self.error(f"Error creating filter on {broker.name}: {e}")
            username = self.associated_user_object.username
            version = _version_info(f.altdata, new_fid)
            version["created_by"] = username
            if body.comment:
                version["comment"] = body.comment
            if boom_filter_id is None:
                # The crossmatch now uses this version's cuts, not its defaults.
                # Its UPDATE autoflushes altdata, so this runs after the edits above.
                _requeue_crossmatch(session, f)
            switch_error = None
            pending_switch = False
            if boom_filter_id is not None and body.set_as_active:
                try:
                    current = broker.broker_class.get_filters(
                        broker, session, boom_filter_id=boom_filter_id
                    )
                    if current.get("active"):
                        f.altdata["boom"]["pending_switch"] = {
                            "fid": new_fid,
                            "by": username,
                            "at": datetime.datetime.now(datetime.UTC).isoformat(),
                        }
                        pending_switch = True
                    else:
                        f.altdata["boom"].pop("pending_switch", None)
                        broker.broker_class.update_filter(
                            broker,
                            session,
                            boom_filter_id=boom_filter_id,
                            active=False,
                            active_fid=new_fid,
                            skip_validation=True,
                        )
                        _log_activation(f.altdata, new_fid, False, True, username)
                        _requeue_crossmatch(session, f)
                except Exception as e:
                    switch_error = (
                        "The version was saved but could not be made the active "
                        f"one: {e}"
                    )
            if broker.broker_class.implements()["validate_filter"]:
                _start_version_validation(session, broker, f, new_fid)
            else:
                session.commit()
            return self.success(
                data={
                    "id": f.id,
                    "fid": new_fid,
                    "switch_error": switch_error,
                    "pending_switch": pending_switch,
                }
            )

    @permissions(["Upload data"])
    def patch(
        self, broker_id: int, filter_id: int, *, body: BrokerFiltersPatchBody = None
    ):
        """
        ---
        summary: Update a broker filter
        description: Activate a version (``active``/``active_fid``, forwarded to
          the broker), comment on a version (``fid``/``comment``) or toggle
          autoAnnotate/autoSave/autoFollowup flags.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(BrokerFiltersPatchBody)
        with self.Session() as session:
            broker = _get_broker(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            f = session.scalars(
                Filter.select(self.current_user, mode="update").where(
                    Filter.id == int(filter_id)
                )
            ).first()
            if f is None or not isinstance(f.altdata, dict) or "boom" not in f.altdata:
                return self.error("Filter not found or not broker-managed.")
            boom_filter_id = (f.altdata.get("boom") or {}).get("filter_id")
            try:
                if (
                    "active" in body.model_fields_set
                    and "active_fid" in body.model_fields_set
                ):
                    # skyportal owns the activation gate: activate only if the
                    # selected version has a passing validation on record, or the
                    # user is an admin. BOOM then skips its own (slow) inline
                    # validation, so the toggle is fast.
                    if body.active:
                        verdict = _version_validation(f.altdata, body.active_fid) or {}
                        if (
                            verdict.get("passed") is not True
                            and not self.current_user.is_system_admin
                        ):
                            reason = verdict.get("message")
                            return self.error(
                                "This filter version must be validated before it "
                                "can be activated."
                                + (
                                    f" Last validation failed: {reason}"
                                    if reason
                                    else ""
                                )
                            )
                    if {
                        "previous_active_fid",
                        "previous_active",
                    } <= body.model_fields_set:
                        previous = {
                            "active_fid": body.previous_active_fid,
                            "active": body.previous_active,
                        }
                    else:
                        previous = broker.broker_class.get_filters(
                            broker, session, boom_filter_id=boom_filter_id
                        )
                    switching = body.active_fid != previous.get("active_fid")
                    broker.broker_class.update_filter(
                        broker,
                        session,
                        boom_filter_id=boom_filter_id,
                        active=body.active,
                        active_fid=body.active_fid,
                        skip_validation=True,
                    )
                    f.altdata["boom"].pop("pending_switch", None)
                    if switching or bool(body.active) != bool(previous.get("active")):
                        _log_activation(
                            f.altdata,
                            body.active_fid,
                            bool(body.active),
                            switching,
                            self.associated_user_object.username,
                        )
                        if switching:
                            _requeue_crossmatch(session, f)
                    flag_modified(f, "altdata")
                for flag in ("autoAnnotate", "autoFollowup", "movingObjects"):
                    if flag in body.model_fields_set:
                        f.altdata[flag] = getattr(body, flag)
                        flag_modified(f, "altdata")
                # autoSave is the UI's name for the column ingestion reads.
                if "autoSave" in body.model_fields_set:
                    f.autosave = bool(body.autoSave)
                # Groups whose members are not auto-saved (e.g. junk).
                if "autoSaveIgnoreGroupIds" in body.model_fields_set:
                    f.altdata["autoSaveIgnoreGroupIds"] = [
                        int(g) for g in (body.autoSaveIgnoreGroupIds or [])
                    ]
                    flag_modified(f, "altdata")
                # Also skip auto-save if a junk-group source lies within this many
                # arcsec (positional dedup for AGN / high-PM duplicates).
                if "autoSaveIgnoreRadius" in body.model_fields_set:
                    radius = body.autoSaveIgnoreRadius
                    if radius in (None, ""):
                        f.altdata.pop("autoSaveIgnoreRadius", None)
                    else:
                        f.altdata["autoSaveIgnoreRadius"] = float(radius)
                    flag_modified(f, "altdata")
                # Attribute auto-saves to a service user (must be in the group).
                if "autoSaveSaverId" in body.model_fields_set:
                    saver_id = body.autoSaveSaverId
                    if saver_id in (None, ""):
                        f.altdata.pop("autoSaveSaverId", None)
                    else:
                        saver_id = int(saver_id)
                        member = session.scalar(
                            sa.select(GroupUser).where(
                                GroupUser.user_id == saver_id,
                                GroupUser.group_id == f.group_id,
                            )
                        )
                        if member is None:
                            return self.error(
                                "autoSaveSaverId must be a member of the "
                                "filter's group."
                            )
                        f.altdata["autoSaveSaverId"] = saver_id
                    flag_modified(f, "altdata")
                # Comment posted on each auto-save.
                if "autoSaveComment" in body.model_fields_set:
                    comment = body.autoSaveComment
                    if comment in (None, ""):
                        f.altdata.pop("autoSaveComment", None)
                    else:
                        f.altdata["autoSaveComment"] = str(comment)
                    flag_modified(f, "altdata")
                # Links the filter to its auto-followup DefaultFollowupRequest.
                if "autoFollowupDefaultId" in body.model_fields_set:
                    default_id = body.autoFollowupDefaultId
                    if default_id in (None, ""):
                        f.altdata.pop("autoFollowupDefaultId", None)
                    else:
                        f.altdata["autoFollowupDefaultId"] = int(default_id)
                    flag_modified(f, "altdata")
                if "comment" in body.model_fields_set:
                    if not body.fid:
                        return self.error("fid is required to comment on a version.")
                    version = _version_info(f.altdata, body.fid)
                    if body.comment:
                        version["comment"] = body.comment
                    else:
                        version.pop("comment", None)
                    flag_modified(f, "altdata")
            except Exception as e:
                return self.error(f"Error updating filter on {broker.name}: {e}")
            session.commit()
            return self.success()

    @permissions(["Upload data"])
    def delete(self, broker_id: int, filter_id: int):
        """
        ---
        summary: Delete a broker filter
        description: Delete the skyportal Filter and (best-effort) its broker-side
          filter via the provider.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        with self.Session() as session:
            broker = _get_broker(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            f = session.scalars(
                Filter.select(self.current_user, mode="delete").where(
                    Filter.id == int(filter_id)
                )
            ).first()
            if f is None:
                return self.error(f"Cannot find a filter with ID: {filter_id}.")
            user = self.associated_user_object
            is_group_admin = session.scalar(
                sa.select(GroupUser).where(
                    GroupUser.group_id == f.group_id,
                    GroupUser.user_id == user.id,
                    GroupUser.admin.is_(True),
                )
            )
            if not is_group_admin and not {"System admin", "Manage groups"} & set(
                user.permissions
            ):
                return self.error(
                    "Insufficient permissions: must be a group admin or system "
                    "admin to delete a filter.",
                    status=403,
                )
            delete_filter_on_broker(broker, f, session)
            session.delete(f)
            session.commit()
            return self.success()


class BrokerFilterCatalogHandler(BaseHandler):
    @auth_or_token
    async def get(self, *, query: BrokerFilterCatalogGetQuery = None):
        """
        ---
        summary: List filters and their broker
        description: Paginated list of the skyportal Filters accessible to the
          user, optionally restricted to the ones attached to no broker.
        tags:
          - brokers
          - filters
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        query = self.parse_query(BrokerFilterCatalogGetQuery)

        n_per_page = min(max(query.numPerPage, 1), MAX_FILTERS_PER_PAGE)
        page_number = max(query.pageNumber, 1)

        name = query.name
        group_id = query.groupID
        stream_id = query.streamID
        broker_id = query.brokerID
        try:
            if broker_id and broker_id != "none":
                broker_id = int(broker_id)
        except ValueError:
            return self.error("brokerID must be an integer.")

        async with self.AsyncSession() as session:
            stmt = Filter.select(self.current_user).distinct()
            if broker_id == "none":
                stmt = stmt.where(Filter.broker_id.is_(None))
            elif broker_id:
                stmt = stmt.where(Filter.broker_id == broker_id)
            if name:
                stmt = stmt.where(Filter.name.ilike(f"%{name}%"))
            if group_id:
                stmt = stmt.where(Filter.group_id == group_id)
            if stream_id:
                stmt = stmt.where(Filter.stream_id == stream_id)

            total_matches = await session.scalar(
                sa.select(sa.func.count()).select_from(stmt.subquery())
            )
            offset = (page_number - 1) * n_per_page
            if query.sortBy == "active":
                filters = (
                    await session.scalars(stmt.order_by(Filter.name, Filter.id))
                ).all()
                active = await _broker_filter_states(self, session, filters)
                rank = (
                    {True: 0, False: 1}
                    if query.sortOrder == "desc"
                    else {False: 0, True: 1}
                )
                filters = sorted(filters, key=lambda f: rank.get(active.get(f.id), 2))[
                    offset : offset + n_per_page
                ]
            else:
                order = (
                    (Filter.name.desc(), Filter.id.desc())
                    if query.sortOrder == "desc"
                    else (Filter.name, Filter.id)
                )
                filters = (
                    await session.scalars(
                        stmt.order_by(*order).limit(n_per_page).offset(offset)
                    )
                ).all()
                active = await _broker_filter_states(self, session, filters)
            user = self.associated_user_object
            manages_groups = bool(
                {"System admin", "Manage groups"} & set(user.permissions)
            )
            admin_group_ids = set()
            if not manages_groups:
                admin_group_ids = set(
                    (
                        await session.scalars(
                            sa.select(GroupUser.group_id).where(
                                GroupUser.user_id == user.id,
                                GroupUser.admin.is_(True),
                            )
                        )
                    ).all()
                )
            return self.success(
                data={
                    "filters": [
                        {
                            "id": f.id,
                            "name": f.name,
                            "group_id": f.group_id,
                            "stream_id": f.stream_id,
                            "broker_id": f.broker_id,
                            "autosave": f.autosave,
                            "altdata": f.altdata,
                            "group_admin": manages_groups
                            or f.group_id in admin_group_ids,
                            "can_delete": manages_groups
                            or f.group_id in admin_group_ids
                            or f.created_by_id == user.id,
                            "active": active.get(f.id),
                        }
                        for f in filters
                    ],
                    "totalMatches": int(total_matches),
                }
            )


class BrokerFilterAttachHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(self, filter_id: int, *, body: BrokerFilterAttachBody = None):
        """
        ---
        summary: Attach a filter to a broker
        description: Bind an unattached skyportal Filter to a broker.
        tags:
          - brokers
          - filters
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        broker_id = self.parse_body(BrokerFilterAttachBody).broker_id
        async with self.AsyncSession() as session:
            broker = await _get_broker_async(self, session, broker_id)
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if broker.broker_class.filter_kind == "none":
                return self.error(f"Broker {broker.name} does not accept filters.")
            f = (
                await session.scalars(
                    Filter.select(self.current_user, mode="update").where(
                        Filter.id == int(filter_id)
                    )
                )
            ).first()
            if f is None:
                return self.error(f"Cannot find a filter with ID: {filter_id}.")
            if f.broker_id not in (None, broker.id):
                return self.error("This filter is already attached to a broker.")
            f.broker_id = broker.id
            await session.commit()
            return self.success(data={"id": f.id, "broker_id": f.broker_id})


class BrokerCredentialHandler(BaseHandler):
    """A user's own credentials for a broker: set by the user and never handed
    back, so nobody else, admins included, reads them through the API."""

    async def own_credentials(self, session, broker_id):
        return await session.scalar(
            sa.select(BrokerCredential).where(
                BrokerCredential.broker_id == broker_id,
                BrokerCredential.user_id == self.associated_user_object.id,
            )
        )

    @staticmethod
    async def available_topics(broker, row):
        """Topics the provider reports for these credentials, ``None`` when it has
        no notion of topics at all."""
        lister = getattr(broker.broker_class, "available_topics", None)
        if lister is None:
            return None
        return await IOLoop.current().run_in_executor(
            None, lister, broker, row.as_credential_set() if row is not None else None
        )

    @auth_or_token
    async def get(self, broker_id: int, action: str | None = None):
        """
        ---
        summary: Get your credentials for a broker
        description: Reports which fields are set and how the account is routed.
          The credentials themselves are never returned.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        async with self.AsyncSession() as session:
            broker = await session.scalar(
                sa.select(Broker).where(Broker.id == broker_id)
            )
            row = await self.own_credentials(session, broker_id)
            if action == "topics":
                if broker is None:
                    return self.error(f"No broker with id {broker_id}")
                try:
                    topics = await self.available_topics(broker, row)
                except Exception as e:
                    return self.error(f"Could not list topics: {e}")
                if topics is None:
                    return self.error(
                        f"{broker.broker_classname} does not list topics."
                    )
                return self.success(data={"topics": topics})
            if row is None:
                return self.success(data=None)
            secret_fields = set(
                broker.broker_class.user_credential_secret_fields() if broker else []
            )
            altdata = row.altdata
            return self.success(
                data={
                    "id": row.id,
                    "broker_id": row.broker_id,
                    "topics": row.topics or [],
                    "topic_filter_ids": row.topic_filter_ids or {},
                    "topic_status": row.topic_status or {},
                    "stream_epoch": row.stream_epoch or 0,
                    # Secrets report presence only; the rest prefill the form.
                    "credentials": {
                        k: v for k, v in altdata.items() if k not in secret_fields
                    },
                    "secrets_set": sorted(k for k in secret_fields if altdata.get(k)),
                }
            )

    @auth_or_token
    async def post(self, broker_id: int, action: str | None = None):
        """
        ---
        summary: Replay a broker's stream from the start
        description: Bumps the replay epoch, which suffixes the consumer group.
          The upstream holds no offset for a group it has not seen, so the next
          run reads from the earliest message it still retains rather than from
          where the last one stopped. Resets the caller's own account, or the
          broker's shared one when they have no credentials and administer it.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        if action != "replay":
            return self.error(f"Unknown credential action '{action}'")
        async with self.AsyncSession() as session:
            broker = await session.scalar(
                sa.select(Broker).where(Broker.id == broker_id)
            )
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not getattr(broker.broker_class, "supports_replay", False):
                return self.error(f"{broker.broker_classname} cannot replay a stream.")
            row = await self.own_credentials(session, broker_id)
            if row is not None:
                row.stream_epoch = next_stream_epoch(row.stream_epoch)
                epoch, scope = row.stream_epoch, "user"
            else:
                if not self.current_user.is_system_admin:
                    return self.error(
                        "You have no credentials for this broker to replay. "
                        "Set them first, or ask an admin to replay the shared "
                        "account."
                    )
                altdata = copy.deepcopy(broker.altdata or {})
                kafka = altdata.setdefault("kafka", {})
                kafka["stream_epoch"] = next_stream_epoch(kafka.get("stream_epoch"))
                broker.altdata = altdata
                epoch, scope = kafka["stream_epoch"], "broker"
            await session.commit()
        log(
            f"broker {broker_id}: {scope} stream replay requested by user "
            f"{self.associated_user_object.id}, epoch now {epoch}"
        )
        return self.success(data={"stream_epoch": epoch, "scope": scope})

    @auth_or_token
    async def put(
        self,
        broker_id: int,
        action: str | None = None,
        *,
        body: BrokerCredentialBody = None,
    ):
        """
        ---
        summary: Set your credentials for a broker
        description: Creates or updates the calling user's own credentials.
          Omitted secrets keep their stored value, so routing can be edited by a
          client that never receives them.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        params = self.parse_body(BrokerCredentialBody)
        async with self.AsyncSession() as session:
            broker = await session.scalar(
                sa.select(Broker).where(Broker.id == broker_id)
            )
            if broker is None:
                return self.error(f"No broker with id {broker_id}")

            row = await self.own_credentials(session, broker_id)
            if row is None:
                row = BrokerCredential(
                    broker_id=broker_id, user_id=self.associated_user_object.id
                )
                session.add(row)

            incoming = params.credentials or {}
            if params.replace_credentials:
                row.altdata = dict(incoming)
            else:
                # A blank value keeps what is stored, as merge_altdata does.
                row.altdata = row.altdata | {
                    k: v for k, v in incoming.items() if v not in (None, "")
                }

            if params.topics is not None:
                # A topic that does not exist subscribes fine and stays silent.
                if params.topics:
                    try:
                        available = await self.available_topics(broker, row)
                    except Exception as e:
                        return self.error(f"Could not verify topics: {e}")
                    unknown = sorted(set(params.topics) - set(available or ()))
                    if available is not None and unknown:
                        return self.error(
                            f"Unknown topic(s) for your account: "
                            f"{', '.join(unknown)}. "
                            f"Available: {', '.join(sorted(available)) or 'none'}"
                        )
                row.topics = params.topics
            if params.topic_filter_ids is not None:
                routing = {str(k): v for k, v in params.topic_filter_ids.items()}
                # Routing for a topic nobody subscribes to does nothing here.
                subscribed = set(row.topics or ())
                routing = {k: v for k, v in routing.items() if k in subscribed}
                wanted = {fid for ids in routing.values() for fid in ids}
                if wanted:
                    allowed = (
                        await session.scalars(
                            Filter.select(self.current_user).where(
                                Filter.id.in_(wanted)
                            )
                        )
                    ).all()
                    forbidden = sorted(wanted - {f.id for f in allowed})
                    if forbidden:
                        return self.error(
                            f"Cannot route to filter(s) {forbidden}: "
                            "no such filter, or not accessible to you."
                        )
                row.topic_filter_ids = routing

            await session.commit()
            return self.success(data={"id": row.id})

    @auth_or_token
    async def delete(self, broker_id: int, action: str | None = None):
        """
        ---
        summary: Delete your credentials for a broker
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        async with self.AsyncSession() as session:
            row = await self.own_credentials(session, broker_id)
            if row is None:
                return self.error("No credentials to delete")
            await session.delete(row)
            await session.commit()
            return self.success()


class BrokerFilterBackfillHandler(BaseHandler):
    """Ingest what the broker's own store still holds for a filter.

    Separate from the stream, which only reaches as far back as the broker
    retains it, and from ``brokers.ingest_enabled``, which this does not need.
    """

    @permissions(["Upload data"])
    async def post(
        self,
        broker_id: int,
        filter_id: int,
        *,
        body: BrokerFilterBackfillBody = None,
    ):
        """
        ---
        summary: Backfill a filter from its broker
        description: Queues a one-off ingest of the objects the broker already
          holds for this filter, paced to the upstream call allowance. Returns
          once queued, not once finished.
        tags:
          - brokers
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        params = self.parse_body(BrokerFilterBackfillBody)
        cap = cfg.get("brokers.backfill.limit", 1000)
        limit = min(params.limit or cap, cap)
        if limit < 1:
            return self.error("limit must be at least 1")

        async with self.AsyncSession() as session:
            broker = await session.scalar(
                sa.select(Broker).where(Broker.id == broker_id)
            )
            if broker is None:
                return self.error(f"No broker with id {broker_id}")
            if not broker.active:
                return self.error(f"Broker {broker.name} is not active")
            if not getattr(broker.broker_class, "supports_backfill", False):
                return self.error(
                    f"{broker.broker_classname} cannot backfill a filter."
                )
            filter_row = await session.scalar(
                Filter.select(self.current_user).where(Filter.id == filter_id)
            )
            if filter_row is None:
                return self.error(
                    f"No filter with id {filter_id}, or it is not accessible to you."
                )
            if filter_row.broker_id != broker.id:
                return self.error(
                    f"Filter {filter_id} is not attached to broker {broker_id}."
                )
            if broker.broker_class.backfill_query(filter_row) is None:
                return self.error(
                    f"Filter {filter_id} has no saved query to backfill from."
                )
            user_id = self.associated_user_object.id
            try:
                await session.run_sync(
                    lambda sync_session: own_upstream_token(
                        sync_session, broker, user_id
                    )
                )
            except ValueError as e:
                return self.error(str(e))

        accepted, message = await IOLoop.current().run_in_executor(
            None,
            lambda: enqueue_backfill(
                broker_id,
                filter_id,
                self.associated_user_object.id,
                limit=limit,
            ),
        )
        if not accepted:
            return self.error(message)
        return self.success(data={"limit": limit})
