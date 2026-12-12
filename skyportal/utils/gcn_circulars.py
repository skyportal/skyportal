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
import hashlib
import hmac
import json
import math
import re
import secrets
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import requests

from .publication_text import normalize_ascii_typography
from .curated_references import (
    format_curated_reference_block,
    merge_literature_references,
    prune_and_renumber_references,
    select_curated_references,
)

DEFAULT_GCN_BASE_URL = "https://gcn.nasa.gov"
DEFAULT_GCN_AUTHORIZE_URL = "https://auth.gcn.nasa.gov/oauth2/authorize"
DEFAULT_GCN_TOKEN_URL = "https://auth.gcn.nasa.gov/oauth2/token"
GCN_SUBMITTER_SCOPE = "gcn.nasa.gov/circular-submitter"
DEFAULT_GCN_OAUTH_SCOPES: tuple[str, ...] = ("openid", GCN_SUBMITTER_SCOPE)
_OAUTH_STATE_LIFETIME_SECONDS = 600
_MAX_WEBFORM_URL_CHARS = 7500
_ICECUBE_ALIAS_RE = re.compile(r"^(?:IceCube-?|IC)(\d{6}[A-Z]{1,2})$", re.IGNORECASE)
_ICECUBE_NAME_RE = re.compile(r"\bIceCube-(\d{6}[A-Z]{1,2})\b", re.IGNORECASE)
_LVK_SUPEREVENT_RE = re.compile(r"^[MT]?S\d{6}[a-z]{1,3}$")
_POINT_LOC_RE = re.compile(
    r"^([+-]?\d+(?:\.\d+)?)_([+-]?\d+(?:\.\d+)?)_(\d+(?:\.\d+)?)(?:\.fits(?:\.gz)?)?$"
)


def parse_point_localization(localization_name: str | None) -> dict[str, float] | None:
    """Parse a SkyPortal point-source localization name ``RA_Dec_RadiusDeg``."""
    raw = str(localization_name or "").strip()
    if not raw:
        return None
    m = _POINT_LOC_RE.match(raw)
    if not m:
        return None
    ra = _finite(m.group(1))
    dec = _finite(m.group(2))
    radius_deg = _finite(m.group(3))
    if (
        ra is None
        or dec is None
        or radius_deg is None
        or not (0.0 <= ra <= 360.0 and -90.0 <= dec <= 90.0 and radius_deg > 0.0)
    ):
        return None
    return {
        "center_ra": round(ra, 6),
        "center_dec": round(dec, 6),
        "error_radius_deg": radius_deg,
        "error_radius_arcsec": round(radius_deg * 3600.0, 3),
    }


def angular_separation_arcsec(
    ra1_deg: float, dec1_deg: float, ra2_deg: float, dec2_deg: float
) -> float:
    """Compute exact spherical angular separation in arcseconds (Haversine)."""
    ra1, dec1 = math.radians(ra1_deg), math.radians(dec1_deg)
    ra2, dec2 = math.radians(ra2_deg), math.radians(dec2_deg)
    d_ra = ra2 - ra1
    d_dec = dec2 - dec1
    a = (
        math.sin(d_dec / 2.0) ** 2
        + math.cos(dec1) * math.cos(dec2) * math.sin(d_ra / 2.0) ** 2
    )
    theta_rad = 2.0 * math.asin(min(1.0, math.sqrt(max(0.0, a))))
    return math.degrees(theta_rad) * 3600.0


def compute_localization_offset(
    localization_name: str | None,
    source_ra: float | None,
    source_dec: float | None,
) -> dict[str, Any] | None:
    """Compute source-to-center offset and containment vs. a point-source localization."""
    pt = parse_point_localization(localization_name)
    ra = _finite(source_ra)
    dec = _finite(source_dec)
    if pt is None or ra is None or dec is None:
        return None
    sep_arcsec = angular_separation_arcsec(ra, dec, pt["center_ra"], pt["center_dec"])
    err_arcsec = pt["error_radius_arcsec"]
    within = sep_arcsec <= err_arcsec
    return {
        "localization_name": str(localization_name).strip(),
        "center_ra": pt["center_ra"],
        "center_dec": pt["center_dec"],
        "error_radius_deg": pt["error_radius_deg"],
        "error_radius_arcsec": round(err_arcsec, 3),
        "separation_arcsec": round(sep_arcsec, 3),
        "within_error_radius": within,
        "excess_arcsec": 0.0 if within else round(sep_arcsec - err_arcsec, 3),
    }


def gcn_event_name(
    aliases: list[str] | None,
    *,
    tags: list[str] | None = None,
    circulars: dict[str, str] | list[dict[str, Any]] | None = None,
) -> str | None:
    """GCN designation of an event (S240422ed, IceCube-250708A, GRB 260604C), or None."""
    names = [str(a).strip() for a in aliases or [] if a and str(a).strip()]
    for alias in names:
        if alias.upper().startswith("IGWN#"):
            return alias.split("#", 1)[1]
    for alias in names:
        if m := _ICECUBE_ALIAS_RE.match(alias):
            return f"IceCube-{m.group(1).upper()}"
    if any(str(t).lower() in ("icecube", "neutrino") for t in tags or []):
        subjects = (
            circulars.values()
            if isinstance(circulars, dict)
            else [c.get("subject") for c in circulars or [] if isinstance(c, dict)]
        )
        for subject in subjects:
            if m := _ICECUBE_NAME_RE.search(str(subject or "")):
                return f"IceCube-{m.group(1).upper()}"
    return next((a for a in names if "#" not in a), None)


def gcn_event_label(name: str | None) -> str | None:
    """Event name as it opens a GCN Circular subject (LIGO/Virgo/KAGRA S240422ed)."""
    if name and _LVK_SUPEREVENT_RE.match(name):
        return f"LIGO/Virgo/KAGRA {name}"
    return name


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
    draft, lit = prune_and_renumber_references(
        draft, facts.get("literature") or [], keep_method_refs=False
    )
    subject = str(draft.get("title") or draft.get("subject") or "").strip()
    if not subject:
        target = (
            facts.get("tns_name")
            or facts.get("obj_id")
            or facts.get("event_label")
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
    event_id = facts.get("event_name")
    if not event_id and facts.get("gcn_events"):
        first_g = facts["gcn_events"][0]
        event_id = gcn_event_name(
            first_g.get("aliases"),
            tags=first_g.get("tags"),
            circulars=first_g.get("circulars"),
        )

    subject = normalize_ascii_typography(subject)
    body = normalize_ascii_typography(body)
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


def generate_pkce_pair() -> tuple[str, str]:
    """Generate an RFC 7636 PKCE ``(code_verifier, code_challenge)`` pair (S256)."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def _oauth_state_signature(
    user_id: int, expires: int, nonce: str, secret_key: str
) -> str:
    return hmac.new(
        str(secret_key).encode("utf-8"),
        f"gcn_oauth:{user_id}:{expires}:{nonce}".encode(),
        hashlib.sha256,
    ).hexdigest()[:32]


def sign_oauth_state(
    user_id: int,
    nonce: str,
    secret_key: str,
    *,
    lifetime_seconds: int = _OAUTH_STATE_LIFETIME_SECONDS,
    now_ts: float | None = None,
) -> str:
    """Create a short-lived HMAC-signed OAuth2 ``state`` parameter bound to ``user_id``."""
    now = int(time.time() if now_ts is None else now_ts)
    expires = now + int(lifetime_seconds)
    sig = _oauth_state_signature(int(user_id), expires, nonce, secret_key)
    return f"{int(user_id)}.{expires}.{nonce}.{sig}"


def verify_oauth_state(
    state: str,
    secret_key: str,
    *,
    now_ts: float | None = None,
) -> dict[str, Any] | None:
    """Verify an HMAC-signed OAuth2 ``state`` token; return ``{user_id, expires, nonce}`` or None."""
    try:
        uid_s, exp_s, nonce, sig = str(state or "").strip().split(".", 3)
        user_id = int(uid_s)
        expires = int(exp_s)
    except (ValueError, TypeError):
        return None
    if not nonce or not sig:
        return None
    now = time.time() if now_ts is None else float(now_ts)
    if expires < now:
        return None
    expected = _oauth_state_signature(user_id, expires, nonce, secret_key)
    if not hmac.compare_digest(sig, expected):
        return None
    return {"user_id": user_id, "expires": expires, "nonce": nonce}


def build_gcn_authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    authorize_url: str = DEFAULT_GCN_AUTHORIZE_URL,
    scopes: list[str] | tuple[str, ...] = DEFAULT_GCN_OAUTH_SCOPES,
) -> str:
    """Build the NASA GCN Cognito OAuth2 Authorization Code + PKCE URL."""
    clean_cid = str(client_id or "").strip()
    if not clean_cid:
        raise GcnCircularError(
            "GCN circular submitter OAuth2 client_id is not configured.",
            status_code=503,
        )
    scope_list = [
        str(s).strip() for s in (scopes or DEFAULT_GCN_OAUTH_SCOPES) if str(s).strip()
    ]
    if GCN_SUBMITTER_SCOPE not in scope_list:
        scope_list.append(GCN_SUBMITTER_SCOPE)
    params = {
        "response_type": "code",
        "client_id": clean_cid,
        "redirect_uri": str(redirect_uri).strip(),
        "scope": " ".join(scope_list),
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{authorize_url.rstrip('?')}?{urlencode(params)}"


def _token_headers_and_client_fields(
    client_id: str, client_secret: str | None
) -> tuple[dict[str, str], dict[str, str]]:
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    extra_data: dict[str, str] = {}
    if client_secret and str(client_secret).strip():
        basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode(
            "ascii"
        )
        headers["Authorization"] = f"Basic {basic}"
    else:
        extra_data["client_id"] = client_id
    return headers, extra_data


def _extract_token_expiry(
    token_resp: dict[str, Any],
    claims: dict[str, Any],
    *,
    now_ts: float | None = None,
) -> int | None:
    if claims.get("exp") is not None:
        try:
            return int(claims["exp"])
        except (TypeError, ValueError):
            pass
    if token_resp.get("expires_in") is not None:
        try:
            now = int(time.time() if now_ts is None else now_ts)
            return now + int(token_resp["expires_in"])
        except (TypeError, ValueError):
            pass
    return None


def exchange_gcn_authorization_code(
    code: str,
    *,
    client_id: str,
    redirect_uri: str,
    code_verifier: str,
    client_secret: str | None = None,
    token_url: str = DEFAULT_GCN_TOKEN_URL,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Exchange a NASA GCN OAuth2 authorization code (+ PKCE verifier) for user tokens."""
    if not code or not client_id or not redirect_uri or not code_verifier:
        raise GcnCircularError(
            "Authorization code, client_id, redirect_uri, and code_verifier are required.",
            status_code=400,
        )
    headers, client_fields = _token_headers_and_client_fields(client_id, client_secret)
    data = {
        "grant_type": "authorization_code",
        "code": str(code).strip(),
        "redirect_uri": str(redirect_uri).strip(),
        "code_verifier": str(code_verifier).strip(),
        **client_fields,
    }
    resp = requests.post(token_url, headers=headers, data=data, timeout=timeout)
    if resp.status_code >= 400:
        raise GcnCircularError(
            f"GCN authorization code exchange failed (HTTP {resp.status_code}): {resp.text[:240]}",
            status_code=resp.status_code,
        )
    payload = resp.json()
    access_token = str(payload.get("access_token") or "").strip()
    if not access_token:
        raise GcnCircularError(
            "GCN token response did not include an access_token.", status_code=502
        )
    claims = validate_gcn_submitter_token(access_token)
    exp_ts = _extract_token_expiry(payload, claims)
    return {
        "access_token": access_token,
        "refresh_token": str(payload.get("refresh_token") or "").strip() or None,
        "username": str(claims.get("username") or "").strip(),
        "scope": str(claims.get("scope") or "").strip(),
        "expires_at": exp_ts,
    }


def refresh_gcn_access_token(
    refresh_token: str,
    *,
    client_id: str,
    client_secret: str | None = None,
    token_url: str = DEFAULT_GCN_TOKEN_URL,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Exchange a stored OAuth2 refresh token for a fresh GCN user access token."""
    if not refresh_token or not client_id:
        raise GcnCircularError(
            "refresh_token and client_id are required to refresh a GCN token.",
            status_code=400,
        )
    headers, client_fields = _token_headers_and_client_fields(client_id, client_secret)
    resp = requests.post(
        token_url,
        headers=headers,
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            **client_fields,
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


def resolve_valid_gcn_access_token(
    stored: dict[str, Any] | None,
    *,
    client_id: str | None = None,
    client_secret: str | None = None,
    token_url: str = DEFAULT_GCN_TOKEN_URL,
    leeway_seconds: int = 60,
    now_ts: float | None = None,
) -> tuple[str, dict[str, Any] | None]:
    """Return a valid GCN user access token from stored credential data, refreshing if expired.

    Returns ``(access_token, updated_payload_or_None)`` where the second element is
    non-None when a refresh occurred and should be persisted back to the credential row.
    """
    if not isinstance(stored, dict):
        raise GcnCircularError(
            "No linked NASA GCN account found. Connect NASA GCN first or use the GCN Web Form.",
            status_code=401,
        )
    access_token = str(stored.get("access_token") or "").strip()
    refresh_token = str(stored.get("refresh_token") or "").strip() or None
    now = time.time() if now_ts is None else float(now_ts)

    exp_ts = stored.get("expires_at")
    if exp_ts is None and access_token:
        claims = decode_jwt_claims_unverified(access_token)
        exp_ts = claims.get("exp")

    is_expired = False
    if exp_ts is not None:
        try:
            is_expired = float(exp_ts) <= (now + leeway_seconds)
        except (TypeError, ValueError):
            is_expired = False

    if access_token and not is_expired:
        validate_gcn_submitter_token(access_token)
        return access_token, None

    if not refresh_token or not client_id:
        raise GcnCircularError(
            "Stored NASA GCN access token has expired and cannot be refreshed automatically. "
            "Please reconnect your NASA GCN account.",
            status_code=401,
        )

    refreshed = refresh_gcn_access_token(
        refresh_token,
        client_id=client_id,
        client_secret=client_secret,
        token_url=token_url,
    )
    new_access = str(refreshed["access_token"]).strip()
    claims = validate_gcn_submitter_token(new_access)
    new_exp = _extract_token_expiry(refreshed, claims, now_ts=now)
    updated = {
        **stored,
        "access_token": new_access,
        "refresh_token": str(refreshed.get("refresh_token") or "").strip()
        or refresh_token,
        "username": str(claims.get("username") or stored.get("username") or "").strip(),
        "scope": str(claims.get("scope") or stored.get("scope") or "").strip(),
        "expires_at": new_exp,
        "refreshed_at": datetime.fromtimestamp(now, tz=UTC).isoformat(),
    }
    return new_access, updated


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


def _finite(val: Any) -> float | None:
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _approx_dl_mpc(z: float | None) -> float | None:
    """Fast flat-LCDM luminosity distance (Mpc) for O4 candidate distance-tension vetting."""
    if z is None or z <= 0.0 or z > 5.0:
        return None
    # H0 = 67.4 km/s/Mpc, Omega_m = 0.315 (Planck18) via 2-point Simpson integral.
    c_over_h0 = 299792.458 / 67.4
    om, ol = 0.315, 0.685
    n_steps = 20
    dz = z / n_steps
    total = 0.0
    for i in range(n_steps + 1):
        zi = i * dz
        w = 1.0 if i in (0, n_steps) else (4.0 if i % 2 == 1 else 2.0)
        total += w / ((om * ((1.0 + zi) ** 3) + ol) ** 0.5)
    dc = c_over_h0 * (dz / 3.0) * total
    return dc * (1.0 + z)


def _infer_circular_archetype(
    requested: str,
    *,
    aliases: list[str],
    tags: list[str],
    candidates: list[dict[str, Any]],
) -> str:
    req = (requested or "auto").strip().lower()
    if req in ("discovery", "vetting", "spectroscopy", "icecube"):
        return req
    joined_meta = " ".join([*aliases, *tags]).lower()
    if "icecube" in joined_meta or "neutrino" in joined_meta:
        return "icecube"
    if (
        candidates
        and all(
            c.get("spec_instrument")
            or (c.get("redshift") is not None and not c.get("host_photoz"))
            for c in candidates
        )
        and any(c.get("spec_instrument") for c in candidates)
    ):
        return "spectroscopy"
    if candidates and all(c.get("status") == "rejected" for c in candidates):
        return "vetting"
    return "discovery"


def _summarize_circular_extractions(
    extractions: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Summarize GcnEventExtraction rows from other teams' circulars for cross-referencing."""
    summaries: list[dict[str, Any]] = []
    for ext in (extractions or [])[:25]:
        if not isinstance(ext, dict):
            continue
        data = ext.get("data")
        if not isinstance(data, dict) or not data:
            continue
        cid = ext.get("circular_id")
        try:
            cid_int = int(cid) if cid is not None else None
        except (TypeError, ValueError):
            cid_int = None
        origin = str(ext.get("origin") or "extractor").strip()
        bits: list[str] = []
        # Common extraction shapes: candidates/sources list, instrument/telescope, summary/notes, scalar metrics
        for list_k in ("candidates", "sources", "objects", "transients"):
            items = data.get(list_k)
            if isinstance(items, list) and items:
                names = []
                for it in items[:6]:
                    if isinstance(it, dict):
                        nm = (
                            it.get("name")
                            or it.get("tns_name")
                            or it.get("obj_id")
                            or it.get("id")
                        )
                        if nm:
                            names.append(str(nm))
                    elif isinstance(it, str):
                        names.append(it)
                if names:
                    bits.append(f"{list_k}={', '.join(names)}")
        for k, v in list(data.items())[:10]:
            if k in ("candidates", "sources", "objects", "transients"):
                continue
            if v is None or v == "":
                continue
            if isinstance(v, (str, int, float, bool)):
                s_val = str(v).strip()
                if s_val:
                    bits.append(f"{k}={s_val[:100]}")
            elif isinstance(v, dict) and "value" in v:
                bits.append(f"{k}={v['value']}")
        if not bits:
            continue
        summaries.append(
            {
                "circular_id": cid_int,
                "origin": origin,
                "summary": "; ".join(bits[:6])[:320],
            }
        )
    summaries.sort(key=lambda x: (x["circular_id"] is None, x["circular_id"] or 0))
    return summaries


def extract_gcn_event_facts(
    gcn_event: dict[str, Any],
    *,
    localizations: list[dict[str, Any]] | None = None,
    observation_plans: list[dict[str, Any]] | None = None,
    executed_observations: list[dict[str, Any]] | None = None,
    prior_circulars: dict[str, str] | list[dict[str, Any]] | None = None,
    extractions: list[dict[str, Any]] | None = None,
    candidates: list[dict[str, Any]] | None = None,
    candidate_status_counts: dict[str, int] | None = None,
    literature: list[dict[str, Any]] | None = None,
    include_curated_references: bool = True,
    circular_archetype: str = "auto",
    as_of: str | None = None,
) -> dict[str, Any]:
    """Compile verified multi-messenger trigger, localization, executed coverage, and candidate facts."""
    dateobs_raw = gcn_event.get("dateobs")
    dateobs = (
        dateobs_raw.isoformat()
        if isinstance(dateobs_raw, datetime)
        else str(dateobs_raw or "unknown")
    )
    aliases = [str(a) for a in (gcn_event.get("aliases") or []) if a]
    tags = sorted({str(t) for t in (gcn_event.get("tags") or []) if t})
    properties = (
        dict(gcn_event.get("properties") or {})
        if isinstance(gcn_event.get("properties"), dict)
        else {}
    )
    summary_text = (gcn_event.get("summary") or "").strip()

    # Normalize prior GCN circulars cited on this event (e.g. trigger notice, Bilby map, other teams).
    raw_circs = (
        prior_circulars if prior_circulars is not None else gcn_event.get("circulars")
    )
    circular_summaries: list[dict[str, Any]] = []
    if isinstance(raw_circs, dict):
        for cid_k, subj in raw_circs.items():
            try:
                cid_int = int(cid_k)
            except (TypeError, ValueError):
                continue
            circular_summaries.append(
                {"circular_id": cid_int, "subject": str(subj or "").strip()}
            )
    elif isinstance(raw_circs, list):
        for item in raw_circs:
            if not isinstance(item, dict):
                continue
            cid = item.get("circular_id") or item.get("circularId")
            try:
                cid_int = int(cid)
            except (TypeError, ValueError):
                continue
            circular_summaries.append(
                {
                    "circular_id": cid_int,
                    "subject": str(item.get("subject") or "").strip(),
                }
            )
    circular_summaries.sort(key=lambda c: c["circular_id"])
    raw_extractions = (
        extractions if extractions is not None else gcn_event.get("extractions")
    )
    extraction_summaries = _summarize_circular_extractions(raw_extractions)

    loc_summaries: list[dict[str, Any]] = []
    for loc in localizations or []:
        props = loc.get("properties") if isinstance(loc.get("properties"), dict) else {}
        loc_name = str(loc.get("localization_name") or "skymap")
        loc_summaries.append(
            {
                "id": loc.get("id"),
                "localization_name": loc_name,
                "point_localization": parse_point_localization(loc_name),
                "area_50_deg2": _finite(props.get("area_50") or loc.get("area_50")),
                "area_90_deg2": _finite(props.get("area_90") or loc.get("area_90")),
                "distmean_mpc": _finite(props.get("distmean") or loc.get("distmean")),
                "diststd_mpc": _finite(props.get("diststd") or loc.get("diststd")),
                "tags": list(loc.get("tags") or []),
            }
        )
    primary_loc_name = loc_summaries[0]["localization_name"] if loc_summaries else None
    primary_distmean = loc_summaries[0]["distmean_mpc"] if loc_summaries else None
    primary_diststd = loc_summaries[0]["diststd_mpc"] if loc_summaries else None

    exec_summaries: list[dict[str, Any]] = []
    for obs in (executed_observations or [])[:12]:
        if not isinstance(obs, dict):
            continue
        depths_raw = obs.get("median_depth_by_filter") or {}
        depths = {
            str(k): round(float(v), 2)
            for k, v in depths_raw.items()
            if _finite(v) is not None
        }
        exec_summaries.append(
            {
                "instrument": str(obs.get("instrument") or "unknown"),
                "start_utc": obs.get("start_utc"),
                "delay_hours": _finite(obs.get("delay_hours")),
                "probability": _finite(obs.get("probability")),
                "area_deg2": _finite(obs.get("area_deg2") or obs.get("area")),
                "n_observations": obs.get("n_observations"),
                "n_fields_multi_visit": obs.get("n_fields_multi_visit"),
                "exposure_s": _finite(obs.get("exposure_s")),
                "median_depth_by_filter": depths,
                "reported_to_treasuremap": bool(obs.get("reported_to_treasuremap")),
            }
        )

    plan_summaries: list[dict[str, Any]] = []
    for plan in (observation_plans or [])[:12]:
        stats = (
            plan.get("statistics") if isinstance(plan.get("statistics"), dict) else {}
        )
        plan_summaries.append(
            {
                "instrument": str(plan.get("instrument") or "unknown"),
                "status": str(plan.get("status") or "planned"),
                "probability": _finite(
                    stats.get("probability") or plan.get("probability")
                ),
                "area_deg2": _finite(stats.get("area") or plan.get("area")),
                "num_observations": plan.get("num_observations")
                or stats.get("num_observations"),
                "start_date": plan.get("start_date"),
                "end_date": plan.get("end_date"),
            }
        )

    cand_summaries: list[dict[str, Any]] = []
    status_counts: dict[str, int] = {
        "confirmed": 0,
        "ambiguous": 0,
        "pending": 0,
        "rejected": 0,
    }
    for cand in candidates or []:
        st = str(cand.get("status") or "pending").lower()
        status_counts[st] = status_counts.get(st, 0) + 1
        z_spec = _finite(cand.get("redshift"))
        z_phot = _finite(cand.get("host_photoz"))
        z_eff = z_spec if z_spec is not None else z_phot
        dl_mpc = _approx_dl_mpc(z_eff)
        dist_tension_sigma = None
        if (
            dl_mpc is not None
            and primary_distmean is not None
            and primary_diststd is not None
            and primary_diststd > 0.0
        ):
            dist_tension_sigma = round((dl_mpc - primary_distmean) / primary_diststd, 2)
        peak_mag = _finite(cand.get("peak_mag") or cand.get("mag"))
        implied_abs_mag = None
        if peak_mag is not None and dl_mpc is not None and dl_mpc > 0.0:
            import math

            mu = 5.0 * math.log10(dl_mpc * 1e6) - 5.0
            implied_abs_mag = round(peak_mag - mu, 2)

        pre_dets = cand.get("pre_trigger_detections")
        has_pre = bool(cand.get("has_pre_trigger_detection") or pre_dets)
        cand_ra = _finite(cand.get("ra"))
        cand_dec = _finite(cand.get("dec"))
        loc_offset = compute_localization_offset(primary_loc_name, cand_ra, cand_dec)

        cand_summaries.append(
            {
                "obj_id": str(cand.get("obj_id") or cand.get("id") or "unknown"),
                "tns_name": cand.get("tns_name"),
                "status": st,
                "ra": cand_ra,
                "dec": cand_dec,
                "mjd": _finite(cand.get("mjd")),
                "redshift": z_spec,
                "host_photoz": z_phot,
                "distance_mpc": round(dl_mpc, 1) if dl_mpc is not None else None,
                "distance_tension_sigma": dist_tension_sigma,
                "peak_mag": peak_mag,
                "magerr": _finite(cand.get("magerr")),
                "peak_filter": cand.get("peak_filter") or cand.get("filter"),
                "implied_abs_mag": implied_abs_mag,
                "classification": cand.get("classification"),
                "pre_trigger_detections": pre_dets,
                "has_pre_trigger_detection": has_pre,
                "localization_offset": loc_offset,
                "catalog_flags": list(cand.get("catalog_flags") or []),
                "spec_instrument": cand.get("spec_instrument"),
                "spec_line": cand.get("spec_line"),
                "explanation": (cand.get("explanation") or "").strip()[:240] or None,
                "notes": (cand.get("notes") or "").strip()[:240] or None,
            }
        )
    status_order = {"confirmed": 0, "ambiguous": 1, "pending": 2, "rejected": 3}
    cand_summaries.sort(key=lambda c: (status_order.get(c["status"], 4), c["obj_id"]))
    if candidate_status_counts is not None:
        status_counts = {**dict.fromkeys(status_counts, 0), **candidate_status_counts}
    n_candidates = sum(status_counts.values())

    archetype = _infer_circular_archetype(
        circular_archetype, aliases=aliases, tags=tags, candidates=cand_summaries
    )

    lit_summaries: list[dict[str, Any]] = []
    for paper in (literature or [])[:10]:
        title = (paper.get("title") or "").strip()
        if not title:
            continue
        lit_summaries.append(
            {
                "title": title[:260],
                "year": paper.get("year"),
                "arxiv_id": paper.get("arxiv_id"),
                "bibcode": paper.get("bibcode"),
                "valency_id": paper.get("valency_id"),
                "url": paper.get("url") or paper.get("valency_url"),
                "authors": list(paper.get("authors") or [])[:4],
                "abstract": (paper.get("abstract") or "").strip()[:280] or None,
            }
        )

    event_name = gcn_event_name(aliases, tags=tags, circulars=circular_summaries)
    if event_name:
        event_label = gcn_event_label(event_name)
        lines = [f"GCN Event: {event_label} at {dateobs} UTC (archetype: {archetype})"]
    else:
        tag_set = {t.lower() for t in tags}
        if archetype == "icecube":
            kind = "IceCube neutrino alert"
        elif tag_set & {"gw", "bns", "nsbh", "bbh", "lvc", "lvk"}:
            kind = "LIGO/Virgo/KAGRA alert"
        elif "grb" in tag_set:
            kind = "GRB trigger"
        else:
            kind = "GCN trigger"
        event_label = f"{kind} of {dateobs} UTC"
        lines = [f"GCN Event: {event_label} (archetype: {archetype})"]
    primary_alias = event_name or event_label
    if aliases:
        lines.append(f"Aliases: {', '.join(aliases)}")
    if tags:
        lines.append(f"Event Tags: {', '.join(tags[:12])}")
    if properties:
        prop_bits = [
            f"{k}={v}"
            for k, v in list(properties.items())[:12]
            if v is not None and not isinstance(v, (dict, list))
        ]
        if prop_bits:
            lines.append("Trigger Properties: " + ", ".join(prop_bits))
    if circular_summaries:
        lines.append(f"Prior GCN Circulars ({len(circular_summaries)}):")
        for c in circular_summaries[:12]:
            lines.append(f"  - GCN {c['circular_id']}: {c['subject']}")
    if extraction_summaries:
        lines.append(
            f"Parsed Circular Extractions from Other Teams ({len(extraction_summaries)}):"
        )
        for ex_c in extraction_summaries[:10]:
            cid_lbl = (
                f"GCN {ex_c['circular_id']}"
                if ex_c.get("circular_id") is not None
                else "Event extraction"
            )
            lines.append(f"  - {cid_lbl} [{ex_c['origin']}]: {ex_c['summary']}")
    if loc_summaries:
        lines.append(f"Localizations ({len(loc_summaries)}):")
        for loc in loc_summaries[:4]:
            bits = [loc["localization_name"]]
            pt = loc.get("point_localization")
            if pt:
                bits.append(
                    f"center=({pt['center_ra']:.5f}, {pt['center_dec']:+.5f}), "
                    f'r_err={pt["error_radius_arcsec"]:.2f}"'
                )
            if loc["area_50_deg2"] is not None:
                bits.append(f"50% area={loc['area_50_deg2']:.1f} deg^2")
            if loc["area_90_deg2"] is not None:
                bits.append(f"90% area={loc['area_90_deg2']:.1f} deg^2")
            if loc["distmean_mpc"] is not None:
                d_str = f"d_L={loc['distmean_mpc']:.0f}"
                if loc["diststd_mpc"] is not None:
                    d_str += f" +/- {loc['diststd_mpc']:.0f}"
                bits.append(d_str + " Mpc")
            lines.append("  - " + ", ".join(bits))
    if exec_summaries:
        lines.append(
            f"Executed Follow-up Observations ({len(exec_summaries)} instrument(s)):"
        )
        for ex in exec_summaries:
            bits = [ex["instrument"]]
            if ex.get("start_utc"):
                delay_txt = (
                    f" (+{ex['delay_hours']:.1f} hr)"
                    if ex.get("delay_hours") is not None
                    else ""
                )
                bits.append(f"start={ex['start_utc']}{delay_txt}")
            if ex.get("probability") is not None:
                bits.append(f"covered={ex['probability'] * 100:.1f}%")
            if ex.get("area_deg2") is not None:
                bits.append(f"area={ex['area_deg2']:.1f} deg^2")
            if ex.get("n_observations") is not None:
                bits.append(f"{ex['n_observations']} exposures")
            if ex.get("n_fields_multi_visit"):
                bits.append(f"{ex['n_fields_multi_visit']} fields >=2 visits")
            if ex.get("exposure_s") is not None:
                bits.append(f"exp={ex['exposure_s']:.0f}s")
            if ex.get("median_depth_by_filter"):
                d_bits = ", ".join(
                    f"{f}={m:.2f}"
                    for f, m in sorted(ex["median_depth_by_filter"].items())
                )
                bits.append(f"median depth: {d_bits}")
            lines.append("  - " + "; ".join(bits))
    if plan_summaries:
        lines.append(f"Planned Observation Plans ({len(plan_summaries)}):")
        for pl in plan_summaries[:8]:
            bits = [f"{pl['instrument']} ({pl['status']})"]
            if pl["probability"] is not None:
                bits.append(f"prob={pl['probability'] * 100:.1f}%")
            if pl["area_deg2"] is not None:
                bits.append(f"area={pl['area_deg2']:.1f} deg^2")
            if pl["num_observations"] is not None:
                bits.append(f"{pl['num_observations']} obs")
            lines.append("  - " + ", ".join(bits))
    lines.append(
        f"Crossmatched Optical Candidates: {n_candidates} total "
        f"({status_counts.get('confirmed', 0)} confirmed, "
        f"{status_counts.get('ambiguous', 0)} ambiguous, "
        f"{status_counts.get('pending', 0)} pending, "
        f"{status_counts.get('rejected', 0)} rejected)."
    )
    for cand in cand_summaries[:20]:
        bits = [f"{cand['obj_id']} [{cand['status']}]"]
        if cand.get("tns_name"):
            bits.append(f"({cand['tns_name']})")
        if cand.get("classification"):
            bits.append(f"class={cand['classification']}")
        if cand.get("redshift") is not None:
            bits.append(f"z_spec={cand['redshift']:.4f}")
        elif cand.get("host_photoz") is not None:
            bits.append(f"photo-z={cand['host_photoz']:.4f}")
        if cand.get("distance_mpc") is not None:
            t_txt = (
                f" ({cand['distance_tension_sigma']:+.1f} sigma vs LVK)"
                if cand.get("distance_tension_sigma") is not None
                else ""
            )
            bits.append(f"d_L={cand['distance_mpc']:.0f} Mpc{t_txt}")
        if cand.get("peak_mag") is not None:
            f_txt = f" ({cand['peak_filter']})" if cand.get("peak_filter") else ""
            m_txt = (
                f", M={cand['implied_abs_mag']:.1f}"
                if cand.get("implied_abs_mag") is not None
                else ""
            )
            bits.append(f"mag={cand['peak_mag']:.2f}{f_txt}{m_txt}")
        loc_off = cand.get("localization_offset")
        if loc_off:
            status_lbl = (
                "within error radius"
                if loc_off["within_error_radius"]
                else f'OUTSIDE error radius by {loc_off["excess_arcsec"]:.2f}"'
            )
            bits.append(
                f'offset={loc_off["separation_arcsec"]:.2f}" vs '
                f'r_err={loc_off["error_radius_arcsec"]:.2f}" ({status_lbl})'
            )
        if cand.get("has_pre_trigger_detection"):
            bits.append(f"PRE-TRIGGER FP: {cand['pre_trigger_detections']}")
        if cand.get("catalog_flags"):
            bits.append(f"flags={','.join(cand['catalog_flags'])}")
        if cand.get("explanation"):
            bits.append(f"reason: {cand['explanation']}")
        lines.append("  - " + " ".join(bits))
    if as_of:
        lines.append(
            f"Historical Replay Cutoff (as_of): {as_of} "
            "(records ingested after this UTC timestamp are excluded)."
        )
    if summary_text:
        lines.append(f"Existing Event Summary: {summary_text}")
    if include_curated_references:
        curated_refs = select_curated_references(
            {
                "dateobs": dateobs,
                "aliases": aliases,
                "tags": tags,
                "executed_observations": exec_summaries,
                "candidates": cand_summaries,
                "circular_archetype": archetype,
            }
        )
        lit_summaries = merge_literature_references(lit_summaries, curated_refs)
    if lit_summaries:
        ref_block = format_curated_reference_block(lit_summaries)
        if ref_block:
            lines.extend(ref_block.splitlines())

    return {
        "scope": "gcn_event",
        "dateobs": dateobs,
        "primary_alias": primary_alias,
        "event_name": event_name,
        "event_label": event_label,
        "aliases": aliases,
        "tags": tags,
        "circular_archetype": archetype,
        "properties": properties,
        "prior_circulars": circular_summaries,
        "circular_extractions": extraction_summaries,
        "localizations": loc_summaries,
        "executed_observations": exec_summaries,
        "observation_plans": plan_summaries,
        "candidates": cand_summaries,
        "n_candidates": n_candidates,
        "status_counts": status_counts,
        "literature": lit_summaries,
        "existing_summary": summary_text or None,
        "as_of": as_of,
        "facts_lines": lines,
        "facts_text": "\n".join(f"- {line}" for line in lines),
    }


def build_gcn_template_draft(
    facts: dict[str, Any], *, author_notes: str | None = None
) -> dict[str, Any]:
    """Build an O4 GW / IceCube-aware multi-messenger follow-up report from verified GCN facts."""
    alias = facts["primary_alias"]
    named = bool(facts.get("event_name"))
    ref = alias if named else f"the {alias}"
    dateobs = facts["dateobs"]
    archetype = facts.get("circular_archetype") or "discovery"
    n_cands = facts.get("n_candidates", len(facts.get("candidates") or []))
    counts = facts.get("status_counts") or {}
    locs = facts.get("localizations") or []
    exec_obs = facts.get("executed_observations") or []
    plans = facts.get("observation_plans") or []
    prior_circs = facts.get("prior_circulars") or []

    active_cands = [
        c for c in (facts.get("candidates") or []) if c.get("status") != "rejected"
    ]
    if counts:
        n_active = sum(n for st, n in counts.items() if st != "rejected")
        n_rejected = counts.get("rejected", 0)
    else:
        n_active = len(active_cands)
        n_rejected = len(facts.get("candidates") or []) - n_active

    inst_label = (
        exec_obs[0]["instrument"]
        if exec_obs
        else (plans[0]["instrument"] if plans else "Optical Follow-up")
    )
    prefix = facts.get("event_label") or alias
    if archetype == "spectroscopy":
        names = ", ".join(
            c.get("tns_name") or c["obj_id"]
            for c in (facts.get("candidates") or [])[:4]
        )
        title = (
            f"{prefix}: Spectroscopic Redshifts and Vetting of {names or 'Candidates'}"
        )
    elif archetype == "vetting":
        title = f"{prefix}: Continued {inst_label} Observations and Candidate Vetting"
    elif archetype == "icecube":
        title = (
            f"{prefix}: Candidate Transients from {inst_label}"
            if n_active
            else f"{prefix}: No Candidate Transients from {inst_label}"
        )
    else:
        title = (
            f"{prefix}: Candidates from {inst_label}"
            if n_active
            else f"{prefix}: {inst_label} Observations"
        )

    trig_gcn = f" (GCN {prior_circs[0]['circular_id']})" if prior_circs else ""
    loc_bit = ""
    if locs and locs[0].get("area_90_deg2") is not None:
        loc_bit = (
            f" The latest localization ({locs[0]['localization_name']}) spans a 90% "
            f"credible area of {locs[0]['area_90_deg2']:.1f} deg^2"
        )
        if locs[0].get("distmean_mpc") is not None:
            dist_txt = f"{locs[0]['distmean_mpc']:.0f}"
            if locs[0].get("diststd_mpc") is not None:
                dist_txt += f" +/- {locs[0]['diststd_mpc']:.0f}"
            loc_bit += f" at an estimated distance of {dist_txt} Mpc"
        loc_bit += "."

    if exec_obs:
        ex0 = exec_obs[0]
        cov_bits = []
        if ex0.get("start_utc"):
            d_txt = (
                f" (~{ex0['delay_hours']:.1f} hr after trigger)"
                if ex0.get("delay_hours") is not None
                else ""
            )
            cov_bits.append(f"beginning at {ex0['start_utc']} UTC{d_txt}")
        if ex0.get("probability") is not None:
            area_t = (
                f" ({ex0['area_deg2']:.1f} deg^2)"
                if ex0.get("area_deg2") is not None
                else ""
            )
            cov_bits.append(
                f"covering {ex0['probability'] * 100:.1f}%{area_t} of the localization"
            )
        if ex0.get("median_depth_by_filter"):
            depth_t = ", ".join(
                f"{f}={m:.1f}" for f, m in sorted(ex0["median_depth_by_filter"].items())
            )
            cov_bits.append(f"reaching median depths of {depth_t} mag")
        exec_sentence = (
            f"We observed the localization region of {ref}{trig_gcn} with "
            f"{ex0['instrument']}, " + ", ".join(cov_bits) + "."
            if cov_bits
            else f"We observed the localization region of {ref}{trig_gcn} with {ex0['instrument']}."
        )
    else:
        exec_sentence = (
            f"We report public optical follow-up and candidate vetting for "
            f"{ref}{trig_gcn}" + (f" (UTC {dateobs})." if named else ".")
        )

    abstract = (
        f"{exec_sentence}{loc_bit} "
        f"We summarize {n_cands} crossmatched optical candidate(s): "
        f"{n_active} active ({counts.get('confirmed', 0)} confirmed, "
        f"{counts.get('ambiguous', 0)} ambiguous, {counts.get('pending', 0)} pending) "
        f"and {n_rejected} rejected."
    )

    overview = [
        (f"Trigger {alias}" if named else "The trigger")
        + f"{trig_gcn} occurred at {dateobs} UTC."
        + (
            f" Recorded event tags: {', '.join(facts['tags'][:8])}."
            if facts.get("tags")
            else ""
        )
    ]
    if len(prior_circs) > 1:
        gcn_refs = ", ".join(f"GCN {c['circular_id']}" for c in prior_circs[:8])
        overview.append(f"Prior related circulars: {gcn_refs}.")
    if facts.get("existing_summary"):
        overview.append(facts["existing_summary"])

    followup = []
    if exec_obs:
        for ex in exec_obs:
            bits = [f"{ex['instrument']}"]
            if ex.get("n_observations") is not None:
                bits.append(f"{ex['n_observations']} executed exposures")
            if ex.get("exposure_s") is not None:
                bits.append(f"{ex['exposure_s']:.0f}s exposure time")
            if ex.get("n_fields_multi_visit"):
                bits.append(f"{ex['n_fields_multi_visit']} fields observed >=2 times")
            if ex.get("median_depth_by_filter"):
                bits.append(
                    "median depths "
                    + ", ".join(
                        f"{f}={m:.2f} mag"
                        for f, m in sorted(ex["median_depth_by_filter"].items())
                    )
                )
            followup.append("; ".join(bits) + ".")
    elif plans:
        insts = sorted({p["instrument"] for p in plans if p.get("instrument")})
        followup.append(
            f"Planned follow-up campaigns were coordinated across {', '.join(insts)} "
            f"comprising {len(plans)} observation plan(s) (executed coverage not yet ingested)."
        )
    else:
        followup.append(
            "No executed observation coverage statistics have been ingested for this event yet."
        )

    cand_lines = []
    if n_active:
        shown = active_cands[:6]
        names = ", ".join(c.get("tns_name") or c["obj_id"] for c in shown)
        if n_active > len(shown):
            names = f"including {names}"
        cand_lines.append(
            f"{n_active} active optical counterpart candidate(s) remain inside the "
            f"localization region ({names})."
        )
    else:
        cand_lines.append(
            "No viable new optical counterpart candidates remain after alert filtering and forced-photometry vetting."
        )
    if n_rejected:
        cand_lines.append(
            f"{n_rejected} candidate(s) were disfavored based on pre-trigger forced photometry, "
            f"host/spectroscopic distance tension against the localization, or catalog crossmatches."
        )
    if author_notes and author_notes.strip():
        cand_lines.append(author_notes.strip())

    conclusions = (
        "Continued photometric and spectroscopic follow-up of remaining active candidates "
        "is encouraged to establish or rule out an electromagnetic counterpart."
        if n_active
        else "Based on our executed coverage and vetting, we disfavor the listed rejected candidates as counterparts."
    )

    keywords = ["multi-messenger astronomy", "GCN follow-up"]
    keywords += [alias, archetype] if named else [archetype]
    for tag in (facts.get("tags") or [])[:3]:
        if tag not in keywords:
            keywords.append(tag)

    return {
        "title": title,
        "abstract": abstract,
        "sections": {
            "event_overview": " ".join(overview),
            "localization_and_followup": " ".join(followup),
            "counterpart_candidates": " ".join(cand_lines),
            "conclusions_and_followup": conclusions,
        },
        "keywords": keywords[:6],
        "version_notes": f"Initial GCN {archetype} report for {alias} exported from SkyPortal.",
        "draft_mode": "template",
        "assistant_model": None,
        "machine_contribution": {
            "used_ai": False,
            "statement": "No AI tools were used to write this draft (generated from structured SkyPortal templates).",
            "tools": [],
        },
    }
