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
        description=(
            "The peer instance's own name (e.g. 'fritz'). "
            "Matches the prefix the peer uses in copy markers."
        ),
    )
    url: str = Field(..., description="The peer's base URL, no trailing slash.")
    super_admin_token: str = Field(
        ...,
        min_length=10,
        description=(
            "A SkyPortal token issued on the peer by a super admin. "
            "Used by this instance to call the peer's link-setup endpoints."
        ),
    )


class PeerInstancePatchBody(BaseModel):
    """Update a plugged peer; every field is optional."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=64)
    url: str | None = None
    super_admin_token: str | None = Field(default=None, min_length=10)
