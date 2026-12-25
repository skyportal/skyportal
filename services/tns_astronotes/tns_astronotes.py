import time
import uuid

from baselayer.app.env import load_env
from baselayer.app.models import DBSession, init_db, session_context_id
from baselayer.log import make_log
from skyportal.utils.astronotes import (
    TNS_BASE_URL,
    fetch_recent_tns_astronotes,
    upsert_tns_astronotes,
)
from skyportal.utils.services import check_loaded

_, cfg = load_env()
log = make_log("tns_astronotes")

MIN_POLL_INTERVAL_SECONDS = 300


def poll_once(base_url=TNS_BASE_URL, timeout=15.0):
    """Fetch the public TNS AstroNotes index once and persist new/updated rows."""
    notes, retry_after = fetch_recent_tns_astronotes(base_url=base_url, timeout=timeout)
    if not notes:
        return 0, retry_after
    session_context_id.set(uuid.uuid4().hex)
    with DBSession() as db_session:
        count = upsert_tns_astronotes(notes, db_session)
    return count, retry_after


@check_loaded(logger=log)
def service(*args, **kwargs):
    interval = max(
        MIN_POLL_INTERVAL_SECONDS,
        int(cfg.get("tns_astronotes.poll_interval") or 1200),
    )
    base_url = cfg.get("tns_astronotes.base_url") or TNS_BASE_URL
    log(f"Starting TNS AstroNotes poller (base_url={base_url}, interval={interval}s)")
    while True:
        sleep_for = interval
        try:
            count, retry_after = poll_once(base_url=base_url)
            log(f"Polled TNS AstroNotes: upserted {count} notes")
            if retry_after:
                sleep_for = max(interval, retry_after)
        except Exception as exc:
            log(f"TNS AstroNotes poll failed ({type(exc).__name__}: {exc})")
        time.sleep(sleep_for)


if __name__ == "__main__":
    init_db(**cfg["database"])
    service()
