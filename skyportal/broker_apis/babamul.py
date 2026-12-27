import requests
from pydantic import TypeAdapter

from baselayer.log import make_log

from .interface import BrokerAPI

log = make_log("broker/babamul")

DEFAULT_BASE_URL = "https://babamul.caltech.edu/api/babamul"
DEFAULT_SURVEY = "ZTF"
DEFAULT_TIMEOUT = 30  # seconds
MAX_CONE_RADIUS_ARCSEC = 600.0
SKYMAP_TIMEOUT = 60  # seconds
BABAMUL_SKYMAP_MAX_SPAN_DAYS = 7.0
BABAMUL_SKYMAP_MAX_ALERTS = 10000
_SKYMAP_FILTER_TYPES = {
    "min_magpsf": float,
    "max_magpsf": float,
    "min_drb": float,
    "max_drb": float,
    "is_rock": bool,
    "is_star": bool,
    "is_near_brightstar": bool,
    "is_stationary": bool,
    "limit": int,
}


def _request(broker, path, params=None):
    """GET against the babamul REST API using ``broker.altdata`` (``token``,
    optional ``base_url``). Returns the parsed ``data`` payload."""
    altdata = broker.altdata or {}
    token = altdata.get("token")
    if not token:
        raise ValueError("Broker altdata is missing 'token'.")
    base_url = altdata.get("base_url", DEFAULT_BASE_URL)
    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    response = requests.get(
        url,
        params=params,
        headers={"Authorization": f"Bearer {token}"},
        timeout=DEFAULT_TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


def _post(broker, path, payload, timeout=SKYMAP_TIMEOUT):
    """POST against the babamul REST API and return the parsed ``data`` payload."""
    altdata = broker.altdata or {}
    token = altdata.get("token")
    if not token:
        raise ValueError("Broker altdata is missing 'token'.")
    base_url = altdata.get("base_url", DEFAULT_BASE_URL)
    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    response = requests.post(
        url,
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    if isinstance(data, dict) and "data" in data:
        return data["data"]
    return data


def _survey(broker, kwargs):
    return kwargs.get("survey") or (broker.altdata or {}).get("survey", DEFAULT_SURVEY)


def _in_scope(alerts, survey, kwargs):
    """Drop the ZTF alerts only the broker's shared token may see."""
    permissions = kwargs.get("permissions", {})
    if permissions is None or survey.upper() != "ZTF":
        return alerts or []
    programids = {1, *permissions.get("ZTF", [])}
    return [
        alert
        for alert in alerts or []
        if (alert.get("candidate") or alert).get("programid", 1) in programids
    ]


def _localization_to_skymap_b64(localization):
    """Encode a SkyPortal Localization as uncompressed FITS base64 for Babamul.

    Uses the native multi-order ``UNIQ``/``PROBDENSITY`` table (including 3D
    ``DISTMU``/``DISTSIGMA``/``DISTNORM`` columns when present so Babamul runs
    3D host-redshift matching), falling back to a flat ``NESTED`` ``PROB`` map.
    """
    import base64
    import io

    import healpy as hp
    import numpy as np
    from astropy.io import fits
    from astropy.table import Table

    uniq = getattr(localization, "uniq", None)
    probdensity = getattr(localization, "probdensity", None)
    if uniq is not None and probdensity is not None and len(uniq) > 0:
        uniq_arr = np.asarray(uniq, dtype=np.int64)
        prob_arr = np.asarray(probdensity, dtype=np.float64)
        if uniq_arr.size == 0 or uniq_arr.size != prob_arr.size:
            return None
        if not np.any(np.isfinite(prob_arr) & (prob_arr > 0)):
            return None
        cols = [uniq_arr, prob_arr]
        names = ["UNIQ", "PROBDENSITY"]
        distmu = getattr(localization, "distmu", None)
        distsigma = getattr(localization, "distsigma", None)
        distnorm = getattr(localization, "distnorm", None)
        if (
            distmu is not None
            and distsigma is not None
            and distnorm is not None
            and len(distmu) == uniq_arr.size
            and len(distsigma) == uniq_arr.size
            and len(distnorm) == uniq_arr.size
        ):
            cols.extend(
                [
                    np.asarray(distmu, dtype=np.float64),
                    np.asarray(distsigma, dtype=np.float64),
                    np.asarray(distnorm, dtype=np.float64),
                ]
            )
            names.extend(["DISTMU", "DISTSIGMA", "DISTNORM"])
        table = Table(cols, names=names)
        hdu = fits.BinTableHDU(table)
        max_order = int(np.floor(np.log2(float(uniq_arr.max()) / 4.0) / 2.0))
        hdu.header["PIXTYPE"] = "HEALPIX"
        hdu.header["ORDERING"] = "NUNIQ"
        hdu.header["COORDSYS"] = "C"
        hdu.header["INDXSCHM"] = "EXPLICIT"
        hdu.header["MOCORDER"] = max_order
    else:
        flat = getattr(localization, "flat_2d", None)
        if flat is None:
            return None
        prob = np.asarray(flat, dtype=np.float64)
        total = float(np.nansum(prob))
        if prob.size == 0 or not np.isfinite(total) or total <= 0:
            return None
        prob = np.where(np.isfinite(prob) & (prob > 0), prob, 0.0) / total
        nested = hp.reorder(prob, r2n=True).astype(np.float64)
        nside = hp.npix2nside(nested.size)
        hdu = fits.BinTableHDU.from_columns(
            [fits.Column(name="PROB", format="D", array=nested)]
        )
        hdu.header["PIXTYPE"] = "HEALPIX"
        hdu.header["ORDERING"] = "NESTED"
        hdu.header["NSIDE"] = nside
        hdu.header["COORDSYS"] = "C"
        hdu.header["INDXSCHM"] = "IMPLICIT"

    buf = io.BytesIO()
    fits.HDUList([fits.PrimaryHDU(), hdu]).writeto(buf)
    return base64.b64encode(buf.getvalue()).decode("ascii")


class BABAMULBROKER(BrokerAPI):
    """The babamul broker (BOOM ecosystem, ZTF/LSST alerts).

    Interactive access to babamul's REST API. Configure a ``Broker`` with
    ``altdata = {"token": "...", "survey": "ZTF", "base_url": "..."}`` (base_url
    defaults to the production instance).
    """

    surveys = ["ZTF", "LSST"]
    max_cone_radius_deg = MAX_CONE_RADIUS_ARCSEC / 3600.0

    form_json_schema_config = {
        "type": "object",
        "required": ["token"],
        "properties": {
            "token": {
                "type": "string",
                "title": "babamul API token",
                "description": "API token for the babamul service.",
            },
            "survey": {
                "type": "string",
                "title": "Survey",
                "enum": ["ZTF", "LSST"],
                "default": DEFAULT_SURVEY,
                "description": "Survey this connection serves.",
            },
            "base_url": {
                "type": "string",
                "title": "API base URL",
                "default": DEFAULT_BASE_URL,
                "description": "babamul API base URL.",
            },
        },
    }

    ui_json_schema = {"token": {"ui:widget": "password"}}

    @staticmethod
    def validate_config(altdata):
        if not (altdata or {}).get("token"):
            raise ValueError("Broker altdata must include 'token'.")

    @staticmethod
    def test_connection(broker):
        _request(broker, "profile")

    @staticmethod
    def query_alerts(broker, session, **kwargs):
        survey = _survey(broker, kwargs)
        params = {}
        if kwargs.get("objectId"):
            params["object_id"] = kwargs["objectId"]
        if kwargs.get("ra") is not None and kwargs.get("dec") is not None:
            radius = float(kwargs.get("radius", 5))
            radius_units = str(kwargs.get("radius_units") or "arcsec").lower()
            if radius_units in ("deg", "degree", "degrees"):
                radius *= 3600.0
            elif radius_units in ("arcmin", "arcminutes"):
                radius *= 60.0
            params["ra"] = kwargs["ra"]
            params["dec"] = kwargs["dec"]
            params["radius_arcsec"] = radius
        if kwargs.get("jd_start") is not None:
            params["start_jd"] = kwargs["jd_start"]
        if kwargs.get("jd_end") is not None:
            params["end_jd"] = kwargs["jd_end"]
        alerts = _request(broker, f"surveys/{survey}/alerts", params=params)
        return _in_scope(alerts, survey, kwargs)

    @staticmethod
    def query_skymap(broker, session, localization, **kwargs):
        """Search Babamul ZTF or LSST alerts inside a localization via
        ``POST /surveys/{survey}/alerts/skymap-search``.

        Babamul enforces a 7-day maximum window per request, so wider
        ``[jd_start, jd_end]`` ranges are queried in contiguous 7-day slices.
        """
        from astropy.time import Time

        credible_level = float(kwargs.get("credible_level", 0.9))
        if not (0.0 < credible_level <= 1.0):
            raise ValueError("credible_level must be in (0, 1].")

        skymap_b64 = _localization_to_skymap_b64(localization)
        if skymap_b64 is None:
            return []

        jd_start = kwargs.get("jd_start")
        jd_end = kwargs.get("jd_end")
        if jd_start is not None and jd_end is not None:
            start = float(jd_start)
            end = float(jd_end)
        else:
            dateobs = getattr(localization, "dateobs", None)
            if dateobs is None:
                raise ValueError(
                    "Provide jd_start and jd_end, or a localization with dateobs."
                )
            event_jd = float(Time(dateobs).jd)
            start = event_jd - float(kwargs.get("n_day_before", 1.0))
            end = event_jd + float(kwargs.get("n_day_after", 6.0))

        if end <= start:
            return []

        survey = _survey(broker, kwargs).lower()
        extra = {
            key: TypeAdapter(type_).validate_python(kwargs[key])
            for key, type_ in _SKYMAP_FILTER_TYPES.items()
            if kwargs.get(key) is not None
        }

        results = []
        seen = set()
        cursor = start
        while cursor < end:
            chunk_end = min(cursor + BABAMUL_SKYMAP_MAX_SPAN_DAYS, end)
            payload = {
                "skymap_fits_base64": skymap_b64,
                "credible_level": credible_level,
                "start_jd": cursor,
                "end_jd": chunk_end,
                **extra,
            }
            chunk = _post(broker, f"surveys/{survey}/alerts/skymap-search", payload)
            if "limit" not in extra and len(chunk or []) >= BABAMUL_SKYMAP_MAX_ALERTS:
                log(
                    f"Babamul returned its maximum of {len(chunk)} alerts for JD "
                    f"{cursor:.3f} to {chunk_end:.3f}; the others are missing"
                )
            for alert in _in_scope(chunk, survey, kwargs):
                oid = alert.get("objectId")
                candid = alert.get("candid") or (alert.get("candidate") or {}).get(
                    "candid"
                )
                key = (
                    (oid, candid)
                    if candid is not None
                    else (oid, (alert.get("candidate") or {}).get("jd"))
                )
                if key in seen:
                    continue
                seen.add(key)
                results.append(alert)
            cursor = chunk_end
        return results[: extra.get("limit")]

    @staticmethod
    def get_alert(broker, alert_id, session, **kwargs):
        survey = _survey(broker, kwargs)
        data = _request(broker, f"surveys/{survey}/objects/{alert_id}")
        for key in ("prv_candidates", "prv_nondetections", "fp_hists"):
            if data.get(key):
                data[key] = _in_scope(data[key], survey, kwargs)
        if not _in_scope([data], survey, kwargs):
            if not data.get("prv_candidates"):
                raise ValueError(f"No accessible Babamul alert for {alert_id}")
            data["candidate"] = max(data["prv_candidates"], key=lambda p: p["jd"])
        return data

    @staticmethod
    def get_cutouts(broker, alert_id, session, **kwargs):
        # cutouts are keyed by candid; ``alert_id`` is the candid here. Pass the
        # base64-encoded FITS cutouts through unchanged for the frontend to render.
        survey = _survey(broker, kwargs)
        return _request(
            broker, f"surveys/{survey}/cutouts", params={"candid": alert_id}
        )

    @staticmethod
    async def run_ingestion(broker, stop=None, max_messages=None, **kwargs):
        """Consume babamul's Kafka stream (Avro ZTF alerts) and ingest each alert
        via the shared transform, registering Candidates under ``filter_ids``.
        Config lives in ``broker.altdata["kafka"]`` (host/port/group_id/username/
        password/sasl_mechanism/topics) plus ``filter_ids`` (skyportal Filter ids
        the alerts pass) and ``survey``.
        """
        import asyncio

        import sqlalchemy as sa
        from confluent_kafka import Consumer, KafkaError

        from baselayer.app.models import async_plain_session_factory

        from ..models import User
        from ._kafka import kafka_consumer_config, read_avro
        from ._save import save_object_as_candidate

        altdata = broker.altdata or {}
        kafka = altdata.get("kafka") or {}
        survey = altdata.get("survey", DEFAULT_SURVEY)
        filter_ids = altdata.get("filter_ids") or []

        consumer = Consumer(
            kafka_consumer_config(kafka, f"skyportal-broker-{broker.id}")
        )
        topics = kafka.get("topics") or []
        consumer.subscribe(topics)
        log(f"babamul ingestion (broker {broker.id}): subscribed to {topics}")

        count = 0
        try:
            while not (stop is not None and stop.is_set()):
                # poll is blocking; offload so one event loop can host several brokers.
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
                candid = record.get("candid") or (record.get("candidate") or {}).get(
                    "candid"
                )
                try:
                    async with async_plain_session_factory() as session:
                        user = await session.scalar(sa.select(User).where(User.id == 1))
                        await save_object_as_candidate(
                            record,
                            survey,
                            session,
                            user,
                            filter_ids,
                            passing_alert_id=candid,
                        )
                except Exception as e:
                    log(f"Error ingesting alert {record.get('objectId')}: {e}")
                count += 1
                if max_messages is not None and count >= max_messages:
                    break
        finally:
            consumer.close()
        log(f"babamul ingestion (broker {broker.id}): consumed {count} alerts")
        return count
