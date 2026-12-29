import asyncio
from datetime import timedelta

import numpy as np
from astropy import time as ap_time

from baselayer.app.env import load_env

from .across import (
    DEFAULT_MIN_VIS,
    across_datetime,
    campaign_window,
    earliest_open_window,
)

_, cfg = load_env()

# Ground visibility (astroplan): source below the airmass limit at night,
# matching the airmass/hours-below panels so the two agree.
GROUND_MAX_AIRMASS = float(cfg.get("misc.hours_below_airmass_threshold", 2.9) or 2.9)
GROUND_STEP_MINUTES = 10


def ground_site(telescope):
    if (
        telescope is not None
        and telescope.fixed_location
        and telescope.lat is not None
        and telescope.lon is not None
    ):
        return {
            "id": telescope.id,
            "lat": telescope.lat,
            "lon": telescope.lon,
            "elevation": telescope.elevation,
        }
    return None


def observability_inputs(instrument):
    if instrument.across_id:
        return {"across_id": instrument.across_id}
    if site := ground_site(instrument.telescope):
        return {"ground_site": site}
    return None


def ground_visibility_windows(telescopes, ra, dec, begin, end, max_airmass=None):
    """Compute fixed-site night and airmass windows on a time grid."""
    import astropy.units as u
    from astroplan import (
        AirmassConstraint,
        AtNightConstraint,
        FixedTarget,
        Observer,
        is_event_observable,
    )
    from astropy.coordinates import SkyCoord

    target = FixedTarget(coord=SkyCoord(ra * u.deg, dec * u.deg))
    minutes = (end - begin).total_seconds() / 60
    offsets = np.append(np.arange(0, minutes, GROUND_STEP_MINUTES), minutes)
    times = ap_time.Time(begin) + offsets * u.min
    grid = [t.replace(tzinfo=None) for t in times.datetime]
    # Airmass below the site limit while the Sun is down, matching the airmass
    # panels (AtNightConstraint default: Sun below the horizon).
    constraints = [
        AirmassConstraint(
            max=min(GROUND_MAX_AIRMASS, max_airmass)
            if max_airmass
            else GROUND_MAX_AIRMASS
        ),
        AtNightConstraint(),
    ]

    out = {}
    for tel in telescopes:
        try:
            observer = Observer(
                longitude=tel["lon"] * u.deg,
                latitude=tel["lat"] * u.deg,
                elevation=(tel["elevation"] or 0.0) * u.m,
            )
            mask = is_event_observable(constraints, observer, target, times=times)[0]
            windows = []
            run_start = None
            for i, ok in enumerate(mask):
                if ok and run_start is None:
                    run_start = grid[i]
                elif not ok and run_start is not None:
                    run_end = grid[i - 1]
                    windows.append((run_start, run_end))
                    run_start = None
            if run_start is not None:
                windows.append((run_start, grid[-1]))
            out[tel["id"]] = {
                "windows": [
                    {
                        "begin": b.isoformat(),
                        "end": e.isoformat(),
                        "duration_hr": (e - b).total_seconds() / 3600.0,
                        "start_reason": "Airmass/night",
                        "end_reason": "Airmass/night",
                    }
                    for b, e in windows
                    if (e - b).total_seconds() >= DEFAULT_MIN_VIS
                ],
                "error": None,
            }
        except Exception as e:
            out[tel["id"]] = {"windows": [], "error": str(e)}
    return out


def _twilight_constraint(twilight="nautical"):
    from astroplan import AtNightConstraint

    if twilight == "astronomical":
        return AtNightConstraint.twilight_astronomical()
    if twilight == "nautical":
        return AtNightConstraint.twilight_nautical()
    if twilight == "civil":
        return AtNightConstraint.twilight_civil()
    return AtNightConstraint()


def assess_ground_observability(
    site,
    ra,
    dec,
    start,
    *,
    window_hours=24.0,
    max_airmass=2.0,
    twilight="nautical",
    step_minutes=5,
):
    """Stage 1 fast point-target observability via astroplan (no MILP solver).

    Returns a dict with ``min_airmass``, ``observable_duration_minutes``,
    ``first_observable_hours``, ``galactic_latitude_deg``, and ``best_time_utc``.
    """
    import astropy.units as u
    from astroplan import Observer
    from astropy.coordinates import SkyCoord

    coord = SkyCoord(float(ra) * u.deg, float(dec) * u.deg, frame="icrs")
    b_gal = float(coord.galactic.b.deg)
    observer = Observer(
        longitude=float(site["lon"]) * u.deg,
        latitude=float(site["lat"]) * u.deg,
        elevation=float(site.get("elevation") or 0.0) * u.m,
    )

    total_minutes = float(window_hours) * 60.0
    offsets = np.arange(0.0, total_minutes + step_minutes * 0.5, float(step_minutes))
    times = ap_time.Time(start) + offsets * u.min

    sun_alt_deg = observer.sun_altaz(times).alt.deg
    twilight_limit = {
        "astronomical": -18.0,
        "nautical": -12.0,
        "civil": -6.0,
        "horizon": 0.0,
    }.get(twilight, -12.0)
    dark_mask = sun_alt_deg <= twilight_limit

    target_altaz = observer.altaz(times, coord)
    alt_deg = target_altaz.alt.deg
    secz = np.asarray(target_altaz.secz, dtype=float)
    valid_dark = dark_mask & (alt_deg > 0.0) & np.isfinite(secz) & (secz > 0.0)

    min_airmass = None
    best_time_utc = None
    if np.any(valid_dark):
        dark_indices = np.flatnonzero(valid_dark)
        best_idx = int(dark_indices[np.argmin(secz[dark_indices])])
        min_airmass = float(secz[best_idx])
        best_time_utc = times[best_idx].isot + "Z"

    obs_mask = valid_dark & (secz < float(max_airmass))
    first_obs_hr = None
    longest_run = 0
    current_run = 0
    for idx, ok in enumerate(obs_mask):
        if ok:
            if first_obs_hr is None:
                first_obs_hr = float(offsets[idx] / 60.0)
            current_run += 1
            if current_run > longest_run:
                longest_run = current_run
        else:
            current_run = 0

    return {
        "min_airmass": min_airmass,
        "best_time_utc": best_time_utc,
        "observable_duration_minutes": float(longest_run * step_minutes),
        "first_observable_hours": first_obs_hr,
        "galactic_latitude_deg": b_gal,
        "twilight": twilight,
        "source": "astroplan_stage1",
    }


def assess_skymap_observability(
    site,
    ra_deg,
    dec_deg,
    prob,
    pixel_area_deg2,
    start,
    *,
    window_hours=24.0,
    max_airmass=2.0,
    min_galactic_latitude_deg=10.0,
    twilight="nautical",
    step_minutes=15,
):
    """Stage 1 fast vectorized skymap observability (Omega_obs and P_obs) without a MILP solver."""
    import astropy.units as u
    from astroplan import Observer
    from astropy.coordinates import SkyCoord

    ra_arr = np.asarray(ra_deg, dtype=float)
    dec_arr = np.asarray(dec_deg, dtype=float)
    prob_arr = np.asarray(prob, dtype=float)
    area_arr = np.broadcast_to(np.asarray(pixel_area_deg2, dtype=float), prob_arr.shape)

    coords = SkyCoord(ra_arr * u.deg, dec_arr * u.deg, frame="icrs")
    gal_mask = np.abs(coords.galactic.b.deg) > float(min_galactic_latitude_deg)

    observer = Observer(
        longitude=float(site["lon"]) * u.deg,
        latitude=float(site["lat"]) * u.deg,
        elevation=float(site.get("elevation") or 0.0) * u.m,
    )
    total_minutes = float(window_hours) * 60.0
    offsets = np.arange(0.0, total_minutes + step_minutes * 0.5, float(step_minutes))
    times = ap_time.Time(start) + offsets * u.min

    twilight_limit = {
        "astronomical": -18.0,
        "nautical": -12.0,
        "civil": -6.0,
        "horizon": 0.0,
    }.get(twilight, -12.0)
    dark_times = times[observer.sun_altaz(times).alt.deg <= twilight_limit]

    ever_observable = np.zeros(len(prob_arr), dtype=bool)
    if len(dark_times) > 0:
        for t in dark_times:
            altaz = observer.altaz(t, coords)
            alt_ok = altaz.alt.deg > 0.0
            secz = np.asarray(altaz.secz, dtype=float)
            ever_observable |= alt_ok & np.isfinite(secz) & (secz < float(max_airmass))

    accessible = ever_observable & gal_mask
    observable_probability = float(np.sum(prob_arr[accessible]))

    # 90% credible region inside accessible sky (Omega_obs)
    order = np.argsort(prob_arr)[::-1]
    cum = np.cumsum(prob_arr[order])
    in_90 = np.zeros(len(prob_arr), dtype=bool)
    cutoff = int(np.searchsorted(cum, 0.9, side="right")) + 1
    in_90[order[: min(cutoff, len(order))]] = True
    observable_area_90_deg2 = float(np.sum(area_arr[in_90 & accessible]))

    return {
        "observable_probability": observable_probability,
        "observable_area_90_deg2": observable_area_90_deg2,
        "twilight": twilight,
        "source": "astroplan_stage1",
    }


def try_m4opt_visibility(
    mission, ra, dec, start, *, window_hours=24.0, max_airmass=2.0
):
    """Optional Stage 1 hook querying a remote M4OPT worker's /visibility route if available.

    Returns the parsed visibility dict on HTTP 200, or None to fall back cleanly to
    local ``assess_ground_observability``.
    """
    m4opt_cfg = cfg.get("app.m4opt") or {}
    if not m4opt_cfg.get("enabled") or m4opt_cfg.get("deployment") != "remote":
        return None
    endpoint = m4opt_cfg.get("endpoint")
    if not endpoint or not mission:
        return None
    try:
        import requests

        resp = requests.post(
            endpoint.rstrip("/") + "/visibility",
            json={
                "mission": mission,
                "ra_deg": float(ra),
                "dec_deg": float(dec),
                "start_utc": ap_time.Time(start).isot + "Z",
                "window_hours": float(window_hours),
                "max_airmass": float(max_airmass),
            },
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            data.setdefault("source", "m4opt_stage1")
            return data
    except Exception:
        return None
    return None


async def observability_window(
    inputs, ra, dec, start, end, duration_seconds, max_airmass=None
):
    if "across_id" in inputs:
        return await campaign_window(
            inputs["across_id"], ra, dec, start, end, duration_seconds
        )

    site = inputs["ground_site"]
    results = await asyncio.to_thread(
        ground_visibility_windows, [site], ra, dec, start, end, max_airmass
    )
    result = results[site["id"]]
    if result["error"] is not None:
        raise ValueError(result["error"])
    return earliest_open_window(
        [
            (across_datetime(w["begin"]), across_datetime(w["end"]))
            for w in result["windows"]
        ],
        [],
        across_datetime(start.isoformat()),
        across_datetime(end.isoformat()),
        timedelta(seconds=max(DEFAULT_MIN_VIS, duration_seconds)),
    )
