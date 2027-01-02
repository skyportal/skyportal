__all__ = [
    "AnalysisService",
    "ObjAnalysis",
    "GcnEventAnalysis",
    "DefaultAnalysis",
]

import base64
import io
import json
import os
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import joblib
import numpy as np
import sqlalchemy as sa
from sqlalchemy import cast, event, func, inspect, or_
from sqlalchemy.dialects import postgresql as psql
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.declarative import declared_attr
from sqlalchemy.orm import relationship
from sqlalchemy_utils import EmailType, URLType
from sqlalchemy_utils.types import JSONType
from sqlalchemy_utils.types.encrypted.encrypted_type import (
    AesEngine,
    StringEncryptedType,
)

from baselayer.app.env import load_env
from baselayer.app.models import (
    AccessibleIfRelatedRowsAreAccessible,
    AccessibleIfUserMatches,
    Base,
)
from baselayer.log import make_log
from skyportal.models import DBSession

from ..enum_types import (
    ANALYSIS_TYPES,
    AUTHENTICATION_TYPES,
    allowed_analysis_input_types,
    allowed_analysis_types,
    allowed_external_authentication_types,
)
from ..utils.naive_datetime import utcnow_naive
from .classification import Classification
from .group import Group, accessible_by_groups_members
from .source import Source
from .spectrum import Spectrum
from .webhook import WebhookMixin

_, cfg = load_env()

log = make_log("models/analysis")

RE_SLASHES = re.compile(r"^[\w_\-\+\/\\]*$")
RE_NO_SLASHES = re.compile(r"^[\w_\-\+]*$")
MAX_FILEPATH_LENGTH = 255


class AnalysisService(Base):
    __tablename__ = "analysis_services"

    read = create = update = delete = accessible_by_groups_members

    name = sa.Column(
        sa.String,
        unique=True,
        index=True,
        nullable=False,
        doc="Unique name/identifier of the analysis service.",
    )

    display_name = sa.Column(
        sa.String, nullable=False, doc="Display name of the analysis service."
    )

    description = sa.Column(
        sa.String,
        nullable=True,
        doc=(
            "Long-form description of what the analysis service does,"
            " what it returns, and what it requires. Could include"
            " links to documentation and code here."
        ),
    )

    version = sa.Column(
        sa.String,
        nullable=True,
        doc="Semantic version (or githash) of the analysis service.",
    )

    contact_name = sa.Column(
        sa.String,
        nullable=True,
        doc=(
            "Name of person responsible for the service (ie. the maintainer). "
            " This person does not need to be part of this SkyPortal instance."
        ),
    )

    contact_email = sa.Column(
        EmailType(),
        nullable=True,
        doc="Email address of the person responsible for the service.",
    )

    url = sa.Column(
        URLType,
        nullable=False,
        doc=(
            "URL to running service accessible to this SkyPortal instance. "
            " For example, http://localhost:5000/analysis/<service_name>."
        ),
    )

    optional_analysis_parameters = sa.Column(
        JSONType,
        nullable=True,
        default=dict,
        doc=(
            "Optional parameters to be passed to the analysis service, along with "
            "possible values to be shown in the UI. "
        ),
    )

    authentication_type = sa.Column(
        allowed_external_authentication_types,
        nullable=False,
        doc=(
            f"""Service authentiction method. One of: {", ".join(f"'{t}'" for t in AUTHENTICATION_TYPES)}."""
            " See https://docs.python-requests.org/en/master/user/authentication/"
        ),
    )

    _authinfo = sa.Column(
        StringEncryptedType(JSONType, cfg["app.secret_key"], AesEngine, "pkcs5"),
        nullable=True,
        doc=("Contains authentication credentials for the service."),
    )

    enabled = sa.Column(sa.Boolean, nullable=False, default=True)

    analysis_type = sa.Column(
        allowed_analysis_types,
        nullable=False,
        doc=f"""Type of analysis. One of: {", ".join(f"'{t}'" for t in ANALYSIS_TYPES)}""",
    )

    input_data_types = sa.Column(
        ARRAY(allowed_analysis_input_types),
        default=[],
        doc=(
            "List of allowed_analysis_input_types required by the service."
            " This data will be assembled and sent over to the analysis service."
        ),
    )

    groups = relationship(
        "Group",
        secondary="group_analysisservices",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes=True,
        doc="Groups that can access to this analysis service.",
    )

    timeout = sa.Column(
        sa.Float,
        default=3600.0,
        doc="Max time in seconds to wait for the analysis service to complete.",
    )

    upload_only = sa.Column(
        sa.Boolean,
        default=False,
        doc=(
            "If true, the analysis service is an upload type, where the user is responsible"
            " for providing the input data to the service. If false, the service is "
            " called using the data provided in input_data_types"
        ),
    )

    display_on_resource_dropdown = sa.Column(
        sa.Boolean,
        default=True,
        doc=(
            "If true, this analysis service will be displayed as a possible option"
            " for an end-user to run on a resource page (e.g. a source)."
            " If false, then the analysis will still be available programmatically,"
            " but will not be displayed as an option to end-users. Default: True."
        ),
    )

    is_summary = sa.Column(
        sa.Boolean,
        default=False,
        doc=(
            "If true, the results of an analysis using this service will be saved"
            " as a summary on the resource page (e.g. a source)."
            " This is useful for AI generated summaries of a source that should be displayed"
            " differently than the full results of an analysis. Default: False."
        ),
    )

    obj_analyses = relationship(
        "ObjAnalysis",
        back_populates="analysis_service",
        cascade="save-update, merge, refresh-expire, expunge, delete-orphan, delete",
        passive_deletes=True,
        doc="Instances of analysis applied to specific objects",
    )

    gcnevent_analyses = relationship(
        "GcnEventAnalysis",
        back_populates="analysis_service",
        cascade="save-update, merge, refresh-expire, expunge, delete-orphan, delete",
        passive_deletes=True,
        doc="Instances of analysis applied to specific GCN events",
    )

    @property
    def authinfo(self):
        if self._authinfo is None:
            return {}
        else:
            return json.loads(self._authinfo)

    @authinfo.setter
    def authinfo(self, value):
        self._authinfo = value

    # add the relationship to the DefaultAnalysis table
    default_analyses = relationship(
        "DefaultAnalysis",
        back_populates="analysis_service",
        cascade="save-update, merge, refresh-expire, expunge, delete-orphan, delete",
        passive_deletes=True,
        doc="Instances of analysis applied to specific objects",
    )


class DictNumpyEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        return json.JSONEncoder.default(self, obj)


class AnalysisMixin:
    def calc_hash(self):
        self.hash = joblib.hash(self.filename)

    @property
    def has_plot_data(self):
        return self.data.get("plots", None) is not None

    @property
    def number_of_analysis_plots(self):
        if not self.has_plot_data:
            return 0
        else:
            return len(self.data.get("plots", []))

    @property
    def has_results_data(self):
        return self.data.get("results", None) is not None

    def serialize_results_data(self):
        """
        return the results data as a dictonary, even if it
        contains some numpy arrays
        """
        if not self.has_results_data:
            return {}
        results = self.data.get("results", {"format": "json", "data": {}})
        if not isinstance(results, dict):
            return {}

        if results.get("format", None) == "json":
            data = results.get("data", {})
            # Some services (e.g. Fiesta) post the JSON results as a base64- or
            # JSON-encoded string even under the "json" format; decode so callers
            # get a dict instead of a character-indexed string. Leave the value
            # untouched if it isn't an encoded object.
            if isinstance(data, str):
                try:
                    data = json.loads(base64.b64decode(data, validate=True))
                except Exception:
                    try:
                        data = json.loads(data)
                    except Exception:
                        pass
            return data
        elif results.get("format", None) == "joblib":
            try:
                buf = io.BytesIO()
                buf.write(base64.b64decode(results.get("data", None)))
                buf.seek(0)
                data = joblib.load(buf)
                jsons = json.dumps(data, cls=DictNumpyEncoder)
            except Exception as e:
                log(f"Error serializing results data: {e}")
                jsons = "{}"
            return json.loads(jsons)
        else:
            return {}

    def get_analysis_plot(self, plot_number=0):
        if not self.has_plot_data:
            return None

        if plot_number < 0 or plot_number >= self.number_of_analysis_plots:
            return None

        plot = self.data.get("plots")[plot_number]
        try:
            format = plot["format"]
        except Exception as e:
            format = "png"
            log(f"Warning: missing format in plot, assuming png {e}")

        buf = io.BytesIO()
        buf.write(base64.b64decode(plot["data"]))
        buf.seek(0)

        return {"plot_data": buf, "plot_type": format}

    def load_data(self):
        """
        Load the associated analysis data from disk.
        """
        if self._full_name and os.path.exists(self._full_name):
            self._data = joblib.load(self._full_name)
        else:
            self._data = {}

    def save_data(self):
        """
        Save the associated analysis data to disk.
        """

        # there's a default value but it is best to provide a full path in the config
        root_folder = cfg.get("analysis_services.analysis_folder", "analysis_data")

        # the filename can have alphanumeric, underscores, + or -
        self.check_path_string(self._unique_id)

        # make sure to replace windows style slashes
        subfolder = self._unique_id.replace("\\", "/")

        filename = f"analysis_{self.id}.joblib"

        path = os.path.join(root_folder, subfolder)
        if not os.path.exists(path):
            os.makedirs(path)

        full_name = os.path.join(path, filename)

        if len(full_name) > MAX_FILEPATH_LENGTH:
            raise ValueError(
                f"Full path to file {full_name} is longer than {MAX_FILEPATH_LENGTH} characters."
            )

        joblib.dump(self._data, full_name, compress=3)
        self.filename = full_name

        # persist the filename
        self._full_name = full_name
        self.calc_hash()

    def delete_data(self):
        """
        Delete the associated data from disk
        """
        if self._full_name:
            if os.path.exists(self._full_name):
                os.remove(self._full_name)
            parent_dir = Path(self._full_name).parent
            try:
                if parent_dir.is_dir():
                    parent_dir.rmdir()
            except OSError:
                pass

        # reset the filename
        self._full_name = None

    @staticmethod
    def check_path_string(string, allow_slashes=False):
        if allow_slashes:
            reg = RE_SLASHES
        else:
            reg = RE_NO_SLASHES

        if string is None:
            raise ValueError("String cannot be None.")
        if not reg.match(string):
            raise ValueError(f'Illegal characters in string "{string}".')

    @property
    def data(self):
        """Lazy load the data dictionary"""
        if not hasattr(self, "_data") or self._data is None:
            self.load_data()
        return self._data

    _unique_id = sa.Column(
        sa.String,
        nullable=False,
        unique=True,
        default=lambda: str(uuid.uuid4()),
        doc="Unique identifier for this analysis result.",
    )

    hash = sa.Column(
        sa.String,
        nullable=True,
        unique=False,
        doc="MD5sum hash of the data to be saved to file. Helps identify duplicate results.",
    )

    _full_name = sa.Column(
        sa.String,
        nullable=True,
        doc="full name of the file path where the data is saved.",
    )

    show_parameters = sa.Column(
        sa.Boolean,
        default=False,
        nullable=False,
        doc="Whether to render the parameters of this analysis",
    )

    show_plots = sa.Column(
        sa.Boolean,
        default=False,
        nullable=False,
        doc="Whether to render the plots of this analysis",
    )

    show_corner = sa.Column(
        sa.Boolean,
        default=False,
        nullable=False,
        doc="Whether to render the corner plots of this analysis",
    )

    analysis_parameters = sa.Column(
        JSONType,
        nullable=True,
        doc=("Optional parameters that are passed to the analysis service"),
    )

    input_filters = sa.Column(
        JSONType,
        nullable=True,
        doc=(
            "Optional filters that are applied to the input data that is passed to the analysis service"
        ),
    )

    @classmethod
    def backref_name(cls):
        if cls.__name__ == "ObjAnalysis":
            return "obj_analyses"
        if cls.__name__ == "GcnEventAnalysis":
            return "gcnevent_analyses"

    @declared_attr
    def author_id(cls):
        return sa.Column(
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
            doc="ID of the Annotation author's User instance.",
        )

    @declared_attr
    def author(cls):
        return relationship(
            "User",
            doc="Annotation's author.",
        )

    @declared_attr
    def analysis_service_id(cls):
        return sa.Column(
            sa.ForeignKey("analysis_services.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
            doc="ID of the associated analysis service.",
        )

    @declared_attr
    def analysis_service(cls):
        return relationship(
            "AnalysisService",
            back_populates=cls.backref_name(),
            doc="Analysis Service associated with this analysis.",
        )

    @declared_attr
    def groups(cls):
        return relationship(
            "Group",
            secondary="group_" + cls.backref_name(),
            cascade="save-update, merge, refresh-expire, expunge",
            passive_deletes=True,
            doc="Groups that can see the analysis.",
        )


class ObjAnalysis(Base, AnalysisMixin, WebhookMixin):
    """Analysis on an Obj with a set of results as JSON"""

    __tablename__ = "obj_analyses"

    create = AccessibleIfRelatedRowsAreAccessible(obj="read")
    read = accessible_by_groups_members & AccessibleIfRelatedRowsAreAccessible(
        obj="read"
    )
    update = delete = AccessibleIfUserMatches("author")

    @declared_attr
    def obj_id(cls):
        return sa.Column(
            sa.ForeignKey("objs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
            doc="ID of the ObjAnalysis's Obj.",
        )

    @declared_attr
    def obj(cls):
        return relationship(
            "Obj",
            back_populates=cls.backref_name(),
            doc="The ObjAnalysis's Obj.",
        )

    def to_dict(self):
        d = super().to_dict()
        d.pop("token", None)
        return d


class GcnEventAnalysis(Base, AnalysisMixin, WebhookMixin):
    """Analysis on a GcnEvent with a set of results as JSON"""

    __tablename__ = "gcnevent_analyses"

    create = AccessibleIfRelatedRowsAreAccessible(gcnevent="read")
    read = accessible_by_groups_members & AccessibleIfRelatedRowsAreAccessible(
        gcnevent="read"
    )
    update = delete = AccessibleIfUserMatches("author")

    @declared_attr
    def dateobs(cls):
        return sa.Column(
            sa.ForeignKey("gcnevents.dateobs", ondelete="CASCADE"),
            nullable=False,
            index=True,
            doc="UTC event timestamp of the GcnEventAnalysis's GcnEvent.",
        )

    @declared_attr
    def gcnevent(cls):
        return relationship(
            "GcnEvent",
            back_populates=cls.backref_name(),
            doc="The GcnEventAnalysis's GcnEvent.",
        )

    def to_dict(self):
        d = super().to_dict()
        d.pop("token", None)
        return d


class DefaultAnalysis(Base):
    # this is a table that stores a default analysis for a given analysis service
    # this default analysis will be triggered based on a set of criteria
    # the criteria will be defined here as well, in a JSONB column called source_filter

    __tablename__ = "default_analyses"

    create = read = update = delete = accessible_by_groups_members

    analysis_service_id = sa.Column(
        sa.ForeignKey("analysis_services.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="ID of the associated analysis service.",
    )

    analysis_service = relationship(
        "AnalysisService",
        back_populates="default_analyses",
        doc="Analysis Service associated with this analysis.",
    )

    show_parameters = sa.Column(
        sa.Boolean,
        default=False,
        nullable=False,
        doc="Whether to render the parameters of this analysis",
    )

    show_plots = sa.Column(
        sa.Boolean,
        default=False,
        nullable=False,
        doc="Whether to render the plots of this analysis",
    )

    show_corner = sa.Column(
        sa.Boolean,
        default=False,
        nullable=False,
        doc="Whether to render the corner plots of this analysis",
    )

    default_analysis_parameters = sa.Column(
        JSONType,
        nullable=True,
        doc=("Optional parameters that are passed to the analysis service"),
    )

    analysis_resource_type = sa.Column(
        sa.String,
        nullable=False,
        server_default="obj",
        default="obj",
        doc="Resource this default triggers on: 'obj' (classifications) or "
        "'gcn_event' (incoming GCN triggers).",
    )

    source_filter = sa.Column(
        psql.JSONB,
        nullable=False,
        doc="""
            JSONB column that defines the criteria for which this default analysis will be triggered.
            For 'obj': {"classifications": [{"name": "Kilonova", "probability": 0.9}]}.
            For 'gcn_event': {"gcn_tags": ["GRB"], "notice_types": [...]} (either, matched as OR).
        """,
    )

    stats = sa.Column(
        psql.JSONB,
        nullable=False,
        default={},
        doc="JSONB column that stores the stats for this default analysis",
    )

    groups = relationship(
        "Group",
        secondary="group_default_analyses",
        cascade="save-update, merge, refresh-expire, expunge",
        passive_deletes=True,
        doc="Groups that can edit the default analysis, and see the analyses created by it.",
    )

    @declared_attr
    def author_id(cls):
        return sa.Column(
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
            doc="ID of the Annotation author's User instance.",
        )

    @declared_attr
    def author(cls):
        return relationship(
            "User",
            doc="Annotation's author.",
        )


@event.listens_for(ObjAnalysis, "after_delete")
def delete_analysis_data_from_disk(mapper, connection, target):
    log(f"Deleting analysis data for analysis id={target.id}")
    target.delete_data()


@event.listens_for(AnalysisService, "before_delete")
def delete_assoc_analysis_data_from_disk(mapper, connection, target):
    log(f"Deleting associated analysis data for analysis_service={target.id}")
    for analysis in target.obj_analyses:
        log(f" ... deleting analysis data for analysis id={analysis.id}")
        analysis.delete_data()


def _default_analysis_gated():
    """SQL clause: DefaultAnalysis opts into the detection gate.

    default_analysis_parameters is json in the database, but JSONType does not
    carry the comparator that indexes one, so the type is named here.
    """
    params = sa.type_coerce(DefaultAnalysis.default_analysis_parameters, psql.JSON)
    return or_(
        params["min_detections"].astext.isnot(None),
        params["require_redshift"].astext == "true",
    )


def _default_analysis_under_limit():
    """SQL clause: DefaultAnalysis under its daily cap, or last run before today (UTC)."""
    return or_(
        func.coalesce(DefaultAnalysis.stats["daily_count"].astext.cast(sa.Integer), 0)
        < func.coalesce(
            DefaultAnalysis.stats["daily_limit"].astext.cast(sa.Integer), 10
        ),
        DefaultAnalysis.stats["last_run"].astext.cast(sa.Date)
        < cast(utcnow_naive().date(), sa.Date),
    )


def _detection_since_analysis():
    from .photometry import (
        ALERT_STACK_ORIGIN,
        REDUCED_IMAGE_ORIGIN,
        STACKED_ORIGIN,
        Photometry,
    )

    return sa.exists().where(
        Photometry.obj_id == ObjAnalysis.obj_id,
        Photometry.created_at > ObjAnalysis.created_at,
        Photometry.snr > cfg["misc.photometry_detection_threshold_nsigma"],
        func.coalesce(Photometry.origin, "").not_in(
            [
                "fp",
                "forced phot",
                "forced photometry",
                "forcedphot",
                "alert_fp",
                REDUCED_IMAGE_ORIGIN,
                STACKED_ORIGIN,
                ALERT_STACK_ORIGIN,
            ]
        ),
    )


OUTAGE_MESSAGES = (
    "OSG batch submit failed",
    "Job credentials are not available",
)


def _default_analysis_rerun_blocked(analysis_service_id, obj_id, parameters=None):
    message = func.coalesce(ObjAnalysis.status_message, "")
    fit = {
        key: value
        for key, value in (parameters or {}).items()
        if not key.startswith("request_")
        and key
        not in (
            "min_detections",
            "min_detections_per_filter",
            "require_redshift",
            "singularity_image",
        )
    }
    same_fit = (
        sa.cast(ObjAnalysis.analysis_parameters, psql.JSONB).contains(fit)
        if fit
        else sa.true()
    )
    # Ignored after a day only, so an ongoing outage is not retried every sweep.
    counted = sa.and_(
        same_fit,
        or_(
            ObjAnalysis.status != "failure",
            ObjAnalysis.created_at > utcnow_naive() - timedelta(days=1),
            sa.and_(*(~message.ilike(f"%{text}%") for text in OUTAGE_MESSAGES)),
        ),
    )

    def attempt(column, n):
        return (
            sa.select(column)
            .where(
                ObjAnalysis.obj_id == obj_id,
                ObjAnalysis.analysis_service_id == analysis_service_id,
                counted,
            )
            .order_by(ObjAnalysis.created_at.desc())
            .offset(n)
            .limit(1)
            .scalar_subquery()
        )

    def finished(n):
        status = attempt(ObjAnalysis.status, n)
        return or_(
            status.is_not_distinct_from("failure"),
            status.is_not_distinct_from("completed"),
        )

    insufficient = message.ilike("%insufficient_data%")
    detection_since = _detection_since_analysis()
    return or_(
        sa.exists().where(
            ObjAnalysis.obj_id == obj_id,
            ObjAnalysis.analysis_service_id == analysis_service_id,
            counted,
            or_(
                ObjAnalysis.status.in_(["queued", "pending"]),
                sa.and_(
                    ObjAnalysis.status == "completed",
                    or_(~insufficient, ~detection_since),
                ),
                sa.and_(ObjAnalysis.status == "failure", ~detection_since),
            ),
        ),
        attempt(ObjAnalysis.status, 0).is_not_distinct_from("timed_out"),
        sa.and_(
            finished(0),
            finished(1),
            attempt(ObjAnalysis.status_message, 0).is_not_distinct_from(
                attempt(ObjAnalysis.status_message, 1)
            ),
        ),
    )


def _insufficient_photometry(session, default_analysis, obj_id):
    """True if this default analysis declares a detection threshold the object's
    light curve does not yet meet -- so we defer rather than submit a job we'd only
    withhold. Reads the precomputed PhotStat (SkyPortal's own detection threshold,
    forced photometry excluded); ``min_detections`` is the total (any filter) and
    the optional ``min_detections_per_filter`` dict adds per-band minima. A default
    analysis without ``min_detections`` is never gated."""
    from .phot_stat import PhotStat

    params = default_analysis.default_analysis_parameters or {}
    if params.get("min_detections") is None:
        return False
    min_det = int(params["min_detections"])
    per_filter_min = params.get("min_detections_per_filter") or {}

    stat = session.scalar(sa.select(PhotStat).where(PhotStat.obj_id == obj_id))
    total = int((stat.num_det_no_forced_phot_global if stat else 0) or 0)
    per_filter = (stat.num_det_per_filter if stat else {}) or {}

    short = []
    if total < min_det:
        short.append(f"{total} det < {min_det}")
    for filt, need in per_filter_min.items():
        if int(per_filter.get(filt, 0)) < int(need):
            short.append(f"{filt}={int(per_filter.get(filt, 0))} < {need}")
    if short:
        log(
            f"Default analysis {default_analysis.analysis_service.name}: deferring "
            f"{obj_id} ({'; '.join(short)}); awaiting more photometry"
        )
        return True
    return False


def _missing_redshift(session, default_analysis, obj_id):
    """True if this default analysis sets ``require_redshift`` and the object has
    no positive redshift yet."""
    from skyportal.models import Obj

    params = default_analysis.default_analysis_parameters or {}
    if not params.get("require_redshift"):
        return False
    redshift = session.scalar(sa.select(Obj.redshift).where(Obj.id == obj_id))
    return redshift is None or redshift <= 0


def _run_default_analysis(
    default_analysis_id, author_id, obj_id, trigger, spectrum_id=None
):
    """Bump the per-day counter and post one default analysis for ``obj_id``.

    ID-based and dispatched via ``run_async`` so it executes after the triggering
    transaction commits — otherwise a brand-new obj (save-to-group trigger) is not
    yet visible to this fresh session and post_analysis fails with "Obj not found".

    Skips submission when the default analysis declares a detection threshold the
    light curve does not yet meet (see _insufficient_photometry): the analysis_rerun
    service fires it once enough photometry lands, so no doomed job is submitted.
    """
    import time

    from skyportal.handlers.api.analysis import post_analysis
    from skyportal.models import Obj, User

    # Wait for the just-saved obj to be visible: a broker-ingested obj is new in
    # the still-uncommitted triggering transaction, so a fresh session can miss it.
    if spectrum_id is None:
        awaited = f"obj {obj_id}"
        probe_stmt = sa.select(Obj.id).where(Obj.id == obj_id)
    else:
        awaited = f"spectrum {spectrum_id}"
        probe_stmt = sa.select(Spectrum.id).where(Spectrum.id == spectrum_id)
    for _ in range(20):
        with DBSession() as probe:
            if probe.scalar(probe_stmt) is not None:
                break
        time.sleep(0.5)
    else:
        log(f"Default analysis {default_analysis_id}: {awaited} never became visible")
        return

    with DBSession() as db_session:
        try:
            author = db_session.scalar(sa.select(User).where(User.id == author_id))
            if author is None:
                return
            default_analysis = db_session.scalars(
                DefaultAnalysis.select(author, mode="update").where(
                    DefaultAnalysis.id == default_analysis_id
                )
            ).first()
            if default_analysis is None:
                return

            # Don't submit a job the service would only refuse.
            if _insufficient_photometry(
                db_session, default_analysis, obj_id
            ) or _missing_redshift(db_session, default_analysis, obj_id):
                return

            if spectrum_id is None:
                same_runs = db_session.scalars(
                    sa.select(ObjAnalysis).where(
                        ObjAnalysis.obj_id == obj_id,
                        ObjAnalysis.analysis_service_id
                        == default_analysis.analysis_service_id,
                        ObjAnalysis.author_id == author_id,
                        or_(
                            ObjAnalysis.status.in_(["queued", "pending"]),
                            sa.and_(
                                ObjAnalysis.status == "completed",
                                ~_detection_since_analysis(),
                            ),
                        ),
                    )
                ).all()
                for analysis in same_runs:
                    if (
                        analysis.analysis_parameters
                        != default_analysis.default_analysis_parameters
                    ):
                        continue
                    for group in default_analysis.groups:
                        if group not in analysis.groups:
                            analysis.groups.append(group)
                    db_session.commit()
                    log(
                        f"Default analysis {default_analysis.analysis_service.name}: "
                        f"shared analysis {analysis.id} on {obj_id} instead of running it again"
                    )
                    return

            now = utcnow_naive().strftime("%Y-%m-%dT%H:%M:%S.%f")
            stats = default_analysis.stats or {}
            if not {"daily_limit", "daily_count", "last_run"}.issubset(stats.keys()):
                stats = {"daily_limit": 10, "daily_count": 0, "last_run": now}
            if (
                datetime.strptime(stats["last_run"], "%Y-%m-%dT%H:%M:%S.%f").date()
                < utcnow_naive().date()
            ):
                stats = {
                    "daily_limit": stats["daily_limit"],
                    "daily_count": 0,
                    "last_run": now,
                }
            if stats["daily_count"] >= stats["daily_limit"]:
                log(
                    f"Default analysis {default_analysis.analysis_service.name}: "
                    f"daily limit of {stats['daily_limit']} reached, skipping {obj_id}"
                )
                return
            default_analysis.stats = {
                "daily_limit": stats["daily_limit"],
                "daily_count": stats["daily_count"] + 1,
                "last_run": now,
            }
            db_session.add(default_analysis)

            post_analysis(
                "obj",
                obj_id,
                current_user=author,
                author=author,
                groups=default_analysis.groups,
                analysis_service=default_analysis.analysis_service,
                analysis_parameters=default_analysis.default_analysis_parameters,
                show_parameters=default_analysis.show_parameters,
                show_plots=default_analysis.show_plots,
                show_corner=default_analysis.show_corner,
                trigger=trigger,
                session=db_session,
                input_filters=None
                if spectrum_id is None
                else {"spectra": {"ids": [spectrum_id]}},
            )
        except Exception as e:
            log(f"Error creating default analysis with id {default_analysis_id}: {e}")
            db_session.rollback()


@event.listens_for(Classification, "after_insert")
def create_default_analysis(mapper, connection, target):
    """Trigger default analyses whose source_filter matches a new classification
    (by name + probability), within the per-day limit and a shared group."""
    log(f"Checking for default analyses for classification {target.id}")

    @event.listens_for(inspect(target).session, "after_flush", once=True)
    def receive_after_flush(session, context):
        try:
            from skyportal.utils.asynchronous import run_async

            target_data = target.to_dict()
            stmt = sa.select(DefaultAnalysis).where(
                DefaultAnalysis.source_filter["classifications"].contains(
                    [{"name": target_data["classification"]}]
                ),
                _default_analysis_under_limit(),
                # only those associated with a group the classification is in
                DefaultAnalysis.groups.any(
                    Group.id.in_([g.id for g in target_data["groups"]])
                ),
            )
            for default_analysis in session.scalars(stmt).all():
                classification_filter = next(
                    (
                        c
                        for c in default_analysis.source_filter["classifications"]
                        if c["name"] == target_data["classification"]
                    ),
                    None,
                )
                if (
                    classification_filter is not None
                    and classification_filter["probability"]
                    <= target_data["probability"]
                ):
                    log(
                        f"Creating default analysis {default_analysis.analysis_service.name} "
                        f"for classification {target.id}"
                    )
                    run_async(
                        _run_default_analysis,
                        default_analysis.id,
                        default_analysis.author_id,
                        target.obj_id,
                        f"Default analysis {default_analysis.analysis_service.name} "
                        f"triggered by classification {target_data['classification']}",
                    )
        except Exception as e:
            log(f"Error creating default analyses on classification {target.id}: {e}")


def _run_default_gcnevent_analysis(default_analysis_id, author_id, dateobs, trigger):
    """Bump the per-day counter and post one default analysis for a GCN event.

    The gcn_event analog of _run_default_analysis, keyed by dateobs and dispatched
    via run_async so it runs after the ingesting transaction commits (the event is
    not visible to a fresh session until then).
    """
    import time

    from skyportal.handlers.api.analysis import post_analysis
    from skyportal.models import GcnEvent, User

    for _ in range(20):
        with DBSession() as probe:
            if (
                probe.scalar(
                    sa.select(GcnEvent.dateobs).where(GcnEvent.dateobs == dateobs)
                )
                is not None
            ):
                break
        time.sleep(0.5)
    else:
        log(
            f"Default analysis {default_analysis_id}: gcn_event {dateobs} never became visible"
        )
        return

    with DBSession() as db_session:
        try:
            author = db_session.scalar(sa.select(User).where(User.id == author_id))
            if author is None:
                return
            default_analysis = db_session.scalars(
                DefaultAnalysis.select(author, mode="update").where(
                    DefaultAnalysis.id == default_analysis_id
                )
            ).first()
            if default_analysis is None:
                return

            now = utcnow_naive().strftime("%Y-%m-%dT%H:%M:%S.%f")
            stats = default_analysis.stats or {}
            if not {"daily_limit", "daily_count", "last_run"}.issubset(stats.keys()):
                stats = {"daily_limit": 10, "daily_count": 0, "last_run": now}
            if (
                datetime.strptime(stats["last_run"], "%Y-%m-%dT%H:%M:%S.%f").date()
                < utcnow_naive().date()
            ):
                stats = {
                    "daily_limit": stats["daily_limit"],
                    "daily_count": 0,
                    "last_run": now,
                }
            if stats["daily_count"] >= stats["daily_limit"]:
                log(
                    f"Default analysis {default_analysis.analysis_service.name}: "
                    f"daily limit of {stats['daily_limit']} reached, skipping {dateobs}"
                )
                return
            default_analysis.stats = {
                "daily_limit": stats["daily_limit"],
                "daily_count": stats["daily_count"] + 1,
                "last_run": now,
            }
            db_session.add(default_analysis)

            post_analysis(
                "gcn_event",
                dateobs.isoformat(),
                current_user=author,
                author=author,
                groups=default_analysis.groups,
                analysis_service=default_analysis.analysis_service,
                analysis_parameters=default_analysis.default_analysis_parameters,
                show_parameters=default_analysis.show_parameters,
                show_plots=default_analysis.show_plots,
                show_corner=default_analysis.show_corner,
                trigger=trigger,
                session=db_session,
            )
        except Exception as e:
            log(
                f"Error creating default gcn_event analysis with id {default_analysis_id}: {e}"
            )
            db_session.rollback()


def create_default_gcnevent_analysis(mapper, connection, target):
    """Trigger gcn_event default analyses that match a newly-tagged GCN event.

    ``target`` is a GcnTag; registered on GcnTag.after_insert from gcn.py. Matches
    a default's source_filter gcn_tags/notice_types (either, OR) against the event,
    within the per-day limit, and dedups against a service already run for it.
    """

    @event.listens_for(inspect(target).session, "after_flush", once=True)
    def receive_after_flush(session, context):
        try:
            from skyportal.models import GcnNotice, GcnTag
            from skyportal.utils.asynchronous import run_async

            dateobs = target.dateobs
            event_tags = set(
                session.scalars(
                    sa.select(GcnTag.text).where(GcnTag.dateobs == dateobs)
                ).all()
            )
            event_tags.add(target.text)
            notice_types = set(
                session.scalars(
                    sa.select(GcnNotice.notice_type).where(GcnNotice.dateobs == dateobs)
                ).all()
            )

            stmt = sa.select(DefaultAnalysis).where(
                DefaultAnalysis.analysis_resource_type == "gcn_event",
                _default_analysis_under_limit(),
            )
            for default_analysis in session.scalars(stmt).all():
                filt = default_analysis.source_filter or {}
                wanted_tags = set(filt.get("gcn_tags") or [])
                wanted_notices = set(filt.get("notice_types") or [])
                # A filter with neither key matches nothing (avoid firing on every
                # event); otherwise any listed tag or notice type is enough.
                if not wanted_tags and not wanted_notices:
                    continue
                if not (wanted_tags & event_tags) and not (
                    wanted_notices & notice_types
                ):
                    continue

                existing = session.scalar(
                    sa.select(GcnEventAnalysis.id).where(
                        GcnEventAnalysis.dateobs == dateobs,
                        GcnEventAnalysis.analysis_service_id
                        == default_analysis.analysis_service_id,
                    )
                )
                if existing is not None:
                    continue

                log(
                    f"Creating default analysis {default_analysis.analysis_service.name} "
                    f"for gcn_event {dateobs}"
                )
                run_async(
                    _run_default_gcnevent_analysis,
                    default_analysis.id,
                    default_analysis.author_id,
                    dateobs,
                    f"Default analysis {default_analysis.analysis_service.name} "
                    f"triggered by GCN event {dateobs}",
                )
        except Exception as e:
            log(f"Error creating default gcn_event analyses on a tag: {e}")


@event.listens_for(Source, "after_insert")
def create_default_analysis_on_save(mapper, connection, target):
    """Trigger default analyses when a source is saved to a group. ``target`` is
    a GroupObj (the Obj<->Group join). A DefaultAnalysis with
    ``source_filter={"group_id": <id>}`` auto-fires here, mirroring
    DefaultFollowupRequest's save-to-group trigger."""

    @event.listens_for(inspect(target).session, "after_flush", once=True)
    def receive_after_flush(session, context):
        try:
            from skyportal.utils.asynchronous import run_async

            target_data = target.to_dict()
            group_id = target_data["group_id"]
            stmt = sa.select(DefaultAnalysis).where(
                DefaultAnalysis.source_filter["group_id"].astext.cast(sa.Integer)
                == group_id,
                # Spectrum-triggered defaults fire only on upload, never on save.
                DefaultAnalysis.source_filter["spectrum"].astext.is_(None),
                _default_analysis_under_limit(),
            )
            for default_analysis in session.scalars(stmt).all():
                log(
                    f"Creating default analysis {default_analysis.analysis_service.name} "
                    f"for source {target_data['obj_id']} saved to group {group_id}"
                )
                run_async(
                    _run_default_analysis,
                    default_analysis.id,
                    default_analysis.author_id,
                    target_data["obj_id"],
                    f"Default analysis {default_analysis.analysis_service.name} "
                    f"triggered by save to group {group_id}",
                )
        except Exception as e:
            log(f"Error creating default analyses on source save: {e}")


@event.listens_for(Spectrum, "after_insert")
def create_default_analysis_on_spectrum(mapper, connection, target):
    """Trigger default analyses when a spectrum is uploaded. A DefaultAnalysis with
    ``source_filter={"spectrum": "any"}`` auto-fires here for every new spectrum --
    the hook for auto-classifying each uploaded spectrum (e.g. NGSF/SNID-SAGE),
    complementing the save-to-group trigger which only fires at source-save time.
    A rule can require a group, exclude groups, or require wavelength overlap."""

    @event.listens_for(inspect(target).session, "after_flush", once=True)
    def receive_after_flush(session, context):
        try:
            from skyportal.utils.asynchronous import run_async

            from .group_joins import GroupSpectrum

            obj_id = target.obj_id
            stmt = sa.select(DefaultAnalysis).where(
                DefaultAnalysis.source_filter["spectrum"].astext == "any",
                _default_analysis_under_limit(),
            )
            defaults = session.scalars(stmt).all()
            if not defaults:
                return

            spectrum_group_ids = None
            for default_analysis in defaults:
                source_filter = default_analysis.source_filter
                required_group = source_filter.get("group_id")
                excluded_groups = source_filter.get("excluded_group_ids") or []
                if required_group is not None or excluded_groups:
                    if spectrum_group_ids is None:
                        spectrum_group_ids = set(
                            session.scalars(
                                sa.select(GroupSpectrum.group_id).where(
                                    GroupSpectrum.spectr_id == target.id
                                )
                            ).all()
                        )
                    if (
                        required_group is not None
                        and int(required_group) not in spectrum_group_ids
                    ) or spectrum_group_ids.intersection(excluded_groups):
                        continue
                wavelength_range = source_filter.get("wavelength_range")
                if wavelength_range is not None:
                    wavelengths = np.asarray(target.wavelengths, dtype=float)
                    if (
                        wavelengths.size == 0
                        or np.nanmax(wavelengths) < wavelength_range[0]
                        or np.nanmin(wavelengths) > wavelength_range[1]
                    ):
                        continue
                log(
                    f"Creating default analysis {default_analysis.analysis_service.name} "
                    f"for spectrum {target.id} on {obj_id}"
                )
                run_async(
                    _run_default_analysis,
                    default_analysis.id,
                    default_analysis.author_id,
                    obj_id,
                    f"Default analysis {default_analysis.analysis_service.name} "
                    f"triggered by spectrum upload on {obj_id}",
                    spectrum_id=target.id,
                )
        except Exception as e:
            log(f"Error creating default analyses on spectrum upload: {e}")
