"""Request bodies for ``/api/groups/{id}/sync_links`` and ``/api/sync_links``."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .peer_instances import normalize_peer_url

SyncDataType = Literal[
    "saved_sources",
    "comments",
    "filters",
    "classifications",
    "photometry",
    "spectra",
]


def _unique_sorted(values: list[str]) -> list[str]:
    return sorted(set(values))


class GroupSyncLinkPostBody(BaseModel):
    """A group admin creates an outgoing link to a peer group."""

    model_config = ConfigDict(extra="forbid")

    peer_instance_id: int = Field(..., description="The plugged peer to link to.")
    partner_group_id: int = Field(
        ..., description="The target group's ID on the peer instance."
    )
    partner_group_name: str | None = Field(
        default=None, description="Display name of the partner group; cached locally."
    )
    data_types: list[SyncDataType] = Field(..., min_length=1)
    message: str | None = Field(default=None)

    @field_validator("data_types")
    @classmethod
    def _dedupe(cls, v: list[str]) -> list[str]:
        return _unique_sorted(v)


class SyncLinkProposeBody(BaseModel):
    """Peer → this instance: a proposal for a new link."""

    model_config = ConfigDict(extra="forbid")

    remote_link_id: int = Field(
        ..., description="The proposing instance's local link ID."
    )
    sender_url: str
    sender_group_id: int
    sender_group_name: str | None = Field(
        default=None, description="Display name of the sender's group."
    )
    partner_group_id: int = Field(
        ..., description="Group ID on this receiving instance."
    )
    data_types: list[SyncDataType] = Field(..., min_length=1)
    message: str | None = Field(default=None)

    @field_validator("data_types")
    @classmethod
    def _dedupe(cls, v: list[str]) -> list[str]:
        return _unique_sorted(v)

    @field_validator("sender_url")
    @classmethod
    def _normalize_sender_url(cls, v: str) -> str:
        return normalize_peer_url(v)


class SyncLinkAcceptedBody(BaseModel):
    """Peer → this instance: the sender's outgoing link was accepted."""

    model_config = ConfigDict(extra="forbid")

    remote_link_id: int = Field(
        ..., description="The accepting instance's local link ID (for reference)."
    )
    bot_token: str = Field(..., min_length=10)


class GroupSyncLinkRejectBody(BaseModel):
    """Optional reason the partner admin gives when rejecting a proposal."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=512)


class SyncLinkRejectedBody(BaseModel):
    """Peer → this instance: the sender's outgoing link was rejected."""

    model_config = ConfigDict(extra="forbid")

    remote_link_id: int = Field(
        ..., description="The rejecting instance's local link ID (for reference)."
    )
    reason: str | None = Field(default=None, max_length=512)


class SyncLinkRemovedBody(BaseModel):
    """Peer → this instance: the counterpart row is gone."""

    model_config = ConfigDict(extra="forbid")

    remote_link_id: int = Field(
        ..., description="The removing instance's local link ID (for reference)."
    )
