import asyncio
import time
from io import StringIO

import healpix_alchemy as ha
import numpy as np
import pandas as pd
import sqlalchemy as sa
from astropy import units as u
from skyportal_py_models.spatial_catalogs import (
    CatalogCrossmatchQuery,
    CatalogCrossmatchResponse,
    SpatialCatalogASCIIFilePostBody,
    SpatialCatalogASCIIFilePostResponse,
    SpatialCatalogContainmentQuery,
    SpatialCatalogContainmentResponse,
    SpatialCatalogGetQuery,
    SpatialCatalogPostBody,
    SpatialCatalogPostResponse,
)
from sqlalchemy import func
from sqlalchemy.orm import selectinload
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token, permissions
from baselayer.app.flow import Flow
from baselayer.log import make_log

from ...models import (
    SpatialCatalog,
    SpatialCatalogEntry,
    SpatialCatalogEntryTile,
    new_session,
)
from ...utils.catalog_groups import resolve_groups
from ...utils.gcn import (
    from_cone,
    from_ellipse,
)
from ..base import BaseHandler
from .galaxy import get_galaxies

log = make_log("api/spatial_catalog")


def add_catalog(catalog_id, catalog_data):
    log(f"Generating catalog with ID {catalog_id}")
    start = time.time()

    session = new_session()

    try:
        entries = []
        # check for cone key
        if {"radius"}.issubset(set(catalog_data.keys())):
            for ra, dec, name, radius in zip(
                catalog_data["ra"],
                catalog_data["dec"],
                catalog_data["name"],
                catalog_data["radius"],
            ):
                name = name.strip().replace(" ", "-")
                skymap = from_cone(ra, dec, radius, n_sigma=2)
                del skymap["localization_name"]
                skymap["entry_name"] = name

                data = {"ra": ra, "dec": dec, "radius": radius}

                entry = SpatialCatalogEntry(
                    **{**skymap, "catalog_id": catalog_id, "data": data}
                )
                entries.append(entry)
        elif {"amaj", "amin", "phi"}.issubset(set(catalog_data.keys())):
            for ra, dec, name, amaj, amin, phi in zip(
                catalog_data["ra"],
                catalog_data["dec"],
                catalog_data["name"],
                catalog_data["amaj"],
                catalog_data["amin"],
                catalog_data["phi"],
            ):
                name = name.strip().replace(" ", "-")
                if np.isclose(amaj, amin):
                    skymap = from_cone(ra, dec, amaj, n_sigma=1)
                else:
                    skymap = from_ellipse(name, ra, dec, amaj, amin, phi)
                del skymap["localization_name"]
                skymap["entry_name"] = name

                data = {"ra": ra, "dec": dec, "amaj": amaj, "amin": amin, "phi": phi}

                entry = SpatialCatalogEntry(
                    **{**skymap, "catalog_id": catalog_id, "data": data}
                )
                entries.append(entry)

        else:
            return ValueError("Could not disambiguate keys")

        session.add_all(entries)
        session.flush()

        for entry in entries:
            tiles = [
                SpatialCatalogEntryTile(
                    catalog_id=entry.catalog_id,
                    entry_name=entry.entry_name,
                    healpix=uniq,
                    probdensity=probdensity,
                )
                for uniq, probdensity in zip(entry.uniq, entry.probdensity)
            ]

            session.add_all(tiles)
        session.commit()

        flow = Flow()
        flow.push(
            "*",
            "skyportal/REFRESH_SPATIAL_CATALOGS",
        )

        end = time.time()
        duration = end - start

        log(f"Generated catalog with ID {catalog_id} in {duration} seconds")
    except Exception as e:
        log(f"Unable to generate catalog: {e}")
    finally:
        session.close()


def delete_catalog(catalog_id):
    log(f"Deleting catalog with ID {catalog_id}")

    session = new_session()

    try:
        catalog = session.scalar(
            sa.select(SpatialCatalog).where(SpatialCatalog.id == int(catalog_id))
        )
        session.delete(catalog)
        session.commit()

        flow = Flow()
        flow.push(
            "*",
            "skyportal/REFRESH_SPATIAL_CATALOGS",
        )

        log(f"Deleted catalog with ID {catalog_id}")
    except Exception as e:
        log(f"Unable to delete catalog: {e}")
    finally:
        session.close()


# Shared by the JSON and ASCII upload handlers once the data is a dict of columns.
async def _validate_and_ingest_spatial_catalog(
    handler, catalog_name, catalog_data, group_ids=None
):
    # check for required parameters
    if not {"name", "ra", "dec"}.issubset(set(catalog_data.keys())):
        return handler.error("name, ra, and dec required in field_data.")

    # check RA bounds
    if any((x < 0) or (x >= 360) for x in catalog_data["ra"]):
        return handler.error("ra should span 0=<ra<360.")

    # check Declination bounds
    if any((x > 90) or (x < -90) for x in catalog_data["dec"]):
        return handler.error("declination should span -90<dec<90.")

    # check for cone or ellipse keys
    if not {"radius"}.issubset(set(catalog_data.keys())) and (
        not {"amaj", "amin", "phi"}.issubset(set(catalog_data.keys()))
    ):
        return handler.error("error or amaj, amin, and phi required in field_data.")

    async with handler.AsyncSession() as session:
        catalog = await session.scalar(
            sa.select(SpatialCatalog).where(SpatialCatalog.catalog_name == catalog_name)
        )
        if catalog is None:
            try:
                groups = await resolve_groups(session, handler.current_user, group_ids)
            except ValueError as e:
                return handler.error(str(e))
            catalog = SpatialCatalog(catalog_name=catalog_name, groups=groups)
            session.add(catalog)
            await session.commit()
        elif catalog.kind != "footprint":
            return handler.error(
                f"Catalog {catalog_name} is managed by the point importer"
            )
        elif group_ids:
            return handler.error(
                f"Catalog {catalog_name} already exists, its groups cannot be changed"
            )
        elif (
            await session.scalar(
                SpatialCatalog.select(handler.current_user).where(
                    SpatialCatalog.id == catalog.id
                )
            )
            is None
        ):
            return handler.error(
                f"Catalog {catalog_name} already exists and is not accessible"
            )

        IOLoop.current().run_in_executor(
            None, lambda: add_catalog(catalog.id, catalog_data)
        )

        return handler.success(data={"id": catalog.id})


def legacy_catalog_data(catalog):
    data = catalog.to_dict()
    data.pop("kind", None)
    data.pop("url", None)
    return data


class SpatialCatalogHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(
        self, *, body: SpatialCatalogPostBody = None
    ) -> SpatialCatalogPostResponse:
        """
        ---
        summary: Ingest a Spatial Catalog
        description: Ingest a Spatial Catalog
        tags:
          - spatial catalogs
        """

        body = self.parse_body(SpatialCatalogPostBody)
        catalog_name = body.catalog_name
        catalog_data = body.catalog_data

        if catalog_name is None:
            return self.error("catalog_name is a required parameter.")
        if catalog_data is None:
            return self.error("catalog_data is a required parameter.")

        if type(catalog_name) is not str:
            return self.error("catalog_name must be a string")

        if type(catalog_data) is not dict:
            return self.error("catalog_data must be a dictionary")

        return await _validate_and_ingest_spatial_catalog(
            self, catalog_name, catalog_data, body.group_ids
        )

    @auth_or_token
    async def get(
        self, catalog_id: int | None = None, *, query: SpatialCatalogGetQuery = None
    ):
        """
        ---
        single:
          summary: Get a Spatial Catalog
          description: Retrieve a SpatialCatalog
          tags:
            - spatial catalogs
          responses:
            200:
              content:
                application/json:
                  schema:
                    allOf:
                      - $ref: '#/components/schemas/Success'
                      - type: object
                        properties:
                          data:
                            $ref: '#/components/schemas/SpatialCatalog'
            400:
              content:
                application/json:
                  schema: Error
        multiple:
          summary: Get all Spatial Catalogs
          description: Retrieve all SpatialCatalogs
          tags:
            - spatial catalogs
          responses:
            200:
              content:
                application/json:
                  schema:
                    allOf:
                      - $ref: '#/components/schemas/Success'
                      - type: object
                        properties:
                          data:
                            type: array
                            items:
                              $ref: '#/components/schemas/SpatialCatalog'
            400:
              content:
                application/json:
                  schema: Error
        """

        query = self.parse_query(SpatialCatalogGetQuery)

        async with self.AsyncSession() as session:
            if catalog_id is not None:
                try:
                    catalog_id = int(catalog_id)
                except ValueError:
                    return self.error("catalog_id must be an integer")

                stmt = (
                    SpatialCatalog.select(self.current_user)
                    .options(selectinload(SpatialCatalog.entries))
                    .where(
                        SpatialCatalog.id == catalog_id,
                        SpatialCatalog.kind == "footprint",
                    )
                )
                catalog = await session.scalar(stmt)
                if catalog is None:
                    return self.error(f"No catalog with name: {query.catalog_name}")

                data = legacy_catalog_data(catalog)
                data["entries"] = [entry.to_dict() for entry in catalog.entries]
                return self.success(data=data)

            stmt = SpatialCatalog.select(self.current_user).where(
                SpatialCatalog.kind == "footprint"
            )
            result = await session.scalars(stmt)
            catalogs = result.all()
            data = []
            for catalog in catalogs:
                entries_count = await session.scalar(
                    sa.select(func.count()).where(
                        SpatialCatalogEntry.catalog_id == catalog.id
                    )
                )
                data.append(
                    {**legacy_catalog_data(catalog), "entries_count": entries_count}
                )
            return self.success(data=data)

    @auth_or_token
    async def delete(self, catalog_id: int):
        """
        ---
        summary: Delete a Spatial Catalog
        description: Delete a spatial catalog
        tags:
          - spatial catalogs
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
        async with self.AsyncSession() as session:
            stmt = SpatialCatalog.select(session.user_or_token, mode="delete").where(
                SpatialCatalog.id == catalog_id,
                SpatialCatalog.kind == "footprint",
            )
            catalog = await session.scalar(stmt)
            if catalog is None:
                return self.error(f"Missing catalog with ID {catalog_id}")

            IOLoop.current().run_in_executor(None, lambda: delete_catalog(catalog.id))

            self.push_all(action="skyportal/REFRESH_SPATIAL_CATALOGS")
            return self.success()


async def get_containing_regions(session, ra, dec, limit):
    pixel = int(ha.constants.HPX.lonlat_to_healpix(ra * u.deg, dec * u.deg))
    tile = SpatialCatalogEntryTile
    accessor = session.user_or_token
    catalogs = await session.scalars(
        SpatialCatalog.select(accessor, columns=[SpatialCatalog.catalog_name]).where(
            SpatialCatalog.kind == "footprint"
        )
    )
    regions = (
        await session.execute(
            SpatialCatalogEntry.select(
                accessor,
                columns=[
                    SpatialCatalog.catalog_name,
                    SpatialCatalogEntry.entry_name,
                    SpatialCatalogEntry.data,
                ],
            )
            .join_from(
                SpatialCatalogEntry,
                tile,
                (tile.catalog_id == SpatialCatalogEntry.catalog_id)
                & (tile.entry_name == SpatialCatalogEntry.entry_name),
            )
            .where(tile.healpix.op("@>")(sa.literal(pixel, type_=sa.BigInteger)))
            .order_by(SpatialCatalog.catalog_name, SpatialCatalogEntry.entry_name)
            .distinct()
            .limit(limit + 1)
        )
    ).all()
    return {
        "catalogs_searched": sorted(catalogs.all()),
        "truncated": len(regions) > limit,
        "matches": [
            {"catalog": catalog, "entry": entry, "region": data}
            for catalog, entry, data in regions[:limit]
        ],
    }


class SpatialCatalogContainmentHandler(BaseHandler):
    @auth_or_token
    async def get(
        self, *, query: SpatialCatalogContainmentQuery = None
    ) -> SpatialCatalogContainmentResponse:
        """
        ---
        summary: Find Spatial Catalog regions containing a position
        description: Look up an ICRS position in the Spatial Catalogs visible to the caller.
        tags:
          - spatial catalogs
        """
        query = self.parse_query(SpatialCatalogContainmentQuery)
        async with self.AsyncSession() as session:
            data = await get_containing_regions(
                session, query.ra, query.dec, query.limit
            )
        return self.success(data=data)


class CatalogCrossmatchHandler(BaseHandler):
    @auth_or_token
    async def get(
        self, *, query: CatalogCrossmatchQuery = None
    ) -> CatalogCrossmatchResponse:
        """
        ---
        summary: Crossmatch a position with SkyPortal's local catalogs
        description: Search visible galaxy catalogs in a cone and visible Spatial Catalog
          regions containing the position.
        tags:
          - galaxies
          - spatial catalogs
        """
        query = self.parse_query(CatalogCrossmatchQuery)
        async with self.AsyncSession() as session:
            spatial = await get_containing_regions(
                session, query.ra, query.dec, query.limit
            )
        galaxies = await asyncio.to_thread(self.search_galaxies, query)
        return self.success(
            data={
                "position": {
                    "ra": query.ra,
                    "dec": query.dec,
                    "radius_arcsec": query.radius_arcsec,
                },
                "galaxy_catalogs": {"url": "/galaxies", **galaxies},
                "spatial_catalogs": {
                    "url": "/spatial_catalogs",
                    "match_type": "position falls inside the catalog region",
                    **spatial,
                },
            }
        )

    def search_galaxies(self, query):
        with self.Session() as session:
            data = get_galaxies(
                session,
                ra=str(query.ra),
                dec=str(query.dec),
                radius=str(query.radius_arcsec / 3600),
                num_per_page=query.limit,
                sort_by="separation",
                sort_order="asc",
            )
            catalogs = get_galaxies(
                session, catalog_names_only=True, include_catalog_info=True
            )
        catalog_by_id = {catalog["catalog_id"]: catalog for catalog in catalogs}
        matches = []
        for row in data["galaxies"]:
            catalog = catalog_by_id.get(row["catalog_id"], {})
            matches.append(
                {
                    "name": row["name"],
                    "ra": row["ra"],
                    "dec": row["dec"],
                    "redshift": row.get("redshift"),
                    "catalog": catalog.get("catalog_name"),
                    "catalog_url": catalog.get("catalog_url"),
                    "separation_arcsec": row["separation_arcsec"],
                }
            )
        return {
            "catalogs_searched": sorted(
                catalog["catalog_name"] for catalog in catalogs
            ),
            "truncated": data["totalMatches"] > len(matches),
            "matches": matches,
        }


class SpatialCatalogASCIIFileHandler(BaseHandler):
    @permissions(["Upload data"])
    async def post(
        self, *, body: SpatialCatalogASCIIFilePostBody = None
    ) -> SpatialCatalogASCIIFilePostResponse:
        """
        ---
        summary: Upload a Spatial Catalog from ASCII file
        description: Upload spatial catalog from ASCII file
        tags:
          - spatial catalogs
        """

        body = self.parse_body(SpatialCatalogASCIIFilePostBody)
        catalog_data = body.catalogData
        catalog_name = body.catalogName

        if catalog_data is None:
            return self.error(message="Missing catalog_data")

        try:
            catalog_data = pd.read_table(StringIO(catalog_data), sep=",").to_dict(
                orient="list"
            )
        except Exception as e:
            return self.error(f"Unable to read in galaxy file: {e}")

        if catalog_name is None:
            return self.error("catalog_name is a required parameter.")
        if catalog_data is None:
            return self.error("catalog_data is a required parameter.")

        return await _validate_and_ingest_spatial_catalog(
            self, catalog_name, catalog_data, body.group_ids
        )
