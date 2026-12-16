__all__ = [
    "Comment",
    "CommentOnSpectrum",
    "CommentOnEarthquake",
    "CommentOnGCN",
    "CommentOnShift",
]

import os

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.declarative import declared_attr
from sqlalchemy.orm import deferred, relationship

from baselayer.app.env import load_env
from baselayer.app.models import (
    AccessibleIfRelatedRowsAreAccessible,
    AccessibleIfUserMatches,
    Base,
    UserAccessControl,
)
from baselayer.log import make_log

from ..utils.files import delete_file_data, save_file_data
from .group import accessible_by_groups_members
from .sync_copy import SyncCopyMixin

_, cfg = load_env()

log = make_log("models/comments")

"""
NOTE ON ADDING NEW COMMENT TYPES:
To add a new comment on <something> you need to
- Inherit from CommentMixin (as well as Base).
- Add the name of the table to backref_name on CommentMixin
- Add any additional columns, like references to a model the comment is on.
- Add the comment as a relationship with back_populates (etc.) on the model you are commenting on.
  (e.g., for CommentOnSpectrum you need to add "comments" to models/spectrum.py)
- Add a join to models/group_joins.py so comments will have groups associated with them.
- Add a join to models/user_token.py so comments will have a user associated with them.
- Update the API endpoints for comments, and the reducers to listen for changes in the comments.
- Update the app_server.py paths to accept the new type of comment upon API calls.

"""


class CommentMixin:
    text = sa.Column(sa.String, nullable=False, doc="Comment body.")

    channel = sa.Column(
        sa.String,
        nullable=True,
        index=True,
        doc="Conversation the comment belongs to, NULL for the main thread.",
    )

    system = sa.Column(
        sa.Boolean,
        nullable=False,
        server_default="false",
        doc="Whether the comment was posted by the app rather than typed by its author.",
    )

    attachment_name = sa.Column(
        sa.String, nullable=True, doc="Filename of the attachment."
    )

    @declared_attr
    def attachment_bytes(cls):
        return deferred(
            sa.Column(
                sa.types.LargeBinary,
                nullable=True,
                doc="Binary representation of the attachment.",
            )
        )

    _attachment_path = sa.Column(
        sa.String,
        nullable=True,
        doc="file path where the data of the attachment is saved.",
    )

    origin = sa.Column(sa.String, nullable=True, doc="Comment origin.")

    bot = sa.Column(
        sa.Boolean(),
        nullable=False,
        server_default="false",
        doc="Boolean indicating whether comment was posted via a bot (token-based request).",
    )

    @classmethod
    def backref_name(cls):
        if cls.__name__ == "Comment":
            return "comments"
        if cls.__name__ == "CommentOnSpectrum":
            return "comments_on_spectra"
        if cls.__name__ == "CommentOnGCN":
            return "comments_on_gcns"
        if cls.__name__ == "CommentOnShift":
            return "comments_on_shifts"
        if cls.__name__ == "CommentOnEarthquake":
            return "comments_on_earthquakes"

    @declared_attr
    def author(cls):
        return relationship(
            "User",
            back_populates=cls.backref_name(),
            doc="Comment's author.",
            uselist=False,
            foreign_keys=f"{cls.__name__}.author_id",
        )

    @declared_attr
    def author_id(cls):
        return sa.Column(
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
            doc="ID of the Comment author's User instance.",
        )

    @declared_attr
    def groups(cls):
        return relationship(
            "Group",
            secondary="group_" + cls.backref_name(),
            cascade="save-update, merge, refresh-expire, expunge",
            passive_deletes=True,
            doc="Groups that can see the comment.",
        )

    def construct_author_info_dict(self):
        return {
            field: getattr(self.author, field)
            for field in (
                "id",
                "username",
                "first_name",
                "last_name",
                "gravatar_url",
                "is_bot",
            )
        }

    def get_attachment_path(self):
        """
        Get the path to the attachment's data.
        """
        return self._attachment_path

    def save_data(self, filename, file_data):
        """
        Save the attachment's data to disk.
        """

        # there's a default value but it is best to provide a full path in the config
        root_folder = cfg.get("comments_folder", "comments_data")

        full_path = save_file_data(
            os.path.join(root_folder, self.__tablename__),
            str(self.id),
            filename,
            file_data,
        )

        # persist the filename
        self._attachment_path = full_path

    def delete_data(self):
        """
        Delete the attachment's data from disk.
        """

        root_folder = cfg.get("comments_folder", "comments_data")
        folders = {
            os.path.abspath(
                os.path.join(root_folder, self.__tablename__, str(self.id))
            ),
            os.path.abspath(os.path.join(root_folder, str(self.id))),
        }
        if self._attachment_path and (
            os.path.dirname(os.path.abspath(self._attachment_path)) in folders
        ):
            delete_file_data(self._attachment_path)

        # reset the filename
        self._attachment_path = None


def stream_access_logic(cls, user_or_token):
    """Comments the user may see given their stream access: authors always
    see their own comments, and system admins count as having access to
    every stream."""
    from .stream import StreamUser

    def unrestricted(column):
        return column.is_(None) | (sa.func.cardinality(column) == 0)

    user_id = UserAccessControl.user_id_from_user_or_token(user_or_token)
    if user_or_token.is_admin:
        return sa.select(cls).where(
            unrestricted(cls.hidden_stream_ids) | (cls.author_id == user_id)
        )
    user_streams = sa.func.array(
        sa.select(StreamUser.stream_id)
        .where(StreamUser.user_id == user_id)
        .scalar_subquery()
    )
    return sa.select(cls).where(
        sa.or_(
            cls.author_id == user_id,
            sa.and_(
                unrestricted(cls.stream_ids)
                | cls.stream_ids.contained_by(user_streams),
                unrestricted(cls.hidden_stream_ids)
                | ~cls.hidden_stream_ids.contained_by(user_streams),
            ),
        )
    )


class StreamAccessControl(UserAccessControl):
    # CustomUserAccessControl's DISTINCT keeps Postgres from inlining this filter
    def select_accessible_rows(self, cls, user_or_token, columns=None):
        stmt = stream_access_logic(cls, user_or_token)
        return stmt if columns is None else stmt.with_only_columns(*columns)


class Comment(Base, CommentMixin, SyncCopyMixin):
    """A comment made by a User or a Robot (via the API) on a Source."""

    create = AccessibleIfRelatedRowsAreAccessible(obj="read")

    read = (
        accessible_by_groups_members
        & AccessibleIfRelatedRowsAreAccessible(obj="read")
        & StreamAccessControl()
    )

    update = delete = AccessibleIfUserMatches("author")

    stream_ids = sa.Column(
        ARRAY(sa.Integer),
        nullable=True,
        doc="Only users with access to all of these streams can see the comment.",
    )

    hidden_stream_ids = sa.Column(
        ARRAY(sa.Integer),
        nullable=True,
        doc="Users with access to all of these streams cannot see the comment, "
        "e.g. the public version of a comment whose full version needs them.",
    )

    private_version_id = sa.Column(
        sa.ForeignKey("comments.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        doc="ID of the comment this one is the public version of.",
    )

    obj_id = sa.Column(
        sa.ForeignKey("objs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the Comment's Obj.",
    )

    obj = relationship(
        "Obj",
        back_populates="comments",
        doc="The Comment's Obj.",
    )


class CommentOnSpectrum(Base, CommentMixin):
    __tablename__ = "comments_on_spectra"

    create = AccessibleIfRelatedRowsAreAccessible(obj="read", spectrum="read")

    read = accessible_by_groups_members & AccessibleIfRelatedRowsAreAccessible(
        obj="read",
        spectrum="read",
    )

    update = delete = AccessibleIfUserMatches("author")

    obj_id = sa.Column(
        sa.ForeignKey("objs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the Comment's Obj.",
    )

    obj = relationship(
        "Obj",
        back_populates="comments_on_spectra",
        doc="The Comment's Obj.",
    )

    spectrum_id = sa.Column(
        sa.ForeignKey("spectra.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the Comment's Spectrum.",
    )
    spectrum = relationship(
        "Spectrum",
        back_populates="comments",
        doc="The Spectrum referred to by this comment.",
    )


class CommentOnGCN(Base, CommentMixin):
    __tablename__ = "comments_on_gcns"

    create = AccessibleIfRelatedRowsAreAccessible(gcn="read")

    read = accessible_by_groups_members & AccessibleIfRelatedRowsAreAccessible(
        gcn="read",
    )

    update = delete = AccessibleIfUserMatches("author")

    gcn_id = sa.Column(
        sa.ForeignKey("gcnevents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the Comment's GCN.",
    )
    gcn = relationship(
        "GcnEvent",
        back_populates="comments",
        doc="The GcnEvent referred to by this comment.",
    )


class CommentOnEarthquake(Base, CommentMixin):
    __tablename__ = "comments_on_earthquakes"

    create = AccessibleIfRelatedRowsAreAccessible(earthquake="read")

    read = accessible_by_groups_members & AccessibleIfRelatedRowsAreAccessible(
        earthquake="read",
    )

    update = delete = AccessibleIfUserMatches("author")

    earthquake_id = sa.Column(
        sa.ForeignKey("earthquakeevents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the Comment's Earthquake.",
    )
    earthquake = relationship(
        "EarthquakeEvent",
        back_populates="comments",
        doc="The Earthquake referred to by this comment.",
    )


class CommentOnShift(Base, CommentMixin):
    __tablename__ = "comments_on_shifts"

    create = AccessibleIfRelatedRowsAreAccessible(shift="read")

    read = accessible_by_groups_members & AccessibleIfRelatedRowsAreAccessible(
        shift="read",
    )

    update = delete = AccessibleIfUserMatches("author")

    shift_id = sa.Column(
        sa.ForeignKey("shifts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the Comment's Shift.",
    )
    shift = relationship(
        "Shift",
        back_populates="comments",
        doc="The Shift referred to by this comment.",
    )


@event.listens_for(Comment, "after_delete")
@event.listens_for(CommentOnSpectrum, "after_delete")
@event.listens_for(CommentOnGCN, "after_delete")
@event.listens_for(CommentOnEarthquake, "after_delete")
@event.listens_for(CommentOnShift, "after_delete")
def delete_comment_data_from_disk(mapper, connection, target):
    log(f"Deleting comment data for comment id={target.id}")
    target.delete_data()
