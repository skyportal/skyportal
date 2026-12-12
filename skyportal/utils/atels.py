"""The Astronomer's Telegram (ATel) context extraction, drafting, and formatting utilities.

Standalone channel-neutral module implementing official ATel policies
(https://www.astronomerstelegram.org/?inform and /?printform):

- Normalizes ATel references (``17123``, ``ATel #17123``, ``2025ATel17123....1A``,
  or ``https://www.astronomerstelegram.org/?read=17123``) and extracts prior ATel
  mentions from source comments, annotations, and summaries.
- Infers official ATel Wavebands and Objects (Subjects) checklists from verified
  SkyPortal photometry, spectroscopy, classifications, and GCN event tags.
- Formats authors as ``F. Last (Affiliation)``, dates in fractional-day UT
  (e.g. ``2025 Dec 5.99 UT``), and clean HTML prose strictly within ATel's
  4000-character limit without forbidden HTML tags (``APPLET``, ``FRAME``,
  ``HR``, ``IMG``, ``META``) or Markdown paper headings.
- Applies ATel's auto-linking syntax (``ATel #NNNNN``, ``GCN #NNNNN``,
  ``IAUC #NNNN``, ``CBET #NNNN``, and ``ATYYYYxxx``) so posted telegrams connect
  automatically to ATel's Related/Recently graph.
- Uses guided copy/paste submission to ``https://www.astronomerstelegram.org/?printform``
  (which requires an approved ATel credential and interactive reCAPTCHA) paired
  with post-submission recording in SkyPortal.
"""

from __future__ import annotations

import html
import math
import re
from datetime import UTC, datetime
from typing import Any

from .publication_text import normalize_ascii_typography

ATEL_BASE_URL = "https://www.astronomerstelegram.org"
ATEL_POST_URL = f"{ATEL_BASE_URL}/?printform"
ATEL_MAX_CHARS = 4000

ATEL_WAVEBANDS: tuple[str, ...] = (
    "Radio",
    "Millimeter",
    "Sub-Millimeter",
    "Far-Infra-Red",
    "Infra-Red",
    "Optical",
    "Ultra-Violet",
    "X-ray",
    "Gamma Ray",
    ">GeV",
    "TeV",
    "VHE",
    "UHE",
    "Neutrinos",
)

ATEL_SUBJECTS: tuple[str, ...] = (
    "A Comment",
    "AGN",
    "Asteroid",
    "Binary",
    "Black Hole",
    "Blazar",
    "Cataclysmic Variable",
    "Comet",
    "Cosmic Rays",
    "Exoplanet",
    "Fast Radio Burst",
    "Gamma-Ray Burst",
    "Globular Cluster",
    "Gravitational Lensing",
    "Gravitational Waves",
    "Magnetar",
    "Microlensing Event",
    "Neutron Star",
    "Nova",
    "Pulsar",
    "Quasar",
    "Request for Observations",
    "Soft Gamma-ray Repeater",
    "Solar System Object",
    "Star",
    "Supernova Remnant",
    "Supernovae",
    "Tidal Disruption Event",
    "Transient",
    "Variables",
    "Young Stellar Object",
)

ATEL_DISALLOWED_HTML_TAGS: tuple[str, ...] = (
    "applet",
    "frame",
    "hr",
    "img",
    "meta",
    "script",
    "style",
)

_ATEL_ID_RE = re.compile(r"\bATels?\s*#?\s*(\d{3,6})\b", re.IGNORECASE)
_ATEL_URL_RE = re.compile(r"astronomerstelegram\.org/\?read=(\d{3,6})\b", re.IGNORECASE)
_ATEL_BIBCODE_RE = re.compile(r"\b(?:19|20)\d{2}ATel(\d{3,6})\.{4}1[A-Z]\b")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_MD_HEADING_RE = re.compile(r"^\s*#{1,6}\s+")
_AUTOLINK_REF_RE = re.compile(
    r"\b(ATel|GCN|IAUC|CBET)(?:\s+Circular)?\s+(?!#)(\d{3,6})\b",
    re.IGNORECASE,
)
_DISALLOWED_TAG_RE = re.compile(
    r"</?(?:" + "|".join(ATEL_DISALLOWED_HTML_TAGS) + r")\b[^>]*>",
    re.IGNORECASE,
)
_MONTH_ABBR = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def _finite(val: Any) -> float | None:
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _ra_dec_to_sexagesimal(ra_deg: float, dec_deg: float) -> tuple[str, str]:
    ra_h = (ra_deg % 360.0) / 15.0
    rh = int(ra_h)
    rm = int((ra_h - rh) * 60.0)
    rs = ((ra_h - rh) * 60.0 - rm) * 60.0
    if rs >= 59.995:
        rs = 0.0
        rm += 1
        if rm >= 60:
            rm = 0
            rh = (rh + 1) % 24
    sign = "-" if dec_deg < 0 else "+"
    dec_abs = abs(dec_deg)
    dd = int(dec_abs)
    dm = int((dec_abs - dd) * 60.0)
    ds = ((dec_abs - dd) * 60.0 - dm) * 60.0
    if ds >= 59.95:
        ds = 0.0
        dm += 1
        if dm >= 60:
            dm = 0
            dd += 1
    return f"{rh:02d}:{rm:02d}:{rs:05.2f}", f"{sign}{dd:02d}:{dm:02d}:{ds:04.1f}"


def mjd_to_atel_fractional_ut(mjd: float | None) -> str | None:
    """Format an MJD as ATel's standard fractional-day UT string (e.g. '2025 Dec 5.99 UT')."""
    val = _finite(mjd)
    if val is None:
        return None
    unix_ts = (val - 40587.0) * 86400.0
    try:
        dt = datetime.fromtimestamp(unix_ts, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None
    frac_day = (
        dt.day
        + (dt.hour * 3600.0 + dt.minute * 60.0 + dt.second + dt.microsecond / 1e6)
        / 86400.0
    )
    return f"{dt.year} {_MONTH_ABBR[dt.month - 1]} {frac_day:.2f} UT"


def iso_to_atel_fractional_ut(iso_str: str | None) -> str | None:
    """Convert an ISO 8601 UTC timestamp to ATel's fractional-day UT format."""
    raw = str(iso_str or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        else:
            dt = dt.astimezone(UTC)
    except ValueError:
        return None
    frac_day = (
        dt.day
        + (dt.hour * 3600.0 + dt.minute * 60.0 + dt.second + dt.microsecond / 1e6)
        / 86400.0
    )
    return f"{dt.year} {_MONTH_ABBR[dt.month - 1]} {frac_day:.2f} UT"


def parse_atel_ref(ref: str) -> dict[str, Any]:
    """Parse an ATel number, label, ADS bibcode, or astronomerstelegram.org URL.

    Accepts ``"17123"``, ``"#17123"``, ``"ATel #17123"``, ``"ATel 17123"``,
    ``"2025ATel17123....1C"``, or ``"https://www.astronomerstelegram.org/?read=17123"``.
    """
    raw = str(ref or "").strip()
    if not raw:
        raise ValueError("ATel reference cannot be empty.")

    atel_num: int | None = None
    m_bare = re.fullmatch(r"#?(\d{1,6})", raw)
    if m_bare:
        atel_num = int(m_bare.group(1))
    if atel_num is None:
        for regex in (_ATEL_URL_RE, _ATEL_ID_RE, _ATEL_BIBCODE_RE):
            m = regex.search(raw)
            if m:
                atel_num = int(m.group(1))
                break
    if atel_num is None or atel_num <= 0:
        raise ValueError(
            "Invalid ATel reference. Provide a number like '17123', 'ATel #17123', "
            "or an astronomerstelegram.org/?read=... URL."
        )
    return {
        "atel_id": atel_num,
        "atel_label": f"ATel #{atel_num}",
        "url": f"{ATEL_BASE_URL}/?read={atel_num}",
    }


def _extract_atel_refs_from_text(
    text: str, *, source_label: str
) -> list[dict[str, Any]]:
    if not text:
        return []
    found_ids: list[int] = []
    for regex in (_ATEL_URL_RE, _ATEL_ID_RE, _ATEL_BIBCODE_RE):
        for m in regex.finditer(text):
            num = int(m.group(1))
            if num > 0 and num not in found_ids:
                found_ids.append(num)
    snippet = re.sub(r"\s+", " ", text).strip()[:220]
    return [
        {
            "atel_id": num,
            "atel_label": f"ATel #{num}",
            "url": f"{ATEL_BASE_URL}/?read={num}",
            "source": source_label,
            "snippet": snippet,
        }
        for num in found_ids
    ]


def extract_atel_context(
    source: dict[str, Any],
    *,
    comments: list[dict[str, Any]] | None = None,
    annotations: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Extract existing ATel references from source summary, comments, and annotations."""
    by_id: dict[int, dict[str, Any]] = {}

    def _merge(items: list[dict[str, Any]]) -> None:
        for item in items:
            num = item["atel_id"]
            if num not in by_id:
                by_id[num] = item

    summary = str(source.get("summary") or "").strip()
    if summary:
        _merge(_extract_atel_refs_from_text(summary, source_label="summary"))

    for cmt in comments or []:
        text = str(cmt.get("text") or "").strip()
        if text:
            _merge(
                _extract_atel_refs_from_text(
                    text, source_label=str(cmt.get("origin") or "comment")
                )
            )

    for ann in annotations or []:
        data = ann.get("data")
        if not isinstance(data, dict):
            continue
        origin = str(ann.get("origin") or "annotation")
        for val in data.values():
            if isinstance(val, str) and (
                "atel" in val.lower() or "astronomerstelegram" in val.lower()
            ):
                _merge(_extract_atel_refs_from_text(val, source_label=origin))

    return [by_id[k] for k in sorted(by_id)]


def infer_atel_wavebands(facts: dict[str, Any]) -> list[str]:
    """Infer official ATel waveband checkboxes from verified source or GCN facts."""
    chosen: list[str] = []

    def _add(band: str) -> None:
        if band in ATEL_WAVEBANDS and band not in chosen:
            chosen.append(band)

    # Photometry bands
    for b in facts.get("bands") or []:
        filt = str(b.get("filter") or "").lower()
        if any(tok in filt for tok in ("uvw", "uv", "fuv", "nuv")):
            _add("Ultra-Violet")
        elif any(tok in filt for tok in ("j", "h", "k", "ks", "w1", "w2", "nir", "ir")):
            _add("Infra-Red")
        else:
            _add("Optical")

    if facts.get("spectroscopy"):
        _add("Optical")

    mw = facts.get("multiwavelength") or {}
    if mw.get("has_radio") or mw.get("radio_bands"):
        for rb in mw.get("radio_bands") or []:
            ghz = _finite(rb.get("freq_ghz"))
            if ghz is not None and ghz >= 300.0:
                _add("Sub-Millimeter")
            elif ghz is not None and ghz >= 30.0:
                _add("Millimeter")
            else:
                _add("Radio")
        if not any(b in chosen for b in ("Radio", "Millimeter", "Sub-Millimeter")):
            _add("Radio")
    if mw.get("has_xray") or mw.get("xray_bands"):
        _add("X-ray")

    # GCN event tags / executed observations
    tags_lower = {str(t).lower() for t in (facts.get("tags") or [])}
    for ev in facts.get("gcn_events") or []:
        tags_lower.update(str(t).lower() for t in (ev.get("tags") or []))
    if any(t in tags_lower for t in ("icecube", "neutrino")):
        _add("Neutrinos")
    if any(t in tags_lower for t in ("grb", "fermi", "gbm", "bat", "swift")):
        _add("Gamma Ray")
    if any(t in tags_lower for t in ("xrt", "xray", "x-ray", "ep", "einstein probe")):
        _add("X-ray")
    if facts.get("executed_observations") or facts.get("candidates"):
        _add("Optical")

    if not chosen:
        _add("Optical")
    return chosen


def infer_atel_subjects(facts: dict[str, Any]) -> list[str]:
    """Infer official ATel Object/Subject checkboxes from verified facts."""
    chosen: list[str] = []

    def _add(subj: str) -> None:
        if subj in ATEL_SUBJECTS and subj not in chosen:
            chosen.append(subj)

    cls_text = " ".join(
        str(c.get("classification") or "").lower()
        for c in (facts.get("classifications") or [])
    )
    tags_lower = {str(t).lower() for t in (facts.get("tags") or [])}
    for ev in facts.get("gcn_events") or []:
        tags_lower.update(str(t).lower() for t in (ev.get("tags") or []))
    for cand in facts.get("candidates") or []:
        if cand.get("classification"):
            cls_text += " " + str(cand["classification"]).lower()

    if any(
        tok in cls_text for tok in ("sn ", "supernova", "ia", "ib", "ic", "ii", "slsn")
    ):
        _add("Supernovae")
    if "tde" in cls_text or "tidal" in cls_text:
        _add("Tidal Disruption Event")
    if "grb" in cls_text or "afterglow" in cls_text or "grb" in tags_lower:
        _add("Gamma-Ray Burst")
    if any(
        t in tags_lower
        for t in ("gw", "lvk", "ligo", "virgo", "kagra", "bns", "nsbh", "bbh")
    ):
        _add("Gravitational Waves")
    if any(tok in cls_text for tok in ("cv", "cataclysmic", "dwarf nova")):
        _add("Cataclysmic Variable")
    if (
        "nova" in cls_text
        and "supernova" not in cls_text
        and "dwarf nova" not in cls_text
    ):
        _add("Nova")
    if "blazar" in cls_text:
        _add("Blazar")
    elif "agn" in cls_text or "quasar" in cls_text or "qso" in cls_text:
        _add("AGN")
    if "frb" in cls_text or "fast radio burst" in cls_text:
        _add("Fast Radio Burst")
    if "magnetar" in cls_text:
        _add("Magnetar")
    if "microlens" in cls_text:
        _add("Microlensing Event")
    if "varstar" in cls_text or "variable" in cls_text:
        _add("Variables")

    _add("Transient")
    return chosen


def format_atel_authors(authors: list[dict[str, Any]] | None) -> str:
    """Format authors in ATel style: ``I. Newton (Cambridge), M. Planck (MPA)``."""
    parts: list[str] = []
    for a in authors or []:
        if not isinstance(a, dict):
            continue
        name = str(a.get("appears_as") or a.get("name") or "").strip()
        if not name:
            given = str(a.get("given_names") or "").strip()
            family = str(a.get("family_name") or "").strip()
            name = " ".join(p for p in (given, family) if p).strip()
        if not name:
            continue
        affil = str(a.get("affiliation") or "").strip()
        parts.append(f"{name} ({affil})" if affil else name)
    return ", ".join(parts)


def _apply_atel_autolinks(text: str) -> str:
    """Ensure ATel, GCN, IAUC, and CBET references carry the '#' required by ATel auto-linking."""

    def _repl(match: re.Match[str]) -> str:
        prefix_raw = match.group(1)
        upper = prefix_raw.upper()
        prefix = "ATel" if upper == "ATEL" else upper
        return f"{prefix} #{match.group(2)}"

    return _AUTOLINK_REF_RE.sub(_repl, text)


def _paragraph_to_atel_html(paragraph: str) -> str:
    """Convert one prose paragraph into safe ATel HTML with auto-linked references."""
    cleaned = _MD_HEADING_RE.sub("", paragraph).strip()
    cleaned = _DISALLOWED_TAG_RE.sub("", cleaned)
    cleaned = _apply_atel_autolinks(cleaned)

    # Preserve Markdown [label](url) links as safe <a href="...">label</a> tags.
    placeholders: list[tuple[str, str]] = []

    def _stash_link(m: re.Match[str]) -> str:
        token = f"__ATEL_LINK_{len(placeholders)}__"
        label = html.escape(m.group(1).strip(), quote=False)
        href = html.escape(m.group(2).strip(), quote=True)
        placeholders.append((token, f'<a href="{href}">{label}</a>'))
        return token

    stashed = _MD_LINK_RE.sub(_stash_link, cleaned)
    # Strip markdown bold/italic markers rather than leaking literal **asterisks**.
    stashed = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", stashed)
    escaped = html.escape(stashed, quote=False)
    for token, anchor in placeholders:
        escaped = escaped.replace(token, anchor)
    escaped = re.sub(r"\s+", " ", escaped).strip()
    return f"<p>{escaped}</p>" if escaped else ""


def build_atel_template_draft(
    facts: dict[str, Any],
    *,
    author_notes: str | None = None,
) -> dict[str, Any]:
    """Build a concise, quantitative ATel draft (< 4000 chars) for a source or GCN event."""
    if facts.get("scope") == "gcn_event":
        event_lbl = (
            facts.get("event_label")
            or facts.get("event_name")
            or facts.get("dateobs")
            or "GCN trigger"
        )
        t0_ut = iso_to_atel_fractional_ut(facts.get("dateobs")) or str(
            facts.get("dateobs") or ""
        )
        exec_obs = facts.get("executed_observations") or []
        inst_names = [e["instrument"] for e in exec_obs if e.get("instrument")]
        inst_lbl = "/".join(inst_names[:2]) if inst_names else "Optical"
        active_cands = [
            c
            for c in (facts.get("candidates") or [])
            if str(c.get("status") or "").lower() != "rejected"
        ]
        if active_cands:
            c0 = active_cands[0]
            c_name = c0.get("tns_name") or c0.get("obj_id")
            title = f"{inst_lbl} Optical Follow-up of {event_lbl}: Candidate Counterpart {c_name}"
        else:
            title = f"{inst_lbl} Optical Follow-up Observations of {event_lbl}"

        p1 = (
            f"We report optical follow-up observations of {event_lbl} "
            f"(trigger time {t0_ut})."
        )
        if exec_obs:
            ex = exec_obs[0]
            cov_bits: list[str] = []
            if ex.get("probability") is not None:
                cov_bits.append(f"{ex['probability'] * 100:.1f}% of the localization")
            if ex.get("area_deg2") is not None:
                cov_bits.append(f"{ex['area_deg2']:.1f} deg^2")
            if ex.get("median_depth_by_filter"):
                depth_str = ", ".join(
                    f"{f} = {m:.2f} mag"
                    for f, m in sorted(ex["median_depth_by_filter"].items())
                )
                cov_bits.append(f"median 5-sigma depth {depth_str} (AB)")
            if cov_bits:
                p1 += (
                    f" Using {ex['instrument']}, we covered "
                    + ", ".join(cov_bits)
                    + "."
                )

        p2_bits: list[str] = []
        for cand in active_cands[:5]:
            cname = cand.get("tns_name") or cand.get("obj_id")
            cbits = [
                f"{cname} ({cand.get('obj_id')})"
                if cand.get("tns_name")
                else str(cname)
            ]
            ra_v, dec_v = _finite(cand.get("ra")), _finite(cand.get("dec"))
            if ra_v is not None and dec_v is not None:
                ra_s, dec_s = _ra_dec_to_sexagesimal(ra_v, dec_v)
                cbits.append(f"at J2000 {ra_s} {dec_s}")
            if cand.get("peak_mag") is not None:
                f_str = f" in {cand['peak_filter']}" if cand.get("peak_filter") else ""
                cbits.append(f"peak {cand['peak_mag']:.2f} mag{f_str}")
            if cand.get("classification"):
                cbits.append(f"classified as {cand['classification']}")
            if cand.get("redshift") is not None:
                cbits.append(f"z = {cand['redshift']:.4f}")
            loc_off = cand.get("localization_offset")
            if isinstance(loc_off, dict):
                pos_txt = "within" if loc_off.get("within_error_radius") else "outside"
                cbits.append(
                    f'offset {loc_off["separation_arcsec"]:.2f}" '
                    f'({pos_txt} r_err = {loc_off["error_radius_arcsec"]:.2f}")'
                )
            p2_bits.append(", ".join(cbits))
        if p2_bits:
            p2 = "Candidate optical counterpart(s): " + "; ".join(p2_bits) + "."
        else:
            p2 = "No viable unrejected optical counterpart candidates were identified in the observations reported here."

        prior_circs = facts.get("prior_circulars") or []
        cids = ", ".join(f"GCN #{c['circular_id']}" for c in prior_circs[:4])
        p3 = (
            f"Related circulars: {cids}."
            if prior_circs
            else "No prior GCN Circulars were recorded on this trigger."
        )
        p4 = "Further photometric and spectroscopic follow-up is encouraged."
        if author_notes and author_notes.strip():
            p4 += f" {author_notes.strip()}"

        return {
            "title": title,
            "abstract": p1,
            "sections": {
                "event_overview": p1,
                "localization_and_followup": p2,
                "counterpart_candidates": p3,
                "conclusions_and_followup": p4,
            },
            "keywords": list(facts.get("tags") or ["Optical", "Transient"])[:6],
            "version_notes": "Initial Astronomer's Telegram template draft.",
            "draft_mode": "template",
            "assistant_model": None,
            "machine_contribution": {
                "used_ai": False,
                "statement": "Template Astronomer's Telegram generated deterministically from SkyPortal facts.",
                "tools": [],
            },
        }

    # Single-source ATel template
    obj_id = str(facts.get("obj_id") or "unknown")
    tns_name = str(facts.get("tns_name") or "").strip()
    tns_compact = re.sub(r"\s+", "", tns_name) if tns_name else ""
    primary_name = f"{tns_compact} ({obj_id})" if tns_compact else obj_id
    instruments = facts.get("instruments") or []
    inst_lbl = instruments[0] if instruments else "Optical"

    cls_list = facts.get("classifications") or []
    top_cls = cls_list[0]["classification"] if cls_list else None
    if top_cls:
        title = (
            f"{inst_lbl} Observations and Classification of {primary_name} as {top_cls}"
        )
    else:
        title = f"{inst_lbl} Discovery and Follow-up Observations of {primary_name}"

    p1_bits: list[str] = []
    first_det = facts.get("first_detection")
    ra_v, dec_v = _finite(facts.get("ra")), _finite(facts.get("dec"))
    coord_txt = ""
    if ra_v is not None and dec_v is not None:
        ra_s, dec_s = _ra_dec_to_sexagesimal(ra_v, dec_v)
        coord_txt = f" at J2000 RA = {ra_s}, Dec = {dec_s} ({ra_v:.5f}, {dec_v:+.5f})"
    if first_det:
        ut_str = mjd_to_atel_fractional_ut(first_det.get("mjd")) or str(
            first_det.get("utc") or ""
        )
        p1_bits.append(
            f"We report {inst_lbl} observations of the transient {primary_name}{coord_txt}, "
            f"first detected on {ut_str} (MJD {first_det['mjd']:.4f}) at "
            f"{first_det.get('filter', 'optical')} = {first_det['mag']:.2f} mag (AB)."
        )
    else:
        p1_bits.append(
            f"We report observations of the transient {primary_name}{coord_txt}."
        )

    last_nondet = facts.get("last_nondetection")
    if last_nondet:
        nd_ut = (
            mjd_to_atel_fractional_ut(last_nondet.get("mjd"))
            or f"MJD {last_nondet['mjd']:.4f}"
        )
        p1_bits.append(
            f"The last pre-detection upper limit was {last_nondet.get('filter', 'optical')} > "
            f"{last_nondet['limiting_mag']:.2f} mag on {nd_ut}."
        )
    p1 = " ".join(p1_bits)

    p2_bits: list[str] = []
    bands = facts.get("bands") or []
    if bands:
        b_strs = [
            f"{b['filter']} peak = {b['peak_mag']:.2f} mag ({b['n_detections']} det)"
            for b in bands[:4]
        ]
        p2_bits.append("Photometry summary (AB): " + "; ".join(b_strs) + ".")
    z_val = _finite(facts.get("redshift"))
    if top_cls or z_val is not None:
        cz_bits = []
        if top_cls:
            cz_bits.append(f"classification {top_cls}")
        if z_val is not None:
            cz_bits.append(f"spectroscopic redshift z = {z_val:.4f}")
        p2_bits.append("Recorded " + " with ".join(cz_bits) + ".")
    specs = facts.get("spectroscopy") or []
    if specs:
        sp = specs[0]
        sp_ut = iso_to_atel_fractional_ut(sp.get("observed_at")) or str(
            sp.get("observed_at") or ""
        )
        p2_bits.append(
            f"Spectroscopy was obtained with {sp.get('telescope', '')}/{sp.get('instrument', 'spectrograph')} "
            f"on {sp_ut}."
        )
    loc_offsets = facts.get("localization_offsets") or []
    if loc_offsets:
        lo = loc_offsets[0]
        pos_txt = "within" if lo.get("within_error_radius") else "outside"
        p2_bits.append(
            f'The source is offset by {lo["separation_arcsec"]:.2f}" from GCN localization '
            f'{lo["localization_name"]} ({pos_txt} the {lo["error_radius_arcsec"]:.2f}" error radius).'
        )
    p2 = " ".join(p2_bits) or "Additional follow-up observations are ongoing."

    ref_bits: list[str] = []
    prior_atels = facts.get("prior_atels") or []
    if prior_atels:
        ref_bits.append(", ".join(f"ATel #{a['atel_id']}" for a in prior_atels[:4]))
    prior_gcns = facts.get("prior_gcn_circulars") or []
    if prior_gcns:
        ref_bits.append(", ".join(f"GCN #{c['circular_id']}" for c in prior_gcns[:4]))
    p3 = (
        f"Related reports: {'; '.join(ref_bits)}."
        if ref_bits
        else f"Coordinates and photometry are reported for {primary_name}."
    )
    p4 = "Further multi-wavelength and spectroscopic follow-up is encouraged."
    if author_notes and author_notes.strip():
        p4 += f" {author_notes.strip()}"

    return {
        "title": title,
        "abstract": p1,
        "sections": {
            "discovery_and_observations": p1,
            "photometry_and_spectroscopy": p2,
            "interpretation": p3,
            "followup_recommendations": p4,
        },
        "keywords": [k for k in (top_cls, inst_lbl, "Transient") if k],
        "version_notes": "Initial Astronomer's Telegram template draft.",
        "draft_mode": "template",
        "assistant_model": None,
        "machine_contribution": {
            "used_ai": False,
            "statement": "Template Astronomer's Telegram generated deterministically from SkyPortal facts.",
            "tools": [],
        },
    }


def format_atel(
    draft: dict[str, Any],
    facts: dict[str, Any],
    *,
    authors: list[dict[str, Any]] | None = None,
    email: str | None = None,
    wavebands: list[str] | None = None,
    subjects: list[str] | None = None,
    optional_link_url: str | None = None,
    optional_link_title: str | None = None,
) -> dict[str, Any]:
    """Format a reviewed draft into ATel ?printform fields (HTML < 4000 chars, auto-links, tags)."""
    title = str(draft.get("title") or "").strip()
    if not title:
        name = (
            facts.get("tns_name")
            or facts.get("obj_id")
            or facts.get("event_label")
            or "Optical Transient"
        )
        title = f"Optical Follow-up Observations of {name}"

    raw_paragraphs: list[str] = []
    seen_norm: set[str] = set()

    def _add_block(text: str) -> None:
        for para in re.split(r"\n\s*\n", (text or "").strip()):
            p = para.strip()
            if not p:
                continue
            norm = re.sub(r"\s+", " ", p).lower()
            if norm in seen_norm:
                continue
            seen_norm.add(norm)
            raw_paragraphs.append(p)

    _add_block(str(draft.get("abstract") or ""))
    sections = draft.get("sections") or {}
    if isinstance(sections, dict):
        for val in sections.values():
            if isinstance(val, str) and val.strip():
                _add_block(val)
    if not raw_paragraphs and isinstance(draft.get("body"), str):
        _add_block(draft["body"])

    html_paragraphs = [hp for p in raw_paragraphs if (hp := _paragraph_to_atel_html(p))]
    title = normalize_ascii_typography(title)
    body_html = normalize_ascii_typography("\n\n".join(html_paragraphs))
    body_plain = normalize_ascii_typography(
        "\n\n".join(_apply_atel_autolinks(p) for p in raw_paragraphs)
    )

    resolved_wavebands = [
        wb for wb in (wavebands or []) if wb in ATEL_WAVEBANDS
    ] or infer_atel_wavebands(facts)
    resolved_subjects = [
        s for s in (subjects or []) if s in ATEL_SUBJECTS
    ] or infer_atel_subjects(facts)

    authors_str = format_atel_authors(authors)
    resolved_email = (email or "").strip()
    if not resolved_email:
        for a in authors or []:
            if isinstance(a, dict) and a.get("email"):
                resolved_email = str(a["email"]).strip()
                break

    link_url = (
        (optional_link_url or "").strip()
        or str(facts.get("public_page_url") or "").strip()
        or None
    )
    link_title = (optional_link_title or "").strip() or (
        f"SkyPortal Public Source Page for {facts.get('tns_name') or facts.get('obj_id')}"
        if link_url and facts.get("obj_id")
        else None
    )

    char_count = len(body_html)
    within_char_limit = char_count < ATEL_MAX_CHARS

    copy_lines = [
        f"Title: {title}",
        f"Authors: {authors_str}" if authors_str else None,
        f"Email: {resolved_email}" if resolved_email else None,
        f"Wavebands: {', '.join(resolved_wavebands)}",
        f"Objects / Subjects: {', '.join(resolved_subjects)}",
        f"Optional Link URL: {link_url}" if link_url else None,
        f"Optional Link Title: {link_title}" if link_title else None,
        "",
        body_html,
    ]
    copy_text = "\n".join(line for line in copy_lines if line is not None)

    return {
        "title": title,
        "authors": authors_str or None,
        "email": resolved_email or None,
        "wavebands": resolved_wavebands,
        "subjects": resolved_subjects,
        "body_html": body_html,
        "body_plain": body_plain,
        "char_count": char_count,
        "max_chars": ATEL_MAX_CHARS,
        "within_char_limit": within_char_limit,
        "optional_link_url": link_url,
        "optional_link_title": link_title,
        "webform_url": ATEL_POST_URL,
        "copy_text": copy_text,
    }
