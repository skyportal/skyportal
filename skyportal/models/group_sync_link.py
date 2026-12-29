__all__ = ["GroupSyncLink"]

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY as pg_array
from sqlalchemy.orm import relationship
from sqlalchemy_utils.types.encrypted.encrypted_type import (
    AesEngine,
    StringEncryptedType,
)

from baselayer.app.env import load_env
from baselayer.app.models import Base, CustomUserAccessControl

from .group import accessible_by_group_admins, accessible_by_group_members


def _sync_link_read_access(cls, user_or_token):
    # Peer-triggered endpoints hold tokens with "Sync peers" only (not System
    # admin); they must be able to read the row they're acting on without
    # being a member of the local partner group.
    if "Sync peers" in user_or_token.permissions:
        return sa.select(cls)
    return accessible_by_group_members.select_accessible_rows(cls, user_or_token)


def _sync_link_write_access(cls, user_or_token):
    if "Sync peers" in user_or_token.permissions:
        return sa.select(cls)
    return accessible_by_group_admins.select_accessible_rows(cls, user_or_token)


_, cfg = load_env()

DIRECTIONS = ("outgoing", "incoming")
STATES = (
    "pending_outgoing",  # sender's row, awaiting partner's accept/reject
    "pending_incoming",  # partner's row, awaiting its group admin's accept/reject
    "active",  # both sides agreed, bot token present on sender
    "rejected",  # partner refused
    "removed",  # torn down on either side
)
DATA_TYPES = (
    "saved_sources",
    "comments",
    "filters",
    "classifications",
    "photometry",
    "spectra",
)

# ACLs each data type requires on the bot token. Keys must stay in sync with
# DATA_TYPES; values must stay within the "Sync bot" role's ACLs in
# model_util.py (a token's permissions are capped by its owner's).
DATA_TYPE_ACLS = {
    # 'Upload data' here lets a comments-link bot save the source before commenting.
    "saved_sources": ["Upload data"],
    "comments": ["Comment", "Upload data"],
    "classifications": ["Classify"],
    "filters": ["Upload data"],
    "photometry": [
        "Upload data",
        "Manage photometry",
        "Manage instruments",
        "Manage telescopes",
    ],
    "spectra": ["Upload data"],
}


class GroupSyncLink(Base):
    """One direction of group-to-group sync between two SkyPortal instances.

    A row with ``direction = 'outgoing'`` lives on the sender and holds the
    encrypted bot token once active. A row with ``direction = 'incoming'``
    lives on the partner and holds the bot user it created on acceptance.
    """

    __tablename__ = "group_sync_links"

    read = CustomUserAccessControl(_sync_link_read_access)
    create = update = delete = CustomUserAccessControl(_sync_link_write_access)

    group_id = sa.Column(
        sa.ForeignKey("groups.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        doc="The local group this link belongs to.",
    )
    group = relationship("Group", doc="The local group this link belongs to.")

    peer_instance_id = sa.Column(
        sa.ForeignKey("peer_instances.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
        doc="The plugged peer this link talks to.",
    )
    peer_instance = relationship("PeerInstance")

    direction = sa.Column(
        sa.String(16),
        nullable=False,
        doc="'outgoing' on the sender side, 'incoming' on the partner side.",
    )
    state = sa.Column(
        sa.String(32),
        nullable=False,
        doc="Link lifecycle: pending_outgoing | pending_incoming | active | rejected | removed.",
    )
    data_types = sa.Column(
        pg_array(sa.String),
        nullable=False,
        doc="Which record types this link carries.",
    )
    message = sa.Column(
        sa.String,
        nullable=True,
        doc="What the sender said when proposing the link.",
    )

    partner_group_id = sa.Column(
        sa.Integer,
        nullable=False,
        doc="The paired group's local ID on the peer instance (no FK, cross-DB).",
    )
    partner_group_name = sa.Column(
        sa.String,
        nullable=True,
        doc="Cached display name of the paired group; populated at link setup.",
    )
    remote_link_id = sa.Column(
        sa.Integer,
        nullable=True,
        doc="The paired GroupSyncLink row's ID on the peer, once known.",
    )

    # Sender side only, set on 'accepted'.
    _bot_token = sa.Column(
        StringEncryptedType(sa.String, cfg["app.secret_key"], AesEngine, "pkcs5"),
        nullable=True,
        doc="Bot token on the partner, used by the sync service to write there.",
    )

    # Partner side only, set at acceptance time.
    bot_user_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        doc="The sync bot account created on this instance for the sender to write under.",
    )
    bot_user = relationship("User", foreign_keys=[bot_user_id])

    rejection_reason = sa.Column(
        sa.String(512),
        nullable=True,
        doc="Why the link was rejected, if any.",
    )

    @property
    def bot_token(self) -> str | None:
        return self._bot_token

    @bot_token.setter
    def bot_token(self, value: str | None) -> None:
        self._bot_token = value

    __table_args__ = (
        sa.CheckConstraint(
            "direction IN ('outgoing', 'incoming')",
            name="group_sync_links_direction_check",
        ),
        sa.CheckConstraint(
            "state IN ('pending_outgoing', 'pending_incoming', 'active', 'rejected', 'removed')",
            name="group_sync_links_state_check",
        ),
        # One outgoing link per (group, peer, partner group).
        sa.Index(
            "group_sync_links_outgoing_unique",
            "group_id",
            "peer_instance_id",
            "partner_group_id",
            unique=True,
            postgresql_where=sa.text(
                "direction = 'outgoing' AND state NOT IN ('removed', 'rejected')"
            ),
        ),
        # Same for incoming, keyed by the remote link id so re-proposals are idempotent.
        sa.Index(
            "group_sync_links_incoming_unique",
            "peer_instance_id",
            "remote_link_id",
            unique=True,
            postgresql_where=sa.text(
                "direction = 'incoming' AND state NOT IN ('removed', 'rejected')"
            ),
        ),
    )
