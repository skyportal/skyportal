__all__ = ["AnomalyQueue"]

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import relationship

from baselayer.app.models import Base

from .group import accessible_by_group_admins, accessible_by_group_members


class AnomalyQueue(Base):
    """A group's ranking of its recent sources by how unusual their light curves are.

    The priority metric that publishes the ranking exists only while the queue is on.
    """

    __tablename__ = "anomaly_queues"

    read = accessible_by_group_members
    create = update = delete = accessible_by_group_admins

    group_id = sa.Column(
        sa.ForeignKey("groups.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the group whose saved sources are ranked.",
    )
    group = relationship("Group", doc="The group whose saved sources are ranked.")
    instrument_id = sa.Column(
        sa.ForeignKey("instruments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the instrument whose photometry is scored.",
    )
    instrument = relationship(
        "Instrument", doc="The instrument whose photometry is scored."
    )
    author_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the User who created the queue.",
    )
    author = relationship("User", doc="The User who created the queue.")
    metric_id = sa.Column(
        sa.ForeignKey("priority_metrics.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
        doc="ID of the PriorityMetric publishing the ranking, while the queue is on.",
    )
    metric = relationship(
        "PriorityMetric", doc="The PriorityMetric publishing the ranking."
    )
    bands = sa.Column(
        ARRAY(sa.String), nullable=False, doc="Filters whose detections are pooled."
    )
    days = sa.Column(
        sa.Integer,
        nullable=False,
        doc="How many days back to look for saved sources and photometry.",
    )
    commenter_ids = sa.Column(
        ARRAY(sa.Integer),
        nullable=False,
        default=list,
        server_default="{}",
        doc="IDs of the Users whose comments can flag a source as unusual.",
    )
    comment_terms = sa.Column(
        ARRAY(sa.String),
        nullable=False,
        default=list,
        server_default="{}",
        doc="Words that flag a source when one of those Users comments with them.",
    )
    active = sa.Column(
        sa.Boolean,
        nullable=False,
        default=True,
        server_default=sa.text("true"),
        doc="Whether the queue is on.",
    )
    last_run = sa.Column(
        sa.DateTime,
        nullable=True,
        doc="UTC time of the last scoring run. Empty when a run is due.",
    )
    last_error = sa.Column(
        sa.String, nullable=True, doc="Why the last scoring run failed, if it did."
    )
    num_scored = sa.Column(
        sa.Integer, nullable=True, doc="Sources ranked by the last successful run."
    )
