import time
import uuid
from datetime import UTC, datetime, timedelta
from itertools import batched

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from baselayer.app.env import load_env
from baselayer.app.models import DBSession, init_db, session_context_id
from baselayer.log import make_log
from skyportal.models import Obj, PaperCornerCache, Source, tns_paper_sources
from skyportal.utils.paper_corner import (
    ADS_DESIGNATIONS_PER_QUERY,
    VALENCY_MCP_URL,
    ADSClient,
    ProviderRequestLimit,
    ValencyBondClient,
    paper_corner_enabled,
)
from skyportal.utils.services import check_loaded

_, cfg = load_env()
log = make_log("paper_corner")


def build_providers(config, max_requests):
    providers = []
    if ads_token := config.get("paper_corner.ads_token"):
        providers.append(("ADS", ADSClient(ads_token, max_requests)))
    if valency_token := config.get("paper_corner.valency_token"):
        mcp_url = config.get("paper_corner.valency_mcp_url") or VALENCY_MCP_URL
        providers.append(
            ("Valency", ValencyBondClient(valency_token, max_requests, mcp_url=mcp_url))
        )
    return providers


def refresh(batch_size, providers):
    session_context_id.set(uuid.uuid4().hex)
    now = datetime.now(UTC)
    cache = PaperCornerCache.c
    eligible = tns_paper_sources(
        sa.select(Source.obj_id, Obj.tns_name).select_from(Source),
        cfg["misc.public_group_name"],
    ).outerjoin(
        PaperCornerCache,
        sa.and_(cache.obj_id == Source.obj_id, cache.tns_name == Obj.tns_name),
    )
    with DBSession() as session:
        batch = session.execute(
            eligible.where(
                sa.or_(
                    cache.checked_at.is_(None),
                    cache.checked_at < now - timedelta(days=7),
                )
            )
            .order_by(
                (
                    Source.saved_at >= now.replace(tzinfo=None) - timedelta(days=30)
                ).desc(),
                cache.checked_at.asc().nulls_first(),
                Source.saved_at.desc(),
                Source.obj_id,
            )
            .limit(batch_size)
        ).all()

    exhausted = set()
    for sources in batched(batch, ADS_DESIGNATIONS_PER_QUERY):
        if len(exhausted) == len(providers):
            break
        checked_at = datetime.now(UTC)
        designations = [tns_name for _, tns_name in sources]
        combined = {tns_name: [] for tns_name in designations}
        succeeded = 0

        for name, client in providers:
            if name in exhausted:
                continue
            try:
                provider_matches = client.search(designations)
                succeeded += 1
                for tns_name, records in provider_matches.items():
                    combined[tns_name].extend(records)
            except ProviderRequestLimit:
                log(f"{name} request budget reached, deferring remaining TNS sources")
                exhausted.add(name)
            except Exception as exc:
                # HTTP errors can contain the full designation query.
                log(f"Paper Corner {name} search failed ({type(exc).__name__})")

        if succeeded == 0:
            continue

        with DBSession() as session:
            stmt = insert(PaperCornerCache).values(
                [
                    {
                        "obj_id": obj_id,
                        "tns_name": tns_name,
                        "checked_at": checked_at,
                        "matches": combined[tns_name],
                    }
                    for obj_id, tns_name in sources
                ]
            )
            session.execute(
                stmt.on_conflict_do_update(
                    index_elements=[cache.obj_id],
                    set_={
                        "tns_name": stmt.excluded.tns_name,
                        "checked_at": stmt.excluded.checked_at,
                        "matches": stmt.excluded.matches,
                    },
                    where=cache.checked_at <= stmt.excluded.checked_at,
                )
            )
            session.commit()


@check_loaded(logger=log)
def service(*args, **kwargs):
    interval = max(3600, int(cfg["paper_corner.refresh_interval_seconds"]))
    batch_size = max(1, int(cfg["paper_corner.batch_size"]))
    max_requests = max(1, int(cfg["paper_corner.max_requests_per_refresh"]))
    while True:
        providers = build_providers(cfg, max_requests)
        try:
            refresh(batch_size, providers)
        except Exception as exc:
            # HTTP errors can contain the full designation query.
            log(f"Paper Corner refresh failed ({type(exc).__name__})")
        resume_at = max((client.resume_at for _, client in providers), default=0)
        time.sleep(max(interval, resume_at - time.time()))


if __name__ == "__main__" and paper_corner_enabled(cfg):
    init_db(**cfg["database"])
    service()
