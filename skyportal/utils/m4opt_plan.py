"""Observation plans from M4OPT, as an alternative to gwemopt.

M4OPT schedules by solving a MILP rather than greedily, and needs a solver
(SCIP, Gurobi or CPLEX) that SkyPortal does not depend on. It is therefore run
as a subprocess against its own environment rather than imported, which also
keeps a solver that hangs or dies out of the app process.
"""

__all__ = [
    "M4OPTError",
    "generate_m4opt_plan",
    "largest_feasible_schedule",
    "m4opt_enabled",
    "observation_count",
    "read_schedule",
    "restrict_skymap",
    "mission_for",
    "publish_plan",
    "run_m4opt",
    "schedule_rows",
    "supports_mission_settings",
    "supports_ztf_settings",
]

import base64
import os
import subprocess
import tempfile
from pathlib import Path

import astropy.units as u
import ligo.skymap.io
import numpy as np
from astropy.coordinates import ICRS, SkyCoord
from astropy.table import QTable
from astropy.time import Time
from astropy_healpix import HEALPix
from ligo.skymap.bayestar import derasterize, rasterize
from ligo.skymap.postprocess.util import find_greedy_credible_levels

from baselayer.app.env import load_env
from baselayer.log import make_log

_, cfg = load_env()
log = make_log("m4opt")


class M4OPTError(Exception):
    """M4OPT could not produce a schedule."""


def _config():
    return cfg.get("app.m4opt") or {}


def m4opt_enabled():
    return bool(_config().get("enabled"))


def mission_for(instrument_name):
    """The M4OPT mission modelling this instrument, or None if unmapped.

    M4OPT models a specific telescope (its field of regard, optics and sky
    grid), so an instrument it has no mission for cannot be scheduled with it.
    """
    missions = _config().get("missions") or {}
    return missions.get(instrument_name)


def supports_mission_settings(mission):
    return mission in {"ztf", "rubin"} and _config().get("deployment") == "remote"


def supports_ztf_settings(mission):
    return mission == "ztf" and _config().get("deployment") == "remote"


def eligible_ztf_field_ids(fields, payload, bandpasses):
    primary = payload.get("use_primary")
    secondary = payload.get("use_secondary")
    references = payload.get("use_references")
    selected = set(payload.get("field_ids") or [])
    if not (primary or secondary or references or selected):
        return None
    if primary and secondary:
        raise M4OPTError("Choose only one ZTF grid or leave both grid filters off.")
    required_bands = set(bandpasses[: int(payload.get("visits") or 2)])
    if references and not required_bands:
        raise M4OPTError("Select filters to require ZTF reference images.")

    # Match gwemopt's ZTF grid cutoffs using native field IDs.
    eligible = sorted(
        {
            field.field_id
            for field in fields
            if (not primary or field.field_id <= 880)
            and (not secondary or field.field_id >= 1000)
            and (not selected or field.field_id in selected)
            and (
                not references or required_bands.issubset(field.reference_filters or [])
            )
        }
    )
    if not eligible:
        raise M4OPTError(
            "No ZTF fields match the requested field and reference selection."
        )
    return eligible


def write_skymap(skymap, path, event_time):
    """Write a sky map as the multi-order FITS file M4OPT reads.

    M4OPT takes the trigger time from the sky map's `gps_time` header rather
    than from an argument, so it has to be written even though SkyPortal knows
    it independently.
    """
    ligo.skymap.io.write_sky_map(str(path), skymap, moc=True, gps_time=event_time.gps)
    return path


def restrict_skymap(
    skymap,
    nside,
    integrated_probability=None,
    galactic_latitude=None,
    max_dec=None,
    max_area=None,
):
    """Zero probability outside the requested region before scheduling.

    The area cap comes last, so it keeps the most probable pixels that the
    declination, Galactic-plane and credible-level cuts leave. It does not
    know what the telescope can observe: a remote worker applies it instead.
    """
    credible_cut = integrated_probability is not None and integrated_probability < 100
    dec_cut = max_dec is not None
    area_cut = max_area is not None
    if not (credible_cut or galactic_latitude or dec_cut or area_cut):
        return skymap

    hpx = HEALPix(nside, order="nested", frame=ICRS())
    flat = rasterize(skymap, hpx.level)
    keep = np.ones(len(flat), dtype=bool)
    if galactic_latitude or dec_cut:
        coords = hpx.healpix_to_skycoord(np.arange(hpx.npix))
        if dec_cut:
            keep &= coords.dec.deg <= max_dec
        if galactic_latitude:
            keep &= np.abs(coords.galactic.b.deg) > galactic_latitude
    if credible_cut:
        levels = find_greedy_credible_levels(np.asarray(flat["PROB"]))
        keep &= levels <= integrated_probability / 100
    if area_cut:
        pixel_area_deg2 = hpx.pixel_area.to_value(u.deg**2)
        max_pixels = max(0, int(max_area / pixel_area_deg2))
        prob = np.asarray(flat["PROB"])
        eligible = np.flatnonzero(keep & (prob > 0))
        if len(eligible) > max_pixels:
            order = np.argsort(prob[eligible])[::-1]
            top = eligible[order[:max_pixels]]
            area_keep = np.zeros(len(flat), dtype=bool)
            area_keep[top] = True
            keep &= area_keep
    flat["PROB"][~keep] = 0
    return derasterize(flat)


# M4OPT must observe every field it is given, so an over-large field count is
# infeasible rather than slow. Searching below it costs one worker round trip
# per step, which bounds how far the search is worth taking.
MAX_FIELD_SEARCH_STEPS = 8


def observation_count(table):
    """Number of exposures in a schedule, ignoring slews and other actions."""
    if len(table) == 0:
        return 0
    if "action" not in table.colnames:
        return len(table)
    return int(np.count_nonzero(table["action"] == "observe"))


def largest_feasible_schedule(attempt, max_fields):
    """Schedule the most probable fields that M4OPT can actually fit.

    M4OPT has to observe every field it is given for all of its visits, so
    asking for more than the observing window holds makes the model infeasible
    and the schedule comes back empty. Requiring more fields only ever adds
    constraints, so feasibility is monotonic and the largest value that still
    schedules can be found by bisection. Returns None if even a single field
    cannot be observed, which means the window itself is empty rather than
    over-subscribed.
    """
    table = attempt(max_fields)
    if observation_count(table):
        return table

    best = None
    low, high = 1, max_fields - 1
    for _ in range(MAX_FIELD_SEARCH_STEPS):
        if low > high:
            break
        middle = (low + high) // 2
        table = attempt(middle)
        if observation_count(table):
            best = table
            low = middle + 1
        else:
            high = middle - 1
    return best


def run_m4opt(
    skymap,
    mission,
    *,
    start_time,
    end_time,
    event_time,
    bandpasses=(),
    visits=None,
    exposure_time=None,
    cadence_seconds=None,
    max_fields=None,
    integrated_probability=None,
    galactic_latitude=None,
    max_dec=None,
    max_area=None,
    maximum_airmass=None,
    allowed_field_ids=None,
    missing_quadrants=None,
    fields=None,
    workdir=None,
):
    """Run `m4opt schedule` and return the schedule table it wrote.

    Times are absolute; M4OPT works relative to the event, so the window is
    passed as a delay from the trigger plus a deadline. `max_fields` is an
    upper bound: fewer are scheduled when the window cannot hold that many.
    """
    config = _config()
    ztf_only_settings = {
        key: value
        for key, value in {
            "allowed_field_ids": allowed_field_ids,
            "missing_quadrants": missing_quadrants or None,
        }.items()
        if value is not None
    }
    if ztf_only_settings and not supports_ztf_settings(mission):
        raise M4OPTError("ZTF field settings require a remote ZTF worker.")
    worker_settings = supports_mission_settings(mission)
    mission_settings = {
        **ztf_only_settings,
        **{
            key: value
            for key, value in {
                "maximum_airmass": maximum_airmass,
                "max_dec_deg": float(max_dec)
                if max_dec is not None and worker_settings
                else None,
                "max_area_deg2": float(max_area)
                if max_area is not None and worker_settings
                else None,
                "fields": [
                    [field.field_id, float(field.ra), float(field.dec)]
                    for field in fields
                ]
                if fields and worker_settings and mission != "ztf"
                else None,
            }.items()
            if value is not None
        },
    }
    if mission_settings and not worker_settings:
        raise M4OPTError(
            "Mission airmass and field settings require a remote ZTF or Rubin worker."
        )
    delay = (start_time - event_time).to(u.s)
    deadline = (end_time - event_time).to(u.s)
    if deadline <= delay:
        raise M4OPTError("The observing window ends before it starts.")

    requested_fields = int(max_fields or config.get("max_fields", 50))
    skymap = restrict_skymap(
        skymap,
        config.get("nside", 128),
        integrated_probability,
        galactic_latitude,
        max_dec=max_dec,
        max_area=None if worker_settings else max_area,
    )

    with tempfile.TemporaryDirectory(dir=workdir) as tmp:
        skymap_path = write_skymap(
            skymap, Path(tmp) / "skymap.multiorder.fits", event_time
        )

        def attempt(n_fields):
            schedule_path = Path(tmp) / f"schedule-{n_fields}.ecsv"

            command = [
                config.get("executable") or "m4opt",
                "schedule",
                str(skymap_path),
                str(schedule_path),
                f"--mission={mission}",
                f"--delay={delay.value}s",
                f"--deadline={deadline.value}s",
                f"--nside={config.get('nside', 128)}",
                f"--timelimit={config.get('timelimit', 300)}s",
                f"--max-fields={n_fields}",
            ]
            # Repeat the option rather than joining: M4OPT cycles visits through
            # the list and groups them into single-bandpass blocks.
            command.extend(f"--bandpass={bandpass}" for bandpass in bandpasses)
            if visits:
                command.append(f"--visits={int(visits)}")
            if cadence_seconds is not None:
                command.append(f"--cadence={float(cadence_seconds)}s")
            if exposure_time:
                # A fixed exposure means the adaptive path is off, where M4OPT's
                # open-source solver is weakest.
                command.append(f"--exptime-min={float(exposure_time)}s")
                command.append(f"--exptime-max={float(exposure_time)}s")
                command.append("--no-appmag-dist")
            command.extend(config.get("extra_args") or [])

            deployment = config.get("deployment", "local")
            if deployment == "remote":
                endpoint = config.get("endpoint")
                if not endpoint:
                    raise M4OPTError("M4OPT remote deployment requires an endpoint.")
                import requests

                request = {
                    "skymap": base64.b64encode(skymap_path.read_bytes()).decode(
                        "ascii"
                    ),
                    "mission": mission,
                    "delay_seconds": float(delay.to_value(u.s)),
                    "deadline_seconds": float(deadline.to_value(u.s)),
                    "nside": int(config.get("nside", 128)),
                    "timelimit_seconds": int(config.get("timelimit", 300)),
                    "max_fields": n_fields,
                    "bandpasses": list(bandpasses),
                    "visits": int(visits) if visits else None,
                    "exposure_time": float(exposure_time) if exposure_time else None,
                    **(
                        {"cadence_seconds": float(cadence_seconds)}
                        if cadence_seconds is not None
                        else {}
                    ),
                    "extra_args": config.get("extra_args") or [],
                    "timeout_seconds": int(config.get("subprocess_timeout", 3600)),
                    **mission_settings,
                }
                try:
                    response = requests.post(
                        endpoint.rstrip("/") + "/schedule",
                        json=request,
                        timeout=config.get("subprocess_timeout", 3600) + 30,
                    )
                    response.raise_for_status()
                    response_data = response.json()
                    if mission_settings and not mission_settings.keys() <= set(
                        response_data.get("applied_settings") or []
                    ):
                        raise M4OPTError(
                            "The M4OPT worker did not apply the requested mission "
                            "settings. Check the deployed worker image."
                        )
                    schedule_path.write_bytes(
                        base64.b64decode(response_data["schedule"], validate=True)
                    )
                except (requests.RequestException, KeyError, ValueError) as e:
                    failed = getattr(e, "response", None)
                    detail = f": {failed.text[-2000:]}" if failed is not None else ""
                    # A worker that answers but has no /schedule is an image built
                    # before that route existed; it serves /solve alone, which takes
                    # a linear model rather than a sky map, so the plan never runs.
                    if failed is not None and failed.status_code == 404:
                        raise M4OPTError(
                            f"M4OPT worker at {endpoint} has no /schedule route, so it "
                            "cannot build an observation plan. Check GET /healthz and "
                            f"the deployed image digest{detail}"
                        ) from e
                    raise M4OPTError(f"M4OPT worker request failed{detail}") from e
                return read_schedule(schedule_path)
            if deployment != "local":
                raise M4OPTError("M4OPT deployment must be either 'local' or 'remote'.")

            env = None
            if solver := config.get("solver"):
                # Explicit, so an incidentally-installed solver cannot take over.
                env = {**os.environ, "M4OPT_SOLVER": str(solver)}

            log(f"Running: {' '.join(command)}")
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=config.get("subprocess_timeout", 3600),
                    env=env,
                )
            except FileNotFoundError as e:
                raise M4OPTError(f"M4OPT executable not found: {e}") from e
            except subprocess.TimeoutExpired as e:
                raise M4OPTError("M4OPT timed out before writing a schedule.") from e

            if result.returncode != 0:
                raise M4OPTError(
                    f"M4OPT exited {result.returncode}: {result.stderr.strip()[-2000:]}"
                )
            if not schedule_path.exists():
                raise M4OPTError("M4OPT reported success but wrote no schedule.")
            return read_schedule(schedule_path)

        def logged_attempt(n_fields):
            table = attempt(n_fields)
            log(
                f"M4OPT scheduled {observation_count(table)} observations "
                f"for {n_fields} fields"
            )
            return table

        table = largest_feasible_schedule(logged_attempt, requested_fields)
        if table is None:
            raise M4OPTError(
                "M4OPT could not observe even one field: the localization is "
                "likely outside the field of regard for the whole window, "
                f"{start_time.iso} to {end_time.iso}."
            )
        # Otherwise these are rows of M4OPT's own grid, not our field IDs.
        if (
            mission != "ztf"
            and "fields" not in mission_settings
            and "field_id" in table.colnames
        ):
            table.remove_column("field_id")
        return table


def _bandpass(row, table):
    """The band of one observation, or "" for a schedule with no bands."""
    if "bandpass" not in table.colnames:
        return ""
    value = row["bandpass"]
    return "" if value is np.ma.masked else str(value)


def read_schedule(path):
    """Read a schedule M4OPT wrote.

    QTable, not Table: durations have to come back as quantities, or converting
    them to seconds meets a dimensionless float instead.
    """
    return QTable.read(path, format="ascii.ecsv")


def schedule_rows(table, fields, *, separation=None):
    """Pair each observation in an M4OPT schedule with the field it points at.

    Yields `(field, obstime, exposure_time, bandpass)`. A schedule made on the
    instrument's own fields reports the number SkyPortal stores and so joins
    exactly. One made on a grid that M4OPT generates reports none, and falls
    back to matching on position.
    """
    observations = table[table["action"] == "observe"]
    if len(observations) == 0:
        return

    if "field_id" in table.colnames:
        # Not field_index + 1: ZTF's identifiers have gaps, so the grid row and
        # the identifier disagree over most of the sky.
        by_field_id = {int(field.field_id): field for field in fields}
        for row in observations:
            field = by_field_id.get(int(row["field_id"]))
            if field is None:
                log(f"Instrument has no field {row['field_id']}; dropping it.")
                continue
            yield (
                field,
                Time(row["start_time"]).datetime,
                float(u.Quantity(row["duration"]).to_value(u.s)),
                _bandpass(row, table),
            )
        return

    if separation is None:
        separation = float(_config().get("match_separation_deg", 1.0))
    field_coords = SkyCoord(
        [field.ra for field in fields] * u.deg,
        [field.dec for field in fields] * u.deg,
    )
    targets = SkyCoord(observations["target_coord"])
    index, offset, _ = targets.match_to_catalog_sky(field_coords)

    for row, field_index, sep in zip(observations, np.atleast_1d(index), offset):
        if sep.to_value(u.deg) > separation:
            log(
                f"No field within {separation} deg of {row['target_coord']}; "
                "dropping that exposure."
            )
            continue
        yield (
            fields[int(field_index)],
            Time(row["start_time"]).datetime,
            float(u.Quantity(row["duration"]).to_value(u.s)),
            _bandpass(row, table),
        )


def publish_plan(session, plans, requests):
    """Recompute the plan statistics and tell the front end, as gwemopt does.

    Imported here rather than at module scope: observation_plan imports this
    module back, so importing it eagerly closes a cycle.
    """
    from baselayer.app.flow import Flow

    from .observation_plan import generate_observation_plan_statistics

    generate_observation_plan_statistics(
        [plan.id for plan in plans], [request.id for request in requests], session
    )
    Flow().push(
        "*",
        "skyportal/REFRESH_GCNEVENT_OBSERVATION_PLAN_REQUESTS",
        payload={"gcnEvent_dateobs": requests[0].gcnevent.dateobs},
    )


def generate_m4opt_plan(session, plans, requests):
    """Fill in observation plans with M4OPT and mark them complete.

    Mirrors the tail of `generate_plan`: same PlannedObservation rows, same
    statistics and refresh, so the rest of SkyPortal cannot tell which
    scheduler produced a plan.
    """
    import sqlalchemy as sa

    from ..models import InstrumentField, PlannedObservation
    from .observation_plan import get_missing_quadrants

    ids = ",".join(str(plan.id) for plan in plans)
    try:
        # A solve takes minutes, and Postgres closes a transaction left idle
        # that long, so read everything the solve needs and commit before
        # starting it. Objects must survive that commit with their values, or
        # the reload would open the very transaction this avoids.
        session.expire_on_commit = False
        jobs = []
        for plan, request in zip(plans, requests):
            instrument = request.instrument
            mission = mission_for(instrument.name)
            if mission is None:
                raise M4OPTError(
                    f"M4OPT has no mission configured for {instrument.name}."
                )

            fields = (
                session.scalars(
                    sa.select(InstrumentField).where(
                        InstrumentField.instrument_id == instrument.id
                    )
                )
                .unique()
                .all()
            )
            if not fields:
                raise M4OPTError(f"{instrument.name} has no fields to schedule.")

            # The sky map is built from deferred columns, so read it now: a
            # lazy load during the solve would reopen the transaction this
            # commit exists to close.
            localization = request.localization
            localization.table

            jobs.append(
                {
                    "plan": plan,
                    "instrument": instrument,
                    "mission": mission,
                    "payload": request.payload or {},
                    "dateobs": request.gcnevent.dateobs,
                    "localization": localization,
                    "fields": fields,
                    "missing_quadrants": get_missing_quadrants(instrument),
                    "overhead": (instrument.configuration_data or {}).get(
                        "overhead_per_exposure", 0.0
                    ),
                }
            )
        session.commit()

        for job in jobs:
            payload = job["payload"]
            bandpasses = [
                band.strip()
                for band in (payload.get("filters") or "").split(",")
                if band.strip()
            ]
            ztf_settings = supports_ztf_settings(job["mission"])
            allowed_field_ids = (
                eligible_ztf_field_ids(job["fields"], payload, bandpasses)
                if ztf_settings
                else None
            )
            minimum_time_difference = payload.get("minimum_time_difference")
            job["table"] = run_m4opt(
                job["localization"].table,
                job["mission"],
                start_time=Time(payload["start_date"], format="iso", scale="utc"),
                end_time=Time(payload["end_date"], format="iso", scale="utc"),
                event_time=Time(job["dateobs"], format="datetime", scale="utc"),
                bandpasses=bandpasses,
                visits=payload.get("visits"),
                max_fields=payload.get("max_fields"),
                exposure_time=payload.get("exposure_time"),
                cadence_seconds=(
                    float(minimum_time_difference) * 60.0
                    if minimum_time_difference is not None
                    else None
                ),
                integrated_probability=payload.get("integrated_probability"),
                galactic_latitude=payload.get("galactic_latitude", 10)
                if payload.get("galactic_plane")
                else None,
                max_dec=payload.get("max_dec"),
                max_area=payload.get("max_area"),
                maximum_airmass=payload.get("maximum_airmass"),
                allowed_field_ids=allowed_field_ids,
                missing_quadrants=job["missing_quadrants"] if ztf_settings else None,
                fields=job["fields"],
            )

        for job in jobs:
            plan = job["plan"]
            instrument = job["instrument"]
            payload = job["payload"]
            table, fields, overhead = job["table"], job["fields"], job["overhead"]
            planned = [
                PlannedObservation(
                    obstime=obstime,
                    dateobs=job["dateobs"],
                    field_id=field.id,
                    exposure_time=exposure_time,
                    weight=1.0,
                    filt=bandpass or (payload.get("filters") or "").split(",")[0],
                    instrument_id=instrument.id,
                    planned_observation_id=index,
                    observation_plan_id=plan.id,
                    overhead_per_exposure=overhead,
                )
                for index, (field, obstime, exposure_time, bandpass) in enumerate(
                    schedule_rows(table, fields)
                )
            ]
            if not planned:
                raise M4OPTError("M4OPT returned a schedule with no observations.")

            session.add_all(planned)
            plan.status = "complete"
            session.merge(plan)

        session.commit()
        log(f"Finished M4OPT plan(s) for ID(s): {ids}")

        publish_plan(session, plans, requests)
    except Exception as e:
        log(f"Failed to generate M4OPT plan(s) for ID(s): {ids}: {e}")
        session.rollback()
        for request in requests:
            request.status = f"failed: {e}"
            session.merge(request)
        for plan in plans:
            plan.status = "failed"
            session.merge(plan)
        session.commit()
