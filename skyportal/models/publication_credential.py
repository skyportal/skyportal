__all__ = ["PublicationCredential"]

import json

import sqlalchemy as sa
from sqlalchemy.orm import relationship
from sqlalchemy_utils.types import JSONType
from sqlalchemy_utils.types.encrypted.encrypted_type import (
    AesEngine,
    StringEncryptedType,
)

from baselayer.app.env import load_env
from baselayer.app.models import AccessibleIfUserMatches, Base

_, cfg = load_env()


class PublicationCredential(Base):
    """Per-user encrypted OAuth2 / API credentials for outbound publication channels.

    Each row is scoped to a single ``(user_id, provider)`` pair (e.g. ``"gcn"``
    for NASA GCN Circular submission). Secret token material lives exclusively
    in ``_altdata`` (encrypted with ``app.secret_key``) and is never serialized
    back to clients.
    """

    create = read = update = delete = AccessibleIfUserMatches("user")

    user_id = sa.Column(
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="The user these outbound publication credentials belong to.",
    )

    provider = sa.Column(
        sa.String,
        nullable=False,
        index=True,
        doc="Outbound publication provider key (e.g. 'gcn').",
    )

    account_username = sa.Column(
        sa.String,
        nullable=True,
        doc="Non-secret upstream account identifier shown in UI status badges.",
    )

    expires_at = sa.Column(
        sa.DateTime,
        nullable=True,
        doc="UTC timestamp when the cached access token expires, if known.",
    )

    _altdata = sa.Column(
        StringEncryptedType(JSONType, cfg["app.secret_key"], AesEngine, "pkcs5"),
        doc="Encrypted credential payload (access_token, refresh_token, PKCE state). "
        "Never serialized back to clients.",
    )

    user = relationship("User", doc="The owner of these publication credentials.")

    __table_args__ = (sa.UniqueConstraint("user_id", "provider"),)

    @property
    def altdata(self):
        if self._altdata is None:
            return {}
        if isinstance(self._altdata, dict):
            return self._altdata
        return json.loads(self._altdata)

    @altdata.setter
    def altdata(self, value):
        self._altdata = json.dumps(value) if value is not None else None
