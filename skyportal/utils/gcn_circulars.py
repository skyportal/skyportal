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


def _render_candidate_table(
    candidates: list[dict[str, Any]], *, archetype: str = "discovery"
) -> str:
    """Render an authentic ZTF/GCN Markdown candidate or vetting table."""
    if not candidates:
        return ""

    if archetype == "spectroscopy":
        lines = [
            "| AT Name | Object ID | Redshift | d_L (Mpc) | LVK Offset | Notes |",
            "|---|---|---|---|---|---|",
        ]
        for c in candidates[:25]:
            z_val = f"{c['redshift']:.4f}" if c.get("redshift") is not None else "--"
            dl_val = (
                f"{c['distance_mpc']:.0f}"
                if c.get("distance_mpc") is not None
                else "--"
            )
            off_val = (
                f"{c['distance_tension_sigma']:+.1f} sigma"
                if c.get("distance_tension_sigma") is not None
                else "--"
            )
            note = c.get("explanation") or c.get("notes") or c.get("spec_line") or ""
            lines.append(
                f"| {c.get('tns_name') or '--'} | {c.get('obj_id', '--')} | {z_val} | {dl_val} | {off_val} | {note} |"
            )
        return "\n".join(lines)

    if archetype == "vetting":
        lines = [
            "| TNS Name | Object ID | Status | Pre-Trigger FP | z / Distance | Comment |",
            "|---|---|---|---|---|---|",
        ]
        for c in candidates[:25]:
            fp_txt = (
                str(c["pre_trigger_detections"])
                if c.get("has_pre_trigger_detection")
                else "none"
            )
            z_bits = []
            if c.get("redshift") is not None:
                z_bits.append(f"z={c['redshift']:.4f}")
            elif c.get("host_photoz") is not None:
                z_bits.append(f"photo-z={c['host_photoz']:.4f}")
            if c.get("distance_tension_sigma") is not None:
                z_bits.append(f"({c['distance_tension_sigma']:+.1f} sigma)")
            if c.get("implied_abs_mag") is not None:
                z_bits.append(f"M={c['implied_abs_mag']:.1f}")
            comment = c.get("explanation") or c.get("notes") or ""
            if c.get("catalog_flags"):
                comment = f"{comment}; flags: {', '.join(c['catalog_flags'])}".lstrip(
                    "; "
                )
            lines.append(
                f"| {c.get('tns_name') or '--'} | {c.get('obj_id', '--')} | "
                f"{c.get('status', 'pending')} | {fp_txt} | {' '.join(z_bits) or '--'} | {comment} |"
            )
        return "\n".join(lines)

    # Discovery / IceCube candidate table
    active = [c for c in candidates if c.get("status") != "rejected"]
    rows = active if active else candidates
    lines = [
        "| Object ID | IAU Name | RA (deg) | Dec (deg) | MJD | Filter | Mag | Comment |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in rows[:25]:
        ra_s = f"{c['ra']:.6f}" if c.get("ra") is not None else "--"
        dec_s = f"{c['dec']:+.6f}" if c.get("dec") is not None else "--"
        mjd_s = f"{c['mjd']:.4f}" if c.get("mjd") is not None else "--"
        mag_s = (
            f"{c['peak_mag']:.2f}"
            + (f" +/- {c['magerr']:.2f}" if c.get("magerr") is not None else "")
            if c.get("peak_mag") is not None
            else "--"
        )
        note_bits = []
        if c.get("classification"):
            note_bits.append(str(c["classification"]))
        if c.get("redshift") is not None:
            note_bits.append(f"z={c['redshift']:.4f}")
        elif c.get("host_photoz") is not None:
            note_bits.append(f"photo-z={c['host_photoz']:.4f}")
        if c.get("explanation"):
            note_bits.append(str(c["explanation"]))
        elif c.get("notes"):
            note_bits.append(str(c["notes"]))
        lines.append(
            f"| {c.get('obj_id', '--')} | {c.get('tns_name') or '--'} | {ra_s} | {dec_s} | "
            f"{mjd_s} | {c.get('peak_filter') or '--'} | {mag_s} | {'; '.join(note_bits) or '--'} |"
        )
    return "\n".join(lines)


def format_gcn_circular(
    draft: dict[str, Any],
    facts: dict[str, Any] | None = None,
    *,
    authors: list[dict[str, Any]] | None = None,
    collaboration_name: str | None = None,
    acknowledgments: str | None = None,
) -> dict[str, Any]:
    """Render a structured SkyPortal draft into an authentic plain-text/Markdown GCN Circular."""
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
        formatted_authors = []
        for a in authors:
            name = str(
                a.get("name")
                or f"{a.get('given_names', '')} {a.get('family_name', '')}".strip()
            ).strip()
            if not name:
                continue
            aff = str(a.get("affiliation") or "").strip()
            formatted_authors.append(f"{name} ({aff})" if aff else name)
        if formatted_authors:
            collab_bit = (
                f" on behalf of {collaboration_name.strip()}"
                if collaboration_name and collaboration_name.strip()
                else ""
            )
            blocks.append(f"{', '.join(formatted_authors)} report{collab_bit}:")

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

    # Append formatted candidate/vetting/spectroscopy table for GCN event reports.
    cands = facts.get("candidates") or []
    if cands and "|---" not in "\n".join(blocks):
        table_md = _render_candidate_table(
            cands, archetype=str(facts.get("circular_archetype") or "discovery")
        )
        if table_md:
            blocks.append(table_md)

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

    if acknowledgments and acknowledgments.strip():
        blocks.append(acknowledgments.strip())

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
