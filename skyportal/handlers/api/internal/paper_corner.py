import sqlalchemy as sa
from tornado.ioloop import IOLoop

from baselayer.app.access import auth_or_token
from baselayer.app.env import load_env
from baselayer.log import make_log

from ....models import Obj, PaperCornerCache, Source, tns_paper_sources
from ....utils.paper_corner import (
    ValencyArgumentError,
    ValencyRequestLimit,
    collect_papers,
    find_similar_valency_papers,
    get_citing_valency_papers,
    paper_corner_enabled,
    search_valency_papers,
    valency_search_enabled,
    validate_valency_date,
)
from ...base import BaseHandler

_, cfg = load_env()
log = make_log("api/internal/paper_corner")


def _parse_bool(value, default=False):
    if value is None or value == "":
        return default
    return str(value).lower() in ("true", "1", "yes")


class PaperCornerHandler(BaseHandler):
    @auth_or_token
    async def get(self):
        obj_id = self.get_query_argument("objID", None)
        query = (self.get_query_argument("q", "") or "").strip()
        author = (self.get_query_argument("author", "") or "").strip()
        category = (self.get_query_argument("category", "") or "").strip()
        similar_to = (self.get_query_argument("similarTo", "") or "").strip()
        citing = (self.get_query_argument("citing", "") or "").strip()
        raw_start = (self.get_query_argument("startDate", "") or "").strip()
        raw_end = (self.get_query_argument("endDate", "") or "").strip()
        hub_only = _parse_bool(self.get_query_argument("hubOnly", None), False)
        force_search = _parse_bool(self.get_query_argument("search", None), False)
        can_search = valency_search_enabled(cfg)

        try:
            start_date = validate_valency_date(raw_start)
            end_date = validate_valency_date(raw_end)
        except ValueError as exc:
            return self.error(str(exc), status=400)

        is_valency_lookup = bool(
            similar_to
            or citing
            or query
            or author
            or category
            or hub_only
            or force_search
        )

        if is_valency_lookup:
            if not can_search:
                return self.error(
                    "Interactive Paper Corner search requires paper_corner.valency_token.",
                    status=400,
                )
            try:
                limit = max(1, min(25, int(self.get_query_argument("limit", "10"))))
            except ValueError:
                return self.error("Invalid limit", status=400)
            include_abstract = _parse_bool(
                self.get_query_argument("includeAbstract", None), False
            )

            if similar_to:
                try:
                    papers = await IOLoop.current().run_in_executor(
                        None,
                        lambda: find_similar_valency_papers(
                            cfg,
                            similar_to,
                            limit=limit,
                            start_date=start_date,
                            end_date=end_date,
                            include_abstract=include_abstract,
                        ),
                    )
                except ValencyRequestLimit:
                    return self.error(
                        "Valency Bond rate limit reached; please try again shortly.",
                        status=429,
                    )
                except ValencyArgumentError as exc:
                    return self.error(str(exc), status=400)
                except Exception as exc:
                    log(f"Valency similar-papers lookup failed: {type(exc).__name__}")
                    return self.error(
                        f"Valency similar-papers lookup failed: {exc}", status=502
                    )
                return self.success(
                    data={
                        "enabled": True,
                        "search_enabled": True,
                        "pending": False,
                        "similar_to": similar_to,
                        "papers": papers,
                    }
                )

            if citing:
                citing_sort = (
                    self.get_query_argument("sortBy", "citations") or "citations"
                ).lower()
                if citing_sort not in ("citations", "year", "year_asc"):
                    return self.error(
                        "sortBy for citing papers must be 'citations', 'year', or 'year_asc'",
                        status=400,
                    )
                try:
                    papers = await IOLoop.current().run_in_executor(
                        None,
                        lambda: get_citing_valency_papers(
                            cfg,
                            citing,
                            limit=limit,
                            sort_by=citing_sort,
                        ),
                    )
                except ValencyRequestLimit:
                    return self.error(
                        "Valency Bond rate limit reached; please try again shortly.",
                        status=429,
                    )
                except ValencyArgumentError as exc:
                    return self.error(str(exc), status=400)
                except Exception as exc:
                    log(f"Valency citing-papers lookup failed: {type(exc).__name__}")
                    return self.error(
                        f"Valency citing-papers lookup failed: {exc}", status=502
                    )
                return self.success(
                    data={
                        "enabled": True,
                        "search_enabled": True,
                        "pending": False,
                        "citing": citing,
                        "sort_by": citing_sort,
                        "papers": papers,
                    }
                )

            mode = (self.get_query_argument("mode", "semantic") or "semantic").lower()
            if mode not in ("semantic", "keyword", "title"):
                return self.error(
                    "mode must be 'semantic', 'keyword', or 'title'", status=400
                )
            sort_by = (
                self.get_query_argument("sortBy", "relevance") or "relevance"
            ).lower()
            if sort_by not in ("relevance", "citations"):
                return self.error(
                    "sortBy must be 'relevance' or 'citations'", status=400
                )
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
                        start_date=start_date,
                        end_date=end_date,
                        author=author or None,
                        category=category or None,
                        sort_by=sort_by,
                    ),
                )
            except ValencyRequestLimit:
                return self.error(
                    "Valency Bond rate limit reached; please try again shortly.",
                    status=429,
                )
            except ValencyArgumentError as exc:
                return self.error(str(exc), status=400)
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
                    "start_date": start_date,
                    "end_date": end_date,
                    "author": author or None,
                    "category": category or None,
                    "sort_by": sort_by,
                    "hub_only": hub_only,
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
                "start_date": start_date,
                "end_date": end_date,
                "papers": collect_papers(
                    matches,
                    5 if obj_id is None else 25,
                    start_date=start_date,
                    end_date=end_date,
                ),
            }
        )
