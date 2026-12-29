import itertools
import sys
import time
import traceback
import uuid
from datetime import timedelta
from threading import Thread

import requests
import sqlalchemy as sa
from sqlalchemy import and_, or_

from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.app.models import init_db, session_context_id
from baselayer.log import make_log
from skyportal.models import (
    DBSession,
    Obj,
    SharingService,
    SharingServiceCoauthor,
    SharingServiceSubmission,
    User,
)
from skyportal.utils.data_access import (
    get_publishable_source_and_photometry,
    validate_photometry_options,
)
from skyportal.utils.hermes_submission import submit_to_hermes
from skyportal.utils.mpc_submission import submit_identification, submit_to_mpc, wamo
from skyportal.utils.naive_datetime import utcnow_naive
from skyportal.utils.services import check_loaded
from skyportal.utils.tns_submission import (
    author_label,
    check_at_report,
    check_classification_report,
    pick_spectrum,
    spectrum_authors,
    submit_to_tns,
)
from skyportal.utils.trove_submission import submit_to_trove

env, cfg = load_env()

init_db(**cfg["database"])

log = make_log("sharing_service_queue")

# Defensive guardrail so a stuck query can't wedge a backend.
STATEMENT_TIMEOUT = "120s"

MPC_PROCESSING_TIME = timedelta(minutes=30)
MPC_MANUAL_QUEUE_TIME = timedelta(days=7)

tns_retrieval_microservice_url = (
    f"http://{cfg['hosts.tns_retrieval_queue']}:{cfg['ports.tns_retrieval_queue']}"
)


class SharingServicesWarning(Warning):
    pass


def build_reporters_and_remarks_string(
    submission_request, source, acknowledgments, session
):
    """Build the reporters string and remarks for sharing.

    Parameters
    ----------
    submission_request : `~skyportal.models.SharingServiceSubmission`
        The submission request.
    source : `~skyportal.models.Source`
        The source to submit.
    acknowledgments : str or None
        The acknowledgments to include in the reporters string. (optional)
    session : `~sqlalchemy.orm.Session`
        The database session to use.

    Returns
    -------
    reporters : str
        The reporters string.
    remarks : str
        The remarks string.
    warning : str
        Any warning (e.g., if the original source saver had no affiliation and was ignored).
    """
    sharing_service_id = submission_request.sharing_service_id
    user_id = submission_request.user_id
    obj_id = submission_request.obj_id
    remarks = []
    warning = None

    if submission_request.custom_publishing_string:
        reporters = submission_request.custom_publishing_string
    else:
        author_ids = []

        # Add source saver as first author if valid and different from submitter.
        # Not for a classification report: TNS lists these names as classifiers.
        if (
            submission_request.auto_submission
            and submission_request.tns_report_type != "classification_report"
            and source.saved_by_id is not None
            and source.saved_by_id != user_id
        ):
            source_saver = session.scalar(
                sa.select(User).where(User.id == source.saved_by_id)
            )
            if not source_saver.affiliations:
                warning = f"original source saver {source_saver.username} had no affiliation, ignored as the first author."
            elif source_saver.is_bot and not (source_saver.bio or "").strip():
                warning = f"original source saver {source_saver.username} is a bot with no bio, ignored as the first author."
            else:
                author_ids.append(source.saved_by_id)
        author_ids.append(user_id)

        coauthor_ids = session.scalars(
            sa.select(SharingServiceCoauthor.user_id)
            .where(SharingServiceCoauthor.sharing_service_id == sharing_service_id)
            .order_by(SharingServiceCoauthor.order)
        ).all()
        author_ids += [uid for uid in coauthor_ids if uid not in author_ids]

        authors = (
            session.scalars(sa.select(User).where(User.id.in_(author_ids)))
            .unique()
            .all()
        )

        if not authors:
            raise ValueError(
                f"No authors found for sharing service {sharing_service_id} and source {obj_id}, cannot publish"
            )

        # Sort authors by appearance order
        authors.sort(key=lambda author: author_ids.index(author.id))

        missing_names = [
            a.username for a in authors if not a.first_name or not a.last_name
        ]
        if missing_names:
            raise SharingServicesWarning(
                f"Missing first or last name: {', '.join(missing_names)}, cannot publish {obj_id}."
            )

        missing_affiliation = [a.username for a in authors if not any(a.affiliations)]
        if missing_affiliation:
            raise SharingServicesWarning(
                f"Missing affiliation: {', '.join(missing_affiliation)}, cannot publish {obj_id}."
            )

        invalid_bio_bots = [
            a.username
            for a in authors
            if a.is_bot and not (10 <= len((a.bio or "").strip()) <= 1000)
        ]
        if invalid_bio_bots:
            raise SharingServicesWarning(
                f"Invalid bio (missing, too short, or too long) for bot(s): {', '.join(invalid_bio_bots)}, cannot publish {obj_id}."
            )

        reporters = []
        for author in authors:
            reporters.append(author_label(author))

            if author.is_bot:
                bio = author.bio.strip()
                if bio and bio[-1] not in ".!?":
                    bio += "."
                remarks.append(bio[0].upper() + bio[1:])

        if submission_request.tns_report_type == "classification_report":
            spectrum = pick_spectrum(
                session,
                next(author for author in authors if author.id == user_id),
                obj_id,
                submission_request.tns_report_spectrum_id,
            )
            if spectrum is not None:
                reporters[1:1] = spectrum_authors(session, spectrum)

        # avoid duplicates in the reporters, only keep the first occurrence of each reporter
        unique_reporters = {}
        for reporter in reporters:
            unique_reporters.setdefault(
                reporter.split("(")[0].strip().lower(), reporter
            )
        reporters = ", ".join(unique_reporters.values())
        remarks = " ".join(remarks)

        if acknowledgments:
            reporters += f" {acknowledgments.strip()}"

        reporters = reporters.strip()
        remarks = remarks.strip()

    if submission_request.custom_remarks_string:
        remarks = submission_request.custom_remarks_string

    return reporters, remarks, warning


def process_submission_request(submission_request, session, trove=False):
    """Process a TNS submission request.

    Parameters
    ----------
    submission_request : `~skyportal.models.SharingServiceSubmission`
        The submission request.
    session : `~sqlalchemy.orm.Session`
        The database session to use.
    """
    obj_id = submission_request.obj_id
    sharing_service_id = submission_request.sharing_service_id
    user_id = submission_request.user_id

    try:
        if (
            not submission_request.publish_to_tns
            and not submission_request.publish_to_hermes
            and not submission_request.publish_to_trove
        ):
            raise ValueError(
                "Submission request is not set to publish to TNS, Hermes or TROVE, skipping."
            )

        user = session.scalar(sa.select(User).where(User.id == user_id))
        if user is None:
            raise ValueError(f"No user found with ID {user_id}.")

        sharing_service = session.scalar(
            SharingService.select(user).where(SharingService.id == sharing_service_id)
        )
        if sharing_service is None:
            raise ValueError(
                f"No sharing service found with ID {sharing_service_id} or user {user_id} does not have access to it."
            )

        photometry_options = validate_photometry_options(
            getattr(submission_request, "photometry_options", {}),
            getattr(sharing_service, "photometry_options", {}),
        )

        source, photometry, stream_ids = get_publishable_source_and_photometry(
            session,
            user,
            sharing_service.id,
            obj_id,
            submission_request.instrument_ids,
            submission_request.stream_ids,
            photometry_options,
            submission_request.auto_submission,
            with_photometry=trove
            or submission_request.publish_to_hermes
            or submission_request.tns_report_type != "classification_report",
            tns_report_type=submission_request.tns_report_type,
        )

        if trove:
            submit_to_trove(
                submission_request, sharing_service, user, photometry, session
            )
            return

        reporters, remarks, warning = build_reporters_and_remarks_string(
            submission_request, source, sharing_service.acknowledgments, session
        )
        # set it now, so we already have it if we need to reprocess the request
        submission_request.custom_publishing_string = reporters
        submission_request.custom_remarks_string = remarks

    except Exception as e:
        notif_type = "Warning" if isinstance(e, SharingServicesWarning) else "Error"
        log(str(e))
        try:
            flow = Flow()
            flow.push(
                user_id=submission_request.user_id,
                action_type="baselayer/SHOW_NOTIFICATION",
                payload={
                    "note": f"{notif_type} processing sharing request: {e}",
                    "type": notif_type.lower(),
                    "duration": 8000,
                },
            )
        except Exception:
            pass
        raise

    if submission_request.hermes_status == "processing":
        submit_to_hermes(
            submission_request,
            sharing_service,
            user,
            photometry,
            reporters,
            remarks,
            session,
        )

    if submission_request.tns_status == "processing":
        submit_to_tns(
            submission_request,
            sharing_service,
            photometry,
            photometry_options,
            stream_ids,
            reporters,
            remarks,
            warning,
            session,
        )


def process_submission_requests():
    """
    Service to publish data to external services, such as TNS and Hermes,
    by processing the SharingServiceSubmission table.
    """
    session_context_id.set(uuid.uuid4().hex)

    while True:
        try:
            with DBSession() as session:
                try:
                    # Guardrail so a stuck query can't wedge a backend.
                    session.execute(
                        sa.text(f"SET statement_timeout = '{STATEMENT_TIMEOUT}'")
                    )
                    submission_request = session.scalar(
                        sa.select(SharingServiceSubmission)
                        .where(
                            or_(
                                and_(
                                    SharingServiceSubmission.publish_to_tns == True,
                                    SharingServiceSubmission.tns_status.in_(
                                        ["pending", "processing"]
                                    ),
                                    SharingServiceSubmission.tns_submission_id.is_(
                                        None
                                    ),
                                    # lets a child class repoint the report first
                                    or_(
                                        SharingServiceSubmission.auto_submission.is_(
                                            False
                                        ),
                                        SharingServiceSubmission.tns_report_type
                                        != "classification_report",
                                        SharingServiceSubmission.created_at
                                        < utcnow_naive() - timedelta(minutes=1),
                                    ),
                                    or_(
                                        SharingServiceSubmission.tns_send_after.is_(
                                            None
                                        ),
                                        SharingServiceSubmission.tns_send_after
                                        < utcnow_naive(),
                                    ),
                                ),
                                and_(
                                    SharingServiceSubmission.publish_to_hermes == True,
                                    SharingServiceSubmission.hermes_status.in_(
                                        ["pending", "processing"]
                                    ),
                                ),
                            )
                        )
                        .order_by(SharingServiceSubmission.created_at.asc())
                    )
                    if submission_request is None:
                        time.sleep(5)
                        continue
                    else:
                        if submission_request.publish_to_hermes:
                            submission_request.hermes_status = "processing"
                        if submission_request.publish_to_tns:
                            submission_request.tns_status = "processing"
                        session.commit()
                except Exception as e:
                    log(f"Error getting sharing submission request: {str(e)}")
                    continue

                submission_request_id = submission_request.id

                try:
                    process_submission_request(submission_request, session)
                except Exception as e:
                    try:
                        session.rollback()
                    except Exception as rollback_err:
                        log(f"Error rolling back session: {str(rollback_err)}")
                    else:
                        try:
                            traceback.print_exc()
                            log(
                                f"Error processing sharing submission request {submission_request_id}: {str(e)}"
                            )
                            submission_request = session.scalar(
                                sa.select(SharingServiceSubmission).where(
                                    SharingServiceSubmission.id == submission_request_id
                                )
                            )
                            if submission_request.publish_to_hermes:
                                submission_request.hermes_status = f"Error: {str(e)}"
                            if submission_request.publish_to_tns:
                                submission_request.tns_status = f"Error: {str(e)}"
                            session.commit()
                            flow = Flow()
                            flow.push(
                                "*",
                                "skyportal/REFRESH_SHARING_SERVICE_SUBMISSIONS",
                                payload={
                                    "sharing_service_id": submission_request.sharing_service_id
                                },
                            )
                        except Exception as e:
                            log(
                                f"Error updating sharing submission request status: {str(e)}"
                            )
        except Exception as e:
            # A dropped DB connection can raise on the DBSession context-manager
            # exit (ROLLBACK), outside the inner try/except; retry instead of dying.
            log(f"Error in submission request loop, retrying: {e}")
            time.sleep(5)
            continue


def process_trove_submission_requests():
    session_context_id.set(uuid.uuid4().hex)

    while True:
        try:
            with DBSession() as session:
                session.execute(
                    sa.text(f"SET statement_timeout = '{STATEMENT_TIMEOUT}'")
                )
                submission_request = session.scalar(
                    sa.select(SharingServiceSubmission)
                    .where(
                        SharingServiceSubmission.publish_to_trove.is_(True),
                        SharingServiceSubmission.trove_status.in_(
                            ["pending", "processing"]
                        ),
                    )
                    .order_by(SharingServiceSubmission.created_at.asc())
                )
                if submission_request is None:
                    time.sleep(5)
                    continue

                submission_request.trove_status = "processing"
                session.commit()
                submission_request_id = submission_request.id

                try:
                    process_submission_request(submission_request, session, trove=True)
                except Exception as e:
                    session.rollback()
                    log(
                        f"Error processing TROVE submission request {submission_request_id}: {e}"
                    )
                    submission_request = session.get(
                        SharingServiceSubmission, submission_request_id
                    )
                    submission_request.trove_status = f"Error: {e}"
                    session.commit()
                    Flow().push(
                        "*",
                        "skyportal/REFRESH_SHARING_SERVICE_SUBMISSIONS",
                        payload={
                            "sharing_service_id": submission_request.sharing_service_id
                        },
                    )
        except Exception as e:
            log(f"Error in TROVE submission request loop, retrying: {e}")
            time.sleep(5)


def process_mpc_submission_requests():
    session_context_id.set(uuid.uuid4().hex)

    while True:
        try:
            with DBSession() as session:
                session.execute(
                    sa.text(f"SET statement_timeout = '{STATEMENT_TIMEOUT}'")
                )
                # Not "processing": that request may already be at the MPC.
                submission_request = session.scalar(
                    sa.select(SharingServiceSubmission)
                    .where(
                        SharingServiceSubmission.publish_to_mpc.is_(True),
                        SharingServiceSubmission.mpc_status == "pending",
                    )
                    .order_by(SharingServiceSubmission.created_at.asc())
                )
                if submission_request is None:
                    time.sleep(5)
                    continue

                submission_request.mpc_status = "processing"
                session.commit()
                submission_request_id = submission_request.id
                user_id = submission_request.user_id

                try:
                    submit_to_mpc(
                        submission_request,
                        session.get(
                            SharingService, submission_request.sharing_service_id
                        ),
                        session.get(User, user_id),
                        session,
                    )
                except Exception as e:
                    session.rollback()
                    log(
                        f"Error processing MPC submission request {submission_request_id}: {e}"
                    )
                    submission_request = session.get(
                        SharingServiceSubmission, submission_request_id
                    )
                    submission_request.mpc_status = f"Error: {e}"
                    session.commit()

                flow = Flow()
                flow.push(
                    user_id=user_id,
                    action_type="baselayer/SHOW_NOTIFICATION",
                    payload={
                        "note": f"MPC submission of {submission_request.mpc_payload['track_id']}: "
                        f"{submission_request.mpc_status}",
                        "type": "error"
                        if submission_request.mpc_status.startswith("Error")
                        else "info",
                        "duration": 8000,
                    },
                )
                flow.push(
                    "*",
                    "skyportal/REFRESH_SHARING_SERVICE_SUBMISSIONS",
                    payload={
                        "sharing_service_id": submission_request.sharing_service_id
                    },
                )
        except Exception as e:
            log(f"Error in MPC submission request loop, retrying: {e}")
            time.sleep(5)


def process_mpc_identifications():
    """Link the nights of a submitted track once the MPC has put them in its ITF."""
    session_context_id.set(uuid.uuid4().hex)

    while True:
        try:
            with DBSession() as session:
                session.execute(
                    sa.text(f"SET statement_timeout = '{STATEMENT_TIMEOUT}'")
                )
                submissions = session.scalars(
                    sa.select(SharingServiceSubmission)
                    .where(
                        SharingServiceSubmission.publish_to_mpc.is_(True),
                        SharingServiceSubmission.mpc_status == "submitted",
                        SharingServiceSubmission.mpc_submission_id.is_not(None),
                        SharingServiceSubmission.mpc_identification_status.is_(None),
                        SharingServiceSubmission.created_at
                        < utcnow_naive() - MPC_PROCESSING_TIME,
                    )
                    .order_by(SharingServiceSubmission.created_at.asc())
                ).all()
                for batch in itertools.batched(submissions, 15):
                    outcomes = wamo([s.mpc_submission_id for s in batch])
                    for submission in batch:
                        try:
                            placed = submit_identification(
                                submission,
                                session.get(
                                    SharingService, submission.sharing_service_id
                                ),
                                session.get(User, submission.user_id),
                                outcomes.get(submission.mpc_submission_id) or [],
                            )
                        except Exception as e:
                            log(f"Error linking MPC submission {submission.id}: {e}")
                            submission.mpc_identification_status = f"Error: {e}"
                            placed = True
                        if (
                            not placed
                            and submission.created_at
                            < utcnow_naive() - MPC_MANUAL_QUEUE_TIME
                        ):
                            submission.mpc_identification_status = (
                                "not placed by the MPC after a week"
                            )
                        session.commit()
        except Exception as e:
            log(f"Error in MPC identification loop, retrying: {e}")
        time.sleep(600)


def validate_submission_requests():
    """Service to query TNS for the status of submitted AT reports and update the SharingServiceSubmission table."""
    session_context_id.set(uuid.uuid4().hex)
    while True:
        time.sleep(5)
        try:
            with DBSession() as session:
                # Retry submissions TNS did not answer, every 5 min for a day
                # Confirm if reported. Label them appropriately if there is a newer one (same object/service)
                try:
                    # Guardrail so a stuck query can't wedge a backend.
                    session.execute(
                        sa.text(f"SET statement_timeout = '{STATEMENT_TIMEOUT}'")
                    )
                    failed_submission_requests = session.scalars(
                        sa.select(SharingServiceSubmission).where(
                            sa.or_(
                                SharingServiceSubmission.tns_status.ilike(
                                    "%504 - Gateway Time-out%"
                                ),
                                # raised before the report is sent, so a retry cannot duplicate it
                                SharingServiceSubmission.tns_status.ilike(
                                    "%Request failed%504 Gateway Time-out%"
                                ),
                                SharingServiceSubmission.tns_status.ilike(
                                    "%Read timed out%"
                                ),
                            ),
                            SharingServiceSubmission.modified
                            < utcnow_naive() - timedelta(minutes=5),
                            sa.func.coalesce(
                                SharingServiceSubmission.tns_send_after,
                                SharingServiceSubmission.created_at,
                            )
                            > utcnow_naive() - timedelta(days=1),
                        )
                    ).all()
                    log(
                        f"Found {len(failed_submission_requests)} failed TNS submission requests to re-set..."
                    )
                    for submission_request in failed_submission_requests:
                        # Only re-set the newest one, or the same report would be sent twice
                        recent_submission_request = session.scalar(
                            sa.select(SharingServiceSubmission).where(
                                SharingServiceSubmission.obj_id
                                == submission_request.obj_id,
                                SharingServiceSubmission.sharing_service_id
                                == submission_request.sharing_service_id,
                                SharingServiceSubmission.created_at
                                > submission_request.created_at,
                                SharingServiceSubmission.tns_report_type
                                == submission_request.tns_report_type,
                                SharingServiceSubmission.publish_to_tns.is_(True),
                            )
                        )
                        if recent_submission_request is not None:
                            submission_request.tns_status = "Error: TNS was unresponsive at some point during processing, but a more recent submission request (from the same sharing service) replaced it."
                            continue

                        # let's check if the object is already on TNS and submitted by this sharing service, in which case we can mark the submission request as confirmed
                        obj = session.scalar(
                            sa.select(Obj).where(Obj.id == submission_request.obj_id)
                        )
                        if (
                            submission_request.tns_report_type == "at_report"
                            and obj.tns_name is not None
                            and isinstance(obj.tns_info, dict)
                            and obj.tns_info.get("reporterid") is not None
                            and obj.tns_info.get("reporterid")
                            == submission_request.sharing_service.tns_bot_id
                            and isinstance(
                                obj.tns_info.get("reporting_group", {}), dict
                            )
                            and obj.tns_info.get("reporting_group", {}).get("group_id")
                            is not None
                            and obj.tns_info.get("reporting_group", {}).get("group_id")
                            == submission_request.sharing_service.tns_reporting_group_id
                            and obj.tns_info.get("discoverer") is not None
                            and (
                                (
                                    submission_request.tns_payload is not None
                                    and isinstance(submission_request.tns_payload, dict)
                                    and obj.tns_info.get("discoverer")
                                    == submission_request.tns_payload.get("reporter")
                                )
                                or (
                                    submission_request.custom_publishing_string
                                    is not None
                                    and obj.tns_info.get("discoverer")
                                    == submission_request.custom_publishing_string
                                )
                            )
                        ):
                            log(
                                f"TNS submission request {submission_request.id} for object {submission_request.obj_id} seems to have been successful, setting as confirmed"
                            )
                            submission_request.tns_status = "confirmed"
                            continue

                        # not reported on TNS by this sharing service yet, re-set the submission request to pending
                        log(
                            f"Re-setting failed TNS submission request {submission_request.id} for object {submission_request.obj_id}"
                        )
                        submission_request.tns_status = "pending"
                    if len(failed_submission_requests) > 0:
                        session.commit()
                except Exception as e:
                    log(f"Error re-setting failed TNS submission requests: {e}")
                    session.rollback()

                try:
                    # grab the first TNS sharing submission request that has a submission ID that's not null
                    submission_request = session.scalar(
                        sa.select(SharingServiceSubmission)
                        .where(
                            SharingServiceSubmission.tns_status.like("submitted"),
                            SharingServiceSubmission.tns_submission_id.isnot(None),
                            SharingServiceSubmission.sharing_service_id.notin_(
                                sa.select(SharingService.id).where(
                                    SharingService.testing.is_(True)
                                )
                            ),
                        )
                        .order_by(SharingServiceSubmission.created_at.asc())
                    )
                    if submission_request is None:
                        # here we add an extra sleep to avoid hammering the TNS API
                        log("Waiting for TNS submission requests to validate...")
                        time.sleep(25)
                        continue

                    log(
                        f"Checking TNS submission request {submission_request.id} for object {submission_request.obj_id}"
                    )

                    tns_submission_id = submission_request.tns_submission_id

                    sharing_service = session.scalar(
                        sa.select(SharingService).where(
                            SharingService.id == submission_request.sharing_service_id
                        )
                    )
                    if sharing_service is None:
                        log(
                            "Could not find sharing service for this submission request"
                        )
                        continue

                    is_classification_report = (
                        submission_request.tns_report_type == "classification_report"
                    )
                    check_report = (
                        check_classification_report
                        if is_classification_report
                        else check_at_report
                    )
                    tns_source, serialized_response, err = check_report(
                        tns_submission_id, sharing_service
                    )
                    if is_classification_report and not err:
                        submission_request.tns_status = "complete"
                        submission_request.tns_response = serialized_response
                        session.merge(submission_request)
                        session.commit()
                        log(
                            f"Classification report of {submission_request.obj_id} accepted by TNS"
                        )
                    elif (
                        not err
                        and not tns_source
                        and serialized_response
                        and "An identical AT report" in str(serialized_response)
                    ):
                        submission_request.tns_status = "complete"
                        submission_request.tns_response = serialized_response
                        session.merge(submission_request)
                        session.commit()
                        log(
                            f"AT report of {submission_request.obj_id} already exists on TNS"
                        )
                    elif not err and tns_source and serialized_response:
                        # we may have warnings after the "submitted" status, so we keep them in the "complete" status
                        existing_tns_status = (
                            str(submission_request.tns_status).strip().split(" ")
                        )
                        if (
                            existing_tns_status
                            and existing_tns_status[0] == "submitted"
                        ):
                            submission_request.tns_status = (
                                f"complete {' '.join(existing_tns_status[1:])}"
                            )
                        else:
                            submission_request.tns_status = "complete"
                        submission_request.tns_response = serialized_response
                        session.merge(submission_request)
                        session.commit()
                        log(
                            f"AT report of {submission_request.obj_id} submitted to TNS as {tns_source}"
                        )
                        try:
                            flow = Flow()
                            flow.push(
                                user_id=submission_request.user_id,
                                action_type="baselayer/SHOW_NOTIFICATION",
                                payload={
                                    "note": f"AT report of {submission_request.obj_id} posted to TNS on {tns_source}",
                                    "type": "info",
                                    "duration": 8000,
                                },
                            )
                            flow.push(
                                "*",
                                "skyportal/REFRESH_SHARING_SERVICE_SUBMISSIONS",
                                payload={
                                    "sharing_service_id": submission_request.sharing_service_id
                                },
                            )

                        except Exception:
                            pass
                        try:
                            requests.post(
                                tns_retrieval_microservice_url,
                                json={"tns_source": tns_source},
                            )
                        except Exception as e:
                            log(f"Error submitting TNS name to retrieval queue: {e}")
                    elif err == "report not found":
                        # Sometimes TNS accepts a report but it disappears.
                        # If it's been <1 min since last update, wait; otherwise, mark as pending to retry.
                        if (
                            utcnow_naive() - submission_request.modified
                        ).total_seconds() > 60:
                            submission_request.tns_status = "pending"
                            submission_request.tns_submission_id = None
                            session.merge(submission_request)
                            session.commit()
                            log(
                                f"AT report submission of {submission_request.obj_id} not found on TNS, retrying"
                            )
                    elif err is not None and serialized_response is not None:
                        submission_request.tns_status = f"Error: {err}"
                        submission_request.response = serialized_response
                        session.merge(submission_request)
                        session.commit()
                        log(f"Error checking TNS report: {err}")
                    else:
                        log(
                            f"Error checking TNS report - source {tns_source}, response {serialized_response}, err {err}"
                        )
                except Exception as e:
                    session.rollback()
                    traceback.print_exc()
                    log(f"Unexpected error checking TNS report: {str(e)}")
                    continue
        except Exception as e:
            # A dropped DB connection can raise on the DBSession context-manager
            # exit (ROLLBACK), outside the inner try/except; retry instead of dying.
            log(f"Error in validation loop, retrying: {e}")
            time.sleep(5)
            continue


@check_loaded(logger=log)
def service(*args, **kwargs):
    t = Thread(target=process_submission_requests)
    t2 = Thread(target=validate_submission_requests)
    t3 = Thread(target=process_trove_submission_requests)
    t4 = Thread(target=process_mpc_submission_requests)
    t5 = Thread(target=process_mpc_identifications)
    t.start()
    t2.start()
    t3.start()
    t4.start()
    t5.start()
    while True:
        log("Sharing service submission queue heartbeat")
        time.sleep(120)
        # Exit if any worker thread died (e.g. DB connection drop in a context
        # manager exit, outside the loop's try/except) so supervisor restarts us.
        if not all(thread.is_alive() for thread in (t, t2, t3, t4, t5)):
            log("A sharing service worker thread died, exiting for supervisor restart")
            sys.exit(1)


if __name__ == "__main__":
    try:
        service()
    except Exception as e:
        log(f"Error starting sharing service submission queue: {str(e)}")
        raise e
