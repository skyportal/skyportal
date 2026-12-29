import math

import sqlalchemy as sa
from skyportal_py_models.followup_requests import (
    FollowupRequestPhotometryQuery,
    FollowupRequestPhotometryResponse,
    PhotometryRequestGetQuery,
)
from sqlalchemy.orm import selectinload

from baselayer.app.access import auth_or_token

from ...models import Allocation, FollowupRequest, Photometry
from ...models.photometry import PHOT_ZP, REDUCED_IMAGE_ORIGIN
from ..base import BaseHandler


class PhotometryRequestHandler(BaseHandler):
    @auth_or_token
    async def get(self, request_id: int, *, query: PhotometryRequestGetQuery = None):
        """
        ---
        summary: Get photometry request
        description: Get photometry request.
        tags:
          - followup requests
        responses:
          200:
            content:
              application/json:
                schema: Success
        """
        query = self.parse_query(PhotometryRequestGetQuery)

        try:
            request_id_int = int(request_id)
        except (TypeError, ValueError):
            return self.error(f"Invalid request_id: {request_id}")

        refresh_source = query.refreshSource
        refresh_requests = query.refreshRequests

        async with self.AsyncSession() as session:
            try:
                followup_request = await session.scalar(
                    FollowupRequest.select(self.associated_user_object)
                    .where(FollowupRequest.id == request_id_int)
                    .options(
                        selectinload(FollowupRequest.allocation).selectinload(
                            Allocation.instrument
                        ),
                        selectinload(FollowupRequest.obj),
                    )
                )
                if followup_request is None:
                    return self.error("Invalid followup request id.")

                api = followup_request.instrument.api_class
                if not api.implements()["get"]:
                    return self.error("Cannot retrieve requests on this instrument.")

                followup_request.last_modified_by_id = self.associated_user_object.id
                internal_key = followup_request.obj.internal_key

                await api.get(
                    followup_request,
                    session,
                    refresh_source=refresh_source,
                    refresh_requests=refresh_requests,
                )
                await session.commit()

                self.push_all(
                    action="skyportal/REFRESH_SOURCE",
                    payload={"obj_key": internal_key},
                )
                return self.success(
                    data={
                        "id": followup_request.id,
                        "request_status": followup_request.status,
                    }
                )
            except Exception as e:
                return self.error(f"Error retrieving request: {e}")


class FollowupRequestPhotometryHandler(BaseHandler):
    @auth_or_token
    async def get(
        self, request_id: int, *, query: FollowupRequestPhotometryQuery = None
    ) -> FollowupRequestPhotometryResponse:
        """
        ---
        summary: Read stored follow-up request photometry
        description: Return the forced photometry visible to the caller that is stored
          on a readable follow-up request's source from the request's instrument.
        tags:
          - followup requests
          - photometry
        """
        query = self.parse_query(FollowupRequestPhotometryQuery)
        async with self.AsyncSession() as session:
            accessor = session.user_or_token
            request = (
                await session.execute(
                    FollowupRequest.select(
                        accessor,
                        columns=[
                            FollowupRequest.obj_id,
                            FollowupRequest.allocation_id,
                            FollowupRequest.payload,
                        ],
                    ).where(FollowupRequest.id == request_id)
                )
            ).first()
            if request is None:
                return self.error("Could not retrieve followup request.", status=404)
            instrument_id = await session.scalar(
                sa.select(Allocation.instrument_id).where(
                    Allocation.id == request.allocation_id
                )
            )

            use_reduced = (request.payload or {}).get("use_reduced")
            origin = REDUCED_IMAGE_ORIGIN if use_reduced else "fp"
            rows = (
                await session.execute(
                    Photometry.select(
                        accessor,
                        columns=[
                            Photometry.id,
                            Photometry.mjd,
                            Photometry.filter,
                            Photometry.flux,
                            Photometry.fluxerr,
                        ],
                    )
                    .where(
                        Photometry.obj_id == request.obj_id,
                        Photometry.instrument_id == instrument_id,
                        sa.or_(
                            Photometry.followup_request_id == request_id,
                            Photometry.origin == origin,
                        ),
                    )
                    .distinct()
                    .order_by(Photometry.mjd.desc(), Photometry.id.desc())
                    .limit(query.limit + 1)
                )
            ).all()
        return self.success(
            data={
                "ab_flux_zero_point": PHOT_ZP,
                "truncated": len(rows) > query.limit,
                "points": [
                    {
                        "mjd": mjd,
                        "filter": filter_,
                        "flux": flux if math.isfinite(flux) else None,
                        "fluxerr": fluxerr if math.isfinite(fluxerr) else None,
                    }
                    for _, mjd, filter_, flux, fluxerr in rows[: query.limit]
                ],
            }
        )
