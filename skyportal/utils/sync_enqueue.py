"""Shared sender-side enqueue for group sync records."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert

from baselayer.app.models import utcnow

from ..models.group_sync_link import GroupSyncLink
from ..models.source import Source
from ..models.sync_queue import SYNC_QUEUE_ACTIONS, SYNC_QUEUE_KINDS, SyncQueue

# Marker kinds and link data types do not use the same vocabulary.
_KIND_TO_DATA_TYPE = {
    "comment": "comments",
    "classification": "classifications",
    "filter": "filters",
    "source": "saved_sources",
    "photometry": "photometry",
    "spectrum": "spectra",
}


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
    if getattr(record, "stream_ids", None) or getattr(
        record, "hidden_stream_ids", None
    ):
        return 0

    local_id = getattr(record, "id", None)
    if local_id is None:
        raise ValueError("Record must be flushed (have an id) before enqueuing.")
    if not group_ids:
        return 0

    # Comments attach to a Source row; without an active one, there's nothing
    # for the service to sync. Delivery-time check still runs as a defense
    # against an unsave between enqueue and send.
    if kind == "comment":
        saved = (
            (
                await session.execute(
                    sa.select(Source.group_id).where(
                        Source.obj_id == record.obj_id,
                        Source.group_id.in_(group_ids),
                        Source.active.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        group_ids = [gid for gid in group_ids if gid in set(saved)]
        if not group_ids:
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
    ]
    stmt = (
        pg_insert(SyncQueue.__table__)
        .values(rows)
        .on_conflict_do_nothing(
            index_elements=["link_id", "kind", "local_id", "action"],
            index_where=sa.text("state = 'pending'"),
        )
    )
    result = await session.execute(stmt)
    return result.rowcount or 0
