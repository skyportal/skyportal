__all__ = ["Broker"]

import json

import sqlalchemy as sa
from sqlalchemy.orm import relationship
from sqlalchemy_utils.types import JSONType
from sqlalchemy_utils.types.encrypted.encrypted_type import (
    AesEngine,
    StringEncryptedType,
)

from baselayer.app.env import load_env
from baselayer.app.models import Base, restricted

from .. import broker_apis
from ..enum_types import broker_classnames

_, cfg = load_env()


class Broker(Base):
    """A configured connection to an external alert broker (e.g. BOOM, Fink,
    Lasair).

    The provider logic lives in a registered ``skyportal.broker_apis.BrokerAPI``
    subclass named by ``broker_classname``; this row supplies the per-instance
    credentials/endpoints (encrypted in ``altdata``) it operates on.
    """

    # brokers carry credentials, so only system admins may manage them.
    create = update = delete = restricted

    name = sa.Column(
        sa.String, unique=True, nullable=False, doc="Unique name of the broker."
    )

    acknowledgment = sa.Column(
        sa.String,
        nullable=True,
        doc="Acknowledgment sentence for papers citing this broker.",
    )

    broker_classname = sa.Column(
        broker_classnames,
        nullable=False,
        doc="Name of the registered BrokerAPI provider class.",
    )

    active = sa.Column(
        sa.Boolean,
        nullable=False,
        server_default="true",
        doc="Whether this broker is enabled.",
    )

    ingest = sa.Column(
        sa.Boolean,
        nullable=False,
        server_default="false",
        doc="Whether the ingestion service consumes this broker's stream. Separate "
        "from `active`, which only makes the connection usable on demand.",
    )

    default_alert_search = sa.Column(
        sa.Boolean,
        nullable=False,
        server_default="false",
        doc="Whether this broker is the one the source page's alert search targets.",
    )

    default_crossmatch = sa.Column(
        sa.Boolean,
        nullable=False,
        server_default="false",
        doc="Whether this broker is the one cross-matches (cone searches) target.",
    )

    default_photometry = sa.Column(
        sa.Boolean,
        nullable=False,
        server_default="false",
        doc="Whether this broker is the one serving the source page's photometry.",
    )

    __table_args__ = (
        sa.Index(
            "brokers_default_alert_search",
            "default_alert_search",
            unique=True,
            postgresql_where=sa.text("default_alert_search"),
        ),
        sa.Index(
            "brokers_default_crossmatch",
            "default_crossmatch",
            unique=True,
            postgresql_where=sa.text("default_crossmatch"),
        ),
        sa.Index(
            "brokers_default_photometry",
            "default_photometry",
            unique=True,
            postgresql_where=sa.text("default_photometry"),
        ),
    )

    filters = relationship(
        "Filter",
        back_populates="broker",
        passive_deletes=True,
        doc="Filters attached to this broker.",
    )

    _altdata = sa.Column(
        StringEncryptedType(JSONType, cfg["app.secret_key"], AesEngine, "pkcs5"),
        doc="Encrypted per-instance configuration (endpoints, credentials).",
    )

    @property
    def altdata(self):
        if self._altdata is None:
            return {}
        # the encrypted column round-trips a string; older/other writers may
        # have stored a dict directly.
        if isinstance(self._altdata, dict):
            return self._altdata
        return json.loads(self._altdata)

    @altdata.setter
    def altdata(self, value):
        # store as a JSON string so the getter can decode it (mirrors how the
        # allocation handler json.dumps() its altdata before assignment).
        self._altdata = json.dumps(value) if value is not None else None

    @property
    def broker_class(self):
        """The registered BrokerAPI provider class for this broker."""
        return getattr(broker_apis, self.broker_classname)
