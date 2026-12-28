import functools
import hashlib

import numpy as np
import pandas as pd
import requests
from astropy.time import Time
from astropy.units import day, s
from tornado.ioloop import IOLoop

from baselayer.app.env import load_env
from baselayer.log import make_log

from . import MMAAPI

env, cfg = load_env()

log = make_log("facility_apis/rubin")

# Default public Rubin ObsLocTAP (IVOA Observation Locator TAP) service.
# Publishes the scheduler forecast and the record of executed visits; requires
# no authentication (see DMTN-263). Overridable per-allocation via
# altdata["endpoint"].
DEFAULT_OBSLOCTAP_URL = "https://usdf-rsp.slac.stanford.edu/obsloctap"

# Map an ObsLocTAP visit (bandpass given as em_min/em_max in meters) to an
# sncosmo LSST bandpass name using the band's effective wavelength (nm).
LSST_BAND_WAVELENGTHS_NM = {
    "lsstu": 368.0,
    "lsstg": 478.0,
    "lsstr": 622.0,
    "lssti": 754.0,
    "lsstz": 869.0,
    "lssty": 971.0,
}

# ObsLocTAP is a schedule/record: it carries no measured image depth. For the
# executed-observation ingestion (which requires a limiting magnitude) we fall
# back to the nominal LSST single-visit 5-sigma depths per band. These are
# design values, adequate for coverage/livetime bookkeeping, not photometry.
LSST_NOMINAL_M5 = {
    "lsstu": 23.9,
    "lsstg": 25.0,
    "lsstr": 24.7,
    "lssti": 24.0,
    "lsstz": 23.3,
    "lssty": 22.1,
}

# Each executed visit is a distinct pointing, so add_observations tiles a fresh
# InstrumentField per row. Tiling thousands at once holds one transaction past
# pgbouncer's idle_transaction_timeout; ingest in small chunks (fresh session
# each) so every field-creation transaction stays well under that bound.
_INGEST_CHUNK = 100
_OBSLOCTAP_ROW_LIMIT = 1000


def _visit_id(t_min, ra, dec, band):
    """Coordinate-based ID for legacy visits and records without an exposure ID."""
    key = f"{float(t_min):.8f}_{float(ra):.6f}_{float(dec):.6f}_{band}".encode()
    return int.from_bytes(hashlib.blake2b(key, digest_size=7).digest(), "big")


def _band_from_em(em_min, em_max):
    """Return the LSST sncosmo band name closest to a visit's central
    wavelength, given em_min/em_max in meters."""
    try:
        central_nm = 0.5 * (float(em_min) + float(em_max)) * 1e9
    except (TypeError, ValueError):
        return None
    return min(
        LSST_BAND_WAVELENGTHS_NM,
        key=lambda band: abs(LSST_BAND_WAVELENGTHS_NM[band] - central_nm),
    )


def fetch_obsloctap_schedule(endpoint, start_mjd, end_mjd):
    """Fetch ObsLocTAP visits between two MJDs.

    We page night-by-night (1-day MJD windows) and concatenate to bound each
    response size, mirroring ZTF's per-JD depot loop.

    Parameters
    ----------
    endpoint : str
        Base URL of the ObsLocTAP service (without trailing "/schedule").
    start_mjd, end_mjd : float
        Bounds of the requested window in MJD.

    Returns
    -------
    list of dict
        Raw ObsLocTAP obsplan records.
    """
    url = f"{endpoint.rstrip('/')}/schedule"
    records = []
    nights = np.arange(np.floor(start_mjd), np.ceil(end_mjd) + 1)
    for night in nights:
        try:
            r = requests.get(
                url,
                params={"start": float(night), "end": float(night) + 1},
                timeout=60,
            )
        except requests.RequestException as e:
            log(f"Error querying ObsLocTAP for MJD {night}: {e}")
            continue
        if r.status_code != 200:
            log(f"ObsLocTAP returned {r.status_code} for MJD {night}")
            continue
        try:
            night_records = r.json()
        except ValueError:
            log(f"Could not parse ObsLocTAP response for MJD {night}")
            continue
        if isinstance(night_records, list):
            records.extend(night_records)
    return records


def fetch_obsloctap_performed(endpoint, start_mjd, end_mjd):
    # /schedule's start and time window filters t_planning. time=0 lets us
    # query t_min directly, including exposures registered without a plan.
    url = f"{endpoint.rstrip('/')}/schedule"

    excluded_ids = set()

    def fetch(start, end):
        predicate = (
            f"execution_status = 'Performed' AND t_min >= {start} AND t_min < {end}"
        )
        for obs_id in sorted(excluded_ids):
            predicate += f" AND obs_id != '{obs_id}'"
        response = requests.get(
            url, params={"time": 0, "predicate": predicate}, timeout=60
        )
        response.raise_for_status()
        records = response.json()
        if not isinstance(records, list):
            raise ValueError("Expected a list of performed visits from Rubin ObsLocTAP")
        if len(records) < _OBSLOCTAP_ROW_LIMIT:
            return records

        # A single mislabelled exposure can fill a page at the same timestamp.
        # Exclude it only after finding conflicting pointings for that ID.
        pointings = {}
        ambiguous = set()
        for record in records:
            obs_id = str(record.get("obs_id"))
            if not obs_id.isascii() or not obs_id.isdecimal():
                continue
            pointing = (record["t_min"], record["s_ra"], record["s_dec"])
            previous = pointings.setdefault(obs_id, pointing)
            if previous != pointing:
                ambiguous.add(obs_id)
        if ambiguous - excluded_ids:
            excluded_ids.update(ambiguous)
            return fetch(start, end)

        midpoint = (start + end) / 2
        if not start < midpoint < end:
            raise ValueError(
                f"Rubin ObsLocTAP saturated the row limit near MJD {start}"
            )
        return fetch(start, midpoint) + fetch(midpoint, end)

    records = []
    for start in np.arange(start_mjd, end_mjd, 1):
        records.extend(fetch(float(start), min(float(start) + 1, end_mjd)))
    if excluded_ids:
        log(
            f"Skipped {len(excluded_ids)} ambiguous Rubin exposure IDs in saturated pages"
        )
    return [r for r in records if str(r.get("obs_id")) not in excluded_ids]


def _visits_to_dataframe(records, statuses, *, performed=False):
    """Filter ObsLocTAP records by execution status and normalize the columns
    both ingestion helpers share (position, time, band, exposure)."""
    rows = []
    for rec in records:
        if rec.get("execution_status") not in statuses:
            continue
        t_min = rec.get("t_min")
        if t_min is None:
            continue
        band = _band_from_em(rec.get("em_min"), rec.get("em_max"))
        exposure_time = rec.get("t_exptime")
        if performed and rec.get("t_planning") == 0 and rec.get("t_max") is not None:
            # Direct ConsDB exposures report the interval in days.
            exposure_time = ((float(rec["t_max"]) - float(t_min)) * day).to_value(s)
        rows.append(
            {
                "RA": rec.get("s_ra"),
                "Dec": rec.get("s_dec"),
                "t_min": float(t_min),
                "t_max": rec.get("t_max"),
                "exposure_time": exposure_time,
                "filter": band,
                "target_name": rec.get("target_name") or None,
            }
        )
        if performed:
            rows[-1]["obs_id"] = rec.get("obs_id")
    return pd.DataFrame(rows)


def fetch_rubin_executed(instrument_id, endpoint, start_mjd, end_mjd):
    """Fetch executed (Performed) Rubin visits and commit them as
    ExecutedObservations."""
    records = fetch_obsloctap_performed(endpoint, start_mjd, end_mjd)
    df = _visits_to_dataframe(records, statuses={"Performed"}, performed=True)
    if df.empty:
        log(
            f"No performed Rubin observations for instrument {instrument_id} "
            f"between MJD {start_mjd} and {end_mjd}"
        )
        return

    df = df.loc[(df["t_min"] >= start_mjd) & (df["t_min"] < end_mjd)].copy()
    if df.empty:
        return

    df["legacy_observation_id"] = df.apply(
        lambda r: _visit_id(r["t_min"], r["RA"], r["Dec"], r["filter"]), axis=1
    )
    # Rubin can mark several different pointings with the same exposure ID.
    # Import only those exposure IDs for which the feed agrees on a pointing.
    reported_ids = df["obs_id"].astype("string")
    numeric_ids = reported_ids.str.fullmatch(r"[0-9]{13}", na=False)
    pointings_per_exposure = (
        df.loc[numeric_ids].groupby("obs_id")["legacy_observation_id"].nunique()
    )
    ambiguous_ids = pointings_per_exposure[pointings_per_exposure > 1].index
    if len(ambiguous_ids):
        log(
            f"Skipping {len(ambiguous_ids)} ambiguous Rubin exposure IDs for instrument {instrument_id}"
        )

    df["observation_id"] = df["legacy_observation_id"]
    df.loc[numeric_ids, "observation_id"] = reported_ids[numeric_ids].astype("int64")
    df = df.loc[~df["obs_id"].isin(ambiguous_ids)].drop_duplicates(
        subset="observation_id"
    )
    if df.empty:
        return
    df["obstime"] = Time(df["t_min"].to_numpy(), format="mjd").jd
    df["limmag"] = df["filter"].map(LSST_NOMINAL_M5).fillna(0.0)
    df["processed_fraction"] = 1.0
    df = df.drop(columns=["t_min", "t_max", "obs_id"])

    from baselayer.app.models import DBSession
    from skyportal.handlers.api.observation import add_observations

    # This runs in a run_in_executor thread, which doesn't inherit the request's
    # session context; the shared default-scope DBSession may carry a stale
    # (pgbouncer-killed) connection from a prior run. Drop it before we start and
    # after each chunk so no idle-in-transaction connection is reused or lingers
    # past pgbouncer's 300s idle_transaction_timeout.
    DBSession.remove()
    for start in range(0, len(df), _INGEST_CHUNK):
        chunk = df.iloc[start : start + _INGEST_CHUNK].reset_index(drop=True)
        try:
            add_observations(instrument_id, chunk, atomic=True)
        finally:
            DBSession.remove()
    log(
        f"Processed {len(df)} distinct performed Rubin visits for instrument {instrument_id}"
    )


def fetch_rubin_queued(instrument_id, endpoint, start_date, end_date):
    """Fetch planned (Scheduled) Rubin visits and commit them as
    QueuedObservations."""
    start_mjd = Time(start_date, format="datetime").mjd
    end_mjd = Time(end_date, format="datetime").mjd
    records = fetch_obsloctap_schedule(endpoint, start_mjd, end_mjd)
    df = _visits_to_dataframe(records, statuses={"Scheduled", "Planned"})
    if df.empty:
        log(f"No queued Rubin observations for instrument {instrument_id}")
        return []

    # Keep only visits whose planned start falls in the requested window, and
    # drop records repeated across paged night windows.
    df = df[(df["t_min"] >= start_mjd) & (df["t_min"] <= end_mjd)]
    df = df.drop_duplicates(subset=["RA", "Dec", "t_min", "filter"])
    if df.empty:
        return []

    obstimes = Time(df["t_min"].to_numpy(), format="mjd")
    tmax = df["t_max"].where(df["t_max"].notna(), df["t_min"])
    validity_end = Time(tmax.to_numpy(dtype=float), format="mjd")

    df["instrument_id"] = instrument_id
    df["obstime"] = obstimes.datetime
    df["validity_window_start"] = obstimes.datetime
    df["validity_window_end"] = validity_end.datetime
    # One queue per UTC night, e.g. "Rubin 2026-07-24".
    df["queue_name"] = [f"Rubin {t.datetime.date().isoformat()}" for t in obstimes]
    df = df.drop(columns=["t_min", "t_max"])

    from skyportal.handlers.api.observation import add_queued_observations

    add_queued_observations(instrument_id, df)
    return sorted(set(df["queue_name"]))


class RUBINMMAAPI(MMAAPI):
    """Interface to Rubin planned/executed observations via ObsLocTAP.

    Unlike broker APIs that submit to a remote queue, this pulls the public
    Rubin schedule: ``queued`` ingests the scheduler forecast (planned visits)
    and ``retrieve`` ingests the record of executed (performed) visits. Both
    are anonymous — no allocation token is required.
    """

    @staticmethod
    async def retrieve(allocation, start_date, end_date):
        """Retrieve executed (performed) observations from Rubin ObsLocTAP.

        Parameters
        ----------
        allocation : skyportal.models.Allocation
            The allocation for the Rubin/LSST instrument.
        start_date : datetime.datetime
            Minimum observation time.
        end_date : datetime.datetime
            Maximum observation time.
        """
        altdata = allocation.altdata or {}
        endpoint = altdata.get("endpoint", DEFAULT_OBSLOCTAP_URL)

        start_mjd = Time(start_date, format="datetime").mjd
        end_mjd = Time(end_date, format="datetime").mjd
        if start_mjd > end_mjd:
            raise ValueError("start_date must be before end_date.")

        fetch_obs = functools.partial(
            fetch_rubin_executed,
            allocation.instrument.id,
            endpoint,
            start_mjd,
            end_mjd,
        )
        loop = IOLoop.current()

        async def ingest():
            try:
                await loop.run_in_executor(None, fetch_obs)
            except Exception as exc:
                log(f"Rubin ingestion failed for MJD {start_mjd} to {end_mjd}: {exc}")
                raise

        loop.spawn_callback(ingest)

    @staticmethod
    async def queued(allocation, start_date=None, end_date=None, queues_only=False):
        """Retrieve planned (scheduled) observations from Rubin ObsLocTAP.

        Parameters
        ----------
        allocation : skyportal.models.Allocation
            The allocation for the Rubin/LSST instrument.
        start_date : datetime.datetime
            Minimum planned observation time.
        end_date : datetime.datetime
            Maximum planned observation time.
        queues_only : bool
            If True, return queue names without committing observations.
        """
        altdata = allocation.altdata or {}
        endpoint = altdata.get("endpoint", DEFAULT_OBSLOCTAP_URL)

        if start_date is None or end_date is None:
            raise ValueError("start_date and end_date are required.")

        if queues_only:
            # Peek at the current forecast to enumerate nightly queue names
            # without committing observations.
            start_mjd = Time(start_date, format="datetime").mjd
            end_mjd = Time(end_date, format="datetime").mjd
            records = fetch_obsloctap_schedule(endpoint, start_mjd, end_mjd)
            df = _visits_to_dataframe(records, statuses={"Scheduled", "Planned"})
            if df.empty:
                return []
            obstimes = Time(df["t_min"].to_numpy(), format="mjd")
            return sorted({f"Rubin {t.datetime.date().isoformat()}" for t in obstimes})

        fetch_obs = functools.partial(
            fetch_rubin_queued,
            allocation.instrument.id,
            endpoint,
            start_date,
            end_date,
        )
        IOLoop.current().run_in_executor(None, fetch_obs)
        return []

    form_json_schema_altdata = {
        "type": "object",
        "properties": {
            "endpoint": {
                "type": "string",
                "title": "ObsLocTAP base URL",
                "default": DEFAULT_OBSLOCTAP_URL,
            },
        },
    }

    def custom_json_schema(instrument, user, **kwargs):
        form_json_schema = MMAAPI.custom_json_schema(instrument, user, **kwargs)
        form_json_schema["properties"]["filters"]["default"] = "lsstg,lsstr,lssti"
        form_json_schema["properties"]["exposure_time"]["default"] = 30

        scheduler = form_json_schema.get("dependencies", {}).get("scheduler")
        if scheduler is not None:
            branches = {
                branch["properties"]["scheduler"]["enum"][0]: branch["properties"]
                for branch in scheduler["oneOf"]
            }
            m4opt_branch = branches.get("m4opt")
            if m4opt_branch is not None:
                m4opt_branch["visits"]["default"] = 3
                m4opt_branch["minimum_time_difference"]["default"] = 30.0
                m4opt_branch["max_dec"]["default"] = 30.0
                m4opt_branch["max_area"]["default"] = 1500.0
                if "maximum_airmass" in m4opt_branch:
                    m4opt_branch["maximum_airmass"]["default"] = 2.0

        return form_json_schema
