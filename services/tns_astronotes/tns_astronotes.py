import time
import uuid

import sqlalchemy as sa

from baselayer.app.env import load_env
from baselayer.app.models import DBSession, init_db, session_context_id
from baselayer.log import make_log
from skyportal.models import TNSAstroNote
from skyportal.utils.astronotes import (
    TNS_BASE_URL,
    _is_truncated_snippet,
    fetch_recent_tns_astronotes,
    fetch_tns_astronote_detail,
    upsert_tns_astronotes,
)
from skyportal.utils.services import check_loaded

_, cfg = load_env()
log = make_log("tns_astronotes")

MIN_POLL_INTERVAL_SECONDS = 300
MAX_DETAIL_FETCHES_PER_POLL = 10
DETAIL_FETCH_DELAY_SECONDS = 1.0


def poll_once(base_url=TNS_BASE_URL, timeout=15.0):
    """Fetch the public TNS AstroNotes index once and persist new/updated rows.

    Politely fetches detail pages for up to ``MAX_DETAIL_FETCHES_PER_POLL`` notes
    whose stored abstract or author list is still truncated with an ellipsis.
    """
    notes, retry_after = fetch_recent_tns_astronotes(base_url=base_url, timeout=timeout)
    if not notes:
        return 0, retry_after
    session_context_id.set(uuid.uuid4().hex)
    with DBSession() as db_session:
        ids = [n["astronote_id"] for n in notes if n.get("astronote_id")]
        existing = {
            row.astronote_id: (row.abstract, row.authors)
            for row in db_session.execute(
                sa.select(
                    TNSAstroNote.astronote_id,
                    TNSAstroNote.abstract,
                    TNSAstroNote.authors,
                ).where(TNSAstroNote.astronote_id.in_(ids))
            ).all()
        }
        fetched_details = 0
        if not retry_after:
            for note in notes:
                if fetched_details >= MAX_DETAIL_FETCHES_PER_POLL:
                    break
                an_id = note.get("astronote_id")
                url = note.get("url")
                if not an_id or not url:
                    continue
                cur_abs, cur_auth = existing.get(an_id, (None, None))
                needs_abs = _is_truncated_snippet(note.get("abstract")) and (
                    not cur_abs or _is_truncated_snippet(cur_abs)
                )
                needs_auth = _is_truncated_snippet(note.get("authors")) and (
                    not cur_auth or _is_truncated_snippet(cur_auth)
                )
                if not (needs_abs or needs_auth):
                    continue
                if fetched_details > 0:
                    time.sleep(DETAIL_FETCH_DELAY_SECONDS)
                try:
                    detail, detail_retry = fetch_tns_astronote_detail(
                        url, timeout=timeout
                    )
                    fetched_details += 1
                    if detail.get("abstract"):
                        note["abstract"] = detail["abstract"]
                    if detail.get("authors"):
                        note["authors"] = detail["authors"]
                    if detail_retry:
                        retry_after = max(retry_after or 0, detail_retry)
                        break
                except Exception as exc:
                    log(
                        f"Skipping TNS detail fetch for {an_id} ({type(exc).__name__}: {exc})"
                    )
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
