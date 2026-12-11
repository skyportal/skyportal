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
