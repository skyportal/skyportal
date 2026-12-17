import zipfile
from datetime import timedelta
from io import BytesIO

import aiohttp
import astropy.units as u
import pandas as pd
import sqlalchemy as sa
from astropy.time import Time
from sqlalchemy.orm import selectinload

from baselayer.app.env import load_env
from baselayer.app.flow import Flow

from ..utils import http
from ..utils.naive_datetime import utcnow_naive
from ..utils.spherex import VISIT_GAP_DAYS
from . import FollowUpAPI
from .interface import push_followup_refresh

env, cfg = load_env()

SPHEREX_URL = cfg["app.spherex_endpoint"]

SPECTRUM_ORIGIN = "SPHEREx forced photometry"
DEFAULT_DAILY_LIMIT = 50


def commit_spectra(archive, request, session):
    """Save the measurements of a completed SPHEREx job, as one spectrum per visit.

    Parameters
    ----------
    archive : bytes
        The zip file returned by the SPHEREx service.
    request : skyportal.models.FollowupRequest
        The request the job was submitted for.
    session : sqlalchemy.orm.session.Session
        Database session for this transaction

    Returns
    -------
    str
        The status of the request once its spectra are saved.
    """

    from ..models import Group, Spectrum

    with zipfile.ZipFile(BytesIO(archive)) as files:
        name = next(
            (
                name
                for name in files.namelist()
                if "spectrum_" in name and name.endswith(".csv")
            ),
            None,
        )
        if name is None:
            return "complete: no SPHEREx data for this request"
        with files.open(name) as file:
            measurements = pd.read_csv(file).sort_values("mjd")

    allocation = request.allocation
    groups = session.scalars(
        sa.select(Group).where(
            Group.id.in_(
                {allocation.group_id, *(allocation.default_share_group_ids or [])}
            )
        )
    ).all()

    n_spectra = 0
    visits = (measurements["mjd"].diff() > VISIT_GAP_DAYS).cumsum()
    for _, visit in measurements.groupby(visits):
        usable = visit[
            ~visit["flagged"]
            & visit["flux_bkgsub_jy"].notna()
            & (visit["flux_bkgsub_err_jy"] > 0)
        ].sort_values("wavelength_um")
        if usable.empty:
            continue

        wavelengths = usable["wavelength_um"].to_numpy() * 1e4
        fluxes, errors = (
            (usable[column].to_numpy() * u.Jy)
            .to(
                u.erg / u.s / u.cm**2 / u.AA,
                u.spectral_density(wavelengths * u.AA),
            )
            .value
            for column in ("flux_bkgsub_jy", "flux_bkgsub_err_jy")
        )
        first_mjd, last_mjd = visit["mjd"].min(), visit["mjd"].max()
        start, end, observed_at = (
            Time(mjd, format="mjd").to_datetime()
            for mjd in (first_mjd, last_mjd, usable["mjd"].median())
        )

        # Requesting again fills in a visit that was still in progress.
        saved_spectra = session.scalars(
            sa.select(Spectrum).where(
                Spectrum.obj_id == request.obj_id,
                Spectrum.instrument_id == allocation.instrument_id,
                Spectrum.origin == SPECTRUM_ORIGIN,
                Spectrum.observed_at.between(start, end),
            )
        ).all()
        spectrum = max(
            (
                saved
                for saved in saved_spectra
                if min(saved.altdata["mjd"]) >= first_mjd
                and max(saved.altdata["mjd"]) <= last_mjd
            ),
            key=lambda saved: len(saved.altdata["mjd"]),
            default=None,
        )
        if spectrum is None:
            spectrum = Spectrum(
                obj_id=request.obj_id,
                instrument_id=allocation.instrument_id,
                origin=SPECTRUM_ORIGIN,
                owner_id=request.requester_id,
                followup_request_id=request.id,
                units="erg/s/cm/cm/AA",
            )
            session.add(spectrum)
        spectrum.wavelengths = wavelengths
        spectrum.fluxes = fluxes
        spectrum.errors = errors
        spectrum.observed_at = observed_at
        spectrum.altdata = {
            "mjd": usable["mjd"].tolist(),
            "bandwidth_um": usable["bandwidth_um"].tolist(),
        }
        spectrum.groups = list({*spectrum.groups, *groups})
        n_spectra += 1

    session.commit()

    if n_spectra == 0:
        return "complete: no usable SPHEREx data for this request"

    flow = Flow()
    flow.push(
        "*",
        "skyportal/REFRESH_SOURCE",
        payload={"obj_key": request.obj.internal_key},
    )
    flow.push(
        "*",
        "skyportal/REFRESH_SOURCE_SPECTRA",
        payload={"obj_internal_key": request.obj.internal_key},
    )
    return f"complete: {n_spectra} {'spectrum' if n_spectra == 1 else 'spectra'} saved"


class SPHEREXAPI(FollowUpAPI):
    """An interface to SPHEREx forced photometry."""

    @staticmethod
    async def submit(request, session, **kwargs):
        """Submit a forced photometry request to the SPHEREx service.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to add to the queue and the SkyPortal database.
        session: sqlalchemy.Session
            Database session for this transaction
        """

        from ..models import (
            FacilityTransaction,
            FacilityTransactionRequest,
            FollowupRequest,
        )

        request = await session.scalar(
            sa.select(FollowupRequest)
            .where(FollowupRequest.id == request.id)
            .options(
                selectinload(FollowupRequest.allocation),
                selectinload(FollowupRequest.obj),
            )
        )

        altdata = request.allocation.altdata
        if not altdata:
            raise ValueError("Missing allocation information.")

        url = f"{SPHEREX_URL}/submit"
        daily_limit = altdata.get("daily_limit", DEFAULT_DAILY_LIMIT)
        n_submitted = await session.scalar(
            sa.select(sa.func.count(FacilityTransaction.id)).where(
                FacilityTransaction.created_at > utcnow_naive() - timedelta(days=1),
                FacilityTransaction.request["url"].astext == url,
                FacilityTransaction.response["ok"].as_boolean(),
            )
        )
        if n_submitted >= daily_limit:
            raise ValueError(
                f"the limit of {daily_limit} SPHEREx requests per day is reached, "
                "try again later"
            )

        target = {
            "targetname": request.obj_id,
            "ra": request.obj.ra,
            "dec": request.obj.dec,
        }
        start_date = request.payload.get("start_date")
        end_date = request.payload.get("end_date")
        if start_date:
            target["mjd_min"] = Time(start_date).mjd
        if end_date:
            target["mjd_max"] = Time(end_date).mjd + 1
        if start_date and end_date and target["mjd_min"] >= target["mjd_max"]:
            raise ValueError("start_date must come before end_date")

        payload = {"targets": [target]}
        async with aiohttp.ClientSession() as http_session:
            async with http_session.post(
                url,
                json=payload,
                auth=aiohttp.BasicAuth(altdata["username"], altdata["password"]),
            ) as r:
                content = await r.text()
                if r.ok:
                    request.status = "submitted"
                    job = await r.json()
                    session.add(
                        FacilityTransactionRequest(
                            method="GET",
                            endpoint=f"{SPHEREX_URL}/job/{job['id']}",
                            followup_request_id=request.id,
                            initiator_id=request.last_modified_by_id,
                        )
                    )
                else:
                    request.status = f"rejected: {content}"

        session.add(
            FacilityTransaction(
                request=http.serialize_aiohttp_request("POST", url, body=payload),
                response=await http.serialize_aiohttp_response(r, content),
                followup_request=request,
                initiator_id=request.last_modified_by_id,
            )
        )

        push_followup_refresh(
            request.obj.internal_key, request.last_modified_by_id, **kwargs
        )

    @staticmethod
    async def delete(request, session, **kwargs):
        """Delete a SPHEREx forced photometry request.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to delete from the queue and the SkyPortal database.
        session: sqlalchemy.Session
            Database session for this transaction
        """

        from ..models import FacilityTransactionRequest, FollowupRequest

        request = await session.scalar(
            sa.select(FollowupRequest)
            .where(FollowupRequest.id == request.id)
            .options(selectinload(FollowupRequest.obj))
        )
        if request.status.startswith("complete"):
            raise ValueError("Request already complete. Cannot delete.")

        last_modified_by_id = request.last_modified_by_id
        obj_internal_key = request.obj.internal_key

        await session.execute(
            sa.delete(FacilityTransactionRequest).where(
                FacilityTransactionRequest.followup_request_id == request.id
            )
        )
        await session.delete(request)
        await session.commit()

        push_followup_refresh(obj_internal_key, last_modified_by_id, **kwargs)

    form_json_schema_forced_photometry = {
        "type": "object",
        "description": (
            "Measures the 0.75 to 5 micron flux in every SPHEREx image of this "
            "position. Each visit, about one every six months, is saved as a spectrum. "
            "Near the ecliptic poles, set a short date range or the request times out."
        ),
        "properties": {
            "start_date": {
                "type": "string",
                "format": "date",
                "title": "Start Date (UT, optional)",
            },
            "end_date": {
                "type": "string",
                "format": "date",
                "title": "End Date (UT, optional)",
            },
        },
    }

    ui_json_schema = {}

    form_json_schema_altdata = {
        "type": "object",
        "properties": {
            "username": {
                "type": "string",
                "title": "Username",
            },
            "password": {
                "type": "string",
                "title": "Password",
            },
            "daily_limit": {
                "type": "integer",
                "title": "Requests per day",
                "default": DEFAULT_DAILY_LIMIT,
            },
        },
        "required": ["username", "password"],
    }
