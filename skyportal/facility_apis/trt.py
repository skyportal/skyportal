import base64
import json
import os
import urllib
from datetime import timedelta
from urllib.parse import urlparse

import aiohttp
import astropy.units as u
import sqlalchemy as sa
from astropy.coordinates import SkyCoord
from astropy.time import Time, TimeDelta
from sqlalchemy.orm import selectinload

from baselayer.app.env import load_env
from baselayer.app.flow import Flow
from baselayer.log import make_log

from ..utils import http
from ..utils.naive_datetime import utcnow_naive
from . import FollowUpAPI
from .interface import push_followup_refresh

env, cfg = load_env()

log = make_log("facility_apis/trt")


def validate_request_to_trt(request):
    """Validate FollowupRequest contents for TRT queue.

    Parameters
    ----------
    request: skyportal.models.FollowupRequest
        The request to send to TRT.
    """

    for param in [
        "observation_choices",
        "exposure_time",
        "maximum_airmass",
        "station_name",
        "start_date",
        "end_date",
    ]:
        if param not in request.payload:
            raise ValueError(f"Parameter {param} required.")

    if any(
        filt not in ["B", "V", "R", "I", "Rc", "Ic", "g", "r", "i", "z"]
        for filt in request.payload["observation_choices"]
    ):
        raise ValueError(
            f"Filter configuration {request.payload['observation_choices']} unknown."
        )

    if request.payload["station_name"] not in ["SRO", "GAO", "SBO", "CTO"]:
        raise ValueError("station_name must be SRO, GAO, SBO or CTO")

    if request.payload["exposure_time"] < 0:
        raise ValueError("exposure_time must be positive.")

    if request.payload["maximum_airmass"] < 1:
        raise ValueError("maximum_airmass must be at least 1.")

    coord = SkyCoord(request.obj.ra, request.obj.dec, unit="deg")
    ra_str = coord.ra.to_string(unit="hour", sep=":", precision=2, pad=True)
    dec_str = coord.dec.to_string(unit="degree", sep=":", precision=2, pad=True)

    tstart = Time(request.payload["start_date"] + "T00:00:00", format="isot")
    tend = Time(request.payload["end_date"] + "T00:00:00", format="isot")
    expired = tend + TimeDelta(1 * u.day)

    requestgroup = {
        "ObjectName": request.obj.id,
        "StationName": request.payload["station_name"],
        "RA": ra_str,
        "DEC": dec_str,
        "Subframe": "1",
        "BinningXY": "1,1",
        "CadenceInterval": "00:00:00",
        "MaxAirmass": request.payload["maximum_airmass"],
        "PA": "0",
        "Dither": "0",
        "ExpiryDate": expired.iso,
        "StartDate": tstart.iso,
        "EndDate": tend.iso,
        "ExposuresMode": "1",
        "M3Port": "1",
        "Filter": request.payload["observation_choices"],
        "Suffix": [
            f"{request.obj.id}_{filt}"
            for filt in request.payload["observation_choices"]
        ],
        "Exposure": [str(request.payload["exposure_time"])]
        * len(request.payload["observation_choices"]),
        "Repeat": [str(request.payload["exposure_counts"])]
        * len(request.payload["observation_choices"]),
    }

    return requestgroup


def _parse_submit_uid(content):
    """Extract the TRT observation uid from a /newobservation response body."""
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return None
    if isinstance(data, list) and data and isinstance(data[0], str) and data[0]:
        return data[0]
    return None


def _latest_submit_response_content(request):
    """Return the raw body of the most recent /newobservation transaction, or None.

    ``get()`` and ``delete()`` each append their own transaction, so the last
    one is not necessarily the submit. Walk backwards looking for the submit.
    """
    for tx in reversed(request.transactions or []):
        req = tx.request if isinstance(tx.request, dict) else None
        url = (req or {}).get("url") or ""
        if not url.endswith("/newobservation"):
            continue
        resp = tx.response if isinstance(tx.response, dict) else None
        if resp is None:
            continue
        content = resp.get("content")
        if content is None:
            continue
        return str(content)
    return None


def _summarize_getfilepath(data):
    """Parse a /getfilepath JSON payload into a flat summary dict."""
    uid = data.get("id") or "?"
    station = data.get("station") or "?"
    file_exits = data.get("file_exits") or "?"
    raw_count = 0
    calibrated_urls = []
    file_paths = data.get("file_path", []) or []
    if not isinstance(file_paths, list):
        file_paths = []
    for entry in file_paths:
        if not isinstance(entry, dict):
            continue
        for value in entry.values():
            if not isinstance(value, dict):
                continue
            if value.get("calibrated"):
                calibrated_urls.append(value["calibrated"])
            if value.get("raw"):
                raw_count += 1
    return {
        "uid": uid,
        "station": station,
        "file_exits": file_exits,
        "raw_count": raw_count,
        "calibrated_urls": calibrated_urls,
    }


def _compute_retrieve_result(summary, end_date_iso, now_utc):
    """Map a summary + expiry into (status, note, notification_type).

    The ``note`` / ``notification_type`` pair feeds a ``baselayer/SHOW_NOTIFICATION``
    push to the requester.

    ``end_date_iso`` is the request's payload end_date ("YYYY-MM-DD"); the
    effective expiry is one day later, matching ExpiryDate in submit.
    """
    uid = summary["uid"]
    station = summary["station"]
    file_exits = summary["file_exits"]
    raw_count = summary["raw_count"]
    cal_count = len(summary["calibrated_urls"])

    header = f"TRT {uid} @ {station}: {file_exits} files available"
    checked = now_utc.strftime("%Y-%m-%d %H:%M UT")

    tend = Time(end_date_iso + "T00:00:00", format="isot")
    expired_at = tend + TimeDelta(1 * u.day)
    is_expired = Time(now_utc) > expired_at

    if cal_count > 0:
        return (
            f"complete: {cal_count} images",
            f"Complete, {header}. Checked {checked}.",
            "info",
        )
    if raw_count > 0:
        return (
            f"pending ({header}, {raw_count} raw, 0 calibrated)",
            f"Still pending, {header}: {raw_count} raw, 0 calibrated. Checked {checked}.",
            "warning",
        )
    if is_expired:
        return (
            f"expired: not observed ({header})",
            f"Expired, not observed. {header}. Checked {checked}.",
            "error",
        )
    return (
        f"pending ({header})",
        f"Still pending, {header}. Checked {checked}.",
        "warning",
    )


def download_observations(request_id, urls):
    """Fetch data from the TRT API.
    request_id : int
        SkyPortal ID for request
    urls : List[str]
        List of image URLs from TRT archive
    """

    from ..models import Comment, DBSession, FollowupRequest, Group

    with DBSession() as session:
        try:
            req = session.scalar(
                sa.select(FollowupRequest).where(FollowupRequest.id == request_id)
            )

            group_ids = [g.id for g in req.requester.accessible_groups]
            groups = session.scalars(
                Group.select(req.requester).where(Group.id.in_(group_ids))
            ).all()
            for url in urls:
                url_parse = urlparse(url)
                attachment_name = os.path.basename(url_parse.path)
                try:
                    with urllib.request.urlopen(url) as f:
                        attachment_bytes = base64.b64encode(f.read())
                    comment = Comment(
                        text=f"TRT: {attachment_name}",
                        obj_id=req.obj.id,
                        attachment_bytes=attachment_bytes,
                        attachment_name=attachment_name,
                        author=req.requester,
                        groups=groups,
                        bot=True,
                    )
                except Exception as e:
                    log(
                        f"TRT API Retrieve: unable to download data for {request_id}: {e}"
                    )
                    comment = Comment(
                        text=f"TRT: {attachment_name}, **failed to download** data [at this url]({url})",
                        obj_id=req.obj.id,
                        author=req.requester,
                        groups=groups,
                        bot=True,
                    )
                session.add(comment)
            req.status = f"{len(urls)} images posted as comment"
            session.commit()
        except Exception as e:
            session.rollback()
            log(f"Unable to post data for {request_id}: {e}")


class TRTAPI(FollowUpAPI):
    """SkyPortal interface to the Thai Robotic Telescope"""

    @staticmethod
    async def submit(request, session, **kwargs):
        """Submit a follow-up request to TRT.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to submit.
        session: sqlalchemy.Session
            Database session for this transaction
        """

        from ..models import Allocation, FacilityTransaction, FollowupRequest

        # Reload with the chains this method (and validate_request_to_trt) walk
        # eager-loaded, since async sessions raise on implicit lazy loads.
        request = await session.scalar(
            sa.select(FollowupRequest)
            .where(FollowupRequest.id == request.id)
            .options(
                selectinload(FollowupRequest.allocation),
                selectinload(FollowupRequest.obj),
            )
        )

        requestgroup = validate_request_to_trt(request)

        if cfg["app.trt_endpoint"] is not None:
            altdata = request.allocation.altdata

            if not altdata:
                raise ValueError("Missing allocation information.")

            headers = {
                "Content-Type": "application/json",
                "TRT": altdata["token"],
            }
            payload = json.dumps({"script": [requestgroup]})
            url = f"{cfg['app.trt_endpoint']}/newobservation"

            async with aiohttp.ClientSession() as http_session:
                async with http_session.post(url, data=payload, headers=headers) as r:
                    content = await r.text()
                    status = r.status

            if status == 200 and "token expired" in content:
                request.status = (
                    "rejected: API token specified in the allocation is expired."
                )
            elif status == 200:
                uid = _parse_submit_uid(content)
                request.status = f"submitted (TRT id {uid})" if uid else "submitted"
            else:
                request.status = f"rejected: {content}"

            transaction = FacilityTransaction(
                request=http.serialize_aiohttp_request("POST", url, headers, payload),
                response=await http.serialize_aiohttp_response(r, content),
                followup_request=request,
                initiator_id=request.last_modified_by_id,
            )

            log(
                f"TRT submit: request={request.id} obj={request.obj.id} "
                f"station={request.payload.get('station_name')} "
                f"filters={request.payload.get('observation_choices')} "
                f"http={status} uid={_parse_submit_uid(content)} "
                f"status={request.status!r}"
            )
        else:
            request.status = "submitted"

            transaction = FacilityTransaction(
                request=None,
                response=None,
                followup_request=request,
                initiator_id=request.last_modified_by_id,
            )

        session.add(transaction)

        try:
            flow = Flow()
            push_followup_refresh(
                request.obj.internal_key,
                request.last_modified_by_id,
                flow=flow,
                **kwargs,
            )
            if not str(request.status).startswith("submitted"):
                flow.push(
                    request.last_modified_by_id,
                    "baselayer/SHOW_NOTIFICATION",
                    payload={
                        "note": f'Failed to submit TRT request: "{request.status}"',
                        "type": "error",
                    },
                )
        except Exception as e:
            log(f"Failed to send notification: {e}")

    @staticmethod
    async def get(request, session, **kwargs):
        """Get a follow-up request from TRT queue (all instruments).

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to update from the queue and the SkyPortal database.
        session: sqlalchemy.Session
            Database session for this transaction
        """

        from ..models import FacilityTransaction, FollowupRequest
        from ..utils.asynchronous import run_async

        # Reload with the chains this method walks eager-loaded, since async
        # sessions raise on implicit lazy loads.
        request = await session.scalar(
            sa.select(FollowupRequest)
            .where(FollowupRequest.id == request.id)
            .options(
                selectinload(FollowupRequest.allocation),
                selectinload(FollowupRequest.obj),
                selectinload(FollowupRequest.transactions),
            )
        )

        if cfg["app.trt_endpoint"] is not None:
            altdata = request.allocation.altdata

            if not altdata:
                raise ValueError("Missing allocation information.")

            url = f"{cfg['app.trt_endpoint']}/getfilepath"

            submit_content = _latest_submit_response_content(request)
            if submit_content is None:
                raise ValueError(
                    "No TRT submission transaction found for this request."
                )
            if "token expired" in submit_content:
                raise ValueError(
                    "Token expired, the request might have not been submitted correctly, or cannot be retrieved."
                )

            uid = _parse_submit_uid(submit_content)
            if not uid:
                raise ValueError("Unable to find observation ID in response from TRT.")

            payload = json.dumps({"obs_id": uid})

            headers = {
                "Content-Type": "application/json",
                "TRT": altdata["token"],
            }
            async with aiohttp.ClientSession() as http_session:
                async with http_session.post(url, headers=headers, data=payload) as r:
                    content = await r.text()
                    status = r.status

            if status >= 400:
                raise ValueError(f"Error retrieving request: status {status}")

            notification_note = None
            notification_type = "info"
            summary = None
            if status == 200:
                try:
                    data = json.loads(content)
                except json.JSONDecodeError:
                    raise ValueError(
                        f"Unable to parse retrieval response from TRT: {content}"
                    )

                summary = _summarize_getfilepath(data)
                new_status, notification_note, notification_type = (
                    _compute_retrieve_result(
                        summary, request.payload["end_date"], utcnow_naive()
                    )
                )
                request.status = new_status
                if summary["calibrated_urls"]:
                    run_async(
                        download_observations, request.id, summary["calibrated_urls"]
                    )
            else:
                request.status = f"failed to retrieve: {content}"
                notification_note = (
                    f'Failed to retrieve TRT request: "{request.status}"'
                )
                notification_type = "error"

            log(
                f"TRT retrieve: request={request.id} obj={request.obj.id} "
                f"station={request.payload.get('station_name')} "
                f"filters={request.payload.get('observation_choices')} "
                f"http={status} uid={uid} "
                f"file_exits={(summary or {}).get('file_exits')!r} "
                f"status={request.status!r}"
            )

        transaction = FacilityTransaction(
            request=http.serialize_aiohttp_request("POST", url, headers, payload),
            response=await http.serialize_aiohttp_response(r, content),
            followup_request=request,
            initiator_id=request.last_modified_by_id,
        )

        session.add(transaction)
        await session.commit()

        try:
            flow = Flow()
            push_followup_refresh(
                request.obj.internal_key,
                request.last_modified_by_id,
                flow=flow,
                **kwargs,
            )
            if notification_note is None:
                notification_note = f'TRT request status: "{request.status}"'
                notification_type = "info"
            flow.push(
                request.last_modified_by_id,
                "baselayer/SHOW_NOTIFICATION",
                payload={"note": notification_note, "type": notification_type},
            )
        except Exception as e:
            log(f"Failed to send notification: {e}")

    @staticmethod
    async def delete(request, session, **kwargs):
        """Delete a follow-up request from TRT queue.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to delete from the queue and the SkyPortal database.
        session: sqlalchemy.Session
            Database session for this transaction
        """

        from ..models import FacilityTransaction, FollowupRequest

        # Reload with the chains this method walks eager-loaded, since async
        # sessions raise on implicit lazy loads.
        request = await session.scalar(
            sa.select(FollowupRequest)
            .where(FollowupRequest.id == request.id)
            .options(
                selectinload(FollowupRequest.allocation),
                selectinload(FollowupRequest.obj),
                selectinload(FollowupRequest.transactions),
            )
        )

        last_modified_by_id = request.last_modified_by_id
        obj_internal_key = request.obj.internal_key

        if cfg["app.trt_endpoint"] is not None:
            altdata = request.allocation.altdata

            if not altdata:
                raise ValueError("Missing allocation information.")

            url = f"{cfg['app.trt_endpoint']}/cancelobservation"

            content = str(request.transactions[-1].response["content"])
            if "token expired" in content:
                request.status = "failed to delete: API token specified in the allocation is expired."
                await session.commit()
                # No HTTP call was made -> no transaction to record; bail before
                # the session.add(transaction) below (previously UnboundLocalError).
                return
            else:
                try:
                    content = json.loads(content)
                except json.JSONDecodeError:
                    raise ValueError(
                        f"Unable to parse submission response from TRT: {content}"
                    )

                uid = content[0]
                if not uid:
                    raise ValueError(
                        "Unable to find observation ID in response from TRT."
                    )

                payload = json.dumps({"obs_id": [uid]})

                headers = {
                    "Content-Type": "application/json",
                    "TRT": altdata["token"],
                }
                async with aiohttp.ClientSession() as http_session:
                    async with http_session.post(
                        url, headers=headers, data=payload
                    ) as r:
                        content = await r.text()
                        status = r.status

                if status >= 400:
                    raise ValueError(f"Error deleting request: status {status}")
                request.status = "deleted"

                transaction = FacilityTransaction(
                    request=http.serialize_aiohttp_request(
                        "POST", url, headers, payload
                    ),
                    response=await http.serialize_aiohttp_response(r, content),
                    followup_request=request,
                    initiator_id=request.last_modified_by_id,
                )
        else:
            request.status = "deleted"

            transaction = FacilityTransaction(
                request=None,
                response=None,
                followup_request=request,
                initiator_id=request.last_modified_by_id,
            )

        session.add(transaction)

        push_followup_refresh(obj_internal_key, last_modified_by_id, **kwargs)

    form_json_schema = {
        "type": "object",
        "properties": {
            "station_name": {
                "type": "string",
                "enum": ["SRO", "GAO", "SBO", "CTO"],
                "default": "SRO",
            },
            "exposure_time": {
                "title": "Exposure Time [s]",
                "type": "number",
                "default": 300.0,
            },
            "exposure_counts": {
                "title": "Exposure Counts",
                "type": "number",
                "default": 1,
            },
            "start_date": {
                "type": "string",
                "format": "date",
                "default": utcnow_naive().date().isoformat(),
                "title": "Start Date (UT)",
            },
            "end_date": {
                "type": "string",
                "format": "date",
                "title": "End Date (UT)",
                "default": (utcnow_naive().date() + timedelta(days=7)).isoformat(),
            },
            "maximum_airmass": {
                "title": "Maximum Airmass (1-3)",
                "type": "number",
                "default": 2.0,
                "minimum": 1,
                "maximum": 3,
            },
        },
        "required": [
            "start_date",
            "end_date",
            "maximum_airmass",
            "station_name",
        ],
        "dependencies": {
            "station_name": {
                "oneOf": [
                    {
                        "properties": {
                            "station_name": {
                                "enum": ["SRO", "GAO"],
                            },
                            "observation_choices": {
                                "type": "array",
                                "title": "Desired Observations",
                                "items": {
                                    "type": "string",
                                    "enum": ["B", "V", "R", "I"],
                                },
                                "uniqueItems": True,
                                "minItems": 1,
                            },
                        },
                    },
                    {
                        "properties": {
                            "station_name": {
                                "enum": ["SBO"],
                            },
                            "observation_choices": {
                                "type": "array",
                                "title": "Desired Observations",
                                "items": {
                                    "type": "string",
                                    "enum": ["B", "V", "Rc", "Ic"],
                                },
                                "uniqueItems": True,
                                "minItems": 1,
                            },
                        },
                    },
                    {
                        "properties": {
                            "station_name": {
                                "enum": ["CTO"],
                            },
                            "observation_choices": {
                                "type": "array",
                                "title": "Desired Observations",
                                "items": {
                                    "type": "string",
                                    "enum": ["B", "V", "R", "I", "g", "r", "i", "z"],
                                },
                                "uniqueItems": True,
                                "minItems": 1,
                            },
                        },
                    },
                ],
            },
        },
    }

    form_json_schema_altdata = {
        "type": "object",
        "properties": {
            "token": {
                "type": "string",
                "title": "Token",
            },
        },
    }

    ui_json_schema = {"observation_choices": {"ui:widget": "checkboxes"}}
