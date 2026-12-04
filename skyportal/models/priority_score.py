__all__ = ["PriorityMetric", "ObjPriorityScore"]

import sqlalchemy as sa
from sqlalchemy.orm import relationship
from sqlalchemy.schema import UniqueConstraint

from baselayer.app.models import (
    AccessibleIfRelatedRowsAreAccessible,
    AccessibleIfUserMatches,
    Base,
)

from .group import accessible_by_groups_admins, accessible_by_groups_members


class PriorityMetric(Base):
    """Named science-priority metric used to rank objects on the Source List."""

    __tablename__ = "priority_metrics"

    read = accessible_by_groups_members
    update = delete = accessible_by_groups_admins | AccessibleIfUserMatches("author")

    origin = sa.Column(
        sa.String,
        nullable=False,
        index=True,
        doc="Identifier of the model, script, or service that produces this metric.",
    )
    name = sa.Column(
        sa.String,
        nullable=False,
        index=True,
        doc="Machine-readable metric name, unique within an origin.",
    )
    display_name = sa.Column(
        sa.String,
        nullable=False,
        doc="Human-readable label shown in the Source List priority selector.",
    )
    description = sa.Column(
        sa.String,
        nullable=True,
        doc="Optional description of what this priority metric measures.",
    )
    higher_is_better = sa.Column(
        sa.Boolean,
        nullable=False,
        default=True,
        server_default=sa.text("true"),
        doc="Whether larger numeric scores indicate higher priority.",
    )
    author_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the User who registered this metric.",
    )
    author = relationship(
        "User",
        foreign_keys=[author_id],
        doc="User who registered this metric.",
    )
    groups = relationship(
        "Group",
        secondary="group_priority_metrics",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes=True,
        doc="Groups that can see this priority metric.",
    )

    __table_args__ = (UniqueConstraint("origin", "name"),)


class ObjPriorityScore(Base):
    """Current priority score for an Obj under a given PriorityMetric."""

    __tablename__ = "obj_priority_scores"

    read = AccessibleIfRelatedRowsAreAccessible(obj="read", metric="read")
    create = AccessibleIfRelatedRowsAreAccessible(obj="read", metric="update")
    update = delete = AccessibleIfUserMatches(
        "author"
    ) | AccessibleIfRelatedRowsAreAccessible(metric="update")

    obj_id = sa.Column(
        sa.ForeignKey("objs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the scored Obj.",
    )
    obj = relationship("Obj", doc="The scored Obj.")

    metric_id = sa.Column(
        sa.ForeignKey("priority_metrics.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the PriorityMetric this score belongs to.",
    )
    metric = relationship("PriorityMetric", doc="The PriorityMetric for this score.")

    score = sa.Column(
        sa.Float,
        nullable=False,
        doc="Numeric priority score used for ordering.",
    )
    prev_score = sa.Column(
        sa.Float,
        nullable=True,
        doc="Previous score recorded before the latest update.",
    )
    reason = sa.Column(
        sa.String,
        nullable=True,
        doc="Short explanation of why the object received this score.",
    )
    expires_at = sa.Column(
        sa.DateTime,
        nullable=True,
        index=True,
        doc="Optional UTC timestamp after which this score is considered stale.",
    )
    author_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the User who posted this score.",
    )
    author = relationship(
        "User",
        foreign_keys=[author_id],
        doc="User who posted this score.",
    )

    __table_args__ = (
        UniqueConstraint("obj_id", "metric_id"),
        sa.Index(
            "ix_obj_priority_scores_metric_score_obj", "metric_id", "score", "obj_id"
        ),
    )
