import json
import math

import numpy as np

SUPPORTED_FILTER_OPERATORS = [">", "<", "=", ">=", "<=", "between", "contains"]
MICROLENSING_ORIGIN_PRIORITY = ["BAGLE", "OGLE", "MOA", "KMTNET", "PRIME", "PUZLE"]
MICROLENSING_BASE_DEFAULT_PARAMETERS = [
    "t0",
    "t0_err",
    "tE",
    "tE_err",
    "piE",
    "piE_err",
    "rho",
    "rho_err",
]

CORE_COLUMNS = [
    "obj_id",
    "ra",
    "dec",
    "l",
    "b",
    "origin",
    "redshift",
    "redshift_error",
    "redshift_origin",
    "score",
    "tns_name",
    "host_id",
    "transient",
    "varstar",
    "is_roid",
    "alias",
]

DEFAULT_TABLE_COLUMNS = [
    "obj_id",
    "ra",
    "dec",
    "l",
    "b",
]
# Shown by default when a team's annotations include them.
MICROLENSING_TABLE_COLUMNS = [
    "default.t0",
    "default.tE",
    "default.piE",
    "default.rho",
    "Roman.Roman_GBTDS",
]
GBTDS_COLUMN = "Roman.Roman_GBTDS"
DEFAULT_PLOT = {"x": "l", "y": "b"}


def coerce_json_value(value):
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return json.dumps(value, sort_keys=True)


def flatten_annotation_payload(data, prefix):
    flattened = {}
    for key, value in (data or {}).items():
        nested_key = f"{prefix}.{key}"
        if isinstance(value, dict):
            flattened.update(flatten_annotation_payload(value, nested_key))
        else:
            flattened[nested_key] = coerce_json_value(value)
    return flattened


def is_numeric(value):
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(
        value, bool
    )


def infer_column_metadata(rows, columns):
    counts = dict.fromkeys(columns, 0)
    numeric = dict.fromkeys(columns, True)
    boolean = dict.fromkeys(columns, True)
    for row in rows:
        for column, value in row.items():
            if column not in counts or value is None:
                continue
            counts[column] += 1
            numeric[column] &= is_numeric(value)
            boolean[column] &= isinstance(value, bool)

    metadata = []
    numeric_columns = []
    for column in columns:
        count = counts[column]
        column_is_numeric = bool(count) and numeric[column]
        if column_is_numeric:
            numeric_columns.append(column)
        if not count:
            column_type = "unknown"
        elif column_is_numeric:
            column_type = "number"
        elif boolean[column]:
            column_type = "boolean"
        else:
            column_type = "string"
        metadata.append(
            {
                "name": column,
                "type": column_type,
                "numeric": column_is_numeric,
                "nullable": count != len(rows),
            }
        )
    return metadata, numeric_columns


def sort_rows(rows, sort_by=None, sort_order="asc"):
    if not sort_by:
        return list(rows)

    reverse = sort_order == "desc"

    def key(row):
        value = row.get(sort_by)
        if value is None:
            return (1, 0)
        if is_numeric(value):
            if isinstance(value, float) and math.isnan(value):
                return (1, 0)
            return (0, float(value))
        return (0, str(value).lower())

    sorted_rows = sorted(rows, key=key)
    non_null_rows = [row for row in sorted_rows if row.get(sort_by) is not None]
    null_rows = [row for row in sorted_rows if row.get(sort_by) is None]
    if reverse:
        non_null_rows.reverse()
    return non_null_rows + null_rows


def downsample_rows(rows, sample_size):
    if sample_size is None or sample_size <= 0 or len(rows) <= sample_size:
        return list(rows)

    indexes = np.linspace(0, len(rows) - 1, num=sample_size, dtype=int)
    return [rows[index] for index in indexes]


def parse_numeric(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float, np.integer, np.floating)):
        if isinstance(value, float) and math.isnan(value):
            return None
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def apply_filters(rows, filters, metadata_by_name):
    if not filters:
        return list(rows)

    def passes_filter(row, filter_item):
        column = filter_item.get("column")
        op = filter_item.get("op")
        value = row.get(column)
        if value is None:
            return False

        column_type = metadata_by_name.get(column, {}).get("type")

        if op == "contains":
            return str(filter_item.get("value", "")).lower() in str(value).lower()

        if op == "between":
            if column_type != "number":
                return False
            numeric_value = parse_numeric(value)
            min_value = parse_numeric(filter_item.get("value"))
            max_value = parse_numeric(filter_item.get("value2"))
            if numeric_value is None or min_value is None or max_value is None:
                return False
            low, high = sorted((min_value, max_value))
            return low <= numeric_value <= high

        if column_type == "number":
            left = parse_numeric(value)
            right = parse_numeric(filter_item.get("value"))
            if left is None or right is None:
                return False
        else:
            left = str(value)
            right = str(filter_item.get("value", ""))

        if op == ">":
            return left > right
        if op == "<":
            return left < right
        if op == "=":
            return left == right
        if op == ">=":
            return left >= right
        if op == "<=":
            return left <= right
        return False

    filtered_rows = []
    for row in rows:
        if all(passes_filter(row, filter_item) for filter_item in filters):
            filtered_rows.append(row)
    return filtered_rows
