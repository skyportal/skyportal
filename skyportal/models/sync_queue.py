__all__ = ["SyncQueue", "SYNC_QUEUE_KINDS", "SYNC_QUEUE_ACTIONS", "SYNC_QUEUE_STATES"]

import sqlalchemy as sa
from sqlalchemy.orm import relationship

from baselayer.app.models import Base

from .sync_copy import MARKER_KINDS

# Aligned with marker kinds so a queue row always names a record kind we can mark.
SYNC_QUEUE_KINDS = MARKER_KINDS

SYNC_QUEUE_ACTIONS = ("changed", "deleted")
SYNC_QUEUE_STATES = ("pending", "sending")


class SyncQueue(Base):
    """One pending delivery of a locally-authored record to a peer, per link.

    Written in the same transaction as the record by ``enqueue_sync``. The
    service claims rows with FOR UPDATE SKIP LOCKED, flips them to 'sending'
    while it posts, and deletes them on success. On failure the row goes back
    to 'pending' with the receiver's message and a later ``next_attempt_at``.
    """

    __tablename__ = "sync_queue"

    link_id = sa.Column(
        sa.ForeignKey("group_sync_links.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="The outgoing GroupSyncLink this row targets.",
    )
    link = relationship("GroupSyncLink")

    kind = sa.Column(
        sa.String,
        nullable=False,
        doc="Record kind: one of SYNC_QUEUE_KINDS (aligned with marker kinds).",
    )
    local_id = sa.Column(
        sa.BigInteger,
        nullable=False,
        doc="Owner-side primary key of the record to send.",
    )
    action = sa.Column(
        sa.String,
        nullable=False,
        doc="'changed' or 'deleted'.",
    )
    state = sa.Column(
        sa.String,
        nullable=False,
        default="pending",
        doc="'pending' (due) or 'sending' (claimed by a worker).",
    )

    attempts = sa.Column(
        sa.Integer,
        nullable=False,
        default=0,
        doc="Count of delivery attempts so far.",
    )
    next_attempt_at = sa.Column(
        sa.DateTime,
        nullable=True,
        index=True,
        doc="Earliest time this row may be picked up; NULL means ASAP.",
    )
    last_error = sa.Column(
        sa.String,
        nullable=True,
        doc="Receiver's message from the latest failed attempt, if any.",
    )

    __table_args__ = (
        sa.CheckConstraint(
            "kind IN ('comment', 'classification', 'filter', 'source', 'photometry', "
            "'spectrum')",
            name="sync_queue_kind_check",
        ),
        sa.CheckConstraint(
            "action IN ('changed', 'deleted')",
            name="sync_queue_action_check",
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'sending')",
            name="sync_queue_state_check",
        ),
        # Excluding 'sending' lets a change made during a send queue a fresh row.
        sa.Index(
            "sync_queue_pending_unique",
            "link_id",
            "kind",
            "local_id",
            "action",
            unique=True,
            postgresql_where=sa.text("state = 'pending'"),
        ),
    )
