"""TNS AstroNote context extraction, drafting, and formatting utilities.

Standalone channel-neutral module modeled on real ZTF / rapid-transient
IAU Transient Name Server (TNS) AstroNotes (e.g. AstroNotes 2022-149,
2022-199, 2023-93, 2024-272, 2025-66):

- Extracts existing TNS AstroNote references (`AstroNote YYYY-NNN`,
  `TNSAN YYYY-NNN`, ADS `TNSAN` bibcodes, `wis-tns.org/astronotes/...` links)
  and TNS remarks from ``source["tns_info"]``, comments, and annotations.
- Supports optional read-only public TNS AstroNote discovery for an object's
  IAU name (gracefully returning ``[]`` when offline or unreachable).
- Builds concise, scientifically calibrated TNS AstroNote drafts across three
  archetypes (``fast_transient``, ``classification``, ``followup``) with J2000
  sexagesimal + decimal coordinates, Galactic latitude, pre-detection upper
  limits, rise/fade rates and ``t_{1/2}``, conditional host-redshift peak
  luminosity, spectroscopic/multi-wavelength summaries, explicit foreground
  CV / dwarf-nova caveats when no spectroscopic redshift is available, analog
  comparisons, and a structured TNS ``related_objects`` table.
"""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any

import requests

from .publication_text import normalize_ascii_typography

TNS_BASE_URL = "https://www.wis-tns.org"
TNS_ASTRONOTE_WEBFORM_URL = f"{TNS_BASE_URL}/astronotes/add"

ASTRONOTE_SECTION_ORDER: tuple[tuple[str, str], ...] = (
    ("discovery_and_observations", "Discovery and Photometric Evolution"),
    (
        "photometry_and_spectroscopy",
        "Host Context, Spectroscopy, and Multi-Wavelength Follow-up",
    ),
    ("interpretation", "Interpretation and Caveats"),
    ("followup_recommendations", "Follow-up Recommendations"),
)

# Canonical TNS analog objects frequently cross-linked in fast-transient / FBOT AstroNotes.
_CANONICAL_TNS_ANALOGS: dict[str, dict[str, Any]] = {
    "AT2018cow": {
        "catalog": "TNS",
        "name": "2018cow",
        "obj_type": "LFBOT",
        "redshift": 0.014,
    },
    "AT2020xnd": {
        "catalog": "TNS",
        "name": "2020xnd",
        "obj_type": "LFBOT",
        "redshift": 0.243,
    },
    "AT2020mrf": {
        "catalog": "TNS",
        "name": "2020mrf",
        "obj_type": "LFBOT",
        "redshift": 0.135,
    },
    "AT2022tsd": {
        "catalog": "TNS",
        "name": "2022tsd",
        "obj_type": "LFBOT",
        "redshift": 0.256,
    },
    "AT2023fhn": {
        "catalog": "TNS",
        "name": "2023fhn",
        "obj_type": "LFBOT",
        "redshift": 0.24,
    },
    "AT2024wpp": {
        "catalog": "TNS",
        "name": "2024wpp",
        "obj_type": "LFBOT",
        "redshift": 0.0868,
    },
    "AT2022cmc": {
        "catalog": "TNS",
        "name": "2022cmc",
        "obj_type": "TDE",
        "redshift": 1.193,
    },
}

_BAND_CENTRAL_WAVELENGTH_AA: dict[str, float] = {
    "u": 3550.0,
    "g": 4770.0,
    "r": 6231.0,
    "i": 7625.0,
    "z": 9134.0,
    "ztfg": 4810.0,
    "ztfr": 6420.0,
    "ztfi": 7960.0,
    "c": 5330.0,
    "o": 6790.0,
}

_ASTRONOTE_ID_RE = re.compile(
    r"(?:AstroNote|TNSAN|TNS\s+AstroNote)[\s#:/-]*((?:19|20)\d{2}-\d{1,4})",
    re.IGNORECASE,
)
_ASTRONOTE_URL_RE = re.compile(
    r"wis-tns\.org/astronotes/astronote/((?:19|20)\d{2}-\d{1,4})",
    re.IGNORECASE,
)
_ASTRONOTE_BIBCODE_RE = re.compile(r"\b((?:19|20)\d{2})TNSAN\.+(\d{1,4})\.{4}1[A-Z]\b")
_SN_CLASS_TOKENS = frozenset(
    [
        "sn",
        "sne",
        "supernova",
        "supernovae",
        "slsn",
        "ia",
        "iax",
        "ib",
        "ibc",
        "ibn",
        "ic",
        "icn",
        "ii",
        "iib",
        "iil",
        "iin",
        "iip",
    ]
)
_TNS_OBJ_MENTION_RE = re.compile(r"\b(?:AT|SN)\s*(20\d{2}[a-z]{2,4})\b", re.IGNORECASE)


def _finite(val: Any) -> float | None:
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _g_minus_r(diag: dict[str, Any]) -> float | None:
    evo = diag.get("color_evolution") or {}
    for key in ("peak_g_minus_r", "median_g_minus_r"):
        if (val := _finite(evo.get(key))) is not None:
            return val
    for col in diag.get("colors") or []:
        if col.get("color") == "g-r":
            val = _finite(col.get("first_mw_corrected_mag"))
            return val if val is not None else _finite(col.get("first_mag"))
    return None


def _ra_dec_to_sexagesimal(ra_deg: float, dec_deg: float) -> tuple[str, str]:
    """Convert decimal J2000 RA/Dec (degrees) to standard TNS HH:MM:SS.ss +/-DD:MM:SS.s."""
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


def _galactic_latitude_deg(ra_deg: float, dec_deg: float) -> float:
    """Compute approximate J2000 Galactic latitude b (degrees) without external deps."""
    # IAU 1958 / J2000 North Galactic Pole: alpha_G = 192.85948 deg, delta_G = +27.12825 deg
    ra = math.radians(ra_deg)
    dec = math.radians(dec_deg)
    ra_g = math.radians(192.85948)
    dec_g = math.radians(27.12825)
    sin_b = math.sin(dec) * math.sin(dec_g) + math.cos(dec) * math.cos(
        dec_g
    ) * math.cos(ra - ra_g)
    sin_b = max(-1.0, min(1.0, sin_b))
    return math.degrees(math.asin(sin_b))


def _mjd_to_utc_str(mjd: float | None) -> str | None:
    if mjd is None or not math.isfinite(mjd):
        return None
    unix_ts = (float(mjd) - 40587.0) * 86400.0
    try:
        dt = datetime.fromtimestamp(unix_ts, tz=UTC)
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except (OverflowError, OSError, ValueError):
        return None


def _strip_tns_prefix(name: str | None) -> str:
    raw = str(name or "").strip()
    return re.sub(r"^(?:AT|SN)\s*", "", raw, flags=re.IGNORECASE).strip()


def parse_tns_astronote_ref(ref: str) -> dict[str, str]:
    """Parse a TNS AstroNote identifier, ADS bibcode, or wis-tns.org URL.

    Accepts forms such as ``"2026-142"``, ``"AstroNote 2026-142"``,
    ``"TNSAN 2026-142"``, ``"2026TNSAN.142....1H"``, or
    ``"https://www.wis-tns.org/astronotes/astronote/2026-142"``.
    """
    raw = str(ref or "").strip()
    if not raw:
        raise ValueError("AstroNote reference cannot be empty.")

    an_id: str | None = None
    m_bare = re.fullmatch(r"((?:19|20)\d{2})-(\d{1,4})", raw)
    if m_bare:
        an_id = f"{m_bare.group(1)}-{int(m_bare.group(2))}"
    if an_id is None:
        for regex in (_ASTRONOTE_URL_RE, _ASTRONOTE_ID_RE):
            m = regex.search(raw)
            if m:
                yr, num = m.group(1).split("-", 1)
                an_id = f"{yr}-{int(num)}"
                break
    if an_id is None:
        m_bib = _ASTRONOTE_BIBCODE_RE.search(raw)
        if m_bib:
            an_id = f"{m_bib.group(1)}-{int(m_bib.group(2))}"
    if not an_id:
        raise ValueError(
            "Invalid TNS AstroNote reference. Provide an ID like '2026-142', "
            "'AstroNote 2026-142', or a wis-tns.org/astronotes/astronote/... URL."
        )
    return {
        "astronote_id": an_id,
        "url": f"{TNS_BASE_URL}/astronotes/astronote/{an_id}",
    }


def _extract_astronote_refs_from_text(
    text: str, *, source_label: str
) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    if not text:
        return refs
    found_ids: list[str] = []
    for regex in (_ASTRONOTE_ID_RE, _ASTRONOTE_URL_RE):
        for m in regex.finditer(text):
            an_id = m.group(1)
            if an_id not in found_ids:
                found_ids.append(an_id)
    for m in _ASTRONOTE_BIBCODE_RE.finditer(text):
        an_id = f"{m.group(1)}-{int(m.group(2))}"
        if an_id not in found_ids:
            found_ids.append(an_id)
    snippet = re.sub(r"\s+", " ", text).strip()[:220]
    for an_id in found_ids:
        refs.append(
            {
                "astronote_id": an_id,
                "url": f"{TNS_BASE_URL}/astronotes/astronote/{an_id}",
                "found_in": source_label,
                "excerpt": snippet,
            }
        )
    return refs


def extract_tns_astronote_context(
    source: dict[str, Any],
    *,
    comments: list[dict[str, Any]] | None = None,
    annotations: list[dict[str, Any]] | None = None,
    external_astronotes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Extract existing TNS AstroNote references, TNS remarks, and discovery metadata."""
    by_id: dict[str, dict[str, Any]] = {}
    remarks: list[str] = []

    def _add_note(item: dict[str, Any]) -> None:
        an_id = str(item.get("astronote_id") or "").strip()
        if not an_id:
            return
        if an_id not in by_id:
            by_id[an_id] = {
                "astronote_id": an_id,
                "url": item.get("url")
                or f"{TNS_BASE_URL}/astronotes/astronote/{an_id}",
                "title": item.get("title"),
                "bibcode": item.get("bibcode"),
                "found_in": item.get("found_in") or "tns",
                "excerpt": item.get("excerpt"),
            }
        else:
            existing = by_id[an_id]
            for k in ("title", "bibcode", "excerpt"):
                if not existing.get(k) and item.get(k):
                    existing[k] = item[k]

    for ext in external_astronotes or []:
        if isinstance(ext, dict):
            _add_note(ext)

    tns_info = source.get("tns_info")
    discovery_meta: dict[str, Any] = {}
    if isinstance(tns_info, dict) and tns_info:
        for src_k, dst_k in (
            ("discoverydate", "discovery_date"),
            ("discoverymag", "discovery_mag"),
            ("internal_names", "internal_names"),
        ):
            val = tns_info.get(src_k)
            if val is not None and str(val).strip():
                discovery_meta[dst_k] = str(val).strip()[:160]
        disc_filt = tns_info.get("discmagfilter")
        if isinstance(disc_filt, dict) and disc_filt.get("name"):
            discovery_meta["discovery_filter"] = str(disc_filt["name"]).strip()
        elif isinstance(disc_filt, str) and disc_filt.strip():
            discovery_meta["discovery_filter"] = disc_filt.strip()

        # Structured astronotes array if stored in tns_info
        for raw_an in (
            tns_info.get("astronotes") or tns_info.get("related_astronotes") or []
        ):
            if isinstance(raw_an, dict):
                an_id = str(
                    raw_an.get("astronote_id")
                    or raw_an.get("id")
                    or raw_an.get("name")
                    or ""
                ).strip()
                if an_id:
                    _add_note(
                        {
                            "astronote_id": an_id,
                            "title": raw_an.get("title"),
                            "bibcode": raw_an.get("bibcode"),
                            "url": raw_an.get("url"),
                            "found_in": "tns_info",
                            "excerpt": raw_an.get("abstract") or raw_an.get("excerpt"),
                        }
                    )
            elif isinstance(raw_an, str):
                for ref in _extract_astronote_refs_from_text(
                    raw_an, source_label="tns_info"
                ):
                    _add_note(ref)

        # Remarks and classification_reports remarks
        raw_remarks = tns_info.get("remarks")
        if isinstance(raw_remarks, str) and raw_remarks.strip():
            rem = raw_remarks.strip()[:260]
            remarks.append(rem)
            for ref in _extract_astronote_refs_from_text(rem, source_label="tns_info"):
                _add_note(ref)
        for rep in tns_info.get("classification_reports") or []:
            if not isinstance(rep, dict):
                continue
            rtxt = str(rep.get("remarks") or "").strip()
            if rtxt:
                rem = rtxt[:260]
                if rem not in remarks:
                    remarks.append(rem)
                for ref in _extract_astronote_refs_from_text(
                    rtxt, source_label="tns_classification"
                ):
                    _add_note(ref)

    for c in comments or []:
        if not isinstance(c, dict):
            continue
        txt = str(c.get("text") or "")
        for ref in _extract_astronote_refs_from_text(txt, source_label="comment"):
            _add_note(ref)

    for ann in annotations or []:
        if not isinstance(ann, dict):
            continue
        data = ann.get("data")
        if not isinstance(data, dict):
            continue
        origin = str(ann.get("origin") or "annotation")
        for val in data.values():
            if isinstance(val, str) and (
                "astronote" in val.lower() or "tnsan" in val.lower()
            ):
                for ref in _extract_astronote_refs_from_text(
                    val, source_label=f"annotation:{origin}"
                ):
                    _add_note(ref)

    prior_astronotes = sorted(
        by_id.values(), key=lambda x: str(x.get("astronote_id") or "")
    )
    return {
        "prior_astronotes": prior_astronotes,
        "tns_remarks": remarks[:6],
        "tns_discovery": discovery_meta,
    }


def parse_tns_astronote_links_from_html(html_text: str) -> list[dict[str, Any]]:
    """Extract TNS AstroNote IDs and titles linked from a public TNS object page."""
    if not html_text:
        return []
    found: dict[str, dict[str, Any]] = {}
    link_re = re.compile(
        r'href=["\'](?:https?://www\.wis-tns\.org)?(/astronotes/astronote/((?:19|20)\d{2}-\d{1,4}))["\'][^>]*>(.*?)</a>',
        re.IGNORECASE | re.DOTALL,
    )
    for m in link_re.finditer(html_text):
        rel_url, an_id, inner = m.group(1), m.group(2), m.group(3)
        clean_title = re.sub(r"<[^>]+>", " ", inner)
        clean_title = re.sub(r"\s+", " ", clean_title).strip()
        if clean_title.lower() in ("", an_id.lower(), f"astronote {an_id}".lower()):
            clean_title = ""
        found[an_id] = {
            "astronote_id": an_id,
            "url": f"{TNS_BASE_URL}{rel_url}",
            "title": clean_title or None,
            "found_in": "wis-tns",
        }
    return sorted(found.values(), key=lambda x: x["astronote_id"])


def fetch_tns_astronotes_for_object(
    tns_name: str | None,
    *,
    timeout: float = 8.0,
    base_url: str = TNS_BASE_URL,
) -> list[dict[str, Any]]:
    """Best-effort read-only lookup of public TNS AstroNotes linked to an IAU TNS object."""
    bare = _strip_tns_prefix(tns_name)
    if not bare or not re.match(r"^(?:19|20)\d{2}[a-zA-Z]{1,5}$", bare):
        return []
    url = f"{base_url.rstrip('/')}/object/{bare}"
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": "SkyPortal-AstroNote-Lookup/1.0"},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return []
        return parse_tns_astronote_links_from_html(resp.text)
    except Exception:
        return []


_BARE_ASTRONOTE_ID_RE = re.compile(r"^(?:19|20)\d{2}-\d{1,5}$")
_TNS_OBJECT_HREF_RE = re.compile(r"/object/((?:19|20)\d{2}[a-zA-Z]{1,5})\b")


def expand_tns_name_variants(names: list[str] | tuple[str, ...]) -> set[str]:
    """Return common TNS designation variants (bare, AT/SN with and without space)."""
    variants: set[str] = set()
    for raw in names:
        cleaned = (raw or "").strip()
        if not cleaned:
            continue
        variants.add(cleaned)
        bare = _strip_tns_prefix(cleaned)
        if bare:
            variants.add(bare)
            for prefix in ("AT", "SN", "TDE"):
                variants.add(f"{prefix} {bare}")
                variants.add(f"{prefix}{bare}")
    return variants


def _clean_text(node: Any) -> str:
    if node is None:
        return ""
    return re.sub(r"\s+", " ", node.text_content() or "").strip()


def _parse_tns_timestamp(raw: str | None) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(UTC).replace(tzinfo=None)
        return parsed
    except ValueError:
        return None


_SKIP_ASTRONOTE_CONTAINERS = frozenset(
    {
        "most-viewd",
        "most-viewed",
        "most-viewd-notes-wrapper",
        "most-viewed-notes-wrapper",
        "tech-pub",
        "tech-pub-notes-wrapper",
    }
)


class _TNSAstroNoteIndexFallbackParser(HTMLParser):
    """Minimal stdlib HTMLParser fallback when ``lxml`` is unavailable."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base = base_url.rstrip("/")
        self.notes: list[dict[str, Any]] = []
        self._seen: set[str] = set()
        self._note: dict[str, Any] | None = None
        self._note_depth = 0
        self._skip_depth = 0
        self._capture: list[tuple[str, int]] = []
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())

        if self._skip_depth > 0:
            if tag == "div":
                self._skip_depth += 1
            return
        if (
            tag == "div"
            and (attr_map.get("id") or "").strip() in _SKIP_ASTRONOTE_CONTAINERS
        ):
            self._skip_depth = 1
            return

        if tag == "div" and attr_map.get("note-id") and self._note is None:
            an_id = (attr_map.get("note-id") or "").strip()
            if an_id and _BARE_ASTRONOTE_ID_RE.match(an_id) and an_id not in self._seen:
                self._seen.add(an_id)
                self._note = {
                    "astronote_id": an_id,
                    "url": f"{self.base}/astronotes/astronote/{an_id}",
                    "title": f"AstroNote {an_id}",
                    "note_type": None,
                    "authors": None,
                    "abstract": None,
                    "keywords": [],
                    "related_tns_names": [],
                    "released_at": None,
                }
                self._note_depth = 1
            return

        if self._note is None:
            return

        self._note_depth += 1
        href = (attr_map.get("href") or "").strip()
        if "note-link" in classes and href:
            if href.startswith("/"):
                self._note["url"] = f"{self.base}{href}"
            elif href.startswith(("http://", "https://")):
                self._note["url"] = href
        if "link-object" in classes and href:
            m = _TNS_OBJECT_HREF_RE.search(href)
            if m and m.group(1) not in self._note["related_tns_names"]:
                self._note["related_tns_names"].append(m.group(1))

        for cls, field in (
            ("note-title", "title"),
            ("note-type-link", "note_type"),
            ("note-coauthors", "authors"),
            ("note-abstract", "abstract"),
            ("note-lastmodified", "released_at"),
            ("link-keyword", "keyword"),
            ("object-tooltip-link", "object"),
        ):
            if cls in classes:
                self._capture.append((field, self._note_depth))
                self._buf = []
                break

    def handle_data(self, data: str) -> None:
        if self._capture:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._skip_depth > 0:
            if tag == "div":
                self._skip_depth -= 1
            return
        if self._note is None:
            return
        if self._capture and self._capture[-1][1] == self._note_depth:
            field, _ = self._capture.pop()
            text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            self._buf = []
            if text:
                if field == "keyword":
                    if text not in self._note["keywords"]:
                        self._note["keywords"].append(text)
                elif field == "object":
                    bare = _strip_tns_prefix(text)
                    if bare and bare not in self._note["related_tns_names"]:
                        self._note["related_tns_names"].append(bare)
                elif field == "released_at":
                    self._note["released_at"] = _parse_tns_timestamp(text)
                else:
                    self._note[field] = text
        self._note_depth -= 1
        if self._note_depth <= 0:
            self.notes.append(self._note)
            self._note = None
            self._note_depth = 0
            self._capture.clear()
            self._buf.clear()


def parse_tns_astronotes_index_html(
    html_text: str,
    *,
    base_url: str = TNS_BASE_URL,
) -> list[dict[str, Any]]:
    """Parse public TNS AstroNote cards from the https://www.wis-tns.org/astronotes index."""
    if not html_text:
        return []
    try:
        from lxml import html as lxml_html
    except ImportError:
        parser = _TNSAstroNoteIndexFallbackParser(base_url)
        parser.feed(html_text)
        return parser.notes

    try:
        tree = lxml_html.fromstring(html_text)
    except Exception:
        return []

    base = base_url.rstrip("/")
    notes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # The public TNS AstroNotes page also renders "Most Viewed" (#most-viewd)
    # and "Recent Released Tools" (#tech-pub) sidebars using the same
    # <div note-id="..."> markup. Prefer the main #notes-wrapper list when
    # present, and skip sidebar containers otherwise.
    main_containers = tree.xpath("//div[@id='notes-wrapper']")
    if main_containers:
        note_divs = main_containers[0].xpath(".//div[@note-id]")
    else:
        skip_pred = " or ".join(
            f"@id='{cid}'" for cid in sorted(_SKIP_ASTRONOTE_CONTAINERS)
        )
        note_divs = tree.xpath(f"//div[@note-id and not(ancestor::div[{skip_pred}])]")

    for div in note_divs:
        an_id = (div.get("note-id") or "").strip()
        if not an_id or not _BARE_ASTRONOTE_ID_RE.match(an_id) or an_id in seen_ids:
            continue
        seen_ids.add(an_id)

        hrefs = div.xpath(".//a[contains(@class, 'note-link')]/@href")
        href = (hrefs[0] if hrefs else "").strip()
        if href.startswith("/"):
            url = f"{base}{href}"
        elif href.startswith(("http://", "https://")):
            url = href
        else:
            url = f"{base}/astronotes/astronote/{an_id}"

        title_nodes = div.xpath(".//*[contains(@class, 'note-title')]")
        title = _clean_text(title_nodes[0]) if title_nodes else f"AstroNote {an_id}"
        if not title:
            title = f"AstroNote {an_id}"

        type_nodes = div.xpath(".//*[contains(@class, 'note-type-link')]")
        note_type = (_clean_text(type_nodes[0]) if type_nodes else "") or None

        author_nodes = div.xpath(".//*[contains(@class, 'note-coauthors')]")
        authors = (_clean_text(author_nodes[0]) if author_nodes else "") or None

        abstract_nodes = div.xpath(".//*[contains(@class, 'note-abstract')]")
        abstract = (_clean_text(abstract_nodes[0]) if abstract_nodes else "") or None

        keywords: list[str] = []
        for kw_node in div.xpath(".//*[contains(@class, 'link-keyword')]"):
            kw = _clean_text(kw_node)
            if kw and kw not in keywords:
                keywords.append(kw)

        related_tns_names: list[str] = []
        for obj_node in div.xpath(".//*[contains(@class, 'object-tooltip-link')]"):
            bare = _strip_tns_prefix(_clean_text(obj_node))
            if bare and bare not in related_tns_names:
                related_tns_names.append(bare)
        for obj_href in div.xpath(".//a[contains(@class, 'link-object')]/@href"):
            m = _TNS_OBJECT_HREF_RE.search(obj_href or "")
            if m:
                bare = m.group(1)
                if bare not in related_tns_names:
                    related_tns_names.append(bare)

        ts_nodes = div.xpath(".//*[contains(@class, 'note-lastmodified')]")
        released_at = (
            _parse_tns_timestamp(_clean_text(ts_nodes[0])) if ts_nodes else None
        )

        notes.append(
            {
                "astronote_id": an_id,
                "url": url,
                "title": title,
                "note_type": note_type,
                "authors": authors,
                "abstract": abstract,
                "keywords": keywords,
                "related_tns_names": related_tns_names,
                "released_at": released_at,
            }
        )

    return notes


def fetch_recent_tns_astronotes(
    *,
    base_url: str = TNS_BASE_URL,
    timeout: float = 15.0,
) -> tuple[list[dict[str, Any]], int | None]:
    """Fetch the public TNS AstroNotes index in a single polite GET request.

    Returns ``(notes, retry_after_seconds)``. ``retry_after_seconds`` is set when
    TNS returns HTTP 429 or reports zero remaining rate-limit budget.
    """
    url = f"{base_url.rstrip('/')}/astronotes"
    resp = requests.get(
        url,
        headers={
            "User-Agent": "SkyPortal-TNS-AstroNotes/1.0 (+https://skyportal.io)",
            "Accept": "text/html,application/xhtml+xml",
        },
        timeout=timeout,
    )

    reset_hdr = resp.headers.get("x-rate-limit-reset") or resp.headers.get(
        "retry-after"
    )
    retry_after: int | None = None
    if reset_hdr:
        try:
            retry_after = max(1, int(float(reset_hdr)))
        except ValueError:
            retry_after = None

    if resp.status_code == 429:
        return [], retry_after or 60
    resp.raise_for_status()

    remaining_hdr = resp.headers.get("x-rate-limit-remaining")
    if remaining_hdr is not None:
        try:
            if int(remaining_hdr) <= 0:
                retry_after = retry_after or 60
        except ValueError:
            pass

    return parse_tns_astronotes_index_html(resp.text, base_url=base_url), retry_after


_HTML_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


def _is_truncated_snippet(text: str | None) -> bool:
    if not text:
        return False
    stripped = text.rstrip()
    return stripped.endswith(("…", "..."))


class _TNSAstroNoteDetailFallbackParser(HTMLParser):
    """Stdlib HTMLParser fallback for individual TNS AstroNote detail pages."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.abstract: str | None = None
        self.authors: str | None = None
        self._field: str | None = None
        self._depth = 0
        self._skip_title_depth = 0
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())

        if self._field is None:
            if "note-abstract" in classes:
                self._field = "abstract"
                self._depth = 1
                self._buf = []
            elif "note-coauthors" in classes:
                self._field = "authors"
                self._depth = 1
                self._buf = []
            return

        if tag in _HTML_VOID_TAGS:
            if tag == "br" and self._skip_title_depth == 0:
                self._buf.append(" ")
            return

        self._depth += 1
        if self._skip_title_depth > 0:
            self._skip_title_depth += 1
        elif "note-top-title" in classes:
            self._skip_title_depth = 1

    def handle_data(self, data: str) -> None:
        if self._field is not None and self._skip_title_depth == 0:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._field is None:
            return
        if self._skip_title_depth > 0:
            self._skip_title_depth -= 1
        self._depth -= 1
        if self._depth <= 0:
            text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            if text:
                if self._field == "abstract" and not self.abstract:
                    self.abstract = re.sub(r"^Abstract\s*:\s*", "", text) or None
                elif self._field == "authors" and not self.authors:
                    self.authors = re.sub(r"^Authors?\s*:\s*", "", text) or None
            self._field = None
            self._depth = 0
            self._skip_title_depth = 0
            self._buf = []


def parse_tns_astronote_detail_html(html_text: str) -> dict[str, str | None]:
    """Extract the full abstract and author list from a TNS AstroNote detail page."""
    if not html_text:
        return {"abstract": None, "authors": None}
    try:
        from lxml import html as lxml_html
    except ImportError:
        parser = _TNSAstroNoteDetailFallbackParser()
        parser.feed(html_text)
        return {"abstract": parser.abstract, "authors": parser.authors}

    try:
        tree = lxml_html.fromstring(html_text)
    except Exception:
        return {"abstract": None, "authors": None}

    def _extract_without_label(xpath: str, prefix_re: str) -> str | None:
        nodes = tree.xpath(xpath)
        if not nodes:
            return None
        text = _clean_text(nodes[0])
        text = re.sub(prefix_re, "", text).strip()
        return text or None

    abstract = _extract_without_label(
        "//*[contains(@class, 'note-abstract')]//*[contains(@class, 'abstract-wraapper') or contains(@class, 'abstract-wrapper')]",
        r"^Abstract\s*:\s*",
    ) or _extract_without_label(
        "//*[contains(@class, 'note-abstract')]",
        r"^Abstract\s*:\s*",
    )
    authors = _extract_without_label(
        "//*[contains(@class, 'note-coauthors')]",
        r"^Authors?\s*:\s*",
    )
    return {"abstract": abstract, "authors": authors}


def fetch_tns_astronote_detail(
    url: str,
    *,
    timeout: float = 15.0,
) -> tuple[dict[str, str | None], int | None]:
    """Fetch a single TNS AstroNote detail page for its full abstract and authors."""
    resp = requests.get(
        url,
        headers={
            "User-Agent": "SkyPortal-TNS-AstroNotes/1.0 (+https://skyportal.io)",
            "Accept": "text/html,application/xhtml+xml",
        },
        timeout=timeout,
    )
    reset_hdr = resp.headers.get("x-rate-limit-reset") or resp.headers.get(
        "retry-after"
    )
    retry_after: int | None = None
    if reset_hdr:
        try:
            retry_after = max(1, int(float(reset_hdr)))
        except ValueError:
            retry_after = None

    if resp.status_code == 429:
        return {"abstract": None, "authors": None}, retry_after or 60
    resp.raise_for_status()

    remaining_hdr = resp.headers.get("x-rate-limit-remaining")
    if remaining_hdr is not None:
        try:
            if int(remaining_hdr) <= 0:
                retry_after = retry_after or 60
        except ValueError:
            pass

    return parse_tns_astronote_detail_html(resp.text), retry_after


def upsert_tns_astronotes(notes: list[dict[str, Any]], session: Any) -> int:
    """Upsert parsed TNS AstroNote dicts into ``tns_astronotes``.

    Returns the number of notes upserted. Preserves previously fetched full
    abstracts/authors when a subsequent index poll only carries truncated
    (``…``) snippets.
    """
    import sqlalchemy as sa
    from sqlalchemy.dialects.postgresql import insert

    from ..models import TNSAstroNote

    if not notes:
        return 0

    now = datetime.now(UTC).replace(tzinfo=None)
    rows = [
        {
            "astronote_id": note["astronote_id"],
            "url": note["url"],
            "title": note["title"],
            "note_type": note.get("note_type"),
            "authors": note.get("authors"),
            "abstract": note.get("abstract"),
            "keywords": list(note.get("keywords") or []),
            "related_tns_names": list(note.get("related_tns_names") or []),
            "released_at": note.get("released_at"),
            "created_at": note.get("released_at") or now,
            "modified": now,
        }
        for note in notes
        if note.get("astronote_id") and note.get("url") and note.get("title")
    ]
    if not rows:
        return 0

    stmt = insert(TNSAstroNote).values(rows)

    def _keep_fuller(col, incoming):
        return sa.case(
            (
                sa.and_(
                    col.isnot(None),
                    sa.or_(
                        incoming.is_(None),
                        sa.and_(
                            sa.func.length(col) > sa.func.length(incoming),
                            sa.or_(
                                incoming.like("%…"),
                                incoming.like("%..."),
                            ),
                        ),
                    ),
                ),
                col,
            ),
            else_=incoming,
        )

    stmt = stmt.on_conflict_do_update(
        index_elements=["astronote_id"],
        set_={
            "url": stmt.excluded.url,
            "title": stmt.excluded.title,
            "note_type": stmt.excluded.note_type,
            "authors": _keep_fuller(TNSAstroNote.authors, stmt.excluded.authors),
            "abstract": _keep_fuller(TNSAstroNote.abstract, stmt.excluded.abstract),
            "keywords": stmt.excluded.keywords,
            "related_tns_names": stmt.excluded.related_tns_names,
            "released_at": stmt.excluded.released_at,
            "modified": now,
        },
    )
    session.execute(stmt)
    session.commit()
    return len(rows)


def astronote_payload(
    note: Any,
    matched_objs: list[dict[str, Any]] | None = None,
    *,
    max_abstract_len: int | None = 4000,
) -> dict[str, Any]:
    """Serialize a ``TNSAstroNote`` row with its cross-linked SkyPortal objects."""
    abstract = getattr(note, "abstract", None)
    if abstract:
        clean = " ".join(abstract.split())
        abstract = (
            clean[: max_abstract_len - 3] + "..."
            if max_abstract_len and len(clean) > max_abstract_len
            else clean
        )
    return {
        "astronote_id": note.astronote_id,
        "url": note.url,
        "title": note.title,
        "note_type": note.note_type,
        "authors": note.authors,
        "abstract": abstract,
        "keywords": list(note.keywords or []),
        "related_tns_names": list(note.related_tns_names or []),
        "released_at": note.released_at or note.created_at,
        "matched_objs": list(matched_objs or []),
    }


async def match_astronote_objs(
    session: Any,
    viewer: Any,
    notes: list[Any],
    scoped_group_ids: list[int] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Cross-link AstroNote ``related_tns_names`` against accessible ``Obj.tns_name`` rows."""
    import sqlalchemy as sa

    from ..models import Obj, Source

    if not notes:
        return {}
    raw_names = [
        name for note in notes for name in (note.related_tns_names or ()) if name
    ]
    variants = expand_tns_name_variants(raw_names)
    if not variants:
        return {}
    stmt = Obj.select(viewer, columns=[Obj.id, Obj.tns_name]).where(
        Obj.tns_name.in_(variants)
    )
    if scoped_group_ids is not None:
        stmt = stmt.where(
            Obj.id.in_(
                sa.select(Source.obj_id).where(
                    Source.group_id.in_(scoped_group_ids),
                    Source.active.is_(True),
                )
            )
        )
    rows = (await session.execute(stmt)).all()
    by_bare: dict[str, dict[str, Any]] = {}
    for obj_id, tns_name in rows:
        bare = _strip_tns_prefix(tns_name).lower()
        if bare and bare not in by_bare:
            by_bare[bare] = {"obj_id": obj_id, "tns_name": tns_name}

    matched: dict[str, list[dict[str, Any]]] = {}
    for note in notes:
        seen_objs: set[str] = set()
        hits: list[dict[str, Any]] = []
        for raw in note.related_tns_names or ():
            hit = by_bare.get(_strip_tns_prefix(raw).lower())
            if hit and hit["obj_id"] not in seen_objs:
                seen_objs.add(hit["obj_id"])
                hits.append(hit)
        if hits:
            matched[note.astronote_id] = hits
    return matched


def infer_astronote_archetype(facts: dict[str, Any], requested: str = "auto") -> str:
    """Select an authentic TNS AstroNote archetype: fast_transient, classification, or followup."""
    req = (requested or "auto").strip().lower()
    if req in ("fast_transient", "classification", "followup"):
        return req

    cls_names = " ".join(
        str(c.get("classification") or "").lower()
        for c in (facts.get("classifications") or [])
    )
    diag = facts.get("diagnostics") or {}
    t_half = (diag.get("characteristic_duration") or {}).get("t_half_rest_days")
    has_spec = bool(facts.get("spectroscopy"))
    has_z = _finite(facts.get("redshift")) is not None

    # Rapidly evolving / blue / featureless candidate without firm classification -> fast_transient
    is_fast = t_half is not None and float(t_half) <= 12.0
    is_fbot = any(k in cls_names for k in ("fbot", "lfbot", "fast blue"))
    if is_fbot or (is_fast and not cls_names):
        return "fast_transient"
    if has_spec and cls_names and has_z:
        return "classification"
    return "followup"


def _infer_source_group(facts: dict[str, Any], override: str | None = None) -> str:
    if override and override.strip():
        return override.strip()
    tns_meta = (facts.get("host_context") or {}).get("tns_metadata") or {}
    if tns_meta.get("reporting_group"):
        return str(tns_meta["reporting_group"])
    if tns_meta.get("discovery_survey"):
        return str(tns_meta["discovery_survey"])
    phot = facts.get("photometry") or {}
    insts = [
        str(i) for i in (facts.get("instruments") or phot.get("instruments") or [])
    ]
    if any("ztf" in i.lower() for i in insts):
        return "ZTF"
    return insts[0] if insts else "SkyPortal"


def _infer_astronote_keywords(facts: dict[str, Any]) -> list[str]:
    kws: list[str] = ["Transient", "Optical"]
    if facts.get("spectroscopy"):
        kws.append("Spectroscopy")
    cls_text = " ".join(
        str(c.get("classification") or "").lower()
        for c in (facts.get("classifications") or [])
    )
    if _SN_CLASS_TOKENS & set(re.findall(r"[a-z0-9]+", cls_text)):
        kws.append("Supernova")
    mw = (
        facts.get("multiwavelength")
        or (facts.get("diagnostics") or {}).get("multiwavelength")
        or {}
    )
    if mw.get("xray") or any(
        "xray" in str(c.get("text") or "").lower()
        or "x-ray" in str(c.get("text") or "").lower()
        or "swift" in str(c.get("text") or "").lower()
        for c in (facts.get("agent_comments") or [])
    ):
        kws.append("X-rays")
    if (
        mw.get("radio")
        or facts.get("radio_ssa_evolution")
        or (facts.get("diagnostics") or {}).get("radio_ssa")
    ):
        kws.append("Radio")
    if mw.get("uv"):
        kws.append("Ultraviolet")
    return kws


def _collect_related_objects(
    facts: dict[str, Any], prose_text: str
) -> list[dict[str, Any]]:
    """Build the TNS Related Objects table (primary target + any cited TNS analogs)."""
    related: list[dict[str, Any]] = []
    seen: set[str] = set()

    tns_name = facts.get("tns_name")
    ra = _finite(facts.get("ra"))
    dec = _finite(facts.get("dec"))
    top_cls = None
    if facts.get("classifications"):
        top_cls = facts["classifications"][0].get("classification")
    if tns_name:
        bare = _strip_tns_prefix(tns_name)
        if bare:
            seen.add(bare.lower())
            ra_s, dec_s = (
                _ra_dec_to_sexagesimal(ra, dec)
                if (ra is not None and dec is not None)
                else (None, None)
            )
            related.append(
                {
                    "catalog": "TNS",
                    "name": bare,
                    "ra": ra_s,
                    "dec": dec_s,
                    "obj_type": top_cls,
                    "redshift": _finite(facts.get("redshift")),
                }
            )

    for m in _TNS_OBJ_MENTION_RE.finditer(prose_text or ""):
        bare = m.group(1)
        if bare.lower() in seen:
            continue
        seen.add(bare.lower())
        canonical = _CANONICAL_TNS_ANALOGS.get(
            f"AT{bare}"
        ) or _CANONICAL_TNS_ANALOGS.get(f"SN{bare}")
        if canonical:
            related.append(dict(canonical))
        else:
            related.append(
                {
                    "catalog": "TNS",
                    "name": bare,
                    "obj_type": None,
                    "redshift": None,
                }
            )
    return related


def build_astronote_template_draft(
    facts: dict[str, Any],
    *,
    archetype: str = "auto",
    author_notes: str | None = None,
) -> dict[str, Any]:
    """Build an Anna Ho-style TNS AstroNote draft grounded in verified SkyPortal facts."""
    eff_archetype = infer_astronote_archetype(facts, archetype)
    obj_id = str(facts.get("obj_id") or "unknown")
    tns_name = facts.get("tns_name")
    display_name = f"{tns_name} ({obj_id})" if tns_name else obj_id
    primary_label = tns_name or obj_id
    ra = _finite(facts.get("ra"))
    dec = _finite(facts.get("dec"))
    z_spec = _finite(facts.get("redshift"))
    phot = facts.get("photometry") or {}
    specs = facts.get("spectroscopy") or []
    classes = facts.get("classifications") or []
    top_cls = classes[0].get("classification") if classes else None
    host_ctx = facts.get("host_context") or {}
    host_gal = host_ctx.get("host_galaxy") or {}
    host_offset = _finite(host_ctx.get("host_offset_arcsec"))
    diag = facts.get("diagnostics") or {}
    t_half = (diag.get("characteristic_duration") or {}).get("t_half_rest_days") or (
        diag.get("characteristic_duration") or {}
    ).get("t_half_obs_days")
    lc_rates = diag.get("rise_decline_rates") or {}
    gr_peak = _g_minus_r(diag)
    is_fast = t_half is not None and float(t_half) <= 12.0
    is_blue = gr_peak is not None and gr_peak < 0.0
    abs_peak = facts.get("peak_abs_mag")
    if abs_peak is None:
        abs_peak = diag.get("peak_absolute_mag")
    host_spec = facts.get("host_spectroscopy") or {}
    mw_ebv = _finite(
        facts.get("ebv") if facts.get("ebv") is not None else facts.get("ebv_mw")
    )
    source_group = _infer_source_group(facts)
    first_det = facts.get("first_detection") or {}
    last_nondet = facts.get("last_nondetection") or {}
    bands = facts.get("bands") or []

    def _band_peak(band: dict[str, Any]) -> float | None:
        val = _finite(band.get("brightest_mag"))
        return val if val is not None else _finite(band.get("peak_mag"))

    brightest_band = min(
        (b for b in bands if _band_peak(b) is not None),
        key=_band_peak,
        default=None,
    )

    # Extract host photo-z if present in catalog_crossmatches
    host_z: float | None = None
    host_z_desc = host_z_short = host_z_caveat = ""
    for cm in host_ctx.get("catalog_crossmatches") or []:
        m_pz = re.search(r"photo-z\s*=\s*(\d+(?:\.\d+)?)", str(cm))
        if m_pz:
            host_z = float(m_pz.group(1))
            host_z_short = f"photometric redshift z_phot = {host_z:.3f}"
            host_z_desc = f"The nearby galaxy has a photometric redshift of z_phot = {host_z:.3f}."
            host_z_caveat = "photometric-redshift uncertainty"
            break
    if host_z is None and z_spec is None:
        host_z = _finite(host_gal.get("redshift"))
        if host_z is not None:
            host_z_short = f"catalogued redshift z = {host_z:.4f}"
            host_z_desc = f"This galaxy has a catalogued redshift of z = {host_z:.4f}."
            host_z_caveat = "catalogued-redshift uncertainty"

    # Title in Anna Ho's concise, informative AstroNote style
    spec_insts = sorted(
        {str(s.get("instrument") or "").strip() for s in specs if s.get("instrument")}
    )
    inst_prefix = ", ".join([source_group, *spec_insts[:2]])
    if eff_archetype == "classification" and top_cls:
        title = f"{primary_label}/{obj_id}: A {top_cls} Discovered by {source_group}"
    elif eff_archetype == "followup" and spec_insts:
        z_bit = f" at z = {z_spec:.3f}" if z_spec is not None else ""
        title = f"{inst_prefix} Observations of {primary_label}{z_bit}"
    else:
        fast_desc = (
            "Rapidly Evolving Blue Transient"
            if is_blue
            else "Rapidly Evolving Transient"
        )
        title = (
            f"{inst_prefix} Observations of the {fast_desc} {primary_label}"
            if is_fast
            else f"{inst_prefix} Observations of {primary_label}"
        )

    # Paragraph 1: Discovery, J2000 coords + Galactic b, pre-detection limits, rise/fade/color
    p1_sentences: list[str] = []
    first_mjd = _finite(first_det.get("mjd") or phot.get("first_detection_mjd"))
    first_utc = first_det.get("utc") or _mjd_to_utc_str(first_mjd)
    first_mag = _finite(first_det.get("mag") or phot.get("first_detection_mag"))
    first_filt = first_det.get("filter") or phot.get("first_detection_filter")
    peak_mag = _finite(
        phot.get("peak_mag") or (_band_peak(brightest_band) if brightest_band else None)
    )
    peak_filt = phot.get("peak_filter") or (
        brightest_band.get("filter") if brightest_band else None
    )
    last_ul_mjd = _finite(last_nondet.get("mjd") or phot.get("last_nondetection_mjd"))
    last_ul_mag = _finite(
        last_nondet.get("limiting_mag") or phot.get("last_nondetection_mag")
    )
    last_ul_filt = last_nondet.get("filter") or phot.get("last_nondetection_filter")

    disc_bits = [f"{source_group} detected the optical transient {display_name}"]
    if first_mjd is not None:
        utc_bit = f" ({first_utc})" if first_utc else ""
        disc_bits.append(f"on MJD {first_mjd:.4f}{utc_bit}")
    if first_mag is not None:
        f_lbl = f"{first_filt} = " if first_filt else ""
        disc_bits.append(
            f"at {f_lbl}{first_mag:.2f} mag (all magnitudes in the AB system"
            + (
                f", Milky Way E(B-V) = {mw_ebv:.3f} mag; not corrected for Galactic extinction unless noted)"
                if mw_ebv is not None
                else ", not corrected for Galactic extinction unless noted)"
            )
        )
    elif peak_mag is not None:
        f_lbl = f"{peak_filt} = " if peak_filt else ""
        disc_bits.append(
            f"reaching peak {f_lbl}{peak_mag:.2f} mag (AB, uncorrected for Galactic extinction unless noted)"
        )
    p1_sentences.append(" ".join(disc_bits) + ".")

    if ra is not None and dec is not None:
        ra_s, dec_s = _ra_dec_to_sexagesimal(ra, dec)
        gal_b = _galactic_latitude_deg(ra, dec)
        p1_sentences.append(
            f"The transient is located at J2000 coordinates RA, Dec = {ra_s}, {dec_s} "
            f"({ra:.6f}, {dec:+.6f} deg; Galactic latitude b = {gal_b:+.1f} deg)."
        )

    if last_ul_mjd is not None and last_ul_mag is not None:
        dt_ul = (
            f" ({first_mjd - last_ul_mjd:.1f} days prior to first detection)"
            if first_mjd is not None and first_mjd > last_ul_mjd
            else ""
        )
        ul_f = f"{last_ul_filt} > " if last_ul_filt else ">"
        p1_sentences.append(
            f"The most recent pre-detection upper limit was {ul_f}{last_ul_mag:.2f} mag "
            f"at MJD {last_ul_mjd:.4f}{dt_ul}, constraining the rise timescale."
        )

    evo_bits: list[str] = []
    if (
        peak_mag is not None
        and first_mag is not None
        and first_filt == peak_filt
        and first_mag - peak_mag >= 0.3
    ):
        evo_bits.append(
            f"brightened by {first_mag - peak_mag:.2f} mag to peak {peak_filt or ''} = {peak_mag:.2f} mag".strip()
        )
    rise_rate = _finite(lc_rates.get("rise_mag_per_day"))
    fade_rate = _finite(lc_rates.get("decline_mag_per_day"))
    if rise_rate is not None:
        evo_bits.append(f"a rise rate of {abs(rise_rate):.2f} mag/day")
    if fade_rate is not None:
        evo_bits.append(f"a fade rate of {abs(fade_rate):.2f} mag/day")
    if t_half is not None:
        evo_bits.append(
            f"a duration above half-maximum of t_1/2 = {float(t_half):.1f} days"
        )
    if gr_peak is not None:
        color_desc = "blue" if gr_peak < 0.0 else "red"
        evo_bits.append(f"{color_desc} optical color (g - r = {gr_peak:+.2f} mag)")
    if evo_bits:
        p1_sentences.append("Subsequent photometry shows " + ", ".join(evo_bits) + ".")
    p1 = " ".join(p1_sentences)

    # Paragraph 2: Host galaxy, offset, photo-z / spec-z, conditional peak M_abs
    p2_sentences: list[str] = []
    if host_offset is not None or host_gal:
        h_name = host_gal.get("name") or "an archival galaxy"
        h_cat = f" ({host_gal['catalog']})" if host_gal.get("catalog") else ""
        off_str = (
            f'{host_offset:.1f}" in projection from '
            if host_offset is not None
            else "coincident with "
        )
        p2_sentences.append(f"The transient lies {off_str}{h_name}{h_cat}.")
    if z_spec is not None:
        if isinstance(abs_peak, dict):
            abs_m = _finite(abs_peak.get("peak_abs_mag"))
            if abs_m is None:
                abs_m = _finite(abs_peak.get("abs_mag"))
            abs_f = abs_peak.get("filter") or abs_peak.get("band") or peak_filt
        else:
            abs_m = _finite(abs_peak)
            abs_f = peak_filt
        band_wl = _BAND_CENTRAL_WAVELENGTH_AA.get(str(abs_f).lower())
        rest_wl_bit = (
            f" (rest-frame effective wavelength {band_wl / (1.0 + z_spec):.0f} A)"
            if band_wl is not None
            else ""
        )
        if abs_m is not None:
            p2_sentences.append(
                f"At the spectroscopic redshift z = {z_spec:.4f}, the implied peak absolute magnitude is "
                f"{f'M_{abs_f}' if abs_f else 'M'} = {abs_m:.2f} mag{rest_wl_bit}."
            )
        else:
            p2_sentences.append(f"The measured redshift is z = {z_spec:.4f}.")
    elif host_z is not None:
        dl_mpc = (299792.458 / 67.4) * host_z * (1.0 + 0.5 * host_z)
        mu = 5.0 * math.log10(max(dl_mpc, 1e-3) * 1e6) - 5.0
        if peak_mag is not None:
            m_imp = peak_mag - mu
            p2_sentences.append(
                f"{host_z_desc} "
                f"If the transient is at the redshift of this galaxy, this implies a peak absolute magnitude "
                f"of approximately M = {m_imp:.1f} mag (subject to {host_z_caveat} and any observing gaps)."
            )
        else:
            p2_sentences.append(host_z_desc)
    else:
        p2_sentences.append(
            "No spectroscopic or catalogued photometric redshift is currently available for a host galaxy."
        )
    if host_ctx.get("catalog_crossmatches"):
        p2_sentences.append(
            "Archival catalog context: "
            + "; ".join(host_ctx["catalog_crossmatches"][:3])
            + "."
        )
    p2 = " ".join(p2_sentences)

    # Paragraph 3: Spectroscopy + Multi-wavelength follow-up + prior AstroNotes/GCNs
    p3_sentences: list[str] = []
    if specs:
        for sp in specs[:3]:
            inst = sp.get("instrument") or "spectrograph"
            obs_at = str(sp.get("observed_at") or "")[:16]
            obs_bit = f" on {obs_at} UT" if obs_at else ""
            if host_spec.get("is_featureless"):
                finding = (
                    "shows a featureless blue continuum without the Balmer lines "
                    "expected for a foreground dwarf nova"
                )
            elif top_cls:
                finding = f"supports a classification of {top_cls}"
            else:
                finding = "was acquired for spectroscopic characterization"
            p3_sentences.append(f"A spectrum obtained with {inst}{obs_bit} {finding}.")
    else:
        p3_sentences.append(
            "No spectroscopic observations have been uploaded to SkyPortal yet."
        )

    mw = facts.get("multiwavelength") or diag.get("multiwavelength") or {}
    if mw.get("xray"):
        p3_sentences.append(
            f"X-ray follow-up observations ({len(mw['xray'])} epoch(s)) are recorded in SkyPortal."
        )
    if mw.get("radio"):
        p3_sentences.append(
            f"Radio follow-up observations ({len(mw['radio'])} epoch(s)) are recorded in SkyPortal."
        )
    if facts.get("prior_astronotes"):
        an_ids = ", ".join(
            f"AstroNote {a['astronote_id']}" for a in facts["prior_astronotes"][:4]
        )
        p3_sentences.append(f"This update builds on prior TNS reports ({an_ids}).")
    if facts.get("prior_gcn_circulars"):
        gcn_ids = ", ".join(
            f"GCN {c['circular_id']}" for c in facts["prior_gcn_circulars"][:4]
        )
        p3_sentences.append(f"Related GCN notices/circulars include {gcn_ids}.")
    p3 = " ".join(p3_sentences)

    # Paragraph 4: Interpretation, analog comparison, and explicit caveats
    p4_sentences: list[str] = []
    lit = facts.get("literature") or []
    if is_fast and (gr_peak is None or is_blue):
        traits = (
            "fast optical timescale and blue colors resemble"
            if is_blue
            else "fast optical timescale resembles"
        )
        p4_sentences.append(
            f"The {traits} luminous fast blue optical transients "
            "(LFBOTs) such as AT2018cow, AT2020xnd, AT2020mrf, and AT2022tsd, as well as rapidly evolving "
            "interacting supernovae (Type Ibn/Icn)."
        )
    elif top_cls:
        p4_sentences.append(
            f"Based on the combined optical photometry and spectroscopy, we classify {primary_label} as {top_cls}."
        )
    if z_spec is None:
        p4_sentences.append(
            "Because no spectroscopic redshift has yet been confirmed, a foreground Galactic cataclysmic "
            "variable (dwarf nova) origin cannot be definitively ruled out."
        )
    if lit:
        cite_indices = ", ".join(f"[{i}]" for i in range(1, min(len(lit), 4) + 1))
        p4_sentences.append(
            f"Contextual benchmarks and survey pipelines are drawn from {cite_indices}."
        )
    if author_notes and author_notes.strip():
        p4_sentences.append(author_notes.strip())
    p4_sentences.append(
        "We encourage additional multiwavelength follow-up observations of this transient."
    )
    p4 = " ".join(p4_sentences)

    p4_interp = " ".join(p4_sentences[:-1]).strip()
    p4_followup = (
        p4_sentences[-1]
        if p4_sentences
        else "We encourage additional multiwavelength follow-up observations of this transient."
    )

    # Concise 1-3 sentence Abstract (matching Anna Ho's AstroNotes)
    abs_bits = [f"We report {inst_prefix} observations of {display_name}"]
    if top_cls:
        abs_bits.append(f"classified as {top_cls}")
    elif is_fast:
        abs_bits.append(
            f"a rapidly evolving optical transient (t_1/2 = {float(t_half):.1f} days)"
        )
    if z_spec is not None:
        abs_bits.append(f"at z = {z_spec:.4f}")
    elif host_z is not None:
        abs_bits.append(f"near a galaxy with {host_z_short}")
    abstract = ", ".join(abs_bits) + "."
    if host_spec.get("is_featureless"):
        abstract += " Follow-up spectroscopy shows a featureless blue continuum."

    p23 = "\n\n".join(part for part in (p2, p3) if part)

    return {
        "title": title,
        "abstract": abstract,
        "sections": {
            "discovery_and_observations": p1,
            "photometry_and_spectroscopy": p23,
            "interpretation": p4_interp or p4_followup,
            "followup_recommendations": p4_followup,
        },
        "keywords": _infer_astronote_keywords(facts),
        "version_notes": f"TNS AstroNote ({eff_archetype}) drafted from verified SkyPortal facts.",
        "draft_mode": "template",
        "assistant_model": None,
        "machine_contribution": {
            "used_ai": False,
            "statement": "Template TNS AstroNote generated deterministically from SkyPortal facts.",
            "tools": [],
        },
        "astronote_archetype": eff_archetype,
    }


def format_tns_astronote(
    draft: dict[str, Any],
    facts: dict[str, Any] | None = None,
    *,
    authors: list[dict[str, Any]] | None = None,
    source_group: str | None = None,
    acknowledgments: str | None = None,
    astronote_type: str | None = None,
) -> dict[str, Any]:
    """Render a draft + facts into an authentic TNS AstroNote submission payload."""
    facts = facts or {}
    title = str(draft.get("title") or "").strip()
    if not title:
        target = facts.get("tns_name") or facts.get("obj_id") or "Transient"
        title = f"Observations of {target}"

    abstract = str(draft.get("abstract") or "").strip()
    eff_group = _infer_source_group(facts, source_group)
    archetype = str(
        draft.get("astronote_archetype") or infer_astronote_archetype(facts)
    )
    eff_type = astronote_type or (
        "Object/s-Discovery/Classification"
        if archetype == "classification"
        else "Object/s-Data/Analysis"
    )

    # Assemble clean prose paragraphs WITHOUT paper-style Markdown section headings
    paragraphs: list[str] = []
    sections = draft.get("sections")
    if isinstance(sections, dict):
        for val in sections.values():
            txt = str(val or "").strip()
            if not txt:
                continue
            # Strip accidental markdown headings inside AstroNote paragraphs
            txt = re.sub(r"^#{1,4}\s+.*?\n+", "", txt).strip()
            if txt:
                paragraphs.append(txt)
    elif isinstance(draft.get("body"), str) and draft["body"].strip():
        paragraphs.append(draft["body"].strip())

    if acknowledgments and acknowledgments.strip():
        paragraphs.append(acknowledgments.strip())

    title = normalize_ascii_typography(title)
    abstract = normalize_ascii_typography(abstract)
    body = normalize_ascii_typography("\n\n".join(paragraphs).strip())
    keywords = [
        str(k).strip()
        for k in (draft.get("keywords") or _infer_astronote_keywords(facts))
        if str(k).strip()
    ]
    related_objects = _collect_related_objects(facts, f"{title}\n{abstract}\n{body}")

    formatted_authors = ""
    if authors:
        parts = []
        for a in authors:
            name = str(
                a.get("name")
                or f"{a.get('given_names', '')} {a.get('family_name', '')}".strip()
            ).strip()
            if not name:
                continue
            aff = str(a.get("affiliation") or "").strip()
            parts.append(f"{name} ({aff})" if aff else name)
        formatted_authors = ", ".join(parts)

    copy_lines = [
        f"Title: {title}",
        f"Type: {eff_type}",
        f"Source Group: {eff_group}",
        f"Keywords: {', '.join(keywords)}",
    ]
    if formatted_authors:
        copy_lines.append(f"Authors: {formatted_authors}")
    if abstract:
        copy_lines.extend(["", "Abstract:", abstract])
    if body:
        copy_lines.extend(["", "Body:", body])
    if related_objects:
        copy_lines.append("")
        copy_lines.append(
            "Related Objects: "
            + ", ".join(
                f"{r['catalog']} {r['name']}"
                + (f" ({r['obj_type']})" if r.get("obj_type") else "")
                for r in related_objects
            )
        )

    return {
        "title": title,
        "astronote_type": eff_type,
        "source_group": eff_group,
        "keywords": keywords,
        "authors": formatted_authors or None,
        "abstract": abstract,
        "body": body,
        "related_objects": related_objects,
        "webform_url": TNS_ASTRONOTE_WEBFORM_URL,
        "copy_text": "\n".join(copy_lines).strip(),
    }
