__all__ = ["RomanSlitlessExposure"]

import sqlalchemy as sa
from sqlalchemy.orm import relationship

from baselayer.app.models import AccessibleIfRelatedRowsAreAccessible, Base, restricted

STATUSES = (
    "pending",  # matched to the source, not yet extracted
    "queued",  # sent to the analysis service
    "posted",  # part of a posted spectrum
    "refused",  # roman-slitless would not extract it (e.g. doubled traces)
    "failed",  # could not be read after every attempt
    "no_spectrum",  # extraction ran but gave no spectrum for it
)


class RomanSlitlessExposure(Base):
    """One Roman WFI prism or grism exposure of a source, and what became of it."""

    __tablename__ = "roman_slitless_exposures"
    create = update = delete = restricted
    read = AccessibleIfRelatedRowsAreAccessible(obj="read")

    obs_id = sa.Column(sa.String, nullable=False, doc="MAST obs_id of the L2 exposure.")
    obj_id = sa.Column(
        sa.ForeignKey("objs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    obj = relationship("Obj", doc="The source the exposure covers.")
    element = sa.Column(sa.String, nullable=False, doc="PRISM or GRISM.")
    mjd = sa.Column(sa.Float, nullable=False, doc="Mid-exposure MJD.")
    status = sa.Column(
        sa.Enum(*STATUSES, name="roman_slitless_status", validate_strings=True),
        nullable=False,
        default="pending",
        index=True,
    )
    message = sa.Column(sa.String, nullable=True, doc="Why it was refused or failed.")
    attempts = sa.Column(sa.Integer, nullable=False, default=0)
    analysis_id = sa.Column(
        sa.ForeignKey("obj_analyses.id", ondelete="SET NULL"), nullable=True
    )
    spectrum_id = sa.Column(
        sa.ForeignKey("spectra.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (sa.UniqueConstraint("obs_id", "obj_id"),)
