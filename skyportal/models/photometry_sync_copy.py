__all__ = ["PhotometrySyncCopy"]

import sqlalchemy as sa
from sqlalchemy.orm import relationship

from baselayer.app.models import (
    AccessibleIfRelatedRowsAreAccessible,
    Base,
    restricted,
)


class PhotometrySyncCopy(Base):
    """Side table marking a Photometry row as a copy received through a group
    sync link.

    Photometry is a very large table (one row per flux point). Keeping the
    copy marker out of line means local points pay nothing: only sync copies
    get a row here. Marker format is the same as other record types
    (see ``models/sync_copy.py``).
    """

    __tablename__ = "photometry_sync_copies"

    read = AccessibleIfRelatedRowsAreAccessible(photometry="read")
    create = update = delete = restricted

    photometry_id = sa.Column(
        sa.BigInteger,
        sa.ForeignKey("photometry.id", ondelete="CASCADE"),
        nullable=False,
        doc="ID of the Photometry row this copy marker applies to.",
    )
    photometry = relationship(
        "Photometry",
        back_populates="sync_copy",
        doc="The Photometry row this copy marker applies to.",
    )

    sync_marker = sa.Column(
        sa.String,
        nullable=False,
        doc="Origin marker '<sender_url>|<author>|photometry|<local_id>'.",
    )

    # Match the migration exactly so alembic autogenerate / migra see no diff.
    __table_args__ = (
        sa.UniqueConstraint(
            "photometry_id", name="uq_photometry_sync_copies_photometry_id"
        ),
        sa.UniqueConstraint(
            "sync_marker", name="uq_photometry_sync_copies_sync_marker"
        ),
        sa.Index("ix_photometry_sync_copies_photometry_id", "photometry_id"),
    )
