from typing import Annotated

import astropy.io.ascii
import astropy.units as u
import requests
from astropy.coordinates import SkyCoord
from astropy.time import Time
from pydantic import Field

try:
    from dl import queryClient as qc
except Exception:

    class qc:
        def query(*args, **kwargs):
            return ""


import functools
from io import StringIO

import numpy as np
import pandas as pd
import sqlalchemy as sa
from astroquery.ipac.irsa import Irsa
from astroquery.vizier import Vizier
from astroquery.vizier import conf as vizier_conf
from pydantic import BaseModel, ConfigDict
from skyportal_py_models.annotations import (
    ALMAQueryBody,
    DatalabQueryBody,
    IRSAQueryWISEBody,
    PS1QueryBody,
    SpherexQueryBody,
    VizierQueryBody,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token
from baselayer.app.env import load_env
from skyportal.utils.alma import ANNOTATION_ORIGIN as ALMA_ANNOTATION_ORIGIN
from skyportal.utils.alma import query_coverage as query_alma_coverage
from skyportal.utils.alma import summarize as summarize_alma_coverage
from skyportal.utils.calculations import great_circle_distance
from skyportal.utils.offset import query_gaia
from skyportal.utils.spherex import ANNOTATION_ORIGIN as SPHEREX_ANNOTATION_ORIGIN
from skyportal.utils.spherex import query_coverage as query_spherex_coverage
from skyportal.utils.spherex import summarize as summarize_spherex_coverage

from ...models import (
    Annotation,
    Group,
    Obj,
)
from ..base import BaseHandler
from .broker import get_gaia_broker

ObjId = Annotated[
    str, Field(description="ID of the object to retrieve the Vizier crossmatch for")
]

_, cfg = load_env()

PS1_URL = cfg["app.ps1_endpoint"]

GAIA_ANNOTATION_COLUMNS = (
    "ra",
    "dec",
    "phot_g_mean_mag",
    "phot_bp_mean_mag",
    "phot_rp_mean_mag",
    "pm",
    "pmra",
    "pmra_error",
    "pmdec",
    "pmdec_error",
    "parallax",
    "parallax_error",
    "ruwe",
)


async def _annotation_groups(handler, session, group_ids):
    """Groups to share the annotation with, or None after writing an error."""
    if not group_ids:
        public_group = await session.scalar(
            sa.select(Group.id).where(Group.name == cfg["misc.public_group_name"])
        )
        if public_group is None:
            return handler.error(
                f'No group(s) were specified and the public group "{cfg["misc.public_group_name"]}" does not exist.'
            )
        group_ids = [public_group]

    groups_result = await session.scalars(
        Group.select(handler.current_user).where(Group.id.in_(group_ids))
    )
    groups = list(groups_result.unique().all())

    if {g.id for g in groups} != set(group_ids):
        return handler.error(
            f"Cannot find one or more groups with IDs: {group_ids}.", status=403
        )
    return groups


def _crossmatch_data(matches):
    """The nearest match's fields, plus every match when there are several."""
    data = dict(matches[0])
    if len(matches) > 1:
        data["matches"] = matches
    return data


class GaiaQueryBody(BaseModel):
    """Request body for posting Gaia cross-match annotations."""

    model_config = ConfigDict(extra="forbid")

    catalog: str = Field(
        default=cfg["cross_match.gaia.catalog"],
        description="The name of the catalog key, associated with a catalog cross "
        "match, from which the data should be retrieved. Defaults to "
        "`cross_match.gaia.catalog` in the config.",
    )
    crossmatchRadius: float | None = Field(
        default=cfg["cross_match.gaia.radius"],
        description="Crossmatch radius (in arcseconds) to retrieve Gaia sources. If "
        "not specified (or None) will use the default from the config file, or 2 "
        "arcsec if not specified in the config.",
    )
    crossmatchLimmag: float | None = Field(
        default=cfg["cross_match.gaia.limmag"],
        description="Crossmatch limiting magnitude (for Gaia G mag). Will ignore "
        "sources fainter than this magnitude. If not specified, will use the default "
        "value in the config file, or None if not specified in the config. If value "
        "is cast to False (0, False or None), will take sources of any magnitude.",
    )
    crossmatchNumber: int | None = Field(
        default=cfg["cross_match.gaia.number"],
        description="Maximum number of Gaia sources (matches) to retrieve.",
    )
    group_ids: list[int] | None = Field(
        default=None,
        description="List of group IDs corresponding to which groups should be able "
        "to view annotation. Defaults to all of requesting user's groups.",
    )


class GaiaQueryHandler(BaseHandler):
    @auth_or_token
    async def post(self, obj_id: ObjId, *, body: GaiaQueryBody = None):
        """
        ---
        summary: Add Gaia annotations
        description: |
            get Gaia parallax and magnitudes and post them as an annotation,
            based on cross-match to the Gaia DR4.
        tags:
            - annotations
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(GaiaQueryBody)

        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(self.current_user).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error(
                    f'Cannot find source with id "{obj_id}". ', status=403
                )

            author_id = self.associated_user_object.id

            catalog = body.catalog
            radius_degrees = body.crossmatchRadius / 3600.0  # convert arcsec to degrees
            limmag = body.crossmatchLimmag
            num_matches = body.crossmatchNumber
            candidate_coord = SkyCoord(ra=obj.ra * u.deg, dec=obj.dec * u.deg)

            query_string = f"""
                SELECT DISTANCE(
                POINT('ICRS', ra, dec),
                POINT('ICRS', {obj.ra}, {obj.dec})) AS
                dist, source_id, ra, dec, ref_epoch,
                phot_g_mean_mag, phot_bp_mean_mag, phot_rp_mean_mag,
                pm, pmra, pmra_error, pmdec, pmdec_error,
                parallax, parallax_error, parallax_over_error, ruwe
                FROM {{main_db}}
                WHERE 1=CONTAINS(
                POINT('ICRS', ra, dec),
                CIRCLE('ICRS', {obj.ra}, {obj.dec},
                        {radius_degrees}))
            """

            gaia_broker = await get_gaia_broker(session)
            await session.commit()
            try:
                gaia_table = await IOLoop.current().run_in_executor(
                    None,
                    functools.partial(
                        query_gaia,
                        obj.ra,
                        obj.dec,
                        radius_degrees,
                        query_string,
                        GAIA_ANNOTATION_COLUMNS,
                        broker=gaia_broker,
                    ),
                )
            except Exception as e:
                return self.error(
                    f"Error querying Gaia annotations for {obj_id}: {e}. Please try again later."
                )
            df = gaia_table.to_pandas()
            if "parallax_over_error" not in df:
                df["parallax_over_error"] = df["parallax"] / df["parallax_error"]

            if len(df) == 0:
                return self.error(
                    f"No Gaia sources available within {(radius_degrees * 3600):.2f} arcseconds of the candidate."
                )

            # first remove rows that have faint magnitudes
            if limmag:  # do not remove if limmag is None or zero
                df = df[df["phot_g_mean_mag"] < limmag]

            # propagate the stars using Gaia proper motion
            # then choose the closest match
            if len(df) > 1:
                df["adjusted_dist"] = np.nan  # new column
                for index, row in df.iterrows():
                    c = SkyCoord(
                        ra=row["ra"] * u.deg,
                        dec=row["dec"] * u.deg,
                        pm_ra_cosdec=row["pmra"] * u.mas / u.yr,
                        pm_dec=row["pmdec"] * u.mas / u.yr,
                        frame="icrs",
                        distance=min(abs(1 / row["parallax"]), 10) * u.kpc,
                        obstime=Time(row["ref_epoch"], format="jyear"),
                    )
                    new_dist = c.separation(candidate_coord).deg
                    df.at[index, "adjusted_dist"] = new_dist

                df.sort_values(by=["adjusted_dist"], inplace=True)
                df = df.head(num_matches)

            columns = {
                "ra": "ra",
                "dec": "dec",
                "pm": "pm",
                "pm_ra": "pmra",
                "pm_ra_err": "pmra_error",
                "pm_dec": "pmdec",
                "pm_dec_err": "pmdec_error",
                "Mag_G": "phot_g_mean_mag",
                "Mag_BP": "phot_bp_mean_mag",
                "Mag_RP": "phot_rp_mean_mag",
                "Plx": "parallax",
                "Plx_err": "parallax_error",
                "Plx_over_err": "parallax_over_error",
                "RUWE": "ruwe",
            }

            groups = await _annotation_groups(self, session, body.group_ids)
            if groups is None:
                return

            matches = []
            for index, row in df.iterrows():
                row_dict = row.to_dict()
                annotation_data = {}
                for local_key, gaia_key in columns.items():
                    value = row_dict.get(gaia_key, np.nan)
                    if not np.isnan(value):
                        annotation_data[local_key] = value
                if annotation_data:
                    matches.append(annotation_data)

            if len(matches) == 0:
                return self.error("No Gaia Photometry available.")

            if catalog != "gaiadr3.gaia_source":
                dr3_annotation = await session.scalar(
                    sa.select(Annotation).where(
                        Annotation.obj_id == obj_id,
                        Annotation.origin == "gaiadr3.gaia_source",
                    )
                )
                if dr3_annotation is not None:
                    await session.delete(dr3_annotation)

            session.add(
                Annotation(
                    data=_crossmatch_data(matches),
                    obj_id=obj_id,
                    origin=catalog,
                    author_id=author_id,
                    groups=groups,
                )
            )
            try:
                await session.commit()
            except IntegrityError:
                return self.error("Annotation already posted.")

            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": obj.internal_key},
            )
            return self.success()


class IRSAQueryWISEHandler(BaseHandler):
    @auth_or_token
    async def post(self, obj_id: ObjId, *, body: IRSAQueryWISEBody = None):
        """
        ---
        summary: Add WISE annotations
        description: |
            get WISE colors and post them as an annotation
            based on cross-matches to some catalog (default is allwise_p3as_psd).
        tags:
            - annotations
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(IRSAQueryWISEBody)

        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(self.current_user).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error(
                    f'Cannot find source with id "{obj_id}". ', status=403
                )

            groups = await _annotation_groups(self, session, body.group_ids)
            if groups is None:
                return

            author_id = self.associated_user_object.id

            catalog = body.catalog
            radius_arcsec = body.crossmatchRadius
            candidate_coord = SkyCoord(ra=obj.ra * u.deg, dec=obj.dec * u.deg)

            await session.commit()
            try:
                df = await IOLoop.current().run_in_executor(
                    None,
                    lambda: Irsa.query_region(
                        coordinates=candidate_coord,
                        catalog=catalog,
                        spatial="Cone",
                        radius=radius_arcsec * u.arcsec,
                    ).to_pandas(),
                )
            except Exception as e:
                return self.error(
                    f"Error querying IRSA ({catalog}) for {obj_id}: {e}. Please try again later."
                )

            keys = [
                "ra",
                "dec",
                "w1mpro",
                "w1sigmpro",
                "w2mpro",
                "w2sigmpro",
                "w3mpro",
                "w3sigmpro",
                "w4mpro",
                "w4sigmpro",
            ]
            df["dist"] = [
                great_circle_distance(obj.ra, obj.dec, ra, dec)
                for ra, dec in zip(df["ra"], df["dec"])
            ]
            df.sort_values(by=["dist"], inplace=True)

            matches = []
            for index, row in df.iterrows():
                annotation_data = {
                    k: row.to_dict().get(k, None)
                    for k in keys
                    if not np.isnan(row.to_dict().get(k, None))
                }
                matches.append(annotation_data)

            if len(matches) == 0:
                return self.error("No WISE Photometry available.")

            session.add(
                Annotation(
                    data=_crossmatch_data(matches),
                    obj_id=obj_id,
                    origin=catalog,
                    author_id=author_id,
                    groups=groups,
                )
            )
            try:
                await session.commit()
            except IntegrityError:
                return self.error("Annotation already posted.")

            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": obj.internal_key},
            )
            return self.success()


class ALMAQueryHandler(BaseHandler):
    @auth_or_token
    async def post(self, obj_id: ObjId, *, body: ALMAQueryBody = None):
        """
        ---
        summary: Add ALMA archive annotations
        description: |
            Ask the ALMA Science Archive what it holds at this source's position
            and post a summary of the coverage as an annotation. Records the
            dataset identifiers too, which is what an ALMA reduction needs.
        tags:
            - annotations
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(ALMAQueryBody)

        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(self.current_user).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error(
                    f'Cannot find source with id "{obj_id}". ', status=403
                )
            if obj.ra is None or obj.dec is None:
                return self.error(f"Source {obj_id} has no position to search on.")

            groups = await _annotation_groups(self, session, body.group_ids)
            if groups is None:
                return

            radius_arcsec = body.crossmatchRadius
            public_only = body.publicOnly

            await session.commit()
            # Offload the blocking archive call so it doesn't stall the event loop.
            try:
                rows = await IOLoop.current().run_in_executor(
                    None,
                    lambda: query_alma_coverage(
                        obj.ra,
                        obj.dec,
                        radius_arcsec=radius_arcsec,
                        public_only=public_only,
                    ),
                )
            except Exception as e:
                return self.error(
                    f"Error querying the ALMA archive for {obj_id}: {e}. "
                    "Please try again later."
                )

            if not rows:
                return self.error(
                    f"No ALMA observations within {radius_arcsec} arcsec."
                )

            data = summarize_alma_coverage(
                rows, ra=obj.ra, dec=obj.dec, radius_arcsec=radius_arcsec
            )
            # Coverage grows as proprietary periods lapse, so a repeat request
            # revises the annotation rather than colliding with it.
            # Its groups are loaded up front, since an async session cannot
            # lazy-load the old ones when they are replaced.
            annotation = await session.scalar(
                sa.select(Annotation)
                .where(
                    Annotation.obj_id == obj_id,
                    Annotation.origin == ALMA_ANNOTATION_ORIGIN,
                )
                .options(selectinload(Annotation.groups))
            )
            if annotation is None:
                session.add(
                    Annotation(
                        data=data,
                        obj_id=obj_id,
                        origin=ALMA_ANNOTATION_ORIGIN,
                        author_id=self.associated_user_object.id,
                        groups=groups,
                    )
                )
            else:
                annotation.data = data
                annotation.groups = list(
                    {g.id: g for g in [*annotation.groups, *groups]}.values()
                )

            try:
                await session.commit()
            except IntegrityError:
                return self.error("Annotation already posted.")

            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": obj.internal_key},
            )
            return self.success()


class SpherexQueryHandler(BaseHandler):
    @auth_or_token
    async def post(self, obj_id: ObjId, *, body: SpherexQueryBody = None):
        """
        ---
        summary: Add SPHEREx archive annotations
        description: |
            Ask IRSA which SPHEREx spectral images cover this source's position
            and post a summary of the coverage as an annotation: images per
            release, detectors, wavelength range and the dates of each visit.
        tags:
            - annotations
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(SpherexQueryBody)

        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(self.current_user).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error(
                    f'Cannot find source with id "{obj_id}". ', status=403
                )
            if obj.ra is None or obj.dec is None:
                return self.error(f"Source {obj_id} has no position to search on.")

            groups = await _annotation_groups(self, session, body.group_ids)
            if groups is None:
                return

            await session.commit()
            try:
                rows = await IOLoop.current().run_in_executor(
                    None, lambda: query_spherex_coverage(obj.ra, obj.dec)
                )
            except Exception as e:
                return self.error(
                    f"Error querying IRSA for SPHEREx images of {obj_id}: {e}. "
                    "Please try again later."
                )

            if not rows:
                return self.error("No SPHEREx images cover this position.")

            data = summarize_spherex_coverage(rows, ra=obj.ra, dec=obj.dec)
            # IRSA adds new images every week, so a repeat request updates the
            # annotation in place. Its groups are loaded up front, since an
            # async session cannot lazy-load the old ones when they are replaced.
            annotation = await session.scalar(
                sa.select(Annotation)
                .where(
                    Annotation.obj_id == obj_id,
                    Annotation.origin == SPHEREX_ANNOTATION_ORIGIN,
                )
                .options(selectinload(Annotation.groups))
            )
            if annotation is None:
                session.add(
                    Annotation(
                        data=data,
                        obj_id=obj_id,
                        origin=SPHEREX_ANNOTATION_ORIGIN,
                        author_id=self.associated_user_object.id,
                        groups=groups,
                    )
                )
            else:
                annotation.data = data
                annotation.groups = list(
                    {g.id: g for g in [*annotation.groups, *groups]}.values()
                )

            try:
                await session.commit()
            except IntegrityError:
                return self.error("Annotation already posted.")

            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": obj.internal_key},
            )
            return self.success()


class VizierQueryHandler(BaseHandler):
    @auth_or_token
    async def post(self, obj_id: ObjId, *, body: VizierQueryBody = None):
        """
        ---
        summary: Add Vizier annotations
        description: |
            get cross-match with Vizier and post them as an annotation
            based on cross-matches to some catalog
            (default is VII/290, i.e. the million quasar catalog).
        tags:
            - annotations
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(VizierQueryBody)

        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(self.current_user).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error(
                    f'Cannot find source with id "{obj_id}". ', status=403
                )

            groups = await _annotation_groups(self, session, body.group_ids)
            if groups is None:
                return

            author_id = self.associated_user_object.id

            catalog = body.catalog
            radius_arcsec = body.crossmatchRadius
            candidate_coord = SkyCoord(ra=obj.ra * u.deg, dec=obj.dec * u.deg)
            # The mirror returns no rows, not an error, for large catalogs like GALEX.
            server = (
                "vizier.cfa.harvard.edu" if catalog == "VII/290" else vizier_conf.server
            )

            await session.commit()
            try:
                tl = await IOLoop.current().run_in_executor(
                    None,
                    lambda: Vizier(
                        columns=["*", "+_r"], vizier_server=server
                    ).query_region(
                        coordinates=candidate_coord,
                        catalog=catalog,
                        radius=radius_arcsec * u.arcsec,
                    ),
                )
            except Exception as e:
                return self.error(
                    f"Error querying Vizier ({catalog}) for {obj_id}: {e}. Please try again later."
                )

            if len(tl) == 0:
                return self.error("No successful cross-match available.")

            if len(tl) > 1:
                return self.error("Should only have one table from that query.")
            df = tl[0].filled(fill_value=-99).to_pandas()

            if catalog == "VII/290":
                keys = [
                    "Qpct",
                    "z",
                ]
            elif catalog == "II/335/galex_ais":
                keys = ["FUVmag", "e_FUVmag", "NUVmag", "e_NUVmag"]
            else:
                keys = df.columns

            matches = []
            for index, row in df.iterrows():
                annotation_data = {
                    k: row.to_dict().get(k, None)
                    for k in keys
                    if row.to_dict().get(k, None) != -99
                }
                if "Name" in row:
                    annotation_data["Name"] = str(row["Name"])
                matches.append(annotation_data)

            if len(matches) == 0:
                return self.error("No crossmatch annotation available.")

            session.add(
                Annotation(
                    data=_crossmatch_data(matches),
                    obj_id=obj_id,
                    origin=catalog,
                    author_id=author_id,
                    groups=groups,
                )
            )
            try:
                await session.commit()
            except IntegrityError:
                return self.error("Annotation already posted.")

            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": obj.internal_key},
            )
            return self.success()


class DatalabQueryHandler(BaseHandler):
    @auth_or_token
    async def post(self, obj_id: str, *, body: DatalabQueryBody = None):
        """
        ---
        summary: Add Datalab annotations
        description: |
            get photo-z's (or, for DESI catalogs, spectroscopic redshifts) of
            nearby sources and post them as an annotation based on cross-matches
            to some catalog (default is LegacySurvey DR10).
        tags:
            - annotations
        parameters:
          - in: path
            name: obj_id
            required: true
            schema:
              type: string
            description: ID of the object to retrieve photoz's for
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(DatalabQueryBody)

        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(self.current_user).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error(
                    f'Cannot find source with id "{obj_id}". ', status=403
                )

            groups = await _annotation_groups(self, session, body.group_ids)
            if groups is None:
                return

            author_id = self.associated_user_object.id

            catalog = body.catalog
            radius_arcsec = body.crossmatchRadius
            radius_deg = radius_arcsec / 3600.0

            # DESI is a spectroscopic (not photo-z) survey with a different
            # schema: zpix/photometry keyed by targetid, rather than
            # photo_z/tractor keyed by ls_id.
            if catalog.startswith("desi_"):
                id_col = "targetid"
                sql_query = f"""SELECT z.targetid, z.z, z.zerr, z.zwarn, z.spectype, p.ra, p.dec, p.flux_z from {catalog}.zpix AS z
                              INNER JOIN {catalog}.photometry AS p
                              ON p.targetid = z.targetid
                              where 't' = Q3C_RADIAL_QUERY(p.ra, p.dec, {obj.ra}, {obj.dec}, {radius_deg})"""
            else:
                id_col = "ls_id"
                sql_query = f"""SELECT {catalog}.photo_z.ls_id, z_phot_median, z_phot_std, ra, dec, type, z_phot_l95, flux_z from {catalog}.photo_z
                              INNER JOIN {catalog}.tractor
                              ON {catalog}.tractor.ls_id = {catalog}.photo_z.ls_id
                              where 't' = Q3C_RADIAL_QUERY(ra, dec, {obj.ra}, {obj.dec}, {radius_deg})"""
            await session.commit()
            try:
                query = await IOLoop.current().run_in_executor(
                    None, lambda: qc.query(sql=sql_query)
                )
            except qc.queryClientError as e:
                return self.error(f"Error initializing query: {str(e)}")

            df = pd.read_table(StringIO(query), sep=",", dtype={id_col: str})
            df["dist"] = [
                great_circle_distance(obj.ra, obj.dec, ra, dec)
                for ra, dec in zip(df["ra"], df["dec"])
            ]
            df.sort_values(by=["dist"], inplace=True)
            matches = [row.drop(index="dist").to_dict() for _, row in df.iterrows()]

            if len(matches) == 0:
                if catalog.startswith("desi_"):
                    return self.error(
                        f"No {catalog.replace('_', ' ').upper()} spec_z within {radius_arcsec:g}″"
                    )
                return self.error("No photo z's available.")

            session.add(
                Annotation(
                    data=_crossmatch_data(matches),
                    obj_id=obj_id,
                    origin=catalog,
                    author_id=author_id,
                    groups=groups,
                )
            )
            try:
                await session.commit()
            except IntegrityError:
                return self.error("Annotation already posted.")

            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": obj.internal_key},
            )
            return self.success()


class PS1QueryHandler(BaseHandler):
    @auth_or_token
    async def post(self, obj_id: ObjId, *, body: PS1QueryBody = None):
        """
        ---
        summary: Add PS1 annotations
        description: |
            get PS1 sources and post them as an annotation
        tags:
            - annotations
        responses:
          200:
            content:
              application/json:
                schema: Success
          400:
            content:
              application/json:
                schema: Error
        """
        body = self.parse_body(PS1QueryBody)

        async with self.AsyncSession() as session:
            obj = await session.scalar(
                Obj.select(self.current_user).where(Obj.id == obj_id)
            )
            if obj is None:
                return self.error(
                    f'Cannot find source with id "{obj_id}". ', status=403
                )

            author_id = self.associated_user_object.id

            catalog = body.catalog
            radius_arcsec = body.crossmatchRadius
            min_detections = body.crossmatchMinDetections
            num_matches = body.crossmatchNumber

            # we enforce some limits to these numbers
            if radius_arcsec > 5.0 or radius_arcsec < 0:
                return self.error(
                    "Crossmatch radius must be non-negative and less than 5 arcsec"
                )
            if min_detections < 1:
                return self.error("Crossmatch min detections must be at least 1")
            if num_matches < 1 or num_matches > 5:
                return self.error(
                    "Crossmatch number of matches must be between 1 and 5"
                )

            crossmatch_radius_deg = radius_arcsec / 3600.0

            params = {
                "ra": obj.ra,
                "dec": obj.dec,
                "radius": float(crossmatch_radius_deg),
                "nDetections.gt": int(min_detections),
                "columns": [
                    "objID",
                    "raMean",
                    "decMean",
                    "nDetections",
                    "gMeanPSFMag",
                    "rMeanPSFMag",
                    "iMeanPSFMag",
                    "zMeanPSFMag",
                    "yMeanPSFMag",
                ],
            }

            url = f"{PS1_URL}/api/v0.1/panstarrs/dr2/mean.csv"
            await session.commit()
            # Offload the blocking external call so it doesn't stall the event
            # loop (and time-bound it so a hung request can't pin a worker thread).
            r = await IOLoop.current().run_in_executor(
                None, lambda: requests.get(url, params=params, timeout=30)
            )
            not_found_msg = f"No PS1 sources available within {radius_arcsec} arcsec and with at least {min_detections} detections."
            if r.status_code == 200:
                if len(r.text) == 0:
                    return self.error(not_found_msg)
                try:
                    tab = astropy.io.ascii.read(r.text)
                    if len(tab) == 0:
                        return self.error(not_found_msg)
                except Exception as e:
                    return self.error(f"Error reading response from PS1: {e}")
            else:
                return self.error(f"Error querying PS1: {r.content}")

            df = tab.to_pandas()
            # for each, calculate the distance to the candidate
            df["dist"] = pd.NA
            for index, row in df.iterrows():
                dist = great_circle_distance(
                    obj.ra, obj.dec, float(row["raMean"]), float(row["decMean"])
                )
                df.at[index, "dist"] = dist * 3600.0  # convert to arcsec

            # order by distance (smallest first)
            df.sort_values(by=["dist"], inplace=True)

            df = df.head(num_matches)

            groups = await _annotation_groups(self, session, body.group_ids)
            if groups is None:
                return

            matches = []

            # convert the dataframe to a list of dicts
            entries = df.to_dict("records")
            for entry in entries:
                annotation_data = {}
                for local_key, ps1_key in {
                    "ra": "raMean",
                    "dec": "decMean",
                    "gMeanPSFMag": "gMeanPSFMag",
                    "rMeanPSFMag": "rMeanPSFMag",
                    "iMeanPSFMag": "iMeanPSFMag",
                    "zMeanPSFMag": "zMeanPSFMag",
                    "yMeanPSFMag": "yMeanPSFMag",
                    "distance_arcsec": "dist",
                }.items():
                    value = entry.get(ps1_key, np.nan)
                    if not np.isnan(value):
                        annotation_data[local_key] = value
                if annotation_data:
                    annotation_data["objID"] = str(entry["objID"])
                    matches.append(annotation_data)

            if len(matches) == 0:
                return self.error("No PS1 sources available.")

            session.add(
                Annotation(
                    data=_crossmatch_data(matches),
                    obj_id=obj_id,
                    origin=catalog,
                    author_id=author_id,
                    groups=groups,
                )
            )
            try:
                await session.commit()
            except IntegrityError:
                return self.error("Annotation already posted.")

            self.push_all(
                action="skyportal/REFRESH_SOURCE",
                payload={"obj_key": obj.internal_key},
            )
            return self.success()
