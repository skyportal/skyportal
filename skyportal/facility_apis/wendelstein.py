"""Wendelstein requests: 3KK and SEDM-FTW on the 2m, and the 43cm imager.

The telescopes are operated by hand rather than from a queue, so a request
produces a script the observer runs at the telescope. The script is rendered on
demand from the payload by ``generate_script``, so editing a request changes its
script. Each request is filed in the observatory's Redmine, the queue its
observers pick targets from, with one issue per target whatever the instruments.
"""

import json
import re
from contextlib import asynccontextmanager

import aiohttp
import sqlalchemy as sa
from astropy.coordinates import SkyCoord
from astropy.time import Time, TimeDelta
from sqlalchemy.orm import selectinload

from baselayer.app.env import load_env

from ..utils import http
from ..utils.app import get_app_base_url
from . import FollowUpAPI
from .interface import push_followup_refresh

env, cfg = load_env()

REDMINE_URL = "https://luna.mpe.mpg.de/redmine"
REDMINE_TRACKER_ID = 4
REDMINE_WITHDRAWN_STATUS_ID = 6
REDMINE_OBSERVED_STATUS = "Observed"
REDMINE_FIELDS = {
    "instrument": 7,
    "object_name": 14,
    "ra": 3,
    "dec": 4,
    "maximum_airmass": 6,
    "lunar_phase": 2,
    "minimum_sky": 9,
    "maximum_seeing": 5,
    "transparency": 15,
}
REDMINE_INSTRUMENTS = {
    "Wendelstein 3KK": "3kk",
    "SEDM-FTW": "SEDM-FTW",
    "Wendelstein QHY600": "PIma",
}
LUNAR_PHASES = ["any", "dark", "gray", "bright"]
TRANSPARENCIES = ["any", "thin cirrus", "clear", "photometric"]
CONSTRAINT_DEFAULTS = {
    "maximum_airmass": 2.0,
    "maximum_seeing": 3.0,
    "minimum_sky": 16.0,
    "lunar_phase": "any",
    "transparency": "any",
}
CONSTRAINT_LABELS = {
    "maximum_airmass": "airmass",
    "maximum_seeing": "seeing",
    "minimum_sky": "sky",
    "lunar_phase": "lunar phase",
    "transparency": "transparency",
}

# The arm each 3KK filter sits in, the token the control language uses for it
# and its default exposure time. 3KK splits one pointing across three arms that
# expose at the same time, so a sequence names one filter from each.
THREEKK_FILTERS = {
    "sdssu": ("blue", "bu", 180),
    "sdssg": ("blue", "bg", 180),
    "sdssr": ("blue", "br", 180),
    "sdssi": ("red", "ri", 180),
    "sdssz": ("red", "rz", 180),
    "2massj": ("nir", "nJ", 180),
    "2massh": ("nir", "nH", 90),
    "2massks": ("nir", "nK", 60),
}

ARMS = ("blue", "red", "nir")
ARM_EXPOSURE_TOKENS = {"nir": "n", "red": "r", "blue": "b"}
DEFAULT_ARM_FILTERS = {"blue": "sdssg", "red": "sdssi", "nir": "2massks"}
ARM_TITLES = {"blue": "Blue", "red": "Red", "nir": "NIR"}

OBJECT_NAME = r"[A-Za-z0-9_+-]+"
CONTROL_CHARACTERS = r"[\x00-\x1f\x7f]"

SEQUENCE_INSTRUMENTS = {"Wendelstein 3KK"}
IMAGING_INSTRUMENTS = {"Wendelstein QHY600"}
SPECTROGRAPH_INSTRUMENTS = {"SEDM-FTW"}
SPECTROGRAPH_MINIMUM_DEC = -12
SUPPORTED_INSTRUMENTS = set(REDMINE_INSTRUMENTS)


def filters_for_arm(instrument, arm):
    """The instrument's filters that sit in one 3KK arm."""
    return [
        f
        for f in (instrument.to_dict().get("filters") or [])
        if THREEKK_FILTERS.get(f, (None,))[0] == arm
    ]


def validate_request(request, instrument):
    """Check a payload before it reaches the observer."""
    instrument_name = getattr(instrument, "name", None)
    if instrument_name not in SUPPORTED_INSTRUMENTS:
        raise ValueError(
            f"Wendelstein requests are implemented for "
            f"{', '.join(sorted(SUPPORTED_INSTRUMENTS))}, not {instrument_name}."
        )

    payload = request.payload or {}
    sequenced = instrument_name in SEQUENCE_INSTRUMENTS
    imaged = instrument_name in IMAGING_INSTRUMENTS
    spectrograph = instrument_name in SPECTROGRAPH_INSTRUMENTS
    dated = ["start_date", "end_date", "priority"]
    listed = ["sequences", "dither_size"] if sequenced else []
    if imaged:
        listed = ["exposures", "dither_size"]
    if spectrograph:
        listed = ["exposure_time", "exposure_count"]
    for param in listed + dated:
        if param not in payload:
            raise ValueError(f"Parameter {param} required.")

    object_name = str(payload.get("object_name") or request.obj_id)
    if not re.fullmatch(OBJECT_NAME, object_name):
        raise ValueError(
            f"The object name {object_name!r} may only contain letters, digits and _+-"
        )
    if sequenced:
        sequences = payload["sequences"]
        if not isinstance(sequences, list) or not sequences:
            raise ValueError("At least one sequence is required.")
    for param in dated:
        if re.search(CONTROL_CHARACTERS, str(payload[param])):
            raise ValueError(f"Parameter {param} cannot contain control characters.")
    if imaged:
        _validate_exposures(payload["exposures"], instrument)
    if spectrograph:
        for key in listed:
            if not isinstance(payload[key], (int, float)) or payload[key] <= 0:
                raise ValueError(f"Parameter {key} must be positive.")
    if not sequenced:
        return

    known = instrument.to_dict().get("filters") or []
    for index, sequence in enumerate(sequences, start=1):
        for arm in ARMS:
            filt = sequence.get(f"{arm}_filter")
            if filt in (None, ""):
                continue
            if filt not in known:
                raise ValueError(
                    f"Sequence {index}: filter {filt} is not on {instrument_name}."
                )
            if THREEKK_FILTERS.get(filt, (None,))[0] != arm:
                raise ValueError(
                    f"Sequence {index}: filter {filt} is not in the {arm} arm."
                )
        if not any(sequence.get(f"{arm}_filter") for arm in ARMS):
            raise ValueError(f"Sequence {index}: at least one filter is required.")
        for arm in ARMS:
            if not sequence.get(f"{arm}_filter"):
                continue
            exposure_time = sequence.get(f"{arm}_exposure_time")
            if exposure_time is None:
                continue
            if not isinstance(exposure_time, (int, float)) or round(exposure_time) < 1:
                raise ValueError(
                    f"Sequence {index}: {arm} exposure time must round to at least 1 s."
                )


def _validate_exposures(exposures, instrument):
    if not isinstance(exposures, list) or not exposures:
        raise ValueError("At least one exposure is required.")
    known = instrument.to_dict().get("filters") or []
    for index, exposure in enumerate(exposures, start=1):
        if exposure.get("filter") not in known:
            raise ValueError(
                f"Exposure {index}: filter {exposure.get('filter')}"
                f" is not on {instrument.name}."
            )
        for key in ["exposure_time", "exposure_count"]:
            value = exposure.get(key)
            if not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f"Exposure {index}: {key} must be positive.")


def _sexagesimal(obj):
    """The object's position in the sexagesimal form the radec commands take."""
    coord = SkyCoord(ra=obj.ra, dec=obj.dec, unit="deg")
    return coord.to_string("hmsdms", sep=":", precision=2).split(" ")


def _exposure_line(sequence):
    """The 2mt line for one sequence.

    One time for every arm collapses to the bare form the control language
    accepts; otherwise each arm carries its own token. An arm without a time
    takes its filter's default.
    """
    times = {
        arm: round(
            sequence.get(f"{arm}_exposure_time")
            or THREEKK_FILTERS[sequence[f"{arm}_filter"]][2]
        )
        for arm in ARMS
        if sequence.get(f"{arm}_filter")
    }
    distinct = set(times.values())
    if len(distinct) == 1:
        return f"2mt {distinct.pop()}"
    parts = [f"{ARM_EXPOSURE_TOKENS[arm]}{time}" for arm, time in times.items()]
    return "2mt " + " ".join(parts)


def _filter_line(sequence):
    """The 2mf line naming one filter per arm."""
    parts = []
    for arm in ARMS:
        filt = sequence.get(f"{arm}_filter")
        if filt:
            parts.append(THREEKK_FILTERS[filt][1])
    return "2mf " + " ".join(parts)


def generate_script(request, instrument, issue_id=None):
    """The observer's script for one request.

    Built from the payload rather than stored, so a request edited after
    submission yields the corrected script.
    """
    validate_request(request, instrument)
    payload = request.payload
    ra, dec = _sexagesimal(request.obj)
    sequenced = instrument.name in SEQUENCE_INSTRUMENTS
    telescope = "43" if instrument.name in IMAGING_INSTRUMENTS else "2m"
    issue_id = issue_id or _issue(request)[0]
    obj_line = f"{telescope}obj {payload.get('object_name') or request.obj_id}"
    if issue_id:
        obj_line += f" {issue_id}"
    radec_line = f"{telescope}radec {ra} {dec}"

    comment = str(payload.get("comment") or "").strip()
    lines = [
        f"# {request.obj_id}, requested through SkyPortal",
        f"# window {payload['start_date']} to {payload['end_date']} UT,"
        f" priority {payload['priority']}",
        *[f"# {line}" for line in comment.splitlines()],
        "",
    ]

    if instrument.name in SPECTROGRAPH_INSTRUMENTS:
        lines += [
            obj_line,
            f"{radec_line} acquire",
            f"2mt {_number(payload['exposure_time'])}",
            f"2mo {int(payload['exposure_count'])}",
        ]
        return "\n".join(lines) + "\n"

    if sequenced:
        blocks = [
            (
                _filter_line(sequence),
                [
                    _exposure_line(sequence),
                    f"2mo {int(sequence.get('exposure_count') or 1)}",
                ],
            )
            for sequence in payload["sequences"]
        ]
    else:
        blocks = [
            (
                f"43f {_filter_label(exposure['filter'])}",
                [
                    f"43t {_number(exposure['exposure_time'])}",
                    f"43o {int(exposure['exposure_count'])}",
                ],
            )
            for exposure in payload["exposures"]
        ]

    lines += [
        f"{telescope}dithersize {int(payload['dither_size'])}",
        obj_line,
        radec_line,
        "",
        blocks[0][0],
    ]
    if payload.get("autofocus", True):
        lines.append("")
        if sequenced:
            lines.append("2mh calcz")
        lines.append(f"{telescope}autofocus")

    for index, (filter_line, exposure_lines) in enumerate(blocks):
        lines += ["", obj_line, radec_line]
        if index:
            lines.append(filter_line)
        lines += exposure_lines

    return "\n".join(lines) + "\n"


async def _reload(request, session):
    from ..models import Allocation, FollowupRequest

    return await session.scalar(
        sa.select(FollowupRequest)
        .where(FollowupRequest.id == request.id)
        .options(
            selectinload(FollowupRequest.allocation).selectinload(
                Allocation.instrument
            ),
            selectinload(FollowupRequest.obj),
            selectinload(FollowupRequest.transactions),
            selectinload(FollowupRequest.requester),
        )
    )


async def _latest_photometry(request, session):
    """The latest detection in each filter the requester can see, newest first."""
    from ..models import Photometry
    from ..models.photometry import PHOT_DETECTION_THRESHOLD, REDUCED_IMAGE_ORIGIN

    if request.requester is None:
        return []
    points = await session.scalars(
        Photometry.select(request.requester)
        .where(
            Photometry.obj_id == request.obj_id,
            Photometry.flux > 0,
            Photometry.snr > PHOT_DETECTION_THRESHOLD,
            Photometry.origin.is_distinct_from(REDUCED_IMAGE_ORIGIN),
        )
        .distinct(Photometry.filter)
        .order_by(Photometry.filter, Photometry.mjd.desc())
    )
    return sorted(points, key=lambda point: point.mjd, reverse=True)


def _redmine(request):
    """The Redmine base URL and auth headers."""
    altdata = request.allocation.altdata or {}
    if not altdata.get("api_key"):
        raise ValueError("The allocation has no Redmine API key.")
    url = (altdata.get("redmine_url") or REDMINE_URL).rstrip("/")
    return url, {"X-Redmine-API-Key": altdata["api_key"]}


@asynccontextmanager
async def _redmine_session():
    try:
        async with aiohttp.ClientSession() as http_session:
            yield http_session
    except (aiohttp.ClientConnectionError, TimeoutError) as e:
        raise ValueError(
            "Wendelstein's Redmine is not responding, try again later."
        ) from e


def _issue(request):
    """The request's issue id, and whether the request opened it or joined it."""
    joined = None
    for transaction in request.transactions:
        response = transaction.response or {}
        if not response.get("ok"):
            continue
        try:
            return json.loads(response.get("content"))["issue"]["id"], True
        except (TypeError, ValueError, KeyError):
            pass
        match = re.search(
            r"/issues/(\d+)\.json$", (transaction.request or {}).get("url", "")
        )
        if match:
            joined = int(match.group(1))
    return joined, False


def _instruments(issue):
    fields = {f["id"]: f.get("value") for f in issue.get("custom_fields", [])}
    instruments = fields.get(REDMINE_FIELDS["instrument"]) or []
    return instruments if isinstance(instruments, list) else [instruments]


async def _issue_state(http_session, url, headers, issue_id):
    """The issue and whether it is closed, or None once deleted."""
    async with http_session.get(f"{url}/issues/{issue_id}.json", headers=headers) as r:
        content = await r.text()
        if r.status == 404:
            return None
        if r.status != 200:
            raise ValueError(f"Redmine returned status {r.status}: {content}")
    issue = json.loads(content)["issue"]
    # Issues carry no is_closed on this Redmine version, only the status list does.
    async with http_session.get(f"{url}/issue_statuses.json", headers=headers) as r:
        statuses = (await r.json())["issue_statuses"]
    closed = {s["id"] for s in statuses if s.get("is_closed")}
    return issue, issue["status"]["id"] in closed


async def _open_issue_for(http_session, url, headers, name):
    """An open issue for this target from any requester, with its instruments."""
    params = {"status_id": "open", "limit": 100, "offset": 0}
    while True:
        async with http_session.get(
            f"{url}/issues.json", params=params, headers=headers
        ) as r:
            content = await r.text()
            if r.status != 200:
                raise ValueError(f"Redmine returned status {r.status}: {content}")
        page = json.loads(content)
        # Objectname is not a filter on this Redmine, so it is matched here.
        for issue in page["issues"]:
            fields = {f["id"]: f.get("value") for f in issue.get("custom_fields", [])}
            if fields.get(REDMINE_FIELDS["object_name"]) == name:
                return issue["id"], _instruments(issue)
        params["offset"] += params["limit"]
        if params["offset"] >= page["total_count"]:
            return None


def _number(value):
    return f"{float(value):g}"


def _filter_label(filt):
    return filt.removeprefix("sdss")


def _issue_fields(request, photometry):
    """The issue as the observers write theirs."""
    payload = request.payload
    obj = request.obj
    name = payload.get("object_name") or request.obj_id
    requester = request.requester
    who = requester and (
        f"{requester.first_name or ''} {requester.last_name or ''}".strip()
        or requester.username
    )
    ra, dec = _sexagesimal(obj)
    comment = str(payload.get("comment") or "").strip()
    exposures = payload.get("exposures") or []
    lines = []
    if payload.get("purpose"):
        lines.append(f"Purpose: {payload['purpose']}")
    if exposures:
        labels = {_filter_label(e["filter"]) for e in exposures}
        lines.append(f"Filters: {''.join(sorted(labels, key='ugriz'.find))}")
        if payload.get("dither_size"):
            lines.append(f"Dither size: {_number(payload['dither_size'])}")
    if lines:
        lines.append("")
    lines += [
        "Notes:",
        f"* Requested{f' by {who}' if who else ''} through SkyPortal for"
        f" {payload['start_date']} to {payload['end_date']} UT,"
        f" priority {payload['priority']}",
        *[f"* {line}" for line in comment.splitlines() if line.strip()],
        "",
        "Coordinates:",
        f"{ra} {dec}",
    ]
    if photometry:
        lines += ["", "Latest photometry:"]
        lines += [
            f"* {point.filter} {point.mag:.2f} ± {point.e_mag:.2f} mag,"
            f" {Time(point.mjd, format='mjd').strftime('%Y-%m-%d %H:%M')} UT"
            for point in photometry
        ]
    exposure_lines = [
        f"* {_filter_label(e['filter'])}: {int(e['exposure_count'])}"
        f" x {_number(e['exposure_time'])} s"
        for e in exposures
    ]
    if payload.get("exposure_time"):
        exposure_lines.append(
            f"* {int(payload['exposure_count'])} x {_number(payload['exposure_time'])} s"
        )
    if exposure_lines:
        lines += ["", "Exposures:", *exposure_lines]
    lines += [
        "",
        "Links:",
        f"{get_app_base_url()}/source/{request.obj_id}",
        "",
        "Visibility:",
        f"https://airmass.org/chart/obsid:wendelstein/object:{name}"
        f"/ra:{obj.ra:.6f}/dec:{obj.dec:.6f}",
    ]

    values = {
        "instrument": [REDMINE_INSTRUMENTS[request.allocation.instrument.name]],
        "object_name": name,
        "ra": f"{obj.ra / 15:.2f}",
        "dec": f"{obj.dec:.2f}",
    }
    for key, default in CONSTRAINT_DEFAULTS.items():
        value = default if payload.get(key) is None else payload[key]
        values[key] = _number(value) if isinstance(default, float) else value
    custom_fields = [
        {"id": REDMINE_FIELDS[key], "value": value} for key, value in values.items()
    ]

    return {
        "subject": f"{name} ({cfg['app.title']} request {request.id})",
        "description": "\n".join(lines),
        "start_date": Time(payload["start_date"]).datetime.date().isoformat(),
        "due_date": Time(payload["end_date"]).datetime.date().isoformat(),
        "custom_fields": custom_fields,
    }


async def _send_issue(http_session, request, session, method, url, headers, issue):
    """Create or update an issue, recording the exchange and its outcome."""
    from ..models import FacilityTransaction

    body = {"issue": issue}
    async with http_session.request(method, url, json=body, headers=headers) as r:
        content = await r.text()
    request.status = "submitted" if r.status < 300 else f"rejected: {content}"
    session.add(
        FacilityTransaction(
            request=http.serialize_aiohttp_request(method, url, body=body),
            response=await http.serialize_aiohttp_response(r, content),
            followup_request=request,
            initiator_id=request.last_modified_by_id,
        )
    )
    return r.status, content


async def _sync_issue(request, session):
    """Open the target's Redmine issue or join its open one, then note each edit.

    The script names the issue, so a new issue is opened before its script is
    attached, and callers check that the script renders first.
    """
    url, headers = _redmine(request)
    altdata = request.allocation.altdata
    instrument = request.allocation.instrument
    tag = REDMINE_INSTRUMENTS[instrument.name]
    name = request.payload.get("object_name") or request.obj_id
    science_case = request.payload.get("science_case")
    project_id = science_case or altdata.get("project_id")
    issue_id, opened = _issue(request)
    if (
        issue_id is None
        and instrument.name in SPECTROGRAPH_INSTRUMENTS
        and request.obj.dec < SPECTROGRAPH_MINIMUM_DEC
        and not request.payload.get("allow_low_declination")
    ):
        raise ValueError(
            f"{name} is at declination {request.obj.dec:.1f}, too low for"
            f" {instrument.name}. Tick 'Submit even below declination"
            f" {SPECTROGRAPH_MINIMUM_DEC}' to submit anyway."
        )
    fields = _issue_fields(request, await _latest_photometry(request, session))

    async with _redmine_session() as http_session:
        joined = None
        if issue_id is None and not request.payload.get("open_duplicate_issue"):
            joined = await _open_issue_for(http_session, url, headers, name)
            if joined is not None and tag in joined[1]:
                raise ValueError(
                    f"{url}/issues/{joined[0]} is already open for {name} on"
                    f" {tag}. Tick 'Create a new issue even if one is"
                    " already open' to submit anyway."
                )

        created = issue_id is None and joined is None
        if created:
            status, content = await _send_issue(
                http_session,
                request,
                session,
                "POST",
                f"{url}/issues.json",
                headers,
                {
                    **fields,
                    "project_id": project_id,
                    "tracker_id": altdata.get("tracker_id") or REDMINE_TRACKER_ID,
                },
            )
            if status >= 300:
                return
            issue_id = json.loads(content)["issue"]["id"]
            issue = {}
        else:
            values = {f["id"]: f["value"] for f in fields["custom_fields"]}
            cases = (instrument.configuration_data or {}).get("science_cases") or {}
            note = [
                f"{instrument.name} request {request.id}"
                f" {'updated in' if issue_id else 'from'} {cfg['app.title']}.",
                "",
                "Constraints: "
                + ", ".join(
                    f"{label} {values[REDMINE_FIELDS[key]]}"
                    for key, label in CONSTRAINT_LABELS.items()
                ),
            ]
            if science_case:
                note.append(f"Science case: {cases.get(science_case, science_case)}")
            issue = {"notes": "\n".join([*note, "", fields["description"]])}
            if joined is not None:
                issue["custom_fields"] = [
                    {"id": REDMINE_FIELDS["instrument"], "value": [*joined[1], tag]}
                ]
            elif opened:
                # Other requests may have joined, so its instruments stay as they are.
                issue.update(
                    {k: v for k, v in fields.items() if k != "custom_fields"},
                    project_id=project_id,
                    custom_fields=[
                        f
                        for f in fields["custom_fields"]
                        if f["id"] != REDMINE_FIELDS["instrument"]
                    ],
                )
            issue_id = issue_id or joined[0]

        try:
            filename = f"{name}-{tag}-{request.id}.txt"
            async with http_session.post(
                f"{url}/uploads.json",
                params={"filename": filename},
                data=generate_script(request, instrument, issue_id).encode(),
                headers={**headers, "Content-Type": "application/octet-stream"},
            ) as r:
                content = await r.text()
                if r.status >= 300:
                    raise ValueError(
                        f"Redmine refused the script: status {r.status}: {content}"
                    )
            issue["uploads"] = [
                {
                    "token": json.loads(content)["upload"]["token"],
                    "filename": filename,
                    "content_type": "text/plain",
                }
            ]
            await _send_issue(
                http_session,
                request,
                session,
                "PUT",
                f"{url}/issues/{issue_id}.json",
                headers,
                issue,
            )
        except Exception as e:
            # Raising would lose the record of the issue just opened.
            if not created:
                raise
            request.status = (
                f"failed to submit: issue {issue_id} has no script attached: {e}"
            )


class WENDELSTEINAPI(FollowUpAPI):
    """SkyPortal interface to the Wendelstein Observatory telescopes."""

    generate_script = staticmethod(generate_script)

    @staticmethod
    async def submit(request, session, **kwargs):
        """File a request in Redmine.

        The request opens an issue for its target, or joins the one already
        open there. Its script, also served at
        ``/api/followup_request/{id}/script``, is attached to the issue.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to submit.
        session: sqlalchemy.Session
            Database session for this transaction
        """
        request = await _reload(request, session)
        generate_script(request, request.allocation.instrument)
        await _sync_issue(request, session)

        push_followup_refresh(
            request.obj.internal_key, request.last_modified_by_id, **kwargs
        )

    @staticmethod
    async def get(request, session, **kwargs):
        """Mark a request completed once its Redmine issue is set to Observed.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to check.
        session: sqlalchemy.Session
            Database session for this transaction
        """
        request = await _reload(request, session)
        issue_id, _ = _issue(request)
        if issue_id is None:
            raise ValueError("This request has no Redmine issue.")
        url, headers = _redmine(request)

        async with _redmine_session() as http_session:
            state = await _issue_state(http_session, url, headers, issue_id)
        if state is None:
            raise ValueError(f"Redmine issue {issue_id} no longer exists.")

        issue, closed = state
        name = issue["status"]["name"]
        if name == REDMINE_OBSERVED_STATUS:
            request.status = "completed"
        elif closed:
            request.status = name.lower()

    @staticmethod
    async def delete(request, session, **kwargs):
        """Delete a request, taking its instrument off its Redmine issue first.

        The issue is closed once no instrument is left on it.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The request to delete.
        session: sqlalchemy.Session
            Database session for this transaction
        """
        from ..models import FollowupRequest

        request = await _reload(request, session)
        obj_internal_key = request.obj.internal_key
        last_modified_by_id = request.last_modified_by_id

        issue_id, _ = _issue(request)
        if issue_id is not None:
            url, headers = _redmine(request)
            altdata = request.allocation.altdata
            instrument = request.allocation.instrument.name
            async with _redmine_session() as http_session:
                state = await _issue_state(http_session, url, headers, issue_id)
                if state is not None and not state[1]:
                    tag = REDMINE_INSTRUMENTS[instrument]
                    others = [i for i in _instruments(state[0]) if i != tag]
                    if others:
                        issue = {
                            "custom_fields": [
                                {"id": REDMINE_FIELDS["instrument"], "value": others}
                            ],
                            "notes": f"{instrument} request {request.id}"
                            f" withdrawn in {cfg['app.title']}.",
                        }
                    else:
                        issue = {
                            "status_id": altdata.get("withdrawn_status_id")
                            or REDMINE_WITHDRAWN_STATUS_ID,
                            "notes": "Withdrawn in SkyPortal.",
                        }
                    body = {"issue": issue}
                    async with http_session.put(
                        f"{url}/issues/{issue_id}.json", json=body, headers=headers
                    ) as r:
                        content = await r.text()
                        if r.status >= 300:
                            raise ValueError(
                                f"Could not close Redmine issue {issue_id}:"
                                f" status {r.status}: {content}"
                            )

        await session.execute(
            FollowupRequest.__table__.delete().where(
                FollowupRequest.id == request.id,
            )
        )

        push_followup_refresh(obj_internal_key, last_modified_by_id, **kwargs)

    @staticmethod
    async def update(request, session, **kwargs):
        """Re-validate an edited request and refresh its Redmine issue.

        Parameters
        ----------
        request: skyportal.models.FollowupRequest
            The updated request.
        session: sqlalchemy.Session
            Database session for this transaction
        """
        request = await _reload(request, session)
        generate_script(request, request.allocation.instrument)
        await _sync_issue(request, session)

        push_followup_refresh(
            request.obj.internal_key, request.last_modified_by_id, **kwargs
        )

    @staticmethod
    def custom_json_schema(instrument, user, **kwargs):
        """The request form, with 3KK sequences, SEDM-FTW or 43cm exposures."""
        properties = {
            "object_name": {
                "title": "Object name",
                "type": "string",
                "description": "Defaults to the SkyPortal object id.",
                "pattern": f"^{OBJECT_NAME}$",
            },
            "purpose": {
                "title": "Purpose",
                "type": "string",
                "enum": ["Classification", "Follow-up"],
                "description": "Classification requests are withdrawn once the"
                " source is classified.",
            },
            "priority": {
                "type": "number",
                "default": 1.0,
                "minimum": 0.0,
                "maximum": 5.0,
                "title": "Priority",
            },
            "start_date": {
                "type": "string",
                "default": Time.now().isot,
                "title": "Start Date (UT)",
            },
            "end_date": {
                "type": "string",
                "title": "End Date (UT)",
                "default": (Time.now() + TimeDelta(7, format="jd")).isot,
            },
            "maximum_airmass": {
                "title": "Maximum airmass",
                "type": "number",
                "minimum": 1.0,
            },
            "maximum_seeing": {
                "title": "Maximum seeing [arcsec]",
                "type": "number",
                "exclusiveMinimum": 0,
            },
            "minimum_sky": {
                "title": "Minimum sky brightness [mag/arcsec^2]",
                "type": "number",
            },
            "lunar_phase": {
                "title": "Lunar phase",
                "type": "string",
                "enum": LUNAR_PHASES,
            },
            "transparency": {
                "title": "Transparency",
                "type": "string",
                "enum": TRANSPARENCIES,
            },
            "comment": {
                "type": "string",
                "title": "Note to the observer",
            },
            "open_duplicate_issue": {
                "type": "boolean",
                "title": "Create a new issue even if one is already open",
                "default": False,
            },
        }
        for key, default in CONSTRAINT_DEFAULTS.items():
            properties[key]["default"] = default
        required = [
            "purpose",
            "priority",
            "start_date",
            "end_date",
            *CONSTRAINT_DEFAULTS,
        ]
        science_cases = (getattr(instrument, "configuration_data", None) or {}).get(
            "science_cases"
        )
        if science_cases:
            properties = {
                "science_case": {
                    "title": "Science case",
                    "type": "string",
                    "oneOf": [
                        {"const": project, "title": title}
                        for project, title in sorted(
                            science_cases.items(), key=lambda case: case[1].lower()
                        )
                    ],
                },
                **properties,
            }
            required.append("science_case")
        autofocus = {
            "title": "Autofocus after the slew",
            "type": "boolean",
            "default": True,
        }
        name = getattr(instrument, "name", None)
        if name in IMAGING_INSTRUMENTS:
            filters = instrument.to_dict().get("filters") or []
            exposure = {
                "type": "object",
                "properties": {
                    "filter": {"type": "string", "title": "Filter", "enum": filters},
                    "exposure_time": {
                        "type": "number",
                        "title": "Exposure time [s]",
                        "default": 300,
                        "exclusiveMinimum": 0,
                    },
                    "exposure_count": {
                        "type": "integer",
                        "title": "Exposures",
                        "default": 10,
                        "minimum": 1,
                    },
                },
                "required": ["filter", "exposure_time", "exposure_count"],
            }
            default_filter = (
                "sdssr" if "sdssr" in filters else next(iter(filters), None)
            )
            return {
                "type": "object",
                "properties": {
                    "exposures": {
                        "type": "array",
                        "title": "Exposures",
                        "minItems": 1,
                        "items": exposure,
                        "default": [
                            {
                                "filter": default_filter,
                                "exposure_time": 300,
                                "exposure_count": 10,
                            }
                        ],
                    },
                    "dither_size": {
                        "title": "Dither size",
                        "type": "number",
                        "default": 250,
                        "exclusiveMinimum": 0,
                    },
                    "autofocus": autofocus,
                    **properties,
                },
                "required": ["exposures", "dither_size", *required],
            }
        if name in SPECTROGRAPH_INSTRUMENTS:
            return {
                "type": "object",
                "properties": {
                    "exposure_time": {
                        "type": "number",
                        "title": "Exposure time [s]",
                        "default": 900,
                        "exclusiveMinimum": 0,
                    },
                    "exposure_count": {
                        "type": "integer",
                        "title": "Exposures",
                        "default": 1,
                        "minimum": 1,
                    },
                    **properties,
                    "allow_low_declination": {
                        "type": "boolean",
                        "title": "Submit even below declination"
                        f" {SPECTROGRAPH_MINIMUM_DEC}",
                        "default": False,
                        "description": "For bright or important targets.",
                    },
                },
                "required": ["exposure_time", "exposure_count", *required],
            }
        if name not in SEQUENCE_INSTRUMENTS:
            return {"type": "object", "properties": properties, "required": required}

        sequence = {
            "type": "object",
            "properties": {},
        }
        default_sequence = {}
        arms = {arm: filters_for_arm(instrument, arm) for arm in ARMS}
        arms = {arm: options for arm, options in arms.items() if options}
        for arm, options in arms.items():
            sequence["properties"][f"{arm}_filter"] = {
                "type": "string",
                "title": f"{ARM_TITLES[arm]} filter",
                "enum": options,
            }
            default_filter = DEFAULT_ARM_FILTERS[arm]
            default_sequence[f"{arm}_filter"] = (
                default_filter if default_filter in options else options[0]
            )
        for arm in arms:
            sequence["properties"][f"{arm}_exposure_time"] = {
                "type": "number",
                "title": f"{ARM_TITLES[arm]} exposure time [s]",
                "exclusiveMinimum": 0,
                "description": (
                    "Default 180 s in J, 90 s in H, 60 s in Ks."
                    if arm == "nir"
                    else "Default 180 s. Overheads are lowest at a multiple"
                    " of the NIR time plus about 30 s."
                ),
            }
        sequence["properties"]["exposure_count"] = {
            "type": "number",
            "title": "Exposures",
            "default": 5,
            "minimum": 1,
        }
        default_sequence["exposure_count"] = 5

        return {
            "type": "object",
            "properties": {
                "sequences": {
                    "type": "array",
                    "title": "Sequences",
                    "minItems": 1,
                    "items": sequence,
                    "default": [default_sequence],
                },
                "dither_size": {
                    "title": "Dither size",
                    "type": "number",
                    "default": 175,
                },
                "autofocus": autofocus,
                **properties,
            },
            "required": ["sequences", "dither_size", *required],
        }

    form_json_schema_altdata = {
        "type": "object",
        "properties": {
            "redmine_url": {
                "type": "string",
                "title": "Redmine URL",
                "default": REDMINE_URL,
            },
            "api_key": {
                "type": "string",
                "title": "Redmine API key",
            },
            "project_id": {
                "type": "string",
                "title": "Redmine project identifier",
            },
            "tracker_id": {
                "type": "integer",
                "title": "Redmine tracker id",
                "default": REDMINE_TRACKER_ID,
            },
            "withdrawn_status_id": {
                "type": "integer",
                "title": "Redmine status id of withdrawn requests",
                "default": REDMINE_WITHDRAWN_STATUS_ID,
            },
        },
        "required": ["api_key"],
    }

    ui_json_schema = {
        "comment": {"ui:widget": "textarea"},
        "sequences": {
            "items": {
                "ui:options": {"label": False},
                **{f"{arm}_filter": {"ui:placeholder": "None"} for arm in ARMS},
            }
        },
        "exposures": {"items": {"ui:options": {"label": False}}},
    }

    alias_lookup = {
        "dither_size": "Dither size",
        "exposure_count": "Exposures",
        "exposure_time": "Exposure time",
        "science_case": "Science case",
        "maximum_airmass": "Max airmass",
        "maximum_seeing": "Max seeing",
        "minimum_sky": "Min sky",
        "lunar_phase": "Lunar phase",
    }
