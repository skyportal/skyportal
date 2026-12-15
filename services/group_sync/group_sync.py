"""Group sync service: delivers queued records to the paired peer."""

import sys
import time
import traceback
import uuid
from datetime import timedelta
from threading import Thread

import requests
import sqlalchemy as sa
from skyportal_py_models.peer_instances import normalize_peer_url
from sqlalchemy.exc import IntegrityError

from baselayer.app.env import load_env
from baselayer.app.models import init_db, session_context_id
from baselayer.log import make_log
from skyportal.models import (
    Comment,
    DBSession,
    GroupSyncLink,
    Obj,
    PeerInstance,
    Source,
    SyncQueue,
    User,
)
from skyportal.models.sync_copy import build_sync_marker
from skyportal.utils.app import get_app_base_url
from skyportal.utils.naive_datetime import utcnow_naive
from skyportal.utils.services import check_loaded

env, cfg = load_env()
init_db(**cfg["database"])
log = make_log("group_sync")

# Guardrail so a stuck query can't wedge a backend.
STATEMENT_TIMEOUT = "120s"

POLL_INTERVAL_SECONDS = 1.0

# Capped back-off; first retry is quick, last is long enough to tolerate a dead peer.
BACKOFF_SECONDS = (5, 15, 60, 300, 900)

REQUEST_TIMEOUT = 20


def _bot_headers(bot_token):
    return {
        "Authorization": f"token {bot_token}",
        "Content-Type": "application/json",
    }


def _unwrap(resp):
    try:
        body = resp.json()
    except ValueError as exc:
        raise RuntimeError(
            f"Peer returned non-JSON ({resp.status_code}): {resp.text[:200]}"
        ) from exc
    if resp.status_code >= 400 or body.get("status") != "success":
        raise RuntimeError(
            body.get("message") or f"Peer call failed ({resp.status_code})"
        )
    return body.get("data")


def _post(peer_url, path, bot_token, body):
    url = f"{peer_url.rstrip('/')}{path}"
    resp = requests.post(
        url, headers=_bot_headers(bot_token), json=body, timeout=REQUEST_TIMEOUT
    )
    return _unwrap(resp)


def _backoff_for(attempts):
    return BACKOFF_SECONDS[min(attempts, len(BACKOFF_SECONDS) - 1)]


def _claim_due_row(session):
    # SKIP LOCKED so concurrent workers never block each other.
    row = session.scalar(
        sa.select(SyncQueue)
        .where(
            SyncQueue.state == "pending",
            sa.or_(
                SyncQueue.next_attempt_at.is_(None),
                SyncQueue.next_attempt_at <= utcnow_naive(),
            ),
        )
        .order_by(SyncQueue.id.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if row is None:
        return None
    row.state = "sending"
    session.commit()
    return row


def _mark_failed(session, row_id, error, attempts):
    row = session.scalar(sa.select(SyncQueue).where(SyncQueue.id == row_id))
    if row is None:
        return
    row.state = "pending"
    row.attempts = attempts
    row.last_error = (error or "")[:2000]
    row.next_attempt_at = utcnow_naive() + timedelta(seconds=_backoff_for(attempts))
    try:
        session.commit()
    except IntegrityError:
        # A newer pending row for this record+action already exists: it carries
        # the latest content, so this failed sending row is stale. Drop it.
        session.rollback()
        session.execute(sa.delete(SyncQueue).where(SyncQueue.id == row_id))
        session.commit()
        log(f"sync_queue row {row_id} superseded by a newer pending row; dropped")


def _delete_row(session, row_id):
    session.execute(sa.delete(SyncQueue).where(SyncQueue.id == row_id))
    session.commit()


def _this_instance_url():
    return normalize_peer_url(get_app_base_url())


def _deliver_comment(session, row):
    comment = session.scalar(sa.select(Comment).where(Comment.id == row.local_id))
    if comment is None:
        log(f"Comment {row.local_id} gone; dropping sync_queue row {row.id}")
        _delete_row(session, row.id)
        return

    link = session.scalar(
        sa.select(GroupSyncLink).where(GroupSyncLink.id == row.link_id)
    )
    if link is None or link.state != "active" or link.direction != "outgoing":
        log(f"Link {row.link_id} inactive; dropping sync_queue row {row.id}")
        _delete_row(session, row.id)
        return

    peer = session.scalar(
        sa.select(PeerInstance).where(PeerInstance.id == link.peer_instance_id)
    )
    if peer is None:
        log(f"Peer gone for link {link.id}; dropping sync_queue row {row.id}")
        _delete_row(session, row.id)
        return

    bot_token = link.bot_token
    if not bot_token:
        raise RuntimeError("Active link is missing its bot token.")

    author = session.scalar(sa.select(User).where(User.id == comment.author_id))
    if author is None:
        raise RuntimeError(f"Comment {comment.id} has no author user.")

    # Owner-side sources row for (obj, link group) carries the id in the source marker.
    # active=False means the owner unsaved it locally; its comments must not cross.
    source_row = session.scalar(
        sa.select(Source).where(
            Source.obj_id == comment.obj_id,
            Source.group_id == link.group_id,
            Source.active.is_(True),
        )
    )
    if source_row is None:
        log(
            f"Obj {comment.obj_id} not saved in group {link.group_id}; "
            f"dropping sync_queue row {row.id}"
        )
        _delete_row(session, row.id)
        return

    obj = session.scalar(sa.select(Obj).where(Obj.id == comment.obj_id))
    if obj is None:
        raise RuntimeError(f"Comment {comment.id} references unknown obj.")

    sender_url = _this_instance_url()
    source_marker = build_sync_marker(
        sender_url, author.username, "source", int(source_row.id)
    )
    comment_marker = build_sync_marker(
        sender_url, author.username, "comment", int(comment.id)
    )

    # Save the source on the partner first; the response tells us whether it's still active there.
    source_body = {
        "id": obj.id,
        "ra": obj.ra,
        "dec": obj.dec,
        "group_ids": [link.partner_group_id],
        "sync_marker": source_marker,
    }
    source_data = _post(peer.url, "/api/sources", bot_token, source_body)
    if source_data is not None and source_data.get("active") is False:
        log(
            f"Partner group {link.partner_group_id} on {peer.url} removed "
            f"{obj.id}; dropping sync_queue row {row.id}"
        )
        _delete_row(session, row.id)
        return

    comment_body = {
        "text": comment.text,
        "group_ids": [link.partner_group_id],
        "sync_marker": comment_marker,
    }
    if comment.origin is not None:
        comment_body["origin"] = comment.origin
    _post(peer.url, f"/api/sources/{obj.id}/comments", bot_token, comment_body)
    _delete_row(session, row.id)


DELIVERERS = {
    "comment": _deliver_comment,
}


def process_sync_queue():
    session_context_id.set(uuid.uuid4().hex)
    while True:
        try:
            with DBSession() as session:
                session.execute(
                    sa.text(f"SET statement_timeout = '{STATEMENT_TIMEOUT}'")
                )
                row = _claim_due_row(session)
                if row is None:
                    time.sleep(POLL_INTERVAL_SECONDS)
                    continue

                row_id = row.id
                attempts = row.attempts + 1
                deliver = DELIVERERS.get(row.kind)
                if deliver is None:
                    # Unknown kind: hold with an error so the mistake is visible.
                    _mark_failed(
                        session,
                        row_id,
                        f"Kind {row.kind!r} not yet implemented by group_sync",
                        attempts,
                    )
                    continue

                try:
                    deliver(session, row)
                except Exception as exc:
                    try:
                        session.rollback()
                    except Exception as rb_exc:
                        log(f"Error rolling back after delivery failure: {rb_exc}")
                    traceback.print_exc()
                    log(f"Delivery failed for sync_queue row {row_id}: {exc}")
                    with DBSession() as retry_session:
                        _mark_failed(retry_session, row_id, str(exc), attempts)
        except Exception as e:
            log(f"Error in group_sync loop, retrying: {e}")
            time.sleep(5)
            continue


def recover_in_flight():
    # Rows claimed by a worker that then crashed would otherwise stay 'sending'
    # forever. Flip each one back to 'pending'; if a newer pending row has
    # taken its (link, kind, local_id, action) slot in the meantime, drop the
    # stale row.
    with DBSession() as session:
        row_ids = session.scalars(
            sa.select(SyncQueue.id).where(SyncQueue.state == "sending")
        ).all()
        for row_id in row_ids:
            row = session.get(SyncQueue, row_id)
            if row is None:
                continue
            row.state = "pending"
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                session.execute(sa.delete(SyncQueue).where(SyncQueue.id == row_id))
                session.commit()
                log(f"sync_queue row {row_id} superseded on recovery; dropped")


@check_loaded(logger=log)
def service(*args, **kwargs):
    recover_in_flight()
    t = Thread(target=process_sync_queue)
    t.start()
    while True:
        log("group_sync heartbeat")
        time.sleep(120)
        if not t.is_alive():
            log("group_sync worker thread died, exiting for supervisor restart")
            sys.exit(1)


if __name__ == "__main__":
    try:
        service()
    except Exception as e:
        log(f"Error starting group_sync: {e}")
        raise
