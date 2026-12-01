"""Fire default analyses that were deferred for too-sparse a light curve, once the
object has enough photometry to classify.

Default analyses fire once, on save-to-group (create_default_analysis_on_save), and
never again -- and a default analysis that declares a detection threshold
(min_detections in its parameters) is *deferred* rather than submitted when the
light curve is too sparse, so no doomed OSG job runs (see _run_default_analysis /
_insufficient_photometry). Those deferred sources leave no analysis record, so this
service periodically finds sources saved to such a default analysis's group that now
meet the threshold and have no successful (or in-flight) run yet, and fires the
default analysis -- which now passes the gate and submits. Once a good run lands,
the source is skipped.
"""

import socket
import time
import traceback
from datetime import timedelta
from urllib.parse import urlparse

import sqlalchemy as sa
from sqlalchemy.orm import selectinload

from baselayer.app.env import load_env
from baselayer.app.models import DBSession, init_db
from baselayer.log import make_log
from skyportal.models import DefaultAnalysis, ObjAnalysis, Photometry, PhotStat, Source
from skyportal.models.analysis import (
    _default_analysis_gated,
    _default_analysis_rerun_blocked,
    _default_analysis_under_limit,
    _insufficient_photometry,
    _missing_redshift,
    _run_default_analysis,
)
from skyportal.utils.naive_datetime import utcnow_naive
from skyportal.utils.services import check_loaded

env, cfg = load_env()

init_db(**cfg["database"])

log = make_log("analysis_rerun")

_RR = cfg.get("analysis_rerun", {}) or {}
INTERVAL = int(_RR.get("interval_seconds", 3600))
LOOKBACK_DAYS = int(_RR.get("lookback_days", 14))


def _listening(url):
    parsed = urlparse(url)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        socket.create_connection((parsed.hostname, port), timeout=5).close()
    except OSError:
        return False
    return True


def _sweep_default_analysis(session, default_analysis, cutoff):
    source_filter = default_analysis.source_filter or {}
    group_id = source_filter.get("group_id")
    if group_id is None or source_filter.get("spectrum"):
        return

    # Sources saved to the group with recent photometry (so we only look at ones
    # that could have crossed the threshold) and no run that already blocks a
    # re-fire: one in flight, a classification, or an insufficient_data result
    # with no new detection since.
    # photometry.created_at has no index: PhotStat.last_update narrows it first.
    recent_objs = sa.select(PhotStat.obj_id).where(PhotStat.last_update >= cutoff)
    new_photometry = sa.exists().where(
        Photometry.obj_id == Source.obj_id, Photometry.created_at >= cutoff
    )
    blocking = _default_analysis_rerun_blocked(
        default_analysis.analysis_service_id, Source.obj_id
    )
    # Starting an analysis is refused once its author has this many on the object.
    completed_by_author = (
        sa.select(sa.func.count(ObjAnalysis.id))
        .where(
            ObjAnalysis.obj_id == Source.obj_id,
            ObjAnalysis.author_id == default_analysis.author_id,
            ObjAnalysis.status == "completed",
        )
        .scalar_subquery()
    )
    obj_ids = session.scalars(
        sa.select(Source.obj_id)
        .distinct()
        .where(
            Source.group_id == int(group_id),
            Source.obj_id.in_(recent_objs),
            new_photometry,
            ~blocking,
            completed_by_author
            < cfg["analysis_services.max_analysis_per_obj_per_user"],
        )
    ).all()

    for obj_id in obj_ids:
        under_limit = session.scalar(
            sa.select(DefaultAnalysis.id).where(
                DefaultAnalysis.id == default_analysis.id,
                _default_analysis_under_limit(),
            )
        )
        if under_limit is None:
            log(f"{default_analysis.analysis_service.name}: daily limit reached")
            break
        # _run_default_analysis re-checks the gate and only submits if sufficient;
        # skip the ones still too sparse so we don't churn through them each sweep.
        if _insufficient_photometry(
            session, default_analysis, obj_id
        ) or _missing_redshift(session, default_analysis, obj_id):
            continue
        log(f"firing {default_analysis.analysis_service.name} on {obj_id}")
        _run_default_analysis(
            default_analysis.id,
            default_analysis.author_id,
            obj_id,
            f"Deferred {default_analysis.analysis_service.name} on {obj_id}: "
            "light curve now meets the detection threshold",
        )


def sweep():
    cutoff = utcnow_naive() - timedelta(days=LOOKBACK_DAYS)
    with DBSession() as session:
        default_analyses = session.scalars(
            sa.select(DefaultAnalysis)
            # Loaded now: _run_default_analysis closes this scoped session.
            .options(selectinload(DefaultAnalysis.analysis_service))
            .where(
                # Only ones that opt into the detection gate.
                _default_analysis_gated(),
                _default_analysis_under_limit(),
            )
        ).all()
        log(f"{len(default_analyses)} gated default analysis(es) to sweep")
        listening = {}
        for default_analysis in default_analyses:
            analysis_service = default_analysis.analysis_service
            if analysis_service.id not in listening:
                listening[analysis_service.id] = _listening(analysis_service.url)
            if not listening[analysis_service.id]:
                log(f"{analysis_service.name}: {analysis_service.url} not listening")
                continue
            try:
                _sweep_default_analysis(session, default_analysis, cutoff)
            except Exception as e:
                log(f"error on default analysis {default_analysis.id}: {e}")
                traceback.print_exc()


@check_loaded(logger=log)
def service(*args, **kwargs):
    while True:
        try:
            sweep()
        except Exception as e:
            log(e)
            traceback.print_exc()
        time.sleep(INTERVAL)


if __name__ == "__main__":
    service()
