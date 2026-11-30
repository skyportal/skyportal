"""Load prepared Galaxy rows using the database bulk-copy path."""

from uuid import uuid4

import pandas as pd
import sqlalchemy as sa
from astropy import units as u
from healpix_alchemy.constants import HPX

from ..models import GalaxyCatalog
from .catalog_groups import groups_for_ids
from .catalog_import import COPY_BATCH_ROWS, LeaseLost
from .naive_datetime import utcnow_naive

REQUIRED_COLUMNS = ("name", "ra", "dec")
TEXT_COLUMNS = ("name", "alt_name")
DATA_COLUMNS = (
    *REQUIRED_COLUMNS,
    "alt_name",
    "distmpc",
    "distmpc_unc",
    "redshift",
    "redshift_error",
    "sfr_fuv",
    "sfr_w4",
    "mstar",
    "magb",
    "magk",
    "mag_fuv",
    "mag_nuv",
    "mag_w1",
    "mag_w2",
    "mag_w3",
    "mag_w4",
    "a",
    "b2a",
    "pa",
    "btc",
)
COPY_COLUMNS = (*DATA_COLUMNS, "catalog_id", "healpix", "created_at", "modified")


def galaxy_chunks(source):
    """Yield the number of input rows and the valid rows of each chunk."""
    dtypes = {key: "string" if key in TEXT_COLUMNS else float for key in DATA_COLUMNS}
    with pd.read_csv(
        source,
        chunksize=100_000,
        usecols=lambda name: name in DATA_COLUMNS,
        dtype=dtypes,
        keep_default_na=False,
        na_values=[""],
    ) as chunks:
        for chunk in chunks:
            missing = set(REQUIRED_COLUMNS) - set(chunk.columns)
            if missing:
                raise ValueError(
                    f"Missing Galaxy columns: {', '.join(sorted(missing))}"
                )
            names = chunk["name"].str.strip()
            valid = (
                names.notna()
                & (names != "")
                & chunk["ra"].ge(0)
                & chunk["ra"].lt(360)
                & chunk["dec"].between(-90, 90)
            )
            for key in ("distmpc", "distmpc_unc", "redshift_error"):
                if key in chunk:
                    valid &= ~chunk[key].lt(0)
            rows = chunk.loc[valid].reindex(columns=DATA_COLUMNS)
            rows["name"] = names.loc[valid]
            yield len(chunk), rows


def copy_galaxies(session, source, progress, save_progress):
    """COPY and commit in batches so no transaction spans the whole catalog."""
    quoted = ", ".join(f'"{column}"' for column in COPY_COLUMNS)
    statement = f"COPY galaxys ({quoted}) FROM STDIN WITH (FORMAT csv)"
    now = utcnow_naive()
    skip = progress["rows_read"]
    chunks = galaxy_chunks(source)
    finished = False
    while not finished:
        written = 0
        with (
            session.connection().connection.cursor() as cursor,
            cursor.copy(statement) as copy,
        ):
            for read, rows in chunks:
                if skip > 0:
                    skip -= read
                    continue
                progress["rows_read"] += read
                progress["rows_skipped"] += read - len(rows)
                if rows.empty:
                    continue
                written += len(rows)
                progress["rows_loaded"] += len(rows)
                progress["negative_redshifts"] += int(rows["redshift"].lt(0).sum())
                rows["catalog_id"] = progress["catalog_id"]
                rows["created_at"] = now
                rows["modified"] = now
                rows["healpix"] = HPX.lonlat_to_healpix(
                    rows["ra"].to_numpy() * u.deg, rows["dec"].to_numpy() * u.deg
                )
                copy.write(
                    rows.to_csv(
                        columns=COPY_COLUMNS, index=False, header=False, na_rep=""
                    )
                )
                if written >= COPY_BATCH_ROWS:
                    break
            else:
                finished = True
        save_progress(progress)
        session.commit()


def check_new_name(session, catalog_name):
    if session.scalar(
        sa.select(GalaxyCatalog.id).where(GalaxyCatalog.name == catalog_name)
    ):
        raise ValueError(f"Galaxy catalog {catalog_name} already exists")


def import_galaxies(
    session,
    source,
    catalog_name,
    *,
    group_ids=None,
    before_publish=None,
    progress=None,
    save_progress=None,
):
    """Load into a hidden catalog in committed batches, then rename it to catalog_name.

    ``progress`` resumes from what ``save_progress`` recorded with each committed
    batch. The caller commits the publication. The session must not be inside a
    ``begin()`` block.
    """
    if not catalog_name.strip():
        raise ValueError("A Galaxy catalog name is required")
    progress = dict(progress or {})
    save_progress = save_progress or (lambda progress: None)
    catalog_id = progress.get("catalog_id")
    if catalog_id is None or session.get(GalaxyCatalog, catalog_id) is None:
        check_new_name(session, catalog_name)
        catalog = GalaxyCatalog(name=f"{catalog_name} (loading {uuid4()})")
        session.add(catalog)
        session.flush()
        catalog_id = catalog.id
        progress = {
            "catalog_id": catalog_id,
            "rows_read": 0,
            "rows_loaded": 0,
            "rows_skipped": 0,
            "negative_redshifts": 0,
        }
        save_progress(progress)
        session.commit()
    try:
        copy_galaxies(session, source, progress, save_progress)
        if not progress["rows_loaded"]:
            raise ValueError("No valid Galaxy rows to import")
        duplicate = session.scalar(
            sa.text("""
                SELECT name FROM galaxys WHERE catalog_id = :catalog_id
                GROUP BY name HAVING count(*) > 1 LIMIT 1
            """),
            {"catalog_id": catalog_id},
        )
        if duplicate is not None:
            raise ValueError(f"Duplicate Galaxy name in {catalog_name}: {duplicate}")
        if before_publish is not None:
            before_publish()
        check_new_name(session, catalog_name)
        catalog = session.get(GalaxyCatalog, catalog_id)
        catalog.name = catalog_name
        catalog.groups = groups_for_ids(session, group_ids)
        session.flush()
    except LeaseLost:
        raise
    except Exception:
        session.rollback()
        session.execute(sa.delete(GalaxyCatalog).where(GalaxyCatalog.id == catalog_id))
        session.commit()
        raise
    return (
        progress["rows_loaded"],
        progress["negative_redshifts"],
        progress["rows_skipped"],
    )
