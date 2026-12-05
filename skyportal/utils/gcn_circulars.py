"""NASA GCN Circular formatting, pre-filled webform links, and REST API client.

Supports two outbound submission paths (both intended to run behind
``skyportal.utils.publication_review``):

1. **Zero-credential web form**: builds an official pre-filled URL
   ``https://gcn.nasa.gov/circulars/new?subject=...&body=...`` so any
   peer-endorsed astronomer can review and click Submit directly on GCN.
2. **Direct REST API (`POST https://gcn.nasa.gov/api/circulars`)**: submits via
   an OAuth2 Authorization Code *user* Bearer access token carrying the
   ``gcn.nasa.gov/circular-submitter`` scope and Cognito ``username`` claim
   (see ``nasa-gcn/gcn.nasa.gov/app/routes/api.circulars.ts``), with optional
   OAuth2 refresh-token exchange.
"""

from __future__ import annotations

import base64
import json
from typing import Any
from urllib.parse import urlencode

import requests

DEFAULT_GCN_BASE_URL = "https://gcn.nasa.gov"
DEFAULT_GCN_TOKEN_URL = "https://auth.gcn.nasa.gov/oauth2/token"
GCN_SUBMITTER_SCOPE = "gcn.nasa.gov/circular-submitter"
_MAX_WEBFORM_URL_CHARS = 7500


class GcnCircularError(RuntimeError):
    """Raised when GCN Circular validation, auth, or submission fails."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def format_gcn_circular(
    draft: dict[str, Any],
    facts: dict[str, Any] | None = None,
    *,
    authors: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Render a structured SkyPortal draft into a plain-text/Markdown GCN Circular."""
    facts = facts or {}
    subject = str(draft.get("title") or draft.get("subject") or "").strip()
    if not subject:
        target = (
            facts.get("tns_name")
            or facts.get("obj_id")
            or facts.get("primary_alias")
            or facts.get("dateobs")
            or "Transient"
        )
        subject = f"{target}: SkyPortal Follow-up Observations"

    blocks: list[str] = []
    if authors:
        names = [
            str(
                a.get("name")
                or f"{a.get('given_names', '')} {a.get('family_name', '')}".strip()
            ).strip()
            for a in authors
        ]
        names = [n for n in names if n]
        if names:
            blocks.append(f"{', '.join(names)} report:")

    abstract = str(draft.get("abstract") or "").strip()
    if abstract:
        blocks.append(abstract)

    sections = draft.get("sections")
    if isinstance(sections, dict):
        for sec_val in sections.values():
            txt = str(sec_val or "").strip()
            if txt:
                blocks.append(txt)
    elif isinstance(draft.get("body"), str) and draft["body"].strip():
        blocks.append(draft["body"].strip())

    lit = facts.get("literature") or []
    if lit:
        ref_lines = ["References:"]
        for idx, paper in enumerate(lit, start=1):
            auth = ", ".join(paper.get("authors") or []) or "et al."
            yr = f" ({paper['year']})" if paper.get("year") else ""
            ref_id = (
                f"arXiv:{paper['arxiv_id']}"
                if paper.get("arxiv_id")
                else (paper.get("bibcode") or paper.get("url") or "")
            )
            ref_lines.append(
                f"[{idx}] {auth}{yr}, {paper.get('title', '')} {ref_id}".strip()
            )
        blocks.append("\n".join(ref_lines))

    body = "\n\n".join(blocks).strip()
    event_id = facts.get("primary_alias") or None
    if not event_id and facts.get("gcn_events"):
        first_g = facts["gcn_events"][0]
        aliases = first_g.get("aliases") or []
        if aliases:
            event_id = str(aliases[0])

    return {
        "subject": subject,
        "body": body,
        "event_id": event_id,
    }


def build_gcn_webform_url(
    subject: str,
    body: str,
    *,
    base_url: str = DEFAULT_GCN_BASE_URL,
    max_url_chars: int = _MAX_WEBFORM_URL_CHARS,
) -> dict[str, Any]:
    """Build a pre-filled ``https://gcn.nasa.gov/circulars/new?subject=...&body=...`` link."""
    clean_base = base_url.rstrip("/")
    clean_subj = str(subject or "").strip()
    clean_body = str(body or "").strip()
    prefix = f"{clean_base}/circulars/new?"

    url = prefix + urlencode({"subject": clean_subj, "body": clean_body})
    truncated = False
    if len(url) > max_url_chars:
        truncated = True
        note = "\n\n[Truncated for URL length — paste full body from SkyPortal editor]"
        lo, hi = 0, len(clean_body)
        best = prefix + urlencode({"subject": clean_subj, "body": note.strip()})
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = prefix + urlencode(
                {"subject": clean_subj, "body": clean_body[:mid].rstrip() + note}
            )
            if len(cand) <= max_url_chars:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        url = best

    return {
        "webform_url": url,
        "truncated": truncated,
    }


def decode_jwt_claims_unverified(token: str) -> dict[str, Any]:
    """Decode the payload claims of a JWT (without signature verification) for pre-flight checks."""
    parts = str(token or "").strip().split(".")
    if len(parts) != 3:
        return {}
    try:
        pad = "=" * (-len(parts[1]) % 4)
        raw = base64.urlsafe_b64decode(parts[1] + pad)
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def validate_gcn_submitter_token(access_token: str) -> dict[str, Any]:
    """Pre-flight check that a Bearer token matches GCN ``/api/circulars`` requirements."""
    tok = str(access_token or "").strip()
    if not tok:
        raise GcnCircularError(
            "Missing GCN Circular submitter Bearer access token.", status_code=400
        )
    claims = decode_jwt_claims_unverified(tok)
    if not claims:
        raise GcnCircularError("GCN access token is not a valid JWT.", status_code=400)
    scopes = str(claims.get("scope") or "").split()
    if GCN_SUBMITTER_SCOPE not in scopes:
        raise GcnCircularError(
            f"GCN access token is missing required scope '{GCN_SUBMITTER_SCOPE}'.",
            status_code=403,
        )
    if not claims.get("username"):
        raise GcnCircularError(
            "GCN /api/circulars requires an OAuth2 Authorization Code user access token "
            "containing a Cognito 'username' claim (client_credentials tokens lack 'username' "
            "and are rejected by gcn.nasa.gov). Use the pre-filled GCN Web Form link or "
            "link a user GCN account via OAuth2 Authorization Code flow.",
            status_code=400,
        )
    return claims


def refresh_gcn_access_token(
    refresh_token: str,
    *,
    client_id: str,
    client_secret: str,
    token_url: str = DEFAULT_GCN_TOKEN_URL,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Exchange a stored OAuth2 refresh token for a fresh GCN user access token."""
    if not refresh_token or not client_id or not client_secret:
        raise GcnCircularError(
            "refresh_token, client_id, and client_secret are required to refresh a GCN token.",
            status_code=400,
        )
    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode("ascii")
    resp = requests.post(
        token_url,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        timeout=timeout,
    )
    if resp.status_code >= 400:
        raise GcnCircularError(
            f"GCN token refresh failed (HTTP {resp.status_code}): {resp.text[:240]}",
            status_code=resp.status_code,
        )
    data = resp.json()
    if not data.get("access_token"):
        raise GcnCircularError(
            "GCN token refresh response did not include an access_token.",
            status_code=502,
        )
    return data


def submit_gcn_circular(
    subject: str,
    body: str,
    *,
    access_token: str,
    event_id: str | None = None,
    fmt: str = "text/markdown",
    base_url: str = DEFAULT_GCN_BASE_URL,
    dry_run: bool = False,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Submit a GCN Circular via ``POST <base_url>/api/circulars``."""
    clean_subject = str(subject or "").strip()
    clean_body = str(body or "").strip()
    if not clean_subject or not clean_body:
        raise GcnCircularError(
            "Both subject and body are required to submit a GCN Circular.",
            status_code=400,
        )

    claims = validate_gcn_submitter_token(access_token)
    endpoint = f"{base_url.rstrip('/')}/api/circulars"
    payload: dict[str, Any] = {
        "subject": clean_subject,
        "body": clean_body,
    }
    if fmt:
        payload["format"] = fmt
    if event_id:
        payload["eventId"] = str(event_id).strip()

    if dry_run:
        return {
            "status": "dry_run_ok",
            "endpoint": endpoint,
            "username": claims.get("username"),
            "payload": payload,
        }

    resp = requests.post(
        endpoint,
        headers={
            "Authorization": f"Bearer {access_token.strip()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        json=payload,
        timeout=timeout,
    )
    if resp.status_code >= 400:
        raise GcnCircularError(
            f"GCN Circular API error (HTTP {resp.status_code}): {resp.text[:300]}",
            status_code=resp.status_code,
        )
    try:
        result = resp.json()
    except Exception:
        result = {"raw": resp.text}

    circular_id = result.get("circularId") if isinstance(result, dict) else None
    circular_url = (
        f"{base_url.rstrip('/')}/circulars/{circular_id}"
        if circular_id is not None
        else f"{base_url.rstrip('/')}/circulars"
    )
    return {
        "status": "submitted",
        "circular_id": circular_id,
        "url": circular_url,
        "response": result,
    }
