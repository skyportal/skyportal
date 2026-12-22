import datetime
import json
import operator
import re
import time
import uuid
from collections import defaultdict
from copy import copy
from typing import Any

import arrow
import astropy.units as u
import healpix_alchemy as ha
import numpy as np
import sqlalchemy as sa
from astropy.time import Time
from marshmallow.exceptions import ValidationError
from skyportal_py_models.candidates import (
    BulkDeleteCandidatesPostBody,
    CandidateGetQuery,
    CandidatePostBody,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased, joinedload, selectinload  # noqa: F401
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.sql import Values, bindparam, column, text
from sqlalchemy.sql.expression import case, cast, func
from sqlalchemy.types import Boolean, Float, Integer, String

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.env import load_env
from baselayer.app.model_util import recursive_to_dict
from baselayer.log import make_log

from ....broker_apis.interface import collect_found_by
from ....models import (
    Allocation,
    Annotation,
    AnnotationOnPhotometry,
    Broker,
    Candidate,
    Classification,
    Comment,
    Filter,
    FollowupRequest,
    GcnEventObj,
    Group,
    Listing,
    Localization,
    LocalizationTile,
    Obj,
    ObjTag,
    ObjToSuperObj,
    Photometry,
    PhotStat,
    Source,
    Spectrum,
    SuperObj,
    Thumbnail,
)
from ....utils.cache import Cache, array_to_bytes, cache_folder
from ....utils.calculations import great_circle_distance
from ....utils.candidates import stale_unsaved_candidates
from ....utils.data_access import (
    accessible_group_and_filter_ids,
    accessible_group_ids_async,
)
from ....utils.parse import (
    get_list_typed,
    get_page_and_n_per_page,
    parse_optional_date,
)
from ....utils.sizeof import SIZE_WARNING_THRESHOLD, sizeof
from ....utils.thumbnail import latest_thumbnails
from ...base import BaseHandler
from ..photometry import load_readable_annotations
from .candidate_filter import get_subquery_for_saved_status

MAX_NUM_DAYS_USING_LOCALIZATION = 31 * 12 * 10  # 10 years

_, cfg = load_env()
cache_dir = f"{cache_folder}/candidates_queries"
cache = Cache(
    cache_dir=cache_dir,
    max_age=cfg["misc.minutes_to_keep_candidate_query_cache"] * 60,
)
log = make_log("api/candidate")


def update_summary_history_if_relevant(results_data, obj, user):
    if "summary" in results_data:
        summary_history = copy(obj.summary_history) if obj.summary_history else []
        summary_params = {
            "set_by_user_id": user.id,
            "set_at_utc": datetime.datetime.now(datetime.UTC).isoformat(),
            "summary": results_data["summary"],
            "is_bot": results_data.get("is_bot", False),
            "analysis_id": results_data.get("analysis_id"),
        }

        if "summary_origin" in results_data:
            summary_params["origin"] = results_data["summary_origin"]

        summary_history.insert(0, summary_params)
        obj.summary = results_data["summary"]
        obj.summary_history = summary_history


def update_redshift_history_if_relevant(request_data, obj, user):
    if "redshift" in request_data:
        redshift_history = copy(obj.redshift_history) if obj.redshift_history else []
        history_params = {
            "set_by_user_id": user.id,
            "set_at_utc": datetime.datetime.now(datetime.UTC).isoformat(),
            "value": request_data["redshift"],
            "uncertainty": request_data.get("redshift_error"),
        }

        origin = request_data.get("redshift_origin")
        if isinstance(origin, str) and origin.strip():
            history_params["origin"] = origin

        if request_data.get("redshift_type"):
            history_params["type"] = request_data["redshift_type"]

        redshift_history.append(history_params)
        obj.redshift_history = redshift_history


def update_withhold_from_tns_if_relevant(request_data, obj, user):
    # Stamped whenever the flag is sent, set or cleared, so a report that did
    # not go out can be traced to whoever last asked for that.
    if "withhold_from_tns" in request_data:
        obj.withhold_from_tns = bool(request_data["withhold_from_tns"])
        obj.withhold_from_tns_set_by_id = user.id
        obj.withhold_from_tns_set_at = datetime.datetime.now(datetime.UTC).replace(
            tzinfo=None
        )


def update_healpix_if_relevant(request_data, obj):
    # first check if the ra and dec is being updated
    ra = request_data.get("ra")
    dec = request_data.get("dec")

    if ra is not None and dec is not None:
        # This adds a healpix index for a new object being created
        obj.healpix = ha.constants.HPX.lonlat_to_healpix(ra * u.deg, dec * u.deg)
        return

    # otherwise make sure healpix is correct
    if obj.ra is not None and obj.dec is not None:
        obj.healpix = ha.constants.HPX.lonlat_to_healpix(
            obj.ra * u.deg, obj.dec * u.deg
        )


def create_photometry_annotations_query(
    session,
    photometry_annotations_filter_origin=None,
    photometry_annotations_filter_before=None,
    photometry_annotations_filter_after=None,
):
    photometry_annotations_query = AnnotationOnPhotometry.select(
        session.user_or_token,
        columns=[
            AnnotationOnPhotometry.obj_id.label("obj_id"),
            func.count(AnnotationOnPhotometry.obj_id).label("count"),
        ],
    ).group_by(AnnotationOnPhotometry.obj_id)
    if photometry_annotations_filter_origin is not None:
        photometry_annotations_query = photometry_annotations_query.where(
            AnnotationOnPhotometry.origin.in_(photometry_annotations_filter_origin)
        )
    if photometry_annotations_filter_before:
        photometry_annotations_query = photometry_annotations_query.where(
            AnnotationOnPhotometry.created_at <= photometry_annotations_filter_before
        )
    if photometry_annotations_filter_after:
        photometry_annotations_query = photometry_annotations_query.where(
            AnnotationOnPhotometry.created_at >= photometry_annotations_filter_after
        )

    return photometry_annotations_query


async def fetch_obj_data(model, options, obj_id, session):
    """Async fetch of all rows of ``model`` for ``obj_id``."""
    result = await session.scalars(
        model.select(session.user_or_token, options=options).where(
            model.obj_id == obj_id
        )
    )
    return result.unique().all()


async def fetch_obj_data_by_obj(model, options, obj_ids, session, *extra_where):
    """Async batch fetch of ``model`` rows grouped by ``obj_id`` for a whole page."""
    by_obj = defaultdict(list)
    if not obj_ids:
        return by_obj
    stmt = model.select(session.user_or_token, options=options).where(
        model.obj_id.in_(obj_ids),
        *extra_where,
    )
    result = await session.scalars(stmt)
    for row in result.unique().all():
        by_obj[row.obj_id].append(row)
    return by_obj


def serialize_comment(comment):
    return {
        **{k: v for k, v in comment.to_dict().items() if k != "attachment_bytes"},
        "groups": [g.to_dict() for g in comment.groups],
        "author": {
            **comment.author.to_dict(),
            "gravatar_url": comment.author.gravatar_url,
        },
    }


async def include_requested_obj_data(
    obj_id,
    candidate,
    query,
    session,
    include_phot_annotations,
    annotations=None,
    super_objs=None,
    photometry=None,
    spectra=None,
    comments=None,
    followup_requests=None,
):
    """Add object data to the candidate dictionary based on the query
    parameters. Async equivalent of the previous sync version — uses
    ``selectinload`` to avoid lazy loads on the merged objects.

    Parameters
    ----------
    obj_id : str
        The object ID
    candidate : dict
        The candidate dictionary
    query : `CandidateGetQuery`
        The parsed query parameters
    session : ``sqlalchemy.ext.asyncio.AsyncSession``
    include_phot_annotations : bool
        Whether to include photometry annotations
    annotations : list of `Annotation`, optional
        The object's annotations, when already loaded for a whole page
    super_objs : list of `SuperObj`, optional
        The object's super-objects with ``objs`` loaded, when already loaded
        for a whole page
    photometry : list of `Photometry`, optional
        The object's photometry with ``instrument`` loaded, when already
        loaded for a whole page
    spectra : list of `Spectrum`, optional
        The object's spectra with ``instrument`` loaded, when already loaded
        for a whole page
    comments : list of `Comment`, optional
        The object's channel-less comments with ``author`` and ``groups``
        loaded, when already loaded for a whole page
    followup_requests : list of `FollowupRequest`, optional
        The object's followup requests with ``allocation`` and ``requester``
        loaded, when already loaded for a whole page

    Returns
    -------
    dict
        The updated candidate dictionary
    """
    if query.includePhotometry:
        phot_options = [selectinload(Photometry.instrument)]
        if photometry is None:
            photometry = await fetch_obj_data(Photometry, phot_options, obj_id, session)

        if include_phot_annotations:
            await load_readable_annotations(session, photometry)
            candidate["photometry"] = [
                {
                    **phot.to_dict(),
                    "annotations": [
                        annotation.to_dict() for annotation in phot.annotations
                    ],
                }
                for phot in photometry
            ]
        else:
            candidate["photometry"] = photometry

    if query.includeSpectra:
        if spectra is None:
            spectra = await fetch_obj_data(
                Spectrum, [selectinload(Spectrum.instrument)], obj_id, session
            )
        candidate["spectra"] = spectra

    if query.includeComments:
        if comments is None:
            comments_result = await session.scalars(
                Comment.select(
                    session.user_or_token,
                    options=[
                        selectinload(Comment.author),
                        selectinload(Comment.groups),
                    ],
                )
                .where(Comment.obj_id == obj_id)
                .where(Comment.channel.is_(None))
            )
            comments = comments_result.unique().all()
        candidate["comments"] = sorted(
            map(serialize_comment, comments),
            key=lambda x: x["created_at"],
            reverse=True,
        )
    if query.includeFollowupRequests:
        if followup_requests is None:
            followup_requests = await fetch_obj_data(
                FollowupRequest,
                [
                    selectinload(FollowupRequest.allocation).selectinload(
                        Allocation.instrument
                    ),
                    selectinload(FollowupRequest.allocation).selectinload(
                        Allocation.group,
                    ),
                    selectinload(FollowupRequest.requester),
                ],
                obj_id,
                session,
            )
        candidate["followup_requests"] = followup_requests

    if query.includeAssociatedObjs:
        # For each associated obj, we include the same info as for duplicates
        # (obj_id, ra, dec, separation), plus super_obj_{id,name}.
        if super_objs is None:
            super_objs_result = await session.scalars(
                sa.select(SuperObj)
                .options(selectinload(SuperObj.objs))
                .where(SuperObj.objs.any(Obj.id == obj_id))
            )
            super_objs = super_objs_result.unique().all()
        associated_objs = []
        for super_obj in super_objs:
            super_obj_id = super_obj.id
            super_obj_name = super_obj.name
            for obj in super_obj.objs:
                if obj.id == obj_id:
                    continue
                associated_objs.append(
                    {
                        "obj_id": obj.id,
                        "ra": obj.ra,
                        "dec": obj.dec,
                        "separation": great_circle_distance(
                            candidate["ra"], candidate["dec"], obj.ra, obj.dec
                        )
                        * 3600,
                        "super_obj_id": super_obj_id,
                        "super_obj_name": super_obj_name,
                    }
                )
        candidate["associated_objs"] = sorted(
            associated_objs, key=lambda x: x["separation"]
        )

    if annotations is None:
        annotations = await fetch_obj_data(
            Annotation, [selectinload(Annotation.groups)], obj_id, session
        )
    candidate["annotations"] = sorted(annotations, key=lambda x: x.origin)
    return candidate


async def attach_tags(candidates, session):
    if not candidates:
        return
    tags_result = await session.scalars(
        ObjTag.select(session.user_or_token)
        .options(selectinload(ObjTag.objtagoption))
        .where(ObjTag.obj_id.in_([c["id"] for c in candidates]))
    )
    tags_by_obj = {}
    for tag in tags_result.all():
        tags_by_obj.setdefault(tag.obj_id, []).append(
            {**tag.to_dict(), "name": tag.objtagoption.name}
        )
    for candidate in candidates:
        candidate["tags"] = tags_by_obj.get(candidate["id"], [])


async def attach_comment_counts(candidates, session):
    if not candidates:
        return
    comment_id = sa.distinct(Comment.id)
    result = await session.execute(
        Comment.select(
            session.user_or_token,
            columns=[
                Comment.obj_id,
                func.count(comment_id),
                func.count(comment_id).filter(Comment.bot.is_(True)),
            ],
        )
        .where(Comment.obj_id.in_([c["id"] for c in candidates]))
        .where(Comment.channel.is_(None))
        .group_by(Comment.obj_id)
    )
    counts = {obj_id: (total, bots) for obj_id, total, bots in result.all()}
    for candidate in candidates:
        total, bots = counts.get(candidate["id"], (0, 0))
        candidate["comment_count"] = total
        candidate["bot_comment_count"] = bots


async def attach_gcn_matches(candidates, session):
    if not candidates:
        return
    result = await session.scalars(
        GcnEventObj.select(session.user_or_token)
        .options(selectinload(GcnEventObj.localization))
        .where(GcnEventObj.obj_id.in_([c["id"] for c in candidates]))
        .where(GcnEventObj.status != "rejected")
        .order_by(GcnEventObj.dateobs.desc())
    )
    matches_by_obj = {}
    for row in result.all():
        matches_by_obj.setdefault(row.obj_id, []).append(
            {
                "dateobs": row.dateobs,
                "status": row.status,
                "localization_name": row.localization.localization_name
                if row.localization
                else None,
            }
        )
    for candidate in candidates:
        candidate["gcn_matches"] = matches_by_obj.get(candidate["id"], [])


def add_computed_fields(candidate_info, obj):
    if obj.photstats and obj.photstats[-1].last_detected_mjd is not None:
        candidate_info["last_detected_at"] = Time(
            obj.photstats[-1].last_detected_mjd, format="mjd"
        ).datetime
    else:
        candidate_info["last_detected_at"] = None
    candidate_info["gal_lon"] = obj.gal_lon_deg
    candidate_info["gal_lat"] = obj.gal_lat_deg
    candidate_info["luminosity_distance"] = obj.luminosity_distance
    candidate_info["dm"] = obj.dm
    candidate_info["angular_diameter_distance"] = obj.angular_diameter_distance


async def linked_thumbnails(obj_ids, session):
    own, linked = aliased(ObjToSuperObj), aliased(ObjToSuperObj)
    pairs = set(
        (
            await session.execute(
                sa.select(own.obj_id, linked.obj_id)
                .join(linked, linked.super_obj_id == own.super_obj_id)
                .where(own.obj_id.in_(obj_ids), linked.obj_id != own.obj_id)
            )
        ).all()
    )
    by_obj = defaultdict(list)
    if not pairs:
        return by_obj
    thumbnails = await session.scalars(
        Thumbnail.select(session.user_or_token).where(
            Thumbnail.obj_id.in_({linked_id for _, linked_id in pairs})
        )
    )
    by_linked = defaultdict(list)
    for t in thumbnails.all():
        by_linked[t.obj_id].append(t)
    for obj_id, linked_id in pairs:
        by_obj[obj_id].extend(by_linked[linked_id])
    return by_obj


async def stack_linked_objs(session, obj_ids):
    """[obj_id, stack_id] rows, objs linked by a non-moving SuperObj stacked under the best-ranked."""
    links = await session.execute(
        sa.select(ObjToSuperObj.super_obj_id, ObjToSuperObj.obj_id)
        .join(SuperObj, SuperObj.id == ObjToSuperObj.super_obj_id)
        .where(
            ObjToSuperObj.obj_id
            == sa.any_(
                sa.bindparam("obj_ids", list(obj_ids), type_=sa.ARRAY(sa.String))
            ),
            SuperObj.is_roid.is_not(True),
        )
    )
    members = defaultdict(list)
    for super_obj_id, obj_id in links.all():
        members[super_obj_id].append(obj_id)

    rank = {obj_id: i for i, obj_id in enumerate(obj_ids)}
    parent = {}

    def root(obj_id):
        while obj_id in parent:
            obj_id = parent[obj_id]
        return obj_id

    for linked in members.values():
        roots = {root(obj_id) for obj_id in linked}
        best = min(roots, key=rank.get)
        for other in roots - {best}:
            parent[other] = best

    stacks = defaultdict(list)
    for obj_id in obj_ids:
        stacks[root(obj_id)].append(obj_id)
    return np.array(
        [[obj_id, stack_id] for stack_id, objs in stacks.items() for obj_id in objs],
        dtype=str,
    ).reshape(-1, 2)


# The galactic pole, J2000. Latitude is derived from ra/dec rather than stored,
# so the cut is an expression rather than a column comparison.
_NGP_RA_DEG = 192.85948
_NGP_DEC_DEG = 27.12825

# A jsonb text value only casts to float if it looks like a number; Postgres has
# no try-cast, so the shape is checked before the cast.
_NUMERIC_RE = r"^-?[0-9]+\.?[0-9]*([eE][-+]?[0-9]+)?$"


def abs_galactic_latitude():
    """|b| in degrees, as an expression over an Obj's ra/dec."""
    return sa.func.abs(
        sa.func.degrees(
            sa.func.asin(
                sa.func.sind(Obj.dec) * sa.func.sind(_NGP_DEC_DEG)
                + sa.func.cosd(Obj.dec)
                * sa.func.cosd(_NGP_DEC_DEG)
                * sa.func.cosd(Obj.ra - _NGP_RA_DEG)
            )
        )
    )


def crossmatch_value_clause(origin, key, comparison):
    """EXISTS over the crossmatch annotation's per-event entries.

    A GCN crossmatch stores one entry per event keyed by event name, so
    `delta_t`, `sgscore` and the rest sit one level down; a filter on a
    top-level key of that name matches nothing. `comparison` receives the
    numeric value of `key` within an entry and returns the test to apply.
    """
    entry = sa.func.jsonb_each(Annotation.data).table_valued("key", "value").lateral()
    text_value = entry.c.value.op("->>")(key)
    return (
        sa.select(sa.literal(1))
        .select_from(Annotation)
        .join(entry, sa.true())
        .where(
            Annotation.obj_id == Obj.id,
            sa.func.lower(Annotation.origin) == origin.lower(),
            sa.func.jsonb_typeof(entry.c.value) == "object",
            text_value.op("~")(_NUMERIC_RE),
            comparison(sa.cast(text_value, sa.Float)),
        )
        .exists()
    )


class CandidateHandler(BaseHandler):
    @auth_or_token
    async def head(self, obj_id=None):
        """
        ---
        single:
          summary: Check if a Candidate exists
          description: Check if a Candidate exists
          tags:
            - candidates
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
            stmt = "SELECT id FROM candidates WHERE obj_id = :objID"
            if not self.associated_user_object.is_admin:
                query_params.append(
                    bindparam(
                        "userID", value=self.associated_user_object.id, type_=sa.Integer
                    )
                )
                stmt += " AND filter_id IN (SELECT DISTINCT(filters.id) FROM filters INNER JOIN group_users ON filters.group_id = group_users.group_id WHERE group_users.user_id = :userID)"
            stmt += " LIMIT 1"

            stmt = text(stmt).bindparams(*query_params).columns(id=sa.Integer)
            result = await session.execute(stmt)
            if result.fetchone():
                return self.success()
            return self.error(
                message=f"No candidate with object ID {obj_id}", status=404
            )

    @auth_or_token
    async def get(self, obj_id: str = None, *, query: CandidateGetQuery = None):
        """
        ---
        single:
          summary: Get a candidate
          description: Retrieve a candidate
          tags:
            - candidates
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
          summary: Retrieve multiple candidates
          description: Retrieve all candidates
          tags:
            - candidates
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
                              candidates:
                                type: array
                                items:
                                  allOf:
                                    - $ref: '#/components/schemas/Obj'
                                    - type: object
                                      properties:
                                        is_source:
                                          type: boolean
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

        query = self.parse_query(CandidateGetQuery)

        start = time.time()

        include_alerts = query.includeAlerts

        if obj_id is not None:
            async with self.AsyncSession() as session:
                query_options = [
                    selectinload(Obj.thumbnails),
                    selectinload(Obj.photstats),
                ]

                c = await session.scalar(
                    Obj.select(session.user_or_token, options=query_options).where(
                        Obj.id == obj_id
                    )
                )
                if c is None:
                    return self.error("Invalid ID")
                candidate_info = recursive_to_dict(c)
                # frontend ws-refresh keys on internal_key (dropped by Obj.to_dict)
                candidate_info["internal_key"] = c.internal_key
                linked = await linked_thumbnails([obj_id], session)
                candidate_info["thumbnails"] = latest_thumbnails(
                    [*c.thumbnails, *linked[obj_id]]
                )

                if include_alerts:
                    accessible_candidates_result = await session.scalars(
                        Candidate.select(session.user_or_token).where(
                            Candidate.obj_id == obj_id
                        )
                    )
                    accessible_candidates = accessible_candidates_result.unique().all()
                    filter_ids = [cand.filter_id for cand in accessible_candidates]

                    passing_alerts = [
                        {
                            "filter_id": cand.filter_id,
                            "passing_alert_id": cand.passing_alert_id,
                            "passed_at": cand.passed_at,
                        }
                        for cand in accessible_candidates
                    ]
                    candidate_info["filter_ids"] = filter_ids
                    candidate_info["passing_alerts"] = passing_alerts

                candidate_info = await include_requested_obj_data(
                    obj_id,
                    candidate_info,
                    query,
                    session,
                    include_phot_annotations=True,
                )

                stmt = Source.select(session.user_or_token).where(
                    Source.obj_id == obj_id
                )
                count_stmt = sa.select(func.count()).select_from(
                    stmt.distinct().subquery()
                )
                candidate_info["is_source"] = await session.scalar(count_stmt)
                if candidate_info["is_source"]:
                    source_subquery = (
                        Source.select(session.user_or_token)
                        .where(Source.obj_id == obj_id)
                        .where(Source.active.is_(True))
                        .subquery()
                    )
                    saved_groups_result = await session.scalars(
                        Group.select(session.user_or_token).join(
                            source_subquery, Group.id == source_subquery.c.group_id
                        )
                    )
                    candidate_info["saved_groups"] = saved_groups_result.unique().all()
                classifications_result = await session.scalars(
                    Classification.select(session.user_or_token).where(
                        Classification.obj_id == obj_id
                    )
                )
                candidate_info["classifications"] = (
                    classifications_result.unique().all()
                )
                add_computed_fields(candidate_info, c)
                await attach_tags([candidate_info], session)
                await attach_comment_counts([candidate_info], session)
                await attach_gcn_matches([candidate_info], session)
                candidate_info = recursive_to_dict(candidate_info)

                query_size = sizeof(candidate_info)
                if query_size >= SIZE_WARNING_THRESHOLD:
                    end = time.time()
                    duration = end - start
                    log(
                        f"User {self.associated_user_object.id} candidate query for object {obj_id} returned {query_size} bytes in {duration} seconds"
                    )

                return self.success(data=candidate_info)

        page_number = query.pageNumber
        n_per_page = query.numPerPage

        # Lightweight autocomplete for the toolbar quick-search: return candidate
        # obj_ids matching a partial name, skipping the heavy scanning-page query.
        name_only = query.nameOnly
        obj_id_partial = query.objID
        if name_only and obj_id_partial:
            async with self.AsyncSession() as session:
                group_ids = await accessible_group_ids_async(
                    session.user_or_token, session
                )
                matches = await session.scalars(
                    sa.select(Obj.id)
                    .where(
                        Obj.id.icontains(obj_id_partial.strip(), autoescape=True),
                        sa.exists().where(
                            Candidate.obj_id == Obj.id,
                            Candidate.filter_id.in_(
                                sa.select(Filter.id).where(
                                    Filter.group_id.in_(group_ids)
                                )
                            ),
                        ),
                    )
                    .order_by(Obj.id)
                    .limit(int(n_per_page))
                )
                return self.success(
                    data={"candidates": [{"id": oid} for oid in matches.all()]}
                )
        # Not documented in API docs as this is for frontend-only usage & will confuse
        # users looking through the API docs
        query_id = query.queryID
        saved_status = query.savedStatus
        saved_group_ids = query.savedGroupIDs
        start_date = query.startDate
        end_date = query.endDate
        group_ids = query.groupIDs
        filter_ids = query.filterIDs
        sort_by_origin = query.sortByAnnotationOrigin
        annotation_filter_list = query.annotationFilterList
        min_abs_galactic_latitude = query.minAbsGalacticLatitude
        max_sgscore = query.maxSgscore
        max_credible_level = query.maxCredibleLevel
        min_distpsnr = query.minDistpsnr
        min_ndethist = query.minNdethist
        prompt_delta_t = query.promptDeltaT
        max_delta_t = query.maxDeltaT
        crossmatch_origin = query.crossmatchOrigin
        classifications = query.classifications
        classifications_reject = query.classificationsReject
        min_redshift = query.minRedshift
        max_redshift = query.maxRedshift
        list_name = query.listName
        list_name_reject = query.listNameReject
        autosave = query.autosave
        autosave_group_ids = query.autosaveGroupIds
        if autosave and not {"Upload data", "System admin"} & set(
            self.current_user.permissions
        ):
            return self.error(
                "autosave requires the Upload data permission.", status=403
            )
        photometry_annotations_filter = query.photometryAnnotationsFilter
        photometry_annotations_filter_origin = query.photometryAnnotationsFilterOrigin
        photometry_annotations_filter_after = query.photometryAnnotationsFilterAfter
        photometry_annotations_filter_before = query.photometryAnnotationsFilterBefore
        # Parse to naive datetimes so the query compares against the timestamp
        # column rather than a string (Postgres has no timestamp >= text op).
        if photometry_annotations_filter_after is not None:
            try:
                photometry_annotations_filter_after = arrow.get(
                    photometry_annotations_filter_after
                ).naive
            except Exception:
                return self.error(
                    f"Invalid photometryAnnotationsFilterAfter: "
                    f"{photometry_annotations_filter_after}"
                )
        if photometry_annotations_filter_before is not None:
            try:
                photometry_annotations_filter_before = arrow.get(
                    photometry_annotations_filter_before
                ).naive
            except Exception:
                return self.error(
                    f"Invalid photometryAnnotationsFilterBefore: "
                    f"{photometry_annotations_filter_before}"
                )
        photometry_annotations_filter_min_count = (
            query.photometryAnnotationsFilterMinCount
        )

        first_detected_date = query.firstDetectionAfter
        last_detected_date = query.lastDetectionBefore
        number_of_detections = query.numberDetections
        require_detections = query.requireDetections
        exclude_forced_photometry = query.excludeForcedPhotometry
        localization_dateobs = query.localizationDateobs
        localization_name = query.localizationName
        localization_cumprob = query.localizationCumprob

        if localization_dateobs is not None:
            try:
                localization_dateobs = arrow.get(localization_dateobs).naive
            except Exception:
                return self.error(
                    f"Invalid localizationDateobs: {localization_dateobs}"
                )

        if (localization_dateobs or localization_name) and require_detections:
            if (
                not first_detected_date
                or not last_detected_date
                or number_of_detections is None
            ):
                return self.error(
                    "must specify startDate, endDate and numberDetections when requireDetections is True and "
                    "filtering by localizationDateobs or localizationName"
                )
            try:
                first_detected_date = arrow.get(first_detected_date).datetime
                last_detected_date = arrow.get(last_detected_date).datetime
            except Exception:
                return self.error(
                    "firstDetectionAfter and lastDetectionBefore must be valid UTC dates"
                )
            if first_detected_date > last_detected_date:
                return self.error(
                    "startDate must be before endDate when filtering by localizationDateobs or localizationName",
                )
            if (
                last_detected_date - first_detected_date
            ).days > MAX_NUM_DAYS_USING_LOCALIZATION:
                return self.error(
                    "startDate and endDate must be less than 10 years apart when filtering by localizationDateobs or localizationName",
                )

        try:
            page_number, n_per_page = get_page_and_n_per_page(page_number, n_per_page)
        except ValueError as e:
            return self.error(str(e))
        if saved_group_ids is not None:
            try:
                saved_group_ids = get_list_typed(
                    saved_group_ids, int, error_msg="Invalid savedGroupIDs value"
                )
            except ValueError as e:
                return self.error(str(e))

        async with self.AsyncSession() as session:
            # first, we get the list of group IDs and filter IDs
            # that the user has access to
            try:
                group_ids, filter_ids = await accessible_group_and_filter_ids(
                    session,
                    session.user_or_token,
                    group_ids,
                    filter_ids,
                )
            except ValueError as e:
                return self.error(str(e))

            # since we verified filter and group IDs already, we can safely
            # query the candidates table without applying data access rules
            # i.e. sa.select(Candidate) instead of Candidate.select(session.user_or_token)
            # this will simplify the query generated by sqlalchemy and improve performance
            candidate_query = sa.select(Candidate).where(
                Candidate.filter_id.in_(filter_ids)
            )
            try:
                start_date = parse_optional_date(start_date)
            except Exception as e:
                return self.error(f"Invalid startDate value: {e}")
            try:
                end_date = parse_optional_date(end_date)
            except Exception as e:
                return self.error(f"Invalid endDate value: {e}")
            if start_date:
                candidate_query = candidate_query.where(
                    Candidate.passed_at >= start_date
                )
            if end_date:
                candidate_query = candidate_query.where(Candidate.passed_at <= end_date)
            candidate_subquery = candidate_query.subquery()
            # We'll join in the nested data for Obj (like photometry) later
            q = sa.select(Obj.id).join(
                candidate_subquery, Obj.id == candidate_subquery.c.obj_id
            )
            if query.movingObjects:
                linked_track = (
                    sa.select(Annotation.id)
                    .where(
                        Annotation.obj_id == Obj.id,
                        Annotation.data.has_key("track_id"),
                    )
                    .exists()
                )
                q = q.where(sa.or_(Obj.is_roid.is_(True), linked_track))
            accessible_ids = await accessible_group_ids_async(
                session.user_or_token, session
            )
            if annotation_filter_list is not None:
                q = q.outerjoin(
                    Annotation,
                    sa.and_(
                        Obj.id == Annotation.obj_id,
                        Annotation.groups.any(Group.id.in_(accessible_ids)),
                    ),
                )

            if classifications:
                classifications_subquery = (
                    Classification.select(
                        session.user_or_token, columns=[Classification.obj_id]
                    )
                    .where(Classification.classification.in_(classifications))
                    .subquery()
                )
                q = q.join(
                    classifications_subquery,
                    Obj.id == classifications_subquery.c.obj_id,
                )
            if classifications_reject:
                # here we want to keep candidates that:
                #   1. have no classification
                #   2. do not have one of the classifications_reject as a classification
                # first create a subquery to get the classifications we are trying to avoid
                classifications_reject_subquery = (
                    Classification.select(
                        session.user_or_token, columns=[Classification.obj_id]
                    )
                    .where(Classification.classification.in_(classifications_reject))
                    .subquery()
                )
                # then left outer join on that subquery
                q = q.outerjoin(
                    classifications_reject_subquery,
                    Obj.id == classifications_reject_subquery.c.obj_id,
                ).where(classifications_reject_subquery.c.obj_id.is_(None))

            if sort_by_origin is None:
                # Don't apply the order by just yet. Save it so we can pass it to
                # the LIMIT/OFFSET helper function down the line once other query
                # params are set.
                order_by = [candidate_subquery.c.passed_at.desc().nullslast(), Obj.id]

            # drop inaccessible groups first, so a stale list falls back too
            if saved_group_ids:
                saved_group_ids = [g for g in saved_group_ids if g in accessible_ids]
            q = await get_subquery_for_saved_status(
                q,
                saved_status,
                saved_group_ids or group_ids,
                session.user_or_token,
                session,
            )

            if min_redshift is not None:
                try:
                    min_redshift = float(min_redshift)
                except ValueError:
                    return self.error(
                        "Invalid values for minRedshift - could not convert to float"
                    )
                q = q.where(Obj.redshift >= min_redshift)
            if max_redshift is not None:
                try:
                    max_redshift = float(max_redshift)
                except ValueError:
                    return self.error(
                        "Invalid values for maxRedshift - could not convert to float"
                    )
                q = q.where(Obj.redshift <= max_redshift)

            if query.annotationExcludeOrigin or query.annotationExcludeOutdatedDate:
                return self.error(
                    "annotationExcludeOrigin and annotationExcludeOutdatedDate parameters are no longer supported"
                )

            if list_name is not None:
                listing_subquery = (
                    Obj.select(session.user_or_token, columns=[Obj.id])
                    .join(Listing)
                    .where(
                        Listing.list_name == list_name,
                        Listing.user_id == self.associated_user_object.id,
                    )
                    .subquery()
                )
                q = q.join(listing_subquery, Obj.id == listing_subquery.c.id)
            if list_name_reject is not None:
                right = (
                    Obj.select(session.user_or_token, columns=[Obj.id])
                    .join(Listing)
                    .where(
                        Listing.list_name == list_name_reject,
                        Listing.user_id == self.associated_user_object.id,
                    )
                    .subquery()
                )

                q = q.outerjoin(right, Obj.id == right.c.id).where(right.c.id.is_(None))

            # A source on a star is not a counterpart however promptly it was
            # seen, so the star cut applies to everything.
            if max_sgscore is not None:
                q = q.where(
                    crossmatch_value_clause(
                        crossmatch_origin, "sgscore", lambda v: v < max_sgscore
                    )
                )

            # A position in the localization's tail can be tens of degrees from
            # the event, which no amount of promptness redeems.
            if max_credible_level is not None:
                q = q.where(
                    crossmatch_value_clause(
                        crossmatch_origin,
                        "credible_level",
                        lambda v: v <= max_credible_level,
                    )
                )

            # Sitting on a catalogued source argues against a counterpart.
            # A negative distance means no PS1 match at all, the good case,
            # so it passes rather than being compared.
            if min_distpsnr is not None:
                q = q.where(
                    crossmatch_value_clause(
                        crossmatch_origin,
                        "distpsnr",
                        lambda v: sa.or_(v < 0, v >= min_distpsnr),
                    )
                )

            # A counterpart is not one however well it scores if it arrived long
            # after the event, so the age cut applies to everything.
            if max_delta_t is not None:
                q = q.where(
                    crossmatch_value_clause(
                        crossmatch_origin,
                        "delta_t",
                        lambda v: sa.func.abs(v) <= max_delta_t,
                    )
                )

            # The latitude and detection-history cuts thin a backlog of late,
            # poorly constrained candidates. A candidate seen within
            # promptDeltaT days of the event is worth a look on that basis
            # alone, so it is spared them. With neither cut set there is nothing
            # to be spared, and promptDeltaT is an age cut in its own right.
            late_conditions = []
            if min_ndethist is not None:
                late_conditions.append(
                    crossmatch_value_clause(
                        crossmatch_origin, "ndethist", lambda v: v >= min_ndethist
                    )
                )
            if min_abs_galactic_latitude is not None:
                late_conditions.append(
                    abs_galactic_latitude() >= min_abs_galactic_latitude
                )
            prompt = (
                crossmatch_value_clause(
                    crossmatch_origin,
                    "delta_t",
                    lambda v: sa.func.abs(v) <= prompt_delta_t,
                )
                if prompt_delta_t is not None
                else None
            )
            if late_conditions:
                if prompt is not None:
                    q = q.where(sa.or_(prompt, sa.and_(*late_conditions)))
                else:
                    q = q.where(sa.and_(*late_conditions))
            elif prompt is not None:
                q = q.where(prompt)

            if annotation_filter_list is not None:
                # Parse annotation filter list objects from the query string
                # and apply the filters to the query

                for item in re.split(r",(?={)", annotation_filter_list):
                    try:
                        new_filter = json.loads(item)
                    except json.decoder.JSONDecodeError:
                        return self.error(
                            "Could not parse JSON objects for annotation filtering"
                        )

                    if "origin" not in new_filter:
                        return self.error(
                            f'Invalid annotation filter list item {item}: "origin" is required.'
                        )

                    if "key" not in new_filter:
                        return self.error(
                            f'Invalid annotation filter list item {item}: "key" is required.'
                        )

                    if "value" in new_filter:
                        value = new_filter["value"]
                        if isinstance(value, bool):
                            q = q.where(
                                Annotation.origin == new_filter["origin"],
                                Annotation.data[new_filter["key"]].astext.cast(Boolean)
                                == value,
                            )
                        else:
                            # Test if the value is a nested object
                            try:
                                value = json.loads(value)
                                # If a nested object, we put the value through the
                                # JSON loads/dumps pipeline to get a string formatted
                                # like Postgres will for its JSONB ->> text operation
                                # For some reason, for example, not doing this will
                                # have value = { "key": "value" } (with the extra
                                # spaces around the braces) and cause the filter to
                                # fail.
                                value = json.dumps(value)
                            except json.decoder.JSONDecodeError:
                                # If not, this is just a string field and we don't
                                # need the string formatting above
                                pass
                            q = q.where(
                                Annotation.origin == new_filter["origin"],
                                Annotation.data[new_filter["key"]].astext == value,
                            )
                    elif "min" in new_filter and "max" in new_filter:
                        try:
                            min_value = float(new_filter["min"])
                            max_value = float(new_filter["max"])
                            q = q.where(
                                Annotation.origin == new_filter["origin"],
                                Annotation.data[new_filter["key"]].cast(Float)
                                >= min_value,
                                Annotation.data[new_filter["key"]].cast(Float)
                                <= max_value,
                            )
                        except ValueError:
                            return self.error(
                                f"Invalid annotation filter list item: {item}. The min/max provided is not a valid number."
                            )
                    else:
                        return self.error(
                            f'Invalid annotation filter list item: {item}. Should have either "value" or "min" and "max"'
                        )

            if sort_by_origin is not None:
                sort_by_key = query.sortByAnnotationKey
                sort_by_order = query.sortByAnnotationOrder
                # Sorting joins only the origin being sorted on. Joining every
                # annotation instead multiplies the candidate rows by however
                # many an object carries, which the DISTINCT ON below then has
                # to collapse -- enough to hit the statement timeout.
                sort_annotation = aliased(Annotation)
                q = q.outerjoin(
                    sort_annotation,
                    sa.and_(
                        Obj.id == sort_annotation.obj_id,
                        sort_annotation.origin == sort_by_origin,
                        sort_annotation.groups.any(Group.id.in_(accessible_ids)),
                    ),
                )
                # Objects carrying that origin still sort ahead of those without
                # it, as they did when every annotation was joined.
                origin_sort_order = case(
                    (sort_annotation.id.isnot(None), 1),
                    else_=None,
                )
                annotation_sort_criterion = (
                    sort_annotation.data[sort_by_key].desc().nullslast()
                    if sort_by_order == "desc"
                    else sort_annotation.data[sort_by_key].nullslast()
                )
                # Don't apply the order by just yet. Save it so we can pass it to
                # the LIMIT/OFFSET helper function.
                order_by = [
                    origin_sort_order.nullslast(),
                    annotation_sort_criterion,
                    candidate_subquery.c.passed_at.desc().nullslast(),
                    Obj.id,
                ]

            if photometry_annotations_filter is not None:
                photometry_annotations_filter = [
                    item.strip() for item in photometry_annotations_filter
                ]
            if photometry_annotations_filter_origin is not None:
                photometry_annotations_filter_origin = [
                    item.strip() for item in photometry_annotations_filter_origin
                ]

            if (
                photometry_annotations_filter_origin is not None
                or photometry_annotations_filter_before is not None
                or photometry_annotations_filter_after is not None
                or photometry_annotations_filter is not None
            ):
                photometry_annotations_query = create_photometry_annotations_query(
                    session,
                    photometry_annotations_filter_origin=photometry_annotations_filter_origin,
                    photometry_annotations_filter_before=photometry_annotations_filter_before,
                    photometry_annotations_filter_after=photometry_annotations_filter_after,
                )
                if photometry_annotations_filter is not None:
                    for ann_filt in photometry_annotations_filter:
                        ann_split = ann_filt.split(":")
                        if len(ann_split) not in (1, 3):
                            return self.error(
                                "Invalid photometryAnnotationsFilter value -- annotation filter must have 1 or 3 values"
                            )
                        name = ann_split[0].strip()

                        if len(ann_split) == 3:
                            value = ann_split[1].strip()
                            try:
                                value = float(value)
                            except ValueError as e:
                                return self.error(
                                    f"Invalid annotation filter value: {e}"
                                )
                            op = ann_split[2].strip()
                            if op not in {"lt", "le", "eq", "ne", "ge", "gt"}:
                                return self.error(f"Invalid operator: {op}")
                            comp_function = getattr(operator, op)

                            photometry_annotations_query = (
                                photometry_annotations_query.where(
                                    comp_function(
                                        AnnotationOnPhotometry.data[name],
                                        cast(value, JSONB),
                                    )
                                )
                            )
                        else:
                            photometry_annotations_query = (
                                photometry_annotations_query.where(
                                    AnnotationOnPhotometry.data[name].astext.is_not(
                                        None
                                    )
                                )
                            )

                photometry_annotations_subquery = (
                    photometry_annotations_query.subquery()
                )
                obj_photometry_annotations_query = sa.select(Obj.id).join(
                    photometry_annotations_subquery,
                    sa.and_(
                        photometry_annotations_subquery.c.count
                        >= photometry_annotations_filter_min_count,
                        photometry_annotations_subquery.c.obj_id == Obj.id,
                    ),
                )
                obj_photometry_annotations_subquery = (
                    obj_photometry_annotations_query.subquery()
                )

                q = q.join(
                    obj_photometry_annotations_subquery,
                    Obj.id == obj_photometry_annotations_subquery.c.id,
                )
            if require_detections:
                photstat_subquery_columns = [PhotStat.obj_id]
                photstat_subquery_conditions = []
                if first_detected_date is not None:
                    column = (
                        PhotStat.first_detected_no_forced_phot_mjd
                        if exclude_forced_photometry
                        else PhotStat.first_detected_mjd
                    )
                    photstat_subquery_columns.append(column)
                    photstat_subquery_conditions.append(
                        column >= Time(first_detected_date).mjd
                    )
                if last_detected_date is not None:
                    column = (
                        PhotStat.last_detected_no_forced_phot_mjd
                        if exclude_forced_photometry
                        else PhotStat.last_detected_mjd
                    )
                    photstat_subquery_columns.append(column)
                    photstat_subquery_conditions.append(
                        column <= Time(last_detected_date).mjd
                    )
                if number_of_detections is not None:
                    try:
                        number_of_detections = int(number_of_detections)
                    except ValueError:
                        return self.error(
                            "Invalid numberDetections value -- must be an integer"
                        )
                    column = (
                        PhotStat.num_det_no_forced_phot_global
                        if exclude_forced_photometry
                        else PhotStat.num_det_global
                    )
                    photstat_subquery_columns.append(column)
                    photstat_subquery_conditions.append(column >= number_of_detections)

                if photstat_subquery_conditions:
                    photstat_subquery = (
                        PhotStat.select(
                            session.user_or_token, columns=photstat_subquery_columns
                        )
                        .where(sa.and_(*photstat_subquery_conditions))
                        .subquery()
                    )
                    q = q.join(
                        photstat_subquery,
                        Obj.id == photstat_subquery.c.obj_id,
                    )
            if localization_dateobs is not None:
                if localization_name is None:
                    localization = await session.scalar(
                        Localization.select(self.associated_user_object)
                        .where(Localization.dateobs == localization_dateobs)
                        .order_by(Localization.created_at.desc())
                    )
                else:
                    localization = await session.scalar(
                        Localization.select(self.associated_user_object)
                        .where(Localization.dateobs == localization_dateobs)
                        .where(Localization.localization_name == localization_name)
                        .order_by(Localization.modified.desc())
                    )
                if localization is None:
                    if localization_name is not None:
                        return self.error(
                            f"Localization {localization_dateobs} with name {localization_name} not found",
                        )
                    else:
                        return self.error(
                            f"Localization {localization_dateobs} not found",
                        )

                try:
                    partition_key = arrow.get(localization.dateobs).datetime
                except Exception as e:
                    return self.error(f"Invalid localization dateobs value: {e}")
                localizationtile_partition_name = (
                    f"{partition_key.year}_{partition_key.month:02d}"
                )
                localizationtilescls = LocalizationTile.partitions.get(
                    localizationtile_partition_name, None
                )
                if localizationtilescls is None:
                    localizationtilescls = LocalizationTile.partitions.get(
                        "def", LocalizationTile
                    )
                else:
                    existing_tile = await session.scalar(
                        localizationtilescls.select(session.user_or_token).where(
                            localizationtilescls.localization_id == localization.id
                        )
                    )
                    if not existing_tile:
                        localizationtilescls = LocalizationTile.partitions.get(
                            "def", LocalizationTile
                        )

                cum_prob = (
                    sa.func.sum(
                        localizationtilescls.probdensity
                        * localizationtilescls.healpix.area
                    )
                    .over(order_by=localizationtilescls.probdensity.desc())
                    .label("cum_prob")
                )

                localizationtile_subquery = (
                    sa.select(localizationtilescls.probdensity, cum_prob).where(
                        localizationtilescls.localization_id == localization.id
                    )
                ).subquery()

                min_probdensity = (
                    sa.select(
                        sa.func.min(localizationtile_subquery.columns.probdensity)
                    ).where(
                        localizationtile_subquery.columns.cum_prob
                        <= localization_cumprob
                    )
                ).scalar_subquery()

                tile_ids_result = await session.scalars(
                    sa.select(localizationtilescls.id).where(
                        localizationtilescls.localization_id == localization.id,
                        localizationtilescls.probdensity >= min_probdensity,
                    )
                )
                tile_ids = tile_ids_result.all()

                tiles_subquery = (
                    sa.select(Obj.id)
                    .where(
                        localizationtilescls.id.in_(tile_ids),
                        localizationtilescls.healpix.contains(Obj.healpix),
                    )
                    .subquery()
                )
                q = q.join(
                    tiles_subquery,
                    Obj.id == tiles_subquery.c.id,
                )

            try:
                query_results = await grab_query_results(
                    session,
                    q,
                    page_number,
                    n_per_page,
                    "candidates",
                    order_by=order_by,
                    query_id=query_id,
                    use_cache=True,
                    include_detection_stats=True,
                    stack_linked=query.stackLinkedObjs,
                )
            except ValueError as e:
                if "Page number out of range" in str(e):
                    return self.error("Page number out of range.")
                raise

            matching_source_ids_result = await session.scalars(
                Source.select(session.user_or_token, columns=[Source.obj_id]).where(
                    Source.obj_id.in_(
                        [obj.id for (obj,) in query_results["candidates"]]
                    )
                )
            )
            matching_source_ids = matching_source_ids_result.unique().all()

            # passing_group_ids needs each candidate's filters and the groups
            # those filters belong to. Asked per object that was two queries a
            # row; both are done once for the whole page here.
            page_obj_ids = [obj.id for (obj,) in query_results["candidates"]]
            filter_ids_by_obj = defaultdict(list)
            if page_obj_ids:
                candidate_filters_result = await session.execute(
                    Candidate.select(
                        session.user_or_token,
                        columns=[Candidate.obj_id, Candidate.filter_id],
                    ).where(Candidate.obj_id.in_(page_obj_ids))
                )
                for candidate_obj_id, filter_id in candidate_filters_result.all():
                    # An object may be a candidate on one filter several times.
                    if filter_id not in filter_ids_by_obj[candidate_obj_id]:
                        filter_ids_by_obj[candidate_obj_id].append(filter_id)
            page_filter_ids = {
                filter_id
                for filter_ids in filter_ids_by_obj.values()
                for filter_id in filter_ids
            }
            group_id_by_filter_id = {}
            page_filters = []
            brokers_by_id = {}
            if page_filter_ids:
                page_filters_result = await session.scalars(
                    Filter.select(session.user_or_token).where(
                        Filter.id.in_(page_filter_ids)
                    )
                )
                page_filters = page_filters_result.all()
                group_id_by_filter_id = {f.id: f.group_id for f in page_filters}
                broker_ids = {f.broker_id for f in page_filters if f.broker_id}
                if broker_ids:
                    brokers_result = await session.scalars(
                        sa.select(Broker).where(Broker.id.in_(broker_ids))
                    )
                    brokers_by_id = {b.id: b for b in brokers_result.all()}
            filters_by_id = {f.id: f for f in page_filters}

            classifications_by_obj = defaultdict(list)
            if page_obj_ids:
                classifications_result = await session.scalars(
                    Classification.select(self.current_user).where(
                        Classification.obj_id.in_(page_obj_ids)
                    )
                )
                for classification in classifications_result.unique().all():
                    classifications_by_obj[classification.obj_id].append(classification)

            annotations_by_obj = defaultdict(list)
            if page_obj_ids:
                annotations_result = await session.scalars(
                    Annotation.select(
                        session.user_or_token,
                        options=[selectinload(Annotation.groups)],
                    ).where(Annotation.obj_id.in_(page_obj_ids))
                )
                for annotation in annotations_result.unique().all():
                    annotations_by_obj[annotation.obj_id].append(annotation)

            saved_groups_by_obj = defaultdict(list)
            if matching_source_ids:
                source_subquery = (
                    Source.select(session.user_or_token)
                    .where(Source.obj_id.in_(matching_source_ids))
                    .where(Source.active.is_(True))
                    .subquery()
                )
                saved_groups_result = await session.execute(
                    Group.select(session.user_or_token)
                    .add_columns(source_subquery.c.obj_id)
                    .join(source_subquery, Group.id == source_subquery.c.group_id)
                )
                for group, source_obj_id in saved_groups_result.unique().all():
                    saved_groups_by_obj[source_obj_id].append(group)

            super_objs_by_obj = defaultdict(list)
            if query.includeAssociatedObjs and page_obj_ids:
                super_objs_result = await session.scalars(
                    sa.select(SuperObj)
                    .options(selectinload(SuperObj.objs))
                    .where(SuperObj.objs.any(Obj.id.in_(page_obj_ids)))
                )
                page_obj_id_set = set(page_obj_ids)
                for super_obj in super_objs_result.unique().all():
                    for member in super_obj.objs:
                        if member.id in page_obj_id_set:
                            super_objs_by_obj[member.id].append(super_obj)

            photometry_by_obj = (
                await fetch_obj_data_by_obj(
                    Photometry,
                    [selectinload(Photometry.instrument)],
                    page_obj_ids,
                    session,
                )
                if query.includePhotometry
                else defaultdict(list)
            )
            spectra_by_obj = (
                await fetch_obj_data_by_obj(
                    Spectrum,
                    [selectinload(Spectrum.instrument)],
                    page_obj_ids,
                    session,
                )
                if query.includeSpectra
                else defaultdict(list)
            )
            comments_by_obj = (
                await fetch_obj_data_by_obj(
                    Comment,
                    [selectinload(Comment.author), selectinload(Comment.groups)],
                    page_obj_ids,
                    session,
                    Comment.channel.is_(None),
                )
                if query.includeComments
                else defaultdict(list)
            )
            followup_requests_by_obj = (
                await fetch_obj_data_by_obj(
                    FollowupRequest,
                    [
                        selectinload(FollowupRequest.allocation).selectinload(
                            Allocation.instrument
                        ),
                        selectinload(FollowupRequest.allocation).selectinload(
                            Allocation.group,
                        ),
                        selectinload(FollowupRequest.requester),
                    ],
                    page_obj_ids,
                    session,
                )
                if query.includeFollowupRequests
                else defaultdict(list)
            )

            linked_by_obj = await linked_thumbnails(page_obj_ids, session)
            stack_of = query_results.pop("stacks", {})

            candidate_list = []
            if autosave:
                from ..source import post_source_async

            for (obj,) in query_results["candidates"]:
                # AsyncSession.no_autoflush is a property; use the proxy.
                with session.sync_session.no_autoflush:
                    obj.is_source = obj.id in matching_source_ids
                    if obj.is_source:
                        obj.saved_groups = saved_groups_by_obj[obj.id]
                    # Direct assignment would lazy-load the existing
                    # `Obj.classifications` collection before replace,
                    # which trips MissingGreenlet under async. Use
                    # set_committed_value to set it without trigger.
                    set_committed_value(
                        obj, "classifications", classifications_by_obj[obj.id]
                    )
                    obj.passing_group_ids = [
                        group_id_by_filter_id[filter_id]
                        for filter_id in filter_ids_by_obj.get(obj.id, [])
                        if filter_id in group_id_by_filter_id
                    ]
                    obj_filters = [
                        filters_by_id[filter_id]
                        for filter_id in filter_ids_by_obj.get(obj.id, [])
                        if filter_id in filters_by_id
                    ]
                    obj.broker_id = None
                    for f in obj_filters:
                        broker = brokers_by_id.get(f.broker_id)
                        if broker and (
                            obj.broker_id is None
                            or hasattr(broker.broker_class, "get_track")
                        ):
                            obj.broker_id = broker.id
                    obj.found_by = collect_found_by(obj_filters, brokers_by_id, obj.id)
                    if autosave:
                        source = {
                            "id": obj.id,
                            "group_ids": autosave_group_ids,
                        }
                        await post_source_async(
                            source,
                            self.associated_user_object.id,
                            session,
                        )

                    candidate_info = obj.to_dict()
                    candidate_info["thumbnails"] = latest_thumbnails(
                        [*obj.thumbnails, *linked_by_obj[obj.id]]
                    )
                    candidate_info["super_objs"] = [
                        {
                            "id": super_obj.id,
                            "name": super_obj.name,
                            "is_roid": super_obj.is_roid,
                        }
                        for super_obj in obj.super_objs
                    ]
                    candidate_list.append(recursive_to_dict(candidate_info))
                    # frontend ws-refresh keys on internal_key (dropped by Obj.to_dict)
                    candidate_list[-1]["internal_key"] = obj.internal_key
                    if stack_of:
                        candidate_list[-1]["stack_id"] = stack_of[obj.id]
                    candidate_list[-1] = await include_requested_obj_data(
                        obj.id,
                        candidate_list[-1],
                        query,
                        session,
                        include_phot_annotations=False,
                        annotations=annotations_by_obj[obj.id],
                        super_objs=super_objs_by_obj[obj.id],
                        photometry=photometry_by_obj[obj.id],
                        spectra=spectra_by_obj[obj.id],
                        comments=comments_by_obj[obj.id],
                        followup_requests=followup_requests_by_obj[obj.id],
                    )

                    selected_groups_annotations = []
                    other_annotations = []
                    for annotation in candidate_list[-1]["annotations"]:
                        if set(group_ids).intersection(
                            {group.id for group in annotation.groups}
                        ):
                            selected_groups_annotations.append(annotation)
                        else:
                            other_annotations.append(annotation)
                    candidate_list[-1]["annotations"] = (
                        selected_groups_annotations + other_annotations
                    )
                    add_computed_fields(candidate_list[-1], obj)

            await attach_tags(candidate_list, session)
            await attach_comment_counts(candidate_list, session)
            await attach_gcn_matches(candidate_list, session)

            query_results["candidates"] = candidate_list
            query_results = recursive_to_dict(query_results)

            query_size = sizeof(query_results)
            if query_size >= SIZE_WARNING_THRESHOLD:
                end = time.time()
                duration = end - start
                log(
                    f"User {self.associated_user_object.id} candidate query returned {query_size} bytes in {duration} seconds"
                )

            return self.success(data=query_results)

    @permissions(["Upload data"])
    async def post(self, *, body: CandidatePostBody = None):
        """
        ---
        summary: Create new candidate(s)
        description: Create new candidate(s) (one per filter).
        tags:
          - candidates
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
                            ids:
                              type: array
                              items:
                                type: integer
                              description: List of new candidate IDs
        """
        body = self.parse_body(CandidatePostBody)
        data = body.model_dump(exclude_unset=True)

        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == data["id"])
            )
            obj_already_exists = obj is not None
            schema = Obj.__schema__()

            if data.get("ra") is None and not obj_already_exists:
                return self.error("RA must not be null for a new Obj")

            if data.get("dec") is None and not obj_already_exists:
                return self.error("Dec must not be null for a new Obj")

            passing_alert_id = data.pop("passing_alert_id", None)
            passed_at = data.pop("passed_at")
            try:
                passed_at = arrow.get(passed_at).datetime
            except Exception as e:
                return self.error(f"Invalid passedAt value: {e}")
            filter_ids = data.pop("filter_ids")

            if not obj_already_exists:
                try:
                    obj = schema.load(data)
                except ValidationError as e:
                    return self.error(
                        f"Invalid/missing parameters: {e.normalized_messages()}"
                    )
                # Set derived columns while obj is transient so they go into the
                # INSERT; reading them after the flush can sync-lazy-load an
                # expired attribute and raise MissingGreenlet.
                update_redshift_history_if_relevant(
                    data, obj, self.associated_user_object
                )
                update_withhold_from_tns_if_relevant(
                    data, obj, self.associated_user_object
                )
                update_healpix_if_relevant(data, obj)
                try:
                    # Concurrent posts of the same new obj race here: the loser
                    # rolls back to the savepoint and reuses the committed row.
                    async with session.begin_nested():
                        session.add(obj)
                        await session.flush()
                except IntegrityError:
                    obj = await session.scalar(
                        Obj.select(session.user_or_token).where(Obj.id == data["id"])
                    )
                    if obj is None:
                        return self.error(
                            f"Failed to create object {data['id']}: it already exists but is not accessible"
                        )
                    obj_already_exists = True

            filters_result = await session.scalars(
                Filter.select(session.user_or_token).where(Filter.id.in_(filter_ids))
            )
            filters = filters_result.unique().all()
            if not filters:
                return self.error("At least one valid filter ID must be provided.")

            # Existing obj (found up front, or created concurrently): it is fully
            # loaded, so applying the updates here can't lazy-load.
            if obj_already_exists:
                update_redshift_history_if_relevant(
                    data, obj, self.associated_user_object
                )
                update_withhold_from_tns_if_relevant(
                    data, obj, self.associated_user_object
                )
                update_healpix_if_relevant(data, obj)

            # Capture obj.id BEFORE the commit attempt so that we can still
            # build an error message after a rollback (which detaches obj).
            obj_id_str = obj.id

            # Re-posting an existing candidate (same obj/filter/passed_at) is
            # idempotent: reuse the committed row instead of 400-ing on the unique
            # index. Per-filter savepoints so one duplicate doesn't roll back the
            # genuinely-new candidates in the same request.
            candidates = []
            for filter in filters:
                candidate = Candidate(
                    obj_id=obj_id_str,
                    filter_id=filter.id,
                    passing_alert_id=passing_alert_id,
                    passed_at=passed_at,
                    uploader_id=self.associated_user_object.id,
                )
                try:
                    async with session.begin_nested():
                        session.add(candidate)
                        await session.flush()
                    candidates.append(candidate)
                except IntegrityError as e:
                    # Only the (obj/filter/passed_at) unique index is idempotent;
                    # surface any other integrity failure instead of silently
                    # dropping the candidate and returning a false success.
                    if "candidates_main_index" not in str(e.orig):
                        await session.rollback()
                        return self.error(
                            f"Failed to post candidate for object {obj_id_str}: {e.args[0]}"
                        )
                    existing = await session.scalar(
                        Candidate.select(session.user_or_token).where(
                            Candidate.obj_id == obj_id_str,
                            Candidate.filter_id == filter.id,
                            Candidate.passed_at == passed_at,
                        )
                    )
                    if existing is None:
                        return self.error(
                            f"Candidate for object {obj_id_str} already exists but is not accessible"
                        )
                    candidates.append(existing)
            await session.commit()
            ids = [c.id for c in candidates]

            return self.success(data={"ids": ids})

    @permissions(["Upload data"])
    async def delete(self, obj_id: str, filter_id: int):
        """
        ---
        summary: Delete candidate(s)
        description: Delete candidate(s)
        tags:
          - candidates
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
                          $ref: '#/components/schemas/Success'
        """

        async with self.AsyncSession() as session:
            result = await session.scalars(
                Candidate.select(session.user_or_token, mode="delete")
                .where(Candidate.obj_id == obj_id)
                .where(Candidate.filter_id == filter_id)
            )
            cands_to_delete = result.all()
            if not cands_to_delete:
                return self.error(
                    "Invalid (obj_id, filter_id) pairing - no matching candidates"
                )
            for cand in cands_to_delete:
                await session.delete(cand)
            await session.commit()
            return self.success()


def get_obj_id_values(obj_ids):
    """Return a Postgres VALUES representation of ordered list of Obj IDs
    to be returned by the Candidates/Sources query.

    Parameters
    ----------
    obj_ids: `list`
        List of Obj IDs

    Returns
    -------
    values_table: `sqlalchemy.sql.expression.FromClause`
        The VALUES representation of the Obj IDs list.
    """
    values_table = (
        Values(
            column("id", String),
            column("ordering", Integer),
        )
        .data([(obj_id, idx) for idx, obj_id in enumerate(obj_ids)])
        .alias("values_table")
    )
    return values_table


async def grab_query_results(
    session,
    q,
    page,
    n_items_per_page,
    items_name,
    order_by=None,
    include_thumbnails=True,
    include_detection_stats=False,
    query_id=None,
    use_cache=False,
    stack_linked=False,
):
    """
    Returns a SQLAlchemy Query object (which is iterable) for the sorted Obj IDs desired.
    If there are no matching Objs, an empty list [] is returned instead.
    include_detection_stats is added to the pagination query directly here.
    """
    row = func.row_number().over(order_by=order_by).label("row_num")
    full_query = q.add_columns(row)

    info = {}
    full_query = full_query.subquery()
    ids_with_row_nums = (
        sa.select(full_query.c.id, full_query.c.row_num)
        .distinct(full_query.c.id)
        .order_by(full_query.c.id, full_query.c.row_num)
        .subquery()
    )
    ordered_ids = sa.select(
        ids_with_row_nums.c.id,
    ).order_by(ids_with_row_nums.c.row_num)

    if page:
        if use_cache:
            cache_filename = cache[query_id]
            if cache_filename is not None:
                all_ids = np.load(cache_filename)
            else:
                query_id = str(uuid.uuid4())
                all_result = await session.scalars(ordered_ids)
                all_ids = all_result.unique().all()
                if stack_linked:
                    all_ids = await stack_linked_objs(session, all_ids)
                cache[query_id] = array_to_bytes(all_ids)
            if np.ndim(all_ids) == 2:
                stack_ids = list(dict.fromkeys(all_ids[:, 1]))
                page_stacks = set(
                    stack_ids[
                        ((page - 1) * n_items_per_page) : (page * n_items_per_page)
                    ]
                )
                info["stacks"] = {
                    obj_id: stack_id
                    for obj_id, stack_id in all_ids
                    if stack_id in page_stacks
                }
                total_matches = len(stack_ids)
                obj_ids_in_page = list(info["stacks"])
            else:
                total_matches = len(all_ids)
                obj_ids_in_page = all_ids[
                    ((page - 1) * n_items_per_page) : (page * n_items_per_page)
                ]
            info["queryID"] = query_id
        else:
            count_stmt = sa.select(func.count()).select_from(ordered_ids.subquery())
            total_matches = await session.scalar(count_stmt)
            page_result = await session.scalars(
                ordered_ids.limit(n_items_per_page).offset(
                    (page - 1) * n_items_per_page
                )
            )
            obj_ids_in_page = page_result.unique().all()
        info["pageNumber"] = page
        info["numPerPage"] = n_items_per_page
    else:
        count_stmt = sa.select(func.count()).select_from(ordered_ids.subquery())
        total_matches = await session.scalar(count_stmt)
        page_result = await session.execute(ordered_ids)
        obj_ids_in_page = page_result.unique().all()

    info["totalMatches"] = total_matches

    if page:
        if (
            (
                (
                    info["totalMatches"] < (page - 1) * n_items_per_page
                    and info["totalMatches"] % n_items_per_page != 0
                )
                or (
                    info["totalMatches"] < page * n_items_per_page
                    and info["totalMatches"] % n_items_per_page == 0
                )
                and info["totalMatches"] != 0
            )
            or page <= 0
            or (info["totalMatches"] == 0 and page != 1)
        ):
            raise ValueError("Page number out of range.")

    options = []
    if include_thumbnails:
        options.append(selectinload(Obj.thumbnails))
    if include_detection_stats:
        options.append(selectinload(Obj.photstats))
    # super_objs is serialized for every candidate; batch it so the
    # per-object lazy load does not become an N+1.
    options.append(selectinload(Obj.super_objs))

    items = []
    if len(obj_ids_in_page) > 0:
        obj_ids_values = get_obj_id_values(obj_ids_in_page)

        items_result = await session.execute(
            sa.select(Obj)
            .options(*options)
            .join(obj_ids_values, obj_ids_values.c.id == Obj.id)
            .order_by(obj_ids_values.c.ordering)
        )
        items = items_result.unique().all()

    info[items_name] = items
    return info


class BulkDeleteCandidatesHandler(BaseHandler):
    @permissions(["System admin"])
    async def post(self, *, body: BulkDeleteCandidatesPostBody = None):
        """
        ---
        summary: Bulk-delete old, unsaved candidates
        description: |
          Delete objects that appear as candidates, are not currently saved as
          an active source in any group, and whose most recent candidate
          `passed_at` is older than `maxAgeDays`. Deleting the object cascades
          to its candidates, photometry, annotations, thumbnails, etc. System
          admin only. Intended to be driven periodically via the Recurring API.
        tags:
          - candidates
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
                            deleted:
                              type: integer
                              description: Number of objects deleted in this call.
                            remaining:
                              type: integer
                              description: Number of matching objects still to delete.
                            dryRun:
                              type: boolean
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(BulkDeleteCandidatesPostBody)
        max_age_days = body.maxAgeDays or cfg["misc.days_to_keep_unsaved_candidates"]
        if max_age_days < 1:
            return self.error("maxAgeDays must be a positive integer.")
        if not 1 <= body.batchSize <= 10000:
            return self.error("batchSize must be between 1 and 10000.")

        criteria = stale_unsaved_candidates(
            arrow.utcnow().shift(days=-max_age_days).naive
        )
        count_stmt = sa.select(func.count()).select_from(Obj).where(criteria)

        async with self.AsyncSession() as session:
            if body.dryRun:
                remaining = await session.scalar(count_stmt)
                return self.success(
                    data={"deleted": 0, "remaining": remaining, "dryRun": True}
                )

            objs = (
                await session.scalars(
                    sa.select(Obj)
                    .where(criteria)
                    .order_by(Obj.created_at)
                    .limit(body.batchSize)
                )
            ).all()
            # Per-row delete so the Obj before_delete event removes thumbnails from disk.
            for obj in objs:
                await session.delete(obj)
            await session.commit()

            remaining = await session.scalar(count_stmt)
            log(
                f"Bulk-deleted {len(objs)} unsaved candidate object(s) older than "
                f"{max_age_days} days; {remaining} remaining."
            )
            return self.success(
                data={"deleted": len(objs), "remaining": remaining, "dryRun": False}
            )
