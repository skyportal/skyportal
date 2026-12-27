__all__ = ["Obj"]

import asyncio
import io
import os
import re
import uuid

import astroplan
import conesearch_alchemy
import dustmaps.sfd
import healpix_alchemy
import numpy as np
import requests
import sqlalchemy as sa
from astropy import coordinates as ap_coord
from astropy import units as u
from astropy.io.votable import parse as votable_parse
from astropy.table import unique as table_unique
from astroquery.mast import Observations
from dustmaps.config import config
from PIL import Image, UnidentifiedImageError
from sqlalchemy import event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from baselayer.app.env import load_env
from baselayer.app.models import (
    Base,
    CustomUserAccessControl,
    DBSession,
    public,
    restricted,
)
from baselayer.log import make_log

from .candidate import Candidate
from .cosmo import cosmo
from .photometric_series import PhotometricSeries
from .photometry import Photometry
from .spectrum import Spectrum
from .thumbnail import Thumbnail

_, cfg = load_env()
log = make_log("models.obj")

# The minimum signal-to-noise ratio to consider a photometry point as a detection
PHOT_DETECTION_THRESHOLD = cfg["misc.photometry_detection_threshold_nsigma"]

PS1_CUTOUT_TIMEOUT = 15  # seconds
# SkyMapper's SIAP (also used for HST/Chandra/JWST lookups) can be slow; give it
# more headroom since these are on-demand.
SKYMAPPER_CUTOUT_TIMEOUT = 30  # seconds
ON_DEMAND_LOOKUP_TIMEOUT = 45  # seconds

# download dustmap if required; the folder is relative to the repo root, which
# is not every entry point's cwd (the docs build runs from doc/)
config["data_dir"] = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    cfg["misc.dustmap_folder"],
)
required_files = ["sfd/SFD_dust_4096_ngp.fits", "sfd/SFD_dust_4096_sgp.fits"]
if any(
    not os.path.isfile(os.path.join(config["data_dir"], required_file))
    for required_file in required_files
):
    try:
        dustmaps.sfd.fetch()
    except Exception as e:
        # importing models must not depend on a third-party host being up
        log(f"Could not fetch SFD dustmaps: {e}")


def delete_obj_if_all_data_owned(cls, user_or_token):
    from .source import Source

    allow_nonadmins = cfg.get("misc.allow_nonadmins_delete_objs", False)

    deletable_photometry = Photometry.select(user_or_token, mode="delete").subquery()
    nondeletable_photometry = (
        sa.select(Photometry.obj_id)
        .join(
            deletable_photometry,
            deletable_photometry.c.id == Photometry.id,
            isouter=True,
        )
        .where(deletable_photometry.c.id.is_(None))
        .distinct(Photometry.obj_id)
        .subquery()
    )

    deletable_photometric_series = PhotometricSeries.select(
        user_or_token, mode="delete"
    ).subquery()
    nondeletable_photometric_series = (
        sa.select(PhotometricSeries.obj_id)
        .join(
            deletable_photometric_series,
            deletable_photometric_series.c.id == PhotometricSeries.id,
            isouter=True,
        )
        .where(deletable_photometric_series.c.id.is_(None))
        .distinct(PhotometricSeries.obj_id)
        .subquery()
    )

    deletable_spectra = Spectrum.select(user_or_token, mode="delete").subquery()
    nondeletable_spectra = (
        sa.select(Spectrum.obj_id)
        .join(
            deletable_spectra,
            deletable_spectra.c.id == Spectrum.id,
            isouter=True,
        )
        .where(deletable_spectra.c.id.is_(None))
        .distinct(Spectrum.obj_id)
        .subquery()
    )

    deletable_candidates = Candidate.select(user_or_token, mode="delete").subquery()
    nondeletable_candidates = (
        sa.select(Candidate.obj_id)
        .join(
            deletable_candidates,
            deletable_candidates.c.id == Candidate.id,
            isouter=True,
        )
        .where(deletable_candidates.c.id.is_(None))
        .distinct(Candidate.obj_id)
        .subquery()
    )

    deletable_sources = Source.select(user_or_token, mode="delete").subquery()
    nondeletable_sources = (
        sa.select(Source.obj_id)
        .join(
            deletable_sources,
            deletable_sources.c.id == Source.id,
            isouter=True,
        )
        .where(deletable_sources.c.id.is_(None))
        .distinct(Source.obj_id)
        .subquery()
    )

    return (
        sa.select(cls)
        .join(
            nondeletable_photometry,
            nondeletable_photometry.c.obj_id == cls.id,
            isouter=True,
        )
        .where(nondeletable_photometry.c.obj_id.is_(None))
        .join(
            nondeletable_photometric_series,
            nondeletable_photometric_series.c.obj_id == cls.id,
            isouter=True,
        )
        .where(nondeletable_photometric_series.c.obj_id.is_(None))
        .join(
            nondeletable_spectra,
            nondeletable_spectra.c.obj_id == cls.id,
            isouter=True,
        )
        .where(nondeletable_spectra.c.obj_id.is_(None))
        .join(
            nondeletable_candidates,
            nondeletable_candidates.c.obj_id == cls.id,
            isouter=True,
        )
        .where(nondeletable_candidates.c.obj_id.is_(None))
        .join(
            nondeletable_sources,
            nondeletable_sources.c.obj_id == cls.id,
            isouter=True,
        )
        .where(nondeletable_sources.c.obj_id.is_(None))
        .where(sa.literal(allow_nonadmins))
    )


class Obj(Base, conesearch_alchemy.Point):
    """A record of an astronomical Object and its metadata, such as position,
    positional uncertainties, name, and redshift."""

    update = public
    delete = restricted | CustomUserAccessControl(delete_obj_if_all_data_owned)

    id = sa.Column(sa.String, primary_key=True, doc="Name of the object.")
    # TODO should this column type be decimal? fixed-precision numeric

    ra_dis = sa.Column(sa.Float, doc="J2000 Right Ascension at discovery time [deg].")
    dec_dis = sa.Column(sa.Float, doc="J2000 Declination at discovery time [deg].")

    ra_err = sa.Column(
        sa.Float,
        nullable=True,
        doc="Error on J2000 Right Ascension at discovery time [deg].",
    )
    dec_err = sa.Column(
        sa.Float,
        nullable=True,
        doc="Error on J2000 Declination at discovery time [deg].",
    )

    offset = sa.Column(
        sa.Float, default=0.0, doc="Offset from nearest static object [arcsec]."
    )
    t0 = sa.Column(sa.Float, nullable=True, doc="Reference time.")
    redshift = sa.Column(sa.Float, nullable=True, doc="Redshift.")
    redshift_error = sa.Column(sa.Float, nullable=True, doc="Redshift error.")
    redshift_origin = sa.Column(sa.String, nullable=True, doc="Redshift source.")
    redshift_type = sa.Column(
        sa.Enum(
            "spectroscopic",
            "photometric",
            name="redshift_type",
            validate_strings=True,
        ),
        nullable=True,
        doc="Whether the redshift is spectroscopic or photometric.",
    )
    redshift_history = sa.Column(
        JSONB,
        nullable=True,
        doc="Record of who set which redshift values and when.",
    )
    host = relationship(
        "Galaxy",
        back_populates="objects",
        doc="The Galaxy associated with this source.",
        foreign_keys="Obj.host_id",
    )
    host_id = sa.Column(
        sa.ForeignKey("galaxys.id", ondelete="SET NULL"),
        nullable=True,
        doc="The ID of the Galaxy to which this Obj is associated.",
    )
    summary = sa.Column(sa.String, nullable=True, doc="Summary of the obj.")
    summary_history = sa.Column(
        JSONB,
        nullable=True,
        doc="Record of the summaries generated and written about this obj",
    )
    # Contains all external metadata, e.g. simbad, pan-starrs, tns, gaia
    altdata = sa.Column(
        JSONB,
        nullable=True,
        doc="Misc. alternative metadata stored in JSON format, e.g. "
        "`{'gaia': {'info': {'Teff': 5780}}}`",
    )

    dist_nearest_source = sa.Column(
        sa.Float, nullable=True, doc="Distance to the nearest Obj [arcsec]."
    )
    mag_nearest_source = sa.Column(
        sa.Float, nullable=True, doc="Magnitude of the nearest Obj [AB]."
    )
    e_mag_nearest_source = sa.Column(
        sa.Float, nullable=True, doc="Error on magnitude of the nearest Obj [mag]."
    )

    transient = sa.Column(
        sa.Boolean,
        default=False,
        doc="Boolean indicating whether the object is an astrophysical transient.",
    )
    varstar = sa.Column(
        sa.Boolean,
        default=False,
        doc="Boolean indicating whether the object is a variable star.",
    )
    is_roid = sa.Column(
        sa.Boolean,
        default=False,
        doc="Boolean indicating whether the object is a moving object.",
    )
    mpc_name = sa.Column(
        sa.String,
        doc="Minor planet center name.",
    )
    tns_name = sa.Column(
        sa.String,
        doc="Transient Name Server name.",
        index=True,
    )
    tns_info = sa.Column(
        JSONB,
        nullable=True,
        doc="TNS info in JSON format",
    )
    withhold_from_tns = sa.Column(
        sa.Boolean,
        nullable=False,
        server_default="false",
        default=False,
        doc=(
            "Keep this object off TNS. Automatic sharing skips it silently and "
            "a manual submission is refused, so an object held back stays held "
            "back until someone clears this deliberately."
        ),
    )
    # Setting and clearing are both recorded: the question after a report that
    # did not go out is who last touched the flag, either way.
    withhold_from_tns_set_by_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        doc="Who last set or cleared withhold_from_tns.",
    )
    withhold_from_tns_set_at = sa.Column(
        sa.DateTime,
        nullable=True,
        doc="When withhold_from_tns was last set or cleared, UTC.",
    )
    withhold_from_tns_set_by = relationship(
        "User",
        foreign_keys=[withhold_from_tns_set_by_id],
        doc="User who last set or cleared withhold_from_tns.",
    )
    score = sa.Column(sa.Float, nullable=True, doc="Machine learning score.")

    origin = sa.Column(sa.String, nullable=True, doc="Origin of the object.")
    alias = sa.Column(
        sa.ARRAY(sa.String), nullable=True, doc="Alternative names for this object."
    )

    healpix = sa.Column(healpix_alchemy.Point, index=True)

    internal_key = sa.Column(
        sa.String,
        nullable=False,
        default=lambda: str(uuid.uuid4()),
        doc="Internal key used for secure websocket messaging.",
    )

    comments = relationship(
        "Comment",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge, delete",
        passive_deletes=True,
        order_by="Comment.created_at",
        doc="Comments posted about the object.",
    )

    reminders = relationship(
        "Reminder",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge, delete",
        passive_deletes=True,
        order_by="Reminder.created_at",
        doc="Reminders about the object.",
    )

    comments_on_spectra = relationship(
        "CommentOnSpectrum",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge, delete",
        passive_deletes=True,
        order_by="CommentOnSpectrum.created_at",
        doc="Comments posted about spectra belonging to the object.",
    )

    reminders_on_spectra = relationship(
        "ReminderOnSpectrum",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge, delete",
        passive_deletes=True,
        order_by="ReminderOnSpectrum.created_at",
        doc="Reminders about spectra belonging to the object.",
    )

    annotations = relationship(
        "Annotation",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes=True,
        order_by="Annotation.created_at",
        doc="Auto-annotations posted about the object.",
    )

    annotations_on_spectra = relationship(
        "AnnotationOnSpectrum",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge, delete",
        passive_deletes=True,
        order_by="AnnotationOnSpectrum.created_at",
        doc="Auto-annotations posted about a spectrum belonging to the object.",
    )

    annotations_on_photometry = relationship(
        "AnnotationOnPhotometry",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge, delete",
        passive_deletes=True,
        order_by="AnnotationOnPhotometry.created_at",
        doc="Auto-annotations posted about photometry belonging to the object.",
    )

    classifications = relationship(
        "Classification",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge, delete-orphan, delete",
        passive_deletes=True,
        order_by="Classification.created_at",
        doc="Classifications of the object.",
    )

    photometry = relationship(
        "Photometry",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge, delete",
        single_parent=True,
        passive_deletes=True,
        order_by="Photometry.mjd",
        doc="Photometry of the object.",
    )

    photstats = relationship(
        "PhotStat",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge, delete",
        single_parent=True,
        passive_deletes=True,
        doc="Photometry statistics associated with the object.",
    )

    photometric_series = relationship(
        "PhotometricSeries",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge, delete",
        single_parent=True,
        passive_deletes=True,
        order_by="PhotometricSeries.mjd_first",
        doc="Photometric series associated with the object.",
    )

    spectra = relationship(
        "Spectrum",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge, delete",
        single_parent=True,
        passive_deletes=True,
        order_by="Spectrum.observed_at",
        doc="Spectra of the object.",
    )
    thumbnails = relationship(
        "Thumbnail",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes=True,
        doc="Thumbnails of the object.",
    )

    followup_requests = relationship(
        "FollowupRequest",
        back_populates="obj",
        cascade="delete",
        passive_deletes=True,
        doc="Robotic follow-up requests of the object.",
    )
    assignments = relationship(
        "ClassicalAssignment",
        back_populates="obj",
        cascade="delete",
        passive_deletes=True,
        doc="Assignments of the object to classical observing runs.",
    )

    obj_notifications = relationship(
        "SourceNotification",
        back_populates="source",
        cascade="delete",
        passive_deletes=True,
        doc="Notifications regarding the object sent out by users",
    )

    obj_analyses = relationship(
        "ObjAnalysis",
        back_populates="obj",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes=True,
        doc="Analyses assocated with this obj.",
    )

    gcn_events = relationship(
        "GcnEventObj",
        back_populates="obj",
        passive_deletes=True,
        doc="GCN events this Obj is associated with.",
    )

    sharing_service_submissions = relationship(
        "SharingServiceSubmission",
        back_populates="obj",
        passive_deletes=True,
        doc="Sharing submissions associated with this obj.",
    )

    async def _look_up(self, attribute):
        """A URL property that queries an external service, read off the event loop."""
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(getattr, self, attribute), ON_DEMAND_LOOKUP_TIMEOUT
            )
        except TimeoutError:
            log(f"{attribute} lookup for {self.id} timed out")
            return None

    async def add_linked_thumbnails(self, thumbnails, session, ps1_url=None):
        """Determine the URLs of the SDSS, Legacy Survey DR10, and
        thumbnails of the object,
        insert them into the Thumbnails table, and link them to the object.

        `panstarrs_url` does a slow, blocking HTTP request; it is resolved off
        the event loop here. Callers that already resolved it (with no DB txn
        open) can pass `ps1_url` to avoid re-fetching."""
        # Archival cutouts of a moving object's position show the field it was
        # crossing, not the object; skipping also avoids the PS1 fetch per roid.
        if self.is_roid:
            return
        if "sdss" in thumbnails:
            session.add(
                Thumbnail(obj_id=self.id, public_url=self.sdss_url, type="sdss")
            )
        if "ls" in thumbnails:
            session.add(
                Thumbnail(
                    obj_id=self.id,
                    public_url=self.legacysurvey_dr10_url,
                    type="ls",
                )
            )
        await session.commit()

        async def ps1():
            if ps1_url is not None:
                return ps1_url
            return await asyncio.to_thread(lambda: self.panstarrs_url)

        on_demand = {
            "sm": "skymapper_url",
            "hst": "hst_url",
            "chandra": "chandra_url",
            "jwst": "jwst_url",
        }
        types = [t for t in ["ps1", *on_demand] if t in thumbnails]
        urls = await asyncio.gather(
            *(ps1() if t == "ps1" else self._look_up(on_demand[t]) for t in types)
        )
        # HST and Chandra are pointed (not all-sky); only add a thumbnail when
        # the position actually has coverage (url is not None).
        for t, url in zip(types, urls):
            if t == "ps1":
                # CDS colors can be muted enough to pass for grayscale.
                session.add(
                    Thumbnail(
                        obj_id=self.id, public_url=url, type=t, is_grayscale=False
                    )
                )
            elif url is not None:
                session.add(Thumbnail(obj_id=self.id, public_url=url, type=t))
        await session.commit()

    def to_dict(self):
        # internal_key anonymizes objs in websocket refresh messages, so it must
        # never be exposed by default serialization (a client that can't see an obj
        # could otherwise map those broadcasts to it). Handlers whose responses the
        # frontend's ws-invalidation keys on re-add it explicitly.
        d = super().to_dict()
        d.pop("internal_key", None)
        return d

    # Survey cutouts share a common ~60 arcsec field of view so the object sits
    # at the same scale across SDSS/LS/PS1 thumbnails.
    @property
    def sdss_url(self):
        """Construct URL for public Sloan Digital Sky Survey (SDSS) cutout, using DR18."""
        # 0.3 arcsec/pixel * 200 pixels = 60 arcsec FOV.
        return (
            f"https://skyserver.sdss.org/dr18/SkyServerWS/ImgCutout/getjpeg"
            "?TaskName=SkyServer.Chart.List"
            f"&ra={self.ra}&dec={self.dec}&scale=0.3&width=200&height=200"
            f"&opt=G&query=&Grid=on"
        )

    @property
    def legacysurvey_dr10_url(self):
        """Construct URL for public Legacy Survey DR10 cutout."""
        # 0.3 arcsec/pixel * 200 pixels = 60 arcsec FOV.
        return (
            f"https://www.legacysurvey.org/viewer/jpeg-cutout?ra={self.ra}"
            f"&dec={self.dec}&size=200&layer=ls-dr10&pixscale=0.3&bands=griz"
        )

    @property
    def panstarrs_url(self):
        """URL of a public PanSTARRS-1 (PS1) color cutout.

        CDS serves the image from the position alone. When it does not answer or
        has no image there, the STScI cutout page is searched for a link to one.

        Test environments can set `app.ps1_cutout_url` to an empty string,
        which skips the external HTTP calls and falls straight back to the
        placeholder image.
        """
        cutout_url = "/static/images/currently_unavailable.png"
        ps1_cutout_base = cfg.get(
            "app.ps1_cutout_url", "http://ps1images.stsci.edu/cgi-bin/ps1cutouts"
        )
        if not ps1_cutout_base:
            return cutout_url
        if self.dec < -32:
            return "/static/images/outside_survey.png"
        # 0.25 arcsec/pixel * 240 pixels = 60 arcsec FOV.
        cds_url = (
            "https://alasky.cds.unistra.fr/hips-image-services/hips2fits"
            "?hips=CDS%2FP%2FPanSTARRS%2FDR1%2Fcolor-z-zg-g"
            f"&ra={self.ra}&dec={self.dec}&fov={60 / 3600:.6f}"
            "&width=240&height=240&projection=TAN&format=jpg"
        )
        try:
            response = requests.get(cds_url, timeout=10)
            response.raise_for_status()
            image = Image.open(io.BytesIO(response.content)).convert("L")
            darkest, brightest = image.getextrema()
            if darkest != brightest:
                return cds_url
        except (requests.exceptions.RequestException, UnidentifiedImageError) as e:
            log(f"Error getting CDS PS1 thumbnail for {self.id}: {e}")

        ps_query_url = (
            f"{ps1_cutout_base}"
            f"?pos={self.ra}+{self.dec}&filter=color&filter=g"
            f"&filter=r&filter=i&filetypes=stack&size=240"
        )
        try:
            response = requests.get(ps_query_url, timeout=PS1_CUTOUT_TIMEOUT)
            response.raise_for_status()
            content = response.content.decode()
            no_stamps = re.search("No PS1 3PI images were found", content)
            if no_stamps:
                cutout_url = "/static/images/outside_survey.png"
            match = re.search('src="//ps1images.stsci.edu.*?"', content)
            if match:
                cutout_url = match.group().replace('src="', "https:").replace('"', "")
        except requests.exceptions.HTTPError as http_err:
            log(f"HTTPError getting thumbnail for {self.id}: {http_err}")
        except requests.exceptions.Timeout as timeout_err:
            log(f"Timeout in getting thumbnail for {self.id}: {timeout_err}")
        except requests.exceptions.ChunkedEncodingError as chunk_err:
            log(
                f"Chunked encoding error in getting thumbnail for {self.id}: {chunk_err}"
            )
        except requests.exceptions.RequestException as other_err:
            log(f"Unexpected error in getting thumbnail for {self.id}: {other_err}")
        except Exception as e:
            log(f"Unexpected error in getting thumbnail for {self.id}: {e}")
        return cutout_url

    @property
    def skymapper_url(self):
        """Construct URL for a public SkyMapper DR4 (southern sky) cutout.

        Like PanSTARRS, the SIAP service doesn't return an image directly: we
        query it for images covering the position and use the `get_image` cutout
        URL from the first match (already parameterized with pos/size).

        Test environments can set `app.skymapper_cutout_url` to an empty string
        to skip the external HTTP call and fall back to the placeholder image.
        """
        cutout_url = "/static/images/currently_unavailable.png"
        skymapper_base = cfg.get(
            "app.skymapper_cutout_url",
            "https://api.skymapper.nci.org.au/public/siap/dr4/query",
        )
        if not skymapper_base:
            return cutout_url
        # 0.0167 deg = 60 arcsec FOV, matching the SDSS/LS/PS1 cutouts.
        query_url = (
            f"{skymapper_base}"
            f"?POS={self.ra},{self.dec}&SIZE=0.0167&BAND=g,r,i"
            f"&FORMAT=image/png&INTERSECT=CENTER&RESPONSEFORMAT=CSV&VERB=3"
        )
        try:
            response = requests.get(query_url, timeout=SKYMAPPER_CUTOUT_TIMEOUT)
            response.raise_for_status()
            content = response.content.decode()
            # get_image URLs are quote-delimited in the CSV and contain commas
            # (pos/size), so match to the closing quote; pin format=png.
            match = re.search(
                r"https://api\.skymapper\.nci\.org\.au/public/siap/dr4/"
                r"get_image\?[^\"]*format=png[^\"]*",
                content,
            )
            if match:
                cutout_url = match.group()
            else:
                cutout_url = "/static/images/outside_survey.png"
        except requests.exceptions.HTTPError as http_err:
            log(f"HTTPError getting thumbnail for {self.id}: {http_err}")
        except requests.exceptions.Timeout as timeout_err:
            log(f"Timeout in getting thumbnail for {self.id}: {timeout_err}")
        except requests.exceptions.RequestException as other_err:
            log(f"Unexpected error in getting thumbnail for {self.id}: {other_err}")
        except Exception as e:
            log(f"Unexpected error in getting thumbnail for {self.id}: {e}")
        return cutout_url

    @property
    def hst_url(self):
        """URL for a public Hubble (HST) cutout via the Hubble Legacy Archive,
        or None if the position has no HST coverage. HST is pointed rather than
        all-sky, so most sources have no cutout."""
        instrument_names = {
            "WFPC2/WFC",
            "PC/WFC",
            "ACS/WFC",
            "ACS/HRC",
            "ACS/SBC",
            "WFC3/UVIS",
            "WFC3/IR",
            "STIS/CCD",
        }
        coord = ap_coord.SkyCoord(self.ra, self.dec, unit="deg")
        try:
            table = Observations.query_criteria(
                coordinates=coord, radius=1 * u.arcsec, obs_collection="HST"
            )
        except Exception as e:
            log(f"Error querying HST coverage for {self.id}: {e}")
            return None
        if table is None or len(table) == 0:
            return None
        obstable = table[
            [inst in instrument_names for inst in table["instrument_name"]]
        ]
        if len(obstable) == 0:
            return None
        for obsid in set(obstable["obs_id"]):
            hst_url = (
                f"https://hla.stsci.edu/cgi-bin/fitscut.cgi"
                f"?red={obsid}&RA={self.ra}&DEC={self.dec}&size=256"
                f"&format=jpg&config=ops&asinh=1&autoscale=90"
            )
            try:
                response = requests.get(hst_url, timeout=SKYMAPPER_CUTOUT_TIMEOUT)
                if response.status_code == 200:
                    return hst_url
            except Exception:
                continue
        return None

    @property
    def chandra_url(self):
        """URL for a public Chandra cutout via the Chandra footprint service, or
        None if the position has no Chandra coverage."""
        query_url = (
            f"https://cxcfps.cfa.harvard.edu/cgi-bin/cda/footprint/get_vo_table.pl?"
            f"pos={self.ra},{self.dec}&size=0.1&inst=ACIS-I,ACIS-S&grating=NONE"
        )
        try:
            response = requests.get(query_url, timeout=SKYMAPPER_CUTOUT_TIMEOUT)
            response.raise_for_status()
            votable = votable_parse(io.BytesIO(response.text.encode()))
            obsdata = votable.get_first_table().to_table()
            if len(obsdata) == 0:
                return None
            table = table_unique(obsdata, keys="ObsId")
            uri = table["preview_uri"][0].replace("redirect", "link")
            response = requests.get(uri, timeout=SKYMAPPER_CUTOUT_TIMEOUT)
            match = re.search(
                'href="https://cdaftp.cfa.harvard.edu.*?"',
                response.content.decode(),
            )
            if match:
                return match.group().replace('href="', "").replace('"', "")
            return None
        except Exception as e:
            log(f"Error getting Chandra thumbnail for {self.id}: {e}")
            return None

    @property
    def jwst_url(self):
        """URL for a public JWST image preview via MAST, or None if the position
        has no JWST coverage. Like HST, JWST is pointed rather than all-sky; the
        preview is the observation mosaic rather than a tight cutout."""
        coord = ap_coord.SkyCoord(self.ra, self.dec, unit="deg")
        try:
            table = Observations.query_criteria(
                coordinates=coord,
                radius=5 * u.arcsec,
                obs_collection="JWST",
                dataproduct_type="image",
            )
        except Exception as e:
            log(f"Error querying JWST coverage for {self.id}: {e}")
            return None
        if table is None or len(table) == 0 or "jpegURL" not in table.colnames:
            return None
        for uri in table["jpegURL"]:
            uri = str(uri)
            if uri and uri not in ("", "--"):
                return f"https://mast.stsci.edu/api/v0.1/Download/file?uri={uri}"
        return None

    @property
    def target(self):
        """Representation of the RA and Dec of this Obj as an
        astroplan.FixedTarget."""
        coord = ap_coord.SkyCoord(self.ra, self.dec, unit="deg")
        return astroplan.FixedTarget(name=self.id, coord=coord)

    @property
    def gal_lat_deg(self):
        """Get the galactic latitute of this object"""
        if self.ra is None or self.dec is None:
            return None
        coord = ap_coord.SkyCoord(self.ra, self.dec, unit="deg")
        return coord.galactic.b.deg

    @property
    def gal_lon_deg(self):
        """Get the galactic longitude of this object"""
        if self.ra is None or self.dec is None:
            return None
        coord = ap_coord.SkyCoord(self.ra, self.dec, unit="deg")
        return coord.galactic.l.deg

    @property
    def luminosity_distance(self):
        """
        The luminosity distance in Mpc, using either DM or distance data
        in the altdata fields or using the cosmology/redshift. Specifically
        the user can add `dm` (mag), `parallax` (arcsec), `dist_kpc`,
        `dist_Mpc`, `dist_pc` or `dist_cm` to `altdata` and
        those will be picked up (in that order) as the distance
        rather than the redshift.

        Return None if the redshift puts the source not within the Hubble flow
        """

        # there may be a non-redshift based measurement of distance
        # for nearby sources
        if isinstance(self.altdata, dict):
            if self.altdata.get("dm") is not None:
                # see eq (24) of https://ned.ipac.caltech.edu/level5/Hogg/Hogg7.html
                return (
                    (10 ** (float(self.altdata.get("dm")) / 5.0)) * 1e-5 * u.Mpc
                ).value
            if self.altdata.get("parallax") is not None:
                if float(self.altdata.get("parallax")) > 0:
                    # assume parallax in arcsec
                    return (1e-6 * u.Mpc / float(self.altdata.get("parallax"))).value

            if self.altdata.get("dist_kpc") is not None:
                return (float(self.altdata.get("dist_kpc")) * 1e-3 * u.Mpc).value
            if self.altdata.get("dist_Mpc") is not None:
                return (float(self.altdata.get("dist_Mpc")) * u.Mpc).value
            if self.altdata.get("dist_pc") is not None:
                return (float(self.altdata.get("dist_pc")) * 1e-6 * u.Mpc).value
            if self.altdata.get("dist_cm") is not None:
                return (float(self.altdata.get("dist_cm")) * u.Mpc / 3.085e18).value

        if self.redshift:
            if self.redshift * 2.99e5 * u.km / u.s < 350 * u.km / u.s:
                # stubbornly refuse to give a distance if the source
                # is not in the Hubble flow
                # cf. https://www.aanda.org/articles/aa/full/2003/05/aa3077/aa3077.html
                # within ~5 Mpc (cz ~ 350 km/s) a given galaxy velocity
                # can be between between ~0-500 km/s
                return None
            return (cosmo.luminosity_distance(self.redshift)).to(u.Mpc).value
        return None

    @property
    def dm(self):
        """Distance modulus to the object"""
        dl = self.luminosity_distance
        if dl:
            return 5.0 * np.log10((dl * u.Mpc) / (10 * u.pc)).value
        return None

    @property
    def angular_diameter_distance(self):
        dl = self.luminosity_distance
        if dl:
            if self.redshift and self.redshift * 2.99e5 * u.km / u.s > 350 * u.km / u.s:
                # see eq (20) of https://ned.ipac.caltech.edu/level5/Hogg/Hogg7.html
                return dl / (1 + self.redshift) ** 2
            return dl
        return None

    @property
    def host_offset(self):
        host = self.host
        if host:
            obj_coord = ap_coord.SkyCoord(self.ra, self.dec, unit="deg")
            host_coord = ap_coord.SkyCoord(host.ra, host.dec, unit="deg")
            sep = obj_coord.separation(host_coord)

            return sep
        return None

    @property
    def host_distance(self):
        host = self.host
        if host:
            if host.redshift is not None:
                host_distance = cosmo.angular_diameter_distance(host.redshift).to(u.Mpc)
            elif host.distmpc is not None:
                host_distance = host.distmpc * u.Mpc
            else:
                return None

            if self.redshift:
                obj_coord = ap_coord.SkyCoord(
                    self.ra * u.deg,
                    self.dec * u.deg,
                    distance=cosmo.angular_diameter_distance(self.redshift).to(u.Mpc),
                )
            else:
                obj_coord = ap_coord.SkyCoord(
                    self.ra * u.deg, self.dec * u.deg, distance=host_distance
                )
            host_coord = ap_coord.SkyCoord(
                host.ra * u.deg, host.dec * u.deg, distance=host_distance
            )
            sep = obj_coord.separation_3d(host_coord)
            return sep
        return None

    def airmass(self, telescope, time, below_horizon=np.inf):
        """Return the airmass of the object at a given time. Uses the Pickering
        (2002) interpolation of the Rayleigh (molecular atmosphere) airmass.

        The Pickering interpolation tends toward 38.7494 as the altitude
        approaches zero.

        Parameters
        ----------
        telescope : `skyportal.models.Telescope`
            The telescope to use for the airmass calculation
        time : `astropy.time.Time` or list of astropy.time.Time`
            The time or times at which to calculate the airmass
        below_horizon : scalar, Numeric
            Airmass value to assign when an object is below the horizon.
            An object is "below the horizon" when its altitude is less than
            zero degrees.

        Returns
        -------
        airmass : ndarray
           The airmass of the Obj at the requested times
        """

        output_shape = time.shape
        time = np.atleast_1d(time)
        altitude = self.altitude(telescope, time).to("degree").value
        above = altitude > 0

        # use Pickering (2002) interpolation to calculate the airmass
        # The Pickering interpolation tends toward 38.7494 as the altitude
        # approaches zero.
        sinarg = np.zeros_like(altitude)
        airmass = np.ones_like(altitude) * np.inf
        sinarg[above] = altitude[above] + 244 / (165 + 47 * altitude[above] ** 1.1)
        airmass[above] = 1.0 / np.sin(np.deg2rad(sinarg[above]))

        # set objects below the horizon to an airmass of infinity
        airmass[~above] = below_horizon
        airmass = airmass.reshape(output_shape)

        return airmass

    def altitude(self, telescope, time):
        """Return the altitude of the object at a given time.

        Parameters
        ----------
        telescope : `skyportal.models.Telescope`
            The telescope to use for the altitude calculation

        time : `astropy.time.Time`
            The time or times at which to calculate the altitude

        Returns
        -------
        alt : `astropy.coordinates.AltAz`
           The altitude of the Obj at the requested times
        """

        return telescope.observer.altaz(time, self.target).alt

    @property
    def ebv(self):
        """E(B-V) extinction for the object"""

        coord = ap_coord.SkyCoord(self.ra, self.dec, unit="deg")
        try:
            return float(dustmaps.sfd.SFDQuery()(coord))
        except Exception:
            return None


sa.Index("ix_objs_host_id", Obj.host_id, postgresql_where=Obj.host_id.isnot(None))

Obj.candidates = relationship(
    Candidate,
    back_populates="obj",
    cascade="delete",
    passive_deletes=True,
    doc="Instances in which this Obj passed a group's filter.",
)

# See source.py for Obj.sources relationship
# It had to be defined there to prevent a circular import.


@event.listens_for(Obj, "before_delete")
def delete_obj_thumbnails_from_disk(mapper, connection, target):
    file_uris = connection.execute(
        sa.select(Thumbnail.file_uri).where(Thumbnail.obj_id == target.id)
    ).scalars()
    for file_uri in file_uris:
        if file_uri is not None:
            try:
                os.remove(file_uri)
            except (FileNotFoundError, OSError) as e:
                log(f"Error deleting thumbnail file {file_uri}: {e}")
