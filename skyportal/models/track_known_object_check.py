__all__ = ["TrackKnownObjectCheck"]

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from baselayer.app.models import Base, restricted


class TrackKnownObjectCheck(Base):
    """The last JPL verdict on a broker's track, kept so it is not asked again."""

    __tablename__ = "track_known_object_checks"
    create = read = update = delete = restricted

    broker_id = sa.Column(
        sa.ForeignKey("brokers.id", ondelete="CASCADE"), nullable=False
    )
    survey = sa.Column(sa.String, nullable=False)
    track_id = sa.Column(sa.String, nullable=False)
    candids = sa.Column(
        JSONB, nullable=False, doc="Detections the verdict was computed from."
    )
    verdict = sa.Column(JSONB, nullable=False)

    __table_args__ = (sa.UniqueConstraint("broker_id", "survey", "track_id"),)
