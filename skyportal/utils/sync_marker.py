"""Receiver-side helpers for group sync copy markers."""

from __future__ import annotations

import sqlalchemy as sa
from skyportal_py_models.peer_instances import normalize_peer_url

from ..models.group_sync_link import GroupSyncLink
from ..models.sync_copy import MARKER_KINDS, SyncCopyError, parse_sync_marker
from .app import get_app_base_url


class SyncMarkerRefused(Exception):
    """Raised with a user-visible message when an incoming marker is invalid."""


def _this_instance_url() -> str:
    """Canonical base URL for this instance."""
    return normalize_peer_url(get_app_base_url())


def refuse_own_marker(marker: str) -> None:
    """Refuse a marker whose sender URL is this instance's own URL."""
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
            "Refusing a sync_marker whose sender URL is this instance."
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
    from sqlalchemy.orm import selectinload

    return await session.scalar(
        sa.select(GroupSyncLink)
        .options(selectinload(GroupSyncLink.peer_instance))
        .where(
            GroupSyncLink.direction == "incoming",
            GroupSyncLink.state == "active",
            GroupSyncLink.bot_user_id == user_id,
        )
    )


def require_bot_for_marker(marker: str | None, bot_link: GroupSyncLink | None) -> None:
    """A sync_marker is only accepted on a request authenticated as a sync bot."""
    if marker and bot_link is None:
        raise SyncMarkerRefused("Only a sync bot may post a record with a sync_marker.")


# A comment, spectrum, or photometry point brings its source along.
_KIND_TO_DATA_TYPES: dict[str, set[str]] = {
    "comment": {"comments"},
    "classification": {"classifications"},
    "filter": {"filters"},
    "source": {"saved_sources", "comments", "spectra", "photometry"},
    "photometry": {"photometry"},
    "spectrum": {"spectra"},
}


def assert_marker_scoped_to_link(marker: str, bot_link: GroupSyncLink) -> None:
    """Refuse a marker whose URL isn't the link's peer URL or whose kind is
    not among the link's data_types. Blocks cross-link reuse of a bot token."""
    try:
        sender_url, _, kind, _ = parse_sync_marker(marker)
    except SyncCopyError as exc:
        raise SyncMarkerRefused(str(exc)) from exc
    try:
        peer_url = normalize_peer_url(bot_link.peer_instance.url)
        if normalize_peer_url(sender_url) != peer_url:
            raise SyncMarkerRefused("Marker sender URL does not match the bot's link.")
    except ValueError as exc:
        raise SyncMarkerRefused(f"Marker sender URL invalid: {exc}") from exc
    allowed = _KIND_TO_DATA_TYPES.get(kind, set())
    if not (allowed & set(bot_link.data_types or [])):
        raise SyncMarkerRefused(
            f"Marker kind {kind!r} is not among this link's data_types."
        )


def is_copy_of(table, sender_url: str, kind: str, local_id: int):
    """Match on the sender's record alone: its author may have been renamed since."""
    return sa.and_(
        table.sync_marker.startswith(f"{sender_url}|", autoescape=True),
        table.sync_marker.endswith(f"|{kind}|{local_id}", autoescape=True),
    )


def reject_edit_on_copy(
    marker: str | None,
    action: str = "edit",
    bot_link: GroupSyncLink | None = None,
) -> None:
    """Refuse a local user edit/delete on a sync copy.

    Pass ``bot_link`` when the caller is authenticated as a sync bot; the
    owner's own bot (matching URL) is allowed through, so the owner can
    remove or edit its copies via the sync service.
    """
    if not marker:
        return
    if bot_link is not None:
        try:
            sender_url, _, _, _ = parse_sync_marker(marker)
            if normalize_peer_url(sender_url) == normalize_peer_url(
                bot_link.peer_instance.url
            ):
                return
        except (SyncCopyError, ValueError, AttributeError):
            pass
    # Don't echo the marker back: it includes sender URL + author, and the
    # caller may be anyone who can read the record.
    raise SyncMarkerRefused(f"Cannot {action} a sync copy.")
