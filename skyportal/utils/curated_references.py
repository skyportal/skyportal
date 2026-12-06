"""Curated astrophysics citation and paper-summary catalog for SkyPortal agents.

Provides a two-tier, trigger-based reference library decoupled from any single
publishing target (usable by Valency Co-Author, TNS AstroNotes, GCN Circular
drafts, or standalone analysis agents):

- Tier 1 (``tier == "method"``): deterministic method, survey, and software
  citations auto-attached *only* when that diagnostic, instrument, or tool was
  actually used on the source.
- Tier 2 (``tier == "class"``): concise canonical population/archetype packs
  matched to the transient classification (TDE, FBOT/LFBOT, GRB, SN Ia/Ibc,
  SLSN, KN/GW), merged and deduplicated against dynamic literature search hits.
"""

from __future__ import annotations

import copy
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

_CATALOG_PATH = Path(__file__).resolve().parent / "data" / "curated_references.json"
_CITE_BRACKET_RE = re.compile(r"\[(\d+(?:\s*[-,]\s*\d+)*)\]")


def _norm_title(title: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(title or "").lower())


def _norm_arxiv(arxiv_id: str | None) -> str:
    raw = str(arxiv_id or "").strip().lower()
    raw = re.sub(r"^arxiv:", "", raw)
    raw = re.sub(r"v\d+$", "", raw)
    return raw


def _norm_bibcode(bibcode: str | None) -> str:
    return str(bibcode or "").strip().lower()


@lru_cache(maxsize=4)
def _load_default_catalog() -> tuple[dict[str, Any], ...]:
    with _CATALOG_PATH.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    if not isinstance(raw, list):
        raise ValueError("curated_references.json must contain a JSON array")
    return tuple(raw)


def load_curated_references(
    *,
    extra_entries: list[dict[str, Any]] | None = None,
    extra_paths: list[str | Path] | None = None,
) -> list[dict[str, Any]]:
    """Load the built-in curated catalog plus optional instance/group overrides."""
    by_key: dict[str, dict[str, Any]] = {}
    ordered_keys: list[str] = []

    def _add(item: dict[str, Any]) -> None:
        if not isinstance(item, dict) or not item.get("title"):
            return
        key = str(item.get("key") or _norm_title(item.get("title"))[:32])
        if key not in by_key:
            ordered_keys.append(key)
        by_key[key] = copy.deepcopy(item)

    for entry in _load_default_catalog():
        _add(entry)

    for p in extra_paths or []:
        path = Path(p)
        if not path.is_file():
            continue
        with path.open("r", encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, list):
            for entry in loaded:
                _add(entry)

    for entry in extra_entries or []:
        _add(entry)

    return [by_key[k] for k in ordered_keys]


def _classify_tags_from_facts(facts: dict[str, Any]) -> list[str]:
    """Infer transient-class tags (``class:*``) from classifications and diagnostics."""
    tags: list[str] = []

    def _add(tag: str) -> None:
        if tag not in tags:
            tags.append(tag)

    cls_names = [
        str(c.get("classification") or "").lower()
        for c in (facts.get("classifications") or [])
    ]
    joined_cls = " ".join(cls_names)

    if "tde" in joined_cls or "tidal" in joined_cls:
        _add("class:tde")
    if "fbot" in joined_cls or "lfbot" in joined_cls or "fast blue" in joined_cls:
        _add("class:fbot")
    if (
        "grb" in joined_cls
        or "afterglow" in joined_cls
        or facts.get("grb_prompt")
        or (facts.get("diagnostics") or {}).get("jet_break")
    ):
        _add("class:grb")
    if "slsn" in joined_cls or "superluminous" in joined_cls:
        _add("class:slsn")
    if re.search(r"\bsn\s*ia\b|\bia\b", joined_cls):
        _add("class:sn_ia")
    if re.search(r"\b(?:sn\s*)?i[bc]\b|ic-bl|stripped", joined_cls):
        _add("class:sn_ibc")
    if "kilonova" in joined_cls or re.search(r"\bkn\b", joined_cls):
        _add("class:kn")

    # GCN event tags (GW vs GRB)
    for g in facts.get("gcn_events") or []:
        g_tags = " ".join(str(t).lower() for t in (g.get("tags") or []))
        if "gw" in g_tags or "bns" in g_tags or "nsbh" in g_tags:
            _add("class:gw")
            _add("class:kn")
        if "grb" in g_tags or "fermi" in g_tags or "swift" in g_tags:
            _add("class:grb")

    # GCN-event report facts (extract_gcn_event_facts)
    if facts.get("dateobs") and not facts.get("obj_id"):
        g_tags = " ".join(str(t).lower() for t in (facts.get("tags") or []))
        aliases_txt = " ".join(str(a).lower() for a in (facts.get("aliases") or []))
        if (
            "gw" in g_tags
            or "bns" in g_tags
            or "nsbh" in g_tags
            or "lvc" in g_tags
            or "lvk" in g_tags
        ):
            _add("class:gw")
            _add("class:kn")
        if "grb" in g_tags or "fermi" in g_tags:
            _add("class:grb")
        if "icecube" in g_tags or "neutrino" in g_tags or "icecube" in aliases_txt:
            _add("class:neutrino")
            _add("class:icecube")

    # Fallback inference from diagnostics when unclassified
    if not tags:
        host_spec = facts.get("host_spectroscopy") or {}
        if host_spec.get("is_nuclear_or_tde") and host_spec.get("is_featureless"):
            _add("class:tde")
        cd = (facts.get("diagnostics") or {}).get("characteristic_duration") or {}
        t_half = cd.get("t_half_rest_days")
        bb_evo = (facts.get("diagnostics") or {}).get("blackbody_evolution") or {}
        t_pk = bb_evo.get("peak_temperature_k")
        if (
            t_half is not None
            and t_half <= 12.0
            and t_pk is not None
            and t_pk >= 15000.0
        ):
            _add("class:fbot")

    return tags


def detect_reference_tags(facts: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Inspect ``facts`` and return ``(method_tags, class_tags)`` actually triggered."""
    method_tags: list[str] = ["software:skyportal"]

    def _add_m(tag: str) -> None:
        if tag not in method_tags:
            method_tags.append(tag)

    if facts.get("ebv") is not None:
        _add_m("method:mw_extinction")

    diag = facts.get("diagnostics") or {}
    if diag.get("jet_break"):
        _add_m("method:jet_break")
    if diag.get("blackbody_evolution") or diag.get("blackbody"):
        _add_m("method:ccm89_extinction")
    if diag.get("arnett_ejecta"):
        _add_m("method:arnett_ejecta")

    if facts.get("grb_prompt"):
        _add_m("method:amati_plane")

    smbh = facts.get("smbh") or {}
    if smbh.get("log_mbh_sigma") is not None:
        _add_m("method:smbh_sigma")
    if smbh.get("log_mbh_mgal") is not None:
        _add_m("method:smbh_mgal")

    host_spec = facts.get("host_spectroscopy") or {}
    if host_spec:
        _add_m("method:ccm89_extinction")
        if host_spec.get("oiii_5007_limit_erg_s") is not None or host_spec.get(
            "oiii_5007_detected"
        ):
            _add_m("method:oiii_agn")
        if host_spec.get("wise_w1_minus_w2") is not None:
            _add_m("method:wise_agn")
        hsf = host_spec.get("host_star_formation") or {}
        if hsf.get("metallicity_12_log_oh_o3n2") is not None:
            _add_m("method:o3n2_metallicity")
        if hsf.get("sfr_halpha_msun_yr") is not None:
            _add_m("method:halpha_sfr")

    xr = facts.get("xray_radio_diagnostics") or {}
    if xr:
        rj = xr.get("radio_jet_constraints") or {}
        if (
            rj.get("fp_predicted_log_lr") is not None
            or rj.get("fp_predicted_log_l_r") is not None
        ):
            _add_m("method:bh_fundamental_plane")
        if rj.get("j1644_like_jet_disfavored") is not None:
            _add_m("method:radio_jet_j1644")

    if facts.get("radio_ssa_evolution"):
        _add_m("method:radio_ssa")

    mw = facts.get("multiwavelength") or {}
    if mw.get("equipartition"):
        _add_m("method:radio_equipartition")

    # Instruments & software actually present in data/analyses
    phot_summary = facts.get("photometry_summary") or {}
    insts = " ".join(
        str(x).lower()
        for x in (facts.get("instruments") or phot_summary.get("instruments") or [])
    )
    filts = " ".join(
        str(b.get("filter") or "").lower()
        for b in (facts.get("bands") or phot_summary.get("by_band") or [])
    )
    if "ztf" in insts or "ztf" in filts:
        _add_m("instrument:ztf")
    host_ctx = facts.get("host_context") or {}
    for cm in host_ctx.get("catalog_crossmatches") or []:
        cm_l = str(cm).lower()
        if "photo-z" in cm_l and ("legacy" in cm_l or "ls" in cm_l or "desi" in cm_l):
            _add_m("method:legacy_photoz")
    for obs in facts.get("executed_observations") or []:
        if "ztf" in str(obs.get("instrument") or "").lower():
            _add_m("instrument:ztf")
            _add_m("method:ztf_vetting")
    if facts.get("circular_archetype") == "spectroscopy":
        _add_m("method:spectroscopy_reduction")
    for cand in facts.get("candidates") or []:
        if cand.get("pre_trigger_detections"):
            _add_m("method:ztf_fp")
            evidence = (
                f"{cand['pre_trigger_detections']} {cand.get('explanation') or ''}"
            )
            if "atlas" in evidence.lower():
                _add_m("method:atlas_fp")

    for anl in facts.get("analyses") or []:
        sname = str(anl.get("service_name") or "").lower()
        model = str(anl.get("model") or "").lower()
        if "redback" in sname or "redback" in model:
            _add_m("software:redback")
        if "snid" in sname or "snid" in model:
            _add_m("software:snid")

    class_tags = _classify_tags_from_facts(facts)
    return method_tags, class_tags


def _to_literature_item(entry: dict[str, Any]) -> dict[str, Any]:
    tier = entry.get("tier") or "class"
    return {
        "title": str(entry.get("title") or "").strip(),
        "year": str(entry.get("year") or "").strip() or None,
        "journal": entry.get("journal"),
        "bibcode": entry.get("bibcode"),
        "arxiv_id": entry.get("arxiv_id"),
        "valency_id": None,
        "url": (
            f"https://arxiv.org/abs/{entry['arxiv_id']}"
            if entry.get("arxiv_id")
            else (
                f"https://ui.adsabs.harvard.edu/abs/{entry['bibcode']}"
                if entry.get("bibcode")
                else None
            )
        ),
        "authors": list(entry.get("authors") or [])[:4],
        "abstract": str(entry.get("summary") or "").strip() or None,
        "source": "curated_method" if tier == "method" else "curated_class",
        "curated_key": entry.get("key"),
        "tags": list(entry.get("tags") or []),
    }


def select_curated_references(
    facts: dict[str, Any],
    *,
    include_class_refs: bool = True,
    max_class_refs: int = 6,
    extra_entries: list[dict[str, Any]] | None = None,
    extra_paths: list[str | Path] | None = None,
) -> list[dict[str, Any]]:
    """Select relevant Tier 1 (method/instrument) + Tier 2 (class) citations for ``facts``."""
    catalog = load_curated_references(
        extra_entries=extra_entries, extra_paths=extra_paths
    )
    method_tags, class_tags = detect_reference_tags(facts)
    method_set = set(method_tags)
    class_set = set(class_tags)

    selected_methods: list[dict[str, Any]] = []
    selected_classes: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for entry in catalog:
        entry_tags = set(entry.get("tags") or [])
        key = str(entry.get("key") or _norm_title(entry.get("title")))
        if entry_tags & method_set:
            if key not in seen_keys:
                seen_keys.add(key)
                item = _to_literature_item(entry)
                item["source"] = "curated_method"
                selected_methods.append(item)

    if include_class_refs and class_set:
        for entry in catalog:
            if len(selected_classes) >= max_class_refs:
                break
            entry_tags = set(entry.get("tags") or [])
            key = str(entry.get("key") or _norm_title(entry.get("title")))
            if entry_tags & class_set and key not in seen_keys:
                seen_keys.add(key)
                item = _to_literature_item(entry)
                item["source"] = "curated_class"
                selected_classes.append(item)

    return selected_methods + selected_classes


def merge_literature_references(
    dynamic_literature: list[dict[str, Any]] | None,
    curated_literature: list[dict[str, Any]] | None,
    *,
    max_total: int = 24,
) -> list[dict[str, Any]]:
    """Merge dynamic search hits (e.g. Valency Bond / ADS) with curated references.

    Deduplicates cleanly on normalized arXiv ID, ADS bibcode, or ``(year, title)``.
    Dynamic hits appear first so object-specific papers keep low citation numbers,
    followed by triggered Tier 1 method refs and Tier 2 canonical class refs.
    """
    merged: list[dict[str, Any]] = []
    seen_arxiv: set[str] = set()
    seen_bib: set[str] = set()
    seen_title: set[tuple[str, str]] = set()

    def _is_dup(item: dict[str, Any]) -> bool:
        ax = _norm_arxiv(item.get("arxiv_id"))
        bib = _norm_bibcode(item.get("bibcode"))
        tt = (str(item.get("year") or "").strip(), _norm_title(item.get("title")))
        if ax and ax in seen_arxiv:
            return True
        if bib and bib in seen_bib:
            return True
        if tt[1] and tt in seen_title:
            return True
        if ax:
            seen_arxiv.add(ax)
        if bib:
            seen_bib.add(bib)
        if tt[1]:
            seen_title.add(tt)
        return False

    for seq in (dynamic_literature or [], curated_literature or []):
        for item in seq:
            if not isinstance(item, dict) or not item.get("title"):
                continue
            if _is_dup(item):
                continue
            merged.append(copy.deepcopy(item))
            if len(merged) >= max_total:
                return merged
    return merged


def _expand_citation_indices(token: str) -> list[int]:
    out: list[int] = []
    for part in token.split(","):
        part = part.strip()
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            if lo_s.strip().isdigit() and hi_s.strip().isdigit():
                lo, hi = int(lo_s.strip()), int(hi_s.strip())
                if 1 <= lo <= hi <= 200:
                    out.extend(range(lo, hi + 1))
        elif part.isdigit():
            out.append(int(part))
    return out


def prune_and_renumber_references(
    draft: dict[str, Any],
    literature: list[dict[str, Any]],
    *,
    keep_method_refs: bool = True,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Keep only cited references (plus optionally Tier 1 method refs) and renumber ``[1..K]``."""
    if not literature:
        return copy.deepcopy(draft), []

    updated = copy.deepcopy(draft)
    texts = [str(updated.get("abstract") or ""), str(updated.get("body") or "")]
    for v in (updated.get("sections") or {}).values():
        texts.append(str(v or ""))
    full_text = "\n".join(texts)

    cited_indices: set[int] = set()
    for match in _CITE_BRACKET_RE.finditer(full_text):
        for idx in _expand_citation_indices(match.group(1)):
            if 1 <= idx <= len(literature):
                cited_indices.add(idx)

    kept_old_indices: list[int] = []
    for idx, paper in enumerate(literature, start=1):
        is_method = paper.get("source") == "curated_method"
        if idx in cited_indices or (keep_method_refs and is_method):
            kept_old_indices.append(idx)

    if not kept_old_indices:
        return updated, []

    old_to_new = {
        old_idx: new_idx for new_idx, old_idx in enumerate(kept_old_indices, start=1)
    }

    def _remap_text(text: str) -> str:
        def _repl(match: re.Match[str]) -> str:
            orig = _expand_citation_indices(match.group(1))
            mapped = [old_to_new[i] for i in orig if i in old_to_new]
            if not mapped:
                return match.group(0)
            dedup = sorted(set(mapped))
            return "[" + ", ".join(str(i) for i in dedup) + "]"

        return _CITE_BRACKET_RE.sub(_repl, text)

    for key in ("abstract", "body"):
        if isinstance(updated.get(key), str):
            updated[key] = _remap_text(updated[key])
    if isinstance(updated.get("sections"), dict):
        updated["sections"] = {
            k: _remap_text(v) if isinstance(v, str) else v
            for k, v in updated["sections"].items()
        }

    pruned_lit = [copy.deepcopy(literature[i - 1]) for i in kept_old_indices]
    return updated, pruned_lit


def format_curated_reference_block(literature: list[dict[str, Any]]) -> str:
    """Format a numbered reference list with concise summaries for agent prompts."""
    if not literature:
        return ""
    lines = [
        "Verified References & Curated Paper Summaries (cite inline ONLY by index [1], [2], ...):"
    ]
    for idx, paper in enumerate(literature, start=1):
        auth = ", ".join(paper.get("authors") or []) or "et al."
        yr = f" ({paper['year']})" if paper.get("year") else ""
        ref_id = (
            f"arXiv:{paper['arxiv_id']}"
            if paper.get("arxiv_id")
            else (
                paper.get("bibcode")
                or paper.get("valency_id")
                or paper.get("url")
                or ""
            )
        )
        src_tag = (
            " [method]"
            if paper.get("source") == "curated_method"
            else (" [canonical]" if paper.get("source") == "curated_class" else "")
        )
        summary = paper.get("abstract") or paper.get("summary") or ""
        summary_part = f" — {summary}" if summary else ""
        lines.append(
            f'  [{idx}]{src_tag} {auth}{yr}: "{paper.get("title", "")}" {ref_id}{summary_part}'.strip()
        )
    return "\n".join(lines)


def search_curated_references(
    *,
    query: str | None = None,
    tag: str | None = None,
    tier: str | None = None,
    limit: int = 15,
) -> list[dict[str, Any]]:
    """Search the curated citation & summary catalog by keyword, tag, or tier."""
    catalog = load_curated_references()
    q = (query or "").strip().lower()
    t = (tag or "").strip().lower()
    ti = (tier or "").strip().lower()

    results: list[dict[str, Any]] = []
    for entry in catalog:
        if ti and str(entry.get("tier") or "").lower() != ti:
            continue
        tags_lower = [str(x).lower() for x in (entry.get("tags") or [])]
        if t and not any(t in tg for tg in tags_lower):
            continue
        if q:
            hay = " ".join(
                [
                    str(entry.get("key") or ""),
                    str(entry.get("title") or ""),
                    str(entry.get("summary") or ""),
                    " ".join(str(a) for a in (entry.get("authors") or [])),
                    str(entry.get("year") or ""),
                    str(entry.get("arxiv_id") or ""),
                    " ".join(tags_lower),
                ]
            ).lower()
            if q not in hay:
                continue
        results.append(_to_literature_item(entry))
        if len(results) >= max(1, min(limit, 50)):
            break
    return results
