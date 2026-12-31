import asyncio
import functools
import html
import json
import urllib
from datetime import timedelta

import aiohttp
import numpy as np
import pandas as pd
import requests
import sqlalchemy as sa
from aiohttp import BasicAuth
from astropy.io import ascii
from astropy.time import Time
from marshmallow.exceptions import ValidationError
from requests import Session
from requests.adapters import HTTPAdapter
from requests.auth import HTTPBasicAuth
from sqlalchemy.orm import selectinload
from tornado.ioloop import IOLoop
from urllib3.util import Retry

from baselayer.app import models as baselayer_models
from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.log import make_log

from ..utils import http
from ..utils.app import get_app_base_url
from ..utils.email import button, send_email
from ..utils.naive_datetime import utcnow_naive
from . import MMAAPI, FollowUpAPI, analysis_photometry
from .interface import push_followup_refresh

env, cfg = load_env()


if cfg["app.ztf.port"] is None:
    ZTF_URL = f"{cfg['app.ztf.protocol']}://{cfg['app.ztf.host']}"
else:
    ZTF_URL = f"{cfg['app.ztf.protocol']}://{cfg['app.ztf.host']}:{cfg['app.ztf.port']}"

ZTF_FORCED_URL = cfg["app.ztf_forced_endpoint"]

bands = {"g": 1, "ztfg": 1, "r": 2, "ztfr": 2, "i": 3, "ztfi": 3}
inv_bands = {1: "ztfg", 2: "ztfr", 3: "ztfi"}

log = make_log("facility_apis/ztf")


class ZTFRequest:
    """A dictionary structure for ZTF ToO requests."""

    async def _build_triggered_payload(self, request, session):
        """Payload json for ZTF object queue requests.

        Parameters
        ----------

        request : skyportal.models.FollowupRequest
            The request to add to the observation queue and the SkyPortal database.
        session: sqlalchemy.Session
            Database session for this transaction

        Returns
        ----------
        payload : json
            payload for requests.
        """

        from ..models import Allocation, InstrumentField

        allocation = await session.scalar(
            sa.select(Allocation)
            .where(Allocation.id == request.allocation_id)
            .options(selectinload(Allocation.instrument))
        )
        instrument = allocation.instrument

        start_mjd = Time(request.payload["start_date"], format="iso").mjd
        end_mjd = Time(request.payload["end_date"], format="iso").mjd

        json_data = {
            "queue_name": "ToO_" + request.payload["queue_name"],
            "validity_window_mjd": [start_mjd, end_mjd],
        }

        if request.payload["program_id"] == "Partnership":
            program_id = 2
        elif request.payload["program_id"] == "Caltech":
            program_id = 3
        else:
            raise ValueError("Unknown program.")

        targets = []
        cnt = 1
        for filt in request.payload["filters"].split(","):
            filter_id = bands[filt]
            for field_id in request.payload["field_ids"].split(","):
                field_id = int(field_id)

                field = await session.scalar(
                    sa.select(InstrumentField).where(
                        InstrumentField.instrument_id == instrument.id,
                        InstrumentField.field_id == field_id,
                    )
                )

                if field is None:
                    raise ValueError(f"Could not find field {field_id} in instrument.")

                target = {
                    "request_id": cnt,
                    "program_id": program_id,
                    "field_id": field_id,
                    "ra": field.ra,
                    "dec": field.dec,
                    "filter_id": filter_id,
                    "exposure_time": float(request.payload["exposure_time"]),
                    "program_pi": "Kulkarni" + "/" + request.requester.username,
                    "subprogram_name": "ToO_" + request.payload["subprogram_name"],
                }
                targets.append(target)
                cnt = cnt + 1

        json_data["targets"] = targets
        return json_data

    async def _build_forced_payload(self, request, session):
        """Payload json for ZTF object queue requests.

        Parameters
        ----------

        request : skyportal.models.FollowupRequest
            The request to add to the IPAC forced photometry queue and the SkyPortal database.
        session: sqlalchemy.Session
            Database session for this transaction

        Returns
        ----------
        payload : json
            payload for requests.
        error : str
            error message if the request is invalid.
        """
        from ..models import Photometry

        error = None

        start_jd = Time(request.payload["start_date"], format="iso").jd
        end_jd = Time(request.payload["end_date"], format="iso").jd

        target = {
            "jdstart": start_jd,
            "jdend": end_jd,
            "ra": None,
            "dec": None,
        }

        ra, dec = None, None
        position = request.payload.get("position", "Source (object's coordinates)")
        if "Flux weighted centroid" in position:
            # here we query the database to get the all the photometry rows for the object that:
            # 1. belong to an instrument with data stream(s)
            # 2. have a non-null flux value
            # 3. have a non-null flux error value
            # 4. have coordinates (ra and dec)
            # 5. do not have "fp" in the origin column
            # 6. have abs(snr) = abs(flux/fluxerr) > 3
            # eager-load streams since async sessions raise on lazy access
            photometry = (
                await session.scalars(
                    sa.select(Photometry)
                    .where(
                        sa.and_(
                            Photometry.obj_id == request.obj.id,
                            ~Photometry.origin.ilike("%fp%"),
                        )
                    )
                    .options(selectinload(Photometry.streams))
                )
            ).all()
            additional_constraints = []
            if "alert photometry only" in position:
                additional_constraints.append(lambda p: p and len(p.streams) > 0)
            if "ZTF alert photometry only" in position:
                ztf_instrument_id = request.allocation.instrument_id
                additional_constraints.append(
                    lambda p: p and p.instrument_id == ztf_instrument_id
                )
            photometry = [
                (p.ra, p.dec, p.flux, p.fluxerr)
                for p in photometry
                if not np.isnan(p.flux)
                and not np.isnan(p.fluxerr)
                and not np.isnan(p.ra)
                and not np.isnan(p.dec)
                and len(p.streams) > 0
                and all(constraint(p) for constraint in additional_constraints)
            ]
            if len(photometry) > 0:
                # calculate the weighted centroid based on the object's photometry
                ras, decs, flux, fluxerr = np.array(photometry).T
                snr = np.abs(flux / fluxerr)

                # only keep the ras, decs, flux, and fluxerr where the snr is above 3
                snr_cut_indices = np.where(snr > 3)
                if len(snr_cut_indices[0]) == 0:
                    error = "No photometry found that meets the criteria for flux weighted centroid calculation (all snr < 3)."
                    return target, error

                ras, decs, flux, fluxerr, snr = (
                    ras[snr_cut_indices],
                    decs[snr_cut_indices],
                    flux[snr_cut_indices],
                    fluxerr[snr_cut_indices],
                    snr[snr_cut_indices],
                )
                ra, dec = (
                    np.sum(ras * snr) / np.sum(snr),
                    np.sum(decs * snr) / np.sum(snr),
                )

                if np.isnan(ra) or np.isnan(dec):
                    error = (
                        "Could not compute the flux weighted centroid for the object."
                    )
                    return target, error
            else:
                error = "No photometry found that meets the criteria for flux weighted centroid calculation."
                return target, error

        elif "Source (object's coordinates)" in position:
            ra, dec = request.obj.ra, request.obj.dec
        else:
            error = "Unknown position type."
            return target, error

        target["ra"] = ra
        target["dec"] = dec

        return target, error

    def _build_observation_plan_payload(self, request):
        """Payload json for ZTF observation plan queue requests.

        Parameters
        ----------

        request: skyportal.models.ObservationPlanRequest
            The request to add to the queue and the SkyPortal database.

        Returns
        ----------
        payload: json
            payload for requests.
        """

        start_mjd = Time(request.payload["start_date"], format="iso").mjd
        end_mjd = Time(request.payload["end_date"], format="iso").mjd

        json_data = {
            "queue_name": "ToO_" + request.payload["queue_name"],
            "validity_window_mjd": [start_mjd, end_mjd],
        }

        if request.payload["program_id"] == "Partnership":
            program_id = 2
        elif request.payload["program_id"] == "Caltech":
            program_id = 3
        else:
            raise ValueError("Unknown program.")

        # One observation plan per request
        if not len(request.observation_plans) == 1:
            raise ValueError("Should be one observation plan for this request.")

        observation_plan = request.observation_plans[0]
        planned_observations = observation_plan.planned_observations

        if len(planned_observations) == 0:
            raise ValueError("Cannot submit observing plan with no observations.")

        targets = []
        cnt = 1
        for obs in planned_observations:
            filter_id = bands[obs.filt]
            target = {
                "request_id": cnt,
                "program_id": program_id,
                "field_id": obs.field.field_id,
                "ra": obs.field.ra,
                "dec": obs.field.dec,
                "filter_id": filter_id,
                "exposure_time": obs.exposure_time,
                "program_pi": "Kulkarni" + "/" + request.requester.username,
                "subprogram_name": "ToO_" + request.payload["subprogram_name"],
            }
            targets.append(target)
            cnt = cnt + 1

        json_data["targets"] = targets

        return json_data


def _parse_forced_photometry(content):
    from ..models.photometry import PHOT_ZP
    from ..models.schema import PHOT_DETECTION_THRESHOLD

    df = ascii.read(content, header_start=0, data_start=1, comment="#").to_pandas()
    df.columns = df.columns.str.replace(",", "")
    columns = {
        "jd": "mjd",
        "forcediffimflux": "flux",
        "forcediffimfluxunc": "fluxerr",
        "diffmaglim": "limiting_mag",
        "zpdiff": "zp",
    }
    if not {*columns, "filter", "procstatus"}.issubset(df.columns):
        raise ValueError("Missing expected column")

    df = df.loc[df["procstatus"].astype(str).str.strip() == "0"].rename(columns=columns)
    for name in columns.values():
        df[name] = (
            pd.to_numeric(df[name], errors="coerce")
            .astype(float)
            .replace([np.inf, -np.inf], np.nan)
        )

    measured = df["flux"].notna() & (df["fluxerr"] > 0) & df["zp"].notna()
    df = df.loc[df["mjd"].notna() & (measured | df["limiting_mag"].notna())].copy()
    unmeasured = ~measured.reindex(df.index)
    # A reported depth can still represent an epoch without a usable flux.
    df.loc[unmeasured, "flux"] = np.nan
    df.loc[unmeasured, "zp"] = PHOT_ZP
    df.loc[unmeasured, "fluxerr"] = (
        10 ** (-0.4 * (df.loc[unmeasured, "limiting_mag"] - PHOT_ZP))
        / PHOT_DETECTION_THRESHOLD
    )

    df["mjd"] = Time(df["mjd"], format="jd").mjd
    df["filter"] = df["filter"].str.replace("_", "").str.lower()
    payload = (
        df[[*columns.values(), "filter"]]
        .astype(object)
        .where(lambda frame: frame.notna(), None)
        .to_dict(orient="list")
    )
    if "rfid" in df:
        rfid = pd.to_numeric(df["rfid"], errors="coerce")
        payload["altdata"] = [
            {"rfid": int(value)} if np.isfinite(value) and value > 0 else {}
            for value in rfid
        ]
    return payload


# The most that the ztf_forced_phot analysis service measures in a filter.
MAX_IMAGES = 300
MAX_STACK_DAYS = 365


async def submit_forced_analysis(request, session, **kwargs):
    """Measure a request with the ztf_forced_phot analysis service."""
    target, error = await ZTFRequest()._build_forced_payload(request, session)
    if error:
        raise ValueError(error)
    stack_days = request.payload.get("stack_days") or 0
    if not 0 <= stack_days <= MAX_STACK_DAYS:
        raise ValueError(f"stack_days must be between 0 and {MAX_STACK_DAYS}")
    altdata = request.allocation.altdata
    login = {key: altdata.get(key) for key in ("irsa_username", "irsa_password")}
    await analysis_photometry.submit(
        request,
        session,
        {
            **analysis_photometry.analysis_dates(request.payload),
            "max_images": MAX_IMAGES,
            "stack_days": stack_days,
        },
        unstored_inputs={
            "obj": {"id": request.obj_id, "ra": target["ra"], "dec": target["dec"]},
            **{key: value for key, value in login.items() if value},
        },
        **kwargs,
    )


RECENT_JOBS_QUERY = {"option": "All recent jobs", "action": "Query Database"}


def ipac_login(altdata):
    return {"email": altdata["ipac_email"], "userpass": altdata["ipac_userpass"]}


def queue_request_args(req, altdata):
    """The HTTP call listing the forced photometry jobs of the IPAC account."""
    # The login comes from the allocation because `req` is readable through the API.
    # Any query in the endpoint would repeat it.
    return {
        "method": req.method,
        "url": req.endpoint.split("?")[0],
        "json": req.data,
        "params": {**RECENT_JOBS_QUERY, **ipac_login(altdata)},
        "auth": HTTPBasicAuth(altdata["ipac_http_user"], altdata["ipac_http_password"]),
    }


def commit_photometry(
    url,
    altdata,
    request_id,
    instrument_id,
    user_id,
    parent_session=None,
    duplicates="error",
):
    """
    Commits ZTF forced photometry to the database

    Parameters
    ----------
    url : str
        ZTF forced photometry service data file location.
    altdata: dict
        Contains ZTF photometry api_token for the user
    request_id : int
        FollowupRequest SkyPortal ID
    instrument_id : int
        Instrument SkyPortal ID
    user_id : int
        User SkyPortal ID
    parent_session : sqlalchemy.orm.session.Session
        SQLAlchemy session object. If None, a new session is created.
    """

    from ..models import FollowupRequest, Instrument, new_session

    session = new_session() if parent_session is None else parent_session

    try:
        request = session.get(FollowupRequest, request_id)
        instrument = session.get(Instrument, instrument_id)
        allocation = request.allocation
        if not allocation:
            raise ValueError("Missing request's allocation information.")

        r = requests.get(
            url,
            auth=HTTPBasicAuth(
                altdata["ipac_http_user"], altdata["ipac_http_password"]
            ),
        )
        photometry = _parse_forced_photometry(r.content.decode())

        # data is visible to the group attached to the allocation
        # as well as to any of the allocation's default share groups
        data_out = {
            "obj_id": request.obj_id,
            "instrument_id": instrument.id,
            "group_ids": list(
                set(
                    [allocation.group_id]
                    + (
                        allocation.default_share_group_ids
                        if allocation.default_share_group_ids
                        else []
                    )
                )
            ),
            "magsys": "ab",
            "origin": "fp",
            **photometry,
        }

        import asyncio

        from skyportal.handlers.api.photometry import commit_external_photometry

        if photometry["mjd"]:
            # add_external_photometry is async; bridge to it from this sync
            # facility worker. The request's obj is already saved, so the
            # bridge's separate session sees it.
            ids = asyncio.run(
                commit_external_photometry(
                    data_out,
                    user_id,
                    duplicates=duplicates,
                    refresh=True,
                    update_flux=True,
                )
            )
            if ids is None:
                raise ValueError("Failed to commit photometry")
            request.status = "Photometry committed to database"
        else:
            request.status = "No photometry to commit to database"

        session.add(request)
        session.commit()

        flow = Flow()
        flow.push(
            "*",
            "skyportal/REFRESH_SOURCE",
            payload={"obj_key": request.obj.internal_key},
        )
    except Exception as e:
        session.rollback()
        raise Exception(f"Unable to commit photometry for {request_id}: {e}")
    finally:
        if parent_session is None:
            session.close()


async def notify_queue_submission(altdata, payload, requester, target, url):
    recipients = [
        address.strip()
        for address in (altdata.get("too_notification_emails") or "").split(",")
        if address.strip()
    ]
    if not recipients or cfg.get("email_service") not in ("sendgrid", "smtp"):
        return

    targets = payload["targets"]
    queue_name = payload["queue_name"]
    start, end = (
        Time(mjd, format="mjd").iso[:16] for mjd in payload["validity_window_mjd"]
    )
    subprograms = sorted({t["subprogram_name"] for t in targets})
    fields = sorted({t["field_id"] for t in targets})
    filters = sorted({inv_bands[t["filter_id"]] for t in targets})
    hours = sum(t["exposure_time"] for t in targets) / 3600

    body = (
        f"<h3>New ZTF ToO queue: {html.escape(queue_name)}</h3>"
        "<ul>"
        f"<li>Submitted by {html.escape(requester)} for {html.escape(target)}</li>"
        f"<li>Subprogram: {html.escape(', '.join(subprograms))}</li>"
        f"<li>{len(targets)} exposures ({hours:.2f} h) in {', '.join(filters)}</li>"
        f"<li>Fields: {', '.join(map(str, fields))}</li>"
        f"<li>Valid from {start} to {end} UTC</li>"
        "</ul>" + button(url, f"View on {cfg['app.title']}")
    )

    try:
        await asyncio.to_thread(
            send_email, recipients, f"ZTF ToO queue submitted: {queue_name}", body
        )
    except Exception as e:
        log(f"Could not send the email for ZTF queue {queue_name}: {e}")


class ZTFAPI(FollowUpAPI):
    """An interface to ZTF operations."""

    @staticmethod
    async def delete(request, session, **kwargs):
        """Delete a follow-up request from ZTF queue.

        Parameters
        ----------
        request : skyportal.models.FollowupRequest
            The request to delete from the queue and the SkyPortal database.
        session: sqlalchemy.Session
            Database session for this transaction
        """

        from ..models import (
            Allocation,
            FacilityTransaction,
            FacilityTransactionRequest,
            FollowupRequest,
        )

        # Reload with the lazy chains this method walks eager-loaded, since
        # async sessions raise on implicit lazy loads.
        request = await session.scalar(
            sa.select(FollowupRequest)
            .where(FollowupRequest.id == request.id)
            .options(
                selectinload(FollowupRequest.allocation).selectinload(
                    Allocation.instrument
                ),
                selectinload(FollowupRequest.obj),
                selectinload(FollowupRequest.requester),
                selectinload(FollowupRequest.transactions),
            )
        )

        if await analysis_photometry.started_analysis(request.id, session):
            await analysis_photometry.delete(request, session, **kwargs)
            return

        last_modified_by_id = request.last_modified_by_id
        obj_internal_key = request.obj.internal_key

        # this happens for failed submissions
        # just go ahead and delete
        if len(request.transactions) == 0:
            await session.execute(
                sa.delete(FollowupRequest).where(FollowupRequest.id == request.id)
            )
            await session.commit()
        elif request.payload["request_type"] == "triggered":
            altdata = request.allocation.altdata
            if not altdata:
                raise ValueError("Missing allocation information.")

            queue_name = "ToO_" + request.payload["queue_name"]

            headers = {"Authorization": f"Bearer {altdata['access_token']}"}

            payload = {"queue_name": queue_name, "user": request.requester.username}

            url = urllib.parse.urljoin(ZTF_URL, "api/triggers/ztf")
            async with aiohttp.ClientSession() as http_session:
                async with http_session.delete(url, json=payload, headers=headers) as r:
                    content = await r.text()
                    status = r.status
            if status == 200:
                request.status = "deleted"
            else:
                request.status = f"rejected: {content}"

            transaction = FacilityTransaction(
                request=http.serialize_aiohttp_request("DELETE", url, headers, payload),
                response=await http.serialize_aiohttp_response(r, content),
                followup_request=request,
                initiator_id=request.last_modified_by_id,
            )
            session.add(transaction)
        elif request.payload["request_type"] == "forced_photometry":
            transaction = await session.scalar(
                sa.select(FacilityTransactionRequest).where(
                    FacilityTransactionRequest.followup_request_id == request.id
                )
            )
            if transaction is not None:
                # ZTF returning data is not a commit; the status records that.
                if request.status.startswith("Photometry committed"):
                    raise ValueError("Request already complete. Cannot delete.")
                await session.delete(transaction)
            await session.delete(request)
            await session.commit()
            log(f"Deleted request {request.id} from ZTF queue.")
        else:
            raise ValueError("Unknown request type.")

        push_followup_refresh(obj_internal_key, last_modified_by_id, **kwargs)

    # subclasses *must* implement the method below
    @staticmethod
    async def submit(request, session, **kwargs):
        """Submit a follow-up request to ZTF.

        Parameters
        ----------
        request : skyportal.models.FollowupRequest
            The request to add to the queue and the SkyPortal database.
        session: sqlalchemy.Session
            Database session for this transaction
        """

        from ..models import (
            Allocation,
            FacilityTransaction,
            FacilityTransactionRequest,
            FollowupRequest,
        )

        # Reload with the lazy chains this method (and the payload builders)
        # walk eager-loaded, since async sessions raise on implicit lazy loads.
        request = await session.scalar(
            sa.select(FollowupRequest)
            .where(FollowupRequest.id == request.id)
            .options(
                selectinload(FollowupRequest.allocation).selectinload(
                    Allocation.instrument
                ),
                selectinload(FollowupRequest.obj),
                selectinload(FollowupRequest.requester),
            )
        )

        req = ZTFRequest()

        altdata = request.allocation.altdata
        if not altdata:
            raise ValueError("Missing allocation information.")

        forced = request.payload["request_type"] == "forced_photometry"
        if forced and altdata.get("analysis_service_id") is not None:
            await submit_forced_analysis(request, session, **kwargs)
            return
        if forced and request.payload.get("stack_days"):
            raise ValueError(
                "Stacking needs an allocation with a ztf_forced_phot analysis service"
            )

        if request.payload["request_type"] == "triggered":
            requestgroup = await req._build_triggered_payload(request, session)
            url = urllib.parse.urljoin(ZTF_URL, "api/triggers/ztf")
        elif request.payload["request_type"] == "forced_photometry":
            requestgroup, error = await req._build_forced_payload(request, session)
            if error:
                raise ValueError(error)
            params = urllib.parse.urlencode({**requestgroup, **ipac_login(altdata)})
            url = f"{ZTF_FORCED_URL}/cgi-bin/requestForcedPhotometry.cgi?{params}"

        if request.payload["request_type"] == "triggered":
            headers = {"Authorization": f"Bearer {altdata['access_token']}"}

            payload = {
                "targets": requestgroup["targets"],
                "queue_name": requestgroup["queue_name"],
                "validity_window_mjd": requestgroup["validity_window_mjd"],
                "queue_type": "list",
                "user": request.requester.username,
            }

            url = urllib.parse.urljoin(ZTF_URL, "api/triggers/ztf")
            async with aiohttp.ClientSession() as http_session:
                async with http_session.put(url, json=payload, headers=headers) as r:
                    content = await r.text()
                    status = r.status
            transaction_request = http.serialize_aiohttp_request(
                "PUT", url, headers, payload
            )
        elif request.payload["request_type"] == "forced_photometry":
            async with aiohttp.ClientSession() as http_session:
                async with http_session.get(
                    url,
                    auth=BasicAuth(
                        altdata["ipac_http_user"], altdata["ipac_http_password"]
                    ),
                ) as r:
                    content = await r.text()
                    status = r.status
            transaction_request = http.serialize_aiohttp_request("GET", url)

        if status == 200:
            request.status = "submitted"

            if request.payload["request_type"] == "triggered":
                await notify_queue_submission(
                    altdata,
                    payload,
                    request.requester.username,
                    f"source {request.obj.id}",
                    f"{get_app_base_url()}/source/{request.obj.id}",
                )

            if request.payload["request_type"] == "forced_photometry":
                request_body = {
                    "method": "GET",
                    "endpoint": f"{ZTF_FORCED_URL}/cgi-bin/getForcedPhotometryRequests.cgi",
                    "params": RECENT_JOBS_QUERY,
                    "data": requestgroup,
                    "followup_request_id": request.id,
                    "initiator_id": request.last_modified_by_id,
                }
                try:
                    facility_request = FacilityTransactionRequest(**request_body)
                except ValidationError as e:
                    raise ValidationError(
                        f"Invalid/missing parameters: {e.normalized_messages()}"
                    )

                session.add(facility_request)
                await session.commit()
        else:
            request.status = f"rejected: {content}"

        transaction = FacilityTransaction(
            request=transaction_request,
            response=await http.serialize_aiohttp_response(r, content),
            followup_request=request,
            initiator_id=request.last_modified_by_id,
        )

        session.add(transaction)

        push_followup_refresh(
            request.obj.internal_key, request.last_modified_by_id, **kwargs
        )

    # split the form above (that has triggered, and forced_photometry) into two forms
    form_json_schema = {
        "type": "object",
        "properties": {
            "request_type": {
                "type": "string",
                "enum": ["triggered"],
                "default": "triggered",
            },
            "start_date": {
                "type": "string",
                "default": str(utcnow_naive()).replace("T", ""),
                "title": "Start Date (UT)",
            },
            "end_date": {
                "type": "string",
                "title": "End Date (UT)",
                "default": str(utcnow_naive() + timedelta(days=1)).replace("T", ""),
            },
            "program_id": {
                "type": "string",
                "enum": ["Partnership", "Caltech"],
                "default": "Partnership",
            },
            "subprogram_name": {
                "type": "string",
                "enum": ["GW", "GRB", "Neutrino", "SolarSystem", "Other"],
                "default": "GRB",
            },
            "exposure_time": {"type": "string", "default": "300"},
            "filters": {"type": "string", "default": "g,r,i"},
            "field_ids": {"type": "string", "default": "699,700"},
            "queue_name": {
                "type": "string",
                "default": utcnow_naive(),
            },
        },
        "required": [
            "start_date",
            "end_date",
        ],
    }

    form_json_schema_forced_photometry = {
        "type": "object",
        "properties": {
            "request_type": {
                "type": "string",
                "enum": ["forced_photometry"],
                "default": "forced_photometry",
            },
            "position": {
                "type": "string",
                "enum": [
                    "Source (object's coordinates)",
                    "Flux weighted centroid",
                    "Flux weighted centroid (alert photometry only)",
                    "Flux weighted centroid (ZTF alert photometry only)",
                ],
                "default": "Source (object's coordinates)",
            },
            "start_date": {
                "type": "string",
                "default": str(utcnow_naive() - timedelta(days=30)).replace("T", ""),
                "title": "Start Date (UT)",
            },
            "end_date": {
                "type": "string",
                "title": "End Date (UT)",
                "default": str(utcnow_naive()).replace("T", ""),
            },
            "stack_days": {
                "type": "number",
                "title": "Days to stack (0 for single images)",
                "description": (
                    "Averages the images in windows of this many days. Not for "
                    "allocations that send requests to IPAC."
                ),
                "default": 0,
                "minimum": 0,
                "maximum": MAX_STACK_DAYS,
            },
        },
        "required": [
            "start_date",
            "end_date",
        ],
    }

    form_json_schema_altdata = {
        "type": "object",
        "properties": {
            "ipac_http_user": {
                "type": "string",
                "title": "IPAC HTTP User",
            },
            "ipac_http_password": {
                "type": "string",
                "title": "IPAC HTTP Password",
            },
            "ipac_email": {
                "type": "string",
                "title": "IPAC Email",
            },
            "ipac_userpass": {
                "type": "string",
                "title": "IPAC User Password",
            },
            "analysis_service_id": {
                "type": "integer",
                "title": "ID of the ztf_forced_phot analysis service, to measure with it in place of IPAC",
            },
            "irsa_username": {
                "type": "string",
                "title": "IRSA Username, for images not yet public (ztf_forced_phot only)",
            },
            "irsa_password": {
                "type": "string",
                "title": "IRSA Password",
            },
            "access_token": {
                "type": "string",
                "title": "Access Token (from Kowalski)",
            },
            "too_notification_emails": {
                "type": "string",
                "title": "Emails notified of each ToO queue (comma-separated)",
            },
        },
    }

    # use the ui schema to hide the request type
    ui_json_schema = {
        "request_type": {"ui:widget": "hidden"},
    }


class ZTFMMAAPI(MMAAPI):
    """An interface to ZTF MMA operations."""

    # subclasses *must* implement the method below
    @staticmethod
    async def send(request, session):
        """Submit an EventObservationPlan to ZTF.

        Parameters
        ----------
        request : skyportal.models.ObservationPlanRequest
            The request to add to the queue and the SkyPortal database.
        """

        from ..models import (
            EventObservationPlan,
            FacilityTransaction,
            ObservationPlanRequest,
            PlannedObservation,
        )

        # Reload with the lazy chains _build_observation_plan_payload walks
        # eager-loaded, since async sessions raise on implicit lazy loads.
        request = await session.scalar(
            sa.select(ObservationPlanRequest)
            .where(ObservationPlanRequest.id == request.id)
            .options(
                selectinload(ObservationPlanRequest.allocation),
                selectinload(ObservationPlanRequest.requester),
                selectinload(ObservationPlanRequest.gcnevent),
                selectinload(ObservationPlanRequest.observation_plans)
                .selectinload(EventObservationPlan.planned_observations)
                .selectinload(PlannedObservation.field),
            )
        )

        req = ZTFRequest()
        requestgroup = req._build_observation_plan_payload(request)

        altdata = request.allocation.altdata
        if not altdata:
            raise ValueError("Missing allocation information.")

        if "access_token" not in altdata:
            raise ValueError("Missing access token in allocation information.")

        headers = {"Authorization": f"Bearer {altdata['access_token']}"}

        payload = {
            "targets": requestgroup["targets"],
            "queue_name": requestgroup["queue_name"],
            "validity_window_mjd": requestgroup["validity_window_mjd"],
            "queue_type": "list",
            "user": request.requester.username,
        }

        url = urllib.parse.urljoin(ZTF_URL, "api/triggers/ztf")
        async with aiohttp.ClientSession() as http_session:
            async with http_session.put(url, json=payload, headers=headers) as r:
                content = await r.text()
                status = r.status

        if status == 200:
            request.status = "submitted to telescope queue"
            event = request.gcnevent
            dateobs = event.dateobs.isoformat()
            await notify_queue_submission(
                altdata,
                payload,
                request.requester.username,
                f"GCN event {', '.join(event.aliases) or dateobs}",
                f"{get_app_base_url()}/gcn_events/{dateobs}",
            )
        else:
            request.status = f"rejected from telescope queue: {content}"

        transaction = FacilityTransaction(
            request=http.serialize_aiohttp_request("PUT", url, headers, payload),
            response=await http.serialize_aiohttp_response(r, content),
            observation_plan_request=request,
            initiator_id=request.last_modified_by_id,
        )

        session.add(transaction)

    @staticmethod
    async def remove(request):
        """Delete an EventObservationPlan from ZTF queue.

        Parameters
        ----------
        request : skyportal.models.ObservationPlanRequest
            The request to delete from the queue and the SkyPortal database.
        """

        from ..models import (
            Allocation,
            FacilityTransaction,
            ObservationPlanRequest,
        )

        # No session is passed; open our own async session and reload the
        # request with the lazy chains this method walks eager-loaded.
        async with baselayer_models.async_plain_session_factory() as session:
            request = await session.scalar(
                sa.select(ObservationPlanRequest)
                .where(ObservationPlanRequest.id == request.id)
                .options(
                    selectinload(ObservationPlanRequest.allocation).selectinload(
                        Allocation.instrument
                    ),
                    selectinload(ObservationPlanRequest.requester),
                    selectinload(ObservationPlanRequest.transactions),
                )
            )

            # this happens for failed submissions
            # just go ahead and delete
            if len(request.transactions) == 0:
                await session.execute(
                    sa.delete(ObservationPlanRequest).where(
                        ObservationPlanRequest.id == request.id
                    )
                )
                await session.commit()
                return

            altdata = request.allocation.altdata
            if not altdata:
                raise ValueError("Missing allocation information.")

            queue_name = "ToO_" + request.payload["queue_name"]
            headers = {"Authorization": f"Bearer {altdata['access_token']}"}

            payload = {"queue_name": queue_name, "user": request.requester.username}

            url = urllib.parse.urljoin(ZTF_URL, "api/triggers/ztf")
            async with aiohttp.ClientSession() as http_session:
                async with http_session.delete(url, json=payload, headers=headers) as r:
                    content = await r.text()
                    status = r.status
            if status == 200:
                request.status = "deleted from telescope queue"
            else:
                request.status = f"rejected: {content}"

            transaction = FacilityTransaction(
                request=http.serialize_aiohttp_request("DELETE", url, headers, payload),
                response=await http.serialize_aiohttp_response(r, content),
                observation_plan_request=request,
                initiator_id=request.last_modified_by_id,
            )

            session.add(transaction)
            await session.commit()

    @staticmethod
    async def queued(allocation, start_date=None, end_date=None, queues_only=False):
        """Retrieve queued observations by ZTF.

        Parameters
        ----------
        allocation : skyportal.models.Allocation
            The allocation with queue information.
        start_date : datetime.datetime
            Minimum time for observation request
        end_date : datetime.datetime
            Maximum time for observation request
        queues_only : bool
            Return only queues (do not commit observations to database)
        """

        altdata = allocation.altdata
        if not altdata:
            raise ValueError("Missing allocation information.")

        headers = {"Authorization": f"Bearer {altdata['access_token']}"}

        url = urllib.parse.urljoin(ZTF_URL, "api/triggers/ztf")
        async with aiohttp.ClientSession() as http_session:
            async with http_session.get(url, headers=headers, json={}) as r:
                content = await r.text()
                status = r.status

        if status == 200:
            df = pd.DataFrame(json.loads(content)["data"])
            queue_names = sorted(set(df["queue_name"]))

            if not queues_only:
                fetch_obs = functools.partial(
                    fetch_queued_observations,
                    allocation.instrument.id,
                    df,
                    start_date,
                    end_date,
                )
                IOLoop.current().run_in_executor(None, fetch_obs)
            return queue_names
        else:
            raise ValueError(f"Error querying for queued observations: {content}")

    @staticmethod
    async def remove_queue(allocation, queue_name, username):
        """Remove a queue from ZTF.

        Parameters
        ----------
        allocation : skyportal.models.Allocation
            The allocation with queue information.
        queue_name : str
            Remove a queue from ZTF
        username: str
            Username for the removal
        """
        from ..models import ObservationPlanRequest

        altdata = allocation.altdata
        if not altdata:
            raise ValueError("Missing allocation information.")

        headers = {"Authorization": f"Bearer {altdata['access_token']}"}
        payload = {"queue_name": queue_name, "user": username}

        url = urllib.parse.urljoin(ZTF_URL, "api/triggers/ztf")
        async with aiohttp.ClientSession() as http_session:
            async with http_session.delete(url, json=payload, headers=headers) as r:
                content = await r.text()
                status = r.status
        if status != 200:
            raise ValueError(f"Error deleting queue: {content}")

        # check if there is an observation plan request associated with this queue (same queue name)
        # if so, mark it as removed from queue
        try:
            async with baselayer_models.async_plain_session_factory() as session:
                observation_plan_request = await session.scalar(
                    sa.select(ObservationPlanRequest)
                    .where(
                        ObservationPlanRequest.payload["queue_name"] == queue_name,
                        ObservationPlanRequest.allocation_id == allocation.id,
                    )
                    .options(selectinload(ObservationPlanRequest.gcnevent))
                )
                if (
                    observation_plan_request
                    and observation_plan_request.status
                    == "submitted to telescope queue"
                ):
                    observation_plan_request.status = "deleted from telescope queue"
                    await session.commit()

                    flow = Flow()
                    flow.push(
                        "*",
                        "skyportal/REFRESH_GCNEVENT_OBSERVATION_PLAN_REQUESTS",
                        payload={
                            "gcnEvent_dateobs": observation_plan_request.gcnevent.dateobs
                        },
                    )
        except Exception as e:
            log(
                f"Error marking observation plan request (with same queue name) status as deleted from queue: {e}"
            )

    @staticmethod
    async def retrieve(allocation, start_date, end_date):
        """Retrieve executed observations by ZTF.

        Parameters
        ----------
        allocation : skyportal.models.Allocation
            The allocation with queue information.
        start_date : datetime.datetime
            Minimum time for observation request
        end_date : datetime.datetime
            Maximum time for observation request
        """

        altdata = allocation.altdata
        if not altdata:
            raise ValueError("Missing allocation information.")

        jd_start = Time(start_date, format="datetime").jd
        jd_end = Time(end_date, format="datetime").jd

        if jd_start > jd_end:
            raise ValueError("start_date must be before end_date.")

        s = Session()
        s.auth = (altdata["depot_username"], altdata["depot_password"])
        s.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=1)))

        fetch_obs = functools.partial(
            fetch_depot_observations,
            allocation.instrument.id,
            s,
            altdata["depot"],
            jd_start,
            jd_end,
        )

        IOLoop.current().run_in_executor(None, fetch_obs)

    @staticmethod
    async def send_skymap(allocation, payload):
        """Submit skymap queue to ZTF.

        Parameters
        ----------
        allocation : skyportal.models.Allocation
            The allocation with queue information.
        payload : object
            Skymap queue information to submit to instrument
        """

        altdata = allocation.altdata
        if not altdata:
            raise ValueError("Missing allocation information.")

        headers = {"Authorization": f"Bearer {altdata['access_token']}"}

        url = urllib.parse.urljoin(ZTF_URL, "api/triggers/ztfmma")

        async with aiohttp.ClientSession() as http_session:
            async with http_session.put(url, json=payload, headers=headers) as r:
                content = await r.text()
                status = r.status

        if status != 200:
            raise ValueError(f"rejected from skymap queue: {content}")

    @staticmethod
    async def queued_skymap(allocation):
        """Get all the skymap-based triggers name."""

        altdata = allocation.altdata
        if not altdata:
            raise ValueError("Missing allocation information.")

        headers = {"Authorization": f"Bearer {altdata['access_token']}"}

        url = urllib.parse.urljoin(ZTF_URL, "api/triggers/ztfmma")

        async with aiohttp.ClientSession() as http_session:
            async with http_session.get(url, headers=headers, json={}) as r:
                content = await r.text()
                status = r.status

        if status == 200:
            return [d["trigger_name"] for d in json.loads(content)["data"]]
        else:
            raise ValueError(f"Error querying for queued skymaps: {content}")

    @staticmethod
    async def remove_skymap(allocation, trigger_name, username=None):
        """Delete a skymap trigger by trigger_name."""
        altdata = allocation.altdata
        if not altdata:
            raise ValueError("Missing allocation information.")

        if trigger_name is None:
            raise ValueError("Missing trigger name.")

        if username is None:
            raise ValueError("Missing user information.")

        headers = {"Authorization": f"Bearer {altdata['access_token']}"}

        url = urllib.parse.urljoin(ZTF_URL, "api/triggers/ztfmma")

        payload = {"trigger_name": trigger_name, "user": username}

        async with aiohttp.ClientSession() as http_session:
            async with http_session.delete(url, json=payload, headers=headers) as r:
                content = await r.text()
                status = r.status

        if status != 200:
            raise ValueError(f"Error deleting skymap: {content}")

    def custom_json_schema(instrument, user, **kwargs):
        form_json_schema = MMAAPI.custom_json_schema(instrument, user, **kwargs)

        # we make sure that all the boolean properties come last, which helps with the display
        non_boolean_properties = {
            k: v
            for k, v in form_json_schema["properties"].items()
            if v["type"] != "boolean"
        }
        boolean_properties = {
            k: v
            for k, v in form_json_schema["properties"].items()
            if v["type"] == "boolean"
        }

        form_json_schema["properties"] = {
            **non_boolean_properties,
            "program_id": {
                "type": "string",
                "enum": ["Partnership", "Caltech"],
                "default": "Partnership",
            },
            "subprogram_name": {
                "type": "string",
                "enum": ["GW", "GRB", "Neutrino", "SolarSystem", "Other"],
                "default": "GW",
            },
            "filters": {"type": "string", "default": "ztfg,ztfr,ztfg"},
            "use_primary": {
                "title": "Use primary grid only?",
                "type": "boolean",
                "default": True,
            },
            "use_secondary": {
                "title": "Use secondary grid only?",
                "type": "boolean",
                "default": False,
            },
            **boolean_properties,
        }

        form_json_schema["required"] = form_json_schema["required"] + [
            "subprogram_name",
            "program_id",
        ]

        scheduler = form_json_schema.get("dependencies", {}).get("scheduler")
        if scheduler is not None:
            branches = {
                branch["properties"]["scheduler"]["enum"][0]: branch["properties"]
                for branch in scheduler["oneOf"]
            }
            for key in ("use_primary", "use_secondary"):
                setting = form_json_schema["properties"].pop(key)
                branches["gwemopt"][key] = setting
                if "maximum_airmass" in branches["m4opt"]:
                    branches["m4opt"][key] = setting

        return form_json_schema


MIN_EXPOSURES_FOR_QUADRANTS = 100


def update_missing_quadrants(instrument_id, nights):
    """nights: (number of exposures, set of rcids processed) per night, oldest first."""
    nights = [n for n in nights if n[0] >= MIN_EXPOSURES_FOR_QUADRANTS]
    if not nights:
        return
    missing = sorted(set(range(64)) - nights[-1][1])

    from ..models import Instrument, new_session

    with new_session() as session:
        instrument = session.get(Instrument, instrument_id)
        configuration_data = dict(instrument.configuration_data or {})
        if configuration_data.get("missing_quadrants") == missing:
            return
        configuration_data["missing_quadrants"] = missing
        instrument.configuration_data = configuration_data
        session.commit()
    log(f"Missing quadrants for instrument ID {instrument_id}: {missing}")


def fetch_depot_observations(instrument_id, session, depot_url, jd_start, jd_end):
    """Fetch executed observations from a TAP client.
    instrument_id : int
        ID of the instrument
    session : request.Session()
        An authenticated request session.
    depot_url : str
        URL of the depot server
    jd_start : float
        JD of the start time of observations
    jd_end : float
        JD of the end time of observations
    """

    dfs, nights, quadrants = [], [], {}

    jds = np.arange(np.floor(jd_start), np.ceil(jd_end))
    for jd in jds:
        date = Time(jd, format="jd").datetime.strftime("%Y%m%d")
        url = f"{depot_url}/{date}/ztf_recentproc_{date}.json"
        r = session.head(url)

        if r.status_code == 401:
            log(
                f"Unauthorized access to depot for instrument ID {instrument_id} for JD: {jd}"
            )
            continue

        # file exists
        if r.status_code == 200:
            r = session.get(url)
            obstable = pd.DataFrame(r.json())

            if obstable.empty:
                log(f"No observations for instrument ID {instrument_id} for JD: {jd}")
                continue
            # only want successfully reduced images
            obstable = obstable[obstable["status"] == 0]
            if "rcid" in obstable:
                nights.append(
                    (
                        obstable["exposure_id"].nunique(),
                        set(obstable["rcid"].astype(int)),
                    )
                )

            obs_grouped_by_exp = obstable.groupby("exposure_id")
            for expid, df_group in obs_grouped_by_exp:
                if "rcid" in df_group:
                    quadrants[int(expid)] = sorted(
                        {int(r) for r in df_group.pop("rcid")}
                    )
                df_group_median = df_group.median()
                df_group_median["observation_id"] = int(expid)
                df_group_median["processed_fraction"] = len(df_group["field_id"]) / 64.0
                df_group_median["filter"] = inv_bands[int(df_group_median["filter_id"])]
                dfs.append(df_group_median)
        else:
            # look for another similar file generated at the end of the night: goodsubs_YYYYMMDD.txt
            url = f"{depot_url}/{date}/goodsubs_{date}.txt"
            r = session.head(url)
            if r.status_code == 200:
                r = session.get(url)
                from io import StringIO

                obstable = pd.read_fwf(  # fwf is fixed width format
                    StringIO(r.text),
                    skiprows=[1],
                    delimiter="|",
                )
                # remove spaces around the column names and str values if any.
                # is_string_dtype (not `== "object"`) so this also matches
                # pandas >= 3.0's default `str` dtype for parsed text columns.
                obstable.columns = [col.strip() for col in obstable.columns]
                for col in obstable.columns:
                    if pd.api.types.is_string_dtype(obstable[col].dtype):
                        obstable[col] = obstable[col].str.strip()

                if obstable.empty:
                    log(
                        f"No observations for instrument ID {instrument_id} for JD: {jd}"
                    )
                    continue

                # remove the columns we do not need:
                try:
                    obstable = obstable[
                        [
                            "jd",
                            "field",
                            "fid",
                            "expid",
                            "diffmaglim",
                            "difffwhm",
                            "exptime",
                            "subtractionstatus",
                        ]
                        + (["rcid"] if "rcid" in obstable else [])
                    ]
                except KeyError as e:
                    log(
                        f"Could not find expected columns in depot file for JD {jd}: {e}"
                    )
                    log(f"Depot file head:\n{obstable.head(1)}")
                    continue

                # move rows with NaN values in any of the columns
                obstable = obstable.dropna()

                obstable["jd"] = obstable["jd"].astype(float)
                obstable["field"] = obstable["field"].astype(int)
                obstable["diffmaglim"] = obstable["diffmaglim"].astype(float)
                obstable["difffwhm"] = obstable["difffwhm"].astype(float)
                obstable["fid"] = obstable["fid"].astype(int)
                obstable["expid"] = obstable["expid"].astype(int)
                obstable["exptime"] = obstable["exptime"].astype(float)
                obstable["subtractionstatus"] = obstable["subtractionstatus"].astype(
                    int
                )

                if obstable.empty:
                    log(
                        f"No observations for instrument ID {instrument_id} for JD: {jd}"
                    )
                    continue

                # only want successfully reduced images, the column in that file is called subtractionstatus, and 1 means success
                obstable = obstable[obstable["subtractionstatus"] == 1]
                if "rcid" in obstable:
                    nights.append(
                        (
                            obstable["expid"].nunique(),
                            set(obstable["rcid"].astype(int)),
                        )
                    )

                # rename the relevant columns to have the same names as the other file
                # and/or the name expected by the add_observation function
                obstable.rename(
                    columns={
                        "jd": "obsjd",
                        "diffmaglim": "maglim",
                        "difffwhm": "fwhm",
                        "fid": "filter_id",
                        "field": "field_id",
                        "expid": "exposure_id",
                        "exptime": "exposure_time",
                    },
                    inplace=True,
                )

                obs_grouped_by_exp = obstable.groupby("exposure_id")
                for expid, df_group in obs_grouped_by_exp:
                    if "rcid" in df_group:
                        quadrants[int(expid)] = sorted(
                            {int(r) for r in df_group.pop("rcid")}
                        )
                    df_group_median = df_group.median()
                    df_group_median["observation_id"] = int(expid)
                    df_group_median["processed_fraction"] = (
                        len(df_group["field_id"]) / 64.0
                    )
                    df_group_median["filter"] = inv_bands[
                        int(df_group_median["filter_id"])
                    ]
                    dfs.append(df_group_median)

    if len(dfs) > 0:
        obstable = pd.concat(dfs, axis=1).T
        obstable.rename(
            columns={
                "obsjd": "obstime",
                "maglim": "limmag",
                "fwhm": "seeing",  # equivalent as plate scale is 1"/pixel
            },
            inplace=True,
        )
        obstable["target_name"] = None
        obstable["processed_quadrants"] = [
            quadrants.get(int(expid)) for expid in obstable["observation_id"]
        ]

        from skyportal.handlers.api.observation import add_observations

        add_observations(instrument_id, obstable)

    update_missing_quadrants(instrument_id, nights)


def fetch_queued_observations(instrument_id, obstable, start_date, end_date):
    """Fetch queued (i.e. yet to be completed) observations from ZTF scheduler.
    instrument_id : int
        ID of the instrument
    obstable : pandas.DataFrame
        A dataframe returned from the ZTF scheduler queue
    start_date : datetime.datetime
        Minimum time for observation request
    end_date : datetime.datetime
        Maximum time for observation request
    """

    observations = []
    for _, queue in obstable.iterrows():
        validity_window_mjd = queue["validity_window_mjd"]
        if validity_window_mjd is not None:
            validity_window_start = Time(
                validity_window_mjd[0], format="mjd", scale="utc"
            ).datetime
            validity_window_end = Time(
                validity_window_mjd[1], format="mjd", scale="utc"
            ).datetime
        else:
            continue

        res = json.loads(queue["queue"])
        for row in res:
            field_id = int(row["field_id"])
            if "slot_start_time" in row:
                slot_start_time = Time(row["slot_start_time"], format="iso").datetime
            else:
                slot_start_time = validity_window_start

            if (slot_start_time < Time(start_date, format="datetime").datetime) or (
                slot_start_time > Time(end_date, format="datetime").datetime
            ):
                continue

            if not row["filter_id"] is None:
                filt = inv_bands[row["filter_id"]]
            elif row["subprogram_name"] == "i_band":
                filt = "ztfi"
            else:
                filt = None
            observations.append(
                {
                    "queue_name": queue["queue_name"],
                    "instrument_id": instrument_id,
                    "field_id": field_id,
                    "obstime": slot_start_time,
                    "validity_window_start": validity_window_start,
                    "validity_window_end": validity_window_end,
                    "exposure_time": row["exposure_time"],
                    "filter": filt,
                }
            )

    from skyportal.handlers.api.observation import add_queued_observations

    obstable = pd.DataFrame(observations)

    add_queued_observations(instrument_id, obstable)
