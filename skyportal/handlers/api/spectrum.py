import io
from collections import defaultdict
from pathlib import Path
from typing import Annotated

import arrow
import numpy as np
import pandas as pd
import sncosmo
import sqlalchemy as sa
from arrow import ParserError
from astropy.time import Time
from marshmallow.exceptions import ValidationError
from pydantic import Field
from skyportal_py_models.spectra import (
    BulkSpectraPostBody,
    ObjSpectraGetQuery,
    SpectrumASCIIParseBody,
    SpectrumASCIIPostBody,
    SpectrumASCIIPostResponse,
    SpectrumGetQuery,
    SpectrumPostBody,
    SpectrumPostResponse,
    SpectrumRangeGetQuery,
    SyntheticPhotometryPostBody,
)
from sqlalchemy import or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import defer, noload, selectinload

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.custom_exceptions import AccessError
from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.app.model_util import recursive_to_dict
from baselayer.log import make_log

from ...enum_types import ALLOWED_SPECTRUM_TYPES, default_spectrum_type
from ...models import (
    AnnotationOnSpectrum,
    ClassicalAssignment,
    Classification,
    CommentOnSpectrum,
    FollowupRequest,
    Group,
    GroupSpectrum,
    GroupUser,
    Instrument,
    Obj,
    PhotStat,
    Source,
    Spectrum,
    SpectrumObserver,
    SpectrumPI,
    SpectrumReducer,
    User,
)
from ...models.schema import (
    SpectrumAsciiFileParseJSON,
    SpectrumAsciiFilePostJSON,
    SpectrumPost,
)
from ...models.sync_copy import parse_sync_marker
from ...utils.assignment_status import mark_assignments_observed
from ...utils.data_access import (
    accessible_group_ids_async,
    default_extra_share_group_ids,
)
from ...utils.spectrum_pointing import pointing_offset
from ...utils.sync_enqueue import enqueue_sync
from ...utils.sync_marker import (
    SyncMarkerRefused,
    assert_marker_scoped_to_link,
    expect_marker_kind,
    is_copy_of,
    refuse_own_marker,
    reject_edit_on_copy,
    require_bot_for_marker,
    resolve_sync_bot_link,
)
from ..base import BaseHandler
from .photometry import add_external_photometry

_, cfg = load_env()
log = make_log("api/spectrum")


async def parse_id_list(id_list, model_class, session):
    """
    Return a list of integer IDs from the comma separated
    string of IDs given by the query argument, and the
    model/table to be queried.

    Parameters
    ----------
    id_list: string
        Comma separated list of integer values.
    model_class: class
        A skyportal data model class, e.g., Group, Instrument.
    session: sqlalchemy.Session
        Database session for this transaction
    """
    if id_list is None:
        return

    try:
        result = await session.scalars(model_class.select(session.user_or_token))
        accessible_rows = result.unique().all()
        validated_ids = []
        for id in id_list.split(","):
            id = int(id)
            if id not in [row.id for row in accessible_rows]:
                raise AccessError(
                    f'Invalid {model_class.__name__} IDs field ("{id_list}"); '
                    f"Not all {model_class.__name__} IDs are valid/accessible"
                )
            validated_ids.append(id)
    except ValueError:
        raise ValueError(
            f'Invalid {model_class.__name__} IDs field ("{id_list}"); '
            f"Could not parse all elements to integers"
        )

    return validated_ids


def parse_string_list(str_list):
    """
    Parse a string that is either a single value,
    or a comma separated list of values.
    Returns a list of strings in either case.
    If input is an empty string returns an
    empty list.
    """
    if isinstance(str_list, str):
        if len(str_list) == 0:
            return []
        else:
            return [c.strip() for c in str_list.split(",")]
    else:
        raise TypeError("Must input a string!")


async def find_identical_spectrum(session, spec):
    candidates = await session.scalars(
        sa.select(Spectrum).where(
            Spectrum.obj_id == spec.obj_id,
            Spectrum.instrument_id == spec.instrument_id,
            Spectrum.observed_at == spec.observed_at,
            Spectrum.owner_id == spec.owner_id,
        )
    )
    return next(
        (
            candidate
            for candidate in candidates
            if np.array_equal(candidate.wavelengths, spec.wavelengths)
            and np.array_equal(candidate.fluxes, spec.fluxes)
        ),
        None,
    )


async def first_invalid_user_id(session, user_or_token, user_ids):
    if not user_ids:
        return None
    found = set(
        (
            await session.scalars(
                User.select(user_or_token, columns=[User.id]).where(
                    User.id.in_(user_ids)
                )
            )
        ).all()
    )
    return next((user_id for user_id in user_ids if user_id not in found), None)


async def _push_spectra_refresh(session, obj_id):
    # Re-fetch obj.internal_key for the refresh push (avoid lazy load).
    obj = await session.scalar(sa.select(Obj).where(Obj.id == obj_id))
    if obj is None:
        return
    flow = Flow()
    flow.push(
        "*",
        "skyportal/REFRESH_SOURCE",
        payload={"obj_key": obj.internal_key},
    )
    flow.push(
        "*",
        "skyportal/REFRESH_SOURCE_SPECTRA",
        payload={"obj_internal_key": obj.internal_key},
    )


async def post_spectrum(data, user_id, session, sync=True):
    """Post spectrum to database.
    data: dict
        Spectrum dictionary
    user_id : int
        SkyPortal ID of User posting the GcnEvent
    session: sqlalchemy.Session
        Database session for this transaction
    sync: bool
        False for public spectra, which a linked instance fetches itself
    """
    user = await session.scalar(sa.select(User).where(User.id == user_id))

    instrument = await session.scalar(
        Instrument.select(user).where(Instrument.id == data["instrument_id"])
    )
    if instrument is None:
        raise ValueError(f"Cannot find instrument with ID: {data['instrument_id']}")

    if "units" in data:
        if not data["units"] in ["Jy", "AB", "erg/s/cm/cm/AA"]:
            raise ValueError("units must be Jy, AB, or erg/s/cm/cm/AA")

    pis = []
    external_pi = data.pop("external_pi", None)
    pi_ids = data.pop("pi", [])
    if external_pi is not None and len(pi_ids) == 0:
        raise ValueError(
            "When specifying an external PI, at least one valid user must be provided as a PI point of contact via the 'pi' parameter."
        )
    invalid_id = await first_invalid_user_id(session, user, pi_ids)
    if invalid_id is not None:
        raise ValueError(f"Invalid pi ID: {invalid_id}.")
    for pi_id in pi_ids:
        pis.append(SpectrumPI(external_pi=external_pi, user_id=pi_id))

    reducers = []
    external_reducer = data.pop("external_reducer", None)
    reducer_ids = data.pop("reduced_by", [])
    if external_reducer is not None and len(reducer_ids) == 0:
        raise ValueError(
            "When specifying an external reducer, at least one valid user must be provided as a reducer point of contact via the 'reduced_by' parameter."
        )
    invalid_id = await first_invalid_user_id(session, user, reducer_ids)
    if invalid_id is not None:
        raise ValueError(f"Invalid reducer ID: {invalid_id}.")
    for reducer_id in reducer_ids:
        reducers.append(
            SpectrumReducer(external_reducer=external_reducer, user_id=reducer_id)
        )

    observers = []
    external_observer = data.pop("external_observer", None)
    observer_ids = data.pop("observed_by", [])
    if external_observer is not None and len(observer_ids) == 0:
        raise ValueError(
            "When specifying an external observer, at least one valid user must be provided as an observer point of contact via the 'observed_by' parameter."
        )
    invalid_id = await first_invalid_user_id(session, user, observer_ids)
    if invalid_id is not None:
        raise ValueError(f"Invalid observer ID: {invalid_id}.")
    for observer_id in observer_ids:
        observers.append(
            SpectrumObserver(external_observer=external_observer, user_id=observer_id)
        )

    group_ids = data.pop("group_ids", None)
    groups_result = await session.scalars(
        Group.select(user).where(Group.id.in_(group_ids))
    )
    groups = list(groups_result.unique().all())
    if {g.id for g in groups} != set(group_ids):
        raise ValueError(f"Cannot find one or more groups with IDs: {group_ids}.")

    spec = Spectrum(**data)
    spec.instrument_id = instrument.id

    spec.groups = groups
    spec.owner_id = user_id
    if spec.type is None:
        spec.type = default_spectrum_type
    if spec.sync_marker is not None:
        sender_url, _, kind, local_id = parse_sync_marker(spec.sync_marker)
        existing = await session.scalar(
            sa.select(Spectrum).where(is_copy_of(Spectrum, sender_url, kind, local_id))
        )
        if existing is not None:
            if existing.obj_id != spec.obj_id:
                raise ValueError(
                    f"sync_marker matches a spectrum of {existing.obj_id}, "
                    f"not {spec.obj_id}."
                )
            existing_id = existing.id
            # Core statements: the copy may belong to the bot of another link.
            values = {
                field: getattr(spec, field)
                for field in (
                    "instrument_id",
                    "observed_at",
                    "wavelengths",
                    "fluxes",
                    "errors",
                    "units",
                    "origin",
                    "type",
                    "label",
                    "altdata",
                    "sync_marker",
                )
            }
            if spec.altdata is None:
                values["altdata"] = sa.null()
            await session.execute(
                sa.update(Spectrum).where(Spectrum.id == existing_id).values(values)
            )
            for role, external, people in (
                (SpectrumPI, "external_pi", pis),
                (SpectrumReducer, "external_reducer", reducers),
                (SpectrumObserver, "external_observer", observers),
            ):
                await session.execute(
                    sa.delete(role).where(role.spectr_id == existing_id)
                )
                for person in people:
                    await session.execute(
                        sa.insert(role.__table__).values(
                            {
                                "spectr_id": existing_id,
                                "user_id": person.user_id,
                                external: getattr(person, external),
                            }
                        )
                    )
            await session.execute(
                pg_insert(GroupSpectrum.__table__)
                .values(
                    [
                        {"spectr_id": existing_id, "group_id": group_id}
                        for group_id in group_ids
                    ]
                )
                .on_conflict_do_nothing()
            )
            await session.commit()
            await _push_spectra_refresh(session, spec.obj_id)
            return existing_id
    else:
        existing = await find_identical_spectrum(session, spec)
        if existing is not None:
            return existing.id
    session.add(spec)
    await session.flush()  # populate spec.id

    for pi in pis:
        pi.spectr_id = spec.id
        session.add(pi)
    for reducer in reducers:
        reducer.spectr_id = spec.id
        session.add(reducer)
    for observer in observers:
        observer.spectr_id = spec.id
        session.add(observer)

    # Closing out the observing-run assignment by hand is easy to forget, so a
    # spectrum that satisfies one marks it done in the same transaction.
    await mark_assignments_observed(
        session,
        user,
        spec,
        window_days=cfg.get("assignments.auto_observed_window_days", 1),
    )
    if sync:
        await enqueue_sync(session, "spectrum", spec, group_ids)

    await session.commit()

    await _push_spectra_refresh(session, spec.obj_id)

    return spec.id


class SpectrumHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(self, *, body: SpectrumPostBody = None) -> SpectrumPostResponse:
        """
        ---
        summary: Upload spectrum
        description: Upload spectrum
        tags:
          - spectra
        """
        body = self.parse_body(SpectrumPostBody)
        marker = body.sync_marker

        try:
            data = SpectrumPost.load(
                body.model_dump(exclude_unset=True, exclude={"sync_marker"})
            )
        except ValidationError as e:
            return self.error(
                f"Invalid / missing parameters; {e.normalized_messages()}"
            )

        async with self.AsyncSession() as session:
            try:
                if marker is not None:
                    bot_link = await resolve_sync_bot_link(session, self.current_user)
                    require_bot_for_marker(marker, bot_link)
                    refuse_own_marker(marker)
                    expect_marker_kind(marker, "spectrum")
                    assert_marker_scoped_to_link(marker, bot_link)
                    if data["group_ids"] != [bot_link.group_id]:
                        return self.error(
                            f"sync_marker requires group_ids=[{bot_link.group_id}] "
                            "(the bot's link group)."
                        )
                    # The people credited have no account here: the bot is the contact.
                    for contact, external in (
                        ("pi", "external_pi"),
                        ("reduced_by", "external_reducer"),
                        ("observed_by", "external_observer"),
                    ):
                        if data.get(external) is not None:
                            data[contact] = [self.associated_user_object.id]
                    data["sync_marker"] = marker
                    spectrum_id = await post_spectrum(
                        data, self.associated_user_object.id, session
                    )
                    return self.success(data={"id": spectrum_id})

                # always append the single user group (queried async-safely
                # instead of via the sync-DBSession `single_user_group` property).
                single_user_group = (
                    await session.scalars(
                        sa.select(Group)
                        .join(GroupUser)
                        .where(
                            Group.single_user_group.is_(True),
                            GroupUser.user_id == self.associated_user_object.id,
                        )
                    )
                ).first()

                group_ids = data.pop("group_ids", None)
                if group_ids == [] or group_ids is None:
                    group_ids = await default_extra_share_group_ids(session)
                elif group_ids == "all":
                    group_ids = await accessible_group_ids_async(
                        self.current_user, session
                    )

                if single_user_group.id not in group_ids:
                    group_ids.append(single_user_group.id)

                data["group_ids"] = group_ids

                spectrum_id = await post_spectrum(
                    data,
                    self.associated_user_object.id,
                    session,
                )
                return self.success(data={"id": spectrum_id})
            except Exception as e:
                return self.error(f"Failed to post spectrum: {str(e)}")

    @auth_or_token
    async def get(
        self, spectrum_id: int | None = None, *, query: SpectrumGetQuery = None
    ):
        """
        ---
        single:
          summary: Get a spectrum
          description: Retrieve a spectrum
          tags:
            - spectra
          responses:
            200:
              content:
                application/json:
                  schema: SingleSpectrum
            403:
              content:
                application/json:
                  schema: Error
        multiple:
          summary: Retrieve multiple spectra
          description: Retrieve multiple spectra with given criteria
          tags:
            - spectra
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
                            type: array
                            items:
                              $ref: '#/components/schemas/Spectrum'
            400:
              content:
                application/json:
                  schema: Error
        """
        query = self.parse_query(SpectrumGetQuery)
        # original_file_string (the raw uploaded file) is opt-in to keep the
        # default payload small.
        include_original_file = query.includeOriginalFile

        if spectrum_id is not None:
            async with self.AsyncSession() as session:
                spectrum = await session.scalar(
                    Spectrum.select(session.user_or_token)
                    .options(
                        selectinload(Spectrum.instrument).selectinload(
                            Instrument.telescope
                        ),
                        selectinload(Spectrum.groups),
                        selectinload(Spectrum.reducers),
                        selectinload(Spectrum.observers),
                        selectinload(Spectrum.pis),
                        selectinload(Spectrum.owner),
                        *(
                            []
                            if include_original_file
                            else [defer(Spectrum.original_file_string)]
                        ),
                    )
                    .where(Spectrum.id == spectrum_id)
                )
                if spectrum is None:
                    return self.error(
                        f"Could not access spectrum {spectrum_id}.", status=403
                    )
                comments_result = await session.scalars(
                    CommentOnSpectrum.select(
                        session.user_or_token,
                        options=[
                            selectinload(CommentOnSpectrum.groups),
                            selectinload(CommentOnSpectrum.author),
                        ],
                    ).where(CommentOnSpectrum.spectrum_id == spectrum_id)
                )
                comments = comments_result.unique().all()
                annotations_result = await session.scalars(
                    AnnotationOnSpectrum.select(session.user_or_token)
                    .options(selectinload(AnnotationOnSpectrum.author))
                    .where(AnnotationOnSpectrum.spectrum_id == spectrum_id)
                )
                annotations = annotations_result.unique().all()

                spec_dict = recursive_to_dict(spectrum)
                spec_dict["instrument_name"] = spectrum.instrument.name
                spec_dict["telescope_id"] = spectrum.instrument.telescope.id
                spec_dict["telescope_name"] = spectrum.instrument.telescope.name
                spec_dict["groups"] = spectrum.groups
                spec_dict["reducers"] = spectrum.reducers
                spec_dict["observers"] = spectrum.observers
                spec_dict["pis"] = spectrum.pis
                spec_dict["owner"] = spectrum.owner
                spec_dict["comments"] = comments
                spec_dict["annotations"] = annotations

                external_pi = await session.scalar(
                    SpectrumPI.select(session.user_or_token).where(
                        SpectrumPI.spectr_id == spectrum_id
                    )
                )
                if external_pi is not None:
                    spec_dict["external_pi"] = external_pi.external_pi

                external_reducer = await session.scalar(
                    SpectrumReducer.select(session.user_or_token).where(
                        SpectrumReducer.spectr_id == spectrum_id
                    )
                )
                if external_reducer is not None:
                    spec_dict["external_reducer"] = external_reducer.external_reducer

                external_observer = await session.scalar(
                    SpectrumObserver.select(session.user_or_token).where(
                        SpectrumObserver.spectr_id == spectrum_id
                    )
                )
                if external_observer is not None:
                    spec_dict["external_observer"] = external_observer.external_observer

                return self.success(data=spec_dict)

        # multiple spectra
        minimal_payload = query.minimalPayload
        observed_before = query.observedBefore
        observed_after = query.observedAfter
        obj_id = query.objID
        instrument_ids = query.instrumentIDs
        group_ids = query.groupIDs
        followup_ids = query.followupRequestIDs
        assignment_ids = query.assignmentIDs
        spec_origin = query.origin
        spec_label = query.label
        spec_type = query.type
        comments_filter = query.commentsFilter
        comments_filter_author = query.commentsFilterAuthor
        comments_filter_before = query.commentsFilterBefore
        comments_filter_after = query.commentsFilterAfter
        modified_before = query.modifiedBefore
        modified_after = query.modifiedAfter

        # validate inputs
        try:
            observed_before = (
                arrow.get(observed_before).datetime if observed_before else None
            )
        except (TypeError, ParserError):
            return self.error(f'Cannot parse time input value "{observed_before}".')
        try:
            observed_after = (
                arrow.get(observed_after).datetime if observed_after else None
            )
        except (TypeError, ParserError):
            return self.error(f'Cannot parse time input value "{observed_after}".')

        try:
            modified_before = (
                arrow.get(modified_before).datetime if modified_before else None
            )
        except (TypeError, ParserError):
            return self.error(f'Cannot parse time input value "{modified_before}".')
        try:
            modified_after = (
                arrow.get(modified_after).datetime if modified_after else None
            )
        except (TypeError, ParserError):
            return self.error(f'Cannot parse time input value "{modified_after}".')

        async with self.AsyncSession() as session:
            try:
                instrument_ids = await parse_id_list(
                    instrument_ids, Instrument, session
                )
                group_ids = await parse_id_list(group_ids, Group, session)
                followup_ids = await parse_id_list(
                    followup_ids, FollowupRequest, session
                )
                assignment_ids = await parse_id_list(
                    assignment_ids, ClassicalAssignment, session
                )
            except (ValueError, AccessError) as e:
                return self.error(str(e))

            if spec_origin is not None:
                try:
                    spec_origin = parse_string_list(spec_origin)
                except TypeError:
                    return self.error(
                        f'Cannot parse "origin" argument "{spec_origin}".'
                    )

            if spec_label is not None:
                try:
                    spec_label = parse_string_list(spec_label)
                except TypeError:
                    return self.error(f'Cannot parse "label" argument "{spec_label}".')

            if spec_type is not None:
                try:
                    spec_type = parse_string_list(spec_type)
                except TypeError:
                    return self.error(f'Cannot parse "type" argument "{spec_type}".')
                for t in spec_type:
                    if t not in ALLOWED_SPECTRUM_TYPES:
                        return self.error(
                            f'Spectrum type "{t}" is not in list of allowed '
                            f"spectrum types: {ALLOWED_SPECTRUM_TYPES}."
                        )

            if comments_filter is not None:
                try:
                    comments_filter = parse_string_list(comments_filter)
                except TypeError:
                    return self.error(
                        f'Cannot parse "commentsFilter" argument "{comments_filter}".'
                    )

            if comments_filter_author is not None:
                try:
                    comments_filter_author = parse_string_list(comments_filter_author)
                except TypeError:
                    return self.error(
                        f'Cannot parse "commentsFilterAuthor" argument "{comments_filter_author}".'
                    )

            if comments_filter_before is not None:
                try:
                    comments_filter_before = arrow.get(comments_filter_before).datetime
                except (TypeError, ParserError):
                    return self.error(
                        f'Cannot parse time input value "{comments_filter_before}".'
                    )

            if comments_filter_after is not None:
                try:
                    comments_filter_after = arrow.get(comments_filter_after).datetime
                except (TypeError, ParserError):
                    return self.error(
                        f'Cannot parse time input value "{comments_filter_after}".'
                    )

            # filter the spectra
            spec_query = Spectrum.select(session.user_or_token)
            if instrument_ids:
                spec_query = spec_query.where(
                    Spectrum.instrument_id.in_(instrument_ids)
                )

            if group_ids:
                spec_query = spec_query.where(
                    or_(*[Spectrum.groups.any(Group.id == gid) for gid in group_ids])
                )

            if followup_ids:
                spec_query = spec_query.where(
                    Spectrum.followup_request_id.in_(followup_ids)
                )

            if assignment_ids:
                spec_query = spec_query.where(
                    Spectrum.assignment_id.in_(assignment_ids)
                )

            if obj_id:
                spec_query = spec_query.where(Spectrum.obj_id.contains(obj_id.strip()))

            if observed_before:
                spec_query = spec_query.where(Spectrum.observed_at <= observed_before)

            if observed_after:
                spec_query = spec_query.where(Spectrum.observed_at >= observed_after)

            if modified_before:
                spec_query = spec_query.where(Spectrum.modified <= modified_before)

            if modified_after:
                spec_query = spec_query.where(Spectrum.modified >= modified_after)

            if spec_origin:
                spec_query = spec_query.where(
                    or_(*[Spectrum.origin.contains(value) for value in spec_origin])
                )

            if spec_label:
                spec_query = spec_query.where(
                    or_(*[Spectrum.label.contains(value) for value in spec_label])
                )

            if spec_type:
                spec_query = spec_query.where(Spectrum.type.in_(spec_type))

            # Eager-load instrument/telescope/groups/owner/pi/reducer/observer
            # for the per-spectrum dict construction below.
            spec_query = spec_query.options(
                selectinload(Spectrum.instrument).selectinload(Instrument.telescope),
                selectinload(Spectrum.groups),
                selectinload(Spectrum.owner),
                selectinload(Spectrum.pis),
                selectinload(Spectrum.reducers),
                selectinload(Spectrum.observers),
                *(
                    []
                    if include_original_file
                    else [defer(Spectrum.original_file_string)]
                ),
            )
            spectra_result = await session.scalars(spec_query)
            spectra = spectra_result.unique().all()

            result_spectra = recursive_to_dict(spectra)

            if minimal_payload:
                columns = [
                    "id",
                    "owner_id",
                    "obj_id",
                    "observed_at",
                    "origin",
                    "type",
                    "label",
                    "instrument_id",
                    "followup_request_id",
                    "assignment_id",
                    "altdata",
                    "original_file_filename",
                    "modified",
                    "created_at",
                ]
                for spec in result_spectra:
                    keys = list(spec.keys())
                    for key in keys:
                        if key not in columns:
                            del spec[key]

            if (
                not minimal_payload
                or (comments_filter is not None)
                or (comments_filter_author is not None)
                or (comments_filter_before is not None)
                or (comments_filter_after is not None)
            ):
                new_result_spectra = []
                for spec_dict in result_spectra:
                    comments_query = CommentOnSpectrum.select(
                        session.user_or_token,
                        options=[
                            selectinload(CommentOnSpectrum.groups),
                            selectinload(CommentOnSpectrum.author),
                        ],
                    ).where(CommentOnSpectrum.spectrum_id == spec_dict["id"])

                    if not minimal_payload:  # grab these before further filtering
                        result = await session.scalars(comments_query)
                        spec_dict["comments"] = recursive_to_dict(result.unique().all())

                    if (
                        (comments_filter is not None)
                        or (comments_filter_author is not None)
                        or (comments_filter_before is not None)
                        or (comments_filter_after is not None)
                    ):
                        if comments_filter_before:
                            comments_query = comments_query.where(
                                CommentOnSpectrum.created_at <= comments_filter_before
                            )
                        if comments_filter_after:
                            comments_query = comments_query.where(
                                CommentOnSpectrum.created_at >= comments_filter_after
                            )

                        result = await session.scalars(comments_query)
                        comments = result.unique().all()
                        if not comments:  # if nothing passed, this spectrum is rejected
                            continue

                        # check the author and free text also match at least one comment
                        author_check = np.zeros(len(comments), dtype=bool)
                        text_check = np.zeros(len(comments), dtype=bool)

                        for i, com in enumerate(comments):
                            if comments_filter_author is None or any(
                                cf in com.author.username
                                for cf in comments_filter_author
                            ):
                                author_check[i] = True
                            if comments_filter is None or any(
                                cf in com.text for cf in comments_filter
                            ):
                                text_check[i] = True

                        # none of the comments have both author and free text match
                        if not np.any(author_check & text_check):
                            continue

                    new_result_spectra.append(
                        spec_dict
                    )  # only append what passed all the cuts

                result_spectra = new_result_spectra

            if not minimal_payload:  # add other data to each spectrum
                spectra_by_id = {spec.id: spec for spec in spectra}
                for spec_dict in result_spectra:
                    spec = spectra_by_id[spec_dict["id"]]
                    annotations_result = await session.scalars(
                        AnnotationOnSpectrum.select(session.user_or_token)
                        .options(selectinload(AnnotationOnSpectrum.author))
                        .where(AnnotationOnSpectrum.spectrum_id == spec.id)
                    )
                    annotations = annotations_result.unique().all()
                    spec_dict["annotations"] = recursive_to_dict(annotations)

                    external_pi = await session.scalar(
                        SpectrumPI.select(session.user_or_token).where(
                            SpectrumPI.spectr_id == spec.id
                        )
                    )
                    if external_pi is not None:
                        spec_dict["external_pi"] = external_pi.external_pi

                    spec_dict["pis"] = recursive_to_dict(spec.pis)

                    external_reducer = await session.scalar(
                        SpectrumReducer.select(session.user_or_token).where(
                            SpectrumReducer.spectr_id == spec.id
                        )
                    )
                    if external_reducer is not None:
                        spec_dict["external_reducer"] = (
                            external_reducer.external_reducer
                        )

                    spec_dict["reducers"] = recursive_to_dict(spec.reducers)

                    external_observer = await session.scalar(
                        SpectrumObserver.select(session.user_or_token).where(
                            SpectrumObserver.spectr_id == spec.id
                        )
                    )
                    if external_observer is not None:
                        spec_dict["external_observer"] = (
                            external_observer.external_observer
                        )

                    spec_dict["observers"] = recursive_to_dict(spec.observers)

                    spec_dict["instrument_name"] = spec.instrument.name
                    spec_dict["telescope_id"] = spec.instrument.telescope.id
                    spec_dict["telescope_name"] = spec.instrument.telescope.name

                    spec_dict["groups"] = recursive_to_dict(spec.groups)
                    spec_dict["owner"] = recursive_to_dict(spec.owner)

            result_spectra = sorted(result_spectra, key=lambda x: x["observed_at"])

            return self.success(data=result_spectra)

    @permissions(["Upload data"])
    async def put(self, spectrum_id: int, *, body: SpectrumPostBody = None):
        """
        ---
        summary: Update a spectrum
        description: Update a spectrum
        tags:
          - spectra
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
        body = self.parse_body(SpectrumPostBody)
        if body.sync_marker is not None:
            return self.error("sync_marker is only accepted when posting a spectrum.")

        try:
            spectrum_id = int(spectrum_id)
        except TypeError:
            return self.error("Could not convert spectrum id to int.")

        try:
            data = SpectrumPost.load(
                body.model_dump(exclude_unset=True, exclude={"sync_marker"}),
                partial=True,
            )
        except ValidationError as e:
            return self.error(f"Invalid/missing parameters: {e.normalized_messages()}")

        try:
            spectrum_id = int(spectrum_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid spectrum_id: {spectrum_id}")

        group_ids = data.pop("group_ids", None)

        pi = data.pop("pi", None)
        reduced_by = data.pop("reduced_by", None)
        observed_by = data.pop("observed_by", None)

        external_pi = data.pop("external_pi", None)
        external_reducer = data.pop("external_reducer", None)
        external_observer = data.pop("external_observer", None)

        async with self.AsyncSession() as session:
            if group_ids == "all":
                group_ids = await accessible_group_ids_async(self.current_user, session)

            spectrum = await session.scalar(
                Spectrum.select(self.current_user)
                .options(
                    selectinload(Spectrum.groups),
                    selectinload(Spectrum.pis),
                    selectinload(Spectrum.reducers),
                    selectinload(Spectrum.observers),
                )
                .where(Spectrum.id == spectrum_id)
            )
            if spectrum is None:
                return self.error("Could not find spectrum.", status=403)
            if spectrum.sync_marker is not None:
                bot_link = await resolve_sync_bot_link(session, self.current_user)
                try:
                    reject_edit_on_copy(spectrum.sync_marker, "edit", bot_link)
                except SyncMarkerRefused as exc:
                    return self.error(str(exc), status=403)

            if group_ids:
                groups_result = await session.scalars(
                    Group.select(self.current_user).where(Group.id.in_(group_ids))
                )
                groups = list(groups_result.unique().all())
                if {g.id for g in groups} != set(group_ids):
                    return self.error(
                        f"Cannot find one or more groups with IDs: {group_ids}."
                    )

                if groups:
                    existing_group_ids = {g.id for g in spectrum.groups}
                    new_groups = [g for g in groups if g.id not in existing_group_ids]
                    if new_groups:
                        spectrum.groups = spectrum.groups + new_groups

            if pi:
                # the join rows, not spectrum.pis (which holds Users)
                pi_rows = await session.scalars(
                    sa.select(SpectrumPI).where(SpectrumPI.spectr_id == spectrum.id)
                )
                existing_pis = {row.user_id: row for row in pi_rows}
                pis = []
                for pi_id in pi:
                    pi_user = await session.scalar(
                        User.select(session.user_or_token).where(User.id == pi_id)
                    )
                    if pi_user is None:
                        return self.error(f"Invalid pi ID: {pi_id}.")
                    pi_association = SpectrumPI(
                        external_pi=external_pi, user_id=pi_user.id
                    )
                    pis.append(pi_association)

                if len(pis) == 0 and external_pi is not None:
                    return self.error(
                        "At least one valid user must be provided as a pi point of contact via the 'pi' parameter."
                    )

                for user_id, pi_assoc in existing_pis.items():
                    if user_id not in [r.user_id for r in pis]:
                        await session.delete(pi_assoc)

                for pi_assoc in pis:
                    row = existing_pis.get(pi_assoc.user_id)
                    if row is None:
                        pi_assoc.spectr_id = spectrum.id
                        session.add(pi_assoc)
                    else:
                        row.external_pi = external_pi

            if reduced_by:
                # the join rows, not spectrum.reducers (which holds Users)
                reducer_rows = await session.scalars(
                    sa.select(SpectrumReducer).where(
                        SpectrumReducer.spectr_id == spectrum.id
                    )
                )
                existing_reducers = {row.user_id: row for row in reducer_rows}
                reducers = []
                for reducer_id in reduced_by:
                    reducer = await session.scalar(
                        User.select(session.user_or_token).where(User.id == reducer_id)
                    )
                    if reducer is None:
                        return self.error(f"Invalid reducer ID: {reducer_id}.")
                    reducer_association = SpectrumReducer(
                        external_reducer=external_reducer, user_id=reducer.id
                    )
                    reducers.append(reducer_association)

                if len(reducers) == 0 and external_reducer is not None:
                    return self.error(
                        "At least one valid user must be provided as a reducer point of contact via the 'reduced_by' parameter."
                    )

                for user_id, reducer_assoc in existing_reducers.items():
                    if user_id not in [r.user_id for r in reducers]:
                        await session.delete(reducer_assoc)

                for reducer_assoc in reducers:
                    row = existing_reducers.get(reducer_assoc.user_id)
                    if row is None:
                        reducer_assoc.spectr_id = spectrum.id
                        session.add(reducer_assoc)
                    else:
                        row.external_reducer = external_reducer

            if observed_by:
                # the join rows, not spectrum.observers (which holds Users)
                observer_rows = await session.scalars(
                    sa.select(SpectrumObserver).where(
                        SpectrumObserver.spectr_id == spectrum.id
                    )
                )
                existing_observers = {row.user_id: row for row in observer_rows}
                observers = []
                for observer_id in observed_by:
                    observer = await session.scalar(
                        User.select(session.user_or_token).where(User.id == observer_id)
                    )
                    if observer is None:
                        return self.error(f"Invalid observer ID: {observer_id}.")
                    observer_association = SpectrumObserver(
                        external_observer=external_observer, user_id=observer.id
                    )
                    observers.append(observer_association)

                if len(observers) == 0 and external_observer is not None:
                    return self.error(
                        "At least one valid user must be provided as an "
                        "observer point of contact via the 'observed_by' parameter."
                    )

                for user_id, observer_assoc in existing_observers.items():
                    if user_id not in [o.user_id for o in observers]:
                        await session.delete(observer_assoc)

                for observer_assoc in observers:
                    row = existing_observers.get(observer_assoc.user_id)
                    if row is None:
                        observer_assoc.spectr_id = spectrum.id
                        session.add(observer_assoc)
                    else:
                        row.external_observer = external_observer

            for k in data:
                setattr(spectrum, k, data[k])

            await enqueue_sync(
                session, "spectrum", spectrum, [g.id for g in spectrum.groups]
            )
            await session.commit()

            obj = await session.scalar(sa.select(Obj).where(Obj.id == spectrum.obj_id))
            if obj is not None:
                self.push_all(
                    action="skyportal/REFRESH_SOURCE",
                    payload={"obj_key": obj.internal_key},
                )
                self.push_all(
                    action="skyportal/REFRESH_SOURCE_SPECTRA",
                    payload={"obj_internal_key": obj.internal_key},
                )
            return self.success()

    @permissions(["Upload data"])
    async def delete(self, spectrum_id: int):
        """
        ---
        summary: Delete a spectrum
        description: Delete a spectrum
        tags:
          - spectra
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
          400:
            content:
              application/json:
                schema: Error
        """
        async with self.AsyncSession() as session:
            spectrum = await session.scalar(
                Spectrum.select(self.current_user).where(Spectrum.id == spectrum_id)
            )
            if spectrum is None:
                return self.error("Could not find spectrum.", status=403)
            if spectrum.sync_marker is not None:
                bot_link = await resolve_sync_bot_link(session, self.current_user)
                try:
                    reject_edit_on_copy(spectrum.sync_marker, "delete", bot_link)
                except SyncMarkerRefused as exc:
                    return self.error(str(exc), status=403)
            obj = await session.scalar(sa.select(Obj).where(Obj.id == spectrum.obj_id))
            obj_key = obj.internal_key if obj is not None else None

            group_ids = (
                await session.scalars(
                    sa.select(GroupSpectrum.group_id).where(
                        GroupSpectrum.spectr_id == spectrum.id
                    )
                )
            ).all()
            await enqueue_sync(
                session, "spectrum", spectrum, group_ids, action="deleted"
            )
            await session.delete(spectrum)
            await session.commit()

            if obj_key is not None:
                self.push_all(
                    action="skyportal/REFRESH_SOURCE",
                    payload={"obj_key": obj_key},
                )

                self.push_all(
                    action="skyportal/REFRESH_SOURCE_SPECTRA",
                    payload={"obj_internal_key": obj_key},
                )

            return self.success()


class ASCIIHandler:
    def spec_from_ascii_request(
        self, data, validator=SpectrumAsciiFilePostJSON, return_json=False
    ):
        """Helper method to read in Spectrum objects from ASCII POST."""
        try:
            json = validator.load(data)
        except ValidationError as e:
            raise ValidationError(
                f"Invalid/missing parameters: {e.normalized_messages()}"
            )

        ascii = json.pop("ascii")

        # maximum size 10MB - above this don't parse. Assuming ~1 byte / char
        if len(ascii) > 1e7:
            raise ValueError("File must be smaller than 10MB.")

        # pass ascii in as a file-like object
        try:
            file = io.BytesIO(ascii.encode("ascii", "ignore"))
        except UnicodeEncodeError:
            raise ValueError(
                "Unable to parse uploaded spectrum file as ascii. "
                "Ensure the file is not a FITS file and retry."
            )

        spec = Spectrum.from_ascii(
            file,
            obj_id=json.get("obj_id", None),
            instrument_id=json.get("instrument_id", None),
            type=json.get("type", None),
            label=json.get("label", None),
            observed_at=json.get("observed_at", None),
            wave_column=json.get("wave_column", None),
            flux_column=json.get("flux_column", None),
            fluxerr_column=json.get("fluxerr_column", None),
        )
        spec.original_file_string = ascii
        # Set FK rather than the relationship to avoid the cascade-conflict
        # gotcha when this Spectrum is later added to an async session.
        spec.owner_id = self.associated_user_object.id
        if return_json:
            return spec, json
        return spec


class SpectrumASCIIFileHandler(BaseHandler, ASCIIHandler):
    @permissions(["Upload data"])
    async def post(
        self, *, body: SpectrumASCIIPostBody = None
    ) -> SpectrumASCIIPostResponse:
        """
        ---
        summary: Upload spectrum from ASCII
        description: Upload spectrum from ASCII file
        tags:
          - spectra
        """
        body = self.parse_body(SpectrumASCIIPostBody)

        try:
            spec, json = self.spec_from_ascii_request(
                body.model_dump(exclude_unset=True), return_json=True
            )
        except Exception as e:
            return self.error(f"Error parsing spectrum: {e.args[0]}")

        filename = json.pop("filename")

        async with self.AsyncSession() as session:
            obj_check = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == json["obj_id"])
            )

            if obj_check is None:
                return self.error(f"Cannot find object with ID: {json['obj_id']}")

            inst_check = await session.scalar(
                Instrument.select(session.user_or_token).where(
                    Instrument.id == json["instrument_id"]
                )
            )

            if inst_check is None:
                return self.error(
                    f"Cannot find instrument with ID: {json['instrument_id']}"
                )

            single_user_group = (
                await session.scalars(
                    sa.select(Group)
                    .join(GroupUser)
                    .where(
                        Group.single_user_group.is_(True),
                        GroupUser.user_id == self.associated_user_object.id,
                    )
                )
            ).first()

            group_ids = json.pop("group_ids", [])
            if group_ids in ([], None):
                group_ids = await default_extra_share_group_ids(session)
            elif group_ids == "all":
                public_name = cfg["misc.public_group_name"]
                public_result = await session.scalars(
                    Group.select(self.current_user).where(Group.name == public_name)
                )
                public_groups = public_result.unique().all()
                group_ids = [g.id for g in public_groups]

            if single_user_group.id not in group_ids:
                group_ids.append(single_user_group.id)

            groups_result = await session.scalars(
                Group.select(self.current_user).where(Group.id.in_(group_ids))
            )
            groups = list(groups_result.unique().all())
            if {g.id for g in groups} != set(group_ids):
                return self.error(
                    f"Cannot find one or more groups with IDs: {group_ids}."
                )

            pis = []
            external_pi = json.pop("external_pi", None)
            pi_ids = json.pop("pi", [])
            if external_pi is not None and len(pi_ids) == 0:
                return self.error(
                    "When specifying an external PI, at least one valid user must be provided as a PI point of contact via the 'pi' parameter."
                )
            invalid_id = await first_invalid_user_id(session, self.current_user, pi_ids)
            if invalid_id is not None:
                return self.error(f"Invalid pi ID: {invalid_id}.")
            for pi_id in pi_ids:
                pis.append(SpectrumPI(external_pi=external_pi, user_id=pi_id))

            reducers = []
            external_reducer = json.pop("external_reducer", None)
            reducer_ids = json.pop("reduced_by", [])
            if external_reducer is not None and len(reducer_ids) == 0:
                return self.error(
                    "When specifying an external reducer, at least one valid user must be provided as a reducer point of contact via the 'reduced_by' parameter."
                )
            invalid_id = await first_invalid_user_id(
                session, self.current_user, reducer_ids
            )
            if invalid_id is not None:
                return self.error(f"Invalid reducer ID: {invalid_id}.")
            for reducer_id in reducer_ids:
                reducers.append(
                    SpectrumReducer(
                        external_reducer=external_reducer, user_id=reducer_id
                    )
                )

            observers = []
            external_observer = json.pop("external_observer", None)
            observer_ids = json.pop("observed_by", [])
            if external_observer is not None and len(observer_ids) == 0:
                return self.error(
                    "When specifying an external observer, at least one valid user must be provided as an observer point of contact via the 'observed_by' parameter."
                )
            invalid_id = await first_invalid_user_id(
                session, self.current_user, observer_ids
            )
            if invalid_id is not None:
                return self.error(f"Invalid observer ID: {invalid_id}.")
            for observer_id in observer_ids:
                observers.append(
                    SpectrumObserver(
                        external_observer=external_observer, user_id=observer_id
                    )
                )

            followup_request_id = json.pop("followup_request_id", None)
            if followup_request_id is not None:
                followup_request = await session.scalar(
                    FollowupRequest.select(self.current_user)
                    .options(selectinload(FollowupRequest.target_groups))
                    .where(FollowupRequest.id == followup_request_id)
                )
                if followup_request is not None:
                    spec.followup_request_id = followup_request.id
                    for group in followup_request.target_groups:
                        if group not in groups:
                            groups.append(group)

            assignment_id = json.pop("assignment_id", None)
            if assignment_id is not None:
                assignment = await session.scalar(
                    ClassicalAssignment.select(self.current_user)
                    .options(selectinload(ClassicalAssignment.run))
                    .where(ClassicalAssignment.id == assignment_id)
                )
                if assignment is None:
                    return self.error("Invalid assignment.")
                spec.assignment_id = assignment.id
                if assignment.run.group_id is not None:
                    run_group = await session.scalar(
                        sa.select(Group).where(Group.id == assignment.run.group_id)
                    )
                    if run_group is not None and run_group not in groups:
                        groups.append(run_group)

            spec.original_file_filename = Path(filename).name
            spec.groups = groups
            spec.auto_report_to_tns = json.pop("auto_report_to_tns", False)

            existing = await find_identical_spectrum(session, spec)
            if existing is not None:
                return self.success(data={"id": existing.id})

            session.add(spec)
            await session.flush()  # populate spec.id
            for pi_assoc in pis:
                pi_assoc.spectr_id = spec.id
                session.add(pi_assoc)
            for reducer_assoc in reducers:
                reducer_assoc.spectr_id = spec.id
                session.add(reducer_assoc)
            for observer_assoc in observers:
                observer_assoc.spectr_id = spec.id
                session.add(observer_assoc)

            await session.refresh(spec, ["observed_at"])
            await mark_assignments_observed(
                session,
                self.current_user,
                spec,
                window_days=cfg.get("assignments.auto_observed_window_days", 1),
            )
            await enqueue_sync(session, "spectrum", spec, [g.id for g in groups])

            await session.commit()

            obj = await session.scalar(sa.select(Obj).where(Obj.id == spec.obj_id))
            if obj is not None:
                self.push_all(
                    action="skyportal/REFRESH_SOURCE",
                    payload={"obj_key": obj.internal_key},
                )
                self.push_all(
                    action="skyportal/REFRESH_SOURCE_SPECTRA",
                    payload={"obj_internal_key": obj.internal_key},
                )

            return self.success(data={"id": spec.id})


class SpectrumASCIIFileParser(BaseHandler, ASCIIHandler):
    @permissions(["Upload data"])
    async def post(self, *, body: SpectrumASCIIParseBody = None):
        """
        ---
        summary: Parse spectrum from ASCII file
        description: Parse spectrum from ASCII file
        tags:
          - spectra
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
                          $ref: '#/components/schemas/SpectrumNoID'
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(SpectrumASCIIParseBody)

        try:
            spec = self.spec_from_ascii_request(
                body.model_dump(exclude_unset=True),
                validator=SpectrumAsciiFileParseJSON,
            )
        except Exception as e:
            return self.error(f"Error parsing spectrum: {e.args[0]}")
        return self.success(data=spec)


def user_columns_only(loader):
    """A user loader that fetches the user's own columns and nothing else.

    The acls, groups and roles are named rather than suppressed with
    ``noload("*")``: the wildcard cannot apply to ``User.social_auth``, which is
    ``lazy="dynamic"``, and loads it once per user instead of leaving it alone.
    """
    return loader.options(noload(User.acls), noload(User.groups), noload(User.roles))


class ObjSpectraHandler(BaseHandler):
    @auth_or_token
    async def get(
        self,
        obj_id: Annotated[
            str, Field(description="ID of the object to retrieve spectra for")
        ],
        *,
        query: ObjSpectraGetQuery = None,
    ):
        """
        ---
        summary: Get spectra for an object
        description: Retrieve all spectra associated with an Object
        tags:
          - spectra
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
                            obj_id:
                              type: string
                              description: The ID of the requested Obj
                            spectra:
                              type: array
                              items:
                                $ref: '#/components/schemas/Spectrum'
          400:
            content:
              application/json:
                schema: Error
        """

        query = self.parse_query(ObjSpectraGetQuery)

        sortBy = query.sortBy
        sortOrder = query.sortOrder

        # original_file_string (the raw uploaded file) is opt-in.
        include_original_file = query.includeOriginalFile

        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error("Invalid object ID.")

            stmt = (
                Spectrum.select(session.user_or_token)
                .options(
                    selectinload(Spectrum.instrument).selectinload(
                        Instrument.telescope
                    ),
                    selectinload(Spectrum.groups),
                    # The response needs each user's own columns, not their
                    # acls/groups/roles, which otherwise fire per user.
                    user_columns_only(selectinload(Spectrum.owner)),
                    user_columns_only(selectinload(Spectrum.pis)),
                    user_columns_only(selectinload(Spectrum.reducers)),
                    user_columns_only(selectinload(Spectrum.observers)),
                    *(
                        []
                        if include_original_file
                        else [defer(Spectrum.original_file_string)]
                    ),
                )
                .where(Spectrum.obj_id == obj_id)
            )

            if sortBy == "observed_at":
                stmt = stmt.order_by(
                    Spectrum.observed_at.asc()
                    if sortOrder == "asc"
                    else Spectrum.observed_at.desc()
                )
            elif sortBy == "created_at":
                stmt = stmt.order_by(
                    Spectrum.created_at.asc()
                    if sortOrder == "asc"
                    else Spectrum.created_at.desc()
                )

            spectra_result = await session.scalars(stmt)
            spectra = spectra_result.unique().all()

            # One query each for the comments and annotations of every spectrum,
            # rather than a pair per spectrum: an object can carry dozens.
            spectrum_ids = [spec.id for spec in spectra]
            comments_result = await session.scalars(
                CommentOnSpectrum.select(session.user_or_token)
                .options(user_columns_only(selectinload(CommentOnSpectrum.author)))
                .where(CommentOnSpectrum.spectrum_id.in_(spectrum_ids))
            )
            comments_by_spectrum = defaultdict(list)
            for comment in comments_result.unique().all():
                comments_by_spectrum[comment.spectrum_id].append(comment)

            annotations_result = await session.scalars(
                AnnotationOnSpectrum.select(session.user_or_token)
                .options(user_columns_only(selectinload(AnnotationOnSpectrum.author)))
                .where(AnnotationOnSpectrum.spectrum_id.in_(spectrum_ids))
            )
            annotations_by_spectrum = defaultdict(list)
            for annotation in annotations_result.unique().all():
                annotations_by_spectrum[annotation.spectrum_id].append(annotation)

            # One query per association table rather than three per spectrum,
            # matching the comments and annotations above. The row is kept, not
            # just its value: an existing row whose value is null is reported as
            # null, while a missing row leaves the key out entirely.
            externals = {}
            for model, attr in (
                (SpectrumPI, "external_pi"),
                (SpectrumReducer, "external_reducer"),
                (SpectrumObserver, "external_observer"),
            ):
                rows = await session.scalars(
                    model.select(session.user_or_token).where(
                        model.spectr_id.in_(spectrum_ids)
                    )
                )
                by_spectrum = {}
                for row in rows.unique().all():
                    by_spectrum.setdefault(row.spectr_id, row)
                externals[attr] = by_spectrum

            return_values = []
            for spec in spectra:
                spec_dict = recursive_to_dict(spec)
                comments = comments_by_spectrum.get(spec.id, [])
                annotations = annotations_by_spectrum.get(spec.id, [])

                spec_dict["comments"] = sorted(
                    (
                        {
                            **{
                                k: v
                                for k, v in c.to_dict().items()
                                if k != "attachment_bytes"
                            },
                            "author": {
                                **c.author.to_dict(),
                                "gravatar_url": c.author.gravatar_url,
                            },
                        }
                        for c in comments
                    ),
                    key=lambda x: x["created_at"],
                    reverse=True,
                )
                annotations = [
                    {**a.to_dict(), "author": a.author.to_dict(), "type": "spectrum"}
                    for a in annotations
                ]
                spec_dict["annotations"] = annotations
                spec_dict["instrument_name"] = spec.instrument.name
                spec_dict["telescope_id"] = spec.instrument.telescope.id
                spec_dict["telescope_name"] = spec.instrument.telescope.name
                spec_dict["groups"] = spec.groups
                spec_dict["pis"] = spec.pis
                spec_dict["reducers"] = spec.reducers
                spec_dict["observers"] = spec.observers
                spec_dict["observed_at_mjd"] = Time(spec.observed_at).mjd
                spec_dict["pointing_offset"] = pointing_offset(spec, obj)

                for attr, by_spectrum in externals.items():
                    row = by_spectrum.get(spec.id)
                    if row is not None:
                        spec_dict[attr] = getattr(row, attr)

                spec_dict["owner"] = spec.owner

                return_values.append(spec_dict)

            if query.normalization == "median":
                for s in return_values:
                    norm = np.median(np.abs(s["fluxes"]))
                    norm = norm if norm != 0.0 else 1e-20
                    if not (np.isfinite(norm) and norm > 0):
                        # otherwise normalize the value at the median wavelength to 1
                        median_wave_index = np.argmin(
                            np.abs(s["wavelengths"] - np.median(s["wavelengths"]))
                        )
                        norm = s["fluxes"][median_wave_index]

                    s["fluxes"] = s["fluxes"] / norm
            return self.success(data={"obj_id": obj.id, "spectra": return_values})


# Ceilings for the bulk spectra endpoint, which fans a whole source set into one
# response (per-source phase anchors + slim spectra) for phase-stacking plots.
DEFAULT_BULK_SPECTRA_SOURCES = 200
MAX_BULK_SPECTRA_SOURCES = 1000
MAX_BULK_SPECTRA = 3000


class BulkSpectraHandler(BaseHandler):
    @auth_or_token
    async def post(self, *, body: BulkSpectraPostBody = None):
        """
        ---
        summary: Bulk spectra for a set of sources
        description: |
          Return slim spectra (wavelengths/fluxes/observed_at) plus per-source
          phase anchors (redshift, first-detection and peak MJD, TNS discovery
          date) for a set of accessible sources selected by group, explicit
          object list, and/or classification. Powers the phase-stacked spectra
          view without one request per source.
        tags:
          - spectra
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
        body = self.parse_body(BulkSpectraPostBody)
        group_id = body.group_id
        obj_ids = body.obj_ids
        classifications = body.classifications
        prob_threshold = body.classificationProbThreshold

        if isinstance(obj_ids, str):
            obj_ids = [o.strip() for o in obj_ids.split(",") if o.strip()]
        if isinstance(classifications, str):
            classifications = [
                c.strip() for c in classifications.split(",") if c.strip()
            ]
        max_sources = (
            body.maxSources
            if body.maxSources is not None
            else DEFAULT_BULK_SPECTRA_SOURCES
        )
        max_sources = max(1, min(max_sources, MAX_BULK_SPECTRA_SOURCES))

        async with self.AsyncSession() as session:
            src = Source.select(self.current_user)
            if group_id is not None:
                try:
                    src = src.where(Source.group_id == int(group_id))
                except (TypeError, ValueError):
                    return self.error("group_id must be an integer")
            if obj_ids:
                src = src.where(Source.obj_id.in_(obj_ids))
            src_subq = src.subquery()
            source_ids = sa.select(src_subq.c.obj_id).distinct()

            if classifications:
                accessible_cls = (
                    Classification.select(self.current_user)
                    .where(Classification.ml.is_(False))
                    .subquery()
                )
                match = sa.select(accessible_cls.c.obj_id).where(
                    accessible_cls.c.classification.in_(classifications)
                )
                if prob_threshold is not None:
                    match = match.where(accessible_cls.c.probability >= prob_threshold)
                source_ids = source_ids.where(src_subq.c.obj_id.in_(match))

            meta_rows = (
                await session.execute(
                    sa.select(
                        Obj.id,
                        Obj.redshift,
                        Obj.tns_info,
                        PhotStat.first_detected_mjd,
                        PhotStat.peak_mjd_global,
                    )
                    .outerjoin(PhotStat, PhotStat.obj_id == Obj.id)
                    .where(Obj.id.in_(source_ids))
                    .limit(max_sources)
                )
            ).all()
            selected_ids = [r.id for r in meta_rows]

            sources = [
                {
                    "id": r.id,
                    "redshift": r.redshift,
                    "first_detected_mjd": r.first_detected_mjd,
                    "peak_mjd": r.peak_mjd_global,
                    "tns_discovery_date": (
                        (r.tns_info or {}).get("discoverydate")
                        if isinstance(r.tns_info, dict)
                        else None
                    ),
                }
                for r in meta_rows
            ]

            spectra = []
            spectra_truncated = False
            if selected_ids:
                spec_rows = (
                    (
                        await session.scalars(
                            Spectrum.select(self.current_user)
                            .where(Spectrum.obj_id.in_(selected_ids))
                            .order_by(Spectrum.observed_at.asc())
                        )
                    )
                    .unique()
                    .all()
                )
                spectra_truncated = len(spec_rows) > MAX_BULK_SPECTRA
                for s in spec_rows[:MAX_BULK_SPECTRA]:
                    spectra.append(
                        {
                            "obj_id": s.obj_id,
                            "observed_at": (
                                s.observed_at.isoformat() if s.observed_at else None
                            ),
                            "wavelengths": s.wavelengths,
                            "fluxes": s.fluxes,
                        }
                    )

            return self.success(
                data={
                    "sources": sources,
                    "spectra": spectra,
                    "truncated": len(selected_ids) >= max_sources or spectra_truncated,
                }
            )


class SpectrumRangeHandler(BaseHandler):
    @auth_or_token
    async def get(self, *, query: SpectrumRangeGetQuery = None):
        """
        ---
        summary: Get spectra within a date range
        description: Retrieve spectra for given instrument within date range
        tags:
          - spectra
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
                            obj_id:
                              type: string
                              description: The ID of the requested Obj
                            spectra:
                              type: array
                              items:
                                $ref: '#/components/schemas/Spectrum'
          400:
            content:
              application/json:
                schema: Error
        """

        query = self.parse_query(SpectrumRangeGetQuery)

        async with self.AsyncSession() as session:
            if len(query.instrument_ids) > 0:
                stmt = Spectrum.select(session.user_or_token).where(
                    Spectrum.instrument_id.in_(query.instrument_ids)
                )
            else:
                stmt = Spectrum.select(session.user_or_token)

            if query.min_date is not None:
                utc = Time(query.min_date, format="isot", scale="utc")
                stmt = stmt.where(Spectrum.observed_at >= utc.datetime)
            if query.max_date is not None:
                utc = Time(query.max_date, format="isot", scale="utc")
                stmt = stmt.where(Spectrum.observed_at <= utc.datetime)

            result = await session.scalars(stmt)
            return self.success(data=result.unique().all())


class SyntheticPhotometryHandler(BaseHandler):
    @auth_or_token
    async def post(self, spectrum_id: int, *, body: SyntheticPhotometryPostBody = None):
        """
        ---
        summary: Create synthetic photometry from a spectrum
        description: Create synthetic photometry from a spectrum
        tags:
          - spectra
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
        body = self.parse_body(SyntheticPhotometryPostBody)
        filters = body.filters

        async with self.AsyncSession() as session:
            spectrum = await session.scalar(
                Spectrum.select(session.user_or_token)
                .options(selectinload(Spectrum.instrument))
                .where(Spectrum.id == spectrum_id)
            )
            if spectrum is None:
                return self.error(f"No spectrum with id {spectrum_id}")

            spec_dict = recursive_to_dict(spectrum)
            wav = spec_dict["wavelengths"]
            flux = spec_dict["fluxes"]
            err = spec_dict["errors"]
            obstime = spec_dict["observed_at"]

            if spectrum.astropy_units is None:
                return self.error(
                    f"Spectrum with id {spectrum_id} needs astropy_units set to compute synthetic photometry"
                )

            try:
                spec = sncosmo.Spectrum(
                    wav, flux * spectrum.astropy_units, err * spectrum.astropy_units
                )
            except TypeError:
                spec = sncosmo.Spectrum(wav, flux * spectrum.astropy_units)

            obj = await session.scalar(sa.select(Obj).where(Obj.id == spectrum.obj_id))
            if obj is None:
                return self.error(
                    f"Cannot find Obj associated with spectrum {spectrum_id}"
                )

            data_list = []
            for filt in filters:
                try:
                    mag = spec.bandmag(filt, magsys="ab")
                    magerr = 0
                except ValueError as e:
                    return self.error(
                        f"Unable to generate synthetic photometry for filter {filt}: {e}"
                    )

                data_list.append(
                    {
                        "mjd": Time(obstime, format="datetime").mjd,
                        "ra": obj.ra,
                        "dec": obj.dec,
                        "mag": mag,
                        "magerr": magerr,
                        "filter": filt,
                        "limiting_mag": 25.0,
                    }
                )

            if len(data_list) > 0:
                df = pd.DataFrame.from_dict(data_list)
                df["magsys"] = "ab"
                group_ids = await accessible_group_ids_async(self.current_user, session)
                data_out = {
                    "obj_id": obj.id,
                    "instrument_id": spectrum.instrument.id,
                    "group_ids": group_ids,
                    **df.to_dict(orient="list"),
                }
                await add_external_photometry(
                    data_out, self.associated_user_object, session
                )

                return self.success()
            return self.success()
