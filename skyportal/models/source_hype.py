__all__ = ["HYPE_WINDOW_DAYS", "WEEKLY_HYPE_BUDGET", "SourceHype"]

import sqlalchemy as sa

from baselayer.app.models import Base

from .source_interest import ObjUserMixin

WEEKLY_HYPE_BUDGET = 5
HYPE_WINDOW_DAYS = 7


class SourceHype(ObjUserMixin, Base):
    """A user's scarce weekly hype boost on a source."""

    __tablename__ = "source_hypes"
    __table_args__ = (
        sa.UniqueConstraint("obj_id", "user_id", name="source_hypes_obj_user_uniq"),
    )
