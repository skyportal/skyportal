import asyncio
import base64
import binascii
import functools
import io
import json
import math
import uuid
import zipfile
from datetime import timedelta

import aiohttp
import arrow
import sqlalchemy as sa
from astropy import units as u
from astropy.coordinates import SkyCoord
from lxml import etree
from sqlalchemy.orm import selectinload

from baselayer.log import make_log

from ..utils import http
from ..utils.app import get_app_base_url
from ..utils.naive_datetime import utcnow_naive
from ..utils.offset import facility_parameters, get_finding_chart
from . import FollowUpAPI
from .interface import push_followup_refresh

log = make_log("facility_apis/salt")

SALT_URL = "https://api.salt.ac.za"
SALT_PLAYGROUND_URL = "https://api-playground.salt.ac.za"

SLIT_WIDTHS = [0.6, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0]
GRATINGS = ["pg0700", "pg0900", "pg1300", "pg1800", "pg2300", "pg3000"]
ORDER_BLOCKING_FILTERS = ["pc00000", "pc03200", "pc03400", "pc03850", "pc04600"]
BINNINGS = ["1x1", "2x2", "3x3", "4x4"]
TRANSPARENCIES = ["Clear", "Thin cloud", "Thick cloud", "Any"]
OFFSET_STARS = ["k1", "k2", "k3"]
FINDING_CHART_TYPES = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "application/pdf": "pdf",
}
MAX_FINDING_CHART_MB = 2

SUBMISSION_POLL_SECONDS = 30


def _el(parent, tag, text=None, **attrib):
    element = etree.SubElement(parent, tag, **attrib)
    if text is not None:
        element.text = str(text)
    return element


def _quantity(parent, tag, value, units):
    element = _el(parent, tag)
    _el(element, "Value", value)
    _el(element, "Units", units)
    return element


def _named(parent, tag, name):
    element = _el(parent, tag)
    _el(element, "Name", name)
    return element


def _hmsdms(ra, dec):
    coord = SkyCoord(ra, dec, unit="deg")
    return (
        coord.ra.to_string(unit=u.hour, sep=":", precision=2, pad=True),
        coord.dec.to_string(sep=":", precision=2, pad=True, alwayssign=True),
    )


def _coordinates(parent, ra, dec):
    coord = SkyCoord(ra, dec, unit="deg")
    hours, minutes, seconds = coord.ra.to_string(
        unit=u.hour, sep=":", precision=5
    ).split(":")
    degrees, arcminutes, arcseconds = coord.dec.to_string(
        sep=":", precision=5, alwayssign=True
    ).split(":")
    coordinates = _el(parent, "Coordinates")
    right_ascension = _el(coordinates, "RightAscension")
    _el(right_ascension, "Hours", int(hours))
    _el(right_ascension, "Minutes", int(minutes))
    _el(right_ascension, "Seconds", seconds)
    declination = _el(coordinates, "Declination")
    _el(declination, "Sign", degrees[0])
    _el(declination, "Degrees", int(degrees[1:]))
    _el(declination, "Arcminutes", int(arcminutes))
    _el(declination, "Arcseconds", arcseconds)
    _el(coordinates, "Equinox", "2000.0")


def _position_angle(angle):
    return round((angle + 180) % 360 - 180, 2)


def _semester(start):
    night = start - timedelta(hours=12)
    if 5 <= night.month <= 10:
        return night.year, 1
    return (night.year, 2) if night.month >= 11 else (night.year - 1, 2)


def _articulation_station(angle):
    station = (angle - 1.75) / 0.75 + 1
    if not 1 <= round(station) <= 132 or abs(station - round(station)) > 1e-6:
        raise ValueError(
            "The camera angle must be 1.75 + 0.75 n degrees, between 1.75 and 100."
        )
    return f"{round(station)}_{angle:.2f}"


def block_code(request):
    return str(
        uuid.uuid5(uuid.NAMESPACE_URL, f"{get_app_base_url()}/followup/{request.id}")
    )


def _separation(star):
    return math.hypot(star["dra_arcsec"], star["ddec_arcsec"])


def offset_star_slit_angle(payload, star):
    angle = payload.get("position_angle")
    if angle is None:
        return _position_angle(star["pa"])
    miss = _separation(star) * abs(math.sin(math.radians(angle - star["pa"])))
    if miss > float(payload["slit_width"]) / 2:
        raise ValueError(
            f"At PA {angle} deg the slit misses the transient by {miss:.1f} arcsec: "
            f"use {star['pa'] % 360:.1f} or {(star['pa'] + 180) % 360:.1f} deg "
            f"with {star['name']}, or leave the angle empty."
        )
    return _position_angle(angle)


def offset_star_comment(request, star, position_angle):
    ra, dec = _hmsdms(request.obj.ra, request.obj.dec)
    separation = _separation(star)
    return (
        f"Science target is the transient {request.obj.id} at {ra} {dec} (J2000). "
        f"Pointing is the Gaia offset star {star['name']} (G_RP {star['mag']:.2f}). "
        f"With the slit at PA {position_angle} deg (fixed) the "
        f"transient lies {separation:.1f} arcsec along the slit from the star "
        f"({star['dras']}, {star['ddecs']} from star to transient). Please centre "
        "the star on the slit and keep the PA as given."
    )


def build_block_submission(request, offset_star=None, finding_chart_paths=()):
    """Blocks.xml for one RSS long-slit block, in SALT's schema 6.2."""
    payload = request.payload
    obj = request.obj

    start = arrow.get(payload["start_date"]).to("utc").datetime
    end = arrow.get(payload["end_date"]).to("utc").datetime
    if end <= start:
        raise ValueError("The end date must be after the start date.")

    if offset_star is not None:
        target_name = offset_star["name"]
        target_ra, target_dec = offset_star["ra"], offset_star["dec"]
        magnitude = offset_star["mag"]
        position_angle = offset_star_slit_angle(payload, offset_star)
        fixed = True
    else:
        target_name = obj.id
        target_ra, target_dec = obj.ra, obj.dec
        magnitude = payload.get("magnitude")
        if magnitude is None and obj.photstats:
            magnitude = obj.photstats[0].last_detected_mag
        if magnitude is None:
            raise ValueError(f"{obj.id} has no detection: set the magnitude.")
        position_angle = payload.get("position_angle")
        if position_angle is not None:
            position_angle = _position_angle(position_angle)
        fixed = payload.get("fixed_position_angle", True)

    comments = (
        [offset_star_comment(request, offset_star, position_angle)]
        if offset_star
        else []
    )
    if payload.get("comment"):
        comments.append(payload["comment"].strip())

    year, semester = _semester(start)
    submission = etree.Element("BlockSubmission")
    _el(submission, "Year", year)
    _el(submission, "Semester", semester)

    block = _el(submission, "Block", SchemaVersion="6.2", notForObserving="false")
    _el(block, "Name", f"{obj.id} RSS {request.id}")
    _el(block, "BlockCode", block_code(request))
    _el(block, "Visits", 1)
    _quantity(block, "Wait", 0, "days")
    if comments:
        _el(block, "Comments", " ".join(comments))
    _el(block, "Priority", int(payload["priority"]))
    _el(block, "Ranking", payload["ranking"])
    _el(block, "BlockType", "Science")
    _el(block, "Charged", "true")
    _el(block, "Transparency", payload["transparency"])
    _quantity(block, "MaximumLunarPhase", float(payload["max_lunar_phase"]), "%")
    _quantity(
        block,
        "MinimumLunarAngularDistance",
        float(payload["min_lunar_distance"]),
        "degrees",
    )
    seeing = _el(block, "SeeingConstraint")
    _quantity(seeing, "Maximum", float(payload["max_seeing"]), "arcseconds")
    _quantity(seeing, "Minimum", 0.1, "arcseconds")

    sub_block = _named(block, "SubBlock", "[SubBlock]")
    _el(sub_block, "Iterations", 1)
    sub_sub_block = _named(sub_block, "SubSubBlock", "[SubSubBlock]")
    _el(sub_sub_block, "Iterations", 1)
    pointing = _named(sub_sub_block, "Pointing", "[Pointing]")
    observation = _named(pointing, "Observation", "[Observation]")

    acquisition = _named(observation, "Acquisition", "Acquisition")
    target = _el(acquisition, "Target", id=str(uuid.uuid4()))
    _el(target, "Name", target_name)
    _el(target, "TargetCode", str(uuid.uuid4()))
    _el(target, "TargetType", "SN")
    _coordinates(target, target_ra, target_dec)
    magnitude_range = _el(target, "MagnitudeRange")
    _el(magnitude_range, "Bandpass", "V")
    _el(magnitude_range, "Minimum", round(max(magnitude - 0.5, 0), 2))
    _el(magnitude_range, "Maximum", round(magnitude + 0.5, 2))
    _el(target, "Mandatory", "true")

    acquisition_config = _named(
        acquisition, "TelescopeConfig", "Telescope Configuration"
    )
    _el(acquisition_config, "Iterations", 1)
    acquisition_payload = _named(
        acquisition_config, "PayloadConfig", "Payload Configuration"
    )
    _el(acquisition_payload, "Type", "Acquisition")
    _el(acquisition_payload, "GuideMethod", "None")
    _el(acquisition_payload, "PellicleConfig", "false")
    _el(acquisition_payload, "WaitOnOtherInstrument", "true")
    salticam = _named(acquisition_payload, "Salticam", "Salticam Configuration")
    _el(salticam, "Cycles", 1)
    filter_array = _el(_el(salticam, "SalticamProcedure"), "SalticamFilterArray")
    _el(filter_array, "Filter", "Johnson V")
    _quantity(filter_array, "ExposureTime", 1.0, "seconds")
    salticam_detector = _el(salticam, "SalticamDetector")
    _el(salticam_detector, "DetMode", "Normal")
    _el(salticam_detector, "PreBinRows", 2)
    _el(salticam_detector, "PreBinCols", 2)
    _el(salticam_detector, "ExposureType", "Science")
    _el(salticam_detector, "Gain", "Bright")
    _el(salticam_detector, "ReadoutSpeed", "Fast")
    _el(salticam_detector, "Iterations", 1)
    _el(salticam, "MinimumSN", 0)
    _el(salticam, "InCalibration", "false")

    for path in finding_chart_paths:
        _el(_el(acquisition, "FindingChart"), "Path", path)
    server_chart = _el(acquisition, "FindingChart")
    _el(server_chart, "ImageServer", "POSS2/UKSTU Red")
    _el(server_chart, "Comments", "Server-generated chart from POSS2/UKSTU Red")

    science_config = _named(observation, "TelescopeConfig", "[Telescope Configuration]")
    _el(science_config, "Iterations", 1)
    on_sky_position_angle = _el(science_config, "OnSkyPositionAngle")
    if position_angle is None:
        _el(on_sky_position_angle, "UseParallacticAngle")
    else:
        _el(on_sky_position_angle, "Value", position_angle)
        _el(on_sky_position_angle, "Units", "degrees")
        _el(on_sky_position_angle, "Fixed", "true" if fixed else "false")

    science_payload = _named(science_config, "PayloadConfig", "[Payload Configuration]")
    _el(science_payload, "Type", "Science")
    _el(science_payload, "GuideMethod", "Default")
    _el(science_payload, "PellicleConfig", "false")
    _el(science_payload, "WaitOnOtherInstrument", "true")

    rss = _named(science_payload, "Rss", "RSS")
    rss_config = _el(rss, "RssConfig")
    slit_mask = _el(_el(rss_config, "SlitMask"), "PredefinedMask")
    _el(slit_mask, "Barcode", f"PL{round(float(payload['slit_width']) * 100):04d}N001")
    spectroscopy = _el(_el(rss_config, "Mode"), "Spectroscopy")
    _el(spectroscopy, "Grating", payload["grating"])
    _quantity(spectroscopy, "GratingAngle", float(payload["grating_angle"]), "degrees")
    _el(
        spectroscopy,
        "ArtStation",
        _articulation_station(float(payload["camera_angle"])),
    )
    _el(rss_config, "FilterId", payload["order_blocking_filter"])
    _quantity(rss_config, "FocusPosition", 1000, "microns")

    binning = payload["binning"].split("x")
    rss_detector = _el(rss, "RssDetector")
    _el(rss_detector, "DetMode", "Normal")
    _el(rss_detector, "Iterations", int(payload["exposure_counts"]))
    _el(rss_detector, "PreShuffle", 0)
    _el(rss_detector, "PostShuffle", 0)
    _el(rss_detector, "PreBinRows", int(binning[0]))
    _el(rss_detector, "PreBinCols", int(binning[1]))
    _el(rss_detector, "Prepare", "true")
    _el(rss_detector, "ExposureType", "Science")
    _quantity(rss_detector, "ExposureTime", float(payload["exposure_time"]), "seconds")
    _el(rss_detector, "Gain", payload["gain"])
    _el(rss_detector, "ReadoutSpeed", payload["readout_speed"])
    _el(rss_detector, "DetectorCalculation", "None")
    _el(rss, "MinimumSN", 0)
    _el(rss, "Cycles", 1)
    if payload.get("arc", True):
        _el(_el(rss, "RssCalibration"), "RssDefaultArc")
    else:
        _el(rss, "UseNoArc", "true")
    if payload.get("spectrophotometric_standard", True):
        standard = _el(_el(rss, "RssNonChargedCalibration"), "RssStandard")
        _el(standard, "StandardType", "Spectrophotometric")
    if int(payload.get("lamp_flats", 5)) > 0:
        flat = _el(_el(rss, "RssNonChargedCalibration"), "RssSpectroscopicFlat")
        _el(flat, "Type", "Lamp")
        _el(flat, "Iterations", int(payload["lamp_flats"]))
    _el(rss, "InCalibration", "false")

    time_restriction = _el(observation, "TimeRestriction")
    _el(time_restriction, "TimeStart", start.strftime("%Y-%m-%dT%H:%M:%SZ"))
    _el(time_restriction, "TimeEnd", end.strftime("%Y-%m-%dT%H:%M:%SZ"))
    pipeline = _el(observation, "PipelineConfig")
    _el(pipeline, "Notification", "Normal")
    _el(pipeline, "ReductionDocumentationFormat", "HTML")

    return etree.tostring(
        submission, xml_declaration=True, encoding="UTF-8", pretty_print=True
    )


def uploaded_finding_chart(data_url):
    header, _, data = data_url.partition(",")
    media_type = header.removeprefix("data:").split(";")[0]
    if media_type not in FINDING_CHART_TYPES or ";base64" not in header:
        raise ValueError("The finding chart must be a PNG, JPEG or PDF file.")
    try:
        chart = base64.b64decode(data, validate=True)
    except binascii.Error:
        raise ValueError("The finding chart could not be read.")
    if len(chart) > MAX_FINDING_CHART_MB * 1024**2:
        raise ValueError(
            f"The finding chart is over {MAX_FINDING_CHART_MB} MB, the largest allowed."
        )
    return chart, FINDING_CHART_TYPES[media_type]


async def build_archive(request):
    """The zip SALT takes: Blocks.xml and the finding charts."""
    obj = request.obj
    payload = request.payload
    use_offset_star = payload.get("use_offset_star", False)
    charts = {}
    if payload.get("finding_chart"):
        chart, extension = uploaded_finding_chart(payload["finding_chart"])
        charts[f"Included/{uuid.uuid4()}.{extension}"] = chart

    # the Keck parameters number the stars as the source's finding chart does
    finder = await asyncio.to_thread(
        functools.partial(
            get_finding_chart,
            source_ra=obj.ra,
            source_dec=obj.dec,
            source_name=obj.id,
            image_source="ps1" if obj.dec > -30 else "desi",
            fallback_image_source="dss",
            output_format="png",
            how_many=len(OFFSET_STARS),
            **facility_parameters["Keck"],
        )
    )
    chart_ok = finder.get("success", False) and finder.get("data")

    offset_star = None
    if use_offset_star:
        choice = payload.get("offset_star", OFFSET_STARS[0])
        stars = [
            s for s in finder.get("starlist", []) if s.get("dra_arcsec") is not None
        ]
        if not chart_ok or len(stars) <= OFFSET_STARS.index(choice):
            raise ValueError(
                f"No offset star {choice} found for {obj.id}: "
                f"{finder.get('reason') or 'not enough stars in range'}"
            )
        offset_star = stars[OFFSET_STARS.index(choice)]

    if chart_ok:
        charts[f"Included/{uuid.uuid4()}.png"] = finder["data"]
    blocks = build_block_submission(request, offset_star, list(charts))

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Blocks.xml", blocks)
        for path, chart in charts.items():
            z.writestr(path, chart)
    return archive.getvalue(), blocks.decode()


def _base_url(altdata):
    return SALT_PLAYGROUND_URL if altdata.get("playground") else SALT_URL


async def _login(http_session, altdata):
    async with http_session.post(
        f"{_base_url(altdata)}/token",
        data={"username": altdata["username"], "password": altdata["password"]},
    ) as r:
        if r.status != 200:
            raise ValueError(f"SALT login failed: {await r.text()}")
        return {"Authorization": f"Bearer {(await r.json())['access_token']}"}


async def _progress(http_session, altdata, headers, identifier):
    async with http_session.get(
        f"{_base_url(altdata)}/submissions/{identifier}/progress", headers=headers
    ) as r:
        if r.status != 200:
            raise ValueError(f"SALT submission progress failed: {await r.text()}")
        return await r.json()


def _status_from_progress(progress):
    if progress["status"] == "Successful":
        return "submitted"
    if progress["status"] == "Failed":
        errors = [
            entry["message"]
            for entry in progress.get("log_entries", [])
            if entry.get("message_type") == "Error"
        ]
        return f"rejected: {'; '.join(errors) or 'submission failed'}"
    return "pending: SALT is processing the submission"


def _salt_altdata(request):
    altdata = request.allocation.altdata
    if not altdata:
        raise ValueError("Missing allocation information.")
    for key in ["username", "password", "proposal_code"]:
        if not altdata.get(key):
            raise ValueError(f"Missing {key} in the allocation information.")
    return altdata


async def _load(session, request):
    from ..models import FollowupRequest, Obj

    return await session.scalar(
        sa.select(FollowupRequest)
        .where(FollowupRequest.id == request.id)
        .options(
            selectinload(FollowupRequest.allocation),
            selectinload(FollowupRequest.obj).selectinload(Obj.photstats),
            selectinload(FollowupRequest.transactions),
        )
    )


class SALTAPI(FollowUpAPI):
    """SkyPortal interface to RSS long-slit spectroscopy on SALT."""

    @staticmethod
    async def submit(request, session, **kwargs):
        """Submit the request as a block to the SALT proposal.

        Resubmitting replaces the block on SALT, since its BlockCode is derived
        from the request id.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to submit.
        session: sqlalchemy.Session
            Database session for this transaction
        """
        from ..models import FacilityTransaction

        request = await _load(session, request)
        altdata = _salt_altdata(request)
        archive, blocks = await build_archive(request)

        url = f"{_base_url(altdata)}/submissions/"
        form = aiohttp.FormData()
        form.add_field("proposal_code", altdata["proposal_code"])
        form.add_field(
            "proposal", archive, filename="blocks.zip", content_type="application/zip"
        )
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=120)
        ) as http_session:
            headers = await _login(http_session, altdata)
            async with http_session.post(url, data=form, headers=headers) as r:
                content = await r.text()
                response = await http.serialize_aiohttp_response(r, content)
                status = r.status

            if status >= 400:
                request.status = f"rejected: {content}"
            else:
                identifier = json.loads(content)["submission_identifier"]
                progress = {"status": "In progress"}
                for _ in range(SUBMISSION_POLL_SECONDS // 3):
                    await asyncio.sleep(3)
                    progress = await _progress(
                        http_session, altdata, headers, identifier
                    )
                    if progress["status"] != "In progress":
                        break
                request.status = _status_from_progress(progress)
                response["content"] = json.dumps(
                    {"submission_identifier": identifier, **progress}
                )

        if request.status.startswith("rejected"):
            log(f"SALT request {request.id} {request.status}")

        session.add(
            FacilityTransaction(
                request=http.serialize_aiohttp_request("POST", url, None, blocks),
                response=response,
                followup_request=request,
                initiator_id=request.last_modified_by_id,
            )
        )

        push_followup_refresh(
            request.obj.internal_key, request.last_modified_by_id, **kwargs
        )

    @staticmethod
    async def update(request, session, **kwargs):
        """Resubmit an edited request, which replaces its block on SALT.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The updated request.
        session: sqlalchemy.Session
            Database session for this transaction
        """
        await SALTAPI.submit(request, session, **kwargs)

    @staticmethod
    async def get(request, session, **kwargs):
        """Refresh the status from the last SALT submission.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to check.
        session: sqlalchemy.Session
            Database session for this transaction
        """
        request = await _load(session, request)
        altdata = _salt_altdata(request)

        identifier = None
        for transaction in request.transactions:
            try:
                identifier = json.loads(transaction.response["content"])[
                    "submission_identifier"
                ]
                break
            except (KeyError, TypeError, ValueError):
                continue
        if identifier is None:
            raise ValueError("This request has not been submitted to SALT.")

        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=60)
        ) as http_session:
            headers = await _login(http_session, altdata)
            progress = await _progress(http_session, altdata, headers, identifier)
        request.status = _status_from_progress(progress)

        push_followup_refresh(
            request.obj.internal_key, request.last_modified_by_id, **kwargs
        )

    @staticmethod
    def custom_json_schema(instrument, user, **kwargs):
        now = utcnow_naive()
        return {
            "type": "object",
            "properties": {
                "start_date": {
                    "type": "string",
                    "title": "Start date (UT)",
                    "default": now.replace(microsecond=0).isoformat(),
                },
                "end_date": {
                    "type": "string",
                    "title": "End date (UT)",
                    "default": (now + timedelta(days=14))
                    .replace(microsecond=0)
                    .isoformat(),
                },
                "priority": {
                    "type": "integer",
                    "title": "Priority",
                    "description": "0 is the highest.",
                    "default": 3,
                    "minimum": 0,
                    "maximum": 4,
                },
                "ranking": {
                    "type": "string",
                    "title": "Ranking",
                    "enum": ["High", "Medium", "Low"],
                    "default": "High",
                },
                "exposure_time": {
                    "type": "number",
                    "title": "Exposure time [s]",
                    "default": 900.0,
                    "exclusiveMinimum": 0,
                },
                "exposure_counts": {
                    "type": "integer",
                    "title": "Exposures",
                    "default": 1,
                    "minimum": 1,
                },
                "slit_width": {
                    "type": "number",
                    "title": "Slit width [arcsec]",
                    "enum": SLIT_WIDTHS,
                    "default": 1.5,
                },
                "grating": {
                    "type": "string",
                    "title": "Grating",
                    "enum": GRATINGS,
                    "default": "pg0900",
                },
                "grating_angle": {
                    "type": "number",
                    "title": "Grating angle [deg]",
                    "default": 15.875,
                    "minimum": 0,
                    "maximum": 100,
                },
                "camera_angle": {
                    "type": "number",
                    "title": "Camera angle [deg]",
                    "default": 31.75,
                    "minimum": 1.75,
                    "maximum": 100,
                },
                "order_blocking_filter": {
                    "type": "string",
                    "title": "Order blocking filter",
                    "enum": ORDER_BLOCKING_FILTERS,
                    "default": "pc03850",
                },
                "binning": {
                    "type": "string",
                    "title": "Binning",
                    "enum": BINNINGS,
                    "default": "2x2",
                },
                "gain": {
                    "type": "string",
                    "title": "Gain",
                    "enum": ["Faint", "Bright"],
                    "default": "Faint",
                },
                "readout_speed": {
                    "type": "string",
                    "title": "Readout speed",
                    "enum": ["Slow", "Fast"],
                    "default": "Slow",
                },
                "transparency": {
                    "type": "string",
                    "title": "Transparency",
                    "enum": TRANSPARENCIES,
                    "default": "Thin cloud",
                },
                "max_seeing": {
                    "type": "number",
                    "title": "Maximum seeing [arcsec]",
                    "default": 2.0,
                    "exclusiveMinimum": 0,
                },
                "max_lunar_phase": {
                    "type": "number",
                    "title": "Maximum lunar phase [%]",
                    "default": 50.0,
                    "minimum": 0,
                    "maximum": 100,
                },
                "min_lunar_distance": {
                    "type": "number",
                    "title": "Minimum lunar distance [deg]",
                    "default": 30.0,
                    "minimum": 0,
                    "maximum": 180,
                },
                "lamp_flats": {
                    "type": "integer",
                    "title": "Lamp flats",
                    "default": 5,
                    "minimum": 0,
                },
                "arc": {
                    "type": "boolean",
                    "title": "Arc",
                    "default": True,
                },
                "spectrophotometric_standard": {
                    "type": "boolean",
                    "title": "Spectrophotometric standard",
                    "default": True,
                },
                "use_offset_star": {
                    "type": "boolean",
                    "title": "Acquire on an offset star",
                    "default": False,
                },
                "finding_chart": {
                    "type": "string",
                    "format": "data-url",
                    "title": "Finding chart",
                    "description": (
                        f"PNG, JPEG or PDF up to {MAX_FINDING_CHART_MB} MB, "
                        "sent along with the SkyPortal chart."
                    ),
                },
                "comment": {
                    "type": "string",
                    "title": "Note to the observer",
                },
            },
            "dependencies": {
                "use_offset_star": {
                    "oneOf": [
                        {
                            "properties": {
                                "use_offset_star": {"enum": [False]},
                                "magnitude": {
                                    "type": ["number", "null"],
                                    "title": "Magnitude",
                                    "description": "Defaults to the last detection.",
                                },
                                "position_angle": {
                                    "type": ["number", "null"],
                                    "title": "Slit position angle [deg]",
                                    "description": "Empty for parallactic.",
                                },
                                "fixed_position_angle": {
                                    "type": "boolean",
                                    "title": "Fixed position angle",
                                    "default": True,
                                },
                            },
                        },
                        {
                            "properties": {
                                "use_offset_star": {"enum": [True]},
                                "offset_star": {
                                    "type": "string",
                                    "title": "Offset star",
                                    "description": (
                                        "As on the finding chart for Keck: "
                                        "k1 is the closest."
                                    ),
                                    "enum": OFFSET_STARS,
                                    "default": OFFSET_STARS[0],
                                },
                                "position_angle": {
                                    "type": ["number", "null"],
                                    "title": "Slit position angle [deg]",
                                    "description": (
                                        "Empty for the slit through the star "
                                        "and the transient."
                                    ),
                                },
                            },
                        },
                    ]
                }
            },
            "required": [
                "start_date",
                "end_date",
                "priority",
                "ranking",
                "exposure_time",
                "exposure_counts",
                "slit_width",
                "grating",
                "grating_angle",
                "camera_angle",
                "order_blocking_filter",
                "binning",
                "gain",
                "readout_speed",
                "transparency",
                "max_lunar_phase",
                "min_lunar_distance",
                "max_seeing",
            ],
        }

    form_json_schema_altdata = {
        "type": "object",
        "properties": {
            "username": {"type": "string", "title": "Username"},
            "password": {"type": "string", "title": "Password"},
            "proposal_code": {"type": "string", "title": "Proposal code"},
            "playground": {
                "type": "boolean",
                "title": "Use the SALT playground server",
                "default": False,
            },
        },
        "required": ["username", "password", "proposal_code"],
    }

    ui_json_schema = {
        "ui:order": ["*", "finding_chart", "comment"],
        "finding_chart": {"ui:options": {"accept": ".png,.jpg,.jpeg,.pdf"}},
        "comment": {"ui:widget": "textarea"},
    }

    alias_lookup = {
        "exposure_counts": "Exposures",
        "slit_width": "Slit width",
        "grating_angle": "Grating angle",
        "camera_angle": "Camera angle",
        "order_blocking_filter": "Order blocking filter",
        "max_lunar_phase": "Maximum lunar phase",
        "min_lunar_distance": "Minimum lunar distance",
        "max_seeing": "Maximum seeing",
        "use_offset_star": "Use offset star",
        "offset_star": "Offset star",
        "position_angle": "Position angle",
        "finding_chart": "Finding chart",
    }
