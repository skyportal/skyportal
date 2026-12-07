"""HTTP helpers for calling a plugged peer SkyPortal's API.

The peer's stored super-admin token is sent as ``Authorization: token <t>``,
matching SkyPortal's token-auth convention.
"""

from __future__ import annotations

from typing import Any

import requests

PEER_REQUEST_TIMEOUT = 20


class PeerCallError(Exception):
    """Raised when a peer call fails to return a 2xx with a parseable envelope."""


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"token {token}",
        "Content-Type": "application/json",
    }


def _unwrap(resp: requests.Response) -> Any:
    try:
        body = resp.json()
    except ValueError as exc:
        raise PeerCallError(
            f"Peer returned non-JSON ({resp.status_code}): {resp.text[:200]}"
        ) from exc
    if resp.status_code >= 400 or body.get("status") != "success":
        raise PeerCallError(
            body.get("message") or f"Peer call failed ({resp.status_code})"
        )
    return body.get("data")


def peer_get(peer, path: str, params: dict | None = None) -> Any:
    url = f"{peer.url.rstrip('/')}{path}"
    resp = requests.get(
        url,
        headers=_headers(peer.super_admin_token),
        params=params,
        timeout=PEER_REQUEST_TIMEOUT,
    )
    return _unwrap(resp)


def peer_post(peer, path: str, body: dict | None = None) -> Any:
    url = f"{peer.url.rstrip('/')}{path}"
    resp = requests.post(
        url,
        headers=_headers(peer.super_admin_token),
        json=body or {},
        timeout=PEER_REQUEST_TIMEOUT,
    )
    return _unwrap(resp)
