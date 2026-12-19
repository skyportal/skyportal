__all__ = [
    "ALLOWED_SOURCE_REACTIONS",
    "HYPE_WINDOW_DAYS",
    "WEEKLY_HYPE_BUDGET",
    "SourceHype",
    "SourceReaction",
]

import sqlalchemy as sa

from baselayer.app.models import Base

from .source_interest import ObjUserMixin

WEEKLY_HYPE_BUDGET = 5
HYPE_WINDOW_DAYS = 7
ALLOWED_SOURCE_REACTIONS = ("telescope", "eyes", "rocket", "bogus")


class SourceHype(ObjUserMixin, Base):
    """A user's scarce weekly hype boost on a source."""

    __tablename__ = "source_hypes"
    __table_args__ = (
        sa.UniqueConstraint("obj_id", "user_id", name="source_hypes_obj_user_uniq"),
    )


class SourceReaction(ObjUserMixin, Base):
    """A lightweight astronomer reaction on a source (e.g. needs spectrum, watching)."""

    __tablename__ = "source_reactions"
    __table_args__ = (
        sa.UniqueConstraint(
            "obj_id",
            "user_id",
            "reaction",
            name="source_reactions_obj_user_reaction_uniq",
        ),
    )

    reaction = sa.Column(
        sa.String(16),
        nullable=False,
        index=True,
        doc="Reaction kind (telescope, eyes, rocket, bogus).",
    )
