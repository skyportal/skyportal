from typing import Annotated

import sqlalchemy as sa
from pydantic import Field
from skyportal_py_models.sharing_services import (
    SharingServiceSubmissionGetQuery,
    SharingServiceSubmissionPostBody,
)
from sqlalchemy.orm import joinedload, undefer

from baselayer.app.access import auth_or_token
from baselayer.app.env import load_env
from baselayer.log import make_log

from ....models import (
    Classification,
    Obj,
    SharingService,
    SharingServiceSubmission,
    Spectrum,
)
from ....utils.data_access import (
    is_existing_submission_request_async,
    process_instrument_ids_async,
    process_stream_ids_async,
    validate_photometry_options,
)
from ....utils.naive_datetime import utcnow_naive
from ....utils.parse import get_page_and_n_per_page, is_null
from ....utils.tns import tns_classification_id
from ...base import BaseHandler

_, cfg = load_env()

log = make_log("api/sharing_service_submission")

is_configured = (
    cfg.get("app.hermes.endpoint")
    and cfg.get("app.hermes.topic")
    and cfg.get("app.hermes.token")
)


class SharingServiceSubmissionHandler(BaseHandler):
    @auth_or_token
    async def post(self, *, body: SharingServiceSubmissionPostBody = None):
        """
        ---
        summary: Create an SharingServiceSubmission to publish an Obj to TNS or Hermes using a sharing service
        description: Create an SharingServiceSubmission to publish an Obj to TNS or Hermes using a sharing service.
        tags:
          - sharing service submission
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
        body = self.parse_body(SharingServiceSubmissionPostBody)

        obj_id = body.obj_id
        sharing_service_id = body.sharing_service_id
        publishers = body.publishers
        remarks = body.remarks
        archival = body.archival
        archival_comment = body.archival_comment
        instrument_ids = body.instrument_ids
        stream_ids = body.stream_ids
        photometry_options = body.photometry_options
        publish_to_tns = body.publish_to_tns
        tns_report_type = body.tns_report_type or "at_report"
        # Only a TNS classification report checks and reads the chosen ids.
        classification_report = (
            publish_to_tns and tns_report_type == "classification_report"
        )
        tns_report_spectrum_id = (
            body.tns_report_spectrum_id if classification_report else None
        )
        chosen_classification_id = (
            body.tns_report_classification_id if classification_report else None
        )
        publish_to_hermes = body.publish_to_hermes
        publish_to_trove = body.publish_to_trove

        if sharing_service_id is None:
            return self.error("Sharing service id is required")
        try:
            sharing_service_id = int(sharing_service_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid sharing_service_id: {sharing_service_id}")
        if not obj_id:
            return self.error("obj_id is required")
        if not publish_to_tns and not publish_to_hermes and not publish_to_trove:
            return self.error(
                "At least one of publish to TNS, Hermes or TROVE must be set to True"
            )
        if publish_to_hermes and not is_configured:
            return self.error("This instance is not configured to use Hermes")
        if publishers == "" or not isinstance(publishers, str):
            return self.error("publishers is required and must be a non-empty string")
        async with self.AsyncSession() as session:
            await process_instrument_ids_async(
                session, session.user_or_token, instrument_ids
            )
            await process_stream_ids_async(session, session.user_or_token, stream_ids)

            obj = await session.scalar(
                Obj.select(session.user_or_token).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error(f"No object available with ID {obj_id}")

            sharing_service = await session.scalar(
                SharingService.select(session.user_or_token).where(
                    SharingService.id == sharing_service_id
                )
            )

            if sharing_service is None:
                return self.error(
                    f"No sharing service available with ID {sharing_service_id}"
                )

            if publish_to_tns and obj.withhold_from_tns:
                # Refused rather than skipped: a manual submission is someone
                # asking, so they get told why instead of a silent no-op.
                return self.error(
                    f"{obj.id} is marked as withheld from TNS. Clear that on "
                    "the source before submitting it."
                )

            if classification_report:
                if is_null(obj.tns_name):
                    return self.error(
                        f"{obj.id} has no TNS name, so it cannot be classified "
                        "on TNS; report it as a discovery first."
                    )
                # Resolved here as well as at submission time, so a choice
                # that does not belong to this object is an error the
                # submitter sees rather than a warning on a queued request.
                query = Classification.select(
                    session.user_or_token, columns=[Classification.classification]
                ).where(Classification.obj_id == obj.id)
                if chosen_classification_id is not None:
                    classification = await session.scalar(
                        query.where(Classification.id == chosen_classification_id)
                    )
                    if classification is None:
                        return self.error(
                            f"Classification {chosen_classification_id} is not "
                            f"one of {obj.id}'s."
                        )
                else:
                    classification = await session.scalar(
                        query.where(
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
                        return self.error(f"{obj.id} has no classification to report.")
                if tns_classification_id(classification) is None:
                    return self.error(
                        f"Classification {classification} has no TNS object type."
                    )

                spectrum_query = Spectrum.select(
                    session.user_or_token, columns=[Spectrum.id]
                ).where(Spectrum.obj_id == obj.id)
                if tns_report_spectrum_id is not None:
                    if (
                        await session.scalar(
                            spectrum_query.where(Spectrum.id == tns_report_spectrum_id)
                        )
                        is None
                    ):
                        return self.error(
                            f"Spectrum {tns_report_spectrum_id} is not one of {obj.id}'s."
                        )
                elif await session.scalar(spectrum_query.limit(1)) is None:
                    return self.error(
                        f"{obj.id} has no spectrum, and TNS will not take a "
                        "classification without one."
                    )

            if publish_to_tns:
                tns_altdata = sharing_service.tns_altdata
                if not tns_altdata:
                    return self.error("Missing TNS information.")
                if "api_key" not in tns_altdata:
                    return self.error("Missing TNS API key.")

            if publish_to_trove:
                trove_altdata = sharing_service.trove_altdata
                if not trove_altdata:
                    return self.error("Missing TROVE information.")
                if "username" not in trove_altdata or "password" not in trove_altdata:
                    return self.error("Missing TROVE username or password.")

            if archival is True:
                if len(archival_comment) == 0:
                    return self.error(
                        "If source flagged as archival, archival_comment is required"
                    )

            photometry_options = validate_photometry_options(
                photometry_options, sharing_service.photometry_options
            )

            if publish_to_tns:
                await session.execute(
                    sa.update(SharingServiceSubmission)
                    .where(
                        SharingServiceSubmission.obj_id == obj.id,
                        SharingServiceSubmission.sharing_service_id.in_(
                            sa.select(SharingService.id).where(
                                SharingService.testing.is_(sharing_service.testing)
                            )
                        ),
                        SharingServiceSubmission.tns_report_type == tns_report_type,
                        SharingServiceSubmission.auto_submission.is_(True),
                        SharingServiceSubmission.tns_status == "pending",
                        SharingServiceSubmission.tns_send_after > utcnow_naive(),
                    )
                    .values(tns_status="Error: replaced by a manual submission")
                )
                existing_submission_request = (
                    await is_existing_submission_request_async(
                        session,
                        obj,
                        sharing_service_id,
                        "TNS",
                        tns_report_type=tns_report_type,
                    )
                )
                if existing_submission_request is not None:
                    return self.error(
                        f"Submission request for TNS for obj_id {obj.id} and sharing service id {sharing_service.id} already exists and is: {existing_submission_request.tns_status}"
                    )
            if publish_to_hermes:
                existing_submission_request = (
                    await is_existing_submission_request_async(
                        session, obj, sharing_service_id, "Hermes"
                    )
                )
                if existing_submission_request is not None:
                    return self.error(
                        f"Submission request for Hermes for obj_id {obj.id} and sharing service id {sharing_service.id} already exists and is: {existing_submission_request.hermes_status}"
                    )
            if publish_to_trove:
                existing_submission_request = (
                    await is_existing_submission_request_async(
                        session, obj, sharing_service_id, "TROVE"
                    )
                )
                if existing_submission_request is not None:
                    return self.error(
                        f"Submission request for TROVE for obj_id {obj.id} and sharing service id {sharing_service.id} already exists and is: {existing_submission_request.trove_status}"
                    )

            # create a SharingServiceSubmission entry with that information
            sharing_service_submission = SharingServiceSubmission(
                sharing_service_id=sharing_service.id,
                obj_id=obj.id,
                user_id=self.associated_user_object.id,
                custom_publishing_string=publishers,
                custom_remarks_string=remarks,
                archival=archival,
                archival_comment=archival_comment,
                instrument_ids=instrument_ids,
                stream_ids=stream_ids,
                photometry_options=photometry_options,
                auto_submission=False,
                publish_to_tns=publish_to_tns,
                tns_report_type=tns_report_type,
                tns_report_spectrum_id=tns_report_spectrum_id,
                tns_report_classification_id=chosen_classification_id,
                tns_status="pending" if publish_to_tns else None,
                publish_to_hermes=publish_to_hermes,
                hermes_status="pending" if publish_to_hermes else None,
                publish_to_trove=publish_to_trove,
                trove_status="pending" if publish_to_trove else None,
            )
            session.add(sharing_service_submission)
            await session.commit()
            log(
                f"Added submission for obj_id {obj.id} (manual submission) with sharing service id {sharing_service.id} for user_id {self.associated_user_object.id}"
            )

            self.push_all(
                action="skyportal/REFRESH_SHARING_SERVICE_SUBMISSIONS",
                payload={"sharing_service_id": sharing_service.id},
            )
            return self.success()

    @auth_or_token
    async def get(
        self,
        sharing_service_submission_id: Annotated[
            int | None, Field(description="The ID of the sharing service submission")
        ] = None,
        *,
        query: SharingServiceSubmissionGetQuery = None,
    ):
        """
        ---
        single:
            summary: Retrieve a SharingServiceSubmission
            description: Retrieve a SharingServiceSubmission
            tags:
                - sharing service submission
            responses:
                200:
                    content:
                        application/json:
                            schema: SingleSharingServiceSubmission
                400:
                    content:
                        application/json:
                            schema: Error
        multiple:
            summary: Retrieve all SharingServiceSubmissions
            description: Retrieve all SharingServiceSubmissions
            tags:
                - external sharing service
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
                                          sharing_service_id:
                                            type: integer
                                          submissions:
                                            type: array
                                            items:
                                              $ref: '#/components/schemas/SharingServiceSubmission'
                                          pageNumber:
                                            type: integer
                                          numPerPage:
                                            type: integer
                                          totalMatches:
                                            type: integer
                400:
                    content:
                        application/json:
                            schema: Error
        """
        query = self.parse_query(SharingServiceSubmissionGetQuery)
        try:
            page_number, page_size = get_page_and_n_per_page(
                query.pageNumber, query.numPerPage
            )
        except ValueError as e:
            return self.error(str(e))
        obj_id = (query.objectID or "").strip() or None

        if sharing_service_submission_id is not None:
            try:
                sharing_service_submission_id = int(sharing_service_submission_id)
            except (TypeError, ValueError):
                return self.error(
                    f"Invalid sharing_service_submission_id: {sharing_service_submission_id}"
                )

        async with self.AsyncSession() as session:
            # With no service named, the submissions' own access rule keeps a
            # listing to the services the user can read.
            by_service = sa.true()
            if query.sharing_service_id is not None:
                sharing_service = await session.scalar(
                    SharingService.select(session.user_or_token).where(
                        SharingService.id == query.sharing_service_id
                    )
                )
                if sharing_service is None:
                    return self.error(
                        f"Sharing service {query.sharing_service_id} not found"
                    )
                by_service = (
                    SharingServiceSubmission.sharing_service_id == sharing_service.id
                )

            if sharing_service_submission_id is not None:
                submission = await session.scalar(
                    SharingServiceSubmission.select(session.user_or_token)
                    .options(joinedload(SharingServiceSubmission.obj))
                    .where(
                        by_service,
                        SharingServiceSubmission.id == sharing_service_submission_id,
                    )
                )
                if submission is None:
                    return self.error(
                        f"Submission {sharing_service_submission_id} not found"
                        + (
                            f" for bot {query.sharing_service_id}"
                            if query.sharing_service_id is not None
                            else ""
                        )
                    )
                submission_data = {
                    "tns_name": submission.obj.tns_name,
                    **submission.to_dict(),
                }
                return self.success(data=submission_data)
            else:
                stmt = SharingServiceSubmission.select(session.user_or_token).where(
                    by_service
                )
                if obj_id is not None:
                    stmt = stmt.where(SharingServiceSubmission.obj_id == obj_id)

                # run a count query to get the total number of results
                count_result = await session.execute(
                    sa.select(sa.func.count()).select_from(stmt)
                )
                total_matches = count_result.scalar()

                stmt = stmt.order_by(SharingServiceSubmission.created_at.desc())
                stmt = stmt.options(joinedload(SharingServiceSubmission.obj))

                if query.include_payload:
                    stmt = stmt.options(
                        undefer(SharingServiceSubmission.tns_payload),
                        undefer(SharingServiceSubmission.trove_payload),
                        undefer(SharingServiceSubmission.mpc_payload),
                    )
                if query.include_response:
                    stmt = stmt.options(
                        undefer(SharingServiceSubmission.tns_response),
                        undefer(SharingServiceSubmission.hermes_response),
                        undefer(SharingServiceSubmission.trove_response),
                        undefer(SharingServiceSubmission.mpc_response),
                    )

                result = await session.scalars(
                    stmt.limit(page_size).offset((page_number - 1) * page_size)
                )
                submissions = result.unique().all()

                return self.success(
                    data={
                        "sharing_service_id": query.sharing_service_id,
                        "submissions": [
                            {"tns_name": s.obj.tns_name, **s.to_dict()}
                            for s in submissions
                        ],
                        "pageNumber": page_number,
                        "numPerPage": page_size,
                        "totalMatches": total_matches,
                    }
                )

    @auth_or_token
    async def delete(self, sharing_service_submission_id: int):
        """
        ---
        summary: Cancel an automatic TNS report
        description: Cancel an automatic TNS report that is still waiting for its group's delay.
        tags:
          - sharing service submission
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
            submission = await session.scalar(
                SharingServiceSubmission.select(
                    session.user_or_token, mode="delete"
                ).where(
                    SharingServiceSubmission.id == int(sharing_service_submission_id)
                )
            )
            if submission is None:
                return self.error(
                    f"No submission with ID {sharing_service_submission_id}, or you are not authorized to cancel it"
                )
            sharing_service_id = submission.sharing_service_id
            canceled = await session.execute(
                sa.update(SharingServiceSubmission)
                .where(
                    SharingServiceSubmission.id == submission.id,
                    SharingServiceSubmission.tns_status == "pending",
                    SharingServiceSubmission.tns_send_after > utcnow_naive(),
                )
                .values(
                    tns_status=f"Error: canceled by {self.associated_user_object.username}"
                )
            )
            if not canceled.rowcount:
                return self.error(
                    "Only a TNS report still waiting to be sent can be canceled"
                )
            await session.commit()

            self.push_all(
                action="skyportal/REFRESH_SHARING_SERVICE_SUBMISSIONS",
                payload={"sharing_service_id": sharing_service_id},
            )
            return self.success()
