import asyncio
import base64
import datetime
import functools
import io
import json
import operator  # noqa: F401
import re
import time
import traceback
from json.decoder import JSONDecodeError
from typing import Annotated, Any, Literal

import arrow
import astropy
import astropy.units as u
import conesearch_alchemy as ca
import healpix_alchemy as ha
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import python_http_client.exceptions
import sqlalchemy as sa
from astroplan import (
    AirmassConstraint,
    AtNightConstraint,
    Observer,
    is_event_observable,
)
from astropy.coordinates import Angle, EarthLocation
from astropy.time import Time
from dateutil.parser import isoparse
from marshmallow import Schema
from marshmallow.exceptions import ValidationError
from matplotlib import dates
from pydantic import BaseModel, ConfigDict, Field
from skyportal_py_models.sources import (
    SourceCopyPhotometryPostBody,
    SourceDeleteBody,
    SourceGetQuery,
    SourceNotificationPostBody,
    SourceObservabilityPlotGetQuery,
    SourcePatchBody,
    SourcePostBody,
    SurveyThumbnailPostBody,
)
from sqlalchemy import or_
from sqlalchemy.orm import (
    selectinload,
)
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.sql import bindparam, text
from tornado.ioloop import IOLoop
from twilio.base.exceptions import TwilioException

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.app.model_util import recursive_to_dict
from baselayer.app.models import AsyncVerifiedSession
from baselayer.log import make_log

from ...broker_apis.interface import collect_found_by
from ...models import (
    Allocation,
    Annotation,
    Broker,
    Candidate,
    ClassicalAssignment,
    Classification,
    Comment,
    DBSession,
    FacilityTransaction,
    Filter,
    FollowupRequest,
    Galaxy,
    GcnEvent,
    GcnEventObj,
    Group,
    GroupUser,
    Instrument,
    Obj,
    ObjAnalysis,
    ObjTag,
    ObservingRun,
    PhotometricSeries,
    Photometry,
    Source,
    SourceLabel,
    SourceNotification,
    SourceView,
    Spectrum,
    Stream,
    Telescope,
    Thumbnail,
    TNSRetrievalRequest,
    Token,
    User,
    serialize_obj_tag,
)
from ...utils.asynchronous import run_async
from ...utils.cache import Cache, cache_folder, dict_to_bytes
from ...utils.calculations import great_circle_distance
from ...utils.data_access import (
    accessible_group_ids_async,
    any_group_auto_publishes,
    auto_source_publishing,
    auto_source_publishing_async,
)
from ...utils.embedding_store import delete_embedding
from ...utils.naive_datetime import UTCTZnaiveDateTime, utcnow_naive
from ...utils.offset import (
    ALL_NGPS_SNCOSMO_BANDS,
    _calculate_best_position_for_offset_stars,
    facility_parameters,
    finding_charts_cache,
    get_finding_chart,
    get_nearby_offset_stars,
    source_image_parameters,
)
from ...utils.parse import get_page_and_n_per_page
from ...utils.scout_ephemeris import (
    position_at as scout_position_at,
)
from ...utils.scout_ephemeris import (
    tdes_from_annotation,
)
from ...utils.scout_ingest import ANNOTATION_ORIGIN as SCOUT_ANNOTATION_ORIGIN
from ...utils.sizeof import SIZE_WARNING_THRESHOLD, sizeof
from ...utils.survey import (
    instrument_name,
    match_radius_arcsec,
    survey_from_object_id,
)
from ...utils.sync_marker import (
    SyncMarkerRefused,
    assert_marker_scoped_to_link,
    expect_marker_kind,
    refuse_own_marker,
    require_bot_for_marker,
    resolve_sync_bot_link,
)
from ...utils.thumbnail import latest_thumbnails
from ..base import BaseHandler
from .broker import get_gaia_broker
from .candidate.candidate import (
    serialize_comment,
    update_healpix_if_relevant,
    update_redshift_history_if_relevant,
    update_summary_history_if_relevant,
    update_withhold_from_tns_if_relevant,
)
from .color_mag import get_color_mag
from .filter import LIST_FIELDS as FILTER_LIST_FIELDS
from .photometry import (
    add_external_photometry,
    load_readable_annotations,
    serialize,
)
from .sources import _annotation_filter_hint, get_sources

ObjId = Annotated[
    str, Field(description="ID of object to generate observability plot for")
]

MAX_SOURCES_PER_PAGE = 500
MAX_NUM_DAYS_USING_LOCALIZATION = 31 * 12 * 10  # 10 years
DUPLICATE_RADIUS_ARCSEC = 4.0
_, cfg = load_env()
PHOT_DETECTION_THRESHOLD = cfg["misc.photometry_detection_threshold_nsigma"]
log = make_log("api/source")
offset_stars_cache = Cache(
    cache_dir=f"{cache_folder}/offset_stars",
    max_age=cfg.get("misc.minutes_to_keep_offset_stars_cache", 60) * 60,
)


def confirmed_in_gcn_status_to_str(status):
    """Map a stored GcnEventObj.status onto the word the UI displays."""
    return {
        "confirmed": "highlighted",
        "rejected": "rejected",
        "ambiguous": "ambiguous",
        "pending": "pending",
    }.get(status, "not vetted")


def remove_obj_thumbnails(obj_id):
    log(f"removing existing public_url thumbnails for {obj_id}")
    with DBSession() as session:
        existing_thumbnails = session.scalars(
            sa.select(Thumbnail).where(
                Thumbnail.obj_id == obj_id,
                Thumbnail.type.in_(
                    ["ps1", "sdss", "ls", "sm", "hst", "chandra", "jwst"]
                ),
            )
        )
        for thumbnail in existing_thumbnails:
            session.delete(thumbnail)
        session.commit()


async def check_if_obj_has_photometry(obj_id, user, session):
    """
    Check if an object has photometry that is
    accessible to the current user.
    This includes regular (individual point)
    photometry and also photometric series.

    Parameters
    ----------
    obj_id: str
        The ID of the object to check.
    user: baselayer.app.models.User
        The user to check.
    session: sqlalchemy.orm.session.Session
        The session to use to query the database.

    Returns
    -------
    bool
        True if the object has photometry that is accessible to the current user.
    """
    phot = await session.scalar(
        Photometry.select(user, columns=[Photometry.id]).where(
            Photometry.obj_id == obj_id
        )
    )
    if phot is None:
        phot_series = await session.scalar(
            PhotometricSeries.select(user, columns=[PhotometricSeries.id]).where(
                PhotometricSeries.obj_id == obj_id
            )
        )
    else:
        phot_series = None

    return phot is not None or phot_series is not None


async def _get_vla_rubin_alert(obj, user, session):
    if (
        obj.ra is None
        or obj.dec is None
        or not (0 <= obj.ra <= 360 and -46 < obj.dec <= 90)
        or (
            (obj.origin or "").upper() != "LSST"
            and survey_from_object_id(obj.id) != "LSST"
        )
    ):
        return None

    candid = Photometry.altdata["candid"].astext
    # Older Lasair light curves can carry an epoch-derived placeholder ID.
    valid_candid = sa.and_(
        candid.op("~")(r"^[1-9][0-9]{0,18}$"),
        candid
        != sa.cast(
            sa.cast(sa.func.round(Photometry.mjd * 1_000_000), sa.BigInteger),
            sa.String,
        ),
    )
    # Use the earliest available Rubin detection for the date, even when a
    # later detection is the first one with a stored native alert ID.
    result = await session.execute(
        Photometry.select(
            user,
            columns=[
                sa.func.min(Photometry.mjd).over(),
                sa.case((valid_candid, candid)),
            ],
        )
        .join(Instrument, Photometry.instrument_id == Instrument.id)
        .where(
            Photometry.obj_id == obj.id,
            Instrument.name == instrument_name("LSST"),
            Photometry.origin != "fp",
            Photometry.flux > -float("inf"),
            Photometry.flux < float("inf"),
            Photometry.mjd > -float("inf"),
            Photometry.mjd < float("inf"),
        )
        .order_by(valid_candid.desc().nulls_last(), Photometry.mjd, Photometry.id)
        .limit(1)
    )
    detection = result.one_or_none()
    if detection is None:
        return None
    first_mjd, alert_id = detection

    if alert_id is None:
        # Older ingest paths retained the ID on the passing candidate only.
        alert_filter = sa.orm.aliased(Filter)
        alert_id = await session.scalar(
            Candidate.select(user, columns=[Candidate.passing_alert_id])
            .join(alert_filter, Candidate.filter_id == alert_filter.id)
            .join(Stream, alert_filter.stream_id == Stream.id)
            .join(Broker, alert_filter.broker_id == Broker.id)
            .where(
                Candidate.obj_id == obj.id,
                Candidate.passing_alert_id > 0,
                Stream.altdata["collection"].astext == "LSST_alerts",
                Broker.broker_classname.in_(
                    ["BABAMULBROKER", "BOOMBROKER", "FINKBROKER"]
                ),
            )
            .order_by(Candidate.passed_at, Candidate.id)
            .limit(1)
        )
    if alert_id is None:
        return None

    # Round before wrapping so a coordinate near 360 degrees starts at 00h.
    ra = Angle((round(obj.ra * 240, 1) % 86400) / 3600, unit=u.hourangle)
    first_alert = Time(first_mjd, format="mjd")
    return {
        "id": str(alert_id),
        "ra": ra.to_string(sep=":", precision=1, pad=True),
        "dec": Angle(obj.dec, unit=u.deg).to_string(
            sep=":", precision=1, pad=True, alwayssign=True
        ),
        "first_alert_date": first_alert.to_value("iso", subfmt="date"),
        "first_alert_at": f"{first_alert.isot}Z",
    }


async def get_source(
    obj_id,
    user_id,
    session,
    tns_name=None,
    include_thumbnails=False,
    include_comments=False,
    include_analyses=False,
    include_photometry=False,
    deduplicate_photometry=False,
    include_photometry_exists=False,
    include_spectrum_exists=False,
    include_comment_exists=False,
    include_period_exists=False,
    include_detection_stats=False,
    include_labellers=False,
    is_token_request=False,
    include_requested=False,
    requested_only=False,
    include_color_mag=False,
    include_gcn_crossmatches=False,
    include_gcn_notes=False,
    include_candidates=False,
    include_associated_objs=False,
    include_tags=False,
    include_super_objs=False,
):
    """Query source from database.
    obj_id: int
        Source ID
    user_id : int
        SkyPortal ID of User posting the GcnEvent
    session: sqlalchemy.Session
        Database session for this transaction
    See Source Handler for optional arguments
    """
    user = await session.scalar(sa.select(User).where(User.id == user_id))
    # Resolve this lazy property up front so the concurrent tasks below can
    # use it without touching the (detached) user in another session.
    is_admin = user.is_admin

    if obj_id in [None, ""] and tns_name in [None, ""]:
        raise ValueError("Either obj_id or tns_name must be provided")

    options = []
    if include_thumbnails:
        options.append(selectinload(Obj.thumbnails))
    if include_detection_stats:
        options.append(selectinload(Obj.photstats))

    stmt = Obj.select(user, options=options)

    if obj_id not in [None, ""]:
        stmt = stmt.where(Obj.id == str(obj_id).strip())
    if tns_name not in [None, ""]:
        stmt = stmt.where(
            sa.or_(
                Obj.tns_name == str(tns_name).strip(),
                Obj.tns_name == str(tns_name).strip().replace(" ", ""),
            )
        )

    s = await session.scalar(stmt)
    if s is None:
        raise ValueError("Source not found")

    # Meta-object aggregation: when include_super_objs is set, expand to every
    # Obj linked to this one through a SuperObj so the per-source data products
    # (comments, annotations, classifications) are returned as one
    # provenance-tagged union. Defaults to just this obj. RLS is preserved
    # because each .select(user) still filters per row.
    from ...models import SuperObj  # local import to avoid cycles

    aggregated_obj_ids = {obj_id}
    if include_super_objs:
        agg_super_objs_result = await session.scalars(
            sa.select(SuperObj)
            .options(selectinload(SuperObj.objs))
            .where(SuperObj.objs.any(Obj.id == obj_id))
        )
        for super_obj in agg_super_objs_result.unique().all():
            aggregated_obj_ids.update({o.id for o in super_obj.objs})

    # Convert to a plain dict first so that the deduplication below operates on
    # copied data rather than on the SQLAlchemy-tracked relationship collection.
    #
    # Otherwise, a line like
    #
    #   source_info["thumbnails"] = list(latest_by_type.values())
    #
    # mutates the collection.
    #
    # (Longer explanation of why that is a problem: SQLAlchemy detects
    # that some Thumbnail objects were removed from the collection. It
    # then tries to orphan those removed thumbnails by setting their
    # obj_id = NULL during the next autoflush, violating that
    # field's NOT NULL constraint.)
    source_info = s.to_dict()
    # Re-add the internal_key stripped from Obj.to_dict: the frontend's websocket
    # refresh maps a broadcast obj_key back to this loaded source by internal_key.
    source_info["internal_key"] = s.internal_key

    # Keep the latest Thumbnail per (survey, type) across the SuperObj-linked objs,
    # so a ZTF source also surfaces its linked LSST cutouts, each carrying its
    # survey for per-survey labeling. All-sky archival cutouts (sdss/ps1/...) are
    # survey-independent, so dedupe those on type alone.
    if include_thumbnails:
        thumbnails = await session.scalars(
            Thumbnail.select(user).where(Thumbnail.obj_id.in_(aggregated_obj_ids))
        )
        source_info["thumbnails"] = latest_thumbnails(thumbnails.all())

    point = ca.Point(ra=s.ra, dec=s.dec)

    # The per-source lookups below are mutually independent. Run them
    # concurrently -- each in its own session, since a single AsyncSession
    # can't multiplex queries -- to collapse several serial DB round-trips
    # (including two spatial cone searches) into roughly one.
    async def _followup_requests():
        async with AsyncVerifiedSession(user) as fsession:
            result = await fsession.scalars(
                FollowupRequest.select(
                    user,
                    options=[
                        selectinload(FollowupRequest.allocation).selectinload(
                            Allocation.instrument
                        ),
                        selectinload(FollowupRequest.allocation).selectinload(
                            Allocation.group
                        ),
                        selectinload(FollowupRequest.requester),
                        selectinload(FollowupRequest.watchers),
                        selectinload(FollowupRequest.transactions).load_only(
                            FacilityTransaction.response
                        ),
                    ],
                )
                .where(FollowupRequest.obj_id == obj_id)
                .where(FollowupRequest.status != "deleted")
            )
            data = []
            for req in result.unique().all():
                req_data = req.to_dict()
                transactions = []
                if is_admin:
                    for transaction in req.transactions:
                        try:
                            transactions.append(
                                json.loads(transaction.response["content"])
                            )
                        except Exception:
                            continue
                req_data["transactions"] = transactions
                data.append(req_data)
            return data

    async def _galaxies():
        # nearby galaxies (within 10 arcsecs)
        # A moving object's position is one epoch's, so a positional match says
        # nothing about association.
        if s.is_roid:
            return None
        async with AsyncVerifiedSession(user) as gsession:
            result = await gsession.scalars(
                Galaxy.select(user).where(Galaxy.within(point, 10 / 3600))
            )
            galaxies = result.unique().all()
            return list({galaxy.name for galaxy in galaxies}) if galaxies else None

    async def _duplicates():
        # nearby objects (within DUPLICATE_RADIUS_ARCSEC, less for space-based pairs)
        # Coincidence with a moving object is a transit, not a duplicate: it is
        # only ever at these coordinates at this epoch.
        if s.is_roid:
            return []
        async with AsyncVerifiedSession(user) as dsession:
            duplicate_objs = (
                Obj.select(user)
                .where(Obj.within(point, DUPLICATE_RADIUS_ARCSEC / 3600))
                .where(Obj.id != s.id)
                # ... and a moving object passing through is not a duplicate of
                # whatever it passed. `isnot(True)` also covers pre-existing nulls.
                .where(Obj.is_roid.isnot(True))
                .subquery()
            )
            result = await dsession.scalars(
                Source.select(user)
                .options(selectinload(Source.obj))
                .join(duplicate_objs, Source.obj_id == duplicate_objs.c.id)
            )
            # multiple sources per obj -> dedupe on unique obj_id keys
            duplicates = list(
                {
                    dup.obj_id: {
                        "obj_id": dup.obj_id,
                        "ra": dup.obj.ra,
                        "dec": dup.obj.dec,
                        "survey": survey_from_object_id(dup.obj_id),
                    }
                    for dup in result.unique().all()
                }.values()
            )
            for dup in duplicates:
                dup["separation"] = (
                    great_circle_distance(s.ra, s.dec, dup["ra"], dup["dec"]) * 3600
                )  # arcsec
            return sorted(
                (
                    dup
                    for dup in duplicates
                    if dup["separation"]
                    <= match_radius_arcsec(s.id, dup["obj_id"], DUPLICATE_RADIUS_ARCSEC)
                ),
                key=lambda x: x["separation"],
            )

    (
        source_info["followup_requests"],
        source_info["galaxies"],
        source_info["duplicates"],
    ) = await asyncio.gather(_followup_requests(), _galaxies(), _duplicates())

    # Assignments store ORM objects (serialized downstream), so keep them on
    # the caller's still-open session rather than a task-local one.
    assignments_result = await session.scalars(
        ClassicalAssignment.select(
            user,
            options=[
                selectinload(ClassicalAssignment.run)
                .selectinload(ObservingRun.instrument)
                .selectinload(Instrument.telescope),
                # Carries the requester's name with the assignment, so the
                # page showing it does not have to pull the whole user table to
                # resolve one id.
                selectinload(ClassicalAssignment.requester),
            ],
        ).where(ClassicalAssignment.obj_id == obj_id)
    )
    # Project the requester down to a name. Serializing the User itself would
    # put contact details, and preferences on a page anyone
    # with access to the source can read -- and load_only cannot be relied on
    # to prevent it, since the User is often already loaded in this session.
    source_info["assignments"] = []
    for assignment in assignments_result.unique().all():
        assignment_info = assignment.to_dict()
        assignment_info["requester"] = (
            {
                "id": assignment.requester.id,
                "username": assignment.requester.username,
            }
            if assignment.requester is not None
            else None
        )
        source_info["assignments"].append(assignment_info)

    if "photstats" in source_info:
        photstats = source_info["photstats"]
        for photstat in photstats:
            if (
                hasattr(photstat, "first_detected_mjd")
                and photstat.first_detected_mjd is not None
            ):
                source_info["first_detected"] = Time(
                    photstat.first_detected_mjd, format="mjd"
                ).isot
            if (
                hasattr(photstat, "last_detected_mjd")
                and photstat.last_detected_mjd is not None
            ):
                source_info["last_detected"] = Time(
                    photstat.last_detected_mjd, format="mjd"
                ).isot

    if s.host_id:
        host = await session.scalar(
            Galaxy.select(session.user_or_token).where(Galaxy.id == s.host_id)
        )
        if host is not None:
            set_committed_value(s, "host", host)
            source_info["host"] = host.to_dict()
            source_info["host_offset"] = s.host_offset.deg * 3600.0
            host_distance = s.host_distance
            # kpc: the separation is computed from Mpc distances, and the
            # frontend labels this field kpc.
            source_info["host_distance"] = (
                host_distance.to(u.kpc).value if host_distance is not None else None
            )

    if is_token_request:
        sv = SourceView(
            obj_id=obj_id,
            username_or_token_id=user.id,
            is_token=True,
        )
        session.add(sv)
        source_info = recursive_to_dict(source_info)
        await session.commit()

    if include_comments:
        comments_result = await session.scalars(
            Comment.select(
                user,
                options=[
                    selectinload(Comment.author),
                    selectinload(Comment.groups),
                ],
            )
            .where(Comment.obj_id.in_(aggregated_obj_ids))
            .where(Comment.channel.is_(None))
        )
        comments = comments_result.unique().all()
        source_info["comments"] = sorted(
            map(serialize_comment, comments),
            key=lambda x: x["created_at"],
            reverse=True,
        )
    if include_analyses:
        analyses_result = await session.scalars(
            ObjAnalysis.select(user).where(ObjAnalysis.obj_id == obj_id)
        )
        analyses = analyses_result.unique().all()
        source_info["analyses"] = []
        for analysis in analyses:
            analysis_dict = recursive_to_dict(analysis)
            if analysis_dict.get("analysis_parameters"):
                analysis_dict["analysis_parameters"].pop("openai_api_key", None)
            source_info["analyses"].append(analysis_dict)
    if include_period_exists:
        annotations_period_result = await session.scalars(
            Annotation.select(user).where(Annotation.obj_id == obj_id)
        )
        annotations_for_period = annotations_period_result.all()
        period_str_options = ["period", "Period", "PERIOD"]
        source_info["period_exists"] = any(
            isinstance(an.data, dict) and period_str in an.data
            for an in annotations_for_period
            for period_str in period_str_options
        )
    if include_labellers:
        labels_subquery = (
            SourceLabel.select(session.user_or_token)
            .where(SourceLabel.obj_id == obj_id)
            .subquery()
        )

        labellers_result = await session.scalars(
            User.select(session.user_or_token).join(
                labels_subquery,
                User.id == labels_subquery.c.labeller_id,
            )
        )
        users_labellers = labellers_result.unique().all()
        source_info["labellers"] = [user.to_dict() for user in users_labellers]

    # One lookup, and only for an object whose TNS flag has ever been touched.
    if source_info.get("withhold_from_tns_set_by_id") is not None:
        setter = await session.scalar(
            User.select(session.user_or_token).where(
                User.id == source_info["withhold_from_tns_set_by_id"]
            )
        )
        source_info["withhold_from_tns_set_by"] = (
            setter.to_dict() if setter is not None else None
        )

    tns_request = await session.scalar(
        TNSRetrievalRequest.select(session.user_or_token)
        .where(TNSRetrievalRequest.obj_id == s.id)
        .order_by(TNSRetrievalRequest.created_at.desc())
        .limit(1)
    )
    source_info["tns_request"] = (
        tns_request.to_dict() if tns_request is not None else None
    )

    annotations_result = await session.scalars(
        Annotation.select(user)
        .options(selectinload(Annotation.author))
        .where(Annotation.obj_id.in_(aggregated_obj_ids))
    )
    annotations = sorted(
        annotations_result.unique().all(),
        key=lambda x: x.origin,
    )
    source_info["annotations"] = [
        {**annotation.to_dict(), "type": "source"} for annotation in annotations
    ]
    readable_classifications_result = await session.scalars(
        Classification.select(user)
        .options(
            selectinload(Classification.groups),
            selectinload(Classification.votes),
            selectinload(Classification.edits),
        )
        .where(Classification.obj_id.in_(aggregated_obj_ids))
    )
    readable_classifications = readable_classifications_result.unique().all()

    readable_classifications_json = []
    for classification in readable_classifications:
        classification_dict = classification.to_dict()
        classification_dict["groups"] = [g.to_dict() for g in classification.groups]
        classification_dict["votes"] = [g.to_dict() for g in classification.votes]
        classification_dict["edits"] = [e.to_dict() for e in classification.edits]
        readable_classifications_json.append(classification_dict)

    source_info["classifications"] = readable_classifications_json
    source_info["gal_lat"] = s.gal_lat_deg
    source_info["gal_lon"] = s.gal_lon_deg
    source_info["luminosity_distance"] = s.luminosity_distance
    source_info["dm"] = s.dm
    source_info["angular_diameter_distance"] = s.angular_diameter_distance
    source_info["ebv"] = s.ebv

    if include_photometry:
        photometry_result = await session.scalars(
            Photometry.select(
                user,
                options=[
                    selectinload(Photometry.instrument).load_only(Instrument.name),
                    selectinload(Photometry.groups),
                ],
            ).where(Photometry.obj_id == obj_id)
        )
        photometry = photometry_result.unique().all()
        await load_readable_annotations(session, photometry)
        source_info["photometry"] = [
            serialize(phot, "ab", "both") for phot in photometry
        ]
        if deduplicate_photometry and len(source_info["photometry"]) > 0:
            df_phot = pd.DataFrame.from_records(source_info["photometry"])
            source_info["photometry"] = (
                df_phot.sort_values(by="created_at", ascending=False)
                .drop_duplicates(["mjd", "filter"])
                .reset_index(drop=True)
                .to_dict(orient="records")
            )

    if include_photometry_exists:
        source_info["photometry_exists"] = await check_if_obj_has_photometry(
            obj_id, user, session
        )

    if include_spectrum_exists:
        spectrum_exists = await session.scalar(
            Spectrum.select(user, columns=[Spectrum.id]).where(
                Spectrum.obj_id == obj_id
            )
        )
        source_info["spectrum_exists"] = spectrum_exists is not None
    if include_comment_exists:
        comment_exists = await session.scalar(
            Comment.select(user, columns=[Comment.id])
            .where(Comment.obj_id == obj_id)
            .where(Comment.channel.is_(None))
        )
        source_info["comment_exists"] = comment_exists is not None

    if include_gcn_crossmatches:
        # Every association, including rejected ones. The source page hangs its
        # keep/reject control off this list, so filtering rejections out removed
        # the only way to revisit one -- a mis-click could not be undone.
        gcn_event_obj_result = await session.scalars(
            GcnEventObj.select(user)
            .options(selectinload(GcnEventObj.localization))
            .where(GcnEventObj.obj_id == obj_id)
        )
        matched_localizations = {
            row.dateobs: row.localization.localization_name
            if row.localization
            else None
            for row in gcn_event_obj_result.all()
        }
        gcn_crossmatch_result = await session.scalars(
            GcnEvent.select(user).where(
                GcnEvent.dateobs.in_(list(matched_localizations))
            )
        )
        source_info["gcn_crossmatch"] = gcn_crossmatch_result.unique().all()

        # convert all to dicts
        source_info["gcn_crossmatch"] = [
            {
                **gcn.to_dict(),
                "dateobs_mjd": Time(gcn.dateobs).mjd,
                "matched_localization_name": matched_localizations.get(gcn.dateobs),
            }
            for gcn in source_info["gcn_crossmatch"]
        ]

    if include_gcn_notes:
        if (
            not isinstance(source_info.get("gcn_notes"), list)
            or len(source_info.get("gcn_notes")) == 0
        ):
            source_info["gcn_notes"] = []
        confirmed_in_gcn_notes_result = await session.scalars(
            GcnEventObj.select(user).where(
                GcnEventObj.obj_id == obj_id,
            )
        )
        confirmed_in_gcn_notes = confirmed_in_gcn_notes_result.all()
        if len(confirmed_in_gcn_notes) > 0:
            source_info["gcn_notes"].extend(
                [
                    {
                        "dateobs": gcn.dateobs,
                        "explanation": gcn.explanation,
                        "notes": gcn.notes,
                        "status": confirmed_in_gcn_status_to_str(gcn.status),
                    }
                    for gcn in confirmed_in_gcn_notes
                ]
            )
    if include_tags:
        user_group_ids = set(await accessible_group_ids_async(user, session))
        tags_result = await session.scalars(
            ObjTag.select(user)
            .options(
                selectinload(ObjTag.objtagoption),
                selectinload(ObjTag.author),
                selectinload(ObjTag.groups),
            )
            .where(ObjTag.obj_id.in_(aggregated_obj_ids))
        )
        tags = tags_result.unique().all()
        source_info["tags"] = [serialize_obj_tag(tag, user_group_ids) for tag in tags]
    source_query = Source.select(user).where(Source.obj_id == source_info["id"])
    source_query = apply_active_or_requested_filtering(
        source_query, include_requested, requested_only
    )
    source_subquery = source_query.subquery()
    groups_result = await session.scalars(
        Group.select(user).join(source_subquery, Group.id == source_subquery.c.group_id)
    )
    groups = groups_result.unique().all()
    source_info["groups"] = [g.to_dict() for g in groups]
    # Load every Source row for this obj once and map by group, rather than
    # re-querying (with access control) per group (N+1).
    source_rows_result = await session.scalars(
        source_query.options(selectinload(Source.saved_by))
    )
    source_rows_by_group = {
        row.group_id: row for row in source_rows_result.unique().all()
    }
    for group in source_info["groups"]:
        source_table_row = source_rows_by_group.get(group["id"])
        if source_table_row is not None:
            group["active"] = source_table_row.active
            group["requested"] = source_table_row.requested
            group["saved_at"] = source_table_row.saved_at
            group["saved_by"] = (
                source_table_row.saved_by.to_dict()
                if source_table_row.saved_by is not None
                else None
            )
            group["sync_marker"] = source_table_row.sync_marker
    if include_color_mag:
        source_info["color_magnitude"] = get_color_mag(annotations)

    if include_candidates:
        from ...models import SuperObj  # local import to avoid cycles

        candidates_result = await session.scalars(
            Candidate.select(user, options=[selectinload(Candidate.filter)]).where(
                Candidate.obj_id == obj_id
            )
        )
        candidates_for_source = candidates_result.all()
        source_info["candidates"] = sorted(
            [
                {
                    **c.to_dict(),
                    "filter": {f: getattr(c.filter, f) for f in FILTER_LIST_FIELDS}
                    if c.filter is not None
                    else None,
                }
                for c in candidates_for_source
            ],
            key=lambda x: x["passed_at"],
            reverse=True,
        )
        candidate_filters = [
            c.filter
            for c in sorted(
                candidates_for_source, key=lambda x: x.passed_at, reverse=True
            )
            if c.filter is not None
        ]
        broker_ids = {f.broker_id for f in candidate_filters if f.broker_id is not None}
        brokers_by_id = {}
        if broker_ids:
            brokers_result = await session.scalars(
                sa.select(Broker).where(Broker.id.in_(broker_ids))
            )
            brokers_by_id = {b.id: b for b in brokers_result.all()}
        source_info["found_by"] = collect_found_by(
            candidate_filters, brokers_by_id, obj_id
        )
        vla_rubin_alert = await _get_vla_rubin_alert(s, user, session)
        if vla_rubin_alert is not None:
            source_info["vla_rubin_alert"] = vla_rubin_alert

    if include_associated_objs:
        from ...models import SuperObj  # local import to avoid cycles

        super_objs_result = await session.scalars(
            sa.select(SuperObj)
            .options(selectinload(SuperObj.objs))
            .where(SuperObj.objs.any(Obj.id == s.id))
        )
        super_objs = super_objs_result.unique().all()
        associated_objs = []
        for super_obj in super_objs:
            super_obj_id = super_obj.id
            super_obj_name = super_obj.name
            for obj in super_obj.objs:
                if obj.id == s.id:
                    continue
                associated_objs.append(
                    {
                        "obj_id": obj.id,
                        "ra": obj.ra,
                        "dec": obj.dec,
                        "separation": great_circle_distance(
                            s.ra, s.dec, obj.ra, obj.dec
                        )
                        * 3600,
                        "super_obj_id": super_obj_id,
                        "super_obj_name": super_obj_name,
                        "survey": survey_from_object_id(obj.id),
                    }
                )
        associated_ids = list({a["obj_id"] for a in associated_objs})
        source_info["associated_followup_requests"] = []
        source_info["associated_assignments"] = []
        if associated_ids:
            requests_result = await session.scalars(
                FollowupRequest.select(
                    user,
                    options=[
                        selectinload(FollowupRequest.allocation).selectinload(
                            Allocation.instrument
                        ),
                        selectinload(FollowupRequest.allocation).selectinload(
                            Allocation.group
                        ),
                        selectinload(FollowupRequest.requester),
                    ],
                )
                .where(FollowupRequest.obj_id.in_(associated_ids))
                .where(FollowupRequest.status != "deleted")
            )
            for req in requests_result.unique().all():
                allocation = req.allocation
                if (
                    "triggered" not in allocation.types
                    or req.payload.get("request_type") == "forced_photometry"
                    or re.search("fail|reject|error", req.status, re.IGNORECASE)
                ):
                    continue
                source_info["associated_followup_requests"].append(
                    {
                        "id": req.id,
                        "obj_id": req.obj_id,
                        "survey": survey_from_object_id(req.obj_id),
                        "status": req.status,
                        "purpose": req.purpose,
                        "payload": req.payload,
                        "created_at": req.created_at,
                        "allocation": {
                            "id": allocation.id,
                            "pi": allocation.pi,
                            "instrument_id": allocation.instrument_id,
                            "instrument": {
                                "id": allocation.instrument.id,
                                "name": allocation.instrument.name,
                            },
                            "group": {
                                "id": allocation.group.id,
                                "name": allocation.group.name,
                            }
                            if allocation.group is not None
                            else None,
                        },
                        "requester": {
                            "id": req.requester.id,
                            "username": req.requester.username,
                        }
                        if req.requester is not None
                        else None,
                    }
                )
            assignments_result = await session.scalars(
                ClassicalAssignment.select(
                    user,
                    options=[
                        selectinload(ClassicalAssignment.run),
                        selectinload(ClassicalAssignment.requester),
                    ],
                ).where(ClassicalAssignment.obj_id.in_(associated_ids))
            )
            for assignment in assignments_result.unique().all():
                run = assignment.run
                source_info["associated_assignments"].append(
                    {
                        "id": assignment.id,
                        "obj_id": assignment.obj_id,
                        "survey": survey_from_object_id(assignment.obj_id),
                        "run_id": assignment.run_id,
                        "status": assignment.status,
                        "priority": assignment.priority,
                        "purpose": assignment.purpose,
                        "comment": assignment.comment,
                        "run": {
                            "id": run.id,
                            "instrument_id": run.instrument_id,
                            "calendar_date": run.calendar_date,
                            "pi": run.pi,
                        },
                        "requester": {
                            "id": assignment.requester.id,
                            "username": assignment.requester.username,
                        }
                        if assignment.requester is not None
                        else None,
                    }
                )
        source_info["associated_objs"] = sorted(
            associated_objs, key=lambda x: x["separation"]
        )

    source_info = recursive_to_dict(source_info)
    return source_info


async def post_source_async(data, user_id, session, refresh_source=True):
    """Async equivalent of ``post_source``. Same behaviour, awaits all DB I/O."""
    warnings = []

    user = await session.scalar(sa.select(User).where(User.id == user_id))

    # Obj.id is a string column; numeric survey ids arrive as JSON numbers and
    # would blow up the checks below (and the varchar comparison) untouched.
    data["id"] = str(data["id"])

    if " " in data["id"]:
        raise AttributeError("No spaces allowed in source ID")

    if not re.match(r"^[a-zA-Z0-9_\-;:+.]+$", data["id"]):
        raise AttributeError(
            "Only letters, numbers, underscores, semicolons, colons, +, -, and periods are allowed in source ID"
        )

    schema = Obj.__schema__()

    ra = data.get("ra")
    dec = data.get("dec")
    existing_obj = await session.scalar(Obj.select(user).where(Obj.id == data["id"]))
    if not existing_obj and (ra is None or dec is None):
        raise AttributeError("RA/Declination must not be null for a new Obj")

    # Resolve user groups via SQL (avoid the lazy `user.groups`/
    # `user.accessible_groups` properties under async). Load the full GroupUser
    # rows once: we need both the group_id set (to validate requested groups)
    # and the rows themselves (for the per-group can_save check below), so
    # fetching them together saves a round-trip. A plain self-read is always
    # permitted, so it avoids the access-controlled query too.
    user_group_users = (
        await session.scalars(sa.select(GroupUser).where(GroupUser.user_id == user.id))
    ).all()
    user_group_ids = [gu.group_id for gu in user_group_users]
    if not user_group_ids:
        raise AttributeError(
            "You must belong to one or more groups before you can add sources."
        )

    marker = data.pop("sync_marker", None)
    if marker is not None:
        bot_link = await resolve_sync_bot_link(session, session.user_or_token)
        try:
            require_bot_for_marker(marker, bot_link)
            refuse_own_marker(marker)
            expect_marker_kind(marker, "source")
            assert_marker_scoped_to_link(marker, bot_link)
        except SyncMarkerRefused as exc:
            raise AttributeError(str(exc)) from exc

    group_ids = data.pop("group_ids", None)
    if group_ids is None:
        group_ids = user_group_ids
    else:
        # A non-admin's accessible groups are exactly their memberships, and an
        # admin may save to any group, so validate against user_group_ids +
        # is_admin rather than running a separate accessible-groups query (which
        # cost two extra round-trips per save). Non-existent group_ids are still
        # caught by the Group.select load below.
        group_ids_tmp = []
        for id in group_ids:
            if user.is_admin or int(id) in user_group_ids:
                group_ids_tmp.append(int(id))
            else:
                raise ValueError(
                    f"Cannot find group_id {id}. Please remove and try again."
                )
        group_ids = group_ids_tmp

    if not group_ids:
        raise AttributeError(
            "Invalid group_ids field. Please specify at least "
            "one valid group ID that you belong to."
        )

    if marker is not None and len(group_ids) != 1:
        raise AttributeError(
            "sync_marker requires exactly one group_id (one sync-link, one row)."
        )

    ignore_if_in_group_ids = {}
    if "ignore_if_in_group_ids" in data:
        if not isinstance(data["ignore_if_in_group_ids"], dict):
            raise AttributeError(
                "Invalid ignore_if_in_group_ids field. Please specify a dict "
                "of group_ids to ignore."
            )
        try:
            ignore_if_in_group_ids = {
                int(id): [int(gid) for gid in data["ignore_if_in_group_ids"][id]]
                for id in data["ignore_if_in_group_ids"]
            }
        except KeyError:
            raise AttributeError(
                "Invalid ignore_if_in_group_ids field. Please specify a dict "
                "of group_ids to ignore."
            )

    if not set(ignore_if_in_group_ids).issubset(set(group_ids)):
        raise AttributeError(
            "Invalid ignore_if_in_group_ids field. Please specify a dict"
            "which groups are in the group_ids field, and values are lists"
            "of group_ids for which if there is a source, cancel saving to the associated group_id from the key"
        )

    saver_per_group_id = dict.fromkeys(group_ids, user)
    if "saver_per_group_id" in data:
        if not user.is_admin:
            raise AttributeError(
                "You must be an admin to specify a saver_per_group_id field."
            )
        if not isinstance(data["saver_per_group_id"], dict):
            raise AttributeError(
                "Invalid saver_per_group_id field. Please specify a dict"
            )
        try:
            saver_id_per_group_id = {
                int(gid): int(user_id)
                for gid, user_id in data["saver_per_group_id"].items()
            }
        except Exception:
            raise AttributeError(
                "Invalid saver_per_group_id field. Please specify a dict with group_ids as keys and user_ids as values"
            )

        try:
            for gid in saver_id_per_group_id:
                if gid in group_ids:
                    group_saver_for_gid = await session.scalar(
                        sa.select(GroupUser)
                        .options(selectinload(GroupUser.user))
                        .where(
                            GroupUser.user_id == saver_id_per_group_id[gid],
                            GroupUser.group_id == gid,
                        )
                    )
                    if not group_saver_for_gid:
                        warning_msg = (
                            f"Could not save to group {gid} as user "
                            f"{saver_id_per_group_id[gid]} (user is not a "
                            f"member of the group). Using current user "
                            f"{user.id} instead."
                        )
                        log(f"WARNING: {warning_msg}")
                        warnings.append(warning_msg)
                    else:
                        saver_per_group_id[gid] = group_saver_for_gid.user

        except Exception as e:
            raise AttributeError(f"Invalid saver_per_group_id field. {e}")

    data.pop("saver_per_group_id", None)

    if not existing_obj:
        try:
            obj = schema.load(data, transient=True)
        except ValidationError as e:
            raise ValidationError(
                f"Invalid/missing parameters: {e.normalized_messages()}"
            )
        session.add(obj)
        await session.flush()
        ignore_if_in_group_ids = {}
    else:
        obj = existing_obj

    if ra is not None and dec is not None:
        obj.healpix = ha.constants.HPX.lonlat_to_healpix(ra * u.deg, dec * u.deg)

    groups_result = await session.scalars(
        Group.select(user).where(Group.id.in_(group_ids))
    )
    groups = list(groups_result.unique().all())
    if not groups:
        raise AttributeError(
            "Invalid group_ids field. Please specify at least "
            "one valid group ID that you belong to."
        )
    group_ids_loaded = [g.id for g in groups]
    if not set(group_ids_loaded) == set(group_ids):
        raise AttributeError("Not all group_ids could be loaded.")

    update_redshift_history_if_relevant(data, obj, user)
    update_withhold_from_tns_if_relevant(data, obj, user)

    # Batch the per-group lookups into one query each (instead of two queries
    # per group in the loop below) so saving to N groups stays ~constant in
    # round-trips.
    sources_by_group = {
        s.group_id: s
        for s in (
            await session.scalars(
                Source.select(user).where(
                    Source.obj_id == obj.id, Source.group_id.in_(group_ids)
                )
            )
        ).all()
    }
    group_users_by_group = {}
    if not user.is_admin:
        group_id_set = set(group_ids)
        group_users_by_group = {
            gu.group_id: gu for gu in user_group_users if gu.group_id in group_id_set
        }

    not_saved_to_group_ids = []
    for group in groups:
        if (
            isinstance(ignore_if_in_group_ids, dict)
            and isinstance(ignore_if_in_group_ids.get(group.id), list)
            and len(ignore_if_in_group_ids[group.id]) > 0
        ):
            existing_sources_result = await session.scalars(
                Source.select(user).where(
                    Source.group_id.in_(ignore_if_in_group_ids[group.id]),
                    Source.obj_id == obj.id,
                    Source.active.is_(True),
                )
            )
            existing_sources = existing_sources_result.all()
            if len(existing_sources) > 0:
                log(
                    f"Not saving to group {group.id} because there is already a source saved to one or more of the ignore_if_in_group_ids: {ignore_if_in_group_ids[group.id]}"
                )
                not_saved_to_group_ids.append(group.id)
                continue

        source = sources_by_group.get(group.id)

        if not user.is_admin:
            group_user = group_users_by_group.get(group.id)
            if group_user is None:
                raise AttributeError(
                    f"User is not a member of the group with ID {group.id}."
                )
            if not group_user.can_save:
                raise AttributeError(
                    f"User does not have power to save to group with ID {group.id}."
                )
        if marker is not None:
            # Sync path: find the row by marker first (retries, updates) and
            # leave a pre-existing local row untouched (design: "left as it is").
            marked_source = await session.scalar(
                sa.select(Source).where(
                    Source.sync_marker == marker, Source.group_id == group.id
                )
            )
            if marked_source is not None:
                # Retry is a no-op: a local unsave must stick until the sender
                # starts sending an explicit active flag.
                pass
            elif source is not None:
                pass
            else:
                session.add(
                    Source(
                        obj_id=obj.id,
                        group_id=group.id,
                        saved_by_id=saver_per_group_id[group.id].id,
                        sync_marker=marker,
                    )
                )
        elif source is not None:
            if not source.active:
                source.saved_by_id = saver_per_group_id[group.id].id
            source.active = True
        else:
            session.add(
                Source(
                    obj_id=obj.id,
                    group_id=group.id,
                    saved_by_id=saver_per_group_id[group.id].id,
                )
            )

    await session.commit()

    groups = [group for group in groups if group.id not in not_saved_to_group_ids]
    # Skip auto-publish on sync copies (sender already did) and on groups with
    # no publishing configured (saves two queries per group otherwise).
    if marker is None and await any_group_auto_publishes(
        session, [group.id for group in groups]
    ):
        publish_to = ["TNS", "Hermes", "TROVE", "Public page"]
        for group in groups:
            await auto_source_publishing_async(
                session=session,
                saver=saver_per_group_id[group.id],
                obj=obj,
                group_id=group.id,
                publish_to=publish_to,
            )

    if refresh_source:
        flow = Flow()
        flow.push(
            "*", "skyportal/REFRESH_SOURCE", payload={"obj_key": obj.internal_key}
        )
        flow.push("*", "skyportal/REFRESH_CANDIDATE", payload={"id": obj.internal_key})

    return obj.id, list(set(group_ids) - set(not_saved_to_group_ids)), warnings


def post_source(data, user_id, session, refresh_source=True):
    """Post source to the database.
    data: dict
        Source dictionary
    user_id : int
        SkyPortal ID of User posting the source
    session: sqlalchemy.Session
        Database session for this transaction
    refresh_source : bool
        Refresh source upon post. Defaults to True.
    """
    warnings = []

    user = session.scalar(sa.select(User).where(User.id == user_id))

    # Obj.id is a string column; numeric survey ids arrive as JSON numbers and
    # would blow up the checks below (and the varchar comparison) untouched.
    data["id"] = str(data["id"])

    if " " in data["id"]:
        raise AttributeError("No spaces allowed in source ID")

    # only allow letters, numbers, underscores, dashes, semicolons, and colons
    # do not allow any characters that could be used for a URL's in path arguments
    if not re.match(r"^[a-zA-Z0-9_\-;:+.]+$", data["id"]):
        raise AttributeError(
            "Only letters, numbers, underscores, semicolons, colons, +, -, and periods are allowed in source ID"
        )

    schema = Obj.__schema__()

    ra = data.get("ra")
    dec = data.get("dec")
    existing_obj = session.scalars(Obj.select(user).where(Obj.id == data["id"])).first()
    if not existing_obj and (ra is None or dec is None):
        raise AttributeError("RA/Declination must not be null for a new Obj")

    user_group_ids = [g.id for g in user.groups]
    user_accessible_group_ids = [g.id for g in user.accessible_groups]
    if not user_group_ids:
        raise AttributeError(
            "You must belong to one or more groups before you can add sources."
        )

    group_ids = data.pop("group_ids", None)
    if group_ids is None:
        group_ids = user_group_ids
    else:
        group_ids_tmp = []
        for id in group_ids:
            if int(id) in user_accessible_group_ids:
                group_ids_tmp.append(int(id))
            else:
                raise ValueError(
                    f"Cannot find group_id {id}. Please remove and try again."
                )
        group_ids = group_ids_tmp

    if not group_ids:
        raise AttributeError(
            "Invalid group_ids field. Please specify at least "
            "one valid group ID that you belong to."
        )
    # we use the ignore_if_in_group_ids field, to cancel saving to the specified group_ids if there is already a source
    # saved to one of the ignore_if_in_group_ids
    # ignore_if_in_group_ids is a dict, where each key is the group_id for which we want to specify groups to avoid
    ignore_if_in_group_ids = {}
    if "ignore_if_in_group_ids" in data:
        if not isinstance(data["ignore_if_in_group_ids"], dict):
            raise AttributeError(
                "Invalid ignore_if_in_group_ids field. Please specify a dict "
                "of group_ids to ignore."
            )
        try:
            ignore_if_in_group_ids = {
                int(id): [int(gid) for gid in data["ignore_if_in_group_ids"][id]]
                for id in data["ignore_if_in_group_ids"]
            }
        except KeyError:
            raise AttributeError(
                "Invalid ignore_if_in_group_ids field. Please specify a dict "
                "of group_ids to ignore."
            )

    # we verify that the ignore_if_in_group_ids are valid group_ids
    if not set(ignore_if_in_group_ids).issubset(set(group_ids)):
        raise AttributeError(
            "Invalid ignore_if_in_group_ids field. Please specify a dict"
            "which groups are in the group_ids field, and values are lists"
            "of group_ids for which if there is a source, cancel saving to the associated group_id from the key"
        )

    # we want to allow admins to save sources as another user(s).
    # it's optional, and we default to saving to the current user unless specified otherwise.
    saver_per_group_id = dict.fromkeys(group_ids, user)
    if "saver_per_group_id" in data:
        if not user.is_admin:
            raise AttributeError(
                "You must be an admin to specify a saver_per_group_id field."
            )
        if not isinstance(data["saver_per_group_id"], dict):
            raise AttributeError(
                "Invalid saver_per_group_id field. Please specify a dict"
            )
        try:
            saver_id_per_group_id = {
                int(gid): int(user_id)
                for gid, user_id in data["saver_per_group_id"].items()
            }
        except Exception:
            raise AttributeError(
                "Invalid saver_per_group_id field. Please specify a dict with group_ids as keys and user_ids as values"
            )

        try:
            for gid in saver_id_per_group_id:
                if gid in group_ids:
                    group_saver_for_gid = session.scalar(
                        sa.select(GroupUser).where(
                            GroupUser.user_id == saver_id_per_group_id[gid],
                            GroupUser.group_id == gid,
                        )
                    )
                    if not group_saver_for_gid:
                        warning_msg = f"Could not save to group {gid} as user {saver_id_per_group_id[gid]} (user is not a member of the group). Using current user {user.id} instead."
                        log(f"WARNING: {warning_msg}")
                        warnings.append(warning_msg)
                    else:
                        saver_per_group_id[gid] = group_saver_for_gid.user

        except Exception as e:
            raise AttributeError(f"Invalid saver_per_group_id field. {e}")

    data.pop("saver_per_group_id", None)

    if not existing_obj:
        try:
            obj = schema.load(data)
        except ValidationError as e:
            raise ValidationError(
                f"Invalid/missing parameters: {e.normalized_messages()}"
            )
        session.add(obj)

        # if the object doesn't exist, we can ignore the ignore_if_in_group_ids field
        ignore_if_in_group_ids = {}
    else:
        obj = existing_obj

    if ra is not None and dec is not None:
        # This adds a healpix index for a new object being created
        obj.healpix = ha.constants.HPX.lonlat_to_healpix(ra * u.deg, dec * u.deg)

    groups = session.scalars(Group.select(user).where(Group.id.in_(group_ids))).all()
    if not groups:
        raise AttributeError(
            "Invalid group_ids field. Please specify at least "
            "one valid group ID that you belong to."
        )
    group_ids_loaded = [g.id for g in groups]
    if not set(group_ids_loaded) == set(group_ids):
        raise AttributeError("Not all group_ids could be loaded.")

    update_redshift_history_if_relevant(data, obj, user)
    update_withhold_from_tns_if_relevant(data, obj, user)

    # Batch the per-group lookups into one query each (instead of two queries
    # per group in the loop below) so saving to N groups stays ~constant in
    # round-trips.
    sources_by_group = {
        s.group_id: s
        for s in session.scalars(
            Source.select(user).where(
                Source.obj_id == obj.id, Source.group_id.in_(group_ids)
            )
        ).all()
    }
    group_users_by_group = {}
    if not user.is_admin:
        group_users_by_group = {
            gu.group_id: gu
            for gu in session.scalars(
                GroupUser.select(user).where(
                    GroupUser.user_id == user.id,
                    GroupUser.group_id.in_(group_ids),
                )
            ).all()
        }

    not_saved_to_group_ids = []
    for group in groups:
        if (
            isinstance(ignore_if_in_group_ids, dict)
            and isinstance(ignore_if_in_group_ids.get(group.id), list)
            and len(ignore_if_in_group_ids[group.id]) > 0
        ):
            existing_sources = session.scalars(
                Source.select(user).where(
                    Source.group_id.in_(ignore_if_in_group_ids[group.id]),
                    Source.obj_id == obj.id,
                    Source.active.is_(True),
                )
            ).all()
            if len(existing_sources) > 0:
                log(
                    f"Not saving to group {group.id} because there is already a source saved to one or more of the ignore_if_in_group_ids: {ignore_if_in_group_ids[group.id]}"
                )
                not_saved_to_group_ids.append(group.id)
                continue

        source = sources_by_group.get(group.id)

        if not user.is_admin:
            group_user = group_users_by_group.get(group.id)
            if group_user is None:
                raise AttributeError(
                    f"User is not a member of the group with ID {group.id}."
                )
            if not group_user.can_save:
                raise AttributeError(
                    f"User does not have power to save to group with ID {group.id}."
                )
        if source is not None:
            # only edit the saver if the existing source is not currently active
            if not source.active:
                source.saved_by = saver_per_group_id[group.id]
            source.active = True
        else:
            session.add(
                Source(
                    obj=obj,
                    group=group,
                    saved_by_id=saver_per_group_id[group.id].id,
                )
            )

    session.commit()

    # remove from groups that we didn't save to
    groups = [group for group in groups if group.id not in not_saved_to_group_ids]
    # Shared mutable list to ensure publish_to target is triggered only once across all groups if needed
    publish_to = ["TNS", "Hermes", "TROVE", "Public page"]
    for group in groups:
        auto_source_publishing(
            session=session,
            saver=saver_per_group_id[group.id],
            obj=obj,
            group_id=group.id,
            publish_to=publish_to,
        )

    if refresh_source:
        flow = Flow()
        flow.push(
            "*", "skyportal/REFRESH_SOURCE", payload={"obj_key": obj.internal_key}
        )
        flow.push("*", "skyportal/REFRESH_CANDIDATE", payload={"id": obj.internal_key})

    return obj.id, list(set(group_ids) - set(not_saved_to_group_ids)), warnings


def apply_active_or_requested_filtering(query, include_requested, requested_only):
    if include_requested:
        query = query.where(or_(Source.requested.is_(True), Source.active.is_(True)))
    elif not requested_only:
        query = query.where(Source.active.is_(True))
    if requested_only:
        query = query.where(Source.active.is_(False)).where(Source.requested.is_(True))
    return query


class SourceHandler(BaseHandler):
    @auth_or_token
    async def head(self, obj_id=None):
        """
        ---
        summary: Check if a Source exists
        description: Check if a Source exists
        tags:
          - sources
        responses:
          200:
            content:
              application/json:
                schema: Success
          404:
            content:
              application/json:
                schema: Error
        """

        async with self.AsyncSession() as session:
            query_params = [bindparam("objID", value=obj_id, type_=sa.String)]
            stmt = "SELECT id FROM sources WHERE obj_id = :objID"
            if not self.associated_user_object.is_admin:
                query_params.append(
                    bindparam(
                        "userID", value=self.associated_user_object.id, type_=sa.Integer
                    )
                )
                stmt = (
                    stmt
                    + " AND group_id in (SELECT group_id FROM group_users WHERE user_id = :userID)"
                )
            stmt = stmt + " LIMIT 1;"

            stmt = text(stmt).bindparams(*query_params).columns(id=sa.Integer)
            result = await session.execute(stmt)
            if result.fetchone():
                return self.success()
            else:
                self.set_status(404)
                self.finish()

    @auth_or_token
    async def get(self, obj_id: ObjId = None, *, query: SourceGetQuery = None):
        """
        ---
        single:
          summary: Get a source
          description: Retrieve a source
          tags:
            - sources
          responses:
            200:
              content:
                application/json:
                  schema: SingleObj
            400:
              content:
                application/json:
                  schema: Error
        multiple:
          summary: Get multiple sources
          description: Retrieve all sources, given a set of filters
          tags:
            - sources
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
                              sources:
                                type: array
                                items:
                                  $ref: '#/components/schemas/Obj'
                              totalMatches:
                                type: integer
                              pageNumber:
                                type: integer
                              numPerPage:
                                type: integer
            400:
              content:
                application/json:
                  schema: Error
        """

        query = self.parse_query(SourceGetQuery)

        start = time.time()

        try:
            page_number, num_per_page = get_page_and_n_per_page(
                query.pageNumber, query.numPerPage, MAX_SOURCES_PER_PAGE
            )
        except ValueError as e:
            return self.error(str(e))

        class Validator(Schema):
            saved_after = UTCTZnaiveDateTime(required=False, load_default=None)
            saved_before = UTCTZnaiveDateTime(required=False, load_default=None)
            first_detected_date = UTCTZnaiveDateTime(required=False, load_default=None)
            last_detected_date = UTCTZnaiveDateTime(required=False, load_default=None)
            detected_window_start = UTCTZnaiveDateTime(
                required=False, load_default=None
            )
            detected_window_end = UTCTZnaiveDateTime(required=False, load_default=None)
            has_spectrum_after = UTCTZnaiveDateTime(required=False, load_default=None)
            has_spectrum_before = UTCTZnaiveDateTime(required=False, load_default=None)
            created_or_modified_after = UTCTZnaiveDateTime(
                required=False, load_default=None
            )

        validator_instance = Validator()
        params_to_be_validated = {}
        if query.savedAfter is not None:
            params_to_be_validated["saved_after"] = query.savedAfter
        if query.savedBefore is not None:
            params_to_be_validated["saved_before"] = query.savedBefore
        if query.startDate is not None:
            params_to_be_validated["first_detected_date"] = query.startDate
        if query.endDate is not None:
            params_to_be_validated["last_detected_date"] = query.endDate
        if query.detectedWindowStart is not None:
            params_to_be_validated["detected_window_start"] = query.detectedWindowStart
        if query.detectedWindowEnd is not None:
            params_to_be_validated["detected_window_end"] = query.detectedWindowEnd
        if query.hasSpectrumAfter is not None:
            params_to_be_validated["has_spectrum_after"] = query.hasSpectrumAfter
        if query.hasSpectrumBefore is not None:
            params_to_be_validated["has_spectrum_before"] = query.hasSpectrumBefore
        if query.createdOrModifiedAfter is not None:
            params_to_be_validated["created_or_modified_after"] = (
                query.createdOrModifiedAfter
            )

        try:
            validated = validator_instance.load(params_to_be_validated)
        except ValidationError as e:
            return self.error(f"Error parsing query params: {e.args[0]}.")

        saved_after = validated["saved_after"]
        saved_before = validated["saved_before"]
        first_detected_date = validated["first_detected_date"]
        last_detected_date = validated["last_detected_date"]
        detected_window_start = validated["detected_window_start"]
        detected_window_end = validated["detected_window_end"]
        has_spectrum_after = validated["has_spectrum_after"]
        has_spectrum_before = validated["has_spectrum_before"]
        created_or_modified_after = validated["created_or_modified_after"]

        # Requiring detections against a localization needs a time range to
        # require them in. Either pair gives one: startDate/endDate bound the
        # whole detection history, detectedWindowStart/End ask only that the
        # source was detected during the window.
        window_start = detected_window_start or first_detected_date
        window_end = detected_window_end or last_detected_date
        if (
            query.localizationDateobs is not None or query.localizationName is not None
        ) and query.requireDetections:
            if window_start is None or window_end is None:
                return self.error(
                    "must specify startDate and endDate, or detectedWindowStart and "
                    "detectedWindowEnd, when filtering by localizationDateobs or "
                    "localizationName"
                )
            if window_start > window_end:
                return self.error(
                    "startDate must be before endDate when filtering by localizationDateobs or localizationName",
                )
            if (window_end - window_start).days > MAX_NUM_DAYS_USING_LOCALIZATION:
                return self.error(
                    "startDate and endDate must be less than 10 years apart when filtering by localizationDateobs or localizationName",
                )

        if query.spatialCatalogName is not None:
            if query.spatialCatalogEntryName is None:
                return self.error(
                    "spatialCatalogEntryName must be defined if spatialCatalogName is as well"
                )

        user_accessible_group_ids = [g.id for g in self.current_user.accessible_groups]
        is_token_request = isinstance(self.current_user, Token)

        if obj_id is not None:
            async with self.AsyncSession() as session:
                try:
                    source_info = await get_source(
                        obj_id,
                        self.associated_user_object.id,
                        session,
                        tns_name=query.TNSname,
                        include_thumbnails=query.includeThumbnails,
                        include_comments=query.includeComments,
                        include_analyses=query.includeAnalyses,
                        include_photometry=query.includePhotometry,
                        deduplicate_photometry=query.deduplicatePhotometry,
                        include_photometry_exists=query.includePhotometryExists,
                        include_spectrum_exists=query.includeSpectrumExists,
                        include_comment_exists=query.includeCommentExists,
                        include_period_exists=query.includePeriodExists,
                        include_detection_stats=query.includeDetectionStats,
                        include_labellers=query.includeLabellers,
                        is_token_request=is_token_request,
                        include_requested=query.includeRequested,
                        requested_only=query.pendingOnly,
                        include_color_mag=query.includeColorMagnitude,
                        include_gcn_crossmatches=query.includeGCNCrossmatches,
                        include_gcn_notes=query.includeGCNNotes,
                        include_candidates=query.includeCandidates,
                        include_tags=query.includeTags,
                        include_associated_objs=query.includeAssociatedObjs,
                        include_super_objs=query.includeSuperObjs,
                    )
                except ValueError as e:
                    # Expected "Source not found" (e.g. an obj that exists as a
                    # candidate but isn't saved): return a clean 404, no traceback.
                    return self.error(str(e), status=404)
                except Exception as e:
                    traceback.print_exc()
                    return self.error(f"Cannot retrieve source: {str(e)}")

                query_size = sizeof(source_info)
                if query_size >= SIZE_WARNING_THRESHOLD:
                    end = time.time()
                    duration = end - start
                    log(
                        f"User {self.associated_user_object.id} source query returned {query_size} bytes in {duration} seconds"
                    )

                return self.success(data=source_info)

        async with self.AsyncSession() as session:
            try:
                query_results = await get_sources(
                    self.associated_user_object.id,
                    session,
                    include_thumbnails=query.includeThumbnails,
                    include_comments=query.includeComments,
                    include_photometry_exists=query.includePhotometryExists,
                    include_spectrum_exists=query.includeSpectrumExists,
                    include_comment_exists=query.includeCommentExists,
                    include_period_exists=query.includePeriodExists,
                    include_detection_stats=query.includeDetectionStats,
                    include_labellers=query.includeLabellers,
                    include_hosts=query.includeHosts,
                    exclude_forced_photometry=query.excludeForcedPhotometry,
                    require_detections=query.requireDetections,
                    include_requested=query.includeRequested,
                    requested_only=query.pendingOnly,
                    include_color_mag=query.includeColorMagnitude,
                    remove_nested=query.removeNested,
                    first_detected_date=first_detected_date,
                    last_detected_date=last_detected_date,
                    detected_window_start=detected_window_start,
                    detected_window_end=detected_window_end,
                    sourceID=query.sourceID,
                    rejectedSourceIDs=query.rejectedSourceIDs,
                    ra=query.ra,
                    dec=query.dec,
                    radius=query.radius,
                    has_spectrum_before=has_spectrum_before,
                    has_spectrum_after=has_spectrum_after,
                    saved_before=saved_before,
                    saved_after=saved_after,
                    saved_by_current_user=query.savedByCurrentUser,
                    created_or_modified_after=created_or_modified_after,
                    list_name=query.listName,
                    simbad_class=query.simbadClass,
                    min_abs_galactic_latitude=query.minAbsGalacticLatitude,
                    prompt_delta_t=query.promptDeltaT,
                    max_delta_t=query.maxDeltaT,
                    alias=query.alias,
                    origin=query.origin,
                    has_tns_name=query.hasTNSname,
                    has_no_tns_name=query.hasNoTNSname,
                    is_roid=query.isRoid,
                    is_not_roid=query.isNotRoid,
                    has_been_labelled=query.hasBeenLabelled,
                    has_not_been_labelled=query.hasNotBeenLabelled,
                    current_user_labeller=query.currentUserLabeller,
                    has_spectrum=query.hasSpectrum,
                    has_no_spectrum=query.hasNoSpectrum,
                    has_followup_request=query.hasFollowupRequest,
                    followup_request_status=query.followupRequestStatus,
                    analysis_service_ids=query.analysisServiceIds,
                    analysis_status=query.analysisStatus,
                    min_redshift=query.minRedshift,
                    max_redshift=query.maxRedshift,
                    min_peak_magnitude=query.minPeakMagnitude,
                    max_peak_magnitude=query.maxPeakMagnitude,
                    min_latest_magnitude=query.minLatestMagnitude,
                    max_latest_magnitude=query.maxLatestMagnitude,
                    number_of_detections=query.numberDetections,
                    classifications=query.classifications,
                    classifications_simul=query.classifications_simul,
                    nonclassifications=query.nonclassifications,
                    classified=query.classified,
                    unclassified=query.unclassified,
                    annotations_filter=query.annotationsFilter,
                    annotations_filter_origin=query.annotationsFilterOrigin,
                    annotations_filter_before=query.annotationsFilterBefore,
                    annotations_filter_after=query.annotationsFilterAfter,
                    comments_filter=query.commentsFilter,
                    comments_filter_author=query.commentsFilterAuthor,
                    comments_filter_before=query.commentsFilterBefore,
                    comments_filter_after=query.commentsFilterAfter,
                    localization_dateobs=query.localizationDateobs,
                    localization_name=query.localizationName,
                    localization_cumprob=query.localizationCumprob,
                    localization_reject_sources=query.localizationRejectSources,
                    include_sources_in_gcn=query.includeSourcesInGcn,
                    spatial_catalog_name=query.spatialCatalogName,
                    spatial_catalog_entry_name=query.spatialCatalogEntryName,
                    page_number=page_number,
                    num_per_page=num_per_page,
                    sort_by=query.sortBy,
                    sort_order=query.sortOrder,
                    priority_metric_id=query.priorityMetricId,
                    priority_scored_only=query.priorityScoredOnly,
                    include_expired_priority_scores=query.includeExpiredPriorityScores,
                    group_ids=query.group_ids,
                    user_accessible_group_ids=user_accessible_group_ids,
                    save_summary=query.saveSummary,
                    includeGeoJSON=query.includeGeoJSON,
                    use_cache=query.useCache,
                    query_id=query.queryID,
                    verbose=False,
                )
            except ValueError as e:
                # Invalid query parameters (e.g. a stale/unknown localization) are
                # client errors: return a clean 400 without a server traceback.
                return self.error(f"Cannot retrieve sources: {str(e)}", status=400)
            except Exception as e:
                traceback.print_exc()
                return self.error(f"Cannot retrieve sources: {str(e)}")

            # get_sources has many ways out; the hint belongs where they all
            # converge. An annotation filter that matched nothing is far more
            # often a wrong field name than an empty sky, so say which.
            if isinstance(query_results, dict) and not query_results.get(
                "totalMatches"
            ):
                hint = await _annotation_filter_hint(
                    session, query.annotationsFilter, query.annotationsFilterOrigin
                )
                if hint:
                    query_results["hint"] = hint

            query_size = sizeof(query_results)
            if query_size >= SIZE_WARNING_THRESHOLD:
                end = time.time()
                duration = end - start
                log(
                    f"User {self.associated_user_object.id} source query returned {query_size} bytes in {duration} seconds"
                )
            return self.success(data=query_results)

    @permissions(["Upload data"])
    async def post(self, *, body: SourcePostBody = None):
        """
        ---
        summary: Add a new source
        description: Add a new source
        tags:
          - sources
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
                              type: string
                              description: New source ID
        """
        body = self.parse_body(SourcePostBody)

        # Note that this POST method allows updating an object,
        # something usually reserved for PATCH/PUT. This is because
        # the user doing the POST may not have had access to the
        # object before (and therefore would have been unaware of its
        # existence).

        data = body.model_dump(exclude_unset=True)
        refresh_source = data.pop("refresh_source", True)
        # Marked path: capture target group now; the sync service needs 'active' in the reply.
        marked_group_id = None
        if data.get("sync_marker") is not None:
            group_ids = data.get("group_ids") or []
            if len(group_ids) == 1:
                marked_group_id = int(group_ids[0])

        async with self.AsyncSession() as session:
            try:
                obj_id, saved_to_groups, warnings = await post_source_async(
                    data,
                    self.associated_user_object.id,
                    session,
                    refresh_source=refresh_source,
                )
                response_data = data = {
                    "id": obj_id,
                    "saved_to_groups": saved_to_groups,
                }
                if len(warnings) > 0:
                    response_data["warnings"] = warnings
                if marked_group_id is not None:
                    active = await session.scalar(
                        sa.select(Source.active).where(
                            Source.obj_id == obj_id,
                            Source.group_id == marked_group_id,
                        )
                    )
                    response_data["active"] = (
                        bool(active) if active is not None else False
                    )
                return self.success(data=response_data)
            except Exception as e:
                return self.error(f"Failed to post source: {str(e)}")

    @permissions(["Upload data"])
    async def patch(self, obj_id: str, *, body: SourcePatchBody = None):
        """
        ---
        summary: Update a source
        description: Update a source
        tags:
          - sources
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
                          $ref: '#/components/schemas/Obj'
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(SourcePatchBody)
        data = body.model_dump(exclude_unset=True)
        data["id"] = obj_id
        if "redshift" in data:
            data.setdefault("redshift_type", None)

        async with self.AsyncSession() as session:
            source = await session.scalar(sa.select(Obj).where(Obj.id == obj_id))
            if source is None:
                return self.error(f"Cannot find the object with name {obj_id}")

            accessible_source = await session.scalar(
                Source.select(session.user_or_token).where(Source.obj_id == obj_id)
            )
            if accessible_source is None:
                saved = await session.scalar(
                    sa.select(Source.id).where(
                        Source.obj_id == obj_id, Source.active.is_(True)
                    )
                )
                if saved is not None or "withhold_from_tns" in data:
                    return self.error(
                        "Only members of a group that saved this source can edit "
                        "it. Save it to one of your groups first.",
                        status=403,
                    )

            updated_coordinates = False
            if data.get("ra", None) is not None or data.get("dec", None) is not None:
                existing_candidates_result = await session.scalars(
                    sa.select(Candidate).where(Candidate.obj_id == obj_id)
                )
                existing_candidates = existing_candidates_result.all()
                if len(existing_candidates) > 0:
                    return self.error(
                        "Cannot update the position of an object with candidates/alerts"
                    )

                if not (
                    np.isclose(data.get("ra", source.ra), source.ra)
                    and np.isclose(data.get("dec", source.dec), source.dec)
                ):
                    run_async(remove_obj_thumbnails, obj_id)
                    updated_coordinates = True

            schema = Obj.__schema__()
            try:
                obj = schema.load(data)
            except ValidationError as e:
                return self.error(
                    f"Invalid/missing parameters: {e.normalized_messages()}"
                )
            update_redshift_history_if_relevant(data, obj, self.associated_user_object)
            update_withhold_from_tns_if_relevant(data, obj, self.associated_user_object)
            update_summary_history_if_relevant(data, obj, self.associated_user_object)
            if "summary" in data:
                # The stored vector describes the summary it was made from.
                await session.execute(delete_embedding(obj.id))

            update_healpix_if_relevant(data, obj)

            await session.merge(obj)
            await session.commit()

            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": obj.internal_key},
            )

            if updated_coordinates:
                self.push_all(
                    action="skyportal/REFRESH_SOURCE_POSITION",
                    payload={"obj_key": obj.internal_key},
                )

        return self.success()

    @permissions(["Manage sources"])
    async def delete(self, obj_id: str, *, body: SourceDeleteBody = None):
        """
        ---
        summary: Delete a source
        description: Delete a source
        tags:
          - sources
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        body = self.parse_body(SourceDeleteBody)

        data = body.model_dump(exclude_unset=True)

        if data.get("group_id") is None:
            return self.error("Missing required parameter `group_id`")

        group_id = data.get("group_id")

        async with self.AsyncSession() as session:
            accessible_ids = await accessible_group_ids_async(
                self.current_user, session
            )
            if group_id not in accessible_ids:
                return self.error("Inadequate permissions.")
            s = await session.scalar(
                Source.select(self.current_user, mode="update")
                .where(Source.obj_id == obj_id)
                .where(Source.group_id == group_id)
            )

            if s is None:
                return self.error(f"No such source {obj_id} in group {group_id}.")

            s.active = False
            s.unsaved_by_id = self.associated_user_object.id
            await session.commit()
            return self.success()


class SourceOffsetsGetQuery(BaseModel):
    """Query parameters for retrieving offset stars for a source."""

    model_config = ConfigDict(extra="forbid")

    facility: Literal[*facility_parameters] = Field(
        default="Keck",
        description="Which facility to generate the starlist for",
    )
    num_offset_stars: int = Field(
        default=3,
        description=(
            "Requested number of offset stars (set to zero to get starlist of just "
            "the source itself)"
        ),
    )
    obstime: str | None = Field(
        default=None,
        description=(
            "datetime of observation in isoformat (e.g. 2020-12-30T12:34:10). "
            "Defaults to now."
        ),
    )
    use_ztfref: bool = Field(
        default=True,
        description="Use ZTFref catalog for offset star positions, otherwise Gaia DR4",
    )
    observing_run_id: int | None = Field(
        default=None,
        description=(
            "ID of an observing run the source is assigned to. Only used by the "
            "P200-NGPS starlist, to retrieve the assignment's priority and comment."
        ),
    )


class SourceOffsetsHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str, *, query: SourceOffsetsGetQuery = None):
        """
        ---
        summary: Retrieve offset stars
        description: Retrieve offset stars to aid in spectroscopy
        tags:
          - sources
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
                            facility:
                              type: string
                              enum: [Keck, Shane, P200, P200-NGPS]
                              description: Facility queried for starlist
                            starlist_str:
                              type: string
                              description: formatted starlist in facility format
                            starlist_info:
                              type: array
                              description: |
                                list of source and offset star information
                              items:
                                type: object
                                properties:
                                  str:
                                    type: string
                                    description: single-line starlist format per object
                                  ra:
                                    type: number
                                    format: float
                                    description: object RA in degrees (J2000)
                                  dec:
                                    type: number
                                    format: float
                                    description: object DEC in degrees (J2000)
                                  name:
                                    type: string
                                    description: object name
                                  dras:
                                    type: string
                                    description: offset from object to source in RA
                                  ddecs:
                                    type: string
                                    description: offset from object to source in DEC
                                  mag:
                                    type: number
                                    format: float
                                    description: |
                                      magnitude of object (from
                                      Gaia phot_rp_mean_mag)
                            ra:
                              type: number
                              format: float
                              description: source RA in degrees (J2000)
                            dec:
                              type: number
                              format: float
                              description: source DEC in degrees (J2000)
                            queries_issued:
                              type: integer
                              description: |
                                Number of times the catalog was queried to find
                                noffsets
                            noffsets:
                              type: integer
                              description: |
                                Number of suitable offset stars found (may be less)
                                than requested
                            query:
                              type: string
                              description: SQL query submitted to Gaia
          400:
            content:
              application/json:
                schema: Error
        """

        query = self.parse_query(SourceOffsetsGetQuery)

        async with self.AsyncSession() as session:
            source = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == obj_id)
            )
            if source is None:
                return self.error("Source not found", status=404)

            facility = query.facility
            num_offset_stars = query.num_offset_stars
            use_ztfref = query.use_ztfref

            obstime = query.obstime or utcnow_naive().isoformat()
            try:
                isoparse(obstime)
            except (ValueError, TypeError):
                return self.error("obstime is not valid isoformat")

            radius_degrees = facility_parameters[facility]["radius_degrees"]
            mag_limit = facility_parameters[facility]["mag_limit"]
            min_sep_arcsec = facility_parameters[facility]["min_sep_arcsec"]
            mag_min = facility_parameters[facility]["mag_min"]

            photometry_result = await session.scalars(
                sa.select(Photometry).where(
                    sa.and_(
                        Photometry.obj_id == source.id,
                        ~Photometry.origin.ilike("%fp%"),
                    )
                )
            )
            photometry = photometry_result.all()

            photometry = [
                p
                for p in photometry
                if not np.isnan(p.flux)
                and not np.isnan(p.fluxerr)
                and p.ra is not None
                and not np.isnan(p.ra)
                and p.dec is not None
                and not np.isnan(p.dec)
                and p.flux / p.fluxerr > 3.0
            ]

            ra, dec = source.ra, source.dec
            try:
                ra, dec = _calculate_best_position_for_offset_stars(
                    photometry,
                    fallback=(source.ra, source.dec),
                    how="snr2",
                )
            except JSONDecodeError:
                self.push_notification(
                    "Source position using photometry points failed."
                    " Reverting to discovery position."
                )

            (
                source_mag,
                source_magfilter,
            ) = (
                None,
                None,
            )
            priority, comment = 1, "science"
            if facility in ["P200-NGPS"]:
                # look for the latest photometry point
                # in the filters supported by NGPS.
                # `flux > 0` also matches NaN flux (Postgres orders NaN above
                # every number), and those points have no magnitude to export,
                # so require one. Prefer a detection, falling back to the
                # latest point that has a magnitude at all.
                latest_photometry = (
                    await session.scalars(
                        Photometry.select(session.user_or_token)
                        .where(
                            Photometry.obj_id == obj_id,
                            Photometry.mag.isnot(None),
                            Photometry.fluxerr.isnot(None),
                            Photometry.filter.in_(ALL_NGPS_SNCOSMO_BANDS),
                        )
                        .order_by(
                            (Photometry.snr > PHOT_DETECTION_THRESHOLD).desc(),
                            Photometry.mjd.desc(),
                        )
                    )
                ).first()
                if latest_photometry is not None:
                    source_mag = latest_photometry.mag
                    source_magfilter = latest_photometry.filter

                # optionally, the source can be associated with an observing run
                # in which case we retrieve the assignment's priority and comment
                observing_run = query.observing_run_id
                if observing_run is not None:
                    assignment = (
                        await session.scalars(
                            ClassicalAssignment.select(session.user_or_token).where(
                                ClassicalAssignment.obj_id == obj_id,
                                ClassicalAssignment.run_id == observing_run,
                            )
                        )
                    ).first()
                    if assignment is None:
                        return self.error(
                            f"No target found with obj_id {obj_id} and observing run ID {observing_run}"
                        )

                    priority, comment = assignment.priority, assignment.comment

            # Commit before the slow Gaia query: holding the transaction across
            # it trips pgbouncer's idle_transaction_timeout. Capture first, since
            # commit expires the ORM objects.
            source_ra, source_dec = source.ra, source.dec
            gaia_broker = await get_gaia_broker(session)
            await session.commit()

            offset_func = functools.partial(
                get_nearby_offset_stars,
                ra,
                dec,
                obj_id,
                how_many=num_offset_stars,
                radius_degrees=radius_degrees,
                mag_limit=mag_limit,
                min_sep_arcsec=min_sep_arcsec,
                starlist_type=facility,
                mag_min=mag_min,
                obstime=obstime,
                allowed_queries=2,
                use_ztfref=use_ztfref,
                assignment_priority=priority,
                assignment_comment=comment,
                source_mag=source_mag,
                source_magfilter=source_magfilter,
                gaia_broker=gaia_broker,
            )

            cache_key = json.dumps(
                [
                    obj_id,
                    facility,
                    num_offset_stars,
                    use_ztfref,
                    round(ra, 6),
                    round(dec, 6),
                    query.obstime,
                    priority,
                    comment,
                    source_mag,
                    source_magfilter,
                ],
                default=str,
            )
            result = None
            cached = offset_stars_cache[cache_key]
            if cached is not None:
                try:
                    result = np.load(cached, allow_pickle=True).item()["result"]
                except Exception:
                    result = None
            if result is None:
                try:
                    result = await IOLoop.current().run_in_executor(None, offset_func)
                except ValueError as e:
                    log(f"Error querying for nearby offset stars: {e}")
                    traceback.print_exc()
                    return self.error(f"Error querying for nearby offset stars: {e}")
                if result[-1]:
                    offset_stars_cache[cache_key] = dict_to_bytes({"result": result})
            (
                starlist_info,
                query_string,
                queries_issued,
                noffsets,
                used_ztfref,
                gaia_available,
            ) = result

            starlist_str = "\n".join(
                [x["str"].replace(" ", "&nbsp;") for x in starlist_info]
            )

            return self.success(
                data={
                    "facility": facility,
                    "starlist_str": starlist_str,
                    "starlist_info": starlist_info,
                    "ra": source_ra,
                    "dec": source_dec,
                    "noffsets": noffsets,
                    "queries_issued": queries_issued,
                    "query": query_string,
                    "used_ztfref": used_ztfref,
                    "gaia_available": gaia_available,
                }
            )


async def get_finding_chart_callable(
    obj_id,
    session,
    user,
    imsize,
    use_cache,
    facility,
    image_source,
    use_ztfref,
    obstime,
    output_type,
    num_offset_stars,
    mag_min=None,
    mag_limit=None,
):
    """
    Returns a callable that generates a finding chart for the given object ID.

    obj_id:  str
        The ID of the object for which to generate the finding chart.
    session: SQLAlchemy async session
        The session to use for database queries.
    user: User or Token
        Whose access the queries run under. Passed rather than read from the
        session: only the sync session carries `user_or_token`.
    imsize: float
        The size of the image in arcminutes (default is 4.0).
    use_cache: bool
        Use caching when generating the finding chart (default is True).
    facility: str
        The facility for which to generate the starlist (e.g., "Keck", "Shane", "P200", "P200-NGPS").
    image_source: str
        The source of the image used in the finding chart (e.g., "desi", "dss", "ztfref", "ps1").
    use_ztfref: bool
        Whether to use the ZTFref catalog for offset star positions (default is True).
    obstime: str
        The observation time in ISO format (e.g., "2020-12-30T12:34:10").
    output_type: str
        The desired output type for the finding chart (e.g., "pdf", "png").
    num_offset_stars: int
        The desired number of offset stars (default is 3, must be between 0 and 4).
    mag_min: float, optional
        Brightest (smallest) offset-star magnitude to allow. Defaults to the
        facility value when None.
    mag_limit: float, optional
        Faintest (largest) offset-star magnitude to allow. Defaults to the
        facility value when None.

    Returns a callable that generates the finding chart.
    """
    source = (await session.scalars(Obj.select(user).where(Obj.id == obj_id))).first()
    if source is None:
        raise ValueError("Source not found")
    if output_type not in ["pdf", "png"]:
        raise ValueError("Invalid output type")
    if imsize < 2.0 or imsize > 15.0:
        raise ValueError(
            "The value for `imsize` is outside the allowed range (2.0-15.0)"
        )
    if not 0 <= num_offset_stars <= 4:
        raise ValueError(
            "The value for `num_offset_stars` is outside the allowed range (0-4)"
        )
    if facility not in facility_parameters:
        raise ValueError("Invalid facility")

    if image_source not in source_image_parameters:
        raise ValueError("Invalid image source")

    # Offset-star magnitude range: user overrides fall back to the facility
    # defaults. mag_min is the bright (small) end, mag_limit the faint (large).
    if mag_min is None:
        mag_min = facility_parameters[facility]["mag_min"]
    if mag_limit is None:
        mag_limit = facility_parameters[facility]["mag_limit"]
    if mag_min >= mag_limit:
        raise ValueError("`mag_min` must be brighter (smaller) than `mag_limit`")

    photometry = (
        await session.scalars(
            sa.select(Photometry).where(
                sa.and_(
                    Photometry.obj_id == source.id,
                    ~Photometry.origin.ilike("%fp%"),
                )
            )
        )
    ).all()

    photometry = [
        p
        for p in photometry
        if not np.isnan(p.flux)
        and not np.isnan(p.fluxerr)
        and p.ra is not None
        and not np.isnan(p.ra)
        and p.dec is not None
        and not np.isnan(p.dec)
        and p.flux / p.fluxerr > 3.0
    ]

    ra, dec = source.ra, source.dec
    try:
        ra, dec = _calculate_best_position_for_offset_stars(
            photometry, fallback=(source.ra, source.dec), how="snr2"
        )
    except JSONDecodeError:
        flow = Flow()
        flow.push(
            user.id,
            action_type="baselayer/SHOW_NOTIFICATION",
            payload={
                "note": f"Source position using photometry points failed. Reverting to discovery position.",
                "type": "error",
            },
        )

    # A NEOCP candidate is only somewhere at a time: it is stored at its
    # discovery position, which for a fast mover is nowhere near where the chart
    # is being pointed. Ask JPL where it is at obstime instead. A failure here
    # leaves the stored position in place rather than losing the chart.
    scout_annotation = (
        await session.scalars(
            Annotation.select(user).where(
                Annotation.obj_id == obj_id,
                Annotation.origin == SCOUT_ANNOTATION_ORIGIN,
            )
        )
    ).first()
    tdes = tdes_from_annotation(scout_annotation.data if scout_annotation else None)
    if tdes:
        try:
            when = isoparse(obstime)
            if when.tzinfo is not None:
                when = when.replace(tzinfo=None)
            eph_ra, eph_dec, sigma = await IOLoop.current().run_in_executor(
                None, functools.partial(scout_position_at, tdes, when)
            )
            log(
                f"{obj_id}: charting JPL Scout position for {tdes} at {obstime} "
                f"({eph_ra:.5f}, {eph_dec:+.5f}), 1-sigma {sigma} arcmin"
            )
            ra, dec = eph_ra, eph_dec
        except Exception as e:
            log(f"{obj_id}: no Scout ephemeris for {tdes}, using stored position ({e})")

    return functools.partial(
        get_finding_chart,
        ra,
        dec,
        obj_id,
        image_source=image_source,
        output_format=output_type,
        imsize=imsize,
        use_cache=use_cache,
        how_many=num_offset_stars,
        radius_degrees=facility_parameters[facility]["radius_degrees"],
        mag_limit=mag_limit,
        mag_min=mag_min,
        min_sep_arcsec=facility_parameters[facility]["min_sep_arcsec"],
        starlist_type=facility,
        obstime=obstime,
        use_source_pos_in_starlist=True,
        allowed_queries=2,
        queries_issued=0,
        use_ztfref=use_ztfref,
        gaia_broker=await get_gaia_broker(session),
    )


class SourceFinderGetQuery(BaseModel):
    """Query parameters for generating a finding chart for a source."""

    model_config = ConfigDict(extra="forbid")

    imsize: float = Field(
        default=4.0,
        description="Image size in arcmin (square). Must be between 2 and 15.",
    )
    facility: Literal[*facility_parameters] = Field(
        default="Keck",
        description="Which facility to generate the starlist for",
    )
    image_source: Literal[*source_image_parameters] = Field(
        default="ps1",
        description="Source of the image used in the finding chart. Defaults to ps1",
    )
    use_ztfref: bool = Field(
        default=True,
        description="Use ZTFref catalog for offset star positions, otherwise Gaia DR4",
    )
    obstime: str | None = Field(
        default=None,
        description=(
            "datetime of observation in isoformat (e.g. 2020-12-30T12:34:10). "
            "Defaults to now."
        ),
    )
    type: Literal["png", "pdf"] = Field(
        default="pdf",
        description="output type",
    )
    num_offset_stars: int = Field(
        default=3,
        description="desired number of offset stars [0,4] (default: 3)",
    )
    mag_min: float | None = Field(
        default=None,
        description=(
            "Brightest (smallest) offset-star magnitude to allow. Defaults to the "
            "facility value when omitted."
        ),
    )
    mag_limit: float | None = Field(
        default=None,
        description=(
            "Faintest (largest) offset-star magnitude to allow. Defaults to the "
            "facility value when omitted."
        ),
    )
    as_json: bool = Field(
        default=False,
        description="Return a JSON including the finding chart and star_list",
    )
    use_cache: bool = Field(
        default=True,
        description="Use caching when generating finding charts (default: true)",
    )


class SourceFinderHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str, *, query: SourceFinderGetQuery = None):
        """
        ---
        summary: Retrieve finding chart
        description: Generate a PDF/PNG finding chart to aid in spectroscopy
        tags:
          - sources
          - finding chart
        responses:
          200:
            description: A PDF/PNG finding chart file
            content:
              application/pdf:
                schema:
                  type: string
                  format: binary
              image/png:
                schema:
                  type: string
                  format: binary
              application/json:
                schema:
                  type: object
                  properties:
                    name:
                      type: string
                      description: Name of the file
                    data:
                      type: string
                      format: binary
          400:
            content:
              application/json:
                schema: Error
        """
        query = self.parse_query(SourceFinderGetQuery)

        imsize = query.imsize
        facility = query.facility
        image_source = query.image_source
        use_ztfref = query.use_ztfref
        obstime = query.obstime or utcnow_naive().isoformat()
        try:
            isoparse(obstime)
        except (ValueError, TypeError):
            return self.error("obstime is not valid isoformat")
        output_type = query.type
        num_offset_stars = query.num_offset_stars
        mag_min = query.mag_min
        mag_limit = query.mag_limit
        as_json = query.as_json
        use_cache = query.use_cache

        async with self.AsyncSession() as session:
            try:
                finder = await get_finding_chart_callable(
                    obj_id,
                    session,
                    self.associated_user_object,
                    imsize,
                    use_cache,
                    facility,
                    image_source,
                    use_ztfref,
                    obstime,
                    output_type,
                    num_offset_stars,
                    mag_min=mag_min,
                    mag_limit=mag_limit,
                )
            except ValueError as e:
                status = 404 if str(e) == "Source not found" else 400
                return self.error(str(e), status=status)

            self.push_notification(
                "Finding chart generation in progress. Download will start soon."
            )
            try:
                rez = await IOLoop.current().run_in_executor(None, finder)
                if not rez.get("success", True):
                    return self.error(
                        rez.get("reason", "Could not generate finding chart")
                    )
                if as_json:
                    data = {
                        "finding_chart": base64.b64encode(rez["data"]).decode(),
                        "starlist": rez["starlist"],
                    }
                    if "public_url" in rez:
                        data["public_url"] = rez["public_url"]
                        if finding_charts_cache._max_age:
                            data["public_url_expires_at"] = (
                                utcnow_naive()
                                + datetime.timedelta(
                                    seconds=finding_charts_cache._max_age
                                )
                            )
                    return self.success(data)
                filename = rez["name"]
                data = io.BytesIO(rez["data"])
            except Exception as e:
                # if its a value error with text "Source not found", we return a 404
                if isinstance(e, ValueError) and str(e) == "Source not found":
                    return self.error("Source not found", status=404)

                # otherwise, we log the error and return a 500
                log(f"Error generating finding chart for {obj_id}: {str(e)}")
                traceback.print_exc()
                return self.error(f"Error generating finding chart: {str(e)}")

            await self.send_file(data, filename, output_type=output_type)


class FinderChartFacilitiesHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        """
        ---
        summary: Get finding chart facility parameters
        description: |
          Retrieve the per-facility default parameters used to generate finding
          charts (offset-star magnitude range, search radius, minimum
          separation). Used by the frontend to populate the finder-chart form.
        tags:
          - sources
          - finding chart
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
                          description: |
                            Object keyed by facility name; each value holds
                            radius_degrees, mag_limit (faint end), mag_min
                            (bright end), and min_sep_arcsec.
        """
        return self.success(data=facility_parameters)


class SourceNotificationHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(self, *, body: SourceNotificationPostBody = None):
        """
        ---
        summary: Send a source notification
        description: Send out a new source notification
        tags:
          - sources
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
                              type: string
                              description: New SourceNotification ID
        """
        if not cfg["notifications.enabled"]:
            return self.error("Notifications are not enabled in current deployment.")
        body = self.parse_body(SourceNotificationPostBody)
        data = body.model_dump(exclude_unset=True)

        additional_notes = data.get("additionalNotes")
        if additional_notes is not None:
            additional_notes = additional_notes.strip()

        group_ids = data["groupIds"]

        async with self.AsyncSession() as session:
            source = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == data["sourceId"])
            )
            if source is None:
                return self.error("Source not found", status=404)

            source_id = data["sourceId"]

            source_group_ids_result = await session.scalars(
                Source.select(session.user_or_token, columns=[Source.group_id]).where(
                    Source.obj_id == source_id
                )
            )
            source_group_ids = list(source_group_ids_result.all())

            if bool(set(group_ids).difference(set(source_group_ids))):
                forbidden_groups = list(set(group_ids) - set(source_group_ids))
                return self.error(
                    "Insufficient recipient group access permissions. Not a member of "
                    f"group IDs: {forbidden_groups}."
                )

            level = data["level"]

            groups_result = await session.scalars(
                Group.select(self.current_user).where(Group.id.in_(group_ids))
            )
            groups = list(groups_result.unique().all())
            if {g.id for g in groups} != set(group_ids):
                return self.error(
                    f"Cannot find one or more groups with IDs: {group_ids}."
                )

            new_notification = SourceNotification(
                source_id=source_id,
                groups=groups,
                additional_notes=additional_notes,
                sent_by_id=self.associated_user_object.id,
                level=level,
            )
            session.add(new_notification)
            try:
                await session.commit()
            except python_http_client.exceptions.UnauthorizedError:
                return self.error(
                    "Twilio Sendgrid authorization error. Please ensure "
                    "valid Sendgrid API key is set in server environment as "
                    "per their setup docs."
                )
            except TwilioException:
                return self.error(
                    "Twilio Communication SMS API authorization error. Please ensure "
                    "valid Twilio API key is set in server environment as "
                    "per their setup docs."
                )

            return self.success(data={"id": new_notification.id})


class SurveyThumbnailHandler(BaseHandler):
    @auth_or_token  # We should allow these requests from view-only users (triggered on source page)
    async def post(self, *, body: SurveyThumbnailPostBody = None):
        """
        ---
        summary: Add survey thumbnails to a source
        description: Add survey thumbnails to a source

        tags:
          - sources
          - thumbnails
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
        body = self.parse_body(SurveyThumbnailPostBody)
        data = body.model_dump(exclude_unset=True)
        obj_id = data.get("objID")
        obj_ids = data.get("objIDs")

        if obj_id is None and obj_ids is None:
            return self.error("Missing required parameter objID or objIDs")

        if obj_id is not None:
            obj_ids = [obj_id]

        # SDSS/PS1/LS are generated automatically (this endpoint is hit on
        # source/candidate view). SkyMapper, HST, Chandra and JWST have slow or
        # flaky lookups, so they are only generated when explicitly requested.
        # Configurable so instances without external egress can disable these
        # outbound survey-thumbnail fetches (set misc.external_thumbnail_types: []).
        default_types = cfg.get("misc.external_thumbnail_types", ["sdss", "ps1", "ls"])
        on_demand_types = ["sm", "hst", "chandra", "jwst"]
        requested_types = data.get("types")
        if requested_types:
            if not isinstance(requested_types, list) or any(
                t not in default_types + on_demand_types for t in requested_types
            ):
                return self.error(
                    f"types must be a subset of {default_types + on_demand_types}"
                )
            thumbnail_types = requested_types
        else:
            thumbnail_types = default_types

        async with self.AsyncSession() as session:
            objs_result = await session.scalars(
                Obj.select(session.user_or_token).where(Obj.id.in_(obj_ids))
            )
            objs = objs_result.unique().all()

            if len(objs) != len(obj_ids):
                return self.error("Not all objects found")

            for obj in objs:
                try:
                    await obj.add_linked_thumbnails(thumbnail_types, session)
                except Exception:
                    await session.rollback()
                    return self.error(f"Error adding thumbnails for {obj.id}")

            # Explicit on-demand requests (e.g. HST/Chandra) refresh the source
            # view so the new thumbnails appear without a manual reload.
            if requested_types:
                flow = Flow()
                for obj in objs:
                    flow.push(
                        "*",
                        "skyportal/REFRESH_SOURCE",
                        payload={"obj_key": obj.internal_key},
                    )

        return self.success()


class SourceObservabilityPlotHandler(BaseHandler):
    @auth_or_token
    async def get(
        self, obj_id: ObjId, *, query: SourceObservabilityPlotGetQuery = None
    ):
        """
        ---
        summary: Generate observability plot for a source
        description: Create a summary plot for the observability for a given source.
        tags:
          - localizations
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        query = self.parse_query(SourceObservabilityPlotGetQuery)

        max_airmass = query.maxAirmass
        twilight = query.twilight

        async with self.AsyncSession() as session:
            telescopes_result = await session.scalars(
                Telescope.select(self.current_user)
            )
            telescopes = telescopes_result.unique().all()

            source = await session.scalar(
                Obj.select(self.current_user).where(Obj.id == obj_id)
            )
            if source is None:
                return self.error("Source not found", status=404)
            coords = astropy.coordinates.SkyCoord(source.ra, source.dec, unit="deg")

            trigger_time = Time.now()
            times = trigger_time + np.linspace(0, 1) * u.day

            observers = []
            for telescope in telescopes:
                if not telescope.fixed_location:
                    continue
                location = EarthLocation(
                    lon=telescope.lon * u.deg,
                    lat=telescope.lat * u.deg,
                    height=(telescope.elevation or 0) * u.m,
                )

                observers.append(Observer(location, name=telescope.nickname))
            observers = list(reversed(observers))

            constraints = [
                getattr(AtNightConstraint, f"twilight_{twilight}")(),
                AirmassConstraint(max_airmass),
            ]

            output_format = "pdf"
            fig = plt.figure(figsize=(14, 10))
            width, height = fig.get_size_inches()
            fig.set_size_inches(width, (len(observers) + 1) / 16 * width)
            ax = plt.axes()
            locator = dates.AutoDateLocator()
            formatter = dates.DateFormatter("%H:%M")
            ax.set_xlim([times[0].plot_date, times[-1].plot_date])
            ax.xaxis.set_major_formatter(formatter)
            ax.xaxis.set_major_locator(locator)
            ax.set_xlabel(f"Time from {min(times).datetime.date()} [UTC]")
            plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
            ax.set_yticks(np.arange(len(observers)))
            ax.set_yticklabels([observer.name for observer in observers])
            ax.yaxis.set_tick_params(left=False)
            ax.grid(axis="x")
            ax.spines["bottom"].set_visible(False)
            ax.spines["top"].set_visible(False)

            for i, observer in enumerate(observers):
                observable = 100 * np.dot(
                    1.0, is_event_observable(constraints, observer, coords, times)
                )
                ax.contourf(
                    times.plot_date,
                    [i - 0.4, i + 0.4],
                    np.tile(observable, (2, 1)),
                    levels=np.arange(10, 110, 10),
                    cmap=plt.get_cmap().reversed(),
                )

            buf = io.BytesIO()
            fig.savefig(buf, format=output_format, bbox_inches="tight")
            plt.close(fig)
            buf.seek(0)

            filename = f"observability.{output_format}"
            data = io.BytesIO(buf.read())

            await self.send_file(data, filename, output_type=output_format)


class SourceCopyPhotometryHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(
        self,
        target_id: Annotated[
            str,
            Field(
                description="The obj_id of the target Source (to which the photometry is being copied to)"
            ),
        ],
        *,
        body: SourceCopyPhotometryPostBody = None,
    ):
        """
        ---
        summary: Copy photometry from one source to another
        description: Copy all photometry points from one source to another
        tags:
          - sources
          - photometry
        responses:
          200:
            content:
              application/json:
                schema:
                  allOf:
                    - $ref: '#/components/schemas/Success'
        """
        body = self.parse_body(SourceCopyPhotometryPostBody)

        data = body.model_dump(exclude_unset=True)

        group_ids = data["group_ids"]
        origin_id = data["origin_id"]

        async with self.AsyncSession() as session:
            s = await session.scalar(
                Obj.select(self.current_user).where(Obj.id == target_id)
            )
            if s is None:
                return self.error(f"Source {target_id} not found")

            d = await session.scalar(
                Obj.select(self.current_user).where(Obj.id == origin_id)
            )
            if d is None:
                return self.error(f"Duplicate source {origin_id} not found")

            groups_result = await session.scalars(
                Group.select(self.current_user).where(Group.id.in_(group_ids))
            )
            groups = list(groups_result.unique().all())
            if {g.id for g in groups} != set(group_ids):
                return self.error(
                    f"Cannot find one or more groups with IDs: {group_ids}."
                )

            data_result = await session.scalars(
                Photometry.select(self.current_user)
                .options(
                    selectinload(Photometry.instrument).selectinload(
                        Instrument.telescope
                    )
                )
                .where(Photometry.obj_id == origin_id)
            )
            data = data_result.unique().all()

            query_result = []
            for p in data:
                result = serialize(p, "ab", "both", groups=False, annotations=False)
                query_result.append(result)

            df = pd.DataFrame.from_dict(query_result)
            if df.empty:
                return self.error(f"No photometry found with source {origin_id}")

            drop_columns = list(
                set(df.columns.values)
                - {
                    "mjd",
                    "ra",
                    "dec",
                    "mag",
                    "magerr",
                    "limiting_mag",
                    "filter",
                    "instrument_id",
                }
            )

            df.drop(
                columns=drop_columns,
                inplace=True,
            )
            df["magsys"] = "ab"

            data_out = {
                "obj_id": target_id,
                "group_ids": [g.id for g in groups],
                **df.to_dict(orient="list"),
            }

            ids, _ = await add_external_photometry(
                data_out,
                self.associated_user_object,
                session,
                refresh=True,
            )
            if ids is None:
                return self.error(f"Failed to copy photometry from {origin_id}")

            return self.success()
