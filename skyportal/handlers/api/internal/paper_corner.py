import sqlalchemy as sa
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token
from baselayer.app.env import load_env
from baselayer.log import make_log

from ....models import Obj, PaperCornerCache, Source, tns_paper_sources
from ....utils.paper_corner import (
    ValencyRequestLimit,
    collect_papers,
    paper_corner_enabled,
    search_valency_papers,
    valency_search_enabled,
)
from ...base import BaseHandler

_, cfg = load_env()
log = make_log("api/internal/paper_corner")


class PaperCornerHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        obj_id = self.get_query_argument("objID", None)
        query = (self.get_query_argument("q", "") or "").strip()
        can_search = valency_search_enabled(cfg)

        if query:
            if not can_search:
                return self.error(
                    "Interactive Paper Corner search requires paper_corner.valency_token.",
                    status=400,
                )
            mode = (self.get_query_argument("mode", "semantic") or "semantic").lower()
            if mode not in ("semantic", "keyword"):
                return self.error("mode must be 'semantic' or 'keyword'", status=400)
            try:
                limit = max(1, min(25, int(self.get_query_argument("limit", "10"))))
            except ValueError:
                return self.error("Invalid limit", status=400)
            hub_only = (self.get_query_argument("hubOnly", "false") or "").lower() in (
                "true",
                "1",
                "yes",
            )
            include_abstract = (
                self.get_query_argument("includeAbstract", "false") or ""
            ).lower() in ("true", "1", "yes")
            try:
                papers = await IOLoop.current().run_in_executor(
                    None,
                    lambda: search_valency_papers(
                        cfg,
                        query,
                        mode=mode,
                        limit=limit,
                        hub_works_only=hub_only,
                        include_abstract=include_abstract,
                    ),
                )
            except ValencyRequestLimit:
                return self.error(
                    "Valency Bond rate limit reached; please try again shortly.",
                    status=429,
                )
            except Exception as exc:
                log(f"Valency Paper Corner search failed: {type(exc).__name__}")
                return self.error(f"Valency paper search failed: {exc}", status=502)
            return self.success(
                data={
                    "enabled": True,
                    "search_enabled": True,
                    "pending": False,
                    "query": query,
                    "mode": mode,
                    "papers": papers,
                }
            )

        disabled = {
            "enabled": False,
            "search_enabled": can_search,
            "pending": False,
            "papers": [],
        }
        if not paper_corner_enabled(cfg):
            return self.success(data=disabled)

        cache = PaperCornerCache.c
        async with self.AsyncSession() as session:
            eligible = tns_paper_sources(
                Source.select(session.user_or_token, columns=[Source.obj_id]),
                cfg["misc.public_group_name"],
            ).add_columns(Obj.tns_name)
            if obj_id is not None:
                eligible = eligible.where(Source.obj_id == obj_id)
            visible = eligible.distinct().subquery()
            stmt = sa.select(visible.c.obj_id, cache.matches).join(
                PaperCornerCache,
                sa.and_(
                    cache.obj_id == visible.c.obj_id,
                    cache.tns_name == visible.c.tns_name,
                ),
                isouter=obj_id is not None,
            )
            if obj_id is None:
                stmt = stmt.where(sa.func.jsonb_array_length(cache.matches) > 0)
            rows = (await session.execute(stmt)).all()

        if obj_id is not None and not rows:
            return self.success(data=disabled)
        matches = (
            (source_id, match) for source_id, records in rows for match in records or []
        )
        return self.success(
            data={
                "enabled": True,
                "search_enabled": can_search,
                "pending": any(records is None for _, records in rows),
                "papers": collect_papers(matches, 5 if obj_id is None else 25),
            }
        )
