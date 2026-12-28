"""HTTP helpers for calling a plugged peer SkyPortal's API.

The peer's stored token (``Sync peers`` ACL) is sent as
``Authorization: token <t>``, matching SkyPortal's token-auth convention.
"""

from __future__ import annotations

import functools
from typing import Any

import requests
from tornado.ioloop import IOLoop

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


def peer_get(
    peer, path: str, params: dict | None = None, token: str | None = None
) -> Any:
    url = f"{peer.url.rstrip('/')}{path}"
    try:
        resp = requests.get(
            url,
            headers=_headers(token if token is not None else peer.peer_token),
            params=params,
            timeout=PEER_REQUEST_TIMEOUT,
        )
    except requests.exceptions.RequestException as exc:
        raise PeerCallError(f"Could not reach peer: {exc}") from exc
    return _unwrap(resp)


def peer_post(
    peer, path: str, body: dict | None = None, token: str | None = None
) -> Any:
    """``token`` overrides the stored peer token; use for sync bot calls."""
    url = f"{peer.url.rstrip('/')}{path}"
    try:
        resp = requests.post(
            url,
            headers=_headers(token if token is not None else peer.peer_token),
            json=body or {},
            timeout=PEER_REQUEST_TIMEOUT,
        )
    except requests.exceptions.RequestException as exc:
        raise PeerCallError(f"Could not reach peer: {exc}") from exc
    return _unwrap(resp)


def peer_delete(peer, path: str, token: str | None = None) -> Any:
    url = f"{peer.url.rstrip('/')}{path}"
    try:
        resp = requests.delete(
            url,
            headers=_headers(token if token is not None else peer.peer_token),
            timeout=PEER_REQUEST_TIMEOUT,
        )
    except requests.exceptions.RequestException as exc:
        raise PeerCallError(f"Could not reach peer: {exc}") from exc
    return _unwrap(resp)


# Blocking `requests` would stall the Tornado loop for up to the timeout;
# handlers in async contexts should use these wrappers.
async def peer_get_async(
    peer, path: str, params: dict | None = None, token: str | None = None
) -> Any:
    return await IOLoop.current().run_in_executor(
        None, functools.partial(peer_get, peer, path, params, token)
    )


async def peer_post_async(
    peer, path: str, body: dict | None = None, token: str | None = None
) -> Any:
    return await IOLoop.current().run_in_executor(
        None, functools.partial(peer_post, peer, path, body, token)
    )
