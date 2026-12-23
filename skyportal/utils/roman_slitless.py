"""Roman WFI slitless exposures at MAST, and the spectra roman-slitless extracts from them.

The extraction itself runs in osg-skyportal-plugin's roman_slitless service
(roman_slitless_bridge.py, roman_slitless_wrapper.py). Its callback bundle is
``{status, message, analysis: {results: {format, data}, plots, annotations}}``,
where ``results.data.spectra`` holds one /api/spectra body per element and visit.
"""

import io
import json
import re
import shlex
import subprocess
import tempfile
import warnings
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import requests
from astropy.time import Time

TAP_URL = "https://mast.stsci.edu/vo-tap/api/v0.1/caom/sync"
ELEMENTS = ("PRISM", "GRISM")

# A WFI detector footprint is about 0.13 deg on a side; its corners are 0.095 deg from its centre.
FOOTPRINT_RADIUS_DEG = 0.12
# Dithers within a visit are minutes to hours apart; repeat visits are days apart.
EPOCH_GAP_DAYS = 1.0
# The bridge's per-request limit: each full-width cutout holds 60-90 MB while it reduces.
MAX_FRAMES = 24

NO_COVERAGE = "No Roman WFI prism or grism exposure at MAST covers this position"
OBS_ID = r"r\d{19}_\d{4}_wfi\d{2}_(?:prism|grism)"
# The bridge's failure message lists "<obs_id>: <stage>: <reason>" joined by "; ".
FAILURE_REASON = re.compile(
    rf"({OBS_ID}): ((?:cutout|extract): .*?)(?=; {OBS_ID}: |$)", re.IGNORECASE
)
# MAST appends QUERY_STATUS=OVERFLOW to every answer, even a complete one; a
# result is cut short only when it holds MAXREC rows.
MAXREC = 1_000_000
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


class Truncated(ValueError):
    """A TAP answer that stopped at MAXREC rows."""


def caom_query(since_mjd):
    return (
        "SELECT obs_id, filters, t_min, t_exptime, s_ra, s_dec, s_region "
        "FROM dbo.ObsPointing WHERE obs_collection = 'ROMAN' "
        f"AND filters IN ({', '.join(repr(e) for e in ELEMENTS)}) "
        f"AND calib_level = 2 AND t_min > {since_mjd:.5f}"
    )


def recent_exposures(look_back_days, timeout=600):
    """L2 prism and grism exposures observed in the last ``look_back_days``."""
    since = Time(datetime.now(UTC)).mjd - look_back_days
    response = requests.post(
        TAP_URL,
        data={"LANG": "ADQL", "MAXREC": str(MAXREC), "QUERY": caom_query(since)},
        timeout=timeout,
    )
    response.raise_for_status()
    return parse_exposures(response.content)


def parse_exposures(votable, maxrec=MAXREC):
    """Exposure dicts from a CAOM TAP VOTable response."""
    from astropy.io.votable import parse

    with warnings.catch_warnings():
        # MAST's non-standard units warn on every parse.
        warnings.simplefilter("ignore")
        document = parse(io.BytesIO(votable), verify="ignore")
    for resource in document.resources:
        for info in resource.infos:
            if info.name == "QUERY_STATUS" and info.value == "ERROR":
                raise ValueError(f"MAST TAP query failed: {info.content}")
    table = document.get_first_table().to_table()
    if len(table) >= maxrec:
        raise Truncated(f"MAST TAP query truncated at {maxrec} rows")
    exposures = []
    for row in table:
        vertices = parse_polygon(str(row["s_region"]))
        if vertices is None or np.ma.is_masked(row["t_min"]):
            continue
        exptime = 0.0 if np.ma.is_masked(row["t_exptime"]) else float(row["t_exptime"])
        t_min = float(row["t_min"])
        exposures.append(
            {
                "obs_id": str(row["obs_id"]),
                "element": str(row["filters"]).upper(),
                "t_min": t_min,
                "exptime": exptime,
                "mjd": t_min + exptime / 2 / 86400,
                "ra": float(row["s_ra"]),
                "dec": float(row["s_dec"]),
                "vertices": vertices,
            }
        )
    return exposures


def parse_polygon(s_region):
    """Vertices (deg) of a CAOM 'POLYGON [ICRS] ra dec ...' region, or None."""
    if not s_region.strip().upper().startswith("POLYGON"):
        return None
    values = np.array(NUMBER.findall(s_region), dtype=float)
    if values.size < 6 or values.size % 2:
        return None
    return values.reshape(-1, 2)


def contains(vertices, ra, dec):
    """Point-in-polygon test in the tangent plane at (ra, dec)."""
    x = ((vertices[:, 0] - ra + 180) % 360 - 180) * np.cos(np.radians(dec))
    y = vertices[:, 1] - dec
    inside = False
    for i in range(len(x)):
        j = i - 1
        if (y[i] > 0) != (y[j] > 0) and x[i] - y[i] * (x[j] - x[i]) / (y[j] - y[i]) > 0:
            inside = not inside
    return inside


def excluded(exposure, mjd_ranges):
    return any(lo <= exposure["t_min"] <= hi for lo, hi in mjd_ranges or [])


def cone_groups(exposures, max_radius_deg=0.5):
    """Exposures grouped into cones (ra, dec, radius) that hold their whole footprints."""
    from astropy.coordinates import SkyCoord

    groups = {}
    for exposure in exposures:
        key = (
            round(exposure["dec"] / max_radius_deg),
            round(
                exposure["ra"] * np.cos(np.radians(exposure["dec"])) / max_radius_deg
            ),
        )
        groups.setdefault(key, []).append(exposure)
    cones = []
    for members in groups.values():
        centres = SkyCoord(
            [m["ra"] for m in members], [m["dec"] for m in members], unit="deg"
        )
        xyz = centres.cartesian.xyz.value.mean(axis=1)
        centre = SkyCoord(*xyz, representation_type="cartesian").spherical
        middle = SkyCoord(centre.lon, centre.lat)
        radius = float(middle.separation(centres).deg.max()) + FOOTPRINT_RADIUS_DEG
        cones.append((float(middle.ra.deg), float(middle.dec.deg), radius, members))
    return cones


def epochs(exposures):
    """Lists of exposures of one element, split where consecutive ones are over EPOCH_GAP_DAYS apart."""
    out = []
    for element in sorted({e["element"] for e in exposures}):
        current, last = [], None
        for exposure in sorted(
            (e for e in exposures if e["element"] == element), key=lambda e: e["mjd"]
        ):
            if current and exposure["mjd"] - last > EPOCH_GAP_DAYS:
                out.append(current)
                current = []
            current.append(exposure)
            last = exposure["mjd"]
        if current:
            out.append(current)
    return out


def analysis_parameters(obs_ids):
    elements = sorted({obs_id.rsplit("_", 1)[-1].upper() for obs_id in obs_ids})
    return {
        "obs_ids": ",".join(obs_ids),
        "elements": ",".join(elements),
        "max_frames": str(MAX_FRAMES),
    }


def run_command(command, obj, params, timeout):
    """Run the plugin wrapper on one source and return its callback bundle."""
    with tempfile.TemporaryDirectory(prefix="roman_slitless_") as work:
        Path(work, "inputs.json").write_text(
            json.dumps(
                {
                    "resource_id": obj["id"],
                    "obj": obj,
                    "analysis_parameters": params,
                }
            )
        )
        process = subprocess.run(
            shlex.split(command),
            cwd=work,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    # The wrapper prints the bundle as the last JSON line of stdout.
    for line in reversed(process.stdout.splitlines()):
        if line.startswith("{"):
            try:
                bundle = json.loads(line)
            except ValueError:
                continue
            if "status" in bundle:
                return bundle
    raise RuntimeError(
        f"no result (exit {process.returncode}): {process.stderr.strip()[-500:]}"
    )


def spectrum_obs_ids(spectrum):
    return [
        exposure["obs_id"]
        for exposure in (spectrum.get("altdata") or {}).get("exposures") or []
        if exposure.get("obs_id")
    ]


def stage_status(reason):
    """A failed MAST read is worth retrying; a frame the extraction refused is not."""
    return "retry" if reason.lower().startswith("cutout:") else "refused"


def results_data(analysis):
    """The bridge's summary from a callback's ``analysis`` dict."""
    data = ((analysis or {}).get("results") or {}).get("data") or {}
    return json.loads(data) if isinstance(data, str) else data


def outcomes(obs_ids, status, message, analysis):
    """What became of each requested exposure: obs_id -> (outcome, message, spectrum index).

    outcome is posted, refused, no_spectrum or retry.
    """
    message = message or ""
    found = {}
    if status == "success":
        results = results_data(analysis)
        for index, spectrum in enumerate(results.get("spectra") or []):
            for obs_id in spectrum_obs_ids(spectrum):
                found[obs_id] = ("posted", None, index)
        for obs_id, reason in (results.get("failed") or {}).items():
            found.setdefault(obs_id, (stage_status(reason), reason, None))
        for obs_id in results.get("skipped_exposures") or []:
            found.setdefault(
                obs_id,
                ("no_spectrum", f"over the {MAX_FRAMES}-exposure limit", None),
            )
        default = ("no_spectrum", "the extraction did not use it", None)
    elif message.startswith(NO_COVERAGE):
        default = ("no_spectrum", message, None)
    else:
        for obs_id, reason in FAILURE_REASON.findall(message):
            found[obs_id] = (stage_status(reason), reason.strip(), None)
        default = ("retry", message[:1024] or "extraction failed", None)
    return {obs_id: found.get(obs_id, default) for obs_id in obs_ids}


def _magnitude(value):
    return "–" if value is None else f"{value:.2f}"


def comment_text(spectrum_id, summary, refused, updated=False):
    """Source comment for a posted (or re-extracted) spectrum."""
    element = str(summary.get("element", "")).lower()
    mjd = summary.get("mjd")
    when = (
        f"MJD {mjd:.2f} ({Time(mjd, format='mjd').datetime:%Y-%m-%d})"
        if mjd is not None
        else "an unknown epoch"
    )
    obs_ids = [o for o in summary.get("obs_ids") or [] if o]
    text = (
        f"Roman WFI {element} spectrum {spectrum_id} "
        f"{'re-extracted' if updated else 'extracted'} with roman-slitless from "
        f"{len(obs_ids)} public MAST exposure{'s' if len(obs_ids) != 1 else ''} "
        f"at {when}: synthetic J {_magnitude(summary.get('synth_J_AB'))}, "
        f"H {_magnitude(summary.get('synth_H_AB'))} AB"
    )
    if summary.get("median_snr_per_bin") is not None:
        text += f", median S/N {summary['median_snr_per_bin']:.1f} per bin"
    if summary.get("flux_tie"):
        text += f", flux tied to {', '.join(summary['flux_tie'])}"
    text += f". Exposures: {', '.join(obs_ids)}."
    if refused:
        text += " Not used: " + "; ".join(
            f"{obs_id} ({reason})" for obs_id, reason in sorted(refused.items())
        )
        text += "."
    return text


def observed_at(spectrum):
    return Time(spectrum["observed_at"], format="isot", scale="utc").datetime
