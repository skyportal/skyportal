import asyncio
import io
from datetime import UTC, datetime
from functools import partial

from baselayer.app.access import auth_or_token

from ...utils.source_explorer.query import build_source_explorer_dataset
from ...utils.source_explorer.serialize import (
    build_columns_payload,
    build_csv_bytes,
    build_table_payload,
)
from ..base import BaseHandler

EXPLORER_SLOTS = asyncio.Semaphore(2)


class SourceExplorerHandler(BaseHandler):
    async def _run_explorer(self, kind, options=None):
        group_ids = [
            int(group_id)
            for group_id in self.get_query_argument("groupIDs", "").split(",")
            if group_id.strip()
        ]
        if not group_ids:
            raise ValueError("groupIDs is required")
        async with EXPLORER_SLOTS:
            async with self.AsyncSession() as session:
                dataset = await build_source_explorer_dataset(
                    session, session.user_or_token, group_ids
                )
            dataset["cached_at"] = datetime.now(UTC).isoformat()
            if kind in {"columns", "refresh"}:
                return build_columns_payload(dataset)
            serialize = build_csv_bytes if kind == "csv" else build_table_payload
            return await asyncio.to_thread(partial(serialize, dataset, **options))


def _to_int(value, default):
    if value in (None, ""):
        return default
    return int(value)


class SourceExplorerColumnsHandler(SourceExplorerHandler):
    @auth_or_token
    async def get(self):
        try:
            data = await self._run_explorer("columns")
            return self.success(data=data)
        except (TypeError, ValueError) as error:
            return self.error(f"Unable to build Source Explorer columns: {error}")


class SourceExplorerTableHandler(SourceExplorerHandler):
    @auth_or_token
    async def get(self):
        try:
            columns = self.get_query_argument("columns", None)
            filters = self.get_query_argument("filters", None)
            response_format = self.get_query_argument("format", None)
            sort_by = self.get_query_argument(
                "sortBy", self.get_query_argument("sort_by", None)
            )
            sort_order = self.get_query_argument(
                "sortOrder", self.get_query_argument("sort_order", "asc")
            )
            page_number = _to_int(
                self.get_query_argument(
                    "pageNumber", self.get_query_argument("page", 1)
                ),
                1,
            )
            num_per_page = _to_int(
                self.get_query_argument(
                    "numPerPage", self.get_query_argument("limit", 25)
                ),
                25,
            )
            include_all = (
                self.get_query_argument("includeAll", "false").lower() == "true"
            )
            sample_size = _to_int(self.get_query_argument("sampleSize", None), None)
            if sample_size is not None:
                sample_size = min(max(sample_size, 1), 10000)

            options = {
                "columns": columns,
                "filters": filters,
                "sort_by": sort_by,
                "sort_order": sort_order,
            }
            if response_format == "csv":
                csv_bytes = await self._run_explorer("csv", options)
                return await self.send_file(
                    data=io.BytesIO(csv_bytes),
                    filename="source_explorer.csv",
                    output_type="csv",
                )
            options.update(
                page_number=max(page_number, 1),
                num_per_page=min(max(num_per_page, 1), 1000),
                include_all=include_all,
                sample_size=sample_size or 10000,
            )
            data = await self._run_explorer("table", options)
            return self.success(data=data)
        except (TypeError, ValueError) as error:
            return self.error(f"Unable to build Source Explorer table: {error}")


class SourceExplorerRefreshHandler(SourceExplorerHandler):
    @auth_or_token
    async def post(self):
        try:
            data = await self._run_explorer("refresh")
            return self.success(data=data)
        except (TypeError, ValueError) as error:
            return self.error(f"Unable to refresh Source Explorer cache: {error}")
