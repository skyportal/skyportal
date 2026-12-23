"""Roman WFI L2 pointings at MAST, and which of them cover a position.

services/roman_pointings stores every L2 imaging, prism and grism exposure's
detector footprint in roman_pointings, and coverage is answered from that
table, never from MAST at request time.
"""

import math
import re

import numpy as np
import requests
from requests import HTTPError, Timeout

from .roman_slitless import (
    FOOTPRINT_RADIUS_DEG,
    TAP_URL,
    Truncated,
    contains,
    epochs,
    excluded,
    parse_exposures,
)

IMAGING = ("F062", "F087", "F106", "F129", "F146", "F158", "F184", "F213")
SLITLESS = ("PRISM", "GRISM")
ELEMENTS = IMAGING + SLITLESS
SHORTHANDS = {"imaging": IMAGING, "slitless": SLITLESS, "all": ELEMENTS}

# MAST's redirect to a signed S3 URL; it serves every program, including those
# missing from the public stpubdata bucket.
RETRIEVE_URL = "https://mast.stsci.edu/search/roman/api/v0.1/retrieve_product"
OBS_ID = re.compile(r"^r(\d{5})\d{14}_\d{4}_wfi(\d{2})_", re.IGNORECASE)
EXCLUDED_REASON = "in exclude_mjd_ranges: known bad L2 WCS"
# Rows per MAST answer (about 300 bytes each); a longer span is split.
MAX_ROWS = 200_000


def pointing_query(element, start_mjd=None, end_mjd=None):
    """ADQL for one element's L2 exposures, optionally those in (start_mjd, end_mjd].

    One element per query: MAST answers ``filters = '<element>'`` in seconds,
    while a query over every Roman row runs past its 65 s gateway timeout.
    """
    query = (
        "SELECT obs_id, filters, t_min, t_exptime, s_ra, s_dec, s_region "
        "FROM dbo.ObsPointing WHERE obs_collection = 'ROMAN' AND calib_level = 2 "
        f"AND filters = '{element}'"
    )
    if start_mjd is not None:
        query += f" AND t_min > {start_mjd:.5f}"
    if end_mjd is not None:
        query += f" AND t_min <= {end_mjd:.5f}"
    return query


def fetch_pointings(
    element, start_mjd=None, end_mjd=None, timeout=600, maxrec=MAX_ROWS
):
    """roman_pointings rows for one element, optionally those in (start_mjd, end_mjd]."""
    response = requests.post(
        TAP_URL,
        data={
            "LANG": "ADQL",
            "MAXREC": str(maxrec),
            "QUERY": pointing_query(element, start_mjd, end_mjd),
        },
        timeout=timeout,
    )
    response.raise_for_status()
    return [pointing_row(e) for e in parse_exposures(response.content, maxrec)]


def splits(error):
    """Whether a smaller span could succeed where this query failed."""
    if isinstance(error, Truncated | Timeout):
        return True
    response = getattr(error, "response", None)
    return (
        isinstance(error, HTTPError)
        and response is not None
        and response.status_code >= 500
    )


def fetch_span(element, start_mjd, end_mjd, fetch=None, min_days=1.0, bounded=False):
    """Every pointing of one element in (start_mjd, end_mjd].

    The first query names only the element and the time cut is made here: MAST
    answers that in seconds, while a t_min range can take it a minute even for
    a few thousand rows. Only when that answer is cut short at MAX_ROWS, or the
    gateway gives up, is the span queried by t_min, halved until MAST answers.
    """
    fetch = fetch or fetch_pointings
    try:
        rows = (
            fetch(element, start_mjd, end_mjd)
            if bounded
            else fetch(element, None, None)
        )
    except Exception as e:
        if not splits(e) or (bounded and end_mjd - start_mjd <= min_days):
            raise
        middle = (start_mjd + end_mjd) / 2
        return fetch_span(
            element, start_mjd, middle, fetch, min_days, bounded=True
        ) + fetch_span(element, middle, end_mjd, fetch, min_days, bounded=True)
    return [row for row in rows if start_mjd < row["t_min"] <= end_mjd]


def pointing_row(exposure):
    match = OBS_ID.match(exposure["obs_id"])
    return {
        "obs_id": exposure["obs_id"],
        "program": int(match.group(1)) if match else None,
        "element": exposure["element"],
        "detector": f"WFI{match.group(2)}" if match else None,
        "t_min": exposure["t_min"],
        "t_exptime": exposure["exptime"],
        "s_ra": exposure["ra"],
        "s_dec": exposure["dec"],
        "vertices": np.round(exposure["vertices"], 9).tolist(),
    }


def data_url(obs_id):
    return f"{RETRIEVE_URL}?product_name={obs_id}_cal.asdf"


def parse_elements(values):
    """Element names from a list of names or comma-separated names; none means all."""
    names = [
        name.strip()
        for value in values or []
        for name in str(value).replace(";", ",").split(",")
        if name.strip()
    ]
    if not names:
        return list(ELEMENTS)
    chosen = set()
    for name in names:
        if name.lower() in SHORTHANDS:
            chosen.update(SHORTHANDS[name.lower()])
        elif name.upper() in ELEMENTS:
            chosen.add(name.upper())
        else:
            raise ValueError(
                f"Unknown Roman WFI element {name!r}: use {', '.join(ELEMENTS)}, "
                "imaging, slitless or all"
            )
    return [e for e in ELEMENTS if e in chosen]


def search_box(ra, dec, radius=FOOTPRINT_RADIUS_DEG):
    """(dec_min, dec_max, ra ranges or None for every RA) holding the centre of
    every footprint that can contain (ra, dec)."""
    dec_min, dec_max = dec - radius, dec + radius
    widest = max(abs(dec_min), abs(dec_max))
    if widest >= 89:
        return dec_min, dec_max, None
    half = radius / math.cos(math.radians(widest))
    lo, hi = (ra - half) % 360, (ra + half) % 360
    return dec_min, dec_max, [(lo, hi)] if lo <= hi else [(lo, 360.0), (0.0, hi)]


def mid_mjd(pointing):
    return pointing["t_min"] + (pointing["t_exptime"] or 0) / 2 / 86400


def _exposure(pointing):
    return {
        "obs_id": pointing["obs_id"],
        "mjd": round(pointing["mjd"], 6),
        "t_min": pointing["t_min"],
        "exptime": pointing["t_exptime"],
        "detector": pointing["detector"],
        "program": pointing["program"],
        "data_url": data_url(pointing["obs_id"]),
    }


def coverage(
    pointings,
    ra,
    dec,
    elements=ELEMENTS,
    exclude_mjd_ranges=(),
    start_mjd=None,
    end_mjd=None,
    before=None,
    after=None,
    max_exposures=None,
):
    """Per-element summary of the pointings whose footprint contains (ra, dec).

    Times compare against mid-exposure MJDs: start_mjd and end_mjd inclusively,
    before and after strictly. Exposures in exclude_mjd_ranges are listed apart
    and left out of every count. max_exposures keeps the newest of each element.
    """
    kept, dropped = {}, {}
    for pointing in pointings:
        if pointing["element"] not in elements:
            continue
        pointing = {**pointing, "mjd": mid_mjd(pointing)}
        mjd = pointing["mjd"]
        if (
            (start_mjd is not None and mjd < start_mjd)
            or (end_mjd is not None and mjd > end_mjd)
            or (before is not None and mjd >= before)
            or (after is not None and mjd <= after)
            or not contains(np.asarray(pointing["vertices"], dtype=float), ra, dec)
        ):
            continue
        target = dropped if excluded(pointing, exclude_mjd_ranges) else kept
        target.setdefault(pointing["element"], []).append(pointing)

    out = {}
    for element in elements:
        members = sorted(kept.get(element, []), key=lambda p: p["mjd"])
        bad = sorted(dropped.get(element, []), key=lambda p: p["mjd"])
        if not members and not bad:
            continue
        first = 0 if max_exposures is None else max(len(members) - max_exposures, 0)
        out[element] = {
            "kind": "imaging" if element in IMAGING else "slitless",
            "count": len(members),
            "mjd_min": round(members[0]["mjd"], 6) if members else None,
            "mjd_max": round(members[-1]["mjd"], 6) if members else None,
            "detectors": sorted({p["detector"] for p in members if p["detector"]}),
            "programs": sorted({p["program"] for p in members if p["program"]}),
            "visits": [
                {
                    "mjd_min": round(visit[0]["mjd"], 6),
                    "mjd_max": round(visit[-1]["mjd"], 6),
                    "count": len(visit),
                    "detectors": sorted(
                        {p["detector"] for p in visit if p["detector"]}
                    ),
                    "programs": sorted({p["program"] for p in visit if p["program"]}),
                }
                for visit in epochs(members)
            ],
            "exposures": [_exposure(p) for p in members[first:]],
            "excluded": [
                {
                    "obs_id": p["obs_id"],
                    "mjd": round(p["mjd"], 6),
                    "reason": EXCLUDED_REASON,
                }
                for p in bad
            ],
        }
    return out
