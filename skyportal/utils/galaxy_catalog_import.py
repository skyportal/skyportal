"""Load prepared Galaxy rows using the database bulk-copy path."""

import pandas as pd
import sqlalchemy as sa
from astropy import units as u
from healpix_alchemy.constants import HPX
from sqlalchemy.dialects.postgresql import ARRAY

from ..models import Galaxy, GalaxyCatalog, Obj
from .catalog_groups import groups_for_ids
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
READ_ROWS = 100_000
COPY_BATCH_ROWS = 500_000
DELETE_BATCH_ROWS = 100_000


def any_of(column, values, item_type):
    # One array parameter, since PostgreSQL caps a statement at 65,535 parameters.
    return column == sa.any_(sa.literal(list(values), ARRAY(item_type)))


def lock_catalog(session, catalog_name):
    session.execute(
        sa.select(
            sa.func.pg_advisory_xact_lock(sa.func.hashtext(f"galaxy:{catalog_name}"))
        )
    )


def delete_load(session, catalog_id, created_at):
    """Delete one load's rows in committed batches.

    Sources linked to these galaxies as hosts are unlinked first, because the
    host foreign key would otherwise delete them too.
    """
    while True:
        ids = session.scalars(
            sa.select(Galaxy.id)
            .where(Galaxy.catalog_id == catalog_id, Galaxy.created_at == created_at)
            .limit(DELETE_BATCH_ROWS)
        ).all()
        if ids:
            session.execute(
                sa.update(Obj)
                .where(any_of(Obj.host_id, ids, sa.Integer))
                .values(host_id=None)
                .execution_options(synchronize_session=False)
            )
            session.execute(
                sa.delete(Galaxy)
                .where(any_of(Galaxy.id, ids, sa.Integer))
                .execution_options(synchronize_session=False)
            )
        session.commit()
        if len(ids) < DELETE_BATCH_ROWS:
            return


def refresh_statistics(session):
    """Re-sample the columns the batch duplicate check filters on.

    Without fresh statistics the planner takes a growing catalog for an empty
    one and scans all of its rows for every batch. A busy table only delays this,
    so a lock wait longer than a few seconds skips it.
    """
    try:
        session.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
        session.execute(sa.text("ANALYZE galaxys (catalog_id, name)"))
        session.commit()
    except sa.exc.OperationalError:
        session.rollback()


def valid_rows(chunk):
    missing = set(REQUIRED_COLUMNS) - set(chunk.columns)
    if missing:
        raise ValueError(f"Missing Galaxy columns: {', '.join(sorted(missing))}")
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
    return rows


def import_galaxies(
    session, path, catalog_name, *, group_ids=None, created_at=None, before_finish=None
):
    """Append a prepared CSV, committing every ``COPY_BATCH_ROWS`` rows.

    Every row is stamped with ``created_at``, which identifies the load. Rows are
    visible as each batch commits. A failed load deletes its rows, and the
    catalog if the load created it, before re-raising. Passing an interrupted
    load's ``created_at`` again replaces its rows. ``before_finish`` runs once
    every row is loaded; an exception from it fails the load. The session must
    not be inside a ``begin()`` block.
    """
    if not catalog_name.strip():
        raise ValueError("A Galaxy catalog name is required")
    created_at = created_at or utcnow_naive()
    lock_catalog(session, catalog_name)
    catalog = session.scalar(
        sa.select(GalaxyCatalog).where(GalaxyCatalog.name == catalog_name)
    )
    if catalog is None:
        catalog = GalaxyCatalog(
            name=catalog_name,
            groups=groups_for_ids(session, group_ids),
            created_at=created_at,
        )
        session.add(catalog)
        session.flush()
    elif group_ids is not None and set(group_ids) != {
        group.id for group in catalog.groups
    }:
        raise ValueError("Import must preserve the existing Galaxy catalog's groups")
    catalog_id = catalog.id
    session.commit()

    try:
        delete_load(session, catalog_id, created_at)
        counts = copy_galaxies(session, path, catalog_name, catalog_id, created_at)
        if before_finish is not None:
            before_finish()
        return counts
    except Exception:
        session.rollback()
        delete_load(session, catalog_id, created_at)
        # A catalog this load created, by its own timestamp, goes with its rows.
        session.execute(
            sa.delete(GalaxyCatalog).where(
                GalaxyCatalog.id == catalog_id,
                GalaxyCatalog.created_at == created_at,
                ~sa.exists().where(Galaxy.catalog_id == catalog_id),
            )
        )
        session.commit()
        raise


def copy_galaxies(session, path, catalog_name, catalog_id, created_at):
    quoted = ", ".join(f'"{column}"' for column in COPY_COLUMNS)
    statement = f"COPY galaxys ({quoted}) FROM STDIN WITH (FORMAT csv)"
    dtypes = {key: "string" if key in TEXT_COLUMNS else float for key in DATA_COLUMNS}
    count = 0
    skipped = 0
    blueshifted = 0
    with pd.read_csv(
        path,
        chunksize=READ_ROWS,
        usecols=lambda name: name in DATA_COLUMNS,
        dtype=dtypes,
        keep_default_na=False,
        na_values=[""],
    ) as reader:
        chunks = iter(reader)
        chunk = next(chunks, None)
        while chunk is not None:
            # Holding the lock per batch keeps concurrent loads' duplicate checks apart.
            lock_catalog(session, catalog_name)
            names = []
            batch_rows = 0
            with (
                session.connection().connection.cursor() as cursor,
                cursor.copy(statement) as copy,
            ):
                while chunk is not None and batch_rows < COPY_BATCH_ROWS:
                    batch_rows += len(chunk)
                    rows = valid_rows(chunk)
                    skipped += len(chunk) - len(rows)
                    chunk = next(chunks, None)
                    if rows.empty:
                        continue
                    count += len(rows)
                    blueshifted += int(rows["redshift"].lt(0).sum())
                    names.extend(rows["name"].tolist())
                    rows["catalog_id"] = catalog_id
                    rows["created_at"] = created_at
                    rows["modified"] = created_at
                    rows["healpix"] = HPX.lonlat_to_healpix(
                        rows["ra"].to_numpy() * u.deg, rows["dec"].to_numpy() * u.deg
                    )
                    copy.write(
                        rows.to_csv(
                            columns=COPY_COLUMNS, index=False, header=False, na_rep=""
                        )
                    )
            if names:
                duplicate = session.scalar(
                    sa.select(Galaxy.name)
                    .where(
                        Galaxy.catalog_id == catalog_id,
                        any_of(Galaxy.name, names, sa.String),
                    )
                    .group_by(Galaxy.name)
                    .having(sa.func.count() > 1)
                    .limit(1)
                )
                if duplicate is not None:
                    raise ValueError(
                        f"Duplicate Galaxy name in {catalog_name}: {duplicate}"
                    )
            session.commit()
            refresh_statistics(session)
    if not count:
        raise ValueError("No valid Galaxy rows to import")
    return count, blueshifted, skipped
