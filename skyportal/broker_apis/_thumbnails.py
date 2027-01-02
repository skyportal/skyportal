"""Shared server-side cutout -> thumbnail rendering for broker providers.

Ported from fritz's BOOM utils: decode the survey's FITS cutout, orient it,
stretch/normalize, render to a PNG, and post it as an skyportal Thumbnail. Like
the save machinery this is survey-keyed, not broker-keyed.
"""

import base64
import gzip
import io
import itertools

import matplotlib

matplotlib.use("Agg")  # headless, thread-safe rendering

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from astropy.io import fits  # noqa: E402
from astropy.time import Time  # noqa: E402
from astropy.visualization import (  # noqa: E402
    AsymmetricPercentileInterval,
    ImageNormalize,
    LinearStretch,
    LogStretch,
)
from scipy.ndimage import affine_transform, rotate  # noqa: E402

from baselayer.log import make_log  # noqa: E402

log = make_log("broker/thumbnails")

# (cutout field on the alert object) -> (skyportal thumbnail type)
THUMBNAIL_TYPES = [
    ("cutoutScience", "new"),
    ("cutoutTemplate", "ref"),
    ("cutoutDifference", "sub"),
]

BRIGHT_STAR_RATIO = 5


# Side, in pixels, of a survey's full stamp. One taken near a chip edge comes
# clipped, which leaves the detection off-centre. Roman's come filled to full
# size at an edge, so they need no entry.
STAMP_SIZE = {"ZTF": 63}

VARIABLE_STAMP_PIXEL_SCALE = {"LSST": 0.2}

# Surveys whose stamps are turned North up with the CD matrix of their header.
NORTH_UP_SURVEYS = {"ROMAN", "JWST"}


def edge_padding(cutouts, survey):
    """Padding that restores a clipped stamp to full size, with the detection
    back at its centre, or None if the stamp is whole.

    Neither the cutout header nor every broker's alert says which edge was
    clipped, so each clipped axis leaves two places the detection can be: the
    difference image picks the one with signal.
    """
    size = STAMP_SIZE.get((survey or "").upper())
    difference = (cutouts or {}).get("cutoutDifference")
    if not size or not difference:
        return None
    try:
        diff, _ = decode_cutout(difference, survey)
    except Exception:
        return None
    if diff.ndim != 2 or all(n >= size for n in diff.shape):
        return None

    signal = np.abs(np.nan_to_num(diff - np.nanmedian(diff)))
    half = size // 2

    def flux(padding):
        y, x = (max(half - before, 0) for before, _ in padding)
        return signal[max(y - 1, 0) : y + 2, max(x - 1, 0) : x + 2].sum()

    options = [
        [(0, size - n), (size - n, 0)] if n < size else [(0, 0)] for n in diff.shape
    ]
    return max(itertools.product(*options), key=flux)


def decode_cutout(cutout_data, survey):
    """Decode a raw cutout payload into (data_array, header).

    Whether the FITS is gzipped is a property of the payload, not of the
    survey: ZTF alerts carry it compressed, LSST does not, and Lasair serves
    ZTF cutouts uncompressed. Sniffing the gzip magic handles all three, where
    keying on the survey silently failed for whichever provider disagreed with
    the rule.
    """
    if isinstance(cutout_data, list):
        cutout_data = bytes(cutout_data)
    elif isinstance(cutout_data, str):
        try:
            # validate=True so a URL/placeholder (not image bytes) fails with a
            # clear reason rather than a cryptic binascii length error.
            cutout_data = base64.b64decode(cutout_data, validate=True)
        except ValueError as e:
            raise ValueError(
                f"cutout is not valid base64 ({len(cutout_data)} chars)"
            ) from e

    if cutout_data[:2] == b"\x1f\x8b":  # gzip magic
        with gzip.open(io.BytesIO(cutout_data), "rb") as f:
            cutout_data = f.read()

    # Roman leaves the primary HDU empty and puts the image in an extension.
    with fits.open(io.BytesIO(cutout_data), ignore_missing_simple=True) as hdul:
        hdu = next((h for h in hdul if h.data is not None), hdul[0])
        return np.array(hdu.data), dict(hdu.header)


def orient_cutout(data_array, survey, header):
    """Rotate/flip a cutout so North is up and West is right."""
    if survey.upper() == "ZTF":
        return np.flipud(data_array)
    if survey.upper() == "LSST":
        rotpa = header.get("ROTPA")
        if rotpa is not None:
            try:
                return rotate(
                    data_array, -rotpa, reshape=True, order=1, mode="constant", cval=0.0
                )
            except Exception as e:
                log(f"Failed to rotate LSST cutout: {e}")
    if survey.upper() in NORTH_UP_SURVEYS:
        cd = cd_matrix(header)
        if cd is not None:
            # Fill masked pixels first, or the interpolation spreads them.
            data_array = clean_image_array(np.array(data_array, dtype=float))
            return north_up(data_array, cd)
    return data_array


def cd_matrix(header):
    """A cutout's CD matrix, or None if its header has no invertible one."""
    try:
        cd = np.array(
            [[header["CD1_1"], header["CD1_2"]], [header["CD2_1"], header["CD2_2"]]],
            dtype=float,
        )
    except (KeyError, TypeError, ValueError):
        return None
    return cd if np.isfinite(cd).all() and np.linalg.det(cd) != 0 else None


def north_up(data_array, cd):
    """Resample a square cutout through its CD matrix so North is up, East left
    and pixels are square on the sky, cropped to the largest centred square with
    data at any roll (91 of 129 px). Roman's roll follows the Sun and its pixels
    are skewed, so a plain rotation is not enough."""
    size = min(data_array.shape)
    side = int(size / np.sqrt(2))
    scale = np.sqrt(abs(np.linalg.det(cd)))  # deg per output pixel
    inv = np.linalg.inv(cd)
    # output (row, col) = (North, West) steps -> input (row, col) = (y, x)
    matrix = scale * np.array([[inv[1, 1], -inv[1, 0]], [inv[0, 1], -inv[0, 0]]])
    centre_in = (np.array(data_array.shape) - 1) / 2
    centre_out = np.full(2, (side - 1) / 2)
    return affine_transform(
        data_array,
        matrix,
        offset=centre_in - matrix @ centre_out,
        output_shape=(side, side),
        order=1,
        mode="constant",
        cval=np.nan,
    )


def clean_image_array(img):
    """Scrub sentinel infinities and NaNs from a cutout pixel array."""
    xl = ~np.isnan(img) & (np.abs(img) > 1e20)
    if img[xl].any():
        img[xl] = np.nan
    if np.isnan(img).any():
        img = np.nan_to_num(img, nan=float(np.nanmean(img.flatten())))
    return img


def central_region(img):
    ny, nx = img.shape
    ry, rx = max(ny // 8, 1), max(nx // 8, 1)
    return img[ny // 2 - ry : ny // 2 + ry + 1, nx // 2 - rx : nx // 2 + rx + 1]


class CutoutInterval(AsymmetricPercentileInterval):
    def __init__(self, img):
        img = img - np.median(img)
        bright = img.max() > BRIGHT_STAR_RATIO * np.abs(central_region(img)).max()
        super().__init__(lower_percentile=1, upper_percentile=99.5 if bright else 100)

    def get_limits(self, values):
        vmin, vmax = super().get_limits(values)
        return vmin, max(vmax, float(central_region(values).max()))


def render_cutout_png(data_array, stretch, normalizer, cmap="bone", limits=None):
    """Normalize and render a 2D array to PNG bytes (BytesIO, seeked to 0).

    ``limits`` overrides the normalizer with explicit (vmin, vmax) in the
    normalized scale, for a caller that knows where the interesting range is.
    """
    img = clean_image_array(data_array)
    norm = ImageNormalize(img, stretch=stretch)
    img_norm = norm(img)
    vmin, vmax = limits if limits is not None else normalizer.get_limits(img_norm)

    buff = io.BytesIO()
    fig, ax = plt.subplots(figsize=(4, 4))
    fig.subplots_adjust(0, 0, 1, 1)
    ax.set_axis_off()
    ax.imshow(img_norm, cmap=cmap, origin="lower", vmin=vmin, vmax=vmax)
    plt.savefig(buff, dpi=42, format="png")
    plt.close(fig)
    buff.seek(0)
    return buff


def make_thumbnail(
    obj_id, cutout_data, cutout_type, thumbnail_type, survey, jd=None, padding=None
):
    data_array, header = decode_cutout(cutout_data, survey)
    if padding is not None and data_array.ndim == 2:
        data_array = np.pad(data_array.astype(float), padding, constant_values=np.nan)
    pixel_scale = VARIABLE_STAMP_PIXEL_SCALE.get(survey.upper())
    field_of_view = (
        round(min(data_array.shape) * pixel_scale, 1) if pixel_scale else None
    )
    data_array = clean_image_array(orient_cutout(data_array, survey, header))
    if survey.upper() in NORTH_UP_SURVEYS and (cd := cd_matrix(header)) is not None:
        pixel = 3600 * np.sqrt(abs(np.linalg.det(cd)))
        field_of_view = round(min(data_array.shape) * pixel, 1)
    stretch = LinearStretch() if cutout_type == "cutoutDifference" else LogStretch()
    buff = render_cutout_png(
        data_array, stretch, CutoutInterval(data_array), cmap="bone"
    )
    return {
        "obj_id": obj_id,
        "data": base64.b64encode(buff.read()).decode("utf-8"),
        "ttype": thumbnail_type,
        "survey": survey,
        "observed_at": Time(jd, format="jd").datetime if jd else None,
        "field_of_view": field_of_view,
    }


async def add_thumbnails(obj_id, cutouts, survey, session, user_id=1, jd=None):
    """Render science/template/difference cutouts from ``cutouts`` (a dict with
    cutoutScience/Template/Difference FITS payloads) and post them as thumbnails,
    dated with ``jd``, the Julian date of the alert they come from.
    Best-effort: a failed cutout is logged and skipped, not fatal."""
    from ..handlers.api.thumbnail import post_thumbnail

    padding = edge_padding(cutouts, survey)
    for cutout_type, thumbnail_type in THUMBNAIL_TYPES:
        cutout_data = (cutouts or {}).get(cutout_type)
        if not cutout_data:
            continue
        try:
            thumbnail = make_thumbnail(
                obj_id,
                cutout_data,
                cutout_type,
                thumbnail_type,
                survey,
                jd=jd,
                padding=padding,
            )
            await post_thumbnail(thumbnail, user_id=user_id, session=session)
        except Exception as e:
            log(f"Failed to create thumbnail {thumbnail_type} for {obj_id}: {e}")
