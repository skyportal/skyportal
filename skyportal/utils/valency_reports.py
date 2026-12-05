"""Multi-messenger (GCN Event) and multi-source (Group / Sample Digest) Valency reports."""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import UTC, datetime
from typing import Any

from .curated_references import (
    format_curated_reference_block,
    merge_literature_references,
    select_curated_references,
)
from .valency import (
    DEFAULT_AI_CREDIT_ROLES,
    MAX_ARCHIVE_BYTES,
    VALENCY_DEFAULT_PRIMARY_FIELD,
    VALENCY_PRIMARY_SUBJECT,
    VALENCY_SUBMIT_URL,
    _author_display_name,
    _call_assistant_endpoint,
    _filter_style,
    _finite,
    _normalize_person_author,
    _strip_json_fences,
    build_cli_v1_answers,
    build_valency_tarball,
    escape_latex,
    format_latex_prose,
    normalize_license,
    render_valency_toml,
    verify_valency_draft,
)

GCN_SECTION_ORDER = (
    ("event_overview", "Trigger Overview and Localization"),
    ("localization_and_followup", "Follow-up Observations and Coverage"),
    ("counterpart_candidates", "Optical Counterpart Candidates and Vetting"),
    ("conclusions_and_followup", "Conclusions and Ongoing Follow-up"),
)

GROUP_SECTION_ORDER = (
    ("sample_overview", "Sample Overview and Selection"),
    ("population_properties", "Population Properties and Demographics"),
    ("notable_objects", "Notable Transients in the Sample"),
    ("summary_and_outlook", "Summary and Follow-up Outlook"),
)

GCN_DRAFT_SYSTEM_PROMPT = """You are an astrophysicist writing a concise, \
publication-ready GCN Circular / Research-Note-style multi-messenger follow-up \
report for Valency Hub.

Rules:
- Ground every date, event ID/alias, localization area, distance estimate, \
probability, observation plan, telescope, candidate coordinate, magnitude, \
redshift, classification, vetting status, and literature citation strictly in \
the Verified Facts provided below. Never invent measurements or citations.
- Write crisp scientific paper prose referring naturally to the event/localization \
table, follow-up coverage table, and candidate table.
- Safe inline LaTeX math ($d_L$, $\\mathrm{deg}^2$, $z$, $M_{\\mathrm{AB}}$) and \
bracketed citations [1], [2] matching listed literature are encouraged.
- Clearly distinguish confirmed counterparts, ambiguous/pending candidates, and \
ruled-out contaminants (explaining why rejected candidates were ruled out).
- Keep the abstract concise and high-level (3-5 sentences), emphasizing event context, headline follow-up coverage, and counterpart status rather than listing individual telescope tallies or raw coordinates.
- Return a single valid JSON object with keys:
  - "title": concise scientific title naming the GCN event / trigger alias
  - "abstract": 3-5 sentence high-level publication abstract
  - "sections": object with string values for:
      "event_overview",
      "localization_and_followup",
      "counterpart_candidates",
      "conclusions_and_followup"
  - "keywords": array of 3-6 short astronomy keywords
  - "version_notes": one-sentence version note
"""

GROUP_DRAFT_SYSTEM_PROMPT = """You are an astrophysicist writing a concise, \
publication-ready sample digest / survey-highlights paper on a curated group of \
astronomical transients for Valency Hub.

Rules:
- Ground every count, date range, object ID, coordinate, redshift, peak magnitude, \
classification, and literature reference strictly in the Verified Facts provided \
below. Never invent measurements or citations.
- Synthesize the population demographics (classification mix, redshift and \
luminosity distribution, standout individual events) and refer naturally to the \
sample summary table, object catalog table, and comparative light-curve grid figure.
- Safe inline LaTeX math ($z$, $M_{\\mathrm{AB}}$) and bracketed citations [1], [2] \
matching listed literature are encouraged.
- Keep the abstract concise and high-level (3-5 sentences), highlighting population takeaways and standout transients rather than reciting full catalog counts or coordinates.
- Return a single valid JSON object with keys:
  - "title": concise scientific title naming the group / sample digest
  - "abstract": 3-5 sentence high-level publication abstract
  - "sections": object with string values for:
      "sample_overview",
      "population_properties",
      "notable_objects",
      "summary_and_outlook"
  - "keywords": array of 3-6 short astronomy keywords
  - "version_notes": one-sentence version note
"""


def _run_assistant_json(
    system_prompt: str,
    user_prompt: str,
    assistant_cfg: dict[str, Any] | None,
) -> tuple[dict[str, Any], str]:
    cfg = assistant_cfg or {}
    base_url = cfg.get("base_url")
    if not base_url:
        raise RuntimeError("Assistant base_url is not configured")

    endpoints = [
        {
            "base_url": base_url,
            "model": cfg.get("model") or "",
            "api_key": cfg.get("api_key") or "",
            "temperature": cfg.get("temperature"),
        }
    ]
    raw_fallbacks = cfg.get("fallback")
    if isinstance(raw_fallbacks, dict):
        raw_fallbacks = [raw_fallbacks]
    if isinstance(raw_fallbacks, list):
        for fb in raw_fallbacks:
            if isinstance(fb, dict) and fb.get("base_url"):
                endpoints.append(
                    {
                        "base_url": fb["base_url"],
                        "model": fb.get("model") or "",
                        "api_key": fb.get("api_key") or "",
                        "temperature": fb.get("temperature"),
                    }
                )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    thinking = bool(cfg.get("thinking", False))
    timeout = float(cfg.get("request_timeout", 120))
    last_exc: Exception | None = None
    for ep in endpoints:
        try:
            raw = _call_assistant_endpoint(
                ep, messages, thinking=thinking, timeout=timeout
            )
            parsed = json.loads(_strip_json_fences(raw))
            if isinstance(parsed, dict):
                return parsed, str(ep.get("model") or "SkyPortal Assistant")
            raise RuntimeError("Assistant response was not a JSON object")
        except Exception as exc:
            last_exc = exc
    raise RuntimeError(f"Assistant drafting failed: {last_exc}")


# ---------------------------------------------------------------------------
# GCN Event / Multi-Messenger Follow-up Report
# ---------------------------------------------------------------------------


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


def extract_gcn_event_facts(
    gcn_event: dict[str, Any],
    *,
    localizations: list[dict[str, Any]] | None = None,
    observation_plans: list[dict[str, Any]] | None = None,
    executed_observations: list[dict[str, Any]] | None = None,
    prior_circulars: dict[str, str] | list[dict[str, Any]] | None = None,
    candidates: list[dict[str, Any]] | None = None,
    candidate_status_counts: dict[str, int] | None = None,
    literature: list[dict[str, Any]] | None = None,
    include_curated_references: bool = True,
    circular_archetype: str = "auto",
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

    loc_summaries: list[dict[str, Any]] = []
    for loc in localizations or []:
        props = loc.get("properties") if isinstance(loc.get("properties"), dict) else {}
        loc_summaries.append(
            {
                "id": loc.get("id"),
                "localization_name": str(loc.get("localization_name") or "skymap"),
                "area_50_deg2": _finite(props.get("area_50") or loc.get("area_50")),
                "area_90_deg2": _finite(props.get("area_90") or loc.get("area_90")),
                "distmean_mpc": _finite(props.get("distmean") or loc.get("distmean")),
                "diststd_mpc": _finite(props.get("diststd") or loc.get("diststd")),
                "tags": list(loc.get("tags") or []),
            }
        )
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

        cand_summaries.append(
            {
                "obj_id": str(cand.get("obj_id") or cand.get("id") or "unknown"),
                "tns_name": cand.get("tns_name"),
                "status": st,
                "ra": _finite(cand.get("ra")),
                "dec": _finite(cand.get("dec")),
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
    for paper in (literature or [])[:5]:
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

    primary_alias = aliases[0] if aliases else dateobs
    lines = [f"GCN Event: {dateobs} (archetype: {archetype})"]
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
    if loc_summaries:
        lines.append(f"Localizations ({len(loc_summaries)}):")
        for loc in loc_summaries[:4]:
            bits = [loc["localization_name"]]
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
        if cand.get("has_pre_trigger_detection"):
            bits.append(f"PRE-TRIGGER FP: {cand['pre_trigger_detections']}")
        if cand.get("catalog_flags"):
            bits.append(f"flags={','.join(cand['catalog_flags'])}")
        if cand.get("explanation"):
            bits.append(f"reason: {cand['explanation']}")
        lines.append("  - " + " ".join(bits))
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
        "aliases": aliases,
        "tags": tags,
        "circular_archetype": archetype,
        "properties": properties,
        "prior_circulars": circular_summaries,
        "localizations": loc_summaries,
        "executed_observations": exec_summaries,
        "observation_plans": plan_summaries,
        "candidates": cand_summaries,
        "n_candidates": n_candidates,
        "status_counts": status_counts,
        "literature": lit_summaries,
        "existing_summary": summary_text or None,
        "facts_lines": lines,
        "facts_text": "\n".join(f"- {line}" for line in lines),
    }


def build_gcn_template_draft(
    facts: dict[str, Any], *, author_notes: str | None = None
) -> dict[str, Any]:
    """Build an O4 GW / IceCube-aware multi-messenger follow-up report from verified GCN facts."""
    alias = facts["primary_alias"]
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
    rejected_cands = [
        c for c in (facts.get("candidates") or []) if c.get("status") == "rejected"
    ]

    inst_label = (
        exec_obs[0]["instrument"]
        if exec_obs
        else (plans[0]["instrument"] if plans else "Optical Follow-up")
    )
    prefix = (
        alias
        if archetype == "icecube" or alias.lower().startswith("icecube")
        else f"LIGO/Virgo/KAGRA {alias}"
        if alias.startswith(("S2", "GW"))
        else alias
    )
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
            if active_cands
            else f"{prefix}: No Candidate Transients from {inst_label}"
        )
    else:
        title = (
            f"{prefix}: Candidates from {inst_label}"
            if active_cands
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
            f"We observed the localization region of {alias}{trig_gcn} with "
            f"{ex0['instrument']}, " + ", ".join(cov_bits) + "."
            if cov_bits
            else f"We observed the localization region of {alias}{trig_gcn} with {ex0['instrument']}."
        )
    else:
        exec_sentence = (
            f"We report public optical follow-up and candidate vetting for "
            f"{alias}{trig_gcn} (UTC {dateobs})."
        )

    abstract = (
        f"{exec_sentence}{loc_bit} "
        f"We summarize {n_cands} crossmatched optical candidate(s): "
        f"{len(active_cands)} active ({counts.get('confirmed', 0)} confirmed, "
        f"{counts.get('ambiguous', 0)} ambiguous, {counts.get('pending', 0)} pending) "
        f"and {len(rejected_cands)} rejected."
    )

    overview = [
        f"Trigger {alias}{trig_gcn} occurred at {dateobs} UTC."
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
    if active_cands:
        cand_lines.append(
            f"{len(active_cands)} active optical counterpart candidate(s) remain inside the "
            f"localization region ({', '.join(c.get('tns_name') or c['obj_id'] for c in active_cands[:6])})."
        )
    else:
        cand_lines.append(
            "No viable new optical counterpart candidates remain after alert filtering and forced-photometry vetting."
        )
    if rejected_cands:
        cand_lines.append(
            f"{len(rejected_cands)} candidate(s) were disfavored based on pre-trigger forced photometry, "
            f"host/spectroscopic distance tension against the localization, or catalog crossmatches."
        )
    if author_notes and author_notes.strip():
        cand_lines.append(author_notes.strip())

    conclusions = (
        "Continued photometric and spectroscopic follow-up of remaining active candidates "
        "is encouraged to establish or rule out an electromagnetic counterpart."
        if active_cands
        else "Based on our executed coverage and vetting, we disfavor the listed rejected candidates as counterparts."
    )

    keywords = ["multi-messenger astronomy", "GCN follow-up", alias, archetype]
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


def draft_gcn_valency_analysis(
    facts: dict[str, Any],
    assistant_cfg: dict[str, Any] | None = None,
    *,
    use_assistant: bool = True,
    author_notes: str | None = None,
) -> dict[str, Any]:
    """Draft a GCN Event follow-up report via SkyPortal Assistant or template fallback."""
    fallback = build_gcn_template_draft(facts, author_notes=author_notes)
    if not use_assistant or not (assistant_cfg or {}).get("base_url"):
        return fallback

    user_parts = [
        f"Draft a multi-messenger GCN follow-up report for {facts['primary_alias']} ({facts['dateobs']}) using ONLY these verified facts:",
        facts["facts_text"],
    ]
    if author_notes and author_notes.strip():
        user_parts.append(f"Author guidance: {author_notes.strip()}")
    parsed, used_model = _run_assistant_json(
        GCN_DRAFT_SYSTEM_PROMPT, "\n\n".join(user_parts), assistant_cfg
    )
    raw_sections = (
        parsed.get("sections") if isinstance(parsed.get("sections"), dict) else {}
    )
    sections = {
        key: (
            str(raw_sections[key]).strip()
            if isinstance(raw_sections.get(key), str) and raw_sections[key].strip()
            else fallback["sections"][key]
        )
        for key, _ in GCN_SECTION_ORDER
    }
    keywords = (
        [str(k).strip() for k in parsed["keywords"] if str(k).strip()][:8]
        if isinstance(parsed.get("keywords"), list)
        else []
    ) or fallback["keywords"]
    return {
        "title": (
            str(parsed["title"]).strip()
            if isinstance(parsed.get("title"), str) and parsed["title"].strip()
            else fallback["title"]
        ),
        "abstract": (
            str(parsed["abstract"]).strip()
            if isinstance(parsed.get("abstract"), str) and parsed["abstract"].strip()
            else fallback["abstract"]
        ),
        "sections": sections,
        "keywords": keywords,
        "version_notes": (
            str(parsed["version_notes"]).strip()
            if isinstance(parsed.get("version_notes"), str)
            and parsed["version_notes"].strip()
            else fallback["version_notes"]
        ),
        "draft_mode": "assistant",
        "assistant_model": used_model,
        "machine_contribution": {
            "used_ai": True,
            "statement": (
                f"Initial GCN follow-up report drafted via SkyPortal Assistant ({used_model}) "
                "from deterministic SkyPortal event summaries and reviewed by the authors."
            ),
            "tools": [
                {
                    "name": f"SkyPortal Assistant ({used_model})",
                    "roles": list(DEFAULT_AI_CREDIT_ROLES),
                }
            ],
        },
    }


def render_gcn_valency_latex(
    draft: dict[str, Any],
    facts: dict[str, Any],
    *,
    authors: list[dict[str, Any]] | None = None,
    license_name: str = "CC-BY-4.0",
    acknowledgments: str | None = None,
    date_utc: str | None = None,
) -> tuple[str, int]:
    """Render LaTeX manuscript for a GCN Event follow-up report; returns (latex, n_tables)."""
    norm_authors = [
        _normalize_person_author(a, is_first=(i == 0))
        for i, a in enumerate(authors or [{"name": "SkyPortal Collaboration"}])
    ]
    author_tex = r" \and ".join(
        escape_latex(_author_display_name(a))
        + (
            rf" \\ \small {escape_latex(', '.join(aff['name'] for aff in a['affiliations']))}"
            if a.get("affiliations")
            else ""
        )
        for a in norm_authors
    )
    n_lit = len(facts.get("literature") or [])
    resolved_date_utc = (
        date_utc.strip()
        if isinstance(date_utc, str) and date_utc.strip()
        else datetime.now(UTC).strftime("%Y-%m-%d")
    )
    keywords_tex = ", ".join(escape_latex(k) for k in (draft.get("keywords") or []))
    n_tables = 0

    lines = [
        r"\documentclass[11pt]{article}",
        r"\usepackage[margin=1in]{geometry}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{booktabs}",
        r"\usepackage{graphicx}",
        r"\usepackage[hidelinks]{hyperref}",
        "",
        rf"\title{{{escape_latex(draft['title'])}}}",
        rf"\author{{{author_tex}}}",
        rf"\date{{{escape_latex(resolved_date_utc)}}}",
        "",
        r"\begin{document}",
        r"\maketitle",
        "",
        r"\begin{abstract}",
        format_latex_prose(draft["abstract"], n_literature=n_lit),
        r"\end{abstract}",
        "",
    ]
    if keywords_tex:
        lines.extend([rf"\noindent\textbf{{Keywords:}} {keywords_tex}", ""])

    for key, heading in GCN_SECTION_ORDER:
        body = (draft.get("sections") or {}).get(key) or ""
        if body.strip():
            lines.append(rf"\section{{{escape_latex(heading)}}}")
            lines.append(format_latex_prose(body.strip(), n_literature=n_lit))
            lines.append("")

        if key == "event_overview":
            n_tables += 1
            prop_rows = [("Event UTC", facts["dateobs"])]
            if facts.get("aliases"):
                prop_rows.append(("Aliases", ", ".join(facts["aliases"][:4])))
            if facts.get("tags"):
                prop_rows.append(("Tags", ", ".join(facts["tags"][:6])))
            for loc in (facts.get("localizations") or [])[:2]:
                desc = loc["localization_name"]
                if loc.get("area_90_deg2") is not None:
                    desc += f" (90\\% area: {loc['area_90_deg2']:.1f} deg^2)"
                if loc.get("distmean_mpc") is not None:
                    desc += f", d_L={loc['distmean_mpc']:.0f} Mpc"
                prop_rows.append(("Localization", desc))
            lines.extend(
                [
                    r"\begin{table}[htbp]",
                    r"\centering",
                    rf"\caption{{Trigger and localization summary for {escape_latex(facts['primary_alias'])}.}}",
                    r"\label{tab:gcn_event}",
                    r"\begin{tabular}{ll}",
                    r"\toprule",
                    r"Property & Value \\",
                    r"\midrule",
                ]
            )
            for k, v in prop_rows:
                lines.append(rf"{escape_latex(k)} & {escape_latex(str(v))} \\")
            lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])

        elif key == "localization_and_followup" and facts.get("observation_plans"):
            n_tables += 1
            lines.extend(
                [
                    r"\begin{table}[htbp]",
                    r"\centering",
                    rf"\caption{{Follow-up observation plans for {escape_latex(facts['primary_alias'])}.}}",
                    r"\label{tab:gcn_plans}",
                    r"\begin{tabular}{llccc}",
                    r"\toprule",
                    r"Instrument & Status & Prob. (\%) & Area ($\mathrm{deg}^2$) & $N_{\mathrm{obs}}$ \\",
                    r"\midrule",
                ]
            )
            for pl in facts["observation_plans"][:10]:
                prob_s = (
                    f"{pl['probability'] * 100:.1f}"
                    if pl.get("probability") is not None
                    else "--"
                )
                area_s = (
                    f"{pl['area_deg2']:.1f}"
                    if pl.get("area_deg2") is not None
                    else "--"
                )
                nobs_s = (
                    str(pl["num_observations"])
                    if pl.get("num_observations") is not None
                    else "--"
                )
                lines.append(
                    rf"{escape_latex(pl['instrument'])} & {escape_latex(pl['status'])} & "
                    rf"{prob_s} & {area_s} & {nobs_s} \\"
                )
            lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])

        elif key == "counterpart_candidates" and facts.get("candidates"):
            n_tables += 1
            lines.extend(
                [
                    r"\begin{table}[htbp]",
                    r"\centering",
                    rf"\caption{{Crossmatched optical counterpart candidates for {escape_latex(facts['primary_alias'])}.}}",
                    r"\label{tab:gcn_candidates}",
                    r"\begin{tabular}{llllp{5.5cm}}",
                    r"\toprule",
                    r"Object & Status & Class & $z$ / Peak Mag & Notes / Vetting \\",
                    r"\midrule",
                ]
            )
            for cand in facts["candidates"][:25]:
                name = cand["obj_id"]
                if cand.get("tns_name"):
                    name += f" ({cand['tns_name']})"
                zmag_bits = []
                if cand.get("redshift") is not None:
                    zmag_bits.append(f"z={cand['redshift']:.4f}")
                if cand.get("peak_mag") is not None:
                    zmag_bits.append(f"{cand['peak_mag']:.2f}")
                note = cand.get("explanation") or cand.get("notes") or "--"
                lines.append(
                    rf"{escape_latex(name)} & {escape_latex(cand['status'])} & "
                    rf"{escape_latex(str(cand.get('classification') or '--')[:24])} & "
                    rf"{escape_latex(', '.join(zmag_bits) or '--')} & "
                    rf"{escape_latex(str(note)[:140])} \\"
                )
            lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])

    mc = draft.get("machine_contribution") or {}
    lines.extend(
        [
            r"\section*{Machine Contribution Statement}",
            escape_latex(
                mc.get("statement")
                or "No AI tools were used to generate the text of this manuscript."
            ),
            "",
            r"\section*{Acknowledgments}",
            escape_latex(
                acknowledgments.strip()
                if acknowledgments and acknowledgments.strip()
                else f"Prepared with SkyPortal and released under {normalize_license(license_name)}."
            ),
            "",
        ]
    )

    lit = facts.get("literature") or []
    if lit:
        lines.append(r"\begin{thebibliography}{9}")
        for idx, paper in enumerate(lit, start=1):
            auth = ", ".join(paper.get("authors") or []) or "Valency Bond Literature"
            yr = f" ({paper['year']})" if paper.get("year") else ""
            title = paper.get("title") or "Untitled"
            ref_id = f" arXiv:{paper['arxiv_id']}." if paper.get("arxiv_id") else ""
            lines.append(
                rf"\bibitem{{ref{idx}}} {escape_latex(auth)}{escape_latex(yr)}, "
                rf"\textit{{{escape_latex(title)}}}.{escape_latex(ref_id)}"
            )
        lines.extend([r"\end{thebibliography}", ""])

    lines.extend([r"\end{document}", ""])
    return "\n".join(lines), n_tables


def build_gcn_valency_bundle(
    draft: dict[str, Any],
    facts: dict[str, Any],
    *,
    authors: list[dict[str, Any]] | None = None,
    license_name: str = "CC-BY-4.0",
    primary_field: str = VALENCY_DEFAULT_PRIMARY_FIELD,
    secondary_fields: list[str] | None = None,
    topics: list[str] | None = None,
    acknowledgments: str | None = None,
    submit_url: str = VALENCY_SUBMIT_URL,
) -> dict[str, Any]:
    """Package a GCN Event multi-messenger follow-up report for Valency Hub."""
    norm_license = normalize_license(license_name)
    latex, n_tables = render_gcn_valency_latex(
        draft,
        facts,
        authors=authors,
        license_name=norm_license,
        acknowledgments=acknowledgments,
    )
    verification = verify_valency_draft(draft, facts, n_tables=n_tables, n_figures=0)
    answers = build_cli_v1_answers(
        draft,
        facts,
        authors=authors,
        license_name=norm_license,
        primary_field=primary_field,
        secondary_fields=secondary_fields,
        topics=topics,
    )
    valency_toml = render_valency_toml(draft, answers, tex_path="main.tex")

    manuscript_files: dict[str, bytes] = {
        "main.tex": latex.encode("utf-8"),
        "ancillary/gcn_facts.json": json.dumps(facts, indent=2, default=str).encode(
            "utf-8"
        ),
    }
    if facts.get("candidates"):
        csv_buf = io.StringIO()
        fields = [
            "obj_id",
            "tns_name",
            "status",
            "ra",
            "dec",
            "redshift",
            "peak_mag",
            "peak_filter",
            "classification",
            "explanation",
        ]
        writer = csv.DictWriter(csv_buf, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for c in facts["candidates"]:
            writer.writerow({k: c.get(k) for k in fields})
        manuscript_files["ancillary/candidates.csv"] = csv_buf.getvalue().encode(
            "utf-8"
        )

    tarball = build_valency_tarball(manuscript_files)
    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", facts["primary_alias"])
    metadata = {
        "submit_url": submit_url,
        "title": draft["title"],
        "abstract": draft["abstract"],
        "authors": answers["authors"],
        "license": norm_license,
        "primary_subject": VALENCY_PRIMARY_SUBJECT,
        "fields": answers["fields"],
        "keywords": answers["keywords"],
        "version_notes": answers.get("version_notes") or "",
        "machine_contribution": draft.get("machine_contribution")
        or {"used_ai": False, "statement": "", "tools": []},
        "ancillary_files": sorted(
            p for p in manuscript_files if p.startswith("ancillary/")
        ),
        "archive_sha256": tarball["sha256"],
        "gcn_dateobs": facts["dateobs"],
        "generated_at_utc": datetime.now(UTC).isoformat(),
    }

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("valency.toml", valency_toml.encode("utf-8"))
        zf.writestr(
            "valency_metadata.json", json.dumps(metadata, indent=2).encode("utf-8")
        )
        for path, raw in sorted(manuscript_files.items()):
            zf.writestr(path, raw)
    bundle_bytes = zip_buf.getvalue()
    if len(bundle_bytes) > MAX_ARCHIVE_BYTES:
        raise ValueError("Valency ZIP bundle exceeds the 50 MiB limit.")

    return {
        "filename": f"valency_gcn_{safe_id}.zip",
        "dir_name": f"valency_gcn_{safe_id}",
        "bundle_bytes": bundle_bytes,
        "size_bytes": len(bundle_bytes),
        "tarball": tarball,
        "latex": latex,
        "valency_toml": valency_toml,
        "answers": answers,
        "metadata": metadata,
        "verification": verification,
    }


# ---------------------------------------------------------------------------
# Group / Sample Digest Report
# ---------------------------------------------------------------------------


def render_sample_grid_png(
    group_name: str,
    source_entries: list[dict[str, Any]],
) -> bytes | None:
    """Render a comparative multi-object light-curve grid (up to 6 sources)."""
    plottable = []
    for entry in source_entries or []:
        dets = [
            p
            for p in (entry.get("photometry") or [])
            if _finite(p.get("mjd")) is not None and _finite(p.get("mag")) is not None
        ]
        if len(dets) >= 2:
            plottable.append((entry, dets))
        if len(plottable) >= 6:
            break
    if not plottable:
        return None

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    n = len(plottable)
    ncols = 3 if n >= 3 else n
    nrows = (n + ncols - 1) // ncols
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(3.6 * ncols, 2.8 * nrows), dpi=190, squeeze=False
    )
    fallback_palette = list(plt.get_cmap("tab20").colors)

    for idx in range(nrows * ncols):
        ax = axes[idx // ncols][idx % ncols]
        if idx >= n:
            ax.axis("off")
            continue
        entry, dets = plottable[idx]
        t0 = min(float(p["mjd"]) for p in dets)
        filters = sorted({str(p.get("filter") or "unknown") for p in dets})
        used_pairs: set[tuple[Any, str]] = set()
        for f_idx, filt in enumerate(filters):
            color, marker = _filter_style(filt, f_idx, fallback_palette, used_pairs)
            pts = [p for p in dets if str(p.get("filter") or "unknown") == filt]
            xs = [float(p["mjd"]) - t0 for p in pts]
            mags = [float(p["mag"]) for p in pts]
            errs = [
                e if (e is not None and 0.0 < e <= 2.0) else 0.0
                for e in (_finite(p.get("magerr")) for p in pts)
            ]
            ax.errorbar(
                xs,
                mags,
                yerr=errs,
                fmt=marker,
                markersize=3.8,
                elinewidth=0.8,
                color=color,
                label=filt,
            )
        ax.invert_yaxis()
        cls_tag = f" ({entry['classification']})" if entry.get("classification") else ""
        ax.set_title(f"{entry['obj_id']}{cls_tag}"[:34], fontsize=8.8)
        ax.set_xlabel("Days since 1st det.", fontsize=7.8)
        ax.set_ylabel("AB mag", fontsize=7.8)
        ax.tick_params(labelsize=7.5)
        ax.grid(True, linestyle=":", alpha=0.4)
        ax.legend(frameon=False, fontsize=6.5, loc="best")

    fig.suptitle(
        f"{group_name} — Representative Sample Light Curves", fontsize=11, y=0.99
    )
    fig.tight_layout(rect=(0.0, 0.0, 1.0, 0.94))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def extract_group_digest_facts(
    group: dict[str, Any],
    source_entries: list[dict[str, Any]],
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    literature: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compile verified population and per-object facts for a Group / Sample Digest."""
    group_id = group.get("id")
    group_name = str(group.get("name") or f"Group {group_id}")
    description = (group.get("description") or "").strip()

    class_counts: dict[str, int] = {}
    redshifts: list[float] = []
    peak_mags: list[float] = []
    catalog: list[dict[str, Any]] = []

    for entry in source_entries:
        cls = entry.get("classification") or "Unclassified"
        class_counts[cls] = class_counts.get(cls, 0) + 1
        z = _finite(entry.get("redshift"))
        if z is not None:
            redshifts.append(z)
        pm = _finite(entry.get("peak_mag"))
        if pm is not None:
            peak_mags.append(pm)
        catalog.append(
            {
                "obj_id": str(entry.get("obj_id") or entry.get("id") or "unknown"),
                "tns_name": entry.get("tns_name"),
                "ra": _finite(entry.get("ra")),
                "dec": _finite(entry.get("dec")),
                "redshift": round(z, 4) if z is not None else None,
                "peak_mag": round(pm, 2) if pm is not None else None,
                "peak_filter": entry.get("peak_filter"),
                "peak_abs_mag": _finite(entry.get("peak_abs_mag")),
                "classification": cls,
                "n_detections": int(entry.get("n_detections") or 0),
                "n_spectra": int(entry.get("n_spectra") or 0),
            }
        )

    lit_summaries = [
        {
            "title": str(p.get("title") or "")[:260],
            "year": p.get("year"),
            "arxiv_id": p.get("arxiv_id"),
            "authors": list(p.get("authors") or [])[:4],
            "abstract": (p.get("abstract") or "").strip()[:260] or None,
        }
        for p in (literature or [])[:5]
        if p.get("title")
    ]

    lines = [f"Group: {group_name} (ID {group_id})"]
    if description:
        lines.append(f"Group Description: {description}")
    if start_date or end_date:
        lines.append(
            f"Selection Window: {start_date or 'beginning'} to {end_date or 'present'}"
        )
    lines.append(f"Sample Size: {len(catalog)} objects")
    if class_counts:
        breakdown = ", ".join(
            f"{k}: {v}"
            for k, v in sorted(class_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        )
        lines.append(f"Classification Breakdown: {breakdown}")
    if redshifts:
        lines.append(
            f"Redshift Range ({len(redshifts)} with z): z = {min(redshifts):.4f} to {max(redshifts):.4f}"
        )
    if peak_mags:
        lines.append(
            f"Peak Apparent Magnitude Range: {min(peak_mags):.2f} to {max(peak_mags):.2f} AB mag"
        )
    for row in catalog[:25]:
        bits = [row["obj_id"]]
        if row.get("tns_name"):
            bits.append(f"({row['tns_name']})")
        bits.append(f"[{row['classification']}]")
        if row["redshift"] is not None:
            bits.append(f"z={row['redshift']:.4f}")
        if row["peak_mag"] is not None:
            bits.append(
                f"peak={row['peak_mag']:.2f} ({row.get('peak_filter') or 'AB'})"
            )
        bits.append(f"N_det={row['n_detections']}, N_spec={row['n_spectra']}")
        lines.append("  - " + " ".join(bits))

    return {
        "scope": "group_digest",
        "group_id": group_id,
        "group_name": group_name,
        "description": description or None,
        "start_date": start_date,
        "end_date": end_date,
        "n_sources": len(catalog),
        "classification_counts": class_counts,
        "z_min": round(min(redshifts), 4) if redshifts else None,
        "z_max": round(max(redshifts), 4) if redshifts else None,
        "catalog": catalog,
        "literature": lit_summaries,
        "facts_lines": lines,
        "facts_text": "\n".join(f"- {line}" for line in lines),
    }


def build_group_template_draft(
    facts: dict[str, Any], *, author_notes: str | None = None
) -> dict[str, Any]:
    """Build a deterministic sample-digest paper from verified group facts."""
    gname = facts["group_name"]
    n_src = facts["n_sources"]
    counts = facts.get("classification_counts") or {}
    window_txt = (
        f" spanning {facts.get('start_date') or 'start'} to {facts.get('end_date') or 'present'}"
        if facts.get("start_date") or facts.get("end_date")
        else ""
    )

    title = f"Transient Sample Digest: {gname} ({n_src} Objects)"
    top_classes = ", ".join(
        f"{k} ({v})"
        for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
    )
    abstract = (
        f"We present a public time-domain sample digest of {n_src} transient(s) "
        f"compiled from SkyPortal group {gname}{window_txt}. "
        + (
            f"The sample spans classifications including {top_classes}. "
            if top_classes
            else ""
        )
        + (
            f"Spectroscopic/recorded redshifts span z = {facts['z_min']:.4f} to {facts['z_max']:.4f}. "
            if facts.get("z_min") is not None and facts.get("z_max") is not None
            else ""
        )
        + "We summarize population demographics, individual photometric and spectroscopic highlights, and priorities for continued follow-up."
    )

    overview = (
        f"This digest compiles {n_src} public-scoped sources from {gname}{window_txt}. "
        + (facts["description"] if facts.get("description") else "")
    ).strip()

    pop_bits = []
    if top_classes:
        pop_bits.append(f"Recorded classifications are distributed as: {top_classes}.")
    if facts.get("z_min") is not None:
        pop_bits.append(
            f"Sources with known redshifts span z = {facts['z_min']:.4f} to {facts['z_max']:.4f}."
        )
    pop_bits.append(
        "Table 1 and Table 2 summarize the sample demographics and individual catalog entries."
    )

    notable_bits = []
    brightest = [c for c in facts["catalog"] if c.get("peak_mag") is not None]
    brightest.sort(key=lambda c: float(c["peak_mag"]))
    if brightest:
        b = brightest[0]
        notable_bits.append(
            f"The brightest source in the sample is {b['obj_id']} ({b['classification']}), "
            f"reaching {b['peak_mag']:.2f} AB mag."
        )
    if author_notes and author_notes.strip():
        notable_bits.append(author_notes.strip())
    if not notable_bits:
        notable_bits.append(
            "Individual objects and detection counts are listed in Table 2."
        )

    outlook = (
        "Continued spectroscopic classification of unclassified sample members and uniform "
        "multi-band photometric monitoring will improve completeness for population studies."
    )

    return {
        "title": title,
        "abstract": abstract,
        "sections": {
            "sample_overview": overview,
            "population_properties": " ".join(pop_bits),
            "notable_objects": " ".join(notable_bits),
            "summary_and_outlook": outlook,
        },
        "keywords": [
            "time-domain astronomy",
            "transient surveys",
            "sample digest",
            gname[:40],
        ],
        "version_notes": f"Initial sample digest for {gname} exported from SkyPortal.",
        "draft_mode": "template",
        "assistant_model": None,
        "machine_contribution": {
            "used_ai": False,
            "statement": "No AI tools were used to write this draft (generated from structured SkyPortal templates).",
            "tools": [],
        },
    }


def draft_group_valency_analysis(
    facts: dict[str, Any],
    assistant_cfg: dict[str, Any] | None = None,
    *,
    use_assistant: bool = True,
    author_notes: str | None = None,
) -> dict[str, Any]:
    """Draft a Group Sample Digest via SkyPortal Assistant or template fallback."""
    fallback = build_group_template_draft(facts, author_notes=author_notes)
    if not use_assistant or not (assistant_cfg or {}).get("base_url"):
        return fallback

    user_parts = [
        f"Draft a sample digest paper for SkyPortal group '{facts['group_name']}' using ONLY these verified facts:",
        facts["facts_text"],
    ]
    if author_notes and author_notes.strip():
        user_parts.append(f"Author guidance: {author_notes.strip()}")
    parsed, used_model = _run_assistant_json(
        GROUP_DRAFT_SYSTEM_PROMPT, "\n\n".join(user_parts), assistant_cfg
    )
    raw_sections = (
        parsed.get("sections") if isinstance(parsed.get("sections"), dict) else {}
    )
    sections = {
        key: (
            str(raw_sections[key]).strip()
            if isinstance(raw_sections.get(key), str) and raw_sections[key].strip()
            else fallback["sections"][key]
        )
        for key, _ in GROUP_SECTION_ORDER
    }
    keywords = (
        [str(k).strip() for k in parsed["keywords"] if str(k).strip()][:8]
        if isinstance(parsed.get("keywords"), list)
        else []
    ) or fallback["keywords"]
    return {
        "title": (
            str(parsed["title"]).strip()
            if isinstance(parsed.get("title"), str) and parsed["title"].strip()
            else fallback["title"]
        ),
        "abstract": (
            str(parsed["abstract"]).strip()
            if isinstance(parsed.get("abstract"), str) and parsed["abstract"].strip()
            else fallback["abstract"]
        ),
        "sections": sections,
        "keywords": keywords,
        "version_notes": (
            str(parsed["version_notes"]).strip()
            if isinstance(parsed.get("version_notes"), str)
            and parsed["version_notes"].strip()
            else fallback["version_notes"]
        ),
        "draft_mode": "assistant",
        "assistant_model": used_model,
        "machine_contribution": {
            "used_ai": True,
            "statement": (
                f"Initial sample digest drafted via SkyPortal Assistant ({used_model}) "
                "from deterministic SkyPortal group summaries and reviewed by the authors."
            ),
            "tools": [
                {
                    "name": f"SkyPortal Assistant ({used_model})",
                    "roles": list(DEFAULT_AI_CREDIT_ROLES),
                }
            ],
        },
    }


def render_group_valency_latex(
    draft: dict[str, Any],
    facts: dict[str, Any],
    *,
    authors: list[dict[str, Any]] | None = None,
    license_name: str = "CC-BY-4.0",
    acknowledgments: str | None = None,
    has_sample_grid: bool = False,
) -> tuple[str, int]:
    """Render LaTeX manuscript for a Group Sample Digest; returns (latex, n_tables)."""
    norm_authors = [
        _normalize_person_author(a, is_first=(i == 0))
        for i, a in enumerate(authors or [{"name": "SkyPortal Collaboration"}])
    ]
    author_tex = r" \and ".join(
        escape_latex(_author_display_name(a))
        + (
            rf" \\ \small {escape_latex(', '.join(aff['name'] for aff in a['affiliations']))}"
            if a.get("affiliations")
            else ""
        )
        for a in norm_authors
    )
    n_lit = len(facts.get("literature") or [])
    date_utc = datetime.now(UTC).strftime("%Y-%m-%d")
    keywords_tex = ", ".join(escape_latex(k) for k in (draft.get("keywords") or []))
    n_tables = 0

    lines = [
        r"\documentclass[11pt]{article}",
        r"\usepackage[margin=1in]{geometry}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{booktabs}",
        r"\usepackage{graphicx}",
        r"\usepackage[hidelinks]{hyperref}",
        "",
        rf"\title{{{escape_latex(draft['title'])}}}",
        rf"\author{{{author_tex}}}",
        rf"\date{{{escape_latex(date_utc)}}}",
        "",
        r"\begin{document}",
        r"\maketitle",
        "",
        r"\begin{abstract}",
        format_latex_prose(draft["abstract"], n_literature=n_lit),
        r"\end{abstract}",
        "",
    ]
    if keywords_tex:
        lines.extend([rf"\noindent\textbf{{Keywords:}} {keywords_tex}", ""])

    for key, heading in GROUP_SECTION_ORDER:
        body = (draft.get("sections") or {}).get(key) or ""
        if body.strip():
            lines.append(rf"\section{{{escape_latex(heading)}}}")
            lines.append(format_latex_prose(body.strip(), n_literature=n_lit))
            lines.append("")

        if key == "population_properties":
            n_tables += 1
            counts = facts.get("classification_counts") or {}
            lines.extend(
                [
                    r"\begin{table}[htbp]",
                    r"\centering",
                    rf"\caption{{Classification demographics of {escape_latex(facts['group_name'])}.}}",
                    r"\label{tab:sample_summary}",
                    r"\begin{tabular}{lc}",
                    r"\toprule",
                    r"Classification & Count \\",
                    r"\midrule",
                ]
            )
            for cls_name, cnt in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
                lines.append(rf"{escape_latex(cls_name)} & {cnt} \\")
            lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])

            if has_sample_grid:
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        r"\includegraphics[width=0.95\textwidth]{figures/sample_grid.png}",
                        rf"\caption{{Comparative multi-band light curves of representative transients from {escape_latex(facts['group_name'])}.}}",
                        r"\label{fig:sample_grid}",
                        r"\end{figure}",
                        "",
                    ]
                )

        elif key == "notable_objects" and facts.get("catalog"):
            n_tables += 1
            lines.extend(
                [
                    r"\begin{table}[htbp]",
                    r"\centering",
                    rf"\caption{{Transient catalog compiled from {escape_latex(facts['group_name'])}.}}",
                    r"\label{tab:sample_catalog}",
                    r"\begin{tabular}{llcccc}",
                    r"\toprule",
                    r"Object & Classification & $z$ & Peak Mag & $N_{\mathrm{det}}$ & $N_{\mathrm{spec}}$ \\",
                    r"\midrule",
                ]
            )
            for row in facts["catalog"][:30]:
                name = row["obj_id"]
                if row.get("tns_name"):
                    name += f" ({row['tns_name']})"
                z_s = (
                    f"{row['redshift']:.4f}"
                    if row.get("redshift") is not None
                    else "--"
                )
                pm_s = (
                    f"{row['peak_mag']:.2f}"
                    if row.get("peak_mag") is not None
                    else "--"
                )
                lines.append(
                    rf"{escape_latex(name)} & {escape_latex(row['classification'][:26])} & "
                    rf"{z_s} & {pm_s} & {row['n_detections']} & {row['n_spectra']} \\"
                )
            lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])

    mc = draft.get("machine_contribution") or {}
    lines.extend(
        [
            r"\section*{Machine Contribution Statement}",
            escape_latex(
                mc.get("statement")
                or "No AI tools were used to generate the text of this manuscript."
            ),
            "",
            r"\section*{Acknowledgments}",
            escape_latex(
                acknowledgments.strip()
                if acknowledgments and acknowledgments.strip()
                else f"Prepared with SkyPortal and released under {normalize_license(license_name)}."
            ),
            "",
        ]
    )

    lit = facts.get("literature") or []
    if lit:
        lines.append(r"\begin{thebibliography}{9}")
        for idx, paper in enumerate(lit, start=1):
            auth = ", ".join(paper.get("authors") or []) or "Valency Bond Literature"
            yr = f" ({paper['year']})" if paper.get("year") else ""
            title = paper.get("title") or "Untitled"
            ref_id = f" arXiv:{paper['arxiv_id']}." if paper.get("arxiv_id") else ""
            lines.append(
                rf"\bibitem{{ref{idx}}} {escape_latex(auth)}{escape_latex(yr)}, "
                rf"\textit{{{escape_latex(title)}}}.{escape_latex(ref_id)}"
            )
        lines.extend([r"\end{thebibliography}", ""])

    lines.extend([r"\end{document}", ""])
    return "\n".join(lines), n_tables


def build_group_valency_bundle(
    draft: dict[str, Any],
    facts: dict[str, Any],
    *,
    source_entries: list[dict[str, Any]] | None = None,
    include_sample_grid: bool = True,
    authors: list[dict[str, Any]] | None = None,
    license_name: str = "CC-BY-4.0",
    primary_field: str = VALENCY_DEFAULT_PRIMARY_FIELD,
    secondary_fields: list[str] | None = None,
    topics: list[str] | None = None,
    acknowledgments: str | None = None,
    submit_url: str = VALENCY_SUBMIT_URL,
) -> dict[str, Any]:
    """Package a Group / Sample Digest report for Valency Hub."""
    norm_license = normalize_license(license_name)
    grid_bytes = (
        render_sample_grid_png(facts["group_name"], source_entries or [])
        if include_sample_grid and source_entries
        else None
    )
    latex, n_tables = render_group_valency_latex(
        draft,
        facts,
        authors=authors,
        license_name=norm_license,
        acknowledgments=acknowledgments,
        has_sample_grid=grid_bytes is not None,
    )
    verification = verify_valency_draft(
        draft, facts, n_tables=n_tables, n_figures=int(grid_bytes is not None)
    )
    answers = build_cli_v1_answers(
        draft,
        facts,
        authors=authors,
        license_name=norm_license,
        primary_field=primary_field,
        secondary_fields=secondary_fields,
        topics=topics,
    )
    valency_toml = render_valency_toml(draft, answers, tex_path="main.tex")

    manuscript_files: dict[str, bytes] = {
        "main.tex": latex.encode("utf-8"),
        "ancillary/sample_facts.json": json.dumps(facts, indent=2, default=str).encode(
            "utf-8"
        ),
    }
    if grid_bytes is not None:
        manuscript_files["figures/sample_grid.png"] = grid_bytes
    if facts.get("catalog"):
        csv_buf = io.StringIO()
        fields = [
            "obj_id",
            "tns_name",
            "ra",
            "dec",
            "redshift",
            "peak_mag",
            "peak_filter",
            "peak_abs_mag",
            "classification",
            "n_detections",
            "n_spectra",
        ]
        writer = csv.DictWriter(csv_buf, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in facts["catalog"]:
            writer.writerow({k: row.get(k) for k in fields})
        manuscript_files["ancillary/sample_catalog.csv"] = csv_buf.getvalue().encode(
            "utf-8"
        )

    tarball = build_valency_tarball(manuscript_files)
    safe_id = re.sub(
        r"[^A-Za-z0-9._-]+", "_", f"{facts['group_name']}_{facts.get('group_id') or ''}"
    ).strip("_")
    metadata = {
        "submit_url": submit_url,
        "title": draft["title"],
        "abstract": draft["abstract"],
        "authors": answers["authors"],
        "license": norm_license,
        "primary_subject": VALENCY_PRIMARY_SUBJECT,
        "fields": answers["fields"],
        "keywords": answers["keywords"],
        "version_notes": answers.get("version_notes") or "",
        "machine_contribution": draft.get("machine_contribution")
        or {"used_ai": False, "statement": "", "tools": []},
        "ancillary_files": sorted(
            p for p in manuscript_files if p.startswith("ancillary/")
        ),
        "archive_sha256": tarball["sha256"],
        "group_id": facts.get("group_id"),
        "generated_at_utc": datetime.now(UTC).isoformat(),
    }

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("valency.toml", valency_toml.encode("utf-8"))
        zf.writestr(
            "valency_metadata.json", json.dumps(metadata, indent=2).encode("utf-8")
        )
        for path, raw in sorted(manuscript_files.items()):
            zf.writestr(path, raw)
    bundle_bytes = zip_buf.getvalue()
    if len(bundle_bytes) > MAX_ARCHIVE_BYTES:
        raise ValueError("Valency ZIP bundle exceeds the 50 MiB limit.")

    return {
        "filename": f"valency_group_{safe_id}.zip",
        "dir_name": f"valency_group_{safe_id}",
        "bundle_bytes": bundle_bytes,
        "size_bytes": len(bundle_bytes),
        "tarball": tarball,
        "latex": latex,
        "valency_toml": valency_toml,
        "answers": answers,
        "metadata": metadata,
        "verification": verification,
        "has_sample_grid": grid_bytes is not None,
    }
