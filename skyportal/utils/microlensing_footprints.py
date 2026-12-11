from functools import lru_cache

import numpy as np

ROMAN_GBTDS_FIELDS = (
    ("GBTDS_S1", 267.5928333, -29.93168, 90.6),
    ("GBTDS_S2", 267.8336250, -29.58041, 90.6),
    ("GBTDS_S3", 268.0728750, -29.22865, 90.6),
    ("GBTDS_S4", 268.3105933, -28.87651, 90.6),
    ("GBTDS_S5", 268.5467083, -28.52407, 90.6),
    ("GBTDS_S6", 266.6538671, -29.00421, 90.6),
    ("GBTDS_F1", 267.5040671, -30.06044, 270.6),
    ("GBTDS_F2", 267.7454742, -29.70931, 270.6),
    ("GBTDS_F3", 267.9853263, -29.35770, 270.6),
    ("GBTDS_F4", 268.2235979, -29.00570, 270.6),
    ("GBTDS_F5", 268.4602629, -28.65340, 270.6),
    ("GBTDS_F6", 266.5647042, -29.13237, 270.6),
)
ROMAN_GBTDS_DEFINITION = "program1420-20260731-pysiaf-polygons-v2"


@lru_cache(maxsize=1)
def roman_gbtds_footprints():
    """Generate the notebook's Roman detector outlines with pysiaf.

    Return a mapping from GBTDS_S1..S6/F1..F6 to center, detectors (18
    closed ICRS SkyCoord boundaries), and envelope (the plotting convex hull).
    Annotation membership uses the detector polygons, preserving the gaps.
    Treat cached results as read-only. After revising ROMAN_GBTDS_FIELDS,
    call roman_gbtds_footprints.cache_clear() or restart Python.
    """
    import pysiaf
    from astropy import units as u
    from astropy.coordinates import SkyCoord
    from matplotlib.path import Path
    from pysiaf.utils.rotations import attitude_matrix
    from scipy.spatial import ConvexHull

    siaf = pysiaf.Siaf("Roman")
    reference = siaf["WFI_CEN"]
    footprints = {}
    for key, ra, dec, pa in ROMAN_GBTDS_FIELDS:
        center = SkyCoord(ra * u.deg, dec * u.deg, frame="icrs")
        attitude = attitude_matrix(reference.V2Ref, reference.V3Ref, ra, dec, pa)
        reference.set_attitude_matrix(attitude)
        detectors = []
        for index in range(1, 19):
            aperture = siaf[f"WFI{index:02d}_FULL"]
            aperture.set_attitude_matrix(attitude)
            # The same 32 samples per science-pixel edge used in notebook 12.
            x0, x1 = 0.5, aperture.XSciSize + 0.5
            y0, y1 = 0.5, aperture.YSciSize + 0.5
            t = np.linspace(0, 1, 32, endpoint=False)
            x = np.concatenate(
                [
                    x0 + (x1 - x0) * t,
                    np.full_like(t, x1),
                    x1 - (x1 - x0) * t,
                    np.full_like(t, x0),
                    [x0],
                ]
            )
            y = np.concatenate(
                [
                    np.full_like(t, y0),
                    y0 + (y1 - y0) * t,
                    np.full_like(t, y1),
                    y1 - (y1 - y0) * t,
                    [y0],
                ]
            )
            sky_ra, sky_dec = aperture.sci_to_sky(x, y)
            detectors.append(SkyCoord(sky_ra * u.deg, sky_dec * u.deg, frame="icrs"))
        local_frame = center.skyoffset_frame()
        polygons = []
        for sky in detectors:
            local = sky.transform_to(local_frame)
            polygons.append(
                Path(np.column_stack([local.lon.deg, local.lat.deg]), closed=True)
            )
        all_sky = SkyCoord(
            np.concatenate([s.ra.deg for s in detectors]) * u.deg,
            np.concatenate([s.dec.deg for s in detectors]) * u.deg,
        )
        local = all_sky.transform_to(local_frame)
        indices = ConvexHull(np.column_stack([local.lon.deg, local.lat.deg])).vertices
        footprints[key] = {
            "center": center,
            "detectors": tuple(detectors),
            "envelope": all_sky[np.r_[indices, indices[0]]],
            "local_frame": local_frame,
            "polygons": tuple(polygons),
            "radius_deg": float(center.separation(all_sky).deg.max()) + 1e-6,
        }
    return footprints


def roman_gbtds_membership(ra, dec):
    """Return boolean arrays for broadcastable ICRS RA/Dec in degrees.

    GBTDS uses the same pysiaf-generated detector polygons as notebook 12,
    with 32 samples per edge. It is the union of detectors in either season,
    including the Galactic Center (S6/F6). Gaps are excluded, unlike convex
    plotting envelopes; this is not a dithered or final flight coverage mask.
    Each seasonal flag is always returned, including False values, to clear
    obsolete GBTDS annotations. Does not compute GPS membership.
    Invalid coordinates raise ValueError.
    """
    from astropy import units as u
    from astropy.coordinates import SkyCoord

    ra, dec = np.broadcast_arrays(
        np.asarray(ra, dtype=float), np.asarray(dec, dtype=float)
    )
    if not (np.isfinite(ra).all() and np.isfinite(dec).all()) or np.any(
        np.abs(dec) > 90
    ):
        raise ValueError(
            "GBTDS membership requires finite RA/Dec and -90 <= Dec <= 90."
        )
    shape = ra.shape
    ra, dec = ra.ravel() % 360, dec.ravel()
    coords = SkyCoord(ra * u.deg, dec * u.deg, frame="icrs")
    result = {}
    for key, footprint in roman_gbtds_footprints().items():
        mask = np.zeros(ra.size, dtype=bool)
        nearby = np.flatnonzero(
            coords.separation(footprint["center"]).deg <= footprint["radius_deg"]
        )
        if len(nearby):
            local = coords[nearby].transform_to(footprint["local_frame"])
            points = np.column_stack([local.lon.deg, local.lat.deg])
            mask[nearby] = np.logical_or.reduce(
                [polygon.contains_points(points) for polygon in footprint["polygons"]]
            )
        result[key] = mask.reshape(shape)
    result["Roman_GBTDS"] = np.logical_or.reduce(list(result.values()))
    return result


# Nominal GPS wide-field boundary in Galactic (l, b), degrees.
# Shared by membership calculations and notebook 13; no detector/dither model.
# https://roman-docs.stsci.edu/roman-community-defined-surveys/galactic-plane-survey
ROMAN_GPS_VERTICES = (
    (50.1, 2),
    (30, 2),
    (30, 4.5),
    (26.5, 4.5),
    (26.5, 2),
    (10, 2),
    (10, 6),
    (-10, 6),
    (-10, 2),
    (-67, 2),
    (-67, 2.0),
    (-79, 2.0),
    (-79, -2.5),
    (-67, -2.5),
    (-67, -2),
    (-10, -2),
    (-10, -6),
    (10, -6),
    (10, -2),
    (50.1, -2),
    (50.1, 2),
)


def roman_gps_membership(ra, dec):
    """GPS-only flags from the manually specified Galactic Plane Survey polygon.

    Accept broadcastable ICRS RA/Dec in degrees. This broad survey outline is
    independent of pysiaf and does not model individual detectors or gaps.
    """
    from astropy import units as u
    from astropy.coordinates import SkyCoord
    from matplotlib.path import Path

    ra, dec = np.broadcast_arrays(
        np.asarray(ra, dtype=float), np.asarray(dec, dtype=float)
    )
    if not (np.isfinite(ra).all() and np.isfinite(dec).all()) or np.any(
        np.abs(dec) > 90
    ):
        raise ValueError("GPS membership requires finite RA/Dec and -90 <= Dec <= 90.")
    shape = ra.shape
    coords = SkyCoord(ra.ravel() * u.deg, dec.ravel() * u.deg, frame="icrs")
    galactic = coords.galactic
    points = np.column_stack((galactic.l.wrap_at(180 * u.deg).deg, galactic.b.deg))
    mask = Path(ROMAN_GPS_VERTICES).contains_points(points).reshape(shape)
    return {"Roman_GPS": mask}


def euclid_gbs_membership(ra, dec):
    from matplotlib.path import Path

    # Retain the footprint used by the MNTLEAF Euclid annotations.
    return Path(EUCLID_GBS_VERTICES).contains_point((ra, dec))


EUCLID_GBS_VERTICES = [
    (267.4250, -30.0194),
    (267.4406, -29.2595),
    (267.4560, -28.4996),
    (268.2266, -30.1299),
    (268.2374, -29.3699),
    (268.2480, -28.61),
    (269.0296, -30.2366),
    (269.0355, -29.4766),
    (269.0414, -28.7166),
    (267.4250, -30.0194),  # Close the polygon
]
