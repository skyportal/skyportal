__all__ = ["SourceAllocationTrigger"]

import sqlalchemy as sa
from sqlalchemy.orm import relationship

from baselayer.app.models import (
    AccessibleIfRelatedRowsAreAccessible,
    Base,
    CustomUserAccessControl,
)

from .source import Source


def readable_saved_source_ids(user_or_token):
    return Source.select(user_or_token, columns=[Source.obj_id]).where(
        Source.active.is_(True)
    )


def source_trigger_access(cls, user_or_token):
    return sa.select(cls).where(
        cls.obj_id.in_(readable_saved_source_ids(user_or_token))
    )


class SourceAllocationTrigger(Base):
    """A source-level trigger decision for an observing allocation."""

    __tablename__ = "source_allocation_triggers"
    __table_args__ = (sa.UniqueConstraint("obj_id", "allocation_id"),)

    create = read = update = delete = CustomUserAccessControl(
        source_trigger_access
    ) & AccessibleIfRelatedRowsAreAccessible(allocation="read")

    obj_id = sa.Column(
        sa.ForeignKey("objs.id", ondelete="CASCADE"),
        nullable=False,
    )
    allocation_id = sa.Column(
        sa.ForeignKey("allocations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    triggered = sa.Column(sa.Boolean, nullable=False)

    obj = relationship("Obj")
    allocation = relationship("Allocation")
