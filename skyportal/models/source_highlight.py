__all__ = [
    "ALLOWED_SOURCE_REACTIONS",
    "HIGHLIGHT_WINDOW_DAYS",
    "WEEKLY_HIGHLIGHT_BUDGET",
    "SourceHighlight",
    "SourcePrediction",
    "SourceReaction",
]

import sqlalchemy as sa

from baselayer.app.models import Base

from .source_interest import ObjUserMixin

WEEKLY_HIGHLIGHT_BUDGET = 5
HIGHLIGHT_WINDOW_DAYS = 7
ALLOWED_SOURCE_REACTIONS = ("telescope", "eyes", "rocket", "bogus")


class SourceHighlight(ObjUserMixin, Base):
    """A user's scarce weekly highlight boost on a source."""

    __tablename__ = "source_highlights"
    __table_args__ = (
        sa.UniqueConstraint(
            "obj_id", "user_id", name="source_highlights_obj_user_uniq"
        ),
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


class SourcePrediction(ObjUserMixin, Base):
    """A user's pre-classification 'chocolate bet' prediction for a source."""

    __tablename__ = "source_predictions"
    __table_args__ = (
        sa.UniqueConstraint(
            "obj_id",
            "user_id",
            name="source_predictions_obj_user_uniq",
        ),
    )

    prediction = sa.Column(
        sa.String(32),
        nullable=False,
        index=True,
        doc="High-level predicted transient class (e.g. SN Ia, TDE, AGN, CV, Kilonova).",
    )
