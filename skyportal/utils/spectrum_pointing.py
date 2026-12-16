from .calculations import great_circle_distance

# Some headers sit off their target: 6 arcmin for Binospec, 0.4 degrees for FIRE.
MAX_POINTING_OFFSET = 0.5


def _header_number(value):
    if isinstance(value, dict):
        value = value.get("value")
    if not isinstance(value, str):
        return float(value)
    parts = value.replace(":", " ").split()
    if len(parts) < 2:
        return float(value)
    # Same base 60 number as the YAML header parser makes of "10:07:48.7".
    total = 0
    for part in parts:
        total = total * 60 + abs(float(part))
    return -total if parts[0].startswith("-") else total


def pointing_offset(spectrum, obj):
    """Degrees between the header position and the source, or None if they agree.

    None too when the header has no position to compare, or the source moves.
    """
    header = spectrum.altdata
    if not isinstance(header, dict) or obj.ra is None or obj.is_roid or obj.mpc_name:
        return None
    try:
        ra = _header_number(header.get("RA"))
        dec = _header_number(header.get("DEC"))
    except (TypeError, ValueError):
        return None
    # Headers give degrees, hours, or base 60 hours and degrees.
    offsets = [
        float(great_circle_distance(obj.ra, obj.dec, ra_deg, dec_deg))
        for ra_deg, dec_deg in ((ra, dec), (ra * 15, dec), (ra / 240, dec / 3600))
        if 0 <= ra_deg <= 360 and abs(dec_deg) <= 90
    ]
    if not offsets or min(offsets) <= MAX_POINTING_OFFSET:
        return None
    return min(offsets)
