__all__ = ["PeerInstance"]

import sqlalchemy as sa
from sqlalchemy_utils.types.encrypted.encrypted_type import (
    AesEngine,
    StringEncryptedType,
)

from baselayer.app.env import load_env
from baselayer.app.models import Base, restricted

_, cfg = load_env()


class PeerInstance(Base):
    """Another SkyPortal instance this one is paired with for group sync.

    Managed by super admins. Each row holds a super-admin token issued on the
    peer; this instance uses that token to call the peer's link-setup
    endpoints. Writes are gated by the ``System admin`` ACL in the handler.
    """

    __tablename__ = "peer_instances"

    # Peer instances carry credentials, so only system admins may manage them.
    create = update = delete = restricted

    name = sa.Column(
        sa.String,
        nullable=False,
        unique=True,
        doc=(
            "Free-form label for the peer, shown in the interface. Peers are "
            "identified by `url`, not by this name, and it is not checked "
            "against copy-marker prefixes."
        ),
    )
    url = sa.Column(
        sa.String,
        nullable=False,
        doc="Base URL of the peer SkyPortal, no trailing slash.",
    )
    _super_admin_token = sa.Column(
        StringEncryptedType(sa.String, cfg["app.secret_key"], AesEngine, "pkcs5"),
        nullable=False,
        doc="Super-admin SkyPortal token issued on the peer (stored encrypted).",
    )

    @property
    def super_admin_token(self) -> str | None:
        return self._super_admin_token

    @super_admin_token.setter
    def super_admin_token(self, value: str) -> None:
        self._super_admin_token = value
