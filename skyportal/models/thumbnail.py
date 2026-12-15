__all__ = ["Thumbnail"]

import os

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.orm import relationship

from baselayer.app.models import AccessibleIfRelatedRowsAreAccessible, Base
from baselayer.log import make_log

from ..enum_types import thumbnail_types
from ..utils.thumbnail import image_is_grayscale

log = make_log("models.thumbnail")


class Thumbnail(Base):
    """Thumbnail image centered on the location of an Obj."""

    create = read = AccessibleIfRelatedRowsAreAccessible(obj="read")

    index_created_at = False

    __table_args__ = (
        sa.Index("ix_thumbnails_obj_id_type", "obj_id", "type"),
        # NULL surveys stay exempt, so sdss/ps1 keep several rows per obj; NULL
        # labels count as one value, so unlabeled alert cutouts still upsert by survey.
        sa.Index(
            "thumbnails_obj_id_type_survey_label_key",
            "obj_id",
            "type",
            "survey",
            sa.func.coalesce(sa.column("label"), sa.literal_column("''")),
            unique=True,
        ),
    )

    type = sa.Column(
        thumbnail_types, doc="Thumbnail type (e.g., ref, new, sub, ls, ps1, ...)"
    )
    file_uri = sa.Column(
        sa.String(),
        nullable=True,
        doc="Path of the Thumbnail on the machine running SkyPortal.",
    )
    public_url = sa.Column(
        sa.String(),
        nullable=True,
        doc="Publically accessible URL of the thumbnail.",
    )
    origin = sa.Column(sa.String, nullable=True, doc="Origin of the Thumbnail.")
    survey = sa.Column(
        sa.String,
        nullable=True,
        doc="Survey the cutout came from (e.g. ZTF, LSST), for per-survey labeling; "
        "NULL for all-sky archival thumbnails (sdss, ps1, ...) and legacy rows.",
    )
    label = sa.Column(
        sa.String,
        nullable=True,
        doc="Display title of the thumbnail (e.g. 'Roman F213'), shown in place of "
        "its type. Required for 'cutout' thumbnails, which it tells apart.",
    )
    obj = relationship(
        "Obj",
        back_populates="thumbnails",
        uselist=False,
        doc="The Thumbnail's Obj.",
    )
    obj_id = sa.Column(
        sa.ForeignKey("objs.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        doc="ID of the thumbnail's obj.",
    )
    observed_at = sa.Column(
        sa.DateTime,
        nullable=True,
        doc="UTC time of the alert observation the cutout comes from; NULL for "
        "archival thumbnails and when unknown.",
    )
    field_of_view = sa.Column(
        sa.Float,
        nullable=True,
        doc="Side of the image on the sky, in arcseconds; NULL when unknown, "
        "where the survey's usual cutout size applies.",
    )
    is_grayscale = sa.Column(
        sa.Boolean(),
        nullable=True,
        doc="Whether the thumbnail is (mostly) grayscale. NULL until a remote "
        "(public_url-only) thumbnail is classified by the thumbnail_queue service.",
    )


@event.listens_for(Thumbnail, "before_insert")
def classify_thumbnail_grayscale(mapper, connection, target):
    # Remote thumbnails are left to the thumbnail_queue service, off the request path.
    if target.file_uri is not None and target.is_grayscale is None:
        target.is_grayscale = image_is_grayscale(target.file_uri)


@event.listens_for(Thumbnail, "after_delete")
def delete_thumbnail_from_disk(mapper, connection, target):
    if target.file_uri is not None:
        try:
            os.remove(target.file_uri)
        except OSError as e:
            log(f"Error deleting thumbnail file {target.file_uri}: {e}")
