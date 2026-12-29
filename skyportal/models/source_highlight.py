__all__ = [
    "ALLOWED_SOURCE_REACTIONS",
    "HIGHLIGHT_WINDOW_DAYS",
    "WEEKLY_HIGHLIGHT_BUDGET",
    "AstroNoteHighlight",
    "GcnEventHighlight",
    "SourceHighlight",
    "SourcePrediction",
    "SourceReaction",
]

import sqlalchemy as sa
from sqlalchemy.orm import relationship

from baselayer.app.models import (
    AccessibleIfRelatedRowsAreAccessible,
    AccessibleIfUserMatches,
    Base,
)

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


class AstroNoteHighlight(Base):
    """A user's scarce weekly highlight boost on a TNS AstroNote."""

    __tablename__ = "astronote_highlights"
    __table_args__ = (
        sa.UniqueConstraint(
            "astronote_id",
            "user_id",
            name="astronote_highlights_astronote_user_uniq",
        ),
    )

    create = read = AccessibleIfRelatedRowsAreAccessible(astronote="read")
    update = delete = AccessibleIfUserMatches("user")

    astronote_id = sa.Column(
        sa.String,
        sa.ForeignKey("tns_astronotes.astronote_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the TNSAstroNote the highlight relates to.",
    )
    astronote = relationship(
        "TNSAstroNote",
        doc="The TNSAstroNote the highlight relates to.",
    )
    user_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the User the highlight belongs to.",
    )
    user = relationship("User", doc="The User the highlight belongs to.")


class GcnEventHighlight(Base):
    """A user's scarce weekly highlight boost on a GCN event."""

    __tablename__ = "gcn_event_highlights"
    __table_args__ = (
        sa.UniqueConstraint(
            "dateobs",
            "user_id",
            name="gcn_event_highlights_dateobs_user_uniq",
        ),
    )

    create = read = AccessibleIfRelatedRowsAreAccessible(gcnevent="read")
    update = delete = AccessibleIfUserMatches("user")

    dateobs = sa.Column(
        sa.DateTime,
        sa.ForeignKey("gcnevents.dateobs", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="UTC event timestamp of the GcnEvent the highlight relates to.",
    )
    gcnevent = relationship(
        "GcnEvent",
        doc="The GcnEvent the highlight relates to.",
    )
    user_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the User the highlight belongs to.",
    )
    user = relationship("User", doc="The User the highlight belongs to.")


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
    """A user's pre-classification prediction for a source."""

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
