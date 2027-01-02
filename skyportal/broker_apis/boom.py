import json
import math
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import numpy as np
import requests
from pymongo import MongoClient

from baselayer.app.env import load_env
from baselayer.log import make_log

from ..utils.cache import Cache, cache_folder, dict_to_bytes
from ..utils.moving_object_track import activity, fwhm_ratio, sky_rate_arcsec_per_hour
from ..utils.survey import (
    SPACE_BASED_ID_PATTERNS,
    match_radius_arcsec,
    survey_from_object_id,
)
from .interface import BrokerAPI, normalize_module_streams

log = make_log("broker/boom")

_, cfg = load_env()

DEFAULT_SURVEY = "ZTF"
DEFAULT_SURVEYS = ["ZTF", "LSST", "DECAM"]
DEFAULT_TIMEOUT = 30  # seconds
# Filter validation runs the pipeline over data on BOOM, so it routinely exceeds
# the default; give the slow endpoints their own budget.
# Below the UI's 10 min cutoff for a pending validation.
VALIDATE_TIMEOUT = 480  # seconds
# A filter test over a wide localization scans far more than a cone: a Fermi
# GBM region takes minutes, where the default 30s is sized for a point query.
TEST_TIMEOUT = 600  # seconds
# BOOM runs a multi-position cone search one position at a time; stay under the
# 60s proxy timeout in front of the SkyPortal API.
BATCH_TIMEOUT = 55  # seconds
RADIUS_UNIT_MAP = {"deg": "Degrees", "arcmin": "Arcminutes", "arcsec": "Arcseconds"}
NO_CUTOUT_PROJECTION = {"cutoutScience": 0, "cutoutTemplate": 0, "cutoutDifference": 0}
FILTER_LINKS_TTL = timedelta(minutes=1)
HOST_FIELDS = (
    "objname",
    "catalog",
    "ra",
    "dec",
    "z",
    "z_err",
    "z_type",
    "dist_mpc",
    "sep_arcsec",
    "sep_kpc",
    "d_dlr",
)

cutouts_cache = Cache(
    cache_dir=f"{cache_folder}/broker_cutouts",
    max_age=cfg.get("misc.minutes_to_keep_broker_cutouts_cache", 1440) * 60,
)

# token cache keyed by (base_url, username): (token, expiry). Providers are
# stateless, so the short-lived bearer token is cached at module scope.
_TOKENS: dict = {}

# One MongoClient per store URI (the client pools connections internally).
_MONGO_CLIENTS: dict = {}


def _base_url(altdata):
    protocol = altdata.get("protocol", "https")
    host = altdata.get("host")
    if not host:
        raise ValueError("Broker altdata is missing 'host'.")
    port = altdata.get("port")
    suffix = f":{port}" if port and int(port) not in (80, 443) else ""
    return f"{protocol}://{host}{suffix}"


def _get_token(altdata, force=False):
    base_url = _base_url(altdata)
    username = altdata.get("username")
    password = altdata.get("password")
    if not username or not password:
        raise ValueError("Broker altdata must include 'username' and 'password'.")
    key = (base_url, username)
    cached = _TOKENS.get(key)
    if not force and cached and datetime.now(UTC) < cached[1]:
        return cached[0]
    response = requests.post(
        f"{base_url}/auth",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={"username": username, "password": password},
        timeout=DEFAULT_TIMEOUT,
    )
    response.raise_for_status()
    data = response.json()
    token = data["access_token"]
    expiry = datetime.now(UTC) + timedelta(seconds=data.get("expires_in", 3600))
    _TOKENS[key] = (token, expiry)
    return token


def _request(broker, method, path, *, params=None, json=None, timeout=DEFAULT_TIMEOUT):
    """Authenticated BOOM request; refreshes the token once on a 401."""
    altdata = broker.altdata or {}
    base_url = _base_url(altdata)
    url = f"{base_url}/{path.lstrip('/')}"
    for attempt in range(2):
        token = _get_token(altdata, force=(attempt == 1))
        response = requests.request(
            method,
            url,
            params=params,
            json=json,
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
            timeout=timeout,
        )
        if response.status_code != 401:
            break
    if not response.ok:
        try:
            body = response.json()
        except ValueError:
            body = None
        message = body.get("message") if isinstance(body, dict) else None
        raise requests.HTTPError(
            f"BOOM returned {response.status_code}: {message or response.reason}",
            response=response,
        )
    payload = response.json()
    return payload.get("data", payload) if isinstance(payload, dict) else payload


def _survey(kwargs, object_id=None):
    return (
        kwargs.get("survey")
        or survey_from_object_id(
            object_id or kwargs.get("objectId"), BOOMBROKER.surveys
        )
        or DEFAULT_SURVEY
    )


def _object_id_clause(object_id):
    """Mongo clause matching an objectId stored as text or, for LSST, as an int64."""
    text = str(object_id)
    return {"$in": [text, int(text)]} if text.isdigit() else text


MPC_STATION_SURVEYS = {
    "F51": "Pan-STARRS",
    "F52": "Pan-STARRS",
    "G96": "Catalina",
    "703": "Catalina",
    "V00": "Bok",
}


# BOOM rejects a filter test whose window is wider than this ("JD window for
# filter test cannot exceed 7.0 JD").
MAX_TEST_WINDOW_DAYS = 7.0

# ... and one whose pipeline does not end in a $project carrying objectId
# ("the last stage must be a $project stage that includes objectId").
DEFAULT_PROJECT_STAGE = {
    "$project": {"objectId": 1, "candid": 1, "candidate": 1, "coordinates": 1}
}


def _keep_ids(stage):
    """BOOM refuses a $project that leaves out _id or objectId."""
    spec = stage.get("$project") if isinstance(stage, dict) else None
    if not isinstance(spec, dict):
        return stage
    kept = {k: v for k, v in spec.items() if v or k not in ("_id", "objectId")}
    if not kept:
        return stage
    if any(kept.values()):
        kept["objectId"] = 1
    return {**stage, "$project": kept}


def _ensure_project_stage(pipeline):
    """Append BOOM's required terminal $project unless the caller wrote one."""
    # BOOM stores pipelines as JSON strings; parse so list() doesn't split the
    # string into single characters and send BOOM a garbage pipeline.
    if isinstance(pipeline, str):
        pipeline = json.loads(pipeline or "[]")
    stages = [_keep_ids(stage) for stage in pipeline or []]
    if stages and "$project" in stages[-1]:
        return stages
    return [*stages, DEFAULT_PROJECT_STAGE]


def _top_n(docs, sort_by, sort_order, limit):
    """The first ``limit`` docs by ``sort_by``, as the broker would have ordered
    them had the window not been split."""

    def key(doc):
        value = doc
        for part in str(sort_by).split("."):
            value = (value or {}).get(part) if isinstance(value, dict) else None
        return (value is None, value if value is not None else 0)

    ordered = sorted(docs, key=key, reverse=str(sort_order).lower() != "ascending")
    return ordered[: int(limit)] if limit else ordered


def _jd_windows(start_jd, end_jd, max_days):
    """Split [start_jd, end_jd] into consecutive spans of at most max_days.

    Truncating instead would silently drop most of the requested epoch range.
    """
    if start_jd is None or end_jd is None or max_days <= 0:
        return [(start_jd, end_jd)]
    if end_jd - start_jd <= max_days:
        return [(start_jd, end_jd)]
    windows, lo = [], start_jd
    while lo < end_jd:
        hi = min(lo + max_days, end_jd)
        windows.append((lo, hi))
        lo = hi
    return windows


def _whole_window(res, windows):
    """A sliced test's response, without the last slice's pipeline: its JD cut
    reads as the whole window having been narrowed."""
    if len(windows) < 2:
        return res
    return {
        **{key: value for key, value in res.items() if key != "pipeline"},
        "slices": len(windows),
    }


def _programids(kwargs, survey):
    """The programids the requester may see for ``survey``.

    ``permissions`` is injected by the handler from the user's streams; ``None``
    means unrestricted (system admin). A missing key grants nothing, so a caller
    that forgets to pass a scope will get no results.
    """
    permissions = kwargs.get("permissions", {})
    if permissions is None:
        return None
    return list(permissions.get(survey) or [])


NO_PROGRAMID_SURVEYS = {"LSST", "DECAM", "ARGUS", "ASKAP", "ROMAN", "JWST"}
ALL_ZTF_PROGRAMIDS = [1, 2, 3]
DENY_ALL = {"_id": {"$in": []}}


GAUSS_K = 0.01720209895


def _track_orbit(track):
    """A track's fitted conic, with the semi-major axis when it is bound."""
    orbit = track.get("orbit")
    if not orbit or orbit.get("e") is None or orbit.get("q") is None:
        return None
    e, q = orbit["e"], orbit["q"]
    a = q / (1 - e) if e < 1 else None
    elements = track.get("elements") or {}
    mean_anomaly = elements.get("mean_anomaly") if e < 1 else None
    tp = elements.get("tp")
    # BOOM's tp is the last perihelion, not the nearest.
    if tp is not None and mean_anomaly is not None and mean_anomaly > 180:
        tp += 2 * math.pi / GAUSS_K * a**1.5
    return {
        "epoch_jd": orbit.get("epoch_jd"),
        "e": e,
        "q": q,
        "a": a,
        "incl": elements.get("incl"),
        "node": elements.get("node"),
        "peri": elements.get("peri"),
        "mean_anomaly": mean_anomaly,
        "tp": tp,
        "rms_arcsec": track.get("bound_fit_residual_arcsec"),
        "n_fitted": track.get("bound_fit_detections"),
        "expected_rms_arcsec": track.get("expected_rms_arcsec"),
    }


def _scope_filter(kwargs, survey):
    """Mongo clause restricting a query to the requester's accessible programids."""
    programids = _programids(kwargs, survey)
    if programids is None:
        return {}
    if survey in NO_PROGRAMID_SURVEYS:
        return {} if programids else DENY_ALL
    return {"candidate.programid": {"$in": programids}}


def _epoch_filter(kwargs):
    """Mongo clause restricting a query to an alert-JD window.

    Callers crossmatching against a transient event (e.g. the GCN crossmatch
    service) care only about alerts near the event in time. Without this the
    cone search returns every alert ever recorded at that position, which for a
    well-observed field is both large and wrong.

    ``jd_start``/``jd_end`` are optional and either bound may be given alone.
    """
    jd_start, jd_end = kwargs.get("jd_start"), kwargs.get("jd_end")
    bounds = {}
    if jd_start is not None:
        bounds["$gte"] = float(jd_start)
    if jd_end is not None:
        bounds["$lte"] = float(jd_end)
    return {"candidate.jd": bounds} if bounds else {}


def _scope_history(record, programids):
    """Drop history points outside the requester's programids: an alert the user
    may see can still carry partnership-only ``prv_candidates``/``fp_hists``.
    """
    if programids is None or not isinstance(record, dict):
        return record
    allowed = set(programids)
    for key in ("prv_candidates", "prv_nondetections", "fp_hists"):
        points = record.get(key)
        if isinstance(points, list):
            record[key] = [p for p in points if p.get("programid", 1) in allowed]
    return record


def _passing_alerts(broker, survey, results):
    """The passing alerts without cutouts, keyed by candid, fetched in one query."""
    candids = [
        int(doc["_id"]) if str(doc["_id"]).lstrip("-").isdigit() else doc["_id"]
        for doc in results
        if doc.get("_id") is not None
    ]
    if not candids:
        return {}
    try:
        alerts = _request(
            broker,
            "POST",
            "queries/find",
            json={
                "catalog_name": f"{survey}_alerts",
                "filter": {"_id": {"$in": candids}},
                "projection": {
                    **NO_CUTOUT_PROJECTION,
                    "properties": 0,
                    "coordinates": 0,
                },
                "max_time_ms": 10000,
            },
        )
    except Exception as e:
        log(f"Could not fetch the passing alerts of a filter test: {e}")
        return {}
    by_candid = {}
    for alert in alerts if isinstance(alerts, list) else []:
        alert = _to_standard(survey, alert)
        candid = str(alert.get("_id"))
        alert["_id"] = candid
        if isinstance(alert.get("candidate"), dict):
            alert["candidate"]["candid"] = candid
        by_candid[candid] = alert
    return by_candid


def _decam_to_standard(record):
    """Expose a DECam alert's aperture photometry (``magap``, difference flux in
    uJy) under the names the shared save and the alert plot read."""
    if not isinstance(record, dict):
        return record
    points = [record.get("candidate") or {}]
    for key in ("prv_candidates", "fp_hists"):
        points += record.get(key) or []
    for p in points:
        if p.get("forcediffimflux") is not None:
            p["psfFlux"] = p["forcediffimflux"] * 1e3
        if p.get("forcediffimfluxunc") is not None:
            p["psfFluxErr"] = p["forcediffimfluxunc"] * 1e3
        p.setdefault("magpsf", p.get("magap"))
        p.setdefault("sigmapsf", p.get("sigmagap"))
    return record


_ARGUS_BANDS = {1: "beta", 2: "rho"}
_AB_NJY_ZEROPOINT = 31.4
_LANES = ((30, "1s"), (450, "1m"), (1800, "15m"), (43200, "1h"))


def _lane(cadence):
    """How long the images behind a point span, from ``cadence`` in seconds:
    "1s" to "1h" for Argus, and days, as in "7d", for it and for stacks."""
    if cadence is None:
        return None
    days = f"{max(round(cadence / 86400), 1)}d"
    return next((lane for limit, lane in _LANES if cadence < limit), days)


def _argus_to_standard(record):
    """Argus mags as ``magpsf`` and nJy ``psfFlux``; ``psfFluxDif`` is not nJy."""
    if not isinstance(record, dict):
        return record
    candidate = record.get("candidate") or {}
    candidate.setdefault("cadence", record.get("alertCadence"))
    for p in [candidate, *(record.get("prv_candidates") or [])]:
        p.setdefault("band", _ARGUS_BANDS.get(p.get("filter")))
        p.setdefault("lane", _lane(p.get("cadence")))
        mag, mag_err = p.get("psfMagnitudeDif"), p.get("psfMagnitudeDifErr")
        if mag is None or mag_err is None or not math.isfinite(mag + mag_err):
            continue
        p.setdefault("magpsf", mag)
        p.setdefault("sigmapsf", mag_err)
        flux = 10 ** ((_AB_NJY_ZEROPOINT - mag) / 2.5)
        p["psfFlux"] = flux if p.get("isFluxPositive", True) else -flux
        p["psfFluxErr"] = flux * mag_err / 1.0857
    return record


def _askap_to_standard(record):
    """VAST peak flux (mJy) as nJy ``psfFlux`` and its AB mag as ``magpsf``."""
    if not isinstance(record, dict):
        return record
    points = [record.get("candidate") or {}]
    for key in ("prv_candidates", "fp_hists"):
        points += record.get(key) or []
    for p in points:
        if p.get("frequency") is not None:
            p.setdefault("band", f"askap-{p['frequency']:.0f}MHz")
        flux, flux_err = p.get("flux_peak"), p.get("flux_peak_err")
        if flux is None or flux_err is None:
            continue
        p["psfFlux"], p["psfFluxErr"] = flux * 1e6, flux_err * 1e6
        if flux > 0:
            p.setdefault("magpsf", _AB_NJY_ZEROPOINT - 2.5 * math.log10(flux * 1e6))
            p.setdefault("sigmapsf", 1.0857 * flux_err / flux)
    return record


_TO_STANDARD = {
    "DECAM": _decam_to_standard,
    "ARGUS": _argus_to_standard,
    "ASKAP": _askap_to_standard,
}
# Alerts of stacks only have a difference cutout, so single images go first: these
# have no cadence, which sorts before any number.
_BRIGHTEST_FIRST = {
    "DECAM": {"candidate.magap": 1},
    "ARGUS": {"candidate.psfMagnitudeDif": 1},
    "ASKAP": {"candidate.flux_peak": -1},
    "ROMAN": {"candidate.cadence": 1, "candidate.magpsf": 1},
    "JWST": {"candidate.cadence": 1, "candidate.magpsf": 1},
}


def _add_stacks(record):
    """The points of stacks, which BOOM keeps apart, join those of single images."""
    if not isinstance(record, dict):
        return record
    for key, stacked in (
        ("prv_candidates", "stack_candidates"),
        ("fp_hists", "stack_fp_hists"),
    ):
        points = record.pop(stacked, None)
        if points:
            record[key] = [*(record.get(key) or []), *points]
    for p in [
        record.get("candidate") or {},
        *(record.get("prv_candidates") or []),
        *(record.get("fp_hists") or []),
    ]:
        if p.get("cadence"):
            p.setdefault("lane", _lane(p["cadence"]))
    return record


def _to_standard(survey, record):
    record = _add_stacks(record)
    convert = _TO_STANDARD.get(survey)
    return convert(record) if convert else record


def _record_survey(record):
    """The survey of a BOOM Kafka record, uppercased: BOOM emits title-case names
    ("Ztf") but skyportal keys instruments/zeropoints/streams on the upper form,
    so a verbatim name drops every alert (`Instrument 'Ztf' not found`)."""
    return (record.get("survey") or DEFAULT_SURVEY).upper()


def _modules_db(broker):
    """The MongoDB database holding BOOM's user-created filter modules.

    Resolved from the broker's altdata, falling back to the global
    ``boom.filter_modules`` config. Returns ``None`` when unconfigured so reads
    degrade to empty lists rather than raising.
    """
    altdata = broker.altdata or {}
    conf = cfg.get("boom.filter_modules") or {}
    uri = altdata.get("filter_modules_mongodb_uri") or conf.get("mongodb_uri")
    database = altdata.get("filter_modules_database") or conf.get("database")
    if not uri or not database:
        log(
            f"BOOM broker {broker.id}: no filter-module store configured "
            "(boom.filter_modules.mongodb_uri/database)."
        )
        return None
    client = _MONGO_CLIENTS.get(uri)
    if client is None:
        client = _MONGO_CLIENTS[uri] = MongoClient(uri)
    return client[database]


# BOOM's Kafka alert sentinel for "no value" in flux fields.
_BOOM_SENTINEL = -99999.0


def _boom_photometry_to_prv(photometry, forced=False):
    """BOOM native ``photometry[]`` (flux in nJy) -> standard ``prv_candidates``
    (``psfFlux``/``psfFluxErr``) consumed by the shared save transform, or its
    ``fp_hists`` with ``forced``."""
    prv = []
    for p in photometry or []:
        if (p.get("origin") == "ForcedPhot") != forced:
            continue
        flux_err = p.get("flux_err")
        if (
            flux_err is None
            or flux_err == _BOOM_SENTINEL
            or not math.isfinite(flux_err)
        ):
            continue
        flux = p.get("flux")
        if flux == _BOOM_SENTINEL:
            flux = None
        prv.append(
            {
                "jd": p.get("jd"),
                "band": p.get("band"),
                "psfFlux": flux,  # nJy; the shared save scales by 1e-9 to Jy
                "psfFluxErr": flux_err,
                "ra": p.get("ra"),
                "dec": p.get("dec"),
                "programid": p.get("programid", 1),
                "candid": p.get("candid"),
                "lane": _lane(p.get("cadence")),
            }
        )
    return prv


# Asteroids stay well under this; the cap is only a runaway guard.
_SSO_HISTORY_LIMIT = 10000


def _fetch_sso_history(broker, survey, designation):
    """Every detection of one moving object, gathered from BOOM by MPC
    designation.

    A moving object's detections each land under a different position-keyed
    ``objectId``, so its light curve has to be gathered by the designation the
    survey stamps on the detection. Queries the indexed raw field
    (``candidate.ssnamenr``); the stored candidate already carries the same
    ``psfFlux`` the Kafka path does, so the points flow through the shared save
    transform unchanged. ZTF only: an LSST moving object keeps one objectId
    across visits, so its alerts already carry the whole light curve. Returns []
    on any failure so a backfill hiccup never drops the triggering alert.
    """
    if survey != "ZTF":
        return []
    try:
        docs = _request(
            broker,
            "POST",
            "queries/find",
            json={
                "catalog_name": "ZTF_alerts",
                "filter": {"candidate.ssnamenr": str(designation)},
                "projection": {
                    **{
                        f"candidate.{k}": 1
                        for k in (
                            "jd",
                            "band",
                            "psfFlux",
                            "psfFluxErr",
                            "ra",
                            "dec",
                            "programid",
                            "ssmagnr",  # MPC ephemeris mag, for SSO detrending
                            # Arcsec from the object's predicted position: how
                            # well this detection is associated with it.
                            "ssdistnr",
                        )
                    },
                    # Per-detection SSO geometry (rh/delta/phase) for the outburst
                    # statistic; present on enrichment-era docs, absent on older ones.
                    "properties.sso": 1,
                },
                "sort": {"candidate.jd": 1},
                "limit": _SSO_HISTORY_LIMIT,
            },
        )
    except Exception as e:
        log(f"SSO history fetch failed for {designation}: {e}")
        return []

    # Overlapping ZTF fields can report the same epoch twice; dedupe on
    # (jd, band, programid) so the photometry insert doesn't hit its own
    # uniqueness constraint mid-batch.
    prv, seen = [], set()
    for doc in docs or []:
        c = doc.get("candidate") or {}
        if c.get("jd") is None or c.get("band") is None or c.get("psfFluxErr") is None:
            continue
        key = (c.get("jd"), c.get("band"), c.get("programid", 1))
        if key in seen:
            continue
        seen.add(key)
        prv.append(
            {
                "jd": c.get("jd"),
                "band": c.get("band"),
                "psfFlux": c.get("psfFlux"),
                "psfFluxErr": c.get("psfFluxErr"),
                "ra": c.get("ra"),
                "dec": c.get("dec"),
                "programid": c.get("programid", 1),
                "ssmagnr": c.get("ssmagnr"),
                "ssdistnr": c.get("ssdistnr"),
                # The alert this detection came from, so the point can ask the
                # broker for its cutouts. A mover's objectId changes almost every
                # detection, so the candid is the only way back to the image.
                "candid": doc.get("_id"),
                # Per-detection geometry, carried onto the point's photometry altdata.
                "sso": (doc.get("properties") or {}).get("sso"),
            }
        )
    return prv


def _normalize_boom_alert(record):
    """Convert a BOOM Kafka Avro alert (native ``photometry[]`` with flux in nJy)
    into the standard alert shape (``candidate`` + ``prv_candidates`` with
    ``psfFlux``/``psfFluxErr``) consumed by the shared save transform."""
    return {
        "objectId": record.get("objectId"),
        "candid": record.get("candid"),
        "properties": record.get("properties"),
        "candidate": {
            "jd": record.get("jd"),
            "ra": record.get("ra"),
            "dec": record.get("dec"),
            "drb": record.get("drb"),
        },
        "prv_candidates": _boom_photometry_to_prv(record.get("photometry")),
        "fp_hists": _boom_photometry_to_prv(record.get("photometry"), forced=True),
    }


async def _ingest_survey_matches(
    broker, record, main_obj_id, main_survey, session, user
):
    """Ingest BOOM's cross-survey matches for a passing alert: create each
    counterpart Obj + its photometry (and, on first sight, its cutout thumbnails)
    and link them to the main obj via a SuperObj. BOOM emits ``survey_matches``
    (e.g. ``{"lsst": {objectId, ra, dec, photometry}}`` on a ZTF result) when the
    alert has a counterpart in another survey."""
    from ._save import associate_super_obj

    matches = record.get("survey_matches") or {}
    if not isinstance(matches, dict):
        return
    associated = set()
    for match_survey, match in matches.items():
        if not isinstance(match, dict):
            continue
        match_survey = str(match_survey).upper()
        match_obj_id = match.get("objectId")
        if match_survey == main_survey or not match_obj_id:
            continue
        match_obj_id = str(match_obj_id)
        match_data = {
            "objectId": match_obj_id,
            "candidate": {"ra": match.get("ra"), "dec": match.get("dec")},
            "prv_candidates": _boom_photometry_to_prv(match.get("photometry")),
            "fp_hists": _boom_photometry_to_prv(match.get("photometry"), forced=True),
        }
        if await _ingest_counterpart(broker, match_survey, match_data, session, user):
            associated.add(match_obj_id)
    if associated:
        await associate_super_obj(session, main_obj_id, associated)
        await session.commit()


async def _ingest_counterpart(broker, survey, data, session, user):
    """Create or refresh a counterpart Obj and its photometry, with its cutout
    thumbnails on first sight. Returns whether the Obj was ingested."""
    import sqlalchemy as sa

    from ..models import Obj
    from ._save import save_object_photometry
    from ._thumbnails import add_thumbnails

    obj_id = data["objectId"]
    is_new = (await session.scalar(sa.select(Obj.id).where(Obj.id == obj_id))) is None
    try:
        await save_object_photometry(data, survey, session, user)
    except Exception as e:
        log(f"survey match {survey}/{obj_id} ingest failed: {e}")
        return False
    if is_new and broker is not None:
        try:
            cutouts = _request(
                broker,
                "GET",
                f"surveys/{survey}/cutouts",
                params={"objectId": obj_id},
            )
            if isinstance(cutouts, dict):
                await add_thumbnails(
                    obj_id,
                    cutouts,
                    survey,
                    session,
                    user_id=user.id,
                    jd=cutouts.get("jd"),
                )
        except Exception as e:
            log(f"survey match {survey}/{obj_id} cutouts failed: {e}")
    return True


COUNTERPARTS_BATCH_SIZE = 1000


async def link_saved_counterparts(broker, session, user):
    """Link each saved source to the counterparts BOOM recorded for it in the
    other surveys: ingestion only links them for an alert that passes a filter.
    Returns the number of new links."""
    import asyncio

    import sqlalchemy as sa
    from sqlalchemy.orm import aliased

    from ..models import ObjToSuperObj, Source
    from ._save import associate_super_obj

    served = BOOMBROKER.configured_surveys(broker.altdata)
    by_survey = {}
    for obj_id in await session.scalars(
        sa.select(Source.obj_id).where(Source.active.is_(True)).distinct()
    ):
        survey = survey_from_object_id(obj_id, served)
        if survey is not None:
            by_survey.setdefault(survey, []).append(obj_id)

    member = aliased(ObjToSuperObj)
    n_linked = 0
    for survey, obj_ids in by_survey.items():
        for i in range(0, len(obj_ids), COUNTERPARTS_BATCH_SIZE):
            batch = obj_ids[i : i + COUNTERPARTS_BATCH_SIZE]
            try:
                docs = await asyncio.to_thread(
                    _request,
                    broker,
                    "POST",
                    "queries/find",
                    json={
                        "catalog_name": f"{survey}_alerts_aux",
                        "filter": {"_id": {"$in": batch}},
                        "projection": {"aliases": 1},
                    },
                )
            except Exception as e:
                log(f"{survey} aliases fetch failed: {e}")
                continue
            linked = set(
                (
                    await session.execute(
                        sa.select(ObjToSuperObj.obj_id, member.obj_id)
                        .join(member, member.super_obj_id == ObjToSuperObj.super_obj_id)
                        .where(ObjToSuperObj.obj_id.in_(batch))
                    )
                ).all()
            )
            for doc in docs or []:
                for match_survey, match_ids in (doc.get("aliases") or {}).items():
                    if match_survey == survey or match_survey not in served:
                        continue
                    if not match_ids or (doc["_id"], str(match_ids[0])) in linked:
                        continue
                    match_obj_id = str(match_ids[0])
                    try:
                        data = await asyncio.to_thread(
                            BOOMBROKER.get_alert,
                            broker,
                            match_obj_id,
                            None,
                            survey=match_survey,
                            permissions=None,
                        )
                    except Exception as e:
                        log(
                            f"survey match {match_survey}/{match_obj_id} fetch failed: {e}"
                        )
                        continue
                    if not data:
                        continue
                    if not await _ingest_counterpart(
                        broker, match_survey, data, session, user
                    ):
                        await session.rollback()
                        continue
                    await associate_super_obj(session, doc["_id"], {match_obj_id})
                    await session.commit()
                    n_linked += 1
    return n_linked


# Mirrors BOOM's xmatch_radius.
SURVEY_MATCH_SCALE_ARCSEC = {"ASKAP": 3.0, "DECAM": 2.0, "WINTER": 2.0}


def counterpart_radius_arcsec(survey, other):
    def scale(s):
        return SURVEY_MATCH_SCALE_ARCSEC.get(s, 1.0 if s else 2.0)

    return max(scale(survey), scale(other))


def _match_scale_survey(obj_id, survey):
    # Roman-J and JWST-J names have no survey of their own but match at Roman's scale.
    if survey is None and any(re.match(p, obj_id) for p in SPACE_BASED_ID_PATTERNS):
        return "ROMAN"
    return survey


async def link_position_counterparts(obj_id, brokers, session, user):
    """Link ``obj_id`` to the nearest obj of each other survey that BOOM would
    match it to: one already in the database, or one ``brokers`` detected, which
    is ingested."""
    import asyncio

    import conesearch_alchemy as ca
    import sqlalchemy as sa

    from ..models import Obj
    from ..utils.calculations import great_circle_distance
    from ._save import associate_super_obj

    obj = await session.scalar(sa.select(Obj).where(Obj.id == obj_id))
    if obj is None or obj.is_roid:
        return set()
    ra, dec = obj.ra, obj.dec
    obj_survey = survey_from_object_id(obj_id)
    nearest = {}

    def consider(survey, other_id, other_ra, other_dec, broker=None):
        if survey == obj_survey or other_ra is None or other_dec is None:
            return
        separation = great_circle_distance(ra, dec, other_ra, other_dec) * 3600
        radius = counterpart_radius_arcsec(
            _match_scale_survey(obj_id, obj_survey),
            _match_scale_survey(other_id, survey),
        )
        if separation > match_radius_arcsec(obj_id, other_id, radius):
            return
        if survey not in nearest or separation < nearest[survey][0]:
            nearest[survey] = (separation, other_id, broker)

    nearby = await session.execute(
        sa.select(Obj.id, Obj.ra, Obj.dec).where(
            Obj.within(
                ca.Point(ra=ra, dec=dec), max(SURVEY_MATCH_SCALE_ARCSEC.values()) / 3600
            ),
            Obj.id != obj_id,
            Obj.is_roid.isnot(True),
        )
    )
    for other_id, other_ra, other_dec in nearby:
        consider(survey_from_object_id(other_id), other_id, other_ra, other_dec)
    for broker in brokers:
        for survey in BOOMBROKER.configured_surveys(broker.altdata):
            if survey == obj_survey:
                continue
            try:
                alerts = await asyncio.to_thread(
                    BOOMBROKER.query_alerts,
                    broker,
                    None,
                    survey=survey,
                    ra=ra,
                    dec=dec,
                    radius=counterpart_radius_arcsec(
                        _match_scale_survey(obj_id, obj_survey), survey
                    ),
                    permissions=None,
                )
            except Exception as e:
                log(f"{survey} cone search around {obj_id} failed: {e}")
                continue
            for alert in alerts or []:
                candidate = alert.get("candidate") or {}
                if alert.get("objectId"):
                    consider(
                        survey,
                        str(alert["objectId"]),
                        candidate.get("ra"),
                        candidate.get("dec"),
                        broker,
                    )
    counterparts = set()
    for survey, (_, match_id, broker) in nearest.items():
        if broker is None:
            counterparts.add(match_id)
            continue
        try:
            data = await asyncio.to_thread(
                BOOMBROKER.get_alert,
                broker,
                match_id,
                None,
                survey=survey,
                permissions=None,
            )
        except Exception as e:
            log(f"{survey}/{match_id} fetch failed: {e}")
            continue
        if not data:
            continue
        if await _ingest_counterpart(broker, survey, data, session, user):
            await session.commit()
            counterparts.add(match_id)
        else:
            await session.rollback()
            await session.refresh(user)
    await associate_super_obj(session, obj_id, counterparts)
    await session.commit()
    return counterparts


_CATALOGS_TTL = timedelta(hours=1)
# base_url -> (catalog_names, expiry); the reference-catalog list is stable, so
# cache it to avoid hitting /catalogs on every cross-match.
_CATALOGS_CACHE: dict = {}


def _reference_catalogs(broker):
    """BOOM's reference catalogs (its crossmatch config), cached per host with a TTL."""
    base_url = _base_url(broker.altdata or {})
    cached = _CATALOGS_CACHE.get(base_url)
    if cached and datetime.now(UTC) < cached[1]:
        return cached[0]
    catalogs = _request(broker, "GET", "catalogs") or []
    names = [
        str(c["name"])
        for c in catalogs
        # An older BOOM sends no flag: search nothing rather than every collection.
        if isinstance(c, dict) and c.get("name") and c.get("crossmatch") is True
    ]
    _CATALOGS_CACHE[base_url] = (names, datetime.now(UTC) + _CATALOGS_TTL)
    return names


def _cone_search_alerts(
    broker, survey, positions, radius, kwargs, timeout=DEFAULT_TIMEOUT
):
    """``{name: [alert, ...]}`` within ``radius`` of each ``{name: (ra, dec)}``,
    scoped to the requester's programids and JD window, in one BOOM request."""
    unit = RADIUS_UNIT_MAP.get(
        str(kwargs.get("radius_units") or "arcsec"), "Arcseconds"
    )
    result = _request(
        broker,
        "POST",
        "queries/cone_search",
        json={
            "catalog_name": f"{survey}_alerts",
            "filter": {**_scope_filter(kwargs, survey), **_epoch_filter(kwargs)},
            "object_coordinates": {
                name: [float(ra), float(dec)] for name, (ra, dec) in positions.items()
            },
            "radius": float(radius),
            "unit": unit,
            "max_time_ms": 10000,
        },
        timeout=timeout,
    )
    result = result if isinstance(result, dict) else {}
    return {
        name: [_to_standard(survey, r) for r in result.get(name) or []]
        for name in positions
    }


def _cone_search_catalog(broker, catalog, ra, dec, radius, unit):
    """Cone-search one BOOM catalog; returns ``(catalog, [normalized sources])``."""
    try:
        data = _request(
            broker,
            "POST",
            "queries/cone_search",
            json={
                "catalog_name": catalog,
                "object_coordinates": {"query": [ra, dec]},
                "radius": radius,
                "unit": unit,
                "max_time_ms": 5000,
            },
        )
    except Exception as e:
        log(f"cone_search against {catalog} failed: {e}")
        return catalog, None
    results = (data or {}).get("query", []) if isinstance(data, dict) else []
    for source in results:
        source["_id"] = str(source.get("_id", ""))
        coords = (
            source.get("coordinates", {})
            .get("radec_geojson", {})
            .get("coordinates", [])
        )
        if len(coords) == 2:
            # BOOM stores GeoJSON longitude in [-180, 180]; shift back to RA.
            source["ra"] = coords[0] + 180
            source["dec"] = coords[1]
    return catalog, results


class BOOMBROKER(BrokerAPI):
    """The BOOM broker (kaboom.caltech.edu, ZTF/LSST alerts).

    Talks to BOOM's REST API: username/password -> bearer token (``/auth``),
    Mongo-style ``/queries/find`` and ``/queries/cone_search``,
    ``/queries/pipeline`` for the full object, and ``/surveys/{survey}/cutouts``.
    Configure a ``Broker`` with ``altdata = {"protocol", "host", "port",
    "username", "password", "kafka"}``.
    """

    parallel_ingestion = True  # shared Kafka consumer group

    surveys = ["ZTF", "LSST", "DECAM", "ARGUS", "ASKAP", "ROMAN", "JWST"]
    filter_kind = "pipeline"
    # cone_search returns BOOM's reference catalogs (Gaia/PS1/AllWISE, ...).
    cross_match_catalogs = True
    filter_pipeline = "mongo"

    form_json_schema_config = {
        "type": "object",
        "description": (
            "BOOM is reached two ways: its REST API serves alert search, "
            "cutouts and filters, and its Kafka stream feeds ingestion. Each "
            "has its own host and credentials."
        ),
        "required": ["host"],
        "properties": {
            "protocol": {
                "type": "string",
                "title": "API protocol",
                "default": "https",
                "description": "http or https.",
            },
            "host": {
                "type": "string",
                "title": "API host (e.g. api.kaboom.caltech.edu)",
                "description": "Hostname of the BOOM API.",
            },
            "port": {
                "type": "integer",
                "title": "API port",
                "default": 443,
                "description": "BOOM API port.",
            },
            "username": {
                "type": "string",
                "title": "API username",
                "description": "BOOM account used to log in to the API.",
            },
            "password": {"type": "string", "title": "API password"},
            "surveys": {
                "type": "array",
                "items": {"type": "string", "enum": surveys},
                "uniqueItems": True,
                "title": "Surveys",
                "description": "Empty serves ZTF, LSST and DECam.",
            },
            "filter_modules_mongodb_uri": {
                "type": "string",
                "title": "Filter modules MongoDB URI",
                "description": (
                    "MongoDB holding the filter builder's saved blocks and "
                    "variables. Empty uses the boom.filter_modules config."
                ),
            },
            "filter_modules_database": {
                "type": "string",
                "title": "Filter modules database",
            },
            # Declared so the SASL password is rendered as one and, more to the
            # point, stripped from the broker a reader is served: what is not in
            # this schema is not in secret_config_fields either.
            "kafka": {
                "type": "object",
                "title": "Kafka stream (ingestion only)",
                "description": (
                    "BOOM's filter results stream, consumed when Ingest is on. "
                    "It uses Kafka's own SCRAM credentials, separate from the "
                    "API login."
                ),
                "properties": {
                    "host": {"type": "string", "title": "Kafka host"},
                    "port": {"type": "integer", "title": "Kafka port"},
                    "username": {"type": "string", "title": "Kafka username"},
                    "password": {"type": "string", "title": "Kafka password"},
                    "sasl_mechanism": {
                        "type": "string",
                        "title": "SASL mechanism",
                    },
                    "group_id": {"type": "string", "title": "Consumer group id"},
                    "topics": {
                        "type": "array",
                        "items": {"type": "string"},
                        "title": "Topics",
                        "description": (
                            "BOOM results topics to consume, e.g. "
                            "ZTF_alerts_results. Empty reads those of the "
                            "broker's surveys."
                        ),
                    },
                    "auto_offset_reset": {
                        "type": "string",
                        "title": "Auto offset reset",
                    },
                    "num_consumers": {
                        "type": "integer",
                        "title": "Number of consumers",
                    },
                },
            },
        },
    }

    ui_json_schema = {
        "password": {"ui:widget": "password"},
        "filter_modules_mongodb_uri": {"ui:widget": "password"},
        "kafka": {"password": {"ui:widget": "password"}},
    }

    @classmethod
    def configured_surveys(cls, altdata):
        return list((altdata or {}).get("surveys") or DEFAULT_SURVEYS)

    @staticmethod
    def validate_config(altdata):
        if not (altdata or {}).get("host"):
            raise ValueError("Broker altdata must include 'host'.")

    @staticmethod
    def test_connection(broker):
        _get_token(broker.altdata or {}, force=True)

    @staticmethod
    def query_alerts(broker, session, **kwargs):
        object_id = kwargs.get("objectId")
        survey = _survey(kwargs, object_id)
        catalog = f"{survey}_alerts"
        ra, dec, radius = kwargs.get("ra"), kwargs.get("dec"), kwargs.get("radius")
        scope = {**_scope_filter(kwargs, survey), **_epoch_filter(kwargs)}
        candid = kwargs.get("candid")
        designation = str(kwargs.get("designation") or "").strip()

        if object_id or candid or designation:
            if object_id:
                match = {"objectId": _object_id_clause(object_id)}
            elif candid:
                match = {"_id": int(candid) if str(candid).isdigit() else candid}
            elif survey == "ZTF":
                match = {"candidate.ssnamenr": designation}
            elif survey == "LSST":
                objects = _request(
                    broker,
                    "POST",
                    "queries/find",
                    json={
                        "catalog_name": "LSST_alerts_aux",
                        "filter": {"designation": designation},
                        "projection": {"_id": 1},
                    },
                )
                match = {"objectId": {"$in": [o["_id"] for o in objects or []]}}
            else:
                raise ValueError(
                    "Search by designation is only available for ZTF and LSST."
                )
            result = _request(
                broker,
                "POST",
                "queries/find",
                json={
                    "catalog_name": catalog,
                    "filter": {**match, **scope},
                    "projection": NO_CUTOUT_PROJECTION,
                    "max_time_ms": 10000,
                },
            )
            if isinstance(result, list):
                result = [_to_standard(survey, r) for r in result]
            return result
        if ra is not None and dec is not None and radius is not None:
            return _cone_search_alerts(
                broker, survey, {"query": (ra, dec)}, radius, kwargs
            )["query"]
        raise ValueError("Provide objectId, candid, designation, or ra+dec+radius.")

    @staticmethod
    def query_alerts_batch(broker, session, positions, radius, **kwargs):
        return _cone_search_alerts(
            broker, _survey(kwargs), positions, radius, kwargs, timeout=BATCH_TIMEOUT
        )

    @staticmethod
    def query_skymap(broker, session, localization, **kwargs):
        """Search BOOM alerts inside a localization's credible-region MOC."""
        from astropy.time import Time

        from ..utils.crossmatch import localization_moc, moc_ascii

        credible_level = float(kwargs.get("credible_level", 0.9))
        if not (0.0 < credible_level <= 1.0):
            raise ValueError("credible_level must be in (0, 1].")

        survey = _survey(kwargs)
        # BOOM checks the permissions of a filter test on ZTF alone.
        if _programids(kwargs, survey) == []:
            return []

        moc = localization_moc(localization, credible_level=credible_level * 100.0)
        if moc is None:
            return []

        jd_start = kwargs.get("jd_start")
        jd_end = kwargs.get("jd_end")
        if jd_start is None or jd_end is None:
            event_jd = kwargs.get("event_jd")
            if event_jd is None:
                dateobs = getattr(localization, "dateobs", None)
                if dateobs is None:
                    raise ValueError(
                        "Provide jd_start and jd_end, or a localization with dateobs."
                    )
                event_jd = float(Time(dateobs).jd)
            jd_start = (
                float(jd_start)
                if jd_start is not None
                else float(event_jd) - float(kwargs.get("n_day_before", 1.0))
            )
            jd_end = (
                float(jd_end)
                if jd_end is not None
                else float(event_jd) + float(kwargs.get("n_day_after", 6.0))
            )
        if float(jd_end) <= float(jd_start):
            return []

        result = BOOMBROKER.test_filter(
            broker,
            session,
            pipeline=[],
            moc_ascii=moc_ascii(moc),
            survey=survey,
            permissions=kwargs.get("permissions"),
            start_jd=float(jd_start),
            end_jd=float(jd_end),
            sort_by="candidate.jd",
            sort_order="Descending",
            limit=int(kwargs.get("limit") or 100),
        )
        results = result.get("results", []) if isinstance(result, dict) else result
        return [_to_standard(survey, record) for record in results or []]

    @staticmethod
    def get_alert(broker, alert_id, session, **kwargs):
        # Full object: brightest alert joined with its aux history.
        survey = _survey(kwargs, alert_id)
        catalog = f"{survey}_alerts"
        programids = _programids(kwargs, survey)
        pipeline = [
            {
                "$match": {
                    "objectId": _object_id_clause(alert_id),
                    **_scope_filter(kwargs, survey),
                }
            },
            {"$sort": _BRIGHTEST_FIRST.get(survey, {"candidate.magpsf": 1})},
            {"$group": {"_id": "$objectId", "data": {"$first": "$$ROOT"}}},
            {"$replaceRoot": {"newRoot": "$data"}},
            {
                "$lookup": {
                    "from": f"{catalog}_aux",
                    "localField": "objectId",
                    "foreignField": "_id",
                    "as": "aux",
                }
            },
            {"$unwind": {"path": "$aux", "preserveNullAndEmptyArrays": True}},
            {
                "$project": {
                    "_id": 1,
                    "objectId": 1,
                    "candid": "$_id",
                    "candidate": 1,
                    "prv_candidates": "$aux.prv_candidates",
                    "prv_nondetections": "$aux.prv_nondetections",
                    "fp_hists": "$aux.fp_hists",
                    "stack_candidates": "$aux.stack_candidates",
                    "stack_fp_hists": "$aux.stack_fp_hists",
                }
            },
        ]
        data = _request(
            broker,
            "POST",
            "queries/pipeline",
            json={"catalog_name": catalog, "pipeline": pipeline, "max_time_ms": 30000},
        )
        record = data[0] if isinstance(data, list) and data else data
        return _scope_history(_to_standard(survey, record), programids)

    @staticmethod
    def get_hosts(broker, object_ids, session, **kwargs):
        served = BOOMBROKER.configured_surveys(broker.altdata)
        ids_by_survey = {}
        for object_id in object_ids:
            survey = survey_from_object_id(object_id, served)
            if survey:
                ids_by_survey.setdefault(survey, []).append(str(object_id))

        hosts = {}
        for survey, ids in ids_by_survey.items():
            values = [v for i in ids for v in ([i, int(i)] if i.isdigit() else [i])]
            docs = _request(
                broker,
                "POST",
                "queries/find",
                json={
                    "catalog_name": f"{survey}_alerts_aux",
                    "filter": {"_id": {"$in": values}},
                    "projection": {
                        f"host_galaxy.best_host.{field}": 1 for field in HOST_FIELDS
                    },
                    "max_time_ms": 10000,
                },
                timeout=15,
            )
            for doc in docs or []:
                best = (doc.get("host_galaxy") or {}).get("best_host")
                if best:
                    hosts[str(doc["_id"])] = {
                        field: best.get(field) for field in HOST_FIELDS
                    }
        return hosts

    @staticmethod
    def get_cutouts(broker, alert_id, session, **kwargs):
        survey = _survey(kwargs)
        scope = _scope_filter(kwargs, survey)
        if scope:
            try:
                candid = int(alert_id)
            except (TypeError, ValueError):
                candid = alert_id
            visible = _request(
                broker,
                "POST",
                "queries/find",
                json={
                    "catalog_name": f"{survey}_alerts",
                    "filter": {"_id": candid, **scope},
                    "projection": {"_id": 1},
                    "limit": 1,
                },
            )
            if not visible:
                raise PermissionError("Your streams do not include this alert.")

        # Reached only once the scope check above has passed, so the cache
        # serves nobody the images they were just denied.
        key = f"{broker.id}_{survey}_{alert_id}"
        cached = cutouts_cache[key]
        if cached is not None:
            try:
                return np.load(cached, allow_pickle=True).item()["cutouts"]
            except Exception:
                log(f"unreadable cutout cache entry for {key}, refetching")

        try:
            cutouts = _request(
                broker,
                "GET",
                f"surveys/{survey}/cutouts",
                params={"candid": alert_id},
            )
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                return None
            raise
        if cutouts:
            cutouts_cache[key] = dict_to_bytes({"cutouts": cutouts})
        return cutouts

    @staticmethod
    def get_track(broker, track_id, session, **kwargs):
        """A linked track and the detections that make it up.

        Two queries: the track for its members, then those alerts for their
        positions. The track carries candids only, and a vetting view needs
        jd/ra/dec/mag/band, so fetching them here keeps that one round trip.
        """
        survey = _survey(kwargs)
        try:
            # This route follows the alias of a track merged into another.
            track = _request(broker, "GET", f"surveys/{survey}/tracks/{track_id}")
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                raise ValueError(f"No track {track_id} in {survey}_tracks") from e
            raise

        members = track.get("members") or []
        member_surveys = track.get("member_surveys") or [survey] * len(members)
        other_surveys = Counter(s for s in member_surveys if s != survey)
        other_surveys.update(
            MPC_STATION_SURVEYS.get(o["stn"], f"MPC {o['stn']}")
            for o in track.get("itf") or []
        )
        scope = _scope_filter(kwargs, survey)
        alerts = (
            _request(
                broker,
                "POST",
                "queries/find",
                json={
                    "catalog_name": f"{survey}_alerts",
                    "filter": {"_id": {"$in": list(members)}, **scope},
                    "projection": {
                        "candidate.jd": 1,
                        "candidate.exptime": 1,
                        "candidate.ra": 1,
                        "candidate.dec": 1,
                        "candidate.magpsf": 1,
                        "candidate.magap": 1,
                        "candidate.band": 1,
                        "candidate.ssnamenr": 1,
                        "candidate.fwhm": 1,
                        "candidate.seeratio": 1,
                        "candidate.classtar": 1,
                        "objectId": 1,
                    },
                    "limit": len(members),
                },
            )
            if members
            else []
        )

        residuals = {
            member: residual
            for member, member_survey, residual in zip(
                members, member_surveys, track.get("residuals") or []
            )
            if member_survey == survey and residual
        }
        # ZTF's jd is the start of the exposure; the MPC wants its middle.
        default_exptime = 30.0 if survey == "ZTF" else 0.0
        detections, candidates = [], {}
        for alert in alerts or []:
            candidate = alert.get("candidate") or {}
            jd = candidate.get("jd")
            residual = residuals.get(alert.get("_id")) or [None, None]
            candidates[str(alert.get("_id"))] = candidate
            detections.append(
                {
                    # A candid is a 19-digit integer, which JSON hands the
                    # browser as a float and rounds; keep it a string.
                    "candid": str(alert.get("_id")),
                    "jd": jd,
                    "obs_jd": None
                    if jd is None
                    else jd + (candidate.get("exptime") or default_exptime) / 2 / 86400,
                    "ra": candidate.get("ra"),
                    "dec": candidate.get("dec"),
                    "mag": candidate.get("magpsf", candidate.get("magap")),
                    "band": candidate.get("band"),
                    "ssnamenr": candidate.get("ssnamenr"),
                    "objectId": alert.get("objectId"),
                    "residual_ra": residual[0],
                    "residual_dec": residual[1],
                    "classtar": candidate.get("classtar"),
                }
            )
        detections.sort(key=lambda d: d["jd"] if d["jd"] is not None else 0)
        rate = sky_rate_arcsec_per_hour([d for d in detections if d["jd"] is not None])
        for detection in detections:
            detection["fwhm_ratio"] = fwhm_ratio(candidates[detection["candid"]], rate)

        return {
            "id": str(track.get("_id", track_id)),
            "n_detections": track.get("n_detections"),
            "n_nights": track.get("n_nights"),
            "arc_days": track.get("arc_days"),
            "first_jd": track.get("first_jd"),
            "last_jd": track.get("last_jd"),
            "designation": track.get("designation"),
            "kind": track.get("kind"),
            "flags": track.get("flags") or [],
            "rms_ratio": track.get("rms_ratio"),
            "near_planet": track.get("near_planet"),
            "neo_score": track.get("neo_score"),
            "orbit": _track_orbit(track),
            "activity": activity(detections),
            "detections": detections,
            # Members the requester's streams do not cover are simply absent,
            # so say so rather than let a short arc look like the whole track.
            "members_withheld": member_surveys.count(survey) - len(detections),
            "other_surveys": dict(other_surveys),
        }

    @staticmethod
    def find_control_detection(broker, near_jd, session, window_days=0.5, **kwargs):
        """A detection near ``near_jd`` whose solar-system object is already known.

        The control for a known-object check: a query that comes back empty
        proves nothing unless the same query finds an object that is definitely
        there. Taken from the same night so it exercises the epoch and observing
        code the real query uses, not just the network path.
        """
        survey = _survey(kwargs)
        scope = _scope_filter(kwargs, survey)
        found = _request(
            broker,
            "POST",
            "queries/find",
            json={
                "catalog_name": f"{survey}_alerts",
                "filter": {
                    "candidate.jd": {
                        "$gte": float(near_jd) - window_days,
                        "$lte": float(near_jd) + window_days,
                    },
                    "candidate.ssnamenr": {"$nin": [None, "null", ""]},
                    **scope,
                },
                "projection": {
                    "candidate.jd": 1,
                    "candidate.ra": 1,
                    "candidate.dec": 1,
                    "candidate.ssnamenr": 1,
                },
                "limit": 1,
            },
        )
        row = (found or [None])[0]
        if not row:
            return None
        candidate = row.get("candidate") or {}
        if candidate.get("ra") is None or candidate.get("jd") is None:
            return None
        return {
            "ra": candidate["ra"],
            "dec": candidate["dec"],
            "jd": candidate["jd"],
            "expect": str(candidate.get("ssnamenr") or "").strip(),
        }

    @staticmethod
    def cone_search(broker, ra, dec, radius, session, **kwargs):
        """Cross-match a position against BOOM's reference catalogs (Gaia, PS1,
        AllWISE, ...). Returns ``{catalog_name: [sources]}`` for catalogs with a
        hit; each catalog is searched concurrently."""
        unit = RADIUS_UNIT_MAP.get(str(kwargs.get("radius_units") or "arcsec"))
        if unit is None:
            raise ValueError("radius_units must be one of 'deg', 'arcmin', 'arcsec'.")
        catalogs = _reference_catalogs(broker)
        results = {}
        failed = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            for catalog, sources in pool.map(
                lambda c: _cone_search_catalog(broker, c, ra, dec, radius, unit),
                catalogs,
            ):
                if sources is None:
                    failed.append(catalog)
                elif sources:
                    results[catalog] = sources
        if kwargs.get("include_catalog_status"):
            return {
                "catalogs_searched": [
                    catalog for catalog in catalogs if catalog not in failed
                ],
                "catalogs_failed": failed,
                "matches": results,
            }
        return results

    similarity_surveys = ("ZTF",)

    @staticmethod
    def similar_objects(broker, object_id, session, top_k=10, **kwargs):
        if survey_from_object_id(object_id, BOOMBROKER.similarity_surveys) != "ZTF":
            return []
        programids = _programids(kwargs, "ZTF")
        if programids is None:
            programids = ALL_ZTF_PROGRAMIDS
        programids = [p for p in programids if p in ALL_ZTF_PROGRAMIDS]
        if not programids:
            return []
        try:
            neighbors = _request(
                broker,
                "POST",
                "similarity/objects",
                json={
                    "object_id": object_id,
                    "top_k": int(top_k),
                    "programids": programids,
                },
            )
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                return None
            raise
        if isinstance(neighbors, dict):
            neighbors = neighbors.get("neighbors")
        return [
            {
                "object_id": n["object_id"],
                "score": n["score"],
                "jd": n.get("jd"),
                "model_label": (n.get("applecider_fusion") or {}).get("decision_label"),
                "model_probability": (n.get("applecider_fusion") or {}).get(
                    "decision_probability"
                ),
            }
            for n in neighbors or []
        ]

    @staticmethod
    def gaia_cone_search(broker, ra, dec, radius_degrees, columns):
        data = _request(
            broker,
            "POST",
            "queries/cone_search",
            json={
                "catalog_name": "Gaia_DR4",
                "object_coordinates": {"query": [ra, dec]},
                "radius": radius_degrees,
                "unit": "Degrees",
                "projection": dict.fromkeys(columns, 1),
                "max_time_ms": 5000,
            },
        )
        return data["query"]

    @staticmethod
    async def run_ingestion(broker, stop=None, max_messages=None, **kwargs):
        """Consume BOOM's Kafka filter-result streams (Avro) and register each
        alert as a Candidate under the skyportal Filters mapped to the BOOM filter
        ids it passed (``Filter.altdata['boom']['filter_id']``), falling back to
        ``broker.altdata['filter_ids']``. Kafka config in ``broker.altdata['kafka']``.
        """
        import asyncio

        import sqlalchemy as sa

        from baselayer.app.models import async_plain_session_factory

        from ..models import Filter
        from ..utils.gcn_crossmatch import association_detection
        from ..utils.sso_ingest import sso_filter_targets

        altdata = broker.altdata or {}
        kafka = altdata.get("kafka") or {}
        default_filter_ids = altdata.get("filter_ids") or []
        topics = kafka.get("topics") or [
            f"{survey}_alerts_results"
            for survey in BOOMBROKER.configured_surveys(altdata)
        ]
        # kafka_consumer_config prefers altdata's group_id; match it so the log
        # and the actual Kafka group agree.
        group_id = kafka.get("group_id") or f"skyportal-broker-{broker.id}"

        lock = asyncio.Lock()
        cache = {}

        async def filter_links():
            async with lock:
                if cache and datetime.now(UTC) < cache["expiry"]:
                    return cache["links"]
                try:
                    async with async_plain_session_factory() as session:
                        boom_map = {}
                        filters = (await session.scalars(sa.select(Filter))).all()
                        for f in filters:
                            boom = (f.altdata or {}).get("boom")
                            if boom and boom.get("filter_id") is not None:
                                boom_map[boom["filter_id"]] = f.id
                        association_filter_ids = {
                            f.id
                            for f in filters
                            if association_detection(f) is not None
                        }
                        cache["links"] = (
                            boom_map,
                            sso_filter_targets(filters),
                            {f.id for f in filters if (f.altdata or {}).get("sso")},
                            association_filter_ids,
                        )
                except Exception as e:
                    if not cache:
                        raise
                    log(f"BOOM filter links reload failed, keeping the last ones: {e}")
                cache["expiry"] = datetime.now(UTC) + FILTER_LINKS_TTL
                return cache["links"]

        # N consumers sharing one group id; Kafka rebalances partitions across
        # them. Defaults to 1.
        num_consumers = max(1, int(kafka.get("num_consumers", 1)))
        log(
            f"BOOM ingestion (broker {broker.id}): {num_consumers} consumer(s) "
            f"in group {group_id}, topics {topics}"
        )
        # TaskGroup so one consumer crashing cancels its siblings, not orphans them.
        async with asyncio.TaskGroup() as tg:
            tasks = [
                tg.create_task(
                    BOOMBROKER._consume_stream(
                        broker,
                        kafka,
                        topics,
                        group_id,
                        filter_links,
                        default_filter_ids,
                        stop,
                        max_messages,
                    )
                )
                for _ in range(num_consumers)
            ]
        total = sum(t.result() for t in tasks)
        log(f"BOOM ingestion (broker {broker.id}): consumed {total} alerts")
        return total

    @staticmethod
    async def _consume_stream(
        broker,
        kafka,
        topics,
        group_id,
        filter_links,
        default_filter_ids,
        stop,
        max_messages,
    ):
        """One Kafka consumer's poll/ingest loop. Consumers sharing ``group_id``
        have Kafka rebalance the topic partitions across them."""
        import asyncio

        import sqlalchemy as sa
        from confluent_kafka import Consumer, KafkaError

        from baselayer.app.models import async_plain_session_factory

        from ..models import User
        from ..utils.sso_ingest import (
            extract_designation,
            ingest_sso_alert,
            sidereal_filter_ids,
            sso_routing_for,
        )
        from ._kafka import kafka_consumer_config, read_avro
        from ._save import save_object_as_candidate

        consumer = Consumer(kafka_consumer_config(kafka, group_id))
        consumer.subscribe(topics)
        count = 0
        try:
            while not (stop is not None and stop.is_set()):
                # poll is blocking; offload so one loop can host several consumers.
                msg = await asyncio.to_thread(consumer.poll, 2.0)
                if msg is None:
                    continue
                if msg.error():
                    if msg.error().code() != KafkaError._PARTITION_EOF:
                        log(f"Kafka error: {msg.error()}")
                    continue
                record = read_avro(msg.value())
                if record is None:
                    continue

                survey = _record_survey(record)
                data = _normalize_boom_alert(record)
                (
                    boom_map,
                    sso_targets,
                    strict_sso_ids,
                    association_filter_ids,
                ) = await filter_links()
                # Route to the skyportal Filters mapped to the passing BOOM filters.
                passed = [
                    boom_map[f["filter_id"]]
                    for f in (record.get("filters") or [])
                    if f.get("filter_id") in boom_map
                ]
                # These filters need the event-specific association before scanning.
                filter_ids = [
                    fid
                    for fid in (passed or default_filter_ids)
                    if fid not in association_filter_ids
                ]

                # Carry each passing filter's annotations (a JSON string from BOOM)
                # through to the ingest so it becomes a filter annotation on the obj.
                annotations_by_filter_id = {}
                for f in record.get("filters") or []:
                    fid = boom_map.get(f.get("filter_id"))
                    if fid is None:
                        continue
                    ann = f.get("annotations")
                    if isinstance(ann, str):
                        try:
                            ann = json.loads(ann)
                        except (json.JSONDecodeError, TypeError):
                            ann = None
                    if isinstance(ann, dict) and ann:
                        annotations_by_filter_id[fid] = ann
                cutouts = {
                    k: record[k]
                    for k in ("cutoutScience", "cutoutTemplate", "cutoutDifference")
                    if record.get(k) is not None
                } or None
                sso_filter_ids, sso_group_ids = sso_routing_for(filter_ids, sso_targets)
                designation = (
                    extract_designation(data, annotations_by_filter_id)
                    if sso_filter_ids
                    else None
                )
                sidereal_ids = sidereal_filter_ids(
                    filter_ids,
                    sso_filter_ids
                    if designation
                    else [fid for fid in sso_filter_ids if fid in strict_sso_ids],
                )
                try:
                    async with async_plain_session_factory() as session:
                        user = await session.scalar(sa.select(User).where(User.id == 1))
                        if designation:
                            await ingest_sso_alert(
                                data,
                                survey,
                                session,
                                user,
                                designation,
                                sso_group_ids,
                                filter_ids=sso_filter_ids,
                                passing_alert_id=record.get("candid"),
                                annotations_by_filter_id=annotations_by_filter_id,
                                # sync _request offloaded so it can't block the loop.
                                fetch_history=lambda s, d: asyncio.to_thread(
                                    _fetch_sso_history, broker, s, d
                                ),
                                cutouts=cutouts,
                            )
                        if sidereal_ids:
                            await save_object_as_candidate(
                                data,
                                survey,
                                session,
                                user,
                                sidereal_ids,
                                passing_alert_id=record.get("candid"),
                                cutouts=cutouts,
                                annotations_by_filter_id=annotations_by_filter_id,
                            )
                            # Only associate cross-survey matches when the primary was
                            # ingested as a candidate, so we don't create orphan
                            # counterpart objs for alerts nobody is scanning. Moving
                            # objects are matched by designation, not position.
                            if record.get("survey_matches"):
                                await _ingest_survey_matches(
                                    broker,
                                    record,
                                    data["objectId"],
                                    survey,
                                    session,
                                    user,
                                )
                except Exception as e:
                    log(f"Error ingesting alert {record.get('objectId')}: {e}")
                count += 1
                if max_messages is not None and count >= max_messages:
                    break
        finally:
            consumer.close()
        log(f"BOOM ingestion (broker {broker.id}): consumed {count} alerts")
        return count

    # ------------------------------------------------------------------ #
    # Filters (BOOM aggregation-pipeline "filters", versioned server-side).
    # These forward to BOOM's REST API via broker.altdata; the generic
    # /api/brokers/{id}/filters handler owns the skyportal Filter row.
    # ------------------------------------------------------------------ #

    @staticmethod
    def filter_modules(broker, session, **kwargs):
        """Filter-building vocabulary for a survey. ``elements`` selects what to
        fetch: "schema" (default) returns BOOM's alert schema (fields/types) over
        REST; the user-created modules (variables/listVariables/switchCases/
        blocks) come from BOOM's own MongoDB store. With ``name``, returns the
        single matching module (or ``None``) instead of the list."""
        elements = kwargs.get("elements", "schema")
        if elements == "schema":
            survey = _survey(kwargs)
            return {"schema": _request(broker, "GET", f"filters/schemas/{survey}")}
        name = kwargs.get("name")
        db = _modules_db(broker)
        if db is None:
            return {elements: None if name else []}
        # Strip the raw ObjectId: it is not JSON-serializable.
        if name:
            return {elements: db[elements].find_one({"name": name}, {"_id": 0})}
        return {elements: list(db[elements].find({}, {"_id": 0}))}

    @staticmethod
    def write_filter_module(broker, session, name, elements, payload, insert):
        """Upsert a custom filter module into BOOM's MongoDB store."""
        db = _modules_db(broker)
        if db is None:
            raise ValueError("No filter-module store is configured for this broker.")
        payload = normalize_module_streams(payload)
        now = datetime.now(UTC)
        if insert:
            db[elements].update_one(
                {"name": name},
                {
                    "$set": {"name": name, **payload, "updated_at": now},
                    "$setOnInsert": {"created_at": now},
                },
                upsert=True,
            )
        elif db[elements].find_one({"name": name}, {"_id": 0}) is None:
            raise ValueError(f"No {elements} named '{name}'.")
        else:
            db[elements].update_one(
                {"name": name}, {"$set": {**payload, "updated_at": now}}
            )

    @staticmethod
    def get_filters(broker, session, **kwargs):
        """Fetch a BOOM filter's versions/active state by BOOM filter id, or every
        filter the account can see when no id is given."""
        if kwargs.get("boom_filter_id") is None:
            return _request(broker, "GET", "filters")
        return _request(broker, "GET", f"filters/{kwargs['boom_filter_id']}")

    @staticmethod
    def create_filter(broker, session, **kwargs):
        """Create a filter on BOOM, or add a version to an existing one (when
        ``boom_filter_id`` is given, without making it the active version).
        Returns BOOM's response data (``id`` + ``active_fid`` for a new filter,
        ``fid`` for a new version)."""
        pipeline = _ensure_project_stage(kwargs["pipeline"])
        boom_filter_id = kwargs.get("boom_filter_id")
        if boom_filter_id is None:
            return _request(
                broker,
                "POST",
                "filters",
                json={
                    "name": kwargs["name"],
                    "pipeline": pipeline,
                    "survey": kwargs["survey"],
                    "permissions": kwargs["permissions"],
                },
            )
        return _request(
            broker,
            "POST",
            f"filters/{boom_filter_id}/versions",
            json={"pipeline": pipeline, "set_as_active": False},
        )

    @staticmethod
    def update_filter(broker, session, **kwargs):
        """Activate a version (``active``/``active_fid``) or rename (``name``) on
        BOOM. ``skip_validation`` tells BOOM to skip its inline activation check
        (skyportal gates instead)."""
        payload = {
            k: kwargs[k]
            for k in ("active", "active_fid", "skip_validation", "name")
            if k in kwargs
        }
        return _request(
            broker, "PATCH", f"filters/{kwargs['boom_filter_id']}", json=payload
        )

    @staticmethod
    def validate_filter(broker, session, **kwargs):
        """Run BOOM's activation validation for a version without changing state;
        returns ``{fid, passed, message?}``."""
        params = {"fid": kwargs["fid"]} if kwargs.get("fid") else None
        return _request(
            broker,
            "POST",
            f"filters/{kwargs['boom_filter_id']}/validate",
            params=params,
            timeout=VALIDATE_TIMEOUT,
        )

    @staticmethod
    def delete_filter(broker, session, **kwargs):
        """Best-effort delete on BOOM; the skyportal Filter row is removed by the
        caller (BOOM cascades its own versions)."""
        boom_filter_id = kwargs.get("boom_filter_id")
        if boom_filter_id is not None:
            try:
                _request(broker, "DELETE", f"filters/{boom_filter_id}")
            except Exception as e:
                log(f"BOOM filter {boom_filter_id} delete failed: {e}")
        return {"status": "ok"}

    @staticmethod
    def test_filter(broker, session, **kwargs):
        """Preview a pipeline against BOOM: a count, sorted results when
        ``sort_by`` is given, or the first ``limit`` matches in no order when
        ``unsorted`` is set (mirrors BOOM's /filters/test[/count]).

        The builder UI sends ``selectedCollection`` (e.g. "ZTF_alerts") + a
        ``filter_id`` rather than an explicit survey; derive the survey from the
        collection and the programids from the filter's stream, capped by what
        the requester's own streams grant."""
        survey = kwargs.get("survey")
        if survey is None and kwargs.get("selectedCollection"):
            survey = str(kwargs["selectedCollection"]).split("_")[0]

        stream_altdata = None
        if kwargs.get("filter_id") is not None:
            import sqlalchemy as sa
            from sqlalchemy.orm import joinedload

            from ..models import Filter

            f = session.scalar(
                sa.select(Filter)
                .options(joinedload(Filter.stream))
                .where(Filter.id == int(kwargs["filter_id"]))
            )
            if f is not None and f.stream and isinstance(f.stream.altdata, dict):
                stream_altdata = f.stream.altdata
        if survey is None and stream_altdata and stream_altdata.get("collection"):
            survey = str(stream_altdata["collection"]).split("_")[0].upper()
        survey = survey or _survey(kwargs)

        programids = _programids(kwargs, survey)
        if stream_altdata is not None:
            selector = stream_altdata.get("selector") or []
            programids = (
                list(selector)
                if programids is None
                else sorted(set(selector) & set(programids))
            )

        if programids is None:
            # BOOM rejects an empty permissions map, so an unrestricted user
            # needs every programid the instance's streams grant spelled out.
            import sqlalchemy as sa

            from ..models import Stream
            from .interface import survey_permissions

            programids = survey_permissions(
                session.scalars(sa.select(Stream)).all()
            ).get(survey)

        payload = {
            "survey": survey,
            "pipeline": _ensure_project_stage(kwargs["pipeline"]),
            "permissions": {survey: programids} if programids is not None else {},
            "start_jd": kwargs.get("start_jd"),
            "end_jd": kwargs.get("end_jd"),
        }
        if kwargs.get("object_ids"):
            payload["object_ids"] = [str(obj_id) for obj_id in kwargs["object_ids"]]
        # A region search: BOOM matches the MOC against the alerts' HEALPix
        # index and prepends the match itself, so the pipeline stays the
        # caller's own cuts.
        if kwargs.get("moc_ascii"):
            payload["moc_ascii"] = kwargs["moc_ascii"]
        if kwargs.get("unsorted"):
            # BOOM sorts the whole window before the pipeline runs, so a sort
            # makes even a capped preview scan everything; this stops early.
            limit = int(kwargs.get("limit") or 50)
            results, res = [], None
            windows = _jd_windows(
                payload["start_jd"], payload["end_jd"], MAX_TEST_WINDOW_DAYS
            )
            for start_jd, end_jd in reversed(windows):
                res = _request(
                    broker,
                    "POST",
                    "filters/test",
                    json={
                        **payload,
                        "start_jd": start_jd,
                        "end_jd": end_jd,
                        "limit": limit - len(results),
                    },
                    timeout=TEST_TIMEOUT,
                )
                if isinstance(res, dict) and isinstance(res.get("results"), list):
                    results.extend(
                        {**doc, "_id": str(doc.get("_id"))} for doc in res["results"]
                    )
                if len(results) >= limit:
                    break
            if not isinstance(res, dict):
                return res
            results = results[:limit]
            return {
                **_whole_window(res, windows),
                "results": results,
                "alerts": _passing_alerts(broker, survey, results),
            }
        if kwargs.get("sort_by"):
            payload.update(
                {
                    "sort_by": kwargs["sort_by"],
                    "sort_order": kwargs.get("sort_order", "Descending"),
                    "limit": kwargs.get("limit", 50),
                }
            )
            # BOOM caps a filter test at MAX_TEST_WINDOW_DAYS, so a wider window
            # is walked in slices here rather than pushed onto every caller.
            results = []
            res = None
            sort_order = kwargs.get("sort_order", "Descending")
            limit = kwargs.get("limit", 50)
            windows = _jd_windows(
                payload["start_jd"], payload["end_jd"], MAX_TEST_WINDOW_DAYS
            )
            for start_jd, end_jd in windows:
                res = _request(
                    broker,
                    "POST",
                    "filters/test",
                    json={**payload, "start_jd": start_jd, "end_jd": end_jd},
                    timeout=TEST_TIMEOUT,
                )
                if isinstance(res, dict) and isinstance(res.get("results"), list):
                    # stringify Mongo _id so large ids survive JS number precision.
                    results.extend(
                        {**doc, "_id": str(doc.get("_id"))} for doc in res["results"]
                    )
            if isinstance(res, dict):
                # limit is per request, so a sliced window would otherwise return
                # slices x limit rows: re-sort the union and honour it once.
                if len(windows) > 1:
                    results = _top_n(results, payload["sort_by"], sort_order, limit)
                return {**_whole_window(res, windows), "results": results}
            return res
        # The same cap applies to a count, and BOOM rejects a wider window as a
        # bare 400: the caller sees a filter that will not preview and cannot
        # tell that from a pipeline it dislikes. Walk it in slices and add them
        # up, as the sorted branch above already does.
        total, capped, res = 0, False, None
        windows = _jd_windows(
            payload["start_jd"], payload["end_jd"], MAX_TEST_WINDOW_DAYS
        )
        for start_jd, end_jd in windows:
            res = _request(
                broker,
                "POST",
                "filters/test/count",
                json={**payload, "start_jd": start_jd, "end_jd": end_jd},
                timeout=TEST_TIMEOUT,
            )
            if isinstance(res, dict):
                total += res.get("count") or 0
                capped = capped or bool(res.get("capped"))
        if not isinstance(res, dict):
            return res
        res = {**_whole_window(res, windows), "count": total}
        if capped:
            res["capped"] = True
        return res
