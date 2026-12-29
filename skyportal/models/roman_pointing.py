__all__ = ["RomanPointing"]

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from baselayer.app.models import Base, public, restricted


class RomanPointing(Base):
    """One Roman WFI L2 exposure of one detector, as MAST's CAOM lists it."""

    __tablename__ = "roman_pointings"
    index_created_at = False
    create = update = delete = restricted
    read = public

    obs_id = sa.Column(
        sa.String, nullable=False, unique=True, doc="MAST obs_id of the L2 exposure."
    )
    program = sa.Column(sa.Integer, nullable=True, index=True, doc="Roman program.")
    element = sa.Column(
        sa.String,
        nullable=False,
        index=True,
        doc="Optical element: F062, F087, F106, F129, F146, F158, F184, F213, PRISM or GRISM.",
    )
    detector = sa.Column(sa.String, nullable=True, doc="WFI01 to WFI18.")
    t_min = sa.Column(sa.Float, nullable=False, index=True, doc="Start MJD.")
    t_exptime = sa.Column(sa.Float, nullable=False, doc="Exposure time [s].")
    s_ra = sa.Column(sa.Float, nullable=False, doc="Footprint centre RA [deg].")
    s_dec = sa.Column(sa.Float, nullable=False, doc="Footprint centre Dec [deg].")
    vertices = sa.Column(
        JSONB, nullable=False, doc="Footprint corners as [[ra, dec], ...] [deg]."
    )

    __table_args__ = (sa.Index("ix_roman_pointings_s_dec_s_ra", "s_dec", "s_ra"),)
