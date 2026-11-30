"""Bulk import a pair of SIMBAD basic and ident CSV exports."""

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

SIMBAD_URL = "https://simbad.cds.unistra.fr/simbad/"
COPY_BATCH_ROWS = 1_000_000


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


def point_rows(path, release_id, now, skip=0):
    rows = islice(csv_rows(path, ("oid", "main_id", "ra", "dec")), skip, None)
    for batch in batched(rows, 10_000):
        positions = []
        pixels = {}
        records = []
        for index, row in enumerate(batch):
            ra, dec = (float(row[key]) if row[key] else None for key in ("ra", "dec"))
            if ra is not None or dec is not None:
                if not (
                    ra is not None
                    and dec is not None
                    and 0 <= ra < 360
                    and -90 <= dec <= 90
                ):
                    raise ValueError(f"Invalid coordinates for SIMBAD oid {row['oid']}")
                positions.append((index, ra, dec))
            redshift = float(row["rvz_redshift"]) if row.get("rvz_redshift") else None
            if not row["main_id"] or (
                redshift is not None and not math.isfinite(redshift)
            ):
                raise ValueError(f"Invalid metadata for SIMBAD oid {row['oid']}")
            records.append(
                (
                    release_id,
                    str(int(row["oid"])),
                    row["main_id"],
                    ra,
                    dec,
                    row.get("otype") or None,
                    redshift,
                    row.get("coo_bibcode") or None,
                    now,
                    now,
                )
            )
        if positions:
            indices, ras, decs = np.asarray(positions).T
            pixels = dict(
                zip(
                    indices.astype(int),
                    HPX.lonlat_to_healpix(ras * u.deg, decs * u.deg),
                )
            )
        for index, record in enumerate(records):
            pixel = pixels.get(index)
            yield (*record, int(pixel) if pixel is not None else None)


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
    """Add canonical names as identifiers, one committed batch at a time.

    Canonical names resolve even when omitted from the identifier export.
    """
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


def lock_simbad(session):
    session.execute(
        sa.select(sa.func.pg_advisory_xact_lock(sa.func.hashtext("catalog:SIMBAD")))
    )


def activate_release(session, catalog_id, release_id, **values):
    lock_simbad(session)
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
        raise ValueError("The SIMBAD release was deleted while loading")
    session.commit()
    return session.get(CatalogPointRelease, release_id)


def import_simbad(
    session,
    basic,
    ident,
    version,
    *,
    group_ids=None,
    allow_existing=True,
    before_activation=None,
    progress=None,
    save_progress=None,
):
    """Load a release in committed batches, then activate it.

    The release stays inactive until fully loaded and is deleted if loading fails.
    Releases are immutable. Reusing a version activates the previously loaded
    release. ``progress`` resumes from what ``save_progress`` recorded with each
    committed batch. The session must not be inside a ``begin()`` block.
    """
    if not version.strip():
        raise ValueError("A SIMBAD release version is required")
    progress = dict(progress or {})
    save_progress = save_progress or (lambda progress: None)
    lock_simbad(session)
    catalog = session.scalar(
        sa.select(SpatialCatalog).where(SpatialCatalog.catalog_name == "SIMBAD")
    )
    created = catalog is None
    if created:
        catalog = SpatialCatalog(
            catalog_name="SIMBAD",
            kind="point",
            url=SIMBAD_URL,
            groups=groups_for_ids(session, group_ids),
        )
        session.add(catalog)
        session.flush()
    elif catalog.kind != "point":
        raise ValueError("The name SIMBAD is already used by a footprint catalog")
    elif group_ids is not None and set(group_ids) != {
        group.id for group in catalog.groups
    }:
        raise ValueError("SIMBAD refresh must preserve the catalog's groups")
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
            raise ValueError(f"SIMBAD release {version} already exists")
        if release is not None:
            return activate_release(session, catalog_id, release.id)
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
        copy_rows(
            session,
            """COPY catalog_points
            (release_id, external_id, name, ra, dec, object_type, redshift,
             coordinate_bibcode, created_at, modified, healpix) FROM STDIN""",
            point_rows(basic, release_id, now, progress["points"]),
            progress,
            "points",
            save_progress,
        )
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
        copy_main_names(session, release_id, now, progress, save_progress)
        if before_activation is not None:
            before_activation()
        return activate_release(
            session, catalog_id, release_id, entries_count=progress["points"]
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
