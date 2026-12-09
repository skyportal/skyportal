"""Request bodies for ``/api/peer_instances`` (super-admin only)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class PeerInstancePostBody(BaseModel):
    """Plug a new peer SkyPortal instance."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="Free-form label for the peer, shown in the interface.",
    )
    url: str = Field(..., description="The peer's base URL, no trailing slash.")
    peer_token: str = Field(
        ...,
        min_length=10,
        description=(
            "A SkyPortal token issued on the peer, carrying the 'Sync peers' ACL. "
            "Used by this instance to call the peer's link-setup endpoints."
        ),
    )


class PeerInstancePatchBody(BaseModel):
    """Update a plugged peer; every field is optional."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=64)
    url: str | None = None
    peer_token: str | None = Field(default=None, min_length=10)
