"""Bulk import point catalogs: SIMBAD's basic and ident exports, or a points CSV."""

import csv
import math
from contextlib import nullcontext
from itertools import batched, islice

import numpy as np
import sqlalchemy as sa
from astropy import units as u
from healpix_alchemy.constants import HPX

from ..models import (
    CatalogIdentifier,
    CatalogPoint,
    CatalogPointRelease,
    SpatialCatalog,
)
from .catalog_groups import groups_for_ids
from .naive_datetime import utcnow_naive

SIMBAD = "SIMBAD"
SIMBAD_URL = "https://simbad.cds.unistra.fr/simbad/"
COPY_BATCH_ROWS = 1_000_000
COPY_POINTS = """COPY catalog_points
    (release_id, external_id, name, ra, dec, object_type, redshift,
     coordinate_bibcode, created_at, modified, healpix) FROM STDIN"""


class LeaseLost(Exception):
    pass


def csv_rows(source, required):
    path = (
        getattr(source, "name", "uploaded CSV") if hasattr(source, "read") else source
    )
    context = (
        nullcontext(source)
        if hasattr(source, "read")
        else open(source, encoding="utf-8-sig", newline="")
    )
    with context as stream:
        reader = csv.DictReader(stream)
        missing = set(required).difference(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path}: missing columns {', '.join(sorted(missing))}")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"{path}: malformed row at line {reader.line_num}")
            yield {key: value.strip() for key, value in row.items()}


def position(row, label, required=False):
    ra, dec = (float(row[key]) if row[key] else None for key in ("ra", "dec"))
    if ra is None and dec is None and not required:
        return None, None
    if not (ra is not None and dec is not None and 0 <= ra < 360 and -90 <= dec <= 90):
        raise ValueError(f"Invalid coordinates for {label}")
    return ra, dec


def optional_float(row, column):
    return float(row[column]) if row.get(column) else None


def simbad_record(row):
    """(external_id, name, ra, dec, object_type, redshift, coordinate_bibcode)"""
    label = f"SIMBAD oid {row['oid']}"
    ra, dec = position(row, label)
    redshift = optional_float(row, "rvz_redshift")
    if not row["main_id"] or (redshift is not None and not math.isfinite(redshift)):
        raise ValueError(f"Invalid metadata for {label}")
    object_type = row.get("otype") or None
    bibcode = row.get("coo_bibcode") or None
    return str(int(row["oid"])), row["main_id"], ra, dec, object_type, redshift, bibcode


def points_record(row):
    """Each name is its point's external ID, so names must be unique."""
    if not row["name"]:
        raise ValueError("Empty point name")
    label = f"point {row['name']}"
    ra, dec = position(row, label, required=True)
    redshift = optional_float(row, "redshift")
    if redshift is not None and not math.isfinite(redshift):
        raise ValueError(f"Invalid redshift for {label}")
    object_type = row.get("object_type") or None
    return row["name"], row["name"], ra, dec, object_type, redshift, None


def point_rows(source, columns, record, release_id, now, skip=0):
    rows = islice(csv_rows(source, columns), skip, None)
    for batch in batched(rows, 10_000):
        records = [record(row) for row in batch]
        located = [index for index, item in enumerate(records) if item[2] is not None]
        pixels = {}
        if located:
            ras, decs = np.array([records[index][2:4] for index in located]).T
            pixels = dict(
                zip(located, HPX.lonlat_to_healpix(ras * u.deg, decs * u.deg))
            )
        for index, item in enumerate(records):
            pixel = pixels.get(index)
            yield (
                release_id,
                *item,
                now,
                now,
                int(pixel) if pixel is not None else None,
            )


def identifier_rows(path, release_id, now, skip=0):
    for row in islice(csv_rows(path, ("oidref", "id")), skip, None):
        if not row["id"]:
            raise ValueError("Empty SIMBAD identifier")
        yield release_id, str(int(row["oidref"])), row["id"], now, now


def copy_rows(session, statement, rows, progress, key, save_progress):
    """COPY and commit in batches to bound the transaction and its foreign key checks."""
    rows = iter(rows)
    for first in rows:
        count = 1
        with (
            session.connection().connection.cursor() as cursor,
            cursor.copy(statement) as copy,
        ):
            copy.write_row(first)
            for row in islice(rows, COPY_BATCH_ROWS - 1):
                copy.write_row(row)
                count += 1
        progress[key] += count
        progress["rows_loaded"] += count
        save_progress(progress)
        session.commit()


def copy_main_names(session, release_id, now, progress, save_progress):
    """Canonical names resolve even when omitted from the identifier export."""
    statement = sa.text("""
        WITH batch AS (
            SELECT release_id, external_id, name FROM catalog_points
            WHERE release_id = :release_id AND external_id > :after
            ORDER BY external_id LIMIT :size
        ), inserted AS (
            INSERT INTO catalog_identifiers
                (release_id, external_id, name, created_at, modified)
            SELECT release_id, external_id, name, :now, :now FROM batch
            ON CONFLICT (release_id, name, external_id) DO NOTHING
        )
        SELECT max(external_id) FROM batch
    """)
    while True:
        after = session.scalar(
            statement,
            {
                "release_id": release_id,
                "after": progress["names_after"],
                "size": COPY_BATCH_ROWS,
                "now": now,
            },
        )
        if after is None:
            session.commit()
            return
        progress["names_after"] = after
        save_progress(progress)
        session.commit()


def lock_catalog(session, catalog_name):
    session.execute(
        sa.select(
            sa.func.pg_advisory_xact_lock(sa.func.hashtext(f"catalog:{catalog_name}"))
        )
    )


def activate_release(session, catalog_name, catalog_id, release_id, **values):
    # A release can be too small a share of these tables to trigger autoanalyze.
    # Without statistics for it, name lookups rescan the release once per point.
    session.execute(sa.text("ANALYZE catalog_points, catalog_identifiers"))
    lock_catalog(session, catalog_name)
    session.execute(
        sa.update(CatalogPointRelease)
        .where(
            CatalogPointRelease.catalog_id == catalog_id,
            CatalogPointRelease.active,
            CatalogPointRelease.id != release_id,
        )
        .values(active=False)
    )
    activated = session.execute(
        sa.update(CatalogPointRelease)
        .where(CatalogPointRelease.id == release_id)
        .values(active=True, **values)
    )
    if activated.rowcount != 1:
        raise ValueError(f"The {catalog_name} release was deleted while loading")
    session.commit()
    return session.get(CatalogPointRelease, release_id)


def import_release(
    session,
    catalog_name,
    url,
    version,
    load,
    *,
    group_ids=None,
    allow_existing=True,
    before_activation=None,
    progress=None,
    save_progress=None,
):
    """Load a release in committed batches, then activate it.

    ``load(session, release_id, now, progress, save_progress)`` copies the rows.
    The release stays inactive until fully loaded and is deleted if loading fails.
    Releases are immutable. Reusing a version activates the previously loaded
    release. ``progress`` resumes from what ``save_progress`` recorded with each
    committed batch. The session must not be inside a ``begin()`` block.
    """
    if not version.strip():
        raise ValueError(f"A {catalog_name} release version is required")
    progress = dict(progress or {})
    save_progress = save_progress or (lambda progress: None)
    lock_catalog(session, catalog_name)
    catalog = session.scalar(
        sa.select(SpatialCatalog).where(SpatialCatalog.catalog_name == catalog_name)
    )
    created = catalog is None
    if created:
        catalog = SpatialCatalog(
            catalog_name=catalog_name,
            kind="point",
            url=url,
            groups=groups_for_ids(session, group_ids),
        )
        session.add(catalog)
        session.flush()
    elif catalog.kind != "point":
        raise ValueError(
            f"The name {catalog_name} is already used by a footprint catalog"
        )
    elif group_ids is not None and set(group_ids) != {
        group.id for group in catalog.groups
    }:
        raise ValueError(f"{catalog_name} refresh must preserve the catalog's groups")
    catalog_id = catalog.id

    release = session.scalar(
        sa.select(CatalogPointRelease).where(
            CatalogPointRelease.catalog_id == catalog_id,
            CatalogPointRelease.version == version,
        )
    )
    resumed = release is not None and release.id == progress.get("release_id")
    if resumed and release.active:
        session.commit()
        return release
    if not resumed:
        if release is not None and not release.active and not release.entries_count:
            # Left behind by an interrupted load.
            session.execute(
                sa.delete(CatalogPointRelease).where(
                    CatalogPointRelease.id == release.id
                )
            )
            release = None
        if release is not None and not allow_existing:
            raise ValueError(f"{catalog_name} release {version} already exists")
        if release is not None:
            return activate_release(session, catalog_name, catalog_id, release.id)
        release = CatalogPointRelease(catalog_id=catalog_id, version=version)
        session.add(release)
        session.flush()
        progress = {
            "release_id": release.id,
            "points": 0,
            "identifiers": 0,
            "names_after": "",
            "rows_loaded": 0,
        }
    release_id = release.id
    save_progress(progress)
    session.commit()
    try:
        now = utcnow_naive()
        load(session, release_id, now, progress, save_progress)
        copy_main_names(session, release_id, now, progress, save_progress)
        if before_activation is not None:
            before_activation()
        return activate_release(
            session,
            catalog_name,
            catalog_id,
            release_id,
            entries_count=progress["points"],
        )
    except LeaseLost:
        raise
    except Exception:
        session.rollback()
        session.execute(
            sa.delete(CatalogPointRelease).where(CatalogPointRelease.id == release_id)
        )
        if created:
            session.execute(
                sa.delete(SpatialCatalog).where(
                    SpatialCatalog.id == catalog_id,
                    ~sa.exists().where(CatalogPointRelease.catalog_id == catalog_id),
                )
            )
        session.commit()
        raise


def import_simbad(session, basic, ident, version, **options):
    """Load a SIMBAD release from matched ``basic`` and ``ident`` CSV exports."""

    def load(session, release_id, now, progress, save_progress):
        columns = ("oid", "main_id", "ra", "dec")
        points = point_rows(
            basic, columns, simbad_record, release_id, now, progress["points"]
        )
        copy_rows(session, COPY_POINTS, points, progress, "points", save_progress)
        copy_rows(
            session,
            """COPY catalog_identifiers
            (release_id, external_id, name, created_at, modified) FROM STDIN""",
            identifier_rows(ident, release_id, now, progress["identifiers"]),
            progress,
            "identifiers",
            save_progress,
        )
        if not progress["points"] or not progress["identifiers"]:
            raise ValueError("Both SIMBAD exports must contain data")

    return import_release(session, SIMBAD, SIMBAD_URL, version, load, **options)


def import_points(session, points, catalog_name, version, *, url=None, **options):
    """Load a release of a named point catalog from one CSV.

    The CSV needs ``name``, ``ra`` and ``dec`` and may add ``object_type`` and
    ``redshift``. Every row needs a unique name and a position.
    """
    if catalog_name.casefold() == SIMBAD.casefold():
        raise ValueError("Load SIMBAD from its basic and ident exports")

    def load(session, release_id, now, progress, save_progress):
        rows = point_rows(
            points,
            ("name", "ra", "dec"),
            points_record,
            release_id,
            now,
            progress["points"],
        )
        copy_rows(session, COPY_POINTS, rows, progress, "points", save_progress)
        if not progress["points"]:
            raise ValueError(f"The {catalog_name} points file has no rows")

    return import_release(session, catalog_name, url, version, load, **options)
