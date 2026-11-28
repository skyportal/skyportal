import asyncio
from urllib.parse import quote, urlencode

import conesearch_alchemy as ca
import sqlalchemy as sa
from astropy.time import Time
from skyportal_py_models.sources import (
    SourcePositionSearchQuery,
    SourcePositionSearchResponse,
)

from baselayer.app.access import auth_or_token
from baselayer.log import make_log

from ...models import Broker, Obj, Source
from ...utils.broker_alerts import summarize_alert
from ...utils.calculations import separation_arcsec
from ..base import BaseHandler
from .broker import query_broker_alerts

log = make_log("api/source_position_search")
POSITION_SEARCH_LIMIT = 25


def position_url(broker_id, **params):
    return f"/brokers/{broker_id}?" + urlencode({"tab": "alerts", **params})


def summarize_position_alerts(rows, broker_id, survey, ra, dec):
    latest = {}
    for row in rows:
        alert = summarize_alert(row)
        if not isinstance(alert, dict) or alert.get("objectId") is None:
            continue
        obj_id = str(alert["objectId"])
        jd = alert.get("jd") or 0
        if obj_id not in latest or jd > (latest[obj_id].get("jd") or 0):
            latest[obj_id] = alert

    for obj_id, alert in latest.items():
        alert["separation_arcsec"] = separation_arcsec(
            ra, dec, alert.get("ra"), alert.get("dec")
        )
        alert["url"] = position_url(broker_id, objectId=obj_id, survey=survey)

    matches = sorted(
        latest.values(),
        key=lambda row: (
            row["separation_arcsec"] is None,
            row["separation_arcsec"],
            str(row["objectId"]),
        ),
    )
    return {
        "returned_alert_count": len(rows),
        "distinct_objects_in_returned_alerts": len(latest),
        "matches": matches[:POSITION_SEARCH_LIMIT],
    }


class SourcePositionSearchHandler(BaseHandler):
    @auth_or_token
    async def get(
        self, *, query: SourcePositionSearchQuery = None
    ) -> SourcePositionSearchResponse:
        """
        ---
        summary: Find saved sources and broker objects around a position
        description: Search visible saved sources and time-bounded BOOM alerts. The
          omitted alert window defaults to the last 90 days. Each scope reports
          its own availability and results with angular separations in arcseconds.
        tags:
          - sources
          - brokers
        """
        query = self.parse_query(SourcePositionSearchQuery)
        jd_end = query.jd_end if query.jd_end is not None else round(Time.now().jd, 6)
        jd_start = query.jd_start if query.jd_start is not None else jd_end - 90
        survey = query.survey.strip().upper()

        saved = await self.search_saved_sources(query)
        alerts = await asyncio.to_thread(
            self.search_alerts, query, survey, jd_start, jd_end
        )
        return self.success(
            data={
                "position": {
                    "ra": query.ra,
                    "dec": query.dec,
                    "radius_arcsec": query.radius_arcsec,
                },
                "saved_sources": {
                    "scope": "active saves visible to the current user",
                    "group_ids": query.group_ids,
                    **saved,
                },
                "broker_alerts": {
                    "survey": survey,
                    "jd_start": jd_start,
                    "jd_end": jd_end,
                    **alerts,
                },
            }
        )

    async def search_saved_sources(self, query):
        center = ca.Point(ra=query.ra, dec=query.dec)
        try:
            async with self.AsyncSession() as session:
                accessor = session.user_or_token
                saves = Source.select(accessor, columns=[Source.obj_id]).where(
                    Source.active.is_(True)
                )
                if query.group_ids:
                    saves = saves.where(Source.group_id.in_(query.group_ids))
                in_cone = Obj.select(accessor, columns=[Obj.id, Obj.ra, Obj.dec]).where(
                    Obj.within(center, query.radius_arcsec / 3600), Obj.id.in_(saves)
                )
                total = await session.scalar(
                    sa.select(sa.func.count()).select_from(in_cone.subquery())
                )
                nearest = -sum(a * b for a, b in zip(Obj.cartesian, center.cartesian))
                rows = (
                    await session.execute(
                        in_cone.order_by(nearest, Obj.id).limit(POSITION_SEARCH_LIMIT)
                    )
                ).all()
        except Exception as exc:
            log(f"Could not search saved sources by position: {exc}")
            return {"error": "Could not search saved sources."}
        return {
            "total_matches": total,
            "matches": [
                {
                    "id": obj_id,
                    "ra": ra,
                    "dec": dec,
                    "separation_arcsec": separation_arcsec(
                        query.ra, query.dec, ra, dec
                    ),
                    "url": f"/source/{quote(str(obj_id), safe='')}",
                }
                for obj_id, ra, dec in rows
            ],
        }

    def search_alerts(self, query, survey, jd_start, jd_end):
        params = {
            "ra": query.ra,
            "dec": query.dec,
            "radius": query.radius_arcsec,
            "radius_units": "arcsec",
            "survey": survey,
            "jd_start": jd_start,
            "jd_end": jd_end,
        }
        scope = {}
        try:
            with self.Session() as session:
                stmt = (
                    Broker.select(session.user_or_token)
                    .where(
                        Broker.active.is_(True), Broker.broker_classname == "BOOMBROKER"
                    )
                    .order_by(Broker.default_alert_search.desc(), Broker.id)
                )
                if query.broker_id is not None:
                    stmt = stmt.where(Broker.id == query.broker_id)
                broker = next(
                    (
                        broker
                        for broker in session.scalars(stmt)
                        if survey
                        in broker.broker_class.configured_surveys(broker.altdata)
                        and broker.broker_class.implements()["query_alerts"]
                    ),
                    None,
                )
                if broker is None:
                    return {
                        "unavailable": f"No accessible active BOOM broker for {survey}."
                    }

                broker_id = broker.id
                scope = {
                    "broker": broker.name,
                    "broker_id": broker_id,
                    "url": position_url(broker_id, **params),
                }
                rows = query_broker_alerts(
                    broker,
                    session,
                    session.user_or_token,
                    self.associated_user_object.id,
                    params,
                )
        except Exception as exc:
            log(f"Could not search broker alerts by position: {exc}")
            return {**scope, "error": "Could not search broker alerts."}
        if not isinstance(rows, list):
            return {**scope, "error": "Unexpected alert response."}
        return {
            **scope,
            **summarize_position_alerts(rows, broker_id, survey, query.ra, query.dec),
        }
