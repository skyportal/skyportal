__all__ = ["Classification", "ClassificationEdit", "ClassificationVote"]

import sqlalchemy as sa
from sqlalchemy.orm import column_property, relationship

from baselayer.app.models import (
    AccessibleIfRelatedRowsAreAccessible,
    AccessibleIfUserMatches,
    Base,
)

from .group import accessible_by_groups_admins, accessible_by_groups_members
from .sync_copy import SyncCopyMixin
from .taxonomy import Taxonomy, ok_if_tax_and_obj_readable


class Classification(Base, SyncCopyMixin):
    """Classification of an Obj."""

    create = ok_if_tax_and_obj_readable
    read = accessible_by_groups_members & ok_if_tax_and_obj_readable
    update = delete = accessible_by_groups_admins | AccessibleIfUserMatches("author")

    classification = sa.Column(
        sa.String, nullable=False, index=True, doc="The assigned class."
    )
    origin = sa.Column(
        sa.String,
        nullable=True,
        index=True,
        doc="String describing the source of this classification.",
    )
    taxonomy_id = sa.Column(
        sa.ForeignKey("taxonomies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the Taxonomy in which this Classification was made.",
    )
    taxonomy = relationship(
        "Taxonomy",
        back_populates="classifications",
        doc="Taxonomy in which this Classification was made.",
    )
    taxonomy_name = column_property(
        sa.select(Taxonomy.name)
        .where(Taxonomy.id == taxonomy_id)
        .correlate_except(Taxonomy)
        .scalar_subquery(),
        doc="Name of the Taxonomy, stable across its versions.",
    )
    probability = sa.Column(
        sa.Float,
        doc="User-assigned probability of belonging to this class",
        nullable=True,
        index=True,
    )
    ml = sa.Column(
        sa.Boolean,
        doc="Whether this classification was made by a machine learning algorithm, or a human",
        nullable=False,
        server_default="false",
        index=True,
    )

    author_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the User that made this Classification",
    )
    author = relationship("User", doc="The User that made this classification.")
    author_name = sa.Column(
        sa.String,
        nullable=False,
        doc="User.username or Token.id of the Classification's author.",
    )
    obj_id = sa.Column(
        sa.ForeignKey("objs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the Classification's Obj.",
    )
    obj = relationship(
        "Obj", back_populates="classifications", doc="The Classification's Obj."
    )
    groups = relationship(
        "Group",
        secondary="group_classifications",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes=True,
        doc="Groups that can access this Classification.",
    )
    votes = relationship(
        "ClassificationVote",
        back_populates="classification",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes=True,
        doc="Classification votes for this classification.",
    )
    edits = relationship(
        "ClassificationEdit",
        back_populates="classification",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes=True,
        order_by="ClassificationEdit.created_at",
        doc="Record of the probability edits made to this classification.",
    )

    def format_author(self):
        user = self.author
        if self.author.is_bot:
            return self.author_name
        if not user.first_name or not user.last_name:
            return f"{self.author_name}" + (
                f" ({user.affiliations[0]})"
                if user.affiliations and len(user.affiliations) > 0
                else ""
            )

        formatted_affiliations = ", ".join(
            sorted(
                affiliation.capitalize()
                for affiliation in user.affiliations
                if affiliation
            )
        )
        return f"{user.first_name.capitalize()} {user.last_name.capitalize()}" + (
            f" ({formatted_affiliations})" if formatted_affiliations else ""
        )

    def to_dict_public(self):
        return {
            "classification": self.classification,
            "format_author": self.format_author(),
            "probability": self.probability,
            "ml": self.ml,
            "taxname": self.taxonomy.name if self.taxonomy else None,
        }


class ClassificationEdit(Base):
    """Record of a change to an existing Classification's probability, so that
    updating a classification in place (e.g. with the sliders) keeps a trace of
    who changed what and when.
    """

    create = read = update = delete = AccessibleIfRelatedRowsAreAccessible(
        classification="read"
    )

    classification_id = sa.Column(
        sa.ForeignKey("classifications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the Classification that was edited.",
    )
    classification = relationship(
        "Classification",
        back_populates="edits",
        doc="The Classification this edit was made to.",
    )
    editor_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the User that made this edit.",
    )
    editor = relationship("User", doc="The User that made this edit.")
    editor_name = sa.Column(
        sa.String,
        nullable=False,
        doc="User.username or Token.id of the editor.",
    )
    old_probability = sa.Column(
        sa.Float, nullable=True, doc="Probability before the edit."
    )
    new_probability = sa.Column(
        sa.Float, nullable=True, doc="Probability after the edit."
    )


class ClassificationVote(Base):
    """Record of an instance in which a Classification is voted up or down
    (as noted by thumbs up or down from the User on the Source page).
    """

    create = read = update = delete = AccessibleIfRelatedRowsAreAccessible(
        classification="read"
    )

    classification_id = sa.Column(
        sa.ForeignKey("classifications.id", ondelete="CASCADE"),
        nullable=False,
        unique=False,
        index=True,
        doc="Object ID for which the vote was registered.",
    )
    classification = relationship(
        "Classification",
        back_populates="votes",
        doc="The Classification the vote is associated with.",
    )
    voter_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the User that made this ClassificationVote",
    )
    voter = relationship("User", doc="The User that scanned this source.")
    vote = sa.Column(
        sa.Integer,
        doc="User-assigned vote for classification (will generally be 1 for upvote and -1 for downvote)",
        nullable=False,
        index=True,
    )
