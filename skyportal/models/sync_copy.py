__all__ = ["SyncCopyMixin", "parse_sync_marker", "build_sync_marker"]

import sqlalchemy as sa
from sqlalchemy.ext.declarative import declared_attr

# Marker format:  <sender_url>|<author_username>|<kind>|<local_id>
#   - sender_url: sender's canonical base URL (normalize_peer_url(get_app_base_url()))
#   - author:     sender's author username, no '|' allowed
#   - kind:       'comment', 'classification', 'filter', 'source', 'photometry'
#   - local_id:   integer PK of the record on the sender
# Example:        http://localhost:5200|alice|comment|5012
# The URL is PR 1's canonical identity for an instance; the receiver resolves
# it to a local display label at UI time via PeerInstance.name.
# Senders validate before emitting; receivers refuse malformed markers.
MARKER_KINDS = ("comment", "classification", "filter", "source", "photometry")
MARKER_SEP = "|"


class SyncCopyError(ValueError):
    pass


def build_sync_marker(sender_url: str, author: str, kind: str, local_id: int) -> str:
    if MARKER_SEP in sender_url or MARKER_SEP in author:
        raise SyncCopyError(
            f"Neither sender_url nor author may contain {MARKER_SEP!r}."
        )
    if kind not in MARKER_KINDS:
        raise SyncCopyError(f"Unknown sync marker kind: {kind!r}.")
    return (
        f"{sender_url}{MARKER_SEP}{author}{MARKER_SEP}{kind}{MARKER_SEP}{int(local_id)}"
    )


def parse_sync_marker(marker: str) -> tuple[str, str, str, int]:
    """Return ``(sender_url, author, kind, local_id)`` or raise SyncCopyError."""
    if not marker:
        raise SyncCopyError("Empty sync marker.")
    parts = marker.split(MARKER_SEP)
    if len(parts) != 4:
        raise SyncCopyError(f"Malformed sync marker: {marker!r}.")
    sender_url, author, kind, local_id_s = parts
    if kind not in MARKER_KINDS:
        raise SyncCopyError(f"Unknown kind in marker: {marker!r}.")
    try:
        local_id = int(local_id_s)
    except ValueError as exc:
        raise SyncCopyError(f"Non-integer local id in marker: {marker!r}.") from exc
    return sender_url, author, kind, local_id


class SyncCopyMixin:
    """One column that identifies a record as a copy received from another
    SkyPortal instance through a group sync link.

    The marker encodes sender URL, author and record kind/id (see
    ``build_sync_marker``). The receiver's local label for the sender is
    resolved at display time via ``PeerInstance.name WHERE url == <sender_url>``,
    not stored on the row.

    Uniqueness is enforced by a PARTIAL index in the alembic migration
    (``WHERE sync_marker IS NOT NULL``), so NULL rows are not indexed.
    """

    sync_marker = sa.Column(
        sa.String,
        nullable=True,
        doc=(
            "Origin marker '<sender_url>|<author>|<kind>|<local_id>'. "
            "NULL on locally-authored records."
        ),
    )

    @declared_attr
    def __table_args__(cls):
        # Partial unique index: only non-NULL markers are indexed, so index
        # size tracks copy volume, not table size. Must match the alembic
        # migration or migra sees a diff.
        return (
            sa.Index(
                f"ix_{cls.__tablename__}_sync_marker",
                "sync_marker",
                unique=True,
                postgresql_where=sa.text("sync_marker IS NOT NULL"),
            ),
        )

    @property
    def is_sync_copy(self) -> bool:
        return self.sync_marker is not None

    def parse_marker(self) -> tuple[str, str, str, int] | None:
        """Return ``(sender_url, author, kind, local_id)`` or None if not a copy."""
        if not self.sync_marker:
            return None
        return parse_sync_marker(self.sync_marker)
