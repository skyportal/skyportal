import csv
import io
import json

from .common import (
    SUPPORTED_FILTER_OPERATORS,
    apply_filters,
    downsample_rows,
    sort_rows,
)


def _parse_columns_param(columns, default_columns):
    if not columns:
        return list(default_columns)
    return [column.strip() for column in columns.split(",") if column.strip()]


def _parse_filters_param(filters):
    if not filters:
        return []
    parsed = filters if isinstance(filters, list) else json.loads(filters)
    if not isinstance(parsed, list) or any(
        not isinstance(item, dict) for item in parsed
    ):
        raise ValueError("Filters must be an array of objects.")
    return parsed


def _shape_rows(rows, columns):
    return [[row.get(column) for column in columns] for row in rows]


def _get_filtered_sorted_rows(dataset, filters=None, sort_by=None, sort_order="asc"):
    parsed_filters = _parse_filters_param(filters)
    column_metadata = dataset.get("column_metadata") or [
        {"name": column, "type": "unknown"}
        for column in dataset.get("default_table_columns", [])
    ]
    metadata_by_name = {metadata["name"]: metadata for metadata in column_metadata}
    rows = apply_filters(dataset["rows"], parsed_filters, metadata_by_name)
    return sort_rows(rows, sort_by=sort_by, sort_order=sort_order)


def build_columns_payload(dataset):
    return {
        "columns": dataset["columns"],
        "columnMetadata": dataset["column_metadata"],
        "numericColumns": dataset["numeric_columns"],
        "defaultTableColumns": dataset["default_table_columns"],
        "defaultFilters": dataset.get("default_filters", []),
        "defaultPlot": dataset["default_plot"],
        "totalRows": dataset["total_rows"],
        "cachedAt": dataset.get("cached_at"),
        "filterOperators": SUPPORTED_FILTER_OPERATORS,
    }


def build_table_payload(
    dataset,
    columns=None,
    filters=None,
    sort_by=None,
    sort_order="asc",
    page_number=1,
    num_per_page=25,
    include_all=False,
    sample_size=None,
):
    requested_columns = _parse_columns_param(columns, dataset["default_table_columns"])
    all_rows = _get_filtered_sorted_rows(
        dataset,
        filters=filters,
        sort_by=sort_by,
        sort_order=sort_order,
    )

    if include_all:
        rows = downsample_rows(all_rows, sample_size)
    else:
        start = max(page_number - 1, 0) * num_per_page
        stop = start + num_per_page
        rows = all_rows[start:stop]

    return {
        "columns": requested_columns,
        "data": _shape_rows(rows, requested_columns),
        "totalRows": len(all_rows),
        "filters": _parse_filters_param(filters),
        "pageNumber": page_number,
        "numPerPage": num_per_page,
        "sortBy": sort_by,
        "sortOrder": sort_order,
        "includeAll": include_all,
        "cachedAt": dataset.get("cached_at"),
    }


def build_csv_bytes(
    dataset, columns=None, filters=None, sort_by=None, sort_order="asc"
):
    requested_columns = _parse_columns_param(columns, dataset["default_table_columns"])
    rows = _get_filtered_sorted_rows(
        dataset,
        filters=filters,
        sort_by=sort_by,
        sort_order=sort_order,
    )

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(requested_columns)
    for row in rows:
        writer.writerow([row.get(column) for column in requested_columns])
    return buffer.getvalue().encode("utf-8")
