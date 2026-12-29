import sqlalchemy as sa

from baselayer.app.access import auth_or_token
from baselayer.app.env import load_env

from ...models import Instrument, Obj, Photometry, RomanPointing, RomanSlitlessExposure
from ...models.photometry import PHOT_DETECTION_THRESHOLD
from ...utils import roman_coverage as rc
from ...utils.photometry import is_forced_photometry
from ..base import BaseHandler

_, cfg = load_env()

NUMBERS = ("startMJD", "endMJD", "before", "after")


def exclude_mjd_ranges():
    """Frames either Roman service is configured to skip."""
    return [
        *(cfg.get("roman_pointings.exclude_mjd_ranges") or []),
        *(cfg.get("roman_slitless.exclude_mjd_ranges") or []),
    ]


def slitless_record(row):
    return {
        "obs_id": row.obs_id,
        "element": row.element,
        "mjd": round(row.mjd, 6),
        "status": row.status,
        "message": row.message,
        "spectrum_id": row.spectrum_id,
        "analysis_id": row.analysis_id,
    }


def photometry_summary(rows, elements):
    """Per filter: points, detections, forced points, MJD range and origins."""
    out = {}
    for band, origin, count, detections, mjd_min, mjd_max in rows:
        if band.upper() not in elements:
            continue
        summary = out.setdefault(
            band,
            {
                "count": 0,
                "detections": 0,
                "forced": 0,
                "mjd_min": mjd_min,
                "mjd_max": mjd_max,
                "origins": [],
            },
        )
        summary["count"] += count
        summary["detections"] += detections or 0
        summary["forced"] += count if is_forced_photometry(origin) else 0
        summary["mjd_min"] = min(summary["mjd_min"], mjd_min)
        summary["mjd_max"] = max(summary["mjd_max"], mjd_max)
        if origin is not None and origin not in summary["origins"]:
            summary["origins"].append(origin)
    return out


class RomanCoverageHandler(BaseHandler):
    @auth_or_token
    async def get(self, obj_id):
        """
        ---
        summary: Roman WFI exposures that cover a source
        description: |
          The Roman WFI L2 exposures at MAST whose detector footprint holds
          the source position, per optical element, from the footprints the
          roman_pointings service stores (MAST is not queried here). Each
          element lists its exposure count, mid-exposure MJD range, visits
          (exposures split where they are over a day apart), detectors and
          the exposures themselves with a MAST download URL, oldest first.
          Exposures in exclude_mjd_ranges (a known bad L2 WCS) are listed
          under excluded and left out of everything else.

          Covered means the footprint holds the position: a prism or grism
          trace can still run off the detector, and imaging near an edge or
          from a defocused visit can be unusable.

          done reports what has been made from Roman data of this source:
          done.slitless.exposures, what the roman_slitless service did with
          each prism or grism exposure (posted with its spectrum_id, refused,
          failed or no_spectrum with the reason), and
          done.imaging.photometry, the source's photometry from the ROMAN
          instrument per filter. pointings.latest_mjd is null when this
          instance stores no pointings, which is not the same as no coverage.

          For difference imaging, before=T lists the template candidates and
          after=T the science frames.
        tags:
          - sources
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
          - in: query
            name: elements
            schema:
              type: string
            description: |
              Comma-separated elements (F062, F087, F106, F129, F146, F158,
              F184, F213, PRISM, GRISM) or the shorthands imaging, slitless
              and all. Defaults to all.
          - in: query
            name: startMJD
            schema:
              type: number
            description: Only exposures with mid-exposure MJD at or after this.
          - in: query
            name: endMJD
            schema:
              type: number
            description: Only exposures with mid-exposure MJD at or before this.
          - in: query
            name: before
            schema:
              type: number
            description: Only exposures with mid-exposure MJD before this.
          - in: query
            name: after
            schema:
              type: number
            description: Only exposures with mid-exposure MJD after this.
          - in: query
            name: maxExposuresPerElement
            schema:
              type: integer
              minimum: 0
            description: |
              List at most this many exposures per element, the newest.
              Counts, visits and detectors still cover all of them.
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
          404:
            content:
              application/json:
                schema: Error
        """
        try:
            elements = rc.parse_elements(self.get_query_arguments("elements"))
            numbers = {
                name: float(value)
                for name in NUMBERS
                if (value := self.get_query_argument(name, None)) not in (None, "")
            }
            limit = self.get_query_argument("maxExposuresPerElement", None)
            limit = None if limit in (None, "") else int(limit)
            if limit is not None and limit < 0:
                raise ValueError("maxExposuresPerElement must be 0 or more")
        except ValueError as e:
            return self.error(str(e))

        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(self.current_user).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error(f"Cannot find source with id {obj_id}", status=404)
            ra, dec = obj.ra, obj.dec

            dec_min, dec_max, ra_ranges = rc.search_box(ra, dec)
            conditions = [
                RomanPointing.s_dec.between(dec_min, dec_max),
                RomanPointing.element.in_(elements),
            ]
            if ra_ranges:
                conditions.append(
                    sa.or_(
                        *(RomanPointing.s_ra.between(lo, hi) for lo, hi in ra_ranges)
                    )
                )
            pointings = (
                await session.execute(
                    sa.select(
                        RomanPointing.obs_id,
                        RomanPointing.program,
                        RomanPointing.element,
                        RomanPointing.detector,
                        RomanPointing.t_min,
                        RomanPointing.t_exptime,
                        RomanPointing.vertices,
                    ).where(*conditions)
                )
            ).mappings()
            covered = rc.coverage(
                pointings,
                ra,
                dec,
                elements=elements,
                exclude_mjd_ranges=exclude_mjd_ranges(),
                start_mjd=numbers.get("startMJD"),
                end_mjd=numbers.get("endMJD"),
                before=numbers.get("before"),
                after=numbers.get("after"),
                max_exposures=limit,
            )
            latest = await session.scalar(sa.select(sa.func.max(RomanPointing.t_min)))

            slitless = await session.scalars(
                RomanSlitlessExposure.select(self.current_user)
                .where(
                    RomanSlitlessExposure.obj_id == obj_id,
                    RomanSlitlessExposure.element.in_(elements),
                )
                .order_by(RomanSlitlessExposure.mjd, RomanSlitlessExposure.obs_id)
            )
            slitless = [slitless_record(row) for row in slitless]

            visible = (
                Photometry.select(self.current_user, columns=[Photometry.id])
                .where(
                    Photometry.obj_id == obj_id,
                    Photometry.instrument_id.in_(
                        sa.select(Instrument.id).where(
                            sa.func.lower(Instrument.name) == "roman"
                        )
                    ),
                )
                .subquery()
            )
            detected = sa.case((Photometry.snr >= PHOT_DETECTION_THRESHOLD, 1), else_=0)
            photometry = (
                await session.execute(
                    sa.select(
                        Photometry.filter,
                        Photometry.origin,
                        sa.func.count(),
                        sa.func.sum(detected),
                        sa.func.min(Photometry.mjd),
                        sa.func.max(Photometry.mjd),
                    )
                    .where(Photometry.id.in_(sa.select(visible.c.id)))
                    .group_by(Photometry.filter, Photometry.origin)
                    .order_by(Photometry.filter, Photometry.origin)
                )
            ).all()

        return self.success(
            data={
                "obj_id": obj_id,
                "ra": ra,
                "dec": dec,
                "elements_requested": elements,
                "covered": any(e["count"] for e in covered.values()),
                "elements": covered,
                "pointings": {"latest_mjd": latest},
                "done": {
                    "slitless": {"exposures": slitless},
                    "imaging": {"photometry": photometry_summary(photometry, elements)},
                },
            }
        )
