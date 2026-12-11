__all__ = ["SourceAllocationTrigger"]

import sqlalchemy as sa
from sqlalchemy.orm import relationship

from baselayer.app.models import AccessibleIfRelatedRowsAreAccessible, Base


class SourceAllocationTrigger(Base):
    """A source-level trigger decision for an observing allocation."""

    __tablename__ = "source_allocation_triggers"
    __table_args__ = (sa.UniqueConstraint("obj_id", "allocation_id"),)

    create = read = update = delete = AccessibleIfRelatedRowsAreAccessible(
        obj="read", allocation="read"
    )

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
