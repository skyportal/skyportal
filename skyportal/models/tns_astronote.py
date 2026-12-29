__all__ = ["TNSAstroNote"]

import sqlalchemy as sa

from baselayer.app.models import Base, public, restricted


class TNSAstroNote(Base):
    """A public TNS AstroNote ingested from https://www.wis-tns.org/astronotes."""

    __tablename__ = "tns_astronotes"

    read = public
    create = update = delete = restricted

    astronote_id = sa.Column(
        sa.String,
        nullable=False,
        unique=True,
        index=True,
        doc="TNS AstroNote identifier, e.g. '2026-396'.",
    )
    url = sa.Column(
        sa.String,
        nullable=False,
        doc="Canonical URL of the AstroNote on wis-tns.org.",
    )
    title = sa.Column(
        sa.String,
        nullable=False,
        doc="Title of the TNS AstroNote.",
    )
    note_type = sa.Column(
        sa.String,
        nullable=True,
        doc="TNS AstroNote category, e.g. 'Object/s-Discovery/Classification'.",
    )
    authors = sa.Column(
        sa.String,
        nullable=True,
        doc="Author and co-author listing from TNS.",
    )
    abstract = sa.Column(
        sa.String,
        nullable=True,
        doc="Abstract or summary snippet of the AstroNote.",
    )
    keywords = sa.Column(
        sa.ARRAY(sa.String),
        nullable=False,
        server_default="{}",
        doc="TNS AstroNote keywords.",
    )
    related_tns_names = sa.Column(
        sa.ARRAY(sa.String),
        nullable=False,
        server_default="{}",
        doc="TNS transient names referenced by this AstroNote (e.g. '2026aoeh').",
    )
    released_at = sa.Column(
        sa.DateTime,
        nullable=True,
        index=True,
        doc="UTC timestamp when the AstroNote was published or last modified on TNS.",
    )
