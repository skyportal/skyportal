import json
import re
import time

import requests
import sqlalchemy as sa
from astropy.time import Time

from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.log import make_log
from skyportal.handlers.api.photometry import serialize
from skyportal.models import (
    Instrument,
    Obj,
    SpectrumObserver,
    SpectrumPI,
    SpectrumReducer,
    Stream,
)
from skyportal.utils.http import serialize_requests_response
from skyportal.utils.parse import is_null
from skyportal.utils.survey import (
    SPACE_BASED_ID_PATTERNS,
    SPACE_BASED_MATCH_RADIUS_ARCSEC,
)
from skyportal.utils.tns import (
    SNCOSMO_TO_TNSFILTER,
    SURVEYS,
    TNS_OTHER_FILTER_ID,
    TNS_URL,
    auto_report_blocker,
    get_IAUname,
    get_internal_names,
    get_tns_headers,
    get_tns_object_id_and_data_source_id,
    get_tns_url,
    tns_classification_id,
    tns_instrument_id,
    tns_instrument_id_for_name,
    tns_spectrum_type_id,
)

env, cfg = load_env()

log = make_log("tns_submission_utils")


# Custom exception to catch sharing issues we want to notify as warnings
class TNSWarning(Exception):
    pass


def apply_existing_tns_report_rules(
    sharing_service, submission_request, internal_name=None
):
    """Apply the rules for existing TNS reports to the submission request.

    Parameters
    ----------
    sharing_service : `~skyportal.models.SharingService`
        The sharing service to use for the submission.
    submission_request : `~skyportal.models.SharingServiceSubmission`
        The submission request.
    internal_name : str, optional
        The TNS internal name to use (possibly normalized from obj_id).
        If None, uses submission_request.obj_id.
    """
    # if the sharing service is set up to only report objects to TNS if they are not already there,
    # we check if an object is already on TNS (by name, or also by position for Roman and JWST)
    # and if it is, we skip the submission
    # otherwise, we submit as long as there are no reports with the same internal source name
    # (i.e. the same obj_id from the same survey)
    altdata = sharing_service.tns_altdata
    obj_id = submission_request.obj_id
    tns_internal_name = internal_name or obj_id
    tns_headers = get_tns_headers(
        sharing_service.tns_bot_id, sharing_service.tns_bot_name
    )

    # if the sharing service is in test mode, we skip the existing TNS report check
    if sharing_service.testing:
        log(f"Skipping existing TNS report check for {obj_id} in test mode.")
        return

    _, existing_tns_name = get_IAUname(
        altdata["api_key"], tns_headers, obj_id=tns_internal_name, closest=True
    )
    if existing_tns_name is None and any(
        re.match(pattern, obj_id) for pattern in SPACE_BASED_ID_PATTERNS
    ):
        _, existing_tns_name = get_IAUname(
            altdata["api_key"],
            tns_headers,
            ra=submission_request.obj.ra,
            dec=submission_request.obj.dec,
            radius=SPACE_BASED_MATCH_RADIUS_ARCSEC,
            closest=True,
        )
    if existing_tns_name is not None:
        if not sharing_service.publish_existing_tns_objects:
            raise TNSWarning(f"{obj_id} already posted to TNS as {existing_tns_name}.")
        else:
            # look if the object on TNS has already been reported by the same survey (same internal name, here being the obj_id)
            internal_names = get_internal_names(
                altdata["api_key"], tns_headers, tns_name=existing_tns_name
            )
            if len(internal_names) > 0 and tns_internal_name in internal_names:
                raise TNSWarning(
                    f"{obj_id} already posted to TNS with the same internal source name."
                )


def build_tns_report(
    submission_request,
    sharing_service,
    reporters,
    remarks,
    photometry,
    photometry_options,
    stream_ids,
    session,
    tns_internal_name,
    tns_data_source_id,
):
    """Build the AT report for a TNS submission.

    Parameters
    ----------
    submission_request : `~skyportal.models.SharingServiceSubmission`
        The submission request.
    sharing_service : `~skyportal.models.SharingService`
        The sharing service to use for the submission.
    reporters : str
        The reporters to use for the submission.
    remarks : str
        The remarks to use for the submission (optional)
    photometry : list of `~skyportal.models.Photometry`
        The photometry to submit.
    photometry_options : dict
        The photometry options to use.
    stream_ids : list of int
        The stream IDs that were used to query for the photometry.
    session : `~sqlalchemy.orm.Session`
        The database session to use.
    tns_internal_name : str
        The TNS internal name to use (possibly normalized from obj_id).
    tns_data_source_id : int
        The TNS discovery data source ID of the survey

    Returns
    -------
    at_report : dict
        The AT report to submit.
    """
    from skyportal.models import Obj

    obj_id = submission_request.obj_id
    archival = submission_request.archival
    archival_comment = submission_request.archival_comment

    # An instrument's own tns_id wins over the name mapping, so the id each
    # point carries is resolved to its instrument before the report is built.
    tns_ids = {
        instrument.id: tns_instrument_id(instrument)
        for instrument in session.scalars(
            sa.select(Instrument).where(
                Instrument.id.in_({p["instrument_id"] for p in photometry})
            )
        )
    }

    def instrument_value(phot):
        if phot["instrument_id"] in tns_ids:
            return tns_ids[phot["instrument_id"]]
        return tns_instrument_id_for_name(phot["instrument_name"])

    def filter_fields(phot):
        value = SNCOSMO_TO_TNSFILTER[phot["filter"]]
        if value != TNS_OTHER_FILTER_ID:
            return {"filter_value": value}
        # TNS asks for the name of an "Other" filter in the comments
        return {"filter_value": value, "comments": f"filter={phot['filter'].upper()}"}

    # non detections are those with mag=None
    detections, non_detections = [], []

    for phot in photometry:
        if is_null(phot["mag"]):
            non_detections.append(phot)
        else:
            detections.append(phot)

    # sort each by mjd ascending and filter out non-detections that are after the first detection
    detections.sort(key=lambda k: k["mjd"])
    first = detections[0]
    time_first = first["mjd"]
    non_detections = sorted(
        (p for p in non_detections if p["mjd"] < time_first),
        key=lambda p: p["mjd"],
    )

    phot_first = {
        "obsdate": Time(time_first, format="mjd").jd,
        "flux": first["mag"],
        "flux_error": first["magerr"],
        "flux_units": "1",
        **filter_fields(first),
        "instrument_value": instrument_value(first),
    }
    phot_last = None
    if len(detections) > 1:
        last = detections[-1]
        phot_last = {
            "obsdate": Time(last["mjd"], format="mjd").jd,
            "flux": last["mag"],
            "flux_error": last["magerr"],
            "flux_units": "1",
            **filter_fields(last),
            "instrument_value": instrument_value(last),
        }

    # Manage archival mode if there are no non-detections
    if (
        not non_detections
        and submission_request.auto_submission
        and photometry_options.get("auto_sharing_allow_archival")
    ):
        archival = True
        if stream_ids:
            stream_names = session.scalars(
                sa.select(Stream.name).where(Stream.id.in_(stream_ids))
            ).all()
            stream_names = list(set(stream_names))
            plural = "s" if len(stream_names) > 1 else ""
            archival_comment = f"No non-detections prior to first detection in {', '.join(stream_names)} alert stream{plural}"
        else:
            archival_comment = "No non-detections prior to first detection"

    if not non_detections and not archival:
        raise TNSWarning(
            f"{sharing_service.name} sharing service require at least one non-detection prior to the first detection, but none were found. Select Archival mode to submit to TNS without non-detections."
        )

    if archival:
        non_detection = {
            "archiveid": "0",
            "archival_remarks": archival_comment,
        }
    else:
        last_nd = non_detections[-1]
        non_detection = {
            "obsdate": Time(last_nd["mjd"], format="mjd").jd,
            "limiting_flux": last_nd["limiting_mag"],
            "flux_units": "1",
            **filter_fields(last_nd),
            "instrument_value": instrument_value(last_nd),
        }

    proprietary_period = {
        "proprietary_period_value": 0,
        "proprietary_period_units": "years",
    }

    obj = session.scalar(sa.select(Obj).where(Obj.id == obj_id))

    at_report = {
        "ra": {"value": obj.ra},
        "dec": {"value": obj.dec},
        "reporting_group_id": sharing_service.tns_reporting_group_id,
        "discovery_data_source_id": tns_data_source_id,
        "internal_name_format": {
            "prefix": phot_first["instrument_value"],
            "year_format": "YY",
            "postfix": "",
        },
        "internal_name": tns_internal_name,
        "reporter": reporters,
        "discovery_datetime": Time(time_first, format="mjd").datetime.strftime(
            "%Y-%m-%d %H:%M:%S.%f"
        ),
        "at_type": 1,  # allow other options?
        "proprietary_period_groups": [sharing_service.tns_reporting_group_id],
        "proprietary_period": proprietary_period,
        "non_detection": non_detection,
        "photometry": {"photometry_group": {"0": phot_first}},
    }

    if phot_last:
        at_report["photometry"]["photometry_group"]["1"] = phot_last

    if remarks and str(remarks).strip():
        at_report["remarks"] = remarks

    return {"at_report": {"0": at_report}}


def spectrum_ascii(spectrum):
    """The spectrum as the two- or three-column ASCII text TNS accepts."""
    errors = spectrum.errors
    rows = []
    for index, (wavelength, flux) in enumerate(
        zip(spectrum.wavelengths, spectrum.fluxes)
    ):
        if errors is not None and index < len(errors) and errors[index] is not None:
            rows.append(f"{wavelength:.4f} {flux:.6g} {errors[index]:.6g}")
        else:
            rows.append(f"{wavelength:.4f} {flux:.6g}")
    return "\n".join(rows) + "\n"


def upload_spectrum_to_tns(
    spectrum_name, spectrum_text, tns_bot_id, tns_bot_name, api_key, testing
):
    """Upload one ASCII spectrum to TNS and return the name TNS stored it under.

    Returns
    -------
    stored_name : str or None
        The name TNS stored the file under, or None in testing mode.
    """
    if testing:
        log(f"Testing mode, not uploading spectrum {spectrum_name} to TNS.")
        return None

    headers = get_tns_headers(tns_bot_id, tns_bot_name)
    response = requests.post(
        get_tns_url("file_upload"),
        headers=headers,
        data={"api_key": api_key},
        files=[("files[]", (spectrum_name, spectrum_text, "text/plain"))],
        timeout=30,
    )
    if response.status_code != 200:
        raise ValueError(
            f"Failed to upload spectrum {spectrum_name} to TNS: "
            f"{response.status_code} {response.content}"
        )

    uploaded = response.json().get("data") or []
    if isinstance(uploaded, str):
        uploaded = [uploaded]
    if not uploaded:
        raise ValueError(
            f"TNS accepted the upload of {spectrum_name} but named no stored file."
        )
    return uploaded[0]


def _credited(external, people, default=None):
    """Who to credit: a free-text name, else the linked users, else a default."""
    if external:
        return external
    # skip a linked user with no name; usernames are never published to TNS
    names = (
        f"{person.first_name or ''} {person.last_name or ''}".strip()
        for person in (people or [])
    )
    return ", ".join(name for name in names if name) or (default or "")


def _robotic_observer(spectrum):
    robot = getattr(spectrum.instrument, "default_observer", None)
    request = getattr(spectrum, "followup_request", None)
    requester = _credited(None, [request.requester]) if robot and request else ""
    return ", ".join(name for name in (requester, robot) if name)


def build_tns_classification_report(
    iau_name,
    classification,
    classifiers,
    spectrum,
    stored_spectrum_name,
    sharing_service,
    redshift=None,
    remarks=None,
    spectrum_remarks=None,
    external_observer=None,
    external_reducer=None,
):
    """Build the classification report for a TNS submission.

    Parameters
    ----------
    iau_name : str
        The object's IAU name without its prefix (e.g. "2023abc").
    classification : str
        The classification name, as the taxonomy spells it.
    classifiers : str
        The classifier string credited on the report.
    spectrum : `~skyportal.models.Spectrum`
        The spectrum the classification rests on.
    stored_spectrum_name : str
        The name TNS stored the uploaded spectrum under.
    sharing_service : `~skyportal.models.SharingService`
        The sharing service the report is filed by.
    redshift : float, optional
        The redshift to report.
    remarks : str, optional
        Remarks on the classification.
    spectrum_remarks : str, optional
        Remarks on the spectrum.

    Returns
    -------
    dict
        The classification report to submit.
    """
    objtypeid = tns_classification_id(classification)
    if objtypeid is None:
        raise ValueError(
            f"Classification {classification!r} has no TNS object type id; "
            "add it to TNS_CLASSIFICATION_IDS to report this class."
        )

    instrument_id = tns_instrument_id(spectrum.instrument)

    altdata = spectrum.altdata or {}
    exptime = altdata.get("EXPTIME", altdata.get("exptime", ""))
    # FITS header cards are stored as {"value": ..., "comment": ...}
    if isinstance(exptime, dict):
        exptime = exptime.get("value", "")
    spectrum_entry = {
        "obsdate": spectrum.observed_at.strftime("%Y-%m-%d %H:%M:%S"),
        "instrumentid": instrument_id,
        "exptime": exptime,
        # TNS refuses a classification report with no observer, and a robotic
        # instrument's spectra name none, so the instrument's own default is
        # the last word before the field would go out empty.
        "observer": _credited(
            external_observer, spectrum.observers, _robotic_observer(spectrum)
        ),
        "reducer": _credited(external_reducer, spectrum.reducers),
        "spectypeid": tns_spectrum_type_id(spectrum.type),
        "ascii_file": stored_spectrum_name,
        "fits_file": "",
        "remarks": spectrum_remarks or "",
    }

    report = {
        "name": iau_name,
        "classifier": classifiers,
        "objtypeid": objtypeid,
        "redshift": redshift if redshift is not None else "",
        "groupid": sharing_service.tns_reporting_group_id,
        "remarks": remarks or "",
        "spectra": {"spectra-group": {"0": spectrum_entry}},
    }

    return {"classification_report": {"0": report}}


def split_authors(authors):
    return [a.strip() for a in re.split(r",(?![^()]*\))", authors or "") if a.strip()]


def author_label(user):
    affiliations = sorted(
        a.strip()[0].upper() + a.strip()[1:]
        for a in user.affiliations or []
        if a and a.strip()
    )
    name = f"{user.first_name} {user.last_name}"
    return f"{name} ({', '.join(affiliations)})" if affiliations else name


def spectrum_authors(session, spectrum):
    authors = split_authors(spectrum.instrument.tns_classification_authors)
    for role, external, users in (
        (SpectrumPI, SpectrumPI.external_pi, spectrum.pis),
        (SpectrumObserver, SpectrumObserver.external_observer, spectrum.observers),
        (SpectrumReducer, SpectrumReducer.external_reducer, spectrum.reducers),
    ):
        name = session.scalar(
            sa.select(external).where(role.spectr_id == spectrum.id, external != "")
        )
        authors += (
            split_authors(name)
            if name
            else [
                author_label(user)
                for user in users
                if not user.is_bot and user.first_name and user.last_name
            ]
        )
    return authors


def strip_iau_prefix(tns_name):
    """The bare IAU name TNS reports expect, e.g. "SN 2026abc" -> "2026abc"."""
    return str(tns_name or "").replace("AT", "").replace("SN", "").strip()


def pick_classification(session, user, obj_id, classification_id=None):
    """The classification to report, chosen or else the latest human one.

    A chosen classification still has to belong to this object and be one the
    requester can read, so a stale id reports nothing rather than reporting
    somebody else's object.
    """
    from skyportal.models import Classification

    query = Classification.select(user).where(Classification.obj_id == obj_id)
    if classification_id is not None:
        return session.scalars(
            query.where(Classification.id == classification_id)
        ).first()
    return session.scalars(
        query.where(
            Classification.ml.is_(False),
            sa.or_(
                Classification.probability.is_(None),
                Classification.probability > 0,
            ),
        ).order_by(Classification.created_at.desc())
    ).first()


def pick_spectrum(session, user, obj_id, spectrum_id=None):
    """The spectrum to report against, chosen or else the latest one.

    Falling back, a source spectrum beats a host one of the same night, since
    the classification is of the source.
    """
    from skyportal.models import Spectrum

    query = Spectrum.select(user).where(Spectrum.obj_id == obj_id)
    if spectrum_id is not None:
        return session.scalars(query.where(Spectrum.id == spectrum_id)).first()
    return session.scalars(
        query.order_by(
            (Spectrum.type == "source").desc(),
            Spectrum.observed_at.desc(),
            Spectrum.created_at.desc(),
        )
    ).first()


def prepare_tns_classification_report(
    submission_request, sharing_service, reporters, remarks, session
):
    """Resolve what to classify, upload its spectrum, and build the report.

    Returns
    -------
    dict
        The classification report to send.
    """
    from skyportal.models import (
        Obj,
        SpectrumObserver,
        SpectrumReducer,
        User,
    )

    obj_id = submission_request.obj_id
    user = session.scalar(sa.select(User).where(User.id == submission_request.user_id))
    obj = session.scalar(sa.select(Obj).where(Obj.id == obj_id))
    if obj is None:
        raise ValueError(f"Object {obj_id} not found.")

    iau_name = strip_iau_prefix(obj.tns_name)
    if not iau_name:
        raise TNSWarning(
            f"{obj_id} has no IAU name on TNS, so there is nothing to classify; "
            "report it as a discovery first."
        )

    chosen_classification = submission_request.tns_report_classification_id
    if submission_request.auto_submission and chosen_classification is None:
        raise TNSWarning(
            f"The classification this automatic report on {obj_id} was queued "
            "for has been deleted."
        )
    classification = pick_classification(session, user, obj_id, chosen_classification)
    if classification is None:
        raise TNSWarning(
            f"Classification {chosen_classification} is not one of {obj_id}'s, "
            "or is no longer readable."
            if chosen_classification is not None
            else f"{obj_id} has no classification to report."
        )

    chosen_spectrum = submission_request.tns_report_spectrum_id
    spectrum = pick_spectrum(session, user, obj_id, chosen_spectrum)
    if spectrum is None:
        raise TNSWarning(
            f"Spectrum {chosen_spectrum} is not one of {obj_id}'s, or is no "
            "longer readable."
            if chosen_spectrum is not None
            else f"{obj_id} has no spectrum, and TNS will not take a "
            "classification without one."
        )
    if submission_request.auto_submission:
        blocker = auto_report_blocker(spectrum, obj)
        if blocker is not None:
            raise TNSWarning(f"Not reporting {obj_id} automatically to TNS: {blocker}.")

    external_observer = session.scalar(
        sa.select(SpectrumObserver.external_observer).where(
            SpectrumObserver.spectr_id == spectrum.id,
            SpectrumObserver.external_observer.isnot(None),
        )
    )
    external_reducer = session.scalar(
        sa.select(SpectrumReducer.external_reducer).where(
            SpectrumReducer.spectr_id == spectrum.id,
            SpectrumReducer.external_reducer.isnot(None),
        )
    )

    stored_name = upload_spectrum_to_tns(
        f"{obj_id}_{spectrum.id}.ascii",
        spectrum_ascii(spectrum),
        sharing_service.tns_bot_id,
        sharing_service.tns_bot_name,
        sharing_service.tns_altdata["api_key"],
        sharing_service.testing,
    )

    return build_tns_classification_report(
        iau_name=iau_name,
        classification=classification.classification,
        classifiers=reporters,
        spectrum=spectrum,
        stored_spectrum_name=stored_name or "",
        sharing_service=sharing_service,
        redshift=None if obj.redshift_type == "photometric" else obj.redshift,
        remarks=remarks,
        external_observer=external_observer,
        external_reducer=external_reducer,
    )


def send_tns_report(
    obj_id, tns_bot_id, tns_bot_name, api_key, testing, sharing_service_id, report
):
    """Build and send an AT report to TNS.

    Takes plain values (not ORM objects) so the caller can release its DB
    connection before this slow, retrying HTTP call.

    Parameters
    ----------
    obj_id : str
        The object being reported.
    tns_bot_id, tns_bot_name, api_key : str
        TNS bot credentials from the sharing service.
    testing : bool
        Whether the sharing service is in testing mode (skip real submission).
    sharing_service_id : int
        The sharing service id, for logging.
    report : dict
        The AT report to send to TNS.

    Returns
    -------
    status : str
        The status of the submission.
    submission_id : str or None
        The submission ID if the submission was successful, otherwise None.
    serialized_response : str or None
        The serialized response from the TNS API if the submission was successful, otherwise None.
    """
    tns_headers = get_tns_headers(tns_bot_id, tns_bot_name)
    data = {
        "api_key": api_key,
        "data": json.dumps(report),
    }

    submission_id = None
    serialized_response = None

    if testing:
        log(
            f"Sharing service {sharing_service_id} is in testing mode, skipping TNS submission for {obj_id}."
        )
        return "Testing mode, not submitted", None, None

    # 24 * 10 seconds = 4 minutes of retries
    max_retries = 24
    retry_delay = 10
    r = None
    exceeded_rate_message = f"Exceeded TNS API rate limit when submitting {obj_id} with sharing service {sharing_service_id}"
    for attempt in range(max_retries):
        r = requests.post(get_tns_url("report"), headers=tns_headers, data=data)
        if r.status_code != 429:
            break  # If not rate-limited, exit the retry loop

        log(
            f"{exceeded_rate_message}, waiting {retry_delay} seconds before retrying..."
        )
        time.sleep(retry_delay)

    if r.status_code == 200:
        submission_id = r.json()["data"]["report_id"]
        log(
            f"Successfully submitted {obj_id} to TNS with request ID {submission_id} for sharing service {sharing_service_id}"
        )
        status = "submitted"
    elif r.status_code == 401:
        status = f"Error: Unauthorized to submit {obj_id} to TNS with sharing service {sharing_service_id}, credentials may be invalid"
    elif r.status_code == 429:
        status = f"Error: {exceeded_rate_message}, and exceeded number of retries ({max_retries})"
    else:
        status = f"Error: Failed to submit {obj_id} to TNS with sharing service {sharing_service_id}: {r.content}"

    if isinstance(r, requests.models.Response):
        # we store the request's TNS response in the database for bookkeeping and debugging
        serialized_response = serialize_requests_response(r)

    return status, submission_id, serialized_response


def submit_to_tns(
    submission_request,
    sharing_service,
    photometry,
    photometry_options,
    stream_ids,
    reporters,
    remarks,
    warning,
    session,
):
    notif_type = "info"
    # Snapshot ids up front: the flow push below also runs on early-error paths,
    # and these ORM attrs expire once we commit before the HTTP call.
    sharing_service_id = sharing_service.id
    user_id = submission_request.user_id
    try:
        if not TNS_URL:
            raise ValueError(
                "TNS URL is not configured. Please set 'app.tns.endpoint' in the configuration to use TNS submission."
            )

        obj_id = submission_request.obj_id
        # Checked at send time too: the hold may postdate a queued or retried request.
        obj = session.scalar(sa.select(Obj).where(Obj.id == obj_id))
        if obj is not None and obj.withhold_from_tns:
            raise TNSWarning(f"{obj_id} is withheld from TNS, not submitting.")
        tns_altdata = sharing_service.tns_altdata

        if not tns_altdata or "api_key" not in tns_altdata:
            raise ValueError(
                f"No TNS API key found for sharing service {sharing_service.id}."
            )

        if submission_request.tns_report_type == "classification_report":
            tns_report = prepare_tns_classification_report(
                submission_request, sharing_service, reporters, remarks, session
            )
        else:
            # Normalize the object ID to TNS-friendly format if a normalizer exists
            tns_internal_name, tns_data_source_id = (
                get_tns_object_id_and_data_source_id(obj_id, photometry)
            )
            if tns_internal_name is None:
                raise ValueError(
                    f"Object ID {obj_id} does not match the expected naming convention for any of the supported Surveys {SURVEYS.keys()}."
                )
            if tns_data_source_id is None:
                tns_data_source_id = sharing_service.tns_reporting_group_id

            apply_existing_tns_report_rules(
                sharing_service, submission_request, internal_name=tns_internal_name
            )

            archival = submission_request.archival
            archival_comment = submission_request.archival_comment
            if archival and not archival_comment:
                raise ValueError(
                    f"Archival submission requested for {obj_id} but no archival_comment provided."
                )

            photometry = [serialize(phot, "ab", "mag") for phot in photometry]
            tns_report = build_tns_report(
                submission_request,
                sharing_service,
                reporters,
                remarks,
                photometry,
                photometry_options,
                stream_ids,
                session,
                tns_internal_name,
                tns_data_source_id,
            )
        submission_request.tns_payload = json.dumps(tns_report)

        # Snapshot what the HTTP call needs, then commit so the DB connection is
        # released before the slow, retrying TNS submission (no idle-in-txn).
        tns_bot_id = sharing_service.tns_bot_id
        tns_bot_name = sharing_service.tns_bot_name
        api_key = sharing_service.tns_altdata["api_key"]
        testing = sharing_service.testing
        session.commit()

        # submit the report to TNS (no DB transaction open)
        status, submission_id, serialized_response = send_tns_report(
            obj_id,
            tns_bot_id,
            tns_bot_name,
            api_key,
            testing,
            sharing_service_id,
            tns_report,
        )
        submission_request.tns_submission_id = submission_id
        submission_request.tns_response = serialized_response

        notif_text = status
        if status in ["submitted", "Testing mode, not submitted"]:
            if status == "Testing mode, not submitted":
                notif_text = f"Successfully created TNS report for {obj_id} (testing mode, not submitted)."
            else:
                notif_text = f"Successfully submitted {obj_id} to TNS."
            if warning:
                status += f"(warning: {warning})"
                notif_text += f"(warning: {warning})"
    except TNSWarning as e:
        notif_type = "warning"
        notif_text = f"TNS warning: {e}"
        status = f"Error: {e}"
        log(str(e))

    except Exception as e:
        notif_type = "error"
        notif_text = f"TNS error: {e}"
        status = f"Error: {e}"
        log(str(e))

    try:
        flow = Flow()
        flow.push(
            "*",
            "skyportal/REFRESH_SHARING_SERVICE_SUBMISSIONS",
            payload={"sharing_service_id": sharing_service_id},
        )
        flow.push(
            user_id=user_id,
            action_type="baselayer/SHOW_NOTIFICATION",
            payload={
                "note": notif_text,
                "type": notif_type,
                "duration": 8000,
            },
        )
    except Exception:
        pass

    submission_request.tns_status = status
    session.commit()


def check_at_report(submission_id, sharing_service):
    """Check the status of a report submission to TNS, verifying that the submission was successful (or not).

    Parameters
    ----------
    submission_id : int
        The ID of the submission request to check on TNS.
    sharing_service : `~skyportal.models.SharingService`
        The sharing service to use for the check.

    Returns
    -------
    obj_name : str
        The TNS name of the object for which the report was submitted.
    response : dict
        The response from TNS, serialized as a dictionary.
    """
    obj_name = None
    r, response = get_tns_report_reply(submission_id, sharing_service)

    if r.status_code == 404:
        return None, response, "report not found"

    try:
        at_report = r.json().get("data", {}).get("feedback", {}).get("at_report", [])
    except Exception:
        raise ValueError("Could not find AT report in response.")

    if not at_report or not isinstance(at_report, list):
        raise ValueError("No AT report data found in response.")

    # An identical AT report (sender, RA\/DEC, discovery date) already exists.
    if "An identical AT report" in str(at_report):
        return None, response, None
    at_report = at_report[0]

    if r.status_code == 400:
        if at_report.get("reporting_groupid") and isinstance(
            at_report.get("reporting_groupid"), list
        ):
            return (
                None,
                response,
                f"Report could not be processed invalid reporting group ID ({at_report['reporting_groupid'][0].get('message')})",
            )
        else:
            return (
                None,
                response,
                f"Report could not be processed ({at_report.get('status_code')})",
            )

    try:
        # the at_report is a dict with keys 'status code' and 'at_rep'
        status_keys = set(at_report) - {"at_rep"}

        if not status_keys:
            raise ValueError("Report received but not yet processed.")

        if "100" in status_keys:
            # an object has been created along with the report
            obj_name = at_report["100"]["objname"]
            if obj_name is None:
                raise ValueError("Object created and report posted but no name found.")
        elif "101" in status_keys:
            # object already exists, no new object created but report processed
            obj_name = at_report["101"]["objname"]
            if obj_name is None:
                raise ValueError("Object found and report posted but no name found.")
    except Exception as e:
        log(f"Error checking report: {e}")
        raise ValueError(f"Error checking report: {e}")

    # for now catching errors from TNS is not implemented, so we just return None for the error
    return obj_name, response, None


def get_tns_report_reply(submission_id, sharing_service):
    data = {
        "api_key": sharing_service.tns_altdata["api_key"],
        "report_id": submission_id,
    }

    # 24 * 10 seconds = 4 minutes of retries
    max_retries = 24
    retry_delay = 10
    r = None
    for _ in range(max_retries):
        r = requests.post(
            get_tns_url("report_reply"),
            headers=get_tns_headers(
                sharing_service.tns_bot_id, sharing_service.tns_bot_name
            ),
            data=data,
        )
        if r.status_code != 429:
            break
        time.sleep(retry_delay)

    if r.status_code not in [200, 400, 404]:
        raise ValueError(f"Error checking report: {r.text}")

    try:
        response = serialize_requests_response(r)
    except Exception as e:
        raise ValueError(f"Error serializing response: {e}")

    return r, response


def check_classification_report(submission_id, sharing_service):
    r, response = get_tns_report_reply(submission_id, sharing_service)

    if r.status_code == 404:
        return None, response, "report not found"

    try:
        feedback = r.json()["data"]["feedback"]["classification_report"]
    except Exception:
        feedback = None

    if r.status_code != 200 or not feedback:
        return None, response, f"Classification report not accepted: {feedback}"

    return None, response, None


def review_tns_submission(
    channel,
    payload,
    facts=None,
    *,
    assistant_cfg=None,
    mode="advisory",
    use_agentic_reviewer=False,
    override_review=False,
    override_reason=None,
):
    """Run deterministic + optional agentic pre-flight review for a TNS report,
    TNS classification, or TNS AstroNote before outbound dispatch."""
    from skyportal.utils.publication_review import (
        evaluate_review_gate,
        review_publication,
    )

    if channel not in ("tns_report", "tns_classification", "astronote"):
        raise ValueError(
            f"Invalid TNS review channel {channel!r}; expected 'tns_report', "
            "'tns_classification', or 'astronote'."
        )

    eff_cfg = (
        assistant_cfg if assistant_cfg is not None else (cfg.get("app.assistant") or {})
    )
    review = review_publication(
        channel,
        payload,
        facts,
        assistant_cfg=eff_cfg,
        use_agentic_reviewer=bool(use_agentic_reviewer),
    )
    gate = evaluate_review_gate(
        review,
        mode=mode,
        override_review=override_review,
        override_reason=override_reason,
    )
    return {"review": review, "gate": gate}
