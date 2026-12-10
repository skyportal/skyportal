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

    Managed by super admins. Each row holds a token issued on the peer that
    carries the ``Sync peers`` ACL; this instance uses that token to call the
    peer's link-setup endpoints. Writes are gated by ``System admin`` in the
    handler.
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
        unique=True,
        doc=(
            "Canonical base URL of the peer SkyPortal (as reported by its own "
            "``get_app_base_url`` at plug time). Used to identify a peer when "
            "it calls back, so it must be unique."
        ),
    )
    _peer_token = sa.Column(
        StringEncryptedType(sa.String, cfg["app.secret_key"], AesEngine, "pkcs5"),
        nullable=False,
        doc="Token issued on the peer with the 'Sync peers' ACL (stored encrypted).",
    )

    @property
    def peer_token(self) -> str | None:
        return self._peer_token

    @peer_token.setter
    def peer_token(self, value: str) -> None:
        self._peer_token = value
