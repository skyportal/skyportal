import asyncio

import numpy as np

from baselayer.app.access import auth_or_token

from ...models import Obj
from ...utils.tap_services.gaia import GaiaQuery
from ..base import BaseHandler

GAIA_SLOTS = asyncio.Semaphore(4)
GAIA_FIELDS = {
    "ra": "ra",
    "dec": "dec",
    "ra_error_mas": "ra_error",
    "dec_error_mas": "dec_error",
    "ref_epoch": "ref_epoch",
    "phot_g_mean_mag": "phot_g_mean_mag",
    "pmra_mas_per_year": "pmra",
    "pmra_error_mas_per_year": "pmra_error",
    "pmdec_mas_per_year": "pmdec",
    "pmdec_error_mas_per_year": "pmdec_error",
    "parallax_mas": "parallax",
    "parallax_error_mas": "parallax_error",
    "ruwe": "ruwe",
}


def _number(value):
    return float(value) if not np.ma.is_masked(value) and np.isfinite(value) else None


def lookup_gaia_dr3(ra, dec, radius_arcsec, limiting_magnitude):
    radius_deg = radius_arcsec / 3600
    fields = ", ".join(GAIA_FIELDS.values())
    query = f"""
        SELECT DISTANCE(POINT('ICRS', ra, dec), POINT('ICRS', {ra}, {dec})) AS dist,
               source_id, {fields}
        FROM {{{{main_db}}}}
        WHERE 1=CONTAINS(POINT('ICRS', ra, dec),
                        CIRCLE('ICRS', {ra}, {dec}, {radius_deg}))
        ORDER BY dist
    """
    # These endpoints explicitly promise DR3 IDs even when auto-annotation uses DR4.
    with GaiaQuery(db="gaiadr3.gaia_source") as gaia:
        matches = gaia.query(query)
    if matches is None:
        raise ConnectionError("Gaia TAP is unavailable.")

    best = None
    for row in matches:
        magnitude = _number(row["phot_g_mean_mag"])
        if (
            not limiting_magnitude
            or magnitude is not None
            and magnitude < limiting_magnitude
        ):
            best = row
            break
    if best is None:
        return {"gaia_dr3_id": None, "astrometry": None}

    source_id = str(int(best["source_id"]))
    return {
        "gaia_dr3_id": f"Gaia DR3 {source_id}",
        "match_radius_arcsec": radius_arcsec,
        "method": "radius_search",
        "astrometry": {
            **{name: _number(best[column]) for name, column in GAIA_FIELDS.items()},
            "source_id": source_id,
            "match_separation_arcsec": float(best["dist"]) * 3600,
            "candidate_count_within_radius": len(matches),
        },
    }


class SourceGaiaAstrometryHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id: str):
        async with self.AsyncSession() as session:
            position = (
                await session.execute(
                    Obj.select(session.user_or_token, columns=[Obj.ra, Obj.dec]).where(
                        Obj.id == obj_id
                    )
                )
            ).first()
        if position is None:
            return self.error("Source not found.", status=404)
        async with GAIA_SLOTS:
            try:
                data = await asyncio.to_thread(
                    lookup_gaia_dr3,
                    *position,
                    self.cfg["cross_match.gaia.radius"],
                    self.cfg["cross_match.gaia.limmag"],
                )
            except ConnectionError:
                return self.error("Gaia TAP is unavailable.", status=503)
        return self.success(data=data)
