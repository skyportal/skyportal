import json
from datetime import timedelta
from io import StringIO

import aiohttp
import numpy as np
import pandas as pd
import requests
import sqlalchemy as sa
from astropy.time import Time
from marshmallow.exceptions import ValidationError
from sqlalchemy.orm import selectinload

from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.log import make_log

from ..utils import http
from ..utils.naive_datetime import utcnow_naive
from . import FollowUpAPI
from .interface import push_followup_refresh

env, cfg = load_env()

if cfg.get("app.atlas.port") is None:
    ATLAS_URL = f"{cfg['app.atlas.protocol']}://{cfg['app.atlas.host']}"
else:
    ATLAS_URL = (
        f"{cfg['app.atlas.protocol']}://{cfg['app.atlas.host']}:{cfg['app.atlas.port']}"
    )

log = make_log("facility_apis/atlas")


def photometry_origin(payload):
    """The origin to store with the photometry of a request."""
    from ..models.photometry import REDUCED_IMAGE_ORIGIN

    return REDUCED_IMAGE_ORIGIN if payload.get("use_reduced") else "fp"


class ATLASRequest:
    """A dictionary structure for ATLAS forced photometry requests."""

    def _build_payload(self, request):
        """Payload json for ATLAS forced photometry requests.

        Parameters
        ----------

        request : skyportal.models.FollowupRequest
            The request to add to the queue and the SkyPortal database.

        Returns
        ----------
        payload : dict
            payload for requests.
        """

        if "start_date" not in request.payload:
            raise ValueError("start_date is a required parameter")
        if "end_date" not in request.payload:
            raise ValueError("end_date is a required parameter")

        mjd_min = Time(request.payload["start_date"], format="iso").mjd
        mjd_max = Time(request.payload["end_date"], format="iso").mjd

        if mjd_max < mjd_min:
            raise ValueError("mjd_min must be smaller than mjd_max")

        target = {
            "ra": request.obj.ra,
            "dec": request.obj.dec,
            "mjd_min": mjd_min,
            "mjd_max": mjd_max,
            "send_email": False,
        }
        if request.payload.get("use_reduced"):
            target["use_reduced"] = True

        return target


def atlas_headers(altdata):
    return {
        "Authorization": f"Token {altdata['api_token']}",
        "Accept": "application/json",
    }


def queue_request_args(req, altdata):
    """The HTTP call asking ATLAS about a queued job, a FacilityTransactionRequest."""
    # The token comes from the allocation because `req` is readable through the API.
    return {
        "method": req.method,
        "url": req.endpoint,
        "json": req.data,
        "params": req.params,
        "headers": {**(req.headers or {}), **atlas_headers(altdata)},
    }


def _parse_forced_photometry(content, request_id):
    """Flux-space photometry payload of an ATLAS forced photometry result file."""
    from ..models.photometry import PHOT_ZP
    from ..models.schema import PHOT_DETECTION_THRESHOLD

    # ATLAS response looks like
    """
 ###MJD          m      dm   uJy   duJy F err chi/N     RA       Dec        x        y     maj  min   phi  apfit mag5sig Sky   Obs
 59226.235875  16.177  0.012  1228   15 c  0  54.64 342.45960  51.26340  7768.79  7767.00 2.53 2.39 -63.4 -0.375 19.58 21.54 01a59226o0051c
 59228.242600  16.258  0.017  1140   20 c  0   7.87 342.45960  51.26340  2179.59  9252.78 3.41 3.09 -51.0 -0.396 19.28 21.28 02a59228o0102c
 59228.246262  16.582  0.021   846   18 c  0  28.37 342.45960  51.26340  2162.23  9213.32 3.53 3.25 -52.3 -0.366 19.14 21.26 02a59228o0110c
 59228.252679  16.451  0.019   954   18 c  0  13.76 342.45960  51.26340  2218.02  9291.76 3.34 3.03 -49.8 -0.389 19.17 21.24 02a59228o0124c
 59228.265532  17.223  0.049   469   23 c  0   3.90 342.45960  51.26340  2237.25  9167.94 4.31 3.88 -43.7 -0.473 18.95 21.20 02a59228o0152c
     """

    try:
        df = pd.read_csv(StringIO(content.replace("###MJD", "mjd")), sep=r"\s+")
    except Exception as e:
        raise ValueError(f"Format of response not understood: {e}")

    columns = {
        "mjd": "mjd",
        "RA": "ra",
        "Dec": "dec",
        "uJy": "flux",
        "duJy": "fluxerr",
        "mag5sig": "limiting_mag",
        "chi/N": "chi",
        "F": "filter",
    }
    if not set(columns).issubset(df.columns):
        raise ValueError("Missing expected column")
    df = df[list(columns)].rename(columns=columns)

    # ATLAS forced photometry should only report "c" or "o"; drop any
    # other rows instead of failing the whole batch on ingestion
    known = df["filter"].isin(["c", "o"])
    if not known.all():
        log(
            f"Discarding {(~known).sum()} ATLAS forced-photometry row(s) "
            f"for request {request_id} with unrecognized filter(s) "
            f"{sorted(df.loc[~known, 'filter'].unique().tolist())}"
        )
        df = df[known].copy()
    df["filter"] = "atlas" + df["filter"]

    for name in ("flux", "fluxerr", "limiting_mag", "chi"):
        df[name] = (
            pd.to_numeric(df[name], errors="coerce")
            .astype(float)
            .replace([np.inf, -np.inf], np.nan)
        )

    # chi/N grows as S/N squared even on good PSF fits. Faint or negative fluxes
    # are real measurements.
    max_chi = ((df["flux"] / df["fluxerr"] / 10) ** 2).clip(lower=10)
    measured = df["flux"].notna() & (df["fluxerr"] > 0) & ~(df["chi"] > max_chi)
    # Frames without a zero point come back about 25 mag too bright.
    calibrated = ~(df["limiting_mag"] <= 0)
    df = df[calibrated & (measured | df["limiting_mag"].notna())].copy()
    unmeasured = ~measured.reindex(df.index)
    df.loc[unmeasured, "flux"] = np.nan
    df.loc[unmeasured, "fluxerr"] = (
        10 ** (-0.4 * (df.loc[unmeasured, "limiting_mag"] - PHOT_ZP))
        / PHOT_DETECTION_THRESHOLD
    )

    # ATLAS fluxes are in uJy
    df["zp"] = PHOT_ZP
    return (
        df.drop(columns="chi")
        .astype(object)
        .where(lambda frame: frame.notna(), None)
        .to_dict(orient="list")
    )


def commit_photometry(
    json_response,
    altdata,
    request_id,
    instrument_id,
    user_id,
    parent_session=None,
    duplicates="error",
):
    """
    Commits ATLAS photometry to the database

    Parameters
    ----------
    json_response : dict
        response.json() from call to ATLAS photometry service.
    altdata: dict
        Contains ATLAS photometry api_token for the user
    request_id : int
        FollowupRequest SkyPortal ID
    instrument_id : int
        Instrument SkyPortal ID
    user_id : int
        User SkyPortal ID
    parent_session : sqlalchemy.orm.session.Session
        Session to use for database transactions. If None, a new session will be created.
    """

    from ..models import FollowupRequest, Instrument, new_session

    session = new_session() if parent_session is None else parent_session

    try:
        request = session.get(FollowupRequest, request_id)
        instrument = session.get(Instrument, instrument_id)
        allocation = request.allocation
        if not allocation:
            raise ValueError("Missing request's allocation information.")

        result_url = json_response["result_url"]
        request.status = f"Task is complete with results available at {result_url}"

        s = requests.get(
            result_url,
            headers=atlas_headers(altdata),
        )
        s.raise_for_status()

        photometry = _parse_forced_photometry(s.text, request_id)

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
            "origin": photometry_origin(request.payload),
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
                    # Stored points whose flux came from ATLAS's rounded
                    # magnitudes differ from uJy and duJy by up to one sigma.
                    flux_tolerance=1.0,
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
        log(f"Unable to commit photometry for {request_id}: {e}")
        raise Exception(f"Unable to commit photometry for {request_id}: {e}")
    finally:
        if parent_session is None:
            session.close()


class ATLASAPI(FollowUpAPI):
    """An interface to ATLAS forced photometry."""

    # subclasses *must* implement the method below
    @staticmethod
    async def submit(request, session, **kwargs):
        """Submit a forced photometry request to ATLAS.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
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

        # Reload with the chains this method (and ATLASRequest) walk eager-loaded,
        # since async sessions raise on implicit lazy loads.
        request = await session.scalar(
            sa.select(FollowupRequest)
            .where(FollowupRequest.id == request.id)
            .options(
                selectinload(FollowupRequest.allocation),
                selectinload(FollowupRequest.obj),
            )
        )

        req = ATLASRequest()
        requestgroup = req._build_payload(request)

        altdata = request.allocation.altdata
        if not altdata:
            raise ValueError("Missing allocation information.")

        url = f"{ATLAS_URL}/forcedphot/queue/"
        headers = atlas_headers(altdata)

        async with aiohttp.ClientSession() as http_session:
            async with http_session.post(url, headers=headers, data=requestgroup) as r:
                content = await r.text()
                status = r.status

        if status == 201:
            request.status = "submitted"

            request_body = {
                "method": "GET",
                "endpoint": json.loads(content)["url"],
                "followup_request_id": request.id,
                "initiator_id": request.last_modified_by_id,
            }

            try:
                req = FacilityTransactionRequest(**request_body)
            except ValidationError as e:
                raise ValidationError(
                    f"Invalid/missing parameters: {e.normalized_messages()}"
                )
            session.add(req)
            await session.commit()
        elif status == 429:
            request.status = f"throttled: {content}"
        else:
            request.status = f"rejected: {content}"

        transaction = FacilityTransaction(
            request=http.serialize_aiohttp_request("POST", url, headers, requestgroup),
            response=await http.serialize_aiohttp_response(r, content),
            followup_request=request,
            initiator_id=request.last_modified_by_id,
        )

        session.add(transaction)

        push_followup_refresh(
            request.obj.internal_key, request.last_modified_by_id, **kwargs
        )

    @staticmethod
    async def delete(request, session, **kwargs):
        """Delete a photometry request from ATLAS API.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to delete from the queue and the SkyPortal database.
        session: sqlalchemy.Session
            Database session for this transaction
        """

        from ..models import FacilityTransactionRequest, FollowupRequest

        # Reload with the chains this method walks eager-loaded, since async
        # sessions raise on implicit lazy loads.
        request = await session.scalar(
            sa.select(FollowupRequest)
            .where(FollowupRequest.id == request.id)
            .options(selectinload(FollowupRequest.obj))
        )

        last_modified_by_id = request.last_modified_by_id
        obj_internal_key = request.obj.internal_key

        transaction = await session.scalar(
            sa.select(FacilityTransactionRequest).where(
                FacilityTransactionRequest.followup_request_id == request.id
            )
        )
        if transaction is not None:
            # ATLAS returning data is not a commit; the status records that.
            if request.status.startswith("Photometry committed"):
                raise ValueError("Request already complete. Cannot delete.")
            await session.delete(transaction)
        await session.delete(request)
        await session.commit()

        push_followup_refresh(obj_internal_key, last_modified_by_id, **kwargs)

    form_json_schema_forced_photometry = {
        "type": "object",
        "properties": {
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
            "use_reduced": {
                "type": "boolean",
                "title": "Measure on the images before subtraction",
                "description": "Includes the light of the host galaxy and close neighbors.",
                "default": False,
            },
        },
        "required": [
            "start_date",
            "end_date",
        ],
    }

    ui_json_schema = {}

    form_json_schema_altdata = {
        "type": "object",
        "properties": {
            "api_token": {
                "type": "string",
                "title": "API Token",
            },
        },
        "required": [
            "api_token",
        ],
    }
