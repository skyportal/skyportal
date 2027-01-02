import re

import numpy as np

from skyportal.models.photometry import (
    ALERT_STACK_ORIGIN,
    PHOT_ZP,
    REDUCED_IMAGE_ORIGIN,
    STACKED_ORIGIN,
)

# Origins written by forced-photometry services and by alert packets' fp_hists.
FORCED_PHOTOMETRY_ORIGINS = frozenset(
    {
        "fp",
        "alert_fp",
        "forced phot",
        "forced photometry",
        "forcedphot",
        REDUCED_IMAGE_ORIGIN,
        STACKED_ORIGIN,
        ALERT_STACK_ORIGIN,
    }
)


TOO_FEW_DETECTIONS = "Fewer than two detections"


def is_forced_photometry(origin):
    """Whether a photometry point's origin marks it as forced photometry."""
    return str(origin or "").strip().lower() in FORCED_PHOTOMETRY_ORIGINS


def is_stack_of_days(origin):
    """Whether a point is from a survey's stack of whole days, such as "7d"."""
    origin = str(origin or "")
    return origin == ALERT_STACK_ORIGIN or bool(re.fullmatch(r"\d+d", origin))


def mag2flux(mags):
    """Convert AB magnitudes to fluxes in micro Janskies.

    Parameters
    ----------
    mags : float array
        Magnitudes in the AB system.

    Returns
    -------
    float array
        Fluxes in units of micro Jansky.
    """
    return 10 ** (-0.4 * (mags - PHOT_ZP))


def magerr2fluxerr(mags, magerr):
    """Convert magnitude errors to flux errors in micro Janskies.

    Parameters
    ----------
    mags : float array
        Magnitudes in the AB system.
    magerr : float array
        Errors on the magnitudes.

    Returns
    -------
    float array
        Flux errors in units of micro Jansky.
    """
    return mag2flux(mags) * magerr * np.log(10) / 2.5
