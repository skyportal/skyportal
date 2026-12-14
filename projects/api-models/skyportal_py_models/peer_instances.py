"""Request bodies for ``/api/peer_instances`` (super-admin only)."""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


def normalize_peer_url(url: str) -> str:
    """Canonical form for a peer base URL.

    Lowercases scheme and host, drops the default port for the scheme, and
    strips a trailing slash. Matches the shape ``get_app_base_url`` produces,
    so both sides of a peer link compare equal regardless of how an admin
    typed the URL.
    """
    parts = urlsplit(url.strip())
    if not parts.scheme or not parts.hostname:
        raise ValueError(f"Not a valid absolute URL: {url!r}")
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Peer URL must be http or https, got {scheme!r}.")
    host = parts.hostname.lower()
    default_port = 443 if scheme == "https" else 80
    netloc = host if parts.port in (None, default_port) else f"{host}:{parts.port}"
    path = parts.path.rstrip("/")
    return urlunsplit((scheme, netloc, path, "", ""))


class PeerInstancePostBody(BaseModel):
    """Plug a new peer SkyPortal instance."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="Free-form label for the peer, shown in the interface.",
    )
    url: str = Field(..., description="The peer's base URL.")
    peer_token: str = Field(
        ...,
        min_length=10,
        description=(
            "A SkyPortal token issued on the peer, carrying the 'Sync peers' ACL. "
            "Used by this instance to call the peer's link-setup endpoints."
        ),
    )

    @field_validator("url")
    @classmethod
    def _normalize_url(cls, v: str) -> str:
        return normalize_peer_url(v)


class PeerInstancePatchBody(BaseModel):
    """Update a plugged peer; every field is optional."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=64)
    url: str | None = None
    peer_token: str | None = Field(default=None, min_length=10)

    @field_validator("url")
    @classmethod
    def _normalize_url(cls, v: str | None) -> str | None:
        return normalize_peer_url(v) if v is not None else None
