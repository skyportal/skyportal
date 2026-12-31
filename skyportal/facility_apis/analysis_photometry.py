"""Forced photometry requests measured by an analysis service of the osg-skyportal-plugin."""

import asyncio
import json
from datetime import timedelta

import sqlalchemy as sa
from astropy.time import Time
from sqlalchemy.orm import selectinload

from ..utils.naive_datetime import utcnow_naive
from ..utils.roman_slitless import results_data
from .interface import push_followup_refresh

RUNNING = ("queued", "pending")
ALTDATA_KEYS = (
    "obs_id",
    "templates",
    "zp_stars",
    "zp_offset",
    "programid",
    "released",
    "exposures",
    "first_mjd",
    "last_mjd",
    "baseline_exposures",
)
REFERENCE_KEYS = ("ref_flux", "ref_fluxerr", "ref_zp")
# The webhook marks an analysis completed before it stores the results.
RESULTS_DELAY = timedelta(minutes=5)


def analysis_dates(payload):
    """The dates of a request, as parameters of the analysis service."""
    start_date, end_date = payload.get("start_date"), payload.get("end_date")
    if not start_date or not end_date:
        raise ValueError("start_date and end_date are required parameters")
    if Time(end_date) < Time(start_date):
        raise ValueError("start_date must come before end_date")
    return {"start_date": start_date, "end_date": end_date}


def photometry_data(points, request):
    """The measured points as a photometry payload."""
    from ..models.photometry import STACKED_ORIGIN

    allocation = request.allocation
    return {
        "obj_id": request.obj_id,
        "instrument_id": allocation.instrument_id,
        "group_ids": sorted(
            {allocation.group_id, *(allocation.default_share_group_ids or [])}
        ),
        **{
            key: [point[key] for point in points]
            for key in ("mjd", "filter", "flux", "fluxerr", "zp")
        },
        **{
            key: [point.get(key) for point in points]
            for key in REFERENCE_KEYS
            if any(point.get("ref_flux") is not None for point in points)
        },
        "magsys": "ab",
        "origin": [STACKED_ORIGIN if "exposures" in p else "fp" for p in points],
        "altdata": [
            {key: point[key] for key in ALTDATA_KEYS if key in point}
            for point in points
        ],
    }


def commit_photometry(analysis_id, request, session):
    """Save the photometry of a request's analysis once it has finished.

    Returns the status of the request, or None while the analysis is running.
    """
    from ..handlers.api.analysis import start_request_timeout_message
    from ..handlers.api.photometry import commit_external_photometry
    from ..models import ObjAnalysis

    analysis = session.get(ObjAnalysis, analysis_id)
    if analysis is None:
        return "error: the analysis was deleted"
    # The service may still have started: the webhook accepts its results too.
    start_timed_out = (
        analysis.status == "failure"
        and analysis.status_message
        == start_request_timeout_message(analysis.analysis_service.url)
    )
    if analysis.status in RUNNING or start_timed_out:
        if analysis.invalid_after is None or utcnow_naive() < analysis.invalid_after:
            return None
        return "error: the analysis timed out"
    if analysis.status != "completed":
        try:
            reason = json.loads(analysis.status_message)["reason"]
        except (TypeError, ValueError, KeyError):
            reason = analysis.status_message
        return f"error: {reason}"

    points = results_data(analysis.data).get("photometry")
    if not points:
        if utcnow_naive() < analysis.last_activity + RESULTS_DELAY:
            return None
        return "error: the analysis returned no photometry"
    status = f"complete: {analysis.status_message}"
    ids = asyncio.run(
        commit_external_photometry(
            photometry_data(points, request),
            request.requester_id,
            duplicates="update",
            refresh=True,
            update_flux=True,
            flux_tolerance=float("inf"),
        )
    )
    if ids is None:
        raise ValueError("Failed to commit photometry")
    # Kept analyses count towards max_analysis_per_obj_per_user.
    session.delete(analysis)
    return status


async def submit(request, session, analysis_parameters, unstored_inputs=None, **kwargs):
    """Start the analysis that measures a request, with the service its allocation names.

    `unstored_inputs` reach the service without being saved with the analysis.
    """
    from ..handlers.api.analysis import post_analysis_async
    from ..models import (
        Allocation,
        AnalysisService,
        FacilityTransactionRequest,
        FollowupRequest,
        User,
    )

    request = await session.scalar(
        sa.select(FollowupRequest)
        .where(FollowupRequest.id == request.id)
        .options(
            selectinload(FollowupRequest.allocation).selectinload(Allocation.group),
            selectinload(FollowupRequest.obj),
        )
    )
    allocation = request.allocation
    service_id = (allocation.altdata or {}).get("analysis_service_id")
    if service_id is None:
        raise ValueError("Missing allocation information.")
    user = await session.get(User, request.last_modified_by_id)
    service = await session.scalar(
        AnalysisService.select(user).where(AnalysisService.id == service_id)
    )
    if service is None:
        raise ValueError(
            f"analysis service {service_id} is not shared with the requester's groups"
        )

    # post_analysis_async commits, so these are read first.
    request_id, obj_id = request.id, request.obj_id
    obj_internal_key, user_id = request.obj.internal_key, user.id

    analysis_id = await post_analysis_async(
        "obj",
        obj_id,
        current_user=user,
        author=user,
        groups=[allocation.group],
        analysis_service=service,
        session=session,
        analysis_parameters=analysis_parameters,
        show_parameters=True,
        unstored_inputs=unstored_inputs,
    )
    session.add(
        FacilityTransactionRequest(
            method="GET",
            endpoint=f"/api/obj/analysis/{analysis_id}",
            data={"analysis_id": analysis_id},
            followup_request_id=request_id,
            initiator_id=user_id,
        )
    )
    request.status = "submitted"
    await session.commit()

    push_followup_refresh(obj_internal_key, user_id, **kwargs)


async def started_analysis(request_id, session):
    """Whether a request is measured by an analysis."""
    from ..models import FacilityTransactionRequest

    data = await session.scalars(
        sa.select(FacilityTransactionRequest.data).where(
            FacilityTransactionRequest.followup_request_id == request_id
        )
    )
    return any("analysis_id" in (d or {}) for d in data)


async def delete(request, session, **kwargs):
    """Delete a request, its analysis included."""
    from ..models import FacilityTransactionRequest, FollowupRequest, ObjAnalysis

    request = await session.scalar(
        sa.select(FollowupRequest)
        .where(FollowupRequest.id == request.id)
        .options(selectinload(FollowupRequest.obj))
    )
    if request.status.startswith("complete"):
        raise ValueError("Request already complete. Cannot delete.")

    last_modified_by_id = request.last_modified_by_id
    obj_internal_key = request.obj.internal_key

    analyses = await session.scalars(
        sa.select(ObjAnalysis).where(
            ObjAnalysis.id.in_(
                sa.select(
                    FacilityTransactionRequest.data["analysis_id"].as_integer()
                ).where(FacilityTransactionRequest.followup_request_id == request.id)
            )
        )
    )
    for analysis in analyses.unique().all():
        await session.delete(analysis)
    await session.execute(
        sa.delete(FacilityTransactionRequest).where(
            FacilityTransactionRequest.followup_request_id == request.id
        )
    )
    await session.delete(request)
    await session.commit()

    push_followup_refresh(obj_internal_key, last_modified_by_id, **kwargs)
