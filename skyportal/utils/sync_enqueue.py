"""Shared sender-side enqueue for group sync records."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert

from baselayer.app.env import load_env
from baselayer.app.models import utcnow

from ..models.group import Group
from ..models.group_sync_link import GroupSyncLink
from ..models.photometry_sync_copy import PhotometrySyncCopy
from ..models.source import Source
from ..models.sync_queue import SYNC_QUEUE_ACTIONS, SYNC_QUEUE_KINDS, SyncQueue

_, cfg = load_env()

# Marker kinds and link data types do not use the same vocabulary.
_KIND_TO_DATA_TYPE = {
    "comment": "comments",
    "classification": "classifications",
    "filter": "filters",
    "source": "saved_sources",
    "photometry": "photometry",
    "spectrum": "spectra",
}


async def enqueue_sync_many(
    session,
    kind: str,
    local_ids,
    group_ids,
    action: str = "changed",
) -> int:
    """Enqueue pending deliveries for many locally-authored record IDs in one batch.

    Callers must already have filtered out sync copies and stream-restricted records.
    """
    if kind not in SYNC_QUEUE_KINDS:
        raise ValueError(f"Unknown sync queue kind: {kind!r}.")
    if action not in SYNC_QUEUE_ACTIONS:
        raise ValueError(f"Unknown sync queue action: {action!r}.")
    if not local_ids or not group_ids:
        return 0

    link_ids = (
        (
            await session.execute(
                sa.select(GroupSyncLink.id).where(
                    GroupSyncLink.direction == "outgoing",
                    GroupSyncLink.state == "active",
                    GroupSyncLink.group_id.in_(group_ids),
                    GroupSyncLink.data_types.any(_KIND_TO_DATA_TYPE[kind]),
                )
            )
        )
        .scalars()
        .all()
    )
    if not link_ids:
        return 0

    # Core INSERT bypasses ORM defaults, so set the timestamps explicitly.
    rows = [
        {
            "link_id": link_id,
            "kind": kind,
            "local_id": int(local_id),
            "action": action,
            "state": "pending",
            "attempts": 0,
            "created_at": utcnow,
            "modified": utcnow,
        }
        for link_id in link_ids
        for local_id in local_ids
    ]
    queued = 0
    # PostgreSQL takes at most 65535 parameters per statement.
    for start in range(0, len(rows), 5000):
        result = await session.execute(
            pg_insert(SyncQueue.__table__)
            .values(rows[start : start + 5000])
            .on_conflict_do_nothing(
                index_elements=["link_id", "kind", "local_id", "action"],
                index_where=sa.text("state = 'pending'"),
            )
        )
        queued += result.rowcount or 0
    return queued


async def enqueue_deleted_comments(session, obj_id: str, comment_ids) -> int:
    # A group that unsaved the source since may still have sent the comment.
    group_ids = (
        await session.scalars(sa.select(Source.group_id).where(Source.obj_id == obj_id))
    ).all()
    return await enqueue_sync_many(
        session, "comment", comment_ids, group_ids, action="deleted"
    )


async def enqueue_sync(
    session,
    kind: str,
    record,
    group_ids,
    action: str = "changed",
) -> int:
    """Enqueue one pending delivery per matching outgoing link; skip copies."""
    if kind not in SYNC_QUEUE_KINDS:
        raise ValueError(f"Unknown sync queue kind: {kind!r}.")
    if action not in SYNC_QUEUE_ACTIONS:
        raise ValueError(f"Unknown sync queue action: {action!r}.")

    # Copies travel one hop only; never re-send.
    if getattr(record, "sync_marker", None) is not None:
        return 0

    # Stream-restricted records stay local: a partner-group viewer may lack the
    # stream access the restriction encodes.
    if (
        getattr(record, "stream_ids", None)
        or getattr(record, "hidden_stream_ids", None)
        or (kind == "photometry" and getattr(record, "streams", None))
    ):
        return 0

    local_id = getattr(record, "id", None)
    if local_id is None:
        raise ValueError("Record must be flushed (have an id) before enqueuing.")
    if not group_ids:
        return 0

    # Photometry stores its copy marker out of line in photometry_sync_copies.
    if kind == "photometry":
        is_copy = await session.scalar(
            sa.select(PhotometrySyncCopy.id).where(
                PhotometrySyncCopy.photometry_id == local_id
            )
        )
        if is_copy is not None:
            return 0

    # Comments attach to a Source row; without an active one, there's nothing
    # for the service to sync. Delivery-time check still runs as a defense
    # against an unsave between enqueue and send.
    if kind == "comment":
        saved = sa.select(Source.group_id).where(
            Source.obj_id == record.obj_id, Source.active.is_(True)
        )
        public_group_id = await session.scalar(
            sa.select(Group.id).where(Group.name == cfg["misc.public_group_name"])
        )
        if public_group_id not in group_ids:
            saved = saved.where(Source.group_id.in_(group_ids))
        group_ids = (await session.scalars(saved)).all()
        if not group_ids:
            return 0

    return await enqueue_sync_many(session, kind, [local_id], group_ids, action=action)
