from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy.orm import selectinload

from baselayer.app.env import load_env
from baselayer.app.models import RoleACL, UserACL, UserRole
from baselayer.log import make_log

from ..models import (
    Classification,
    Filter,
    Group,
    GroupUser,
    Instrument,
    InstrumentSharingService,
    Obj,
    Photometry,
    PublicRelease,
    SharingService,
    SharingServiceGroup,
    SharingServiceGroupAutoPublisher,
    SharingServiceSubmission,
    Source,
    Spectrum,
    Stream,
    StreamPhotometry,
    StreamSharingService,
    Taxonomy,
    Team,
    Thumbnail,
    Token,
    User,
)
from ..models.photometry import REDUCED_IMAGE_ORIGIN
from ..utils.tns import (
    TNS_OTHER_INSTRUMENT_ID,
    auto_report_blocker,
    tns_classification_id,
    tns_instrument_id,
)
from .asynchronous import run_async
from .naive_datetime import utcnow_naive
from .parse import get_list_typed, is_null

log = make_log("publishable_access")

_, cfg = load_env()


def default_share_public_group_name():
    """Name of the extra group a data product is shared with when the uploader
    specifies none, or ``None`` to share only with the uploader.

    Controlled by ``misc.share_data_with_public_group_by_default`` so a site can
    default uploads to sitewide-visible rather than private. One source of truth
    for the config decision, used by both sync and async group-id resolvers.
    """
    if cfg.get("misc.share_data_with_public_group_by_default", False):
        return cfg["misc.public_group_name"]
    return None


async def default_extra_share_group_ids(session):
    """Group ids to add when a data product is uploaded with no groups specified.

    Empty by default; the sitewide public group when
    ``misc.share_data_with_public_group_by_default`` is set. The uploader's
    single-user group is added separately by each caller.
    """
    group_name = default_share_public_group_name()
    if group_name is None:
        return []
    public_group_id = await session.scalar(
        sa.select(Group.id).where(Group.name == group_name)
    )
    return [public_group_id] if public_group_id is not None else []


PHOTOMETRY_OPTIONS = {
    "first_and_last_detections": bool,
    "auto_sharing_allow_archival": bool,
}


def check_access_to_sharing_service(session, user, sharing_service_id):
    """Check if the user has access to the sharing_service.
    Returns the sharing service object if the user has access, otherwise raises ValueError.

    Parameters
    ----------
    session : `baselayer.app.models.Session`
        Database session, which contains the user or token
    user : `baselayer.app.models.User`
        The user to check access for
    sharing_service_id : int
        The ID of the sharing_service to check access for

    Returns
    -------
    sharing_service : `SharingService`
        The SharingService object if the user has access, otherwise raises ValueError
    """
    sharing_service = session.scalar(
        SharingService.select(user).where(SharingService.id == sharing_service_id)
    )
    if sharing_service is None:
        raise ValueError(
            f"No sharing service with ID {sharing_service_id}, or inaccessible"
        )
    return sharing_service


def is_existing_submission_request(
    session, obj, sharing_service_id, service, is_bot=False, tns_report_type="at_report"
):
    """Check if there is an existing submission request for the given object and sharing service and external service.
    session: SQLAlchemy
        session
    obj: Obj
        object to check
    sharing_service_id: int
        ID of the sharing service
    service: str
        Name of the external service to check (TNS or Hermes)
    is_bot: bool
        If True, checks for bot-specific submissions; otherwise, checks for all submissions.

    Returns:
        SharingServiceSubmission or None:
            The existing submission request if found, None otherwise.
    """
    if service not in ["TNS", "Hermes", "TROVE"]:
        raise ValueError("Invalid service name. Must be 'TNS', 'Hermes' or 'TROVE'.")
    if service == "TNS":
        service_status = SharingServiceSubmission.tns_status
    elif service == "TROVE":
        service_status = SharingServiceSubmission.trove_status
    else:
        service_status = SharingServiceSubmission.hermes_status

    stmt = SharingServiceSubmission.select(session.user_or_token).where(
        SharingServiceSubmission.obj_id == obj.id,
        SharingServiceSubmission.sharing_service_id == sharing_service_id,
        sa.or_(
            service_status == "pending",
            service_status == "processing",
            service_status.like("submitted%"),
            service_status.like("complete%"),
        ),
    )
    if service == "TNS":
        stmt = stmt.where(SharingServiceSubmission.tns_report_type == tns_report_type)
    if is_bot:
        stmt = stmt.where(SharingServiceGroup.auto_sharing_allow_bots.is_(True))
    return session.scalars(stmt).first()


def process_instrument_ids(
    session, user, instrument_ids, accessible_instrument_ids=None
):
    """
    Retrieve the list of instruments from the database and
    check that they are valid and supported for sharing.

    Parameters
    ----------
    session : `~sqlalchemy.orm.Session`
        The database session to use.
    user : `~skyportal.models.User`
        The user to check access for.
    instrument_ids : list of str or list of int
        The list of instrument IDs to check and retrieve.
    accessible_instrument_ids : list of str, optional
        The list of accessible instrument IDs to check against.

    Returns
    -------
    instruments : list of `~skyportal.models.Instrument` or None
        The list of instruments that are valid and supported for sharing.
    """
    if instrument_ids:
        instrument_ids = get_list_typed(
            instrument_ids,
            int,
            "instrument_ids must be a comma-separated list of integers",
        )
        if accessible_instrument_ids:
            # Only keep the instrument IDs that are in the list of accessible instrument IDs
            instrument_ids = list(set(instrument_ids) & set(accessible_instrument_ids))
        else:
            instrument_ids = list(set(instrument_ids))
        instruments = session.scalars(
            Instrument.select(user).where(Instrument.id.in_(instrument_ids))
        ).all()
        if len(instruments) != len(instrument_ids):
            raise ValueError(f"One or more instruments not found: {instrument_ids}")
        for instrument in instruments:
            if tns_instrument_id(instrument) == TNS_OTHER_INSTRUMENT_ID:
                raise ValueError(
                    f"Instrument {instrument.name} not supported for sharing"
                )
        return instruments
    else:
        return None


def filter_accessible_instrument_ids(session, user, instrument_ids, sharing_service):
    """
    Filter the instrument IDs based on the sharing service and the user access.

    Parameters
    ----------
    session : `~sqlalchemy.orm.Session`
        The database session to use.
    user : `~skyportal.models.User`
        The user to check access for.
    instrument_ids : list of str or list of int
        The list of instrument IDs to filter.
    sharing_service : `~skyportal.models.SharingService`
        The sharing service to submit with.

    Returns
    -------
    instrument_ids : list of int
        The instrument IDs publishable and accessible to the sharing service and the user.
    """
    # get the list of instrument IDs that the sharing service has access to
    accessible_instrument_ids = session.scalars(
        sa.select(InstrumentSharingService.instrument_id).where(
            InstrumentSharingService.sharing_service_id == sharing_service.id
        )
    ).all()
    if not accessible_instrument_ids:
        raise ValueError(
            f"Must specify instruments on the sharing service '{sharing_service.id}' before submitting source."
        )
    # if instrument_ids are not specified, we use the sharing service list of instruments
    if not instrument_ids:
        instrument_ids = accessible_instrument_ids

    instruments = process_instrument_ids(
        session, user, instrument_ids, accessible_instrument_ids
    )
    if not instruments:
        raise ValueError(
            f"None of the instruments specified for the submission request are accessible to sharing service '{sharing_service.id}'."
        )

    return [instrument.id for instrument in instruments]


def process_stream_ids(session, user, stream_ids, accessible_stream_ids=None):
    """
    Retrieve the list of streams from the database and
    check that they are valid.

    Parameters
    ----------
    session : `~sqlalchemy.orm.Session`
        The database session to use.
    user : `~skyportal.models.User`
        The user to check access for.
    stream_ids : list of str or list of int
        The list of stream IDs to check and retrieve.
    accessible_stream_ids : list of str, optional
        The list of accessible stream IDs to check against.

    Returns
    -------
    streams : list of `~skyportal.models.Stream` or None
        The list of streams that are publishable and accessible for the user.
    """
    if stream_ids:
        stream_ids = get_list_typed(
            stream_ids, int, "stream_ids must be a comma-separated list of integers"
        )
        if accessible_stream_ids is not None:
            # Only keep the stream IDs that are in the list of accessible stream IDs
            stream_ids = list(set(stream_ids) & set(accessible_stream_ids))
        else:
            stream_ids = list(set(stream_ids))
        streams = session.scalars(
            Stream.select(user).where(Stream.id.in_(stream_ids))
        ).all()
        if len(streams) != len(stream_ids):
            raise ValueError(f"One or more streams not found: {stream_ids}")
        return streams
    else:
        return None


def filter_accessible_stream_ids(
    session, user, stream_ids, sharing_service, auto_submission=False
):
    """
    Filter the stream IDs based on the sharing service and the user access.

    Parameters
    ----------
    session : `~sqlalchemy.orm.Session`
        The database session to use.
    stream_ids : list of str or list of int
        The list of stream IDs to filter.
    user : `~skyportal.models.User`
        The user to check access for.
    sharing_service : `~skyportal.models.SharingService`
        The sharing service to submit with.
    auto_submission : bool, optional
        Whether the submission is an auto-submission, by default False

    Returns
    -------
    stream_ids : list of int or None
        The stream IDs accessible to the sharing service and the user or None.
    """
    # specifying streams to use being optional, we return None if no streams are specified
    if not auto_submission and not stream_ids:
        return None

    accessible_stream_ids = session.scalars(
        sa.select(StreamSharingService.stream_id).where(
            StreamSharingService.sharing_service_id == sharing_service.id
        )
    ).all()
    # if it is an auto submission, we use the sharing service list of stream
    if auto_submission:
        if not accessible_stream_ids:
            raise ValueError(
                f"Must specify streams for sharing service {sharing_service.id} when auto-submitting source."
            )
        stream_ids = accessible_stream_ids

    streams = process_stream_ids(session, user, stream_ids, accessible_stream_ids)
    return [stream.id for stream in streams]


def validate_photometry_options(
    photometry_options=None, existing_photometry_options=None
):
    """Validate the photometry options and their values

    Parameters
    ----------
    photometry_options : dict, optional
        Dictionary containing the photometry options
    existing_photometry_options : dict, optional
        Dictionary containing the existing photometry options, by default None

    Returns
    -------
    dict
        Dictionary containing the validated photometry options
    """
    if photometry_options is None:
        photometry_options = {}
    if not isinstance(photometry_options, dict):
        raise ValueError("photometry_options must be a dictionary")

    # if existing_photometry_options is provided, add missing keys with the existing values
    if existing_photometry_options is not None and isinstance(
        existing_photometry_options, dict
    ):
        for key in PHOTOMETRY_OPTIONS:
            if key not in photometry_options and key in existing_photometry_options:
                photometry_options[key] = existing_photometry_options[key]

    # validate the photometry options and their values
    for key, value in photometry_options.items():
        if key not in PHOTOMETRY_OPTIONS:
            raise ValueError(f"Invalid photometry option: {key}")
        if not isinstance(value, PHOTOMETRY_OPTIONS[key]):
            raise ValueError(f"Invalid value for photometry option {key}: {value}")

    # add the missing keys with default values (default to True if not specified)
    for key in PHOTOMETRY_OPTIONS:
        if key not in photometry_options:
            photometry_options[key] = True

    return photometry_options


def get_photometry_by_instruments_stream_and_options(
    session, user, obj_id, instrument_ids, stream_ids, photometry_options
):
    """Filter the photometry by the stream IDs.

    Parameters
    ----------
    session : Session
        Database session
    user : User
        The user trying to publish the data
    obj_id : str
        Object ID
    instrument_ids : list of int
        List of instrument IDs to filter by
    stream_ids : list of int
        List of stream IDs to filter by
    photometry_options : dict
        Dictionary containing the photometry options
    """
    # Filter the photometry by instrument IDs
    photometry = session.scalars(
        Photometry.select(user).where(
            Photometry.obj_id == obj_id,
            Photometry.instrument_id.in_(instrument_ids),
            # keep all non-detections, reject detections with SNR < 5
            sa.or_(
                Photometry.flux / Photometry.fluxerr > 5,
                Photometry.flux.is_(None),
            ),
            Photometry.origin.is_distinct_from(REDUCED_IMAGE_ORIGIN),
        )
    ).all()

    if len(photometry) == 0:
        raise ValueError(
            f"No photometry available for {obj_id} with instruments {instrument_ids}."
        )

    # Filter the photometry by stream IDs
    if stream_ids:
        photometry = [
            phot
            for phot in photometry
            if session.scalar(
                sa.select(StreamPhotometry.stream_id).where(
                    StreamPhotometry.photometr_id == phot.id,
                    StreamPhotometry.stream_id.in_(stream_ids),
                )
            )
            is not None
        ]

    # if no photometry or only non-detections photometry is found, raise an error
    detections = [phot for phot in photometry if not is_null(phot.mag)]
    if not detections:
        stream_names = None
        if stream_ids:
            stream_names = (
                session.scalars(sa.select(Stream.name).where(Stream.id.in_(stream_ids)))
                .unique()
                .all()
            )
        raise ValueError(
            f"No real detections for {obj_id}{' with streams ' + ', '.join(stream_names) if stream_names else ''}, cannot submit"
        )

    # Filter the photometry by the photometry options
    if photometry_options.get("first_and_last_detections", False):
        if len(detections) < 2:
            raise ValueError(
                f"'first and last detections' option is set but only one detection is available."
            )

    return photometry


def get_publishable_source_and_photometry(
    session,
    user,
    sharing_service_id,
    obj_id,
    instrument_ids,
    stream_ids,
    photometry_options,
    is_auto_submission,
    with_photometry=True,
    tns_report_type="at_report",
):
    """Get publishable source and photometry after checking the access and the options.

    Parameters
    ----------
    session : Session
        Database session
    user : User
        The user trying to publish the data
    sharing_service_id : int
        The ID of the sharing services to use for restricting the data
    obj_id : str
        Object ID
    instrument_ids : list of str
        List of instrument IDs to restrict the data from
    stream_ids : list of str
        List of stream IDs to restrict the data from
    photometry_options : dict
        Photometry options to use for the data
    is_auto_submission : bool
        Whether the submission is an auto-submission
    tns_report_type : str
        The TNS report type; an auto "classification_report" is gated on
        auto_share_classifications_to_tns instead of the other auto-share flags

    Returns
    -------
    source : Source
        The publishable source
    photometry : list of Photometry
        The list of publishable photometry
    stream_ids : list of int
        The list of stream IDs used to filter the photometry
    """
    obj = session.scalar(Obj.select(user, mode="read").where(Obj.id == obj_id))
    if not obj:
        raise ValueError(f"Object {obj_id} not found")

    sharing_service = check_access_to_sharing_service(session, user, sharing_service_id)

    # Filter sharing service groups the user has access to
    user_accessible_group_ids = [group.id for group in user.accessible_groups]
    valid_groups = [
        group
        for group in sharing_service.groups
        if group.group_id in user_accessible_group_ids
    ]

    # if auto_submission, check if the group has auto-publish enabled for TNS, Hermes or TROVE
    # and if the user is an auto-publisher for that group
    if is_auto_submission:
        if tns_report_type == "classification_report":
            valid_groups = [
                group
                for group in valid_groups
                if group.auto_share_classifications_to_tns
            ]
        else:
            valid_groups = [
                group
                for group in valid_groups
                if group.auto_share_to_tns
                or group.auto_share_to_hermes
                or group.auto_share_to_trove
            ]
        if not valid_groups:
            raise ValueError(
                f"No group with sharing services {sharing_service_id} set to auto-publish."
            )

        # we filter out the groups that this user is not an auto-publisher for
        valid_groups = [
            group
            for group in valid_groups
            if session.scalar(
                sa.select(SharingServiceGroupAutoPublisher).where(
                    SharingServiceGroupAutoPublisher.sharing_service_group_id
                    == group.id,
                    SharingServiceGroupAutoPublisher.group_user_id.in_(
                        sa.select(GroupUser.id).where(
                            GroupUser.user_id == user.id,
                            GroupUser.group_id == group.group_id,
                        )
                    ),
                )
            )
        ]
        if not valid_groups:
            raise ValueError(
                f"User {user.id} is not an auto-publisher for any group with sharing services {sharing_service_id}."
            )

        # if the user is a bot, filter out the groups that are not set to auto-publish with bots
        if user.is_bot:
            valid_groups = [
                group for group in valid_groups if group.auto_sharing_allow_bots
            ]

            if not valid_groups:
                raise ValueError(
                    f"No group in sharing service {sharing_service_id} set to auto-publish with bot users."
                )

    photometry_options = validate_photometry_options(
        photometry_options, sharing_service.photometry_options
    )

    source = session.scalar(
        Source.select(user)
        .where(
            Source.obj_id == obj_id,
            Source.active.is_(True),
            Source.group_id.in_([group.group_id for group in valid_groups]),
        )
        .order_by(Source.saved_at.asc())
    )
    if source is None:
        raise ValueError(
            f"Source {obj_id} not saved to any group with sharing services {sharing_service_id}."
        )

    instrument_ids = filter_accessible_instrument_ids(
        session, user, instrument_ids, sharing_service
    )
    # the service's streams restrict photometry, so a report without any needs none
    stream_ids = filter_accessible_stream_ids(
        session,
        user,
        stream_ids,
        sharing_service,
        auto_submission=is_auto_submission and with_photometry,
    )

    if not with_photometry:
        return source, [], stream_ids

    photometry = get_photometry_by_instruments_stream_and_options(
        session, user, obj_id, instrument_ids, stream_ids, photometry_options
    )

    return source, photometry, stream_ids


def classification_is_reportable(classification):
    """Whether this classification could go to TNS at all.

    Machine classifications stay off TNS until someone decides otherwise, an
    object can be held back individually, and a classification report attaches
    to an IAU name, so an object TNS does not already know has nothing to
    attach to.
    """
    obj = classification.obj
    if classification.ml:
        return False
    # p <= 0 means "not this class"; the queue skips it and would report another.
    if classification.probability is not None and classification.probability <= 0:
        return False
    if getattr(obj, "withhold_from_tns", False):
        return False
    if is_null(obj.tns_name):
        return False
    return bool(classification.groups)


def tns_report_group_ids(classification, saved_group_ids):
    """A public classification counts for every group its source is saved to."""
    if cfg["misc.public_group_name"] in {group.name for group in classification.groups}:
        return saved_group_ids
    return [group.id for group in classification.groups]


def classes_under(hierarchy, parent, inside=False):
    """``parent`` and every class below it in a taxonomy hierarchy."""
    inside = inside or hierarchy.get("class") == parent
    if inside and "class" in hierarchy:
        yield hierarchy["class"]
    for item in hierarchy.get("subclasses") or []:
        yield from classes_under(item, parent, inside)


def agrees_with_bot(classification, hierarchy, bot_classification):
    """Whether a person's class is the bot's TNS type, or a subtype of its class."""
    return tns_classification_id(classification) == tns_classification_id(
        bot_classification
    ) or classification in classes_under(hierarchy, bot_classification)


async def classification_report_error(session, obj):
    """Why a TNS classification report for ``obj`` would fail in the queue, or
    None. Checked before queuing one, manually or automatically.
    """
    if is_null(obj.tns_name):
        return (
            f"{obj.id} has no TNS name, so it cannot be classified "
            "on TNS; report it as a discovery first."
        )
    classification = await session.scalar(
        Classification.select(
            session.user_or_token, columns=[Classification.classification]
        )
        .where(
            Classification.obj_id == obj.id,
            Classification.ml.is_(False),
            sa.or_(
                Classification.probability.is_(None),
                Classification.probability > 0,
            ),
        )
        .order_by(Classification.created_at.desc())
        .limit(1)
    )
    if classification is None:
        return f"{obj.id} has no classification to report."
    if tns_classification_id(classification) is None:
        return f"Classification {classification} has no TNS object type."
    has_spectrum = await session.scalar(
        Spectrum.select(session.user_or_token, columns=[Spectrum.id])
        .where(Spectrum.obj_id == obj.id)
        .limit(1)
    )
    if has_spectrum is None:
        return (
            f"{obj.id} has no spectrum, and TNS will not take a "
            "classification without one."
        )
    return None


async def auto_classification_publishing_async(session, classification_id):
    """Queue a TNS classification report for a new classification, where a
    group asked for that.

    This is the classification counterpart to ``auto_source_publishing``, which
    fires on save and announces a discovery. A classification arrives later and
    says something different, so a group opts into it separately through
    ``auto_share_classifications_to_tns``.

    Nothing is queued for a machine classification, for an object held back
    from TNS, or for one TNS does not already know by name, since a
    classification report has nothing to attach to without an IAU name.

    A bot that agrees with a person has the person's classification queued
    instead of its own. Returns True when a report was queued or repointed.
    """
    classification = await session.scalar(
        sa.select(Classification)
        .options(selectinload(Classification.obj), selectinload(Classification.groups))
        .where(Classification.id == classification_id)
    )
    if classification is None or not classification_is_reportable(classification):
        return False
    author = await session.scalar(
        sa.select(User).where(User.id == classification.author_id)
    )
    obj = classification.obj
    saved_group_ids = sa.select(Source.group_id).where(
        Source.obj_id == obj.id, Source.active.is_(True)
    )
    group_ids = tns_report_group_ids(classification, saved_group_ids)

    stmt = (
        SharingServiceGroup.select(author)
        .options(selectinload(SharingServiceGroup.sharing_service))
        .join(
            SharingServiceGroupAutoPublisher,
            SharingServiceGroup.id
            == SharingServiceGroupAutoPublisher.sharing_service_group_id,
        )
        .where(
            SharingServiceGroup.group_id.in_(group_ids),
            SharingServiceGroup.auto_share_classifications_to_tns.is_(True),
            # the queue only reports a source saved to one of these groups
            SharingServiceGroup.group_id.in_(saved_group_ids),
            SharingServiceGroupAutoPublisher.group_user_id.in_(
                sa.select(GroupUser.id).where(
                    GroupUser.user_id == author.id,
                    GroupUser.group_id.in_(group_ids),
                )
            ),
        )
    )
    if author.is_bot:
        stmt = stmt.where(SharingServiceGroup.auto_sharing_allow_bots.is_(True))

    result = await session.scalars(stmt)
    sharing_service_group = next(
        (
            group
            for group in result.unique().all()
            if group.sharing_service.enable_sharing_with_tns
        ),
        None,
    )
    if sharing_service_group is None:
        return False
    sharing_service = sharing_service_group.sharing_service
    error = await classification_report_error(session, obj)
    if error is not None:
        log(f"Not queuing a TNS classification report for {obj.id}: {error}")
        return False
    # One report per object, whichever service filed it.
    existing = (
        await session.scalars(
            sa.select(SharingServiceSubmission).where(
                SharingServiceSubmission.obj_id == obj.id,
                SharingServiceSubmission.tns_report_type == "classification_report",
                sa.or_(
                    SharingServiceSubmission.tns_status.in_(["pending", "processing"]),
                    SharingServiceSubmission.tns_status.like("submitted%"),
                    SharingServiceSubmission.tns_status.like("complete%"),
                ),
            )
        )
    ).all()
    pending = next(
        (s for s in existing if s.tns_status == "pending" and s.auto_submission),
        None,
    )
    reported_ids = [s.tns_report_classification_id for s in existing]
    reported = {
        row.id: row
        for row in await session.execute(
            sa.select(
                Classification.id,
                Classification.classification,
                User.is_bot,
                Taxonomy.hierarchy,
            )
            .join(User, User.id == Classification.author_id)
            .join(Taxonomy, Taxonomy.id == Classification.taxonomy_id)
            .where(Classification.id.in_(reported_ids))
        )
    }
    tns_type = tns_classification_id(classification.classification)
    if author.is_bot:
        for submission in existing:
            reported_classification = reported.get(
                submission.tns_report_classification_id
            )
            if reported_classification is None or reported_classification.is_bot:
                continue
            if submission is not pending or agrees_with_bot(
                reported_classification.classification,
                reported_classification.hierarchy,
                classification.classification,
            ):
                return False
    if pending is not None:
        # Repoint rather than skip: MultipleClassificationsForm posts a
        # parent class before its child, and the child is the one to report.
        repoint = {
            "tns_report_classification_id": classification.id,
            "user_id": author.id,
        }
        if author.is_bot:
            repoint["tns_send_after"] = utcnow_naive()
        repointed = await session.execute(
            sa.update(SharingServiceSubmission)
            .where(
                SharingServiceSubmission.id == pending.id,
                SharingServiceSubmission.tns_status == "pending",
                SharingServiceSubmission.tns_payload.is_(None),
            )
            .values(**repoint)
        )
        await session.commit()
        if repointed.rowcount:
            log(
                f"Repointed the pending TNS classification report for "
                f"{obj.id} at classification {classification.id}"
            )
            return True
    # A sent report blocks another of the same TNS type. One with no pinned
    # classification reported whichever was newest, so it blocks any.
    if None in reported_ids:
        return False
    if tns_type in {tns_classification_id(r.classification) for r in reported.values()}:
        return False
    if author.is_bot:
        by_person = (
            await session.execute(
                sa.select(
                    Classification.id,
                    Classification.classification,
                    Taxonomy.hierarchy,
                )
                .join(User, User.id == Classification.author_id)
                .join(Taxonomy, Taxonomy.id == Classification.taxonomy_id)
                .where(
                    Classification.obj_id == obj.id,
                    Classification.ml.is_(False),
                    sa.or_(
                        Classification.probability.is_(None),
                        Classification.probability > 0,
                    ),
                    User.is_bot.is_(False),
                )
                .order_by(Classification.created_at.desc())
                .limit(1)
            )
        ).first()
        if (
            by_person is not None
            and agrees_with_bot(
                by_person.classification,
                by_person.hierarchy,
                classification.classification,
            )
            and await auto_classification_publishing_async(session, by_person.id)
        ):
            return True
    spectrum = await session.scalar(
        Spectrum.select(author)
        .options(
            selectinload(Spectrum.pis),
            selectinload(Spectrum.observers),
            selectinload(Spectrum.reducers),
            selectinload(Spectrum.instrument),
        )
        .where(Spectrum.obj_id == obj.id)
        .order_by(
            (Spectrum.type == "source").desc(),
            Spectrum.observed_at.desc(),
            Spectrum.created_at.desc(),
        )
        .limit(1)
    )
    blocker = "no spectrum" if spectrum is None else auto_report_blocker(spectrum, obj)
    if blocker is not None:
        log(f"Not queuing a TNS classification report for {obj.id}: {blocker}")
        return False
    session.add(
        SharingServiceSubmission(
            sharing_service_id=sharing_service.id,
            obj_id=obj.id,
            user_id=author.id,
            auto_submission=True,
            publish_to_tns=True,
            tns_report_type="classification_report",
            tns_report_classification_id=classification.id,
            tns_report_spectrum_id=spectrum.id,
            tns_send_after=utcnow_naive()
            + timedelta(
                hours=0
                if author.is_bot
                else sharing_service_group.auto_share_classifications_delay_hours
            ),
            tns_status="pending",
        )
    )
    await session.commit()
    log(
        f"Queued a TNS classification report for {obj.id} with sharing "
        f"service {sharing_service.id} (auto submission)"
    )
    return True


def destinations_not_withheld(obj, publish_to):
    """Remove from ``publish_to`` the destinations this object is held back from.

    In place, because callers share one ``publish_to`` across their group loop
    so each destination is queued only once.

    Automatic sharing drops a withheld destination silently: nobody is watching
    an automatic share, so the quiet path is the safe one. The manual path
    refuses instead, since there a person is asking and can be told why.
    """
    if getattr(obj, "withhold_from_tns", False) and "TNS" in publish_to:
        publish_to.remove("TNS")


def auto_source_publishing(session, saver, group_id, obj, publish_to):
    """Check for every auto publishing procedure for a source that is saved to a group.

    Parameters
    ----------
    session : Session
        Database session
    saver : User
        The user who saved the source
    group_id : int
        The ID of the group to which the source is saved
    obj : Obj
        The source object to check for auto-publishing
    publish_to : list of str
        The procedures to check for auto-publishing (e.g., ["TNS", "Hermes", "TROVE", "Public page"])
    """
    tns, hermes, trove = "TNS", "Hermes", "TROVE"
    destinations_not_withheld(obj, publish_to)
    if tns in publish_to or hermes in publish_to or trove in publish_to:
        # Check if group auto publish is enabled to an external service and a user is auto publisher
        stmt = (
            SharingServiceGroup.select(saver)
            .join(
                SharingServiceGroupAutoPublisher,
                SharingServiceGroup.id
                == SharingServiceGroupAutoPublisher.sharing_service_group_id,
            )
            .where(
                SharingServiceGroup.group_id == group_id,
                sa.or_(
                    SharingServiceGroup.auto_share_to_tns,
                    SharingServiceGroup.auto_share_to_hermes,
                    SharingServiceGroup.auto_share_to_trove,
                ),
                SharingServiceGroupAutoPublisher.group_user_id.in_(
                    sa.select(GroupUser.id).where(
                        GroupUser.user_id == saver.id,
                        GroupUser.group_id == group_id,
                    )
                ),
            )
        )
        if saver.is_bot:
            stmt = stmt.where(SharingServiceGroup.auto_sharing_allow_bots.is_(True))
        groups_with_auto_publisher = session.scalars(stmt).all()
        if groups_with_auto_publisher:
            external_services = {}
            # Determine which external services (TNS, Hermes, TROVE) can be auto-published
            # and the corresponding sharing service id
            for group in groups_with_auto_publisher:
                sharing_service = group.sharing_service
                for service, enabled, auto_share in (
                    (
                        tns,
                        sharing_service.enable_sharing_with_tns,
                        group.auto_share_to_tns,
                    ),
                    (
                        hermes,
                        sharing_service.enable_sharing_with_hermes,
                        group.auto_share_to_hermes,
                    ),
                    (
                        trove,
                        sharing_service.enable_sharing_with_trove,
                        group.auto_share_to_trove,
                    ),
                ):
                    if (
                        not external_services.get(service)
                        and service in publish_to
                        and enabled
                        and auto_share
                        and not is_existing_submission_request(
                            session, obj, sharing_service.id, service
                        )
                    ):
                        external_services[service] = sharing_service.id
                        # Remove it from publish_to to avoid duplicate processing
                        publish_to.remove(service)
                if len(external_services) == 3:
                    break

            if external_services:
                # Merge the services that use the same sharing service
                merged = {}
                for service, sharing_service_id in external_services.items():
                    merged.setdefault(sharing_service_id, []).append(service)

                # Create submission requests
                for sharing_service_id, services in merged.items():
                    service_name = "/".join(services)
                    submission_request = SharingServiceSubmission(
                        sharing_service_id=sharing_service_id,
                        obj_id=obj.id,
                        user_id=saver.id,
                        auto_submission=True,
                        publish_to_tns=tns in services,
                        tns_status="pending" if tns in services else None,
                        publish_to_hermes=hermes in services,
                        hermes_status="pending" if hermes in services else None,
                        publish_to_trove=trove in services,
                        trove_status="pending" if trove in services else None,
                    )
                    session.add(submission_request)
                    session.commit()
                    log(
                        f"Added SharingServiceSubmission for obj_id {obj.id}, group {group_id}, sharing_service_id {sharing_service_id}, user_id {saver.id}, services {service_name}"
                    )
            else:
                log(
                    "No auto-sharing services associated with this group are selected to auto publish to TNS, Hermes or TROVE."
                )

    if "Public page" in publish_to:
        # if there is releases with auto_publish_enabled and one of the source groups,
        # a public page is published
        releases = session.scalars(
            sa.select(PublicRelease).where(
                PublicRelease.groups.any(id=group_id),
                PublicRelease.auto_publish_enabled,
            )
        ).all()
        if releases:
            from ..handlers.api.public_pages.public_source_page import (
                async_post_public_source_page,
            )

            dict_obj = obj.to_dict()
            dict_obj["thumbnails"] = [
                thumbnail.to_dict()
                for thumbnail in session.scalars(
                    sa.select(Thumbnail).where(Thumbnail.obj_id == obj.id)
                ).all()
            ]
            for release in releases:
                run_async(
                    async_post_public_source_page,
                    options=release.options,
                    source=dict_obj,
                    release=release,
                    user_id=saver.id,
                )


# --- Async variants of selected data_access helpers ------------------------
# These mirror the sync helpers above; sync callers (source.py,
# sharing_service/*) continue to use the originals. Add more parallel
# *_async versions as additional handlers are migrated to async.


async def check_access_to_sharing_service_async(session, user, sharing_service_id):
    """Async equivalent of `check_access_to_sharing_service`."""
    sharing_service = await session.scalar(
        SharingService.select(user).where(SharingService.id == sharing_service_id)
    )
    if sharing_service is None:
        raise ValueError(
            f"No sharing service with ID {sharing_service_id}, or inaccessible"
        )
    return sharing_service


async def process_instrument_ids_async(
    session, user, instrument_ids, accessible_instrument_ids=None
):
    """Async equivalent of `process_instrument_ids`."""
    if instrument_ids:
        instrument_ids = get_list_typed(
            instrument_ids,
            int,
            "instrument_ids must be a comma-separated list of integers",
        )
        if accessible_instrument_ids:
            instrument_ids = list(set(instrument_ids) & set(accessible_instrument_ids))
        else:
            instrument_ids = list(set(instrument_ids))
        result = await session.scalars(
            Instrument.select(user).where(Instrument.id.in_(instrument_ids))
        )
        instruments = result.all()
        if len(instruments) != len(instrument_ids):
            raise ValueError(f"One or more instruments not found: {instrument_ids}")
        for instrument in instruments:
            if tns_instrument_id(instrument) == TNS_OTHER_INSTRUMENT_ID:
                raise ValueError(
                    f"Instrument {instrument.name} not supported for sharing"
                )
        return instruments
    return None


async def process_stream_ids_async(
    session, user, stream_ids, accessible_stream_ids=None
):
    """Async equivalent of `process_stream_ids`."""
    if stream_ids:
        stream_ids = get_list_typed(
            stream_ids, int, "stream_ids must be a comma-separated list of integers"
        )
        if accessible_stream_ids is not None:
            stream_ids = list(set(stream_ids) & set(accessible_stream_ids))
        else:
            stream_ids = list(set(stream_ids))
        result = await session.scalars(
            Stream.select(user).where(Stream.id.in_(stream_ids))
        )
        streams = result.all()
        if len(streams) != len(stream_ids):
            raise ValueError(f"One or more streams not found: {stream_ids}")
        return streams
    return None


async def is_existing_submission_request_async(
    session, obj, sharing_service_id, service, is_bot=False, tns_report_type="at_report"
):
    """Async equivalent of `is_existing_submission_request`."""
    if service not in ["TNS", "Hermes", "TROVE"]:
        raise ValueError("Invalid service name. Must be 'TNS', 'Hermes' or 'TROVE'.")
    if service == "TNS":
        service_status = SharingServiceSubmission.tns_status
    elif service == "TROVE":
        service_status = SharingServiceSubmission.trove_status
    else:
        service_status = SharingServiceSubmission.hermes_status

    stmt = SharingServiceSubmission.select(session.user_or_token).where(
        SharingServiceSubmission.obj_id == obj.id,
        SharingServiceSubmission.sharing_service_id == sharing_service_id,
        sa.or_(
            service_status == "pending",
            service_status == "processing",
            service_status.like("submitted%"),
            service_status.like("complete%"),
        ),
    )
    if service == "TNS":
        stmt = stmt.where(SharingServiceSubmission.tns_report_type == tns_report_type)
    if is_bot:
        stmt = stmt.where(SharingServiceGroup.auto_sharing_allow_bots.is_(True))
    return await session.scalar(stmt)


async def any_group_auto_publishes(session, group_ids):
    """Cheap pre-check: could `auto_source_publishing_async` publish anything
    for any of these groups?

    Most instances have no auto-publishing configured, yet
    `auto_source_publishing_async` issues two queries *per group* to find out.
    This collapses that to a single EXISTS round-trip so callers can skip the
    per-group loop entirely when nothing is configured. The conditions here are
    a deliberate superset of the loop's (they ignore the saver/auto-publisher
    and bot checks), so a True result never wrongly skips a real publish.
    """
    if not group_ids:
        return False
    return bool(
        await session.scalar(
            sa.select(
                sa.or_(
                    sa.exists().where(
                        SharingServiceGroup.group_id.in_(group_ids),
                        sa.or_(
                            SharingServiceGroup.auto_share_to_tns,
                            SharingServiceGroup.auto_share_to_hermes,
                            SharingServiceGroup.auto_share_to_trove,
                        ),
                    ),
                    sa.exists().where(
                        PublicRelease.auto_publish_enabled,
                        PublicRelease.groups.any(Group.id.in_(group_ids)),
                    ),
                )
            )
        )
    )


async def auto_source_publishing_async(session, saver, group_id, obj, publish_to):
    """Async equivalent of `auto_source_publishing`."""
    tns, hermes, trove = "TNS", "Hermes", "TROVE"
    destinations_not_withheld(obj, publish_to)
    if tns in publish_to or hermes in publish_to or trove in publish_to:
        stmt = (
            SharingServiceGroup.select(saver)
            .options(selectinload(SharingServiceGroup.sharing_service))
            .join(
                SharingServiceGroupAutoPublisher,
                SharingServiceGroup.id
                == SharingServiceGroupAutoPublisher.sharing_service_group_id,
            )
            .where(
                SharingServiceGroup.group_id == group_id,
                sa.or_(
                    SharingServiceGroup.auto_share_to_tns,
                    SharingServiceGroup.auto_share_to_hermes,
                    SharingServiceGroup.auto_share_to_trove,
                ),
                SharingServiceGroupAutoPublisher.group_user_id.in_(
                    sa.select(GroupUser.id).where(
                        GroupUser.user_id == saver.id,
                        GroupUser.group_id == group_id,
                    )
                ),
            )
        )
        if saver.is_bot:
            stmt = stmt.where(SharingServiceGroup.auto_sharing_allow_bots.is_(True))
        result = await session.scalars(stmt)
        groups_with_auto_publisher = result.all()
        if groups_with_auto_publisher:
            external_services = {}
            for group in groups_with_auto_publisher:
                sharing_service = group.sharing_service
                for service, enabled, auto_share in (
                    (
                        tns,
                        sharing_service.enable_sharing_with_tns,
                        group.auto_share_to_tns,
                    ),
                    (
                        hermes,
                        sharing_service.enable_sharing_with_hermes,
                        group.auto_share_to_hermes,
                    ),
                    (
                        trove,
                        sharing_service.enable_sharing_with_trove,
                        group.auto_share_to_trove,
                    ),
                ):
                    if (
                        not external_services.get(service)
                        and service in publish_to
                        and enabled
                        and auto_share
                        and not await is_existing_submission_request_async(
                            session, obj, sharing_service.id, service
                        )
                    ):
                        external_services[service] = sharing_service.id
                        publish_to.remove(service)
                if len(external_services) == 3:
                    break

            if external_services:
                merged = {}
                for service, sharing_service_id in external_services.items():
                    merged.setdefault(sharing_service_id, []).append(service)

                for sharing_service_id, services in merged.items():
                    service_name = "/".join(services)
                    submission_request = SharingServiceSubmission(
                        sharing_service_id=sharing_service_id,
                        obj_id=obj.id,
                        user_id=saver.id,
                        auto_submission=True,
                        publish_to_tns=tns in services,
                        tns_status="pending" if tns in services else None,
                        publish_to_hermes=hermes in services,
                        hermes_status="pending" if hermes in services else None,
                        publish_to_trove=trove in services,
                        trove_status="pending" if trove in services else None,
                    )
                    session.add(submission_request)
                    await session.commit()
                    log(
                        f"Added SharingServiceSubmission for obj_id {obj.id}, group {group_id}, sharing_service_id {sharing_service_id}, user_id {saver.id}, services {service_name}"
                    )
            else:
                log(
                    "No auto-sharing services associated with this group are selected to auto publish to TNS, Hermes or TROVE."
                )

    if "Public page" in publish_to:
        releases_result = await session.scalars(
            sa.select(PublicRelease).where(
                PublicRelease.groups.any(id=group_id),
                PublicRelease.auto_publish_enabled,
            )
        )
        releases = releases_result.all()
        if releases:
            from ..handlers.api.public_pages.public_source_page import (
                async_post_public_source_page,
            )

            dict_obj = obj.to_dict()
            thumbnails_result = await session.scalars(
                sa.select(Thumbnail).where(Thumbnail.obj_id == obj.id)
            )
            dict_obj["thumbnails"] = [
                thumbnail.to_dict() for thumbnail in thumbnails_result.all()
            ]
            for release in releases:
                run_async(
                    async_post_public_source_page,
                    options=release.options,
                    source=dict_obj,
                    release=release,
                    user_id=saver.id,
                )


async def team_scoped_group_ids(session, user_or_token, team_id, accessible_group_ids):
    """Resolve a home-page ``teamID`` view filter to a list of group ids.

    A view filter, never a permission: the team's groups are intersected with
    ``accessible_group_ids`` so it can only narrow what a widget shows. Returns
    None when ``team_id`` is None (no scoping). Raises ValueError on a missing or
    inaccessible team id (handlers should surface it via ``self.error``).
    """
    if team_id is None:
        return None
    try:
        team_id = int(team_id)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid teamID: {team_id}")
    team = await session.scalar(
        Team.select(user_or_token)
        .options(selectinload(Team.groups))
        .where(Team.id == team_id)
    )
    if team is None:
        raise ValueError(f"Cannot find Team with id {team_id}")
    accessible = set(accessible_group_ids)
    return [g.id for g in team.groups if g.id in accessible]


async def accessible_group_ids_async(user_or_token, session):
    """Async equivalent of the ``User.accessible_groups`` / ``Token.accessible_groups``
    lazy property. For system admins, returns every group ID; otherwise returns
    the group IDs the user is a direct member of. Works against an async
    session and does not touch lazy ORM relationships.

    Parameters
    ----------
    user_or_token : ``User`` or ``Token``
        The request's auth principal (handler ``self.current_user``).
    session : ``sqlalchemy.ext.asyncio.AsyncSession``
    """
    # Token-auth requests should see the token owner's groups.
    target_user_id = (
        user_or_token.created_by_id
        if isinstance(user_or_token, Token)
        else user_or_token.id
    )

    direct = sa.select(UserACL.acl_id).where(UserACL.user_id == target_user_id)
    via_role = (
        sa.select(RoleACL.acl_id)
        .join(UserRole, UserRole.role_id == RoleACL.role_id)
        .where(UserRole.user_id == target_user_id)
    )
    combined = sa.union(direct, via_role).subquery()
    is_sysadmin = await session.scalar(
        sa.select(sa.func.count())
        .select_from(combined)
        .where(combined.c.acl_id == "System admin")
    )
    if is_sysadmin:
        result = await session.scalars(sa.select(Group.id))
    else:
        result = await session.scalars(
            sa.select(Group.id)
            .join(GroupUser, GroupUser.group_id == Group.id)
            .where(GroupUser.user_id == target_user_id)
        )
    return list(result.all())


async def accessible_group_and_filter_ids(session, user, group_ids, filter_ids):
    """Async equivalent of ``accessible_group_and_filter_ids``. Resolves the
    user's accessible group IDs without touching the lazy
    ``user.accessible_groups`` property.
    """
    from .parse import get_list_typed

    user_accessible_group_ids = await accessible_group_ids_async(user, session)

    if isinstance(group_ids, str):
        group_ids = get_list_typed(
            group_ids,
            int,
            error_msg="Invalid groupIDs value -- select at least one group",
        )
        filters_result = await session.scalars(
            Filter.select(user).where(Filter.group_id.in_(group_ids))
        )
        filter_ids = [f.id for f in filters_result.all()]
    elif isinstance(filter_ids, str):
        filter_ids = get_list_typed(
            filter_ids,
            int,
            error_msg="Invalid filterIDs value -- select at least one filter",
        )
        filters_result = await session.scalars(
            Filter.select(user).where(Filter.id.in_(filter_ids))
        )
        filters = filters_result.all()
        filter_ids = [f.id for f in filters]
        group_ids = [f.group_id for f in filters]
    else:
        group_ids = user_accessible_group_ids
        filters_result = await session.scalars(
            Filter.select(user, columns=[Filter.id]).where(
                Filter.group_id.in_(user_accessible_group_ids)
            )
        )
        filter_ids = list(filters_result.all())
    return group_ids, filter_ids
