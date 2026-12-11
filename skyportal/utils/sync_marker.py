"""Receiver-side helpers for group sync copy markers.

A sync copy is any record whose ``sync_marker`` column is set. On the
receiving side, these helpers:

- find out whether the current request is authenticated as a sync bot,
- refuse a marker whose sender URL equals this instance's own URL (loop guard),
- resolve the local GroupSyncLink the copy came in through,
- refuse marker edits by local users.
"""

from __future__ import annotations

import sqlalchemy as sa
from skyportal_py_models.peer_instances import normalize_peer_url

from ..models.group_sync_link import GroupSyncLink
from ..models.sync_copy import MARKER_KINDS, SyncCopyError, parse_sync_marker
from .app import get_app_base_url


class SyncMarkerRefused(Exception):
    """Raised with a user-visible message when an incoming marker is invalid."""


def _this_instance_url() -> str:
    """Canonical base URL for this instance, matching PR 1's peer identity."""
    return normalize_peer_url(get_app_base_url())


def refuse_own_marker(marker: str) -> None:
    """Refuse a marker whose sender URL is this instance's own URL.
    Second guard against a sync loop (first guard: copies are never queued)."""
    try:
        sender_url, _, _, _ = parse_sync_marker(marker)
    except SyncCopyError as exc:
        raise SyncMarkerRefused(str(exc)) from exc
    try:
        sender_url = normalize_peer_url(sender_url)
    except ValueError as exc:
        raise SyncMarkerRefused(f"Marker carries an invalid sender URL: {exc}") from exc
    if sender_url == _this_instance_url():
        raise SyncMarkerRefused(
            f"Refusing a sync_marker whose sender URL is this instance ({sender_url!r})."
        )


def expect_marker_kind(marker: str, kind: str) -> None:
    """Refuse a marker whose kind does not match the endpoint accepting it."""
    if kind not in MARKER_KINDS:
        raise SyncMarkerRefused(f"Unknown marker kind: {kind!r}.")
    try:
        _, _, marker_kind, _ = parse_sync_marker(marker)
    except SyncCopyError as exc:
        raise SyncMarkerRefused(str(exc)) from exc
    if marker_kind != kind:
        raise SyncMarkerRefused(
            f"Marker kind {marker_kind!r} does not match endpoint ({kind!r})."
        )


async def resolve_sync_bot_link(session, user_or_token) -> GroupSyncLink | None:
    """Return the active incoming GroupSyncLink whose bot is this user.

    Returns None when the request is not authenticated as a sync bot (so the
    caller can refuse any sync_marker that was supplied).
    """
    user_id = getattr(user_or_token, "created_by_id", None) or getattr(
        user_or_token, "id", None
    )
    if user_id is None:
        return None
    return await session.scalar(
        sa.select(GroupSyncLink).where(
            GroupSyncLink.direction == "incoming",
            GroupSyncLink.state == "active",
            GroupSyncLink.bot_user_id == user_id,
        )
    )


def require_bot_for_marker(marker: str | None, bot_link: GroupSyncLink | None) -> None:
    """A sync_marker is only accepted on a request authenticated as a sync bot."""
    if marker and bot_link is None:
        raise SyncMarkerRefused("Only a sync bot may post a record with a sync_marker.")


def reject_edit_on_copy(marker: str | None, action: str = "edit") -> None:
    """Refuse any local user edit/delete/group-change on a sync copy."""
    if marker:
        raise SyncMarkerRefused(
            f"Cannot {action} a sync copy ({marker}); only its owner instance may change it."
        )
