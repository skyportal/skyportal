import numpy as np
import sqlalchemy as sa

from skyportal.models import Annotation, Obj, Source
from skyportal.utils.calculations import radec2lb

from ...models.annotation import OBSERVATION_LOG_ORIGIN
from .common import (
    CORE_COLUMNS,
    DEFAULT_PLOT,
    DEFAULT_TABLE_COLUMNS,
    GBTDS_COLUMN,
    MICROLENSING_BASE_DEFAULT_PARAMETERS,
    MICROLENSING_ORIGIN_PRIORITY,
    MICROLENSING_TABLE_COLUMNS,
    flatten_annotation_payload,
    infer_column_metadata,
)


async def _build_source_rows(session, accessible_source_ids):
    source_stmt = (
        sa.select(
            Obj.id.label("obj_id"),
            Obj.ra,
            Obj.dec,
            Obj.origin,
            Obj.redshift,
            Obj.redshift_error,
            Obj.redshift_origin,
            Obj.score,
            Obj.tns_name,
            Obj.host_id,
            Obj.transient,
            Obj.varstar,
            Obj.is_roid,
            Obj.alias,
        )
        .join(accessible_source_ids, Obj.id == accessible_source_ids.c.obj_id)
        .order_by(Obj.id.asc())
    )

    rows = (await session.execute(source_stmt)).mappings().all()
    if not rows:
        return []

    ras = np.array([row["ra"] for row in rows], dtype=float)
    decs = np.array([row["dec"] for row in rows], dtype=float)
    gal_l, gal_b = radec2lb(ras, decs)

    source_rows = []
    for index, row in enumerate(rows):
        source_rows.append(
            {
                "obj_id": row["obj_id"],
                "ra": row["ra"],
                "dec": row["dec"],
                "l": float(gal_l[index]),
                "b": float(gal_b[index]),
                "origin": row["origin"],
                "redshift": row["redshift"],
                "redshift_error": row["redshift_error"],
                "redshift_origin": row["redshift_origin"],
                "score": row["score"],
                "tns_name": row["tns_name"],
                "host_id": row["host_id"],
                "transient": row["transient"],
                "varstar": row["varstar"],
                "is_roid": row["is_roid"],
                "alias": ", ".join(row["alias"]) if row["alias"] else None,
            }
        )
    return source_rows


async def _merge_annotations(session, user, accessible_source_ids, rows_by_id):
    accessible_annotation_ids = Annotation.select(
        user, columns=[Annotation.id]
    ).subquery()

    annotation_stmt = (
        sa.select(
            Annotation.obj_id,
            Annotation.origin,
            Annotation.data,
            Annotation.created_at,
        )
        .join(
            accessible_annotation_ids, Annotation.id == accessible_annotation_ids.c.id
        )
        .where(
            ~Annotation.origin.startswith(OBSERVATION_LOG_ORIGIN),
            ~Annotation.origin.startswith("Epoch astrometry/"),
            ~Annotation.origin.startswith("MNTLEAF_ASTROMETRY_"),
            Annotation.obj_id.in_(sa.select(accessible_source_ids.c.obj_id)),
        )
        .order_by(
            Annotation.obj_id.asc(), Annotation.created_at.asc(), Annotation.id.asc()
        )
    )

    # Rows share one string per column name, which keeps the cached pickle small.
    annotation_columns = {}
    for annotation in (await session.execute(annotation_stmt)).mappings():
        row = rows_by_id.get(annotation["obj_id"])
        if row is None:
            continue
        flattened = flatten_annotation_payload(annotation["data"], annotation["origin"])
        for key, value in flattened.items():
            row[annotation_columns.setdefault(key, key)] = value
    return sorted(annotation_columns)


def _terminal_key(column_name):
    return column_name.split(".")[-1]


def _default_parameter_names(annotation_columns):
    bagle_parameters = {
        _terminal_key(column)
        for column in annotation_columns
        if column.startswith("BAGLE.")
    }
    return sorted(set(MICROLENSING_BASE_DEFAULT_PARAMETERS) | bagle_parameters)


def _apply_default_microlensing_columns(rows, annotation_columns):
    derived_columns = []
    if not rows:
        return derived_columns

    default_parameters = _default_parameter_names(annotation_columns)
    parameter_matches = {
        parameter: [
            sorted(
                (
                    column
                    for column in annotation_columns
                    if column.startswith(f"{origin}.")
                    and _terminal_key(column) == parameter
                ),
                key=lambda column: (column.count("."), column),
            )
            for origin in MICROLENSING_ORIGIN_PRIORITY
        ]
        for parameter in default_parameters
    }

    for parameter in default_parameters:
        if not any(parameter_matches[parameter]):
            continue
        default_column = f"default.{parameter}"
        derived_columns.append(default_column)
        for row in rows:
            row[default_column] = None
            for origin_matches in parameter_matches[parameter]:
                value = next(
                    (
                        row[column]
                        for column in origin_matches
                        if row.get(column) is not None
                    ),
                    None,
                )
                if value is not None:
                    row[default_column] = value
                    break

    return derived_columns


def default_table_columns(columns, fallback_columns):
    """The core columns plus the microlensing parameters present, else the first few fallbacks."""
    preferred = [column for column in MICROLENSING_TABLE_COLUMNS if column in columns]
    extra = preferred or fallback_columns[:4]
    return DEFAULT_TABLE_COLUMNS + [
        column for column in extra if column not in DEFAULT_TABLE_COLUMNS
    ]


def default_filters(rows, columns):
    """Open a microlensing sample on its Roman GBTDS events, and on OGLE when it has OGLE sources."""
    if GBTDS_COLUMN not in columns:
        return []
    filters = [{"column": GBTDS_COLUMN, "op": "=", "value": "True"}]
    if any(row.get("origin") == "OGLE" for row in rows):
        filters.append({"column": "origin", "op": "=", "value": "OGLE"})
    return filters


async def build_source_explorer_dataset(session, user, group_ids):
    accessible_source_ids = (
        Source.select(user, columns=[Source.obj_id])
        .where(Source.active.is_(True), Source.group_id.in_(group_ids))
        .distinct()
        .subquery()
    )
    rows = await _build_source_rows(session, accessible_source_ids)
    rows_by_id = {row["obj_id"]: row for row in rows}
    annotation_columns = await _merge_annotations(
        session, user, accessible_source_ids, rows_by_id
    )
    default_microlensing_columns = _apply_default_microlensing_columns(
        rows, annotation_columns
    )

    columns = (
        CORE_COLUMNS
        + [
            column
            for column in default_microlensing_columns
            if column not in CORE_COLUMNS
        ]
        + [column for column in annotation_columns if column not in CORE_COLUMNS]
    )
    column_metadata, numeric_columns = infer_column_metadata(rows, columns)

    return {
        "columns": columns,
        "column_metadata": column_metadata,
        "numeric_columns": numeric_columns,
        "default_table_columns": default_table_columns(
            columns, default_microlensing_columns or annotation_columns
        ),
        "default_filters": default_filters(rows, columns),
        "default_plot": DEFAULT_PLOT,
        "rows": rows,
        "total_rows": len(rows),
    }
