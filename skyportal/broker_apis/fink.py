import requests

from baselayer.log import make_log

from .interface import BrokerAPI

log = make_log("broker/fink")

_TAGS_URL = "https://api.lsst.fink-portal.org/api/v1/tags"

# Fink ZTF alerts use fid (1/2/3); LSST alerts carry a string band already.
_FID_TO_BAND = {1: "g", 2: "r", 3: "i"}

# Fink's public (no-auth) Science Portal REST API, used for interactive queries
# (the Kafka livestream, used for ingestion, is separate and credentialed).
# Fink's REST hosts carry the survey in the subdomain (ztf/lsst).
FINK_REST_URL = {
    "ZTF": "https://api.ztf.fink-portal.org",
    "LSST": "https://api.lsst.fink-portal.org",
}
FINK_TIMEOUT = 60  # seconds
FINK_SKYMAP_MAX_SPAN_DAYS = 14.0
FINK_SKYMAP_NSIDE = {"ZTF": 128, "LSST": 512}
# Fink scans its map pixel by pixel: a larger region outlasts FINK_TIMEOUT.
FINK_SKYMAP_MAX_AREA = {"ZTF": 525.0, "LSST": 30.0}  # deg2
BACKFILL_LIMIT = 1000
ROUTING_RESCAN_INTERVAL = 60  # seconds


def _filter_topic(filter_row):
    """The Fink tag a SP Filter is subscribed to, or None."""
    altdata = filter_row.altdata if isinstance(filter_row.altdata, dict) else {}
    fink = altdata.get("fink") if isinstance(altdata, dict) else None
    topic = fink.get("topic") if isinstance(fink, dict) else None
    return topic or None


def _kafka_topic(tag, survey):
    return f"fink_{tag}_{survey.lower()}"


def _fetch_full_history(broker, object_id, survey):
    """Full detection history for one object, as the standard alert shape.

    LSST reads from ``/api/v1/sources``, ZTF from ``/api/v1/objects``. Returns
    None when the upstream has no rows for the id, so callers can fall back to
    whatever partial data they already hold.
    """
    if survey.upper() == "LSST":
        rows = _fink_post(
            broker,
            "api/v1/sources",
            {"diaObjectId": str(object_id), "output-format": "json"},
        )
        if not rows:
            return None
        return _normalize_fink_lsst(object_id, rows)
    rows = _fink_post(
        broker,
        "api/v1/objects",
        {"objectId": str(object_id), "output-format": "json"},
    )
    if not rows:
        return None
    return _normalize_fink_object(object_id, rows)


async def _run_backfill(broker, filter_row, limit, stop=None, on_progress=None):
    """Ingest Fink's stored matches for one filter's tag. Returns
    ``(ingested, failed, found)``."""
    import asyncio

    import sqlalchemy as sa

    from baselayer.app.models import async_plain_session_factory

    from ..models import User
    from ._save import save_object_as_candidate

    topic = _filter_topic(filter_row)
    if topic is None:
        raise ValueError(
            f"Filter {filter_row.id} has no saved Fink tag to backfill from. "
            "Open it in the filter builder, pick a tag, then try again."
        )
    rows = await asyncio.to_thread(
        _fink_post,
        broker,
        "api/v1/tags",
        {"tag": topic, "n": limit, "output-format": "json"},
    )
    # /api/v1/tags returns only the alerts that triggered the tag; the full
    # detection history for each object lives at /api/v1/sources. Collect the
    # unique diaObjectIds here and fetch each one's full LC below.
    oids = []
    seen = set()
    for r in rows or []:
        oid = r.get("r:diaObjectId")
        if oid is not None and str(oid) not in seen:
            seen.add(str(oid))
            oids.append(str(oid))
    log(
        f"Fink backfill (broker {broker.id}, filter {filter_row.id}): "
        f"{len(oids)} objects to ingest"
    )
    survey = _fink_survey(broker)
    ingested = failed = 0
    for oid in oids:
        if stop is not None and stop.is_set():
            break
        try:
            data = await asyncio.to_thread(_fetch_full_history, broker, oid, survey)
            if data is None or not (data.get("candidate") or {}).get("ra"):
                failed += 1
                log(f"Fink backfill: no sources for {oid}, skipping")
                continue
            async with async_plain_session_factory() as session:
                user = await session.scalar(sa.select(User).where(User.id == 1))
                await save_object_as_candidate(
                    data,
                    survey,
                    session,
                    user,
                    [filter_row.id],
                    passing_alert_id=(data.get("candidate") or {}).get("candid"),
                )
            ingested += 1
        except Exception as e:
            log(f"Fink backfill could not ingest {oid}: {e}")
            failed += 1
        if on_progress is not None:
            on_progress(ingested, failed, len(oids))
    log(
        f"Fink backfill (broker {broker.id}, filter {filter_row.id}): "
        f"{ingested} ingested, {failed} failed, {len(oids)} found"
    )
    return ingested, failed, len(oids)


def _decode_fink_message(msg):
    """Fink's Kafka messages are self-describing: the message key is the Avro
    schema (JSON) and the value is a schemaless Avro record, so decoding needs
    only fastavro — no schema registry and no fink-client. Returns None if the
    key (schema) is missing."""
    import io
    import json

    import fastavro

    key = msg.key()
    if key is None:
        return None
    schema = fastavro.parse_schema(json.loads(key))
    return fastavro.schemaless_reader(io.BytesIO(msg.value()), schema)


def _fink_survey(broker, kwargs=None):
    return (
        (kwargs or {}).get("survey") or (broker.altdata or {}).get("survey", "ZTF")
    ).upper()


def _fink_base(broker, kwargs=None):
    altdata = broker.altdata or {}
    return altdata.get("rest_url") or FINK_REST_URL.get(
        _fink_survey(broker, kwargs), FINK_REST_URL["ZTF"]
    )


def _fink_post(broker, path, payload, kwargs=None):
    """POST to the Fink REST API and return the list of records."""
    url = f"{_fink_base(broker, kwargs).rstrip('/')}/{path.lstrip('/')}"
    response = requests.post(url, json=payload, timeout=FINK_TIMEOUT)
    response.raise_for_status()
    data = response.json()
    if isinstance(data, list):
        return data
    return data.get("data", []) if isinstance(data, dict) else []


def _normalize_fink_object(object_id, rows):
    """Reshape Fink ``/api/v1/objects`` rows (prefixed ``i:*`` columns, one per
    epoch) into the standard {objectId, candidate, prv_candidates} shape."""
    detections = [r for r in rows if r.get("i:magpsf") is not None]
    detections.sort(key=lambda r: r.get("i:jd") or 0)
    latest = detections[-1] if detections else (rows[-1] if rows else {})
    prv = [
        {
            "jd": r.get("i:jd"),
            "candid": r.get("i:candid"),
            "magpsf": r.get("i:magpsf"),
            "sigmapsf": r.get("i:sigmapsf"),
            "isdiffpos": r.get("i:isdiffpos"),
            "band": _FID_TO_BAND.get(r.get("i:fid")),
            "ra": r.get("i:ra"),
            "dec": r.get("i:dec"),
        }
        for r in detections
    ]
    candidate = {
        "ra": latest.get("i:ra"),
        "dec": latest.get("i:dec"),
        "magpsf": latest.get("i:magpsf"),
        "jd": latest.get("i:jd"),
        "band": _FID_TO_BAND.get(latest.get("i:fid")),
    }
    if latest.get("i:candid") is not None:
        candidate["candid"] = latest.get("i:candid")
    return {
        "objectId": object_id,
        "candidate": candidate,
        "prv_candidates": prv,
    }


def _normalize_fink_lsst(object_id, rows):
    """Reshape Fink LSST ``/api/v1/sources`` rows (prefixed ``r:*`` columns, flux
    space: psfFlux in nJy, string band) into the standard shape. The shared save
    scales psfFlux to Jy and applies the LSST zeropoint."""
    prv = []
    for r in rows:
        mjd = r.get("r:midpointMjdTai")
        prv.append(
            {
                "jd": (mjd + 2400000.5) if mjd is not None else None,
                "candid": r.get("r:diaSourceId"),
                "psfFlux": r.get("r:psfFlux"),
                "psfFluxErr": r.get("r:psfFluxErr"),
                "band": r.get("r:band"),
                "ra": r.get("r:ra"),
                "dec": r.get("r:dec"),
            }
        )
    prv = [p for p in prv if p["psfFluxErr"] is not None]
    prv.sort(key=lambda d: d["jd"] or 0)
    latest = prv[-1] if prv else {}
    return {
        "objectId": str(object_id),
        "candidate": {
            "ra": latest.get("ra"),
            "dec": latest.get("dec"),
            "jd": latest.get("jd"),
            "band": latest.get("band"),
            **(
                {"candid": latest.get("candid")}
                if latest.get("candid") is not None
                else {}
            ),
        },
        "prv_candidates": prv,
    }


def _normalize_fink_rows(rows, survey):
    """Group raw Fink ZTF or LSST REST rows by object ID and normalize each."""
    is_lsst = survey == "LSST"
    oid_key = "r:diaObjectId" if is_lsst else "i:objectId"
    candid_key = "r:diaSourceId" if is_lsst else "i:candid"
    time_key = "r:midpointMjdTai" if is_lsst else "i:jd"
    band_key = "r:band" if is_lsst else "i:fid"
    normalize = _normalize_fink_lsst if is_lsst else _normalize_fink_object

    by_obj: dict = {}
    seen_rows: dict = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        oid = row.get(oid_key)
        if oid is None or oid == "":
            continue
        oid_str = str(oid)
        dedup_key = (
            row.get(candid_key)
            if row.get(candid_key) is not None
            else (row.get(time_key), row.get(band_key))
        )
        seen = seen_rows.setdefault(oid_str, set())
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        by_obj.setdefault(oid_str, []).append(row)

    return [normalize(oid, rs) for oid, rs in by_obj.items()]


def _localization_prob_map(localization, survey):
    """Return a flat RING probability array sized for Fink's skymap endpoint."""
    import healpy as hp
    import numpy as np

    prob = np.asarray(localization.flat_2d, dtype=np.float64)
    if prob.size == 0:
        return None
    total = float(np.nansum(prob))
    if not np.isfinite(total) or total <= 0:
        return None
    prob = np.where(np.isfinite(prob) & (prob > 0), prob, 0.0) / total
    target_nside = FINK_SKYMAP_NSIDE.get(survey)
    current_nside = hp.npix2nside(prob.size)
    if target_nside is not None and current_nside > target_nside:
        prob = hp.ud_grade(prob, target_nside, power=-2)
        total = float(prob.sum())
        if not np.isfinite(total) or total <= 0:
            return None
        prob = prob / total
    return prob.astype(np.float32)


def _prob_to_bayestar_b64(prob, dateobs_iso):
    """Encode a flat RING PROB array as a base64 gzipped FITS skymap for Fink."""
    import base64
    import gzip
    import io

    from astropy.io import fits

    hdu = fits.BinTableHDU.from_columns(
        [fits.Column(name="PROB", format="E", array=prob)]
    )
    hdu.header["ORDERING"] = "RING"
    hdu.header["DATE-OBS"] = dateobs_iso
    buf = io.BytesIO()
    fits.HDUList([fits.PrimaryHDU(), hdu]).writeto(buf)
    return base64.b64encode(gzip.compress(buf.getvalue())).decode("ascii")


def _in_jd_window(alerts, kwargs):
    """Each alert cut to its detections inside jd_start/jd_end, dropping the
    alerts left with none."""
    jd_start, jd_end = kwargs.get("jd_start"), kwargs.get("jd_end")
    if jd_start is None and jd_end is None:
        return alerts
    out = []
    for alert in alerts:
        kept = [
            p
            for p in alert["prv_candidates"]
            if p.get("jd") is not None
            and (jd_start is None or p["jd"] >= float(jd_start))
            and (jd_end is None or p["jd"] <= float(jd_end))
        ]
        if kept:
            candidate = {key: kept[-1].get(key) for key in alert["candidate"]}
            out.append({**alert, "candidate": candidate, "prv_candidates": kept})
    return out


class FINKBROKER(BrokerAPI):
    """The Fink alert broker.

    Two independent surfaces: interactive queries against Fink's public (no-auth)
    Science Portal REST API (object lookup / cone search, hence get_alert /
    query_alerts / cone_search / the base save_as_source), and ingestion from the
    credentialed ``fink-client`` Kafka livestream (run_ingestion). Configure a
    ``Broker`` with ``altdata`` holding a ``fink`` block (Kafka
    servers/username/password/group_id/topics) for ingestion, ``survey``
    ("ZTF"/"LSST"), ``filter_ids`` (Filters the science-topic alerts pass), and
    optionally ``rest_url`` to override the REST endpoint. Fink 'topics' are
    science tags (e.g. ``fink_kn_candidates_ztf``).
    """

    parallel_ingestion = True  # shared Kafka consumer group

    surveys = ["ZTF", "LSST"]

    filter_kind = "tags"
    supports_backfill = True

    @staticmethod
    def object_url(broker, obj_id):
        if _fink_survey(broker) == "LSST":
            return f"https://lsst.fink-portal.org/{obj_id}"
        return f"https://fink-portal.org/{obj_id}"

    @staticmethod
    def backfill_query(filter_row):
        """What a backfill of this filter will run (the chosen Fink tag), or None."""
        topic = _filter_topic(filter_row)
        return {"topic": topic} if topic else None

    @classmethod
    def configured_surveys(cls, altdata):
        # Fink deploys one instance per survey (ZTF/LSST), so a Broker row serves
        # whichever its ``survey`` picks; default stays ZTF for back-compat.
        altdata = altdata or {}
        return [(altdata.get("survey") or "ZTF").upper()]

    @staticmethod
    def available_topics(broker, credentials=None):
        """Fink community tags for this broker, as the list of tag names the
        filter editor offers. Only LSST has ``/api/v1/tags``; ZTF returns ``[]``.

        Only tags with ``API support`` true are usable as filter topics.
        """
        if _fink_survey(broker) != "LSST":
            return []
        response = requests.get(_TAGS_URL, timeout=FINK_TIMEOUT)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            return []
        return sorted(
            name
            for name, meta in data.items()
            if isinstance(meta, dict) and meta.get("API support")
        )

    form_json_schema_config = {
        "type": "object",
        "required": ["fink"],
        "properties": {
            "fink": {
                "type": "object",
                "title": "Fink Kafka",
                "description": "Fink Kafka credentials for consuming Fink alert streams.",
                "properties": {
                    "servers": {"type": "string", "title": "Bootstrap servers"},
                    "username": {"type": "string", "title": "Username"},
                    "password": {"type": "string", "title": "Password"},
                    "group_id": {"type": "string", "title": "Consumer group id"},
                    "topics": {
                        "type": "array",
                        "items": {"type": "string"},
                        "title": "Topics",
                        "description": "Fink topics to subscribe to.",
                    },
                    "topic_filter_ids": {
                        "type": "object",
                        "title": "Per-topic Filter ids",
                        "description": (
                            "Map each topic to the SkyPortal Filter ids its "
                            "alerts register candidates under."
                        ),
                        "additionalProperties": {
                            "type": "array",
                            "items": {"type": "integer"},
                        },
                    },
                },
            },
            "survey": {
                "type": "string",
                "title": "Survey",
                "enum": ["ZTF", "LSST"],
                "default": "ZTF",
                "description": "Survey this connection serves.",
            },
        },
    }

    ui_json_schema = {"fink": {"password": {"ui:widget": "password"}}}

    @staticmethod
    def validate_config(altdata):
        # Interactive REST is public; the Kafka ingestion config (fink.servers) is
        # only needed for run_ingestion, which validates it there. Nothing is
        # required at config time, so a Fink broker can be created config-free.
        return

    # ------------------------------------------------------------------ #
    # Interactive queries via Fink's public REST API (no credentials).   #
    # ------------------------------------------------------------------ #

    @staticmethod
    def query_alerts(broker, session, **kwargs):
        survey = _fink_survey(broker, kwargs)
        object_id = kwargs.get("objectId") or kwargs.get("object_id")
        if object_id:
            alert = FINKBROKER.get_alert(broker, object_id, session, **kwargs)
            return _in_jd_window([alert], kwargs)
        ra, dec = kwargs.get("ra"), kwargs.get("dec")
        if ra is not None and dec is not None:
            radius = float(kwargs.get("radius", 5))
            radius_units = str(kwargs.get("radius_units") or "arcsec").lower()
            if radius_units in ("deg", "degree", "degrees"):
                radius *= 3600.0
            elif radius_units in ("arcmin", "arcminutes"):
                radius *= 60.0
            payload = {"ra": str(ra), "dec": str(dec), "radius": str(radius)}
            # Undated, Fink ZTF reads each pixel's oldest alerts up to its limit.
            if survey == "ZTF" and kwargs.get("jd_start") is not None:
                payload["startdate"] = str(kwargs["jd_start"])
                if kwargs.get("jd_end") is not None:
                    payload["stopdate"] = str(kwargs["jd_end"])
            rows = _fink_post(broker, "api/v1/conesearch", payload, kwargs)
            alerts = _normalize_fink_rows(rows, survey)
            return _in_jd_window(alerts, kwargs)
        raise ValueError("Provide objectId, or ra+dec.")

    @staticmethod
    def query_skymap(broker, session, localization, **kwargs):
        """Search Fink ZTF or LSST alerts inside a localization via ``/api/v1/skymap``.

        Fink's endpoint scans ``[DATE-OBS - n_day_before, DATE-OBS - n_day_before + n_day_after]``
        with ``n_day_after <= 14`` days, so wider ``[jd_start, jd_end]`` windows
        are queried in contiguous 14-day slices and trimmed locally to the exact
        JD window.
        """
        import healpy as hp
        import numpy as np
        from astropy.time import Time

        credible_level = float(kwargs.get("credible_level", 0.9))
        if not (0.0 < credible_level <= 1.0):
            raise ValueError("credible_level must be in (0, 1].")

        survey = _fink_survey(broker, kwargs)
        prob = _localization_prob_map(localization, survey)
        if prob is None:
            return []
        ranked = np.cumsum(np.sort(prob)[::-1], dtype=np.float64)
        area = np.count_nonzero(ranked <= credible_level) * hp.nside2pixarea(
            hp.npix2nside(prob.size), degrees=True
        )
        if area > FINK_SKYMAP_MAX_AREA[survey]:
            raise NotImplementedError(
                f"Fink cannot search {area:.0f} deg2 of {survey}, at most "
                f"{FINK_SKYMAP_MAX_AREA[survey]:.0f} deg2."
            )

        jd_start = kwargs.get("jd_start")
        jd_end = kwargs.get("jd_end")
        event_jd = kwargs.get("event_jd")

        windows = []
        if jd_start is not None and jd_end is not None:
            start = float(jd_start)
            end = float(jd_end)
            if end <= start:
                return []
            cursor = start
            while cursor < end:
                chunk_end = min(cursor + FINK_SKYMAP_MAX_SPAN_DAYS, end)
                span = chunk_end - cursor
                if (
                    survey == "ZTF"
                    and event_jd is not None
                    and chunk_end > float(event_jd)
                ):
                    # Fink ZTF also filters (i:jd - i:jdstarthist) <= n_day_after;
                    # keep n_day_after wide enough that multi-day transients are
                    # not dropped during narrow incremental re-checks.
                    n_day_after = min(
                        FINK_SKYMAP_MAX_SPAN_DAYS,
                        max(span, chunk_end - float(event_jd)),
                    )
                else:
                    n_day_after = min(FINK_SKYMAP_MAX_SPAN_DAYS, max(span, 1e-3))
                windows.append((Time(cursor, format="jd").isot, 0.0, n_day_after))
                cursor = chunk_end
        else:
            dateobs = getattr(localization, "dateobs", None)
            if dateobs is None:
                raise ValueError(
                    "Provide jd_start and jd_end, or a localization with dateobs."
                )
            dateobs_iso = (
                dateobs.isoformat() if hasattr(dateobs, "isoformat") else str(dateobs)
            )
            n_day_before = min(max(float(kwargs.get("n_day_before", 1.0)), 0.0), 7.0)
            n_day_after = min(
                max(float(kwargs.get("n_day_after", 6.0)), 1e-3),
                FINK_SKYMAP_MAX_SPAN_DAYS,
            )
            windows.append((dateobs_iso, n_day_before, n_day_after))

        rows = []
        for dateobs_iso, n_day_before, n_day_after in windows:
            payload = {
                "bayestar": _prob_to_bayestar_b64(prob, dateobs_iso),
                "credible_level": credible_level,
                "n_day_before": n_day_before,
                "n_day_after": n_day_after,
                "output-format": "json",
            }
            chunk_rows = _fink_post(broker, "api/v1/skymap", payload, kwargs)
            if chunk_rows:
                rows.extend(chunk_rows)

        if kwargs.get("is_rock") is False:
            rows = [r for r in rows if r.get("d:classification") != "Solar System MPC"]
        alerts = _normalize_fink_rows(rows, survey)
        return _in_jd_window(alerts, kwargs)

    @staticmethod
    def get_alert(broker, alert_id, session, **kwargs):
        if _fink_survey(broker, kwargs) == "LSST":
            rows = _fink_post(
                broker,
                "api/v1/sources",
                {"diaObjectId": alert_id, "output-format": "json"},
                kwargs,
            )
            return _normalize_fink_lsst(alert_id, rows or [])
        rows = _fink_post(
            broker,
            "api/v1/objects",
            {"objectId": alert_id, "output-format": "json"},
            kwargs,
        )
        object_id = rows[0].get("i:objectId", alert_id) if rows else alert_id
        return _normalize_fink_object(object_id, rows or [])

    @staticmethod
    def cone_search(broker, ra, dec, radius, session, **kwargs):
        return _fink_post(
            broker,
            "api/v1/conesearch",
            {"ra": str(ra), "dec": str(dec), "radius": str(radius)},
            kwargs,
        )

    @staticmethod
    def test_filter(broker, session, **kwargs):
        """Preview alerts tagged with the chosen Fink filter via /api/v1/tags."""
        topic = (kwargs.get("topic") or "").strip()
        if not topic:
            raise ValueError("A Fink preview requires 'topic'.")
        limit = int(kwargs.get("limit") or kwargs.get("n") or 20)
        rows = _fink_post(
            broker,
            "api/v1/tags",
            {"tag": topic, "n": limit, "output-format": "json"},
            kwargs,
        )
        # Trim Fink's wide row to just what the preview grid shows.
        keep = (
            "r:diaObjectId",
            "r:diaSourceId",
            "r:ra",
            "r:dec",
            "r:band",
            "r:psfFlux",
            "r:psfFluxErr",
            "r:midpointMjdTai",
        )
        return [{k: r.get(k) for k in keep} for r in (rows or [])]

    @staticmethod
    def get_cutouts(broker, alert_id, session, **kwargs):
        """Fetch science/template/difference stamps as data: URLs for direct
        display. ``alert_id`` is the ZTF objectId or the LSST diaSourceId."""
        import base64

        base = _fink_base(broker, kwargs).rstrip("/")
        id_key = "diaSourceId" if _fink_survey(broker, kwargs) == "LSST" else "objectId"
        out = {}
        for kind, field in (
            ("Science", "cutoutScience"),
            ("Template", "cutoutTemplate"),
            ("Difference", "cutoutDifference"),
        ):
            try:
                response = requests.post(
                    f"{base}/api/v1/cutouts",
                    json={id_key: str(alert_id), "kind": kind},
                    timeout=FINK_TIMEOUT,
                )
                response.raise_for_status()
                encoded = base64.b64encode(response.content).decode("utf-8")
                out[field] = f"data:image/png;base64,{encoded}"
            except Exception as e:
                log(f"Fink cutout {kind} failed for {alert_id}: {e}")
        return out

    @staticmethod
    def _normalize(survey, alert):
        """Reshape a Fink alert (survey-specific) into the standard alert shape
        (``objectId`` + ``candidate`` + a single-detection ``prv_candidates``).
        Returns ``(data, passing_alert_id)`` or ``(None, None)``."""
        if survey == "LSST":
            src = alert.get("diaSource") or {}
            obj = alert.get("diaObject") or {}
            oid = obj.get("diaObjectId")
            if oid is None:
                return None, None
            mjd = src.get("midpointMjdTai")
            prv = [
                {
                    "jd": (mjd + 2400000.5) if mjd is not None else None,
                    "candid": src.get("diaSourceId"),
                    "band": src.get("band"),
                    "psfFlux": src.get("psfFlux"),  # nJy; shared save scales to Jy
                    "psfFluxErr": src.get("psfFluxErr"),
                    "ra": src.get("ra"),
                    "dec": src.get("dec"),
                }
            ]
            data = {
                "objectId": str(oid),
                "candidate": {
                    "ra": obj.get("ra") or src.get("ra"),
                    "dec": obj.get("dec") or src.get("dec"),
                },
                "prv_candidates": prv,
            }
            return data, src.get("diaSourceId")

        cand = alert.get("candidate") or {}
        oid = alert.get("objectId")
        if oid is None:
            return None, None
        prv = [
            {
                "jd": cand.get("jd"),
                "band": _FID_TO_BAND.get(cand.get("fid")),
                "magpsf": cand.get("magpsf"),
                "sigmapsf": cand.get("sigmapsf"),
                "isdiffpos": cand.get("isdiffpos"),
                "ra": cand.get("ra"),
                "dec": cand.get("dec"),
            }
        ]
        data = {
            "objectId": oid,
            "candidate": {
                "ra": cand.get("ra"),
                "dec": cand.get("dec"),
                "magpsf": cand.get("magpsf"),
            },
            "prv_candidates": prv,
        }
        return data, cand.get("candid")

    @staticmethod
    async def run_backfill(broker, filter_row, token=None, stop=None, **kwargs):
        """Pull Fink's stored matches for this filter's tag and ingest each as a
        Candidate. Independent of the Kafka stream — moves no consumer offset."""
        return await _run_backfill(
            broker,
            filter_row,
            limit=int(kwargs.get("limit") or BACKFILL_LIMIT),
            stop=stop,
            on_progress=kwargs.get("on_progress"),
        )

    @staticmethod
    async def run_ingestion(broker, stop=None, max_messages=None, **kwargs):
        """Consume Fink's science-topic Kafka livestream and register each alert
        as a Candidate. Uses confluent_kafka + fastavro directly (Fink ships the
        Avro schema in each message key), so no fink-client is needed. Config in
        ``broker.altdata['fink']``: ``servers`` (Kafka bootstrap, required),
        ``topics``, ``group_id``, ``username`` + ``password`` (enable SASL SCRAM),
        ``maxtimeout``, and optionally ``topic_filter_ids`` -- a ``{topic:
        [filter_id, ...]}`` map routing each topic to its own SkyPortal Filters
        (Fink topics are the science filters). Alerts from an unmapped topic fall
        back to the broker-wide ``altdata['filter_ids']``."""
        import asyncio
        import time

        import sqlalchemy as sa
        from confluent_kafka import Consumer

        from baselayer.app.models import async_plain_session_factory

        from ..models import Filter, User
        from ._save import save_object_as_candidate

        altdata = broker.altdata or {}
        fink = altdata.get("fink") or {}
        survey = altdata.get("survey", "ZTF")
        filter_ids = altdata.get("filter_ids") or []
        # Optional per-topic routing: {topic: [filter_id, ...]}. Alerts from a
        # mapped topic become Candidates under those Filters; unmapped topics fall
        # back to the broker-wide filter_ids.
        configured_routing = {
            str(k): list(v) for k, v in (fink.get("topic_filter_ids") or {}).items()
        }

        # Attached SP Filters carry their chosen Fink tag in
        # ``Filter.altdata['fink']['topic']``; merge each into the routing map so
        # admins don't have to maintain ``topic_filter_ids`` by hand.
        async def load_routing():
            routing = {k: list(v) for k, v in configured_routing.items()}
            async with async_plain_session_factory() as session:
                rows = (
                    await session.scalars(
                        sa.select(Filter).where(Filter.broker_id == broker.id)
                    )
                ).all()
            for f in rows:
                tag = _filter_topic(f)
                if not tag:
                    continue
                ids = routing.setdefault(_kafka_topic(tag, survey), [])
                if f.id not in ids:
                    ids.append(f.id)
            # Subscribe to the explicit topics plus any keyed in the routing map.
            topics = list(dict.fromkeys((fink.get("topics") or []) + list(routing)))
            return routing, topics

        topic_filter_ids, topics = await load_routing()
        maxtimeout = float(fink.get("maxtimeout", 5))

        servers = fink.get("servers")
        if not servers:
            raise ValueError(
                "Fink ingestion requires altdata['fink']['servers'] "
                "(Kafka bootstrap servers)."
            )
        config = {
            "bootstrap.servers": servers,
            "group.id": fink.get("group_id", f"skyportal-broker-{broker.id}"),
            "auto.offset.reset": fink.get("auto_offset_reset", "earliest"),
        }
        # Fink's public livestream is passwordless (fink-client sends no SASL when
        # `password` is null); only enable SASL SCRAM when a password is actually
        # configured, else an empty password fails the auth handshake.
        if fink.get("username") and fink.get("password"):
            config.update(
                {
                    "security.protocol": "sasl_plaintext",
                    "sasl.mechanism": fink.get("sasl_mechanism", "SCRAM-SHA-512"),
                    "sasl.username": fink["username"],
                    "sasl.password": fink["password"],
                }
            )

        consumer = Consumer(config)
        consumer.subscribe(topics)
        log(f"Fink ingestion (broker {broker.id}): subscribed to {topics}")

        count = 0
        rescanned = time.monotonic()
        try:
            while not (stop is not None and stop.is_set()):
                if time.monotonic() - rescanned >= ROUTING_RESCAN_INTERVAL:
                    rescanned = time.monotonic()
                    try:
                        topic_filter_ids, new_topics = await load_routing()
                    except Exception as e:
                        log(f"Fink ingestion (broker {broker.id}): {e}")
                        new_topics = topics
                    if new_topics != topics:
                        topics = new_topics
                        if topics:
                            consumer.subscribe(topics)
                        else:
                            consumer.unsubscribe()
                        log(
                            f"Fink ingestion (broker {broker.id}): subscribed to {topics}"
                        )
                msg = await asyncio.to_thread(consumer.poll, maxtimeout)
                if msg is None or msg.error():
                    continue
                # Route by the topic the alert arrived on (Fink topics are the
                # science filters); unmapped topics use the broker-wide filter_ids.
                alert_filter_ids = topic_filter_ids.get(msg.topic(), filter_ids)
                try:
                    alert = _decode_fink_message(msg)
                except Exception as e:
                    log(f"Error decoding Fink message: {e}")
                    continue
                if alert is None:
                    continue
                data, candid = FINKBROKER._normalize(survey, alert)
                if data is None:
                    continue
                # Enrich with the full detection history: a Kafka message
                # carries one diaSource, but the SP candidate needs the whole
                # LC so points older than Kafka retention aren't lost.
                try:
                    full = await asyncio.to_thread(
                        _fetch_full_history, broker, data["objectId"], survey
                    )
                    if full is not None:
                        data = full
                except Exception as e:
                    log(
                        f"Fink ingestion: no full history for "
                        f"{data.get('objectId')}: {e}"
                    )
                try:
                    async with async_plain_session_factory() as session:
                        user = await session.scalar(sa.select(User).where(User.id == 1))
                        await save_object_as_candidate(
                            data,
                            survey,
                            session,
                            user,
                            alert_filter_ids,
                            passing_alert_id=candid,
                        )
                except Exception as e:
                    log(f"Error ingesting Fink alert {data.get('objectId')}: {e}")
                count += 1
                if max_messages is not None and count >= max_messages:
                    break
        finally:
            consumer.close()
        log(f"Fink ingestion (broker {broker.id}): consumed {count} alerts")
        return count
