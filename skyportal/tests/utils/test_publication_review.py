"""Standalone unit tests for curated_references and publication_review.

Exercises both modules without importing Valency-specific code, covering:
- Curated Tier 1 (method/instrument/software) & Tier 2 (transient class) citations
- Deduplication against dynamic literature hits and cite-used bibliography pruning
- Deterministic pre-flight + adversarial agentic referee + bounded revision loop
  across Valency, TNS AstroNote, GCN Circular, TNS discovery, and TNS classification
- Gate policy enforcement (off | advisory | gate + human override audit)
"""

from __future__ import annotations

import json

import pytest

from skyportal.utils.curated_references import (
    format_curated_reference_block,
    load_curated_references,
    merge_literature_references,
    prune_and_renumber_references,
    select_curated_references,
)
from skyportal.utils.publication_review import (
    evaluate_review_gate,
    review_and_revise_draft,
    review_publication,
    run_deterministic_preflight,
)


def test_curated_references_tier1_tier2_selection_dedup_and_pruning():
    """Method triggers, transient-class packs, deduplication, and cite-used pruning work end-to-end."""
    catalog = load_curated_references()
    assert len(catalog) >= 25
    assert all(entry.get("title") and entry.get("summary") for entry in catalog)

    # TDE source with SMBH sigma_*, [O III], AllWISE, Fundamental Plane, and ZTF phot.
    tde_facts = {
        "ebv": 0.02,
        "instruments": ["ZTF"],
        "bands": [{"filter": "ztfg"}],
        "classifications": [{"classification": "TDE"}],
        "smbh": {"log_mbh_sigma": 8.76, "log_mbh_mgal": 8.81},
        "host_spectroscopy": {
            "oiii_5007_limit_erg_s": 1.2e40,
            "wise_w1_minus_w2": 0.29,
        },
        "xray_radio_diagnostics": {
            "radio_jet_constraints": {
                "fp_predicted_log_lr": 39.2,
                "j1644_like_jet_disfavored": True,
            }
        },
    }
    selected = select_curated_references(tde_facts)
    keys = {r["curated_key"] for r in selected}
    # Tier 1 method/survey citations triggered automatically
    assert "kormendy_ho_2013" in keys
    assert "yao_2023_tde" in keys
    assert "heckman_2004_oiii_agn" in keys
    assert "stern_2012_wise_agn" in keys
    assert "gultekin_2019_fp" in keys
    assert "bellm_2019_ztf" in keys
    assert "coughlin_2023_skyportal" in keys
    # Tier 2 TDE canonical pack included (and FBOT/SN Ia packs NOT included)
    assert "yao_2026_featureless_tde" in keys
    assert "hammerstein_2023_ztf_tde" in keys
    assert "perley_2026_2024wpp" not in keys
    assert "phillips_1993_snia" not in keys

    # Merge with dynamic hit duplicating Yao et al. (2026) by arXiv ID -> deduplicated cleanly.
    dynamic = [
        {
            "title": "AT2024lhc and AT2024kmq in the Landscape of Featureless TDEs",
            "year": "2026",
            "arxiv_id": "2602.21624v1",
            "authors": ["Y. Yao"],
            "source": "valency",
        }
    ]
    merged = merge_literature_references(dynamic, selected)
    arxiv_2602 = [r for r in merged if "2602.21624" in str(r.get("arxiv_id") or "")]
    assert len(arxiv_2602) == 1

    block = format_curated_reference_block(merged)
    assert "[1]" in block and "[method]" in block

    # Prune unused Tier 2 class papers while keeping cited [1] and Tier 1 methods, renumbering cleanly.
    draft = {
        "abstract": "We report a luminous featureless TDE consistent with [1].",
        "sections": {"interpretation": "The black hole mass follows [2]."},
    }
    pruned_draft, pruned_lit = prune_and_renumber_references(
        draft, merged, keep_method_refs=True
    )
    assert len(pruned_lit) < len(merged)
    assert "[1]" in pruned_draft["abstract"]
    assert all(
        r["source"] == "curated_method" or r["arxiv_id"] == "2602.21624v1"
        for r in pruned_lit
    )


def test_deterministic_preflight_across_valency_astronote_gcn_and_tns():
    """Deterministic Stage-1 pre-flight catches channel-specific blockers across all 5 channels."""
    # 1. Valency draft with out-of-range citation and bad redshift -> blockers
    val_findings = run_deterministic_preflight(
        "valency",
        {
            "title": "Analysis of ZTF24test",
            "abstract": "At z = 1.950 we observe [9] in Figure 4.",
            "sections": {
                "discovery_and_observations": "Detected by ZTF.",
                "interpretation": "",
            },
        },
        {
            "obj_id": "ZTF24test",
            "redshift": 0.15,
            "literature": [{"title": "Ref 1", "year": "2024"}],
        },
        n_tables=1,
        n_figures=1,
    )
    cats = {(f["severity"], f["category"]) for f in val_findings}
    assert ("blocker", "citation") in cats
    assert ("blocker", "data_integrity") in cats
    assert ("major", "figure") in cats
    assert ("major", "policy") in cats

    # 2. TNS AstroNote missing object identifier -> major finding
    an_findings = run_deterministic_preflight(
        "astronote",
        {
            "title": "Optical Follow-up",
            "body": "We observed a blue transient at z = 0.087.",
        },
        {"obj_id": "ZTF24wpp", "tns_name": "AT 2024wpp", "redshift": 0.0868},
    )
    assert any("Missing transient identifier" in f["claim"] for f in an_findings)

    # 3. GCN Circular clean pass
    gcn_findings = run_deterministic_preflight(
        "gcn_circular",
        {
            "title": "LIGO/Virgo/KAGRA S240501a: ZTF optical follow-up",
            "abstract": "We observed 82% of the localization probability.",
            "sections": {"event_overview": "No viable kilonova counterpart found."},
        },
        {"dateobs": "2024-05-01T12:00:00", "literature": []},
    )
    assert gcn_findings == []

    # 4. TNS AT discovery report contaminated by pre-outburst forced-photometry spike -> blocker
    tns_rep_findings = run_deterministic_preflight(
        "tns_report",
        {
            "ra": 180.5,
            "dec": 35.4,
            "discovery_mjd": 58522.5,
            "photometry": [{"mjd": 58522.5, "mag": 21.4}],
        },
        {
            "diagnostics": {"n_pre_outburst_filtered": 3},
            "first_detection": {"mjd": 60470.0},
        },
    )
    assert any(
        f["severity"] == "blocker" and "predates real outburst" in f["claim"]
        for f in tns_rep_findings
    )

    # 5. TNS classification claiming normal SN Ia at M = -22.1 -> physics blocker
    tns_cls_findings = run_deterministic_preflight(
        "tns_classification",
        {
            "classification": "SN Ia",
            "redshift": 0.25,
            "spectrum": {"filename": "spec.ascii"},
        },
        {"redshift": 0.25, "peak_abs_mag": -22.1},
    )
    assert any(
        f["severity"] == "blocker" and f["category"] == "physics"
        for f in tns_cls_findings
    )


def test_agentic_referee_bounded_revision_and_gate_policy():
    """Adversarial referee, 1-pass auto-revision, and off/advisory/gate + human override work."""
    facts = {
        "obj_id": "ZTF24lhc",
        "redshift": 0.2045,
        "facts_text": "Object ZTF24lhc (AT 2024lhc) at z = 0.2045, nuclear featureless blue flare.",
        "literature": [
            {"title": "Yao et al. 2026", "year": "2026", "arxiv_id": "2602.21624"}
        ],
    }
    initial_draft = {
        "title": "ZTF24lhc: Featureless TDE",
        "abstract": "ZTF24lhc at z = 0.2045 is definitely a TDE [1].",
        "sections": {
            "discovery_and_observations": "Detected by ZTF.",
            "interpretation": "It must be a TDE.",
        },
    }

    # Mock adversarial referee: pass 1 asks for revision (caveat AGN/SLSN), pass 2 approves.
    calls = {"rev": 0}

    def _mock_referee(_messages):
        calls["rev"] += 1
        if calls["rev"] == 1:
            return json.dumps(
                {
                    "verdict": "revise",
                    "summary": "Draft overstates certainty without mentioning AGN/SLSN caveats.",
                    "findings": [
                        {
                            "severity": "major",
                            "category": "physics",
                            "claim": "definitely a TDE",
                            "evidence": "Featureless nuclear transients require noting AGN/SLSN alternatives.",
                            "suggested_fix": "Qualify as candidate featureless TDE and note [O III]/WISE AGN limits.",
                        }
                    ],
                    "auto_fixable": True,
                    "revision_instructions": "Temper certainty and note AGN/SLSN caveats.",
                }
            )
        return json.dumps(
            {
                "verdict": "approve",
                "summary": "Caveats addressed cleanly; all claims grounded in facts.",
                "findings": [],
                "auto_fixable": False,
                "revision_instructions": "",
            }
        )

    def _mock_reviser(_messages):
        return json.dumps(
            {
                "title": "ZTF24lhc: Luminous Featureless TDE Candidate",
                "abstract": "ZTF24lhc at z = 0.2045 is a candidate featureless TDE [1]; AGN and SLSN alternatives are discussed.",
                "sections": {
                    "discovery_and_observations": "Detected by ZTF.",
                    "interpretation": "Consistent with a featureless TDE [1], with archival AGN limits disfavoring a radiative AGN.",
                },
            }
        )

    revised_draft, final_review = review_and_revise_draft(
        "astronote",
        initial_draft,
        facts,
        max_revisions=1,
        reviewer_callable=_mock_referee,
        reviser_callable=_mock_reviser,
    )
    assert final_review["verdict"] == "approve"
    assert final_review["revisions_applied"] == 1
    assert len(final_review["review_history"]) == 2
    assert "Candidate" in revised_draft["title"]

    # Gate policy enforcement on a blocked TNS classification review
    blocked_review = review_publication(
        "tns_classification",
        {"classification": "SN Ia", "redshift": 0.25, "spectrum": {"id": 1}},
        {"redshift": 0.25, "peak_abs_mag": -22.2},
        use_agentic_reviewer=False,
    )
    assert blocked_review["verdict"] == "block"
    assert evaluate_review_gate(blocked_review, mode="off")["allowed"] is True
    assert evaluate_review_gate(blocked_review, mode="advisory")["allowed"] is True
    assert evaluate_review_gate(blocked_review, mode="gate")["allowed"] is False
    # Override without reason is still rejected; override with logged reason is allowed
    assert (
        evaluate_review_gate(blocked_review, mode="gate", override_review=True)[
            "allowed"
        ]
        is False
    )
    overridden = evaluate_review_gate(
        blocked_review,
        mode="gate",
        override_review=True,
        override_reason="Confirmed super-Chandrasekhar SN Ia-CSM by spectroscopic team.",
    )
    assert overridden["allowed"] is True
    assert overridden["overridden"] is True


def test_publication_report_row_normalization_and_channel_filtering():
    """Status-page row merger combines draft + published records cleanly across channels."""
    from skyportal.utils.publication_review import normalize_publication_report_rows

    source_rows = [
        {
            "id": "source:ZTF24lhc:valency:draft:1",
            "scope": "source",
            "resource_id": "ZTF24lhc",
            "channel": "valency",
            "title": "AT 2024lhc Draft",
            "status": "needs_revision",
            "work_id": "W_123",
            "draft": {"title": "AT 2024lhc Draft", "abstract": "...", "sections": {}},
            "review": {
                "verdict": "revise",
                "counts": {"blocker": 0, "major": 1, "minor": 0},
            },
            "updated_at": "2026-12-05T10:00:00+00:00",
        },
        {
            "id": "source:ZTF24lhc:valency:W_123",
            "scope": "source",
            "resource_id": "ZTF24lhc",
            "channel": "valency",
            "title": "AT 2024lhc Published",
            "status": "published",
            "work_id": "W_123",
            "url": "https://hub.valency.io/works/W_123",
            "updated_at": "2026-12-05T11:00:00+00:00",
        },
        {
            "id": "source:ZTF24wpp:astronote",
            "scope": "source",
            "resource_id": "ZTF24wpp",
            "channel": "astronote",
            "title": "AT 2024wpp AstroNote",
            "status": "approved",
            "draft": {
                "title": "AT 2024wpp AstroNote",
                "abstract": "...",
                "sections": {},
            },
            "updated_at": "2026-12-05T12:00:00+00:00",
        },
    ]
    gcn_rows = [
        {
            "id": "gcn:2026-12-05T08:00:00:gcn_circular",
            "scope": "gcn_event",
            "resource_id": "2026-12-05T08:00:00",
            "channel": "gcn_circular",
            "title": "S261205a Circular",
            "status": "draft",
            "updated_at": "2026-12-05T09:00:00+00:00",
        }
    ]

    all_rows = normalize_publication_report_rows(source_rows, gcn_rows)
    assert [r["resource_id"] for r in all_rows] == [
        "ZTF24wpp",
        "ZTF24lhc",
        "2026-12-05T08:00:00",
    ]
    # Merged ZTF24lhc row keeps BOTH the published work URL and the editable draft + review!
    lhc = all_rows[1]
    assert lhc["status"] == "published"
    assert lhc["url"] == "https://hub.valency.io/works/W_123"
    assert lhc["draft"] is not None
    assert lhc["review"]["verdict"] == "revise"

    astro_only = normalize_publication_report_rows(
        source_rows, gcn_rows, channel="astronote"
    )
    assert len(astro_only) == 1
    assert astro_only[0]["resource_id"] == "ZTF24wpp"


def test_gcn_circular_formatting_webform_url_and_token_validation():
    """GCN Circular formatter, pre-filled webform URL, and JWT username/scope validation work."""
    import base64

    import pytest

    from skyportal.utils.gcn_circulars import (
        GCN_SUBMITTER_SCOPE,
        GcnCircularError,
        build_gcn_webform_url,
        format_gcn_circular,
        submit_gcn_circular,
        validate_gcn_submitter_token,
    )

    def _fake_jwt(claims: dict) -> str:
        hdr = base64.urlsafe_b64encode(b'{"alg":"RS256"}').decode().rstrip("=")
        pay = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        return f"{hdr}.{pay}.sig"

    formatted = format_gcn_circular(
        {
            "title": "LIGO/Virgo/KAGRA S261205a: ZTF Optical Follow-up",
            "abstract": "We observed 84% of the localization probability with ZTF [1].",
            "sections": {
                "counterpart_candidates": "No viable kilonova candidate found."
            },
        },
        {
            "primary_alias": "S261205a",
            "event_name": "S261205a",
            "literature": [
                {
                    "authors": ["E. C. Bellm"],
                    "year": "2019",
                    "title": "ZTF Overview",
                    "arxiv_id": "1902.01932",
                }
            ],
        },
        authors=[{"name": "M. Coughlin"}],
    )
    assert formatted["subject"] == "LIGO/Virgo/KAGRA S261205a: ZTF Optical Follow-up"
    assert formatted["event_id"] == "S261205a"
    assert "M. Coughlin report:" in formatted["body"]
    assert "arXiv:1902.01932" in formatted["body"]

    wf = build_gcn_webform_url(formatted["subject"], formatted["body"])
    assert wf["truncated"] is False
    assert wf["webform_url"].startswith("https://gcn.nasa.gov/circulars/new?")
    assert "S261205a" in wf["webform_url"]

    # Very long circular body truncates safely under URL limit.
    wf_long = build_gcn_webform_url("Long Subject", "A" * 12000, max_url_chars=1200)
    assert wf_long["truncated"] is True
    assert len(wf_long["webform_url"]) <= 1200

    # Machine client_credentials JWT (lacking 'username') is rejected cleanly pre-flight.
    machine_tok = _fake_jwt({"sub": "cid123", "scope": GCN_SUBMITTER_SCOPE})
    with pytest.raises(GcnCircularError, match="username"):
        validate_gcn_submitter_token(machine_tok)

    # User OAuth2 Authorization Code JWT (with 'username' + scope) passes dry-run.
    user_tok = _fake_jwt(
        {"sub": "u1", "username": "mcoughlin", "scope": f"openid {GCN_SUBMITTER_SCOPE}"}
    )
    res = submit_gcn_circular(
        formatted["subject"],
        formatted["body"],
        access_token=user_tok,
        event_id=formatted["event_id"],
        dry_run=True,
    )
    assert res["status"] == "dry_run_ok"
    assert res["username"] == "mcoughlin"
    assert res["payload"]["eventId"] == "S261205a"


def test_o4_gw_and_icecube_gcn_circular_reproduction_and_preflight_rules():
    """O4 GW & IceCube executed obs, distance tension, tables, curated refs, and GCN review rules work."""
    from skyportal.utils.curated_references import search_curated_references
    from skyportal.utils.gcn_circulars import (
        build_gcn_template_draft,
        extract_gcn_event_facts,
        format_gcn_circular,
    )

    # Curated catalog search finds ZTF O4 / IceCube references for MCP callers.
    ic_refs = search_curated_references(tag="class:icecube")
    assert any(r["curated_key"] == "stein_2023_ztf_neutrino" for r in ic_refs)
    tm_refs = search_curated_references(query="treasuremap")
    assert any(r["curated_key"] == "wyatt_2020_treasuremap" for r in tm_refs)

    # 1. O4 GW continued observations + cross-team vetting circular (modeled on GCN 36310 / 36367)
    gw_facts = extract_gcn_event_facts(
        {
            "dateobs": "2024-04-22T21:35:13",
            "aliases": ["S240422ed"],
            "tags": ["GW", "NSBH", "LVC"],
            "circulars": {
                "36236": "LIGO/Virgo/KAGRA S240422ed: Identification of a GW compact binary merger",
                "36303": "Pan-STARRS candidates",
            },
        },
        localizations=[
            {
                "localization_name": "Bilby.fits.gz",
                "area_90": 318.0,
                "distmean": 188.0,
                "diststd": 43.0,
            }
        ],
        executed_observations=[
            {
                "instrument": "ZTF",
                "start_utc": "2024-04-23T03:00:00",
                "delay_hours": 5.4,
                "probability": 0.596,
                "area_deg2": 189.5,
                "n_observations": 48,
                "n_fields_multi_visit": 18,
                "exposure_s": 300.0,
                "median_depth_by_filter": {"ztfg": 19.2, "ztfr": 19.7, "ztfi": 20.3},
            }
        ],
        candidates=[
            {
                "obj_id": "ZTF24aakvqha",
                "tns_name": "AT 2024hfu",
                "status": "rejected",
                "host_photoz": 0.0927,
                "peak_mag": 19.9,
                "peak_filter": "ztfr",
                "has_pre_trigger_detection": True,
                "pre_trigger_detections": "ATLAS FP SNR 4-50",
                "explanation": "Pre-trigger ATLAS FP + beyond 5 sigma of LVK distance",
            }
        ],
    )
    assert gw_facts["circular_archetype"] == "vetting"
    assert gw_facts["candidates"][0]["distance_tension_sigma"] > 4.0
    assert gw_facts["candidates"][0]["implied_abs_mag"] is not None
    gw_keys = {r.get("curated_key") for r in gw_facts["literature"]}
    assert "wyatt_2020_treasuremap" in gw_keys
    assert "shingles_2021_atlas_fp" in gw_keys

    gw_draft = build_gcn_template_draft(gw_facts)
    assert "LIGO/Virgo/KAGRA S240422ed" in gw_draft["title"]
    assert "GCN 36236" in gw_draft["abstract"]
    assert "59.6%" in gw_draft["abstract"]

    gw_circ = format_gcn_circular(
        gw_draft,
        gw_facts,
        authors=[{"name": "M. Coughlin", "affiliation": "UMN"}],
        collaboration_name="the ZTF and GROWTH collaborations",
    )
    assert "report on behalf of the ZTF and GROWTH collaborations:" in gw_circ["body"]
    assert "| TNS Name | Object ID | Status | Pre-Trigger FP |" in gw_circ["body"]
    assert "ATLAS FP SNR 4-50" in gw_circ["body"]

    # 2. GCN pre-flight rules catch:
    #    (a) "No Candidate Transients" subject contradicting an active candidate (GCN 41055 bug)
    #    (b) active candidate with pre-trigger FP detection (blocker)
    #    (c) active candidate >3 sigma from LVK distance (major)
    #    (d) claiming executed coverage with no ExecutedObservations (major)
    bad_gcn_facts = {
        "scope": "gcn_event",
        "dateobs": "2025-07-08T14:00:00",
        "executed_observations": [],
        "candidates": [
            {
                "obj_id": "ZTF25abanmjp",
                "status": "pending",
                "has_pre_trigger_detection": True,
                "pre_trigger_detections": "2 pre-trigger detections",
                "distance_mpc": 620.0,
                "distance_tension_sigma": 5.2,
            }
        ],
        "literature": [],
    }
    gcn_findings = run_deterministic_preflight(
        "gcn_circular",
        {
            "title": "IceCube-250708A: No Candidate Transients from ZTF",
            "abstract": "We covered 82.2% of the localization region.",
            "sections": {"counterpart_candidates": "ZTF25abanmjp detected."},
        },
        bad_gcn_facts,
    )
    claims = [f["claim"] for f in gcn_findings]
    assert any("No candidate(s)" in c for c in claims)
    assert any("pre-trigger detection" in c for c in claims)
    assert any("sigma from skymap distance" in c for c in claims)
    assert any("without ingested ExecutedObservations" in c for c in claims)


def test_gcn_circular_extractions_cross_referencing():
    """Other teams' GcnEventExtraction rows are summarized into facts and facts_lines."""
    from skyportal.utils.gcn_circulars import extract_gcn_event_facts

    facts = extract_gcn_event_facts(
        {
            "dateobs": "2024-04-22T21:35:13",
            "aliases": ["S240422ed"],
            "tags": ["BNS", "LVC"],
            "circulars": {
                "36236": "LIGO/Virgo/KAGRA S240422ed: Identification of a GW compact binary merger candidate",
                "36303": "LIGO/Virgo/KAGRA S240422ed: Pan-STARRS optical candidates",
            },
        },
        extractions=[
            {
                "origin": "gcn_parser",
                "circular_id": 36303,
                "data": {
                    "telescope": "Pan-STARRS",
                    "candidates": [{"name": "AT2024hfu"}, {"name": "AT2024hfv"}],
                    "note": "Classified AT2024hfu as unrelated SN",
                },
            }
        ],
    )
    assert len(facts["circular_extractions"]) == 1
    assert facts["circular_extractions"][0]["circular_id"] == 36303
    assert "AT2024hfu" in facts["circular_extractions"][0]["summary"]
    assert "GCN 36303 [gcn_parser]" in facts["facts_text"]
    assert "AT2024hfu" in facts["facts_text"]


def test_anna_ho_style_tns_astronote_reproduction_and_referee():
    """Reproduce Anna Ho ZTF TNS AstroNotes (fast transient + classification + review checks)."""
    import inspect

    from skyportal.utils import astronotes
    from skyportal.utils.astronotes import (
        build_astronote_template_draft,
        extract_tns_astronote_context,
        format_tns_astronote,
        parse_tns_astronote_links_from_html,
    )

    # Channel-neutral guarantee: zero Valency references in astronotes.py
    assert "valency" not in inspect.getsource(astronotes).lower()

    # 1. Context extraction from tns_info, comments, annotations, and public TNS HTML
    an_ctx = extract_tns_astronote_context(
        {
            "tns_info": {
                "remarks": "Follow-up reported in AstroNote 2024-272 (2024TNSAN.272....1H).",
                "classification_reports": [
                    {
                        "remarks": "See https://www.wis-tns.org/astronotes/astronote/2024-280"
                    }
                ],
            }
        },
        comments=[{"text": "Compare with TNSAN 2025-66 for ZTF25aaftbug."}],
    )
    an_ids = [a["astronote_id"] for a in an_ctx["prior_astronotes"]]
    assert an_ids == ["2024-272", "2024-280", "2025-66"]
    assert len(an_ctx["tns_remarks"]) == 2

    html_links = parse_tns_astronote_links_from_html(
        '<a href="/astronotes/astronote/2023-93">ZTF, Gemini, and P200 Observations of AT2023fhn</a>'
    )
    assert len(html_links) == 1
    assert html_links[0]["astronote_id"] == "2023-93"
    assert "AT2023fhn" in html_links[0]["title"]

    # 2. Fast-transient AstroNote (modeled on AstroNote 2025-66 / 2024-272 / 2023-93)
    fast_facts = {
        "obj_id": "ZTF25aaftbug",
        "tns_name": "AT2025cez",
        "ra": 176.69825,
        "dec": 41.77892,
        "ebv": 0.021,
        "redshift": None,
        "instruments": ["ZTF"],
        "first_detection": {
            "mjd": 60723.32,
            "utc": "2025-02-17T07:40:48Z",
            "filter": "ztfr",
            "mag": 18.98,
        },
        "last_nondetection": {
            "mjd": 60721.30,
            "filter": "ztfr",
            "limiting_mag": 20.6,
        },
        "bands": [{"filter": "ztfr", "brightest_mag": 18.98}],
        "host_context": {
            "host_offset_arcsec": 3.0,
            "catalog_crossmatches": ["LegacySurveyDR9: photo-z=0.380"],
            "tns_metadata": {"reporting_group": "ZTF"},
        },
        "diagnostics": {
            "characteristic_duration": {"t_half_rest_days": 5.5},
            "rise_decline_rates": {"decline_mag_per_day": 0.2},
            "color_evolution": {"peak_g_minus_r": -0.4},
        },
        "host_spectroscopy": {"is_featureless": True},
        "spectroscopy": [
            {"instrument": "GMOS-N", "observed_at": "2025-02-18T10:15:00"},
            {"instrument": "SPRAT", "observed_at": "2025-02-22T02:00:00"},
        ],
        "classifications": [],
        "prior_astronotes": an_ctx["prior_astronotes"][:1],
        "prior_gcn_circulars": [],
        "literature": [],
    }
    # Legacy Survey photo-z & Anna Ho FBOT citations trigger cleanly
    curated_fbot = select_curated_references(
        {
            **fast_facts,
            "classifications": [{"classification": "FBOT"}],
        }
    )
    fbot_keys = {r["curated_key"] for r in curated_fbot}
    assert "zhou_2023_ls_photoz" in fbot_keys
    assert any(
        k in fbot_keys
        for k in ("ho_2019_18cow", "ho_2022_20xnd", "yao_2022_20mrf", "ho_2023_22tsd")
    )

    draft = build_astronote_template_draft(fast_facts, archetype="fast_transient")
    formatted = format_tns_astronote(
        draft,
        fast_facts,
        authors=[{"name": "Anna Ho", "affiliation": "Cornell"}],
        source_group="ZTF",
    )
    assert formatted["source_group"] == "ZTF"
    assert formatted["webform_url"] == "https://www.wis-tns.org/astronotes/add"
    assert "AT2025cez" in formatted["body"]
    assert "Galactic latitude" in formatted["body"]
    assert "pre-detection upper limit" in formatted["body"]
    assert "If the transient is at the redshift of this galaxy" in formatted["body"]
    assert "dwarf nova" in formatted["body"].lower()
    assert "## " not in formatted["body"]
    related_names = {r["name"] for r in formatted["related_objects"]}
    assert "2025cez" in related_names
    assert "2018cow" in related_names

    # Well-formed Anna Ho-style AstroNote passes deterministic pre-flight with 0 blockers/majors
    ok_findings = run_deterministic_preflight("astronote", draft, fast_facts)
    assert not any(f["severity"] in ("blocker", "major") for f in ok_findings)

    # 3. Referee catches Anna Ho AstroNote pitfalls:
    #    unconditional M without z_spec, missing CV caveat, fast-rise without limit,
    #    missing AB/extinction convention, and Markdown paper headers.
    bad_an = {
        "title": "AT2025cez: A Fast-Rising Transient",
        "abstract": "AT2025cez is a fast-rising blue transient at r = 18.98 with M_g = -21.2 mag.",
        "sections": {
            "discovery_and_observations": (
                "## Introduction\n"
                "ZTF detected AT2025cez (ZTF25aaftbug) at r = 18.98. "
                "A Gemini spectrum shows a featureless blue continuum."
            )
        },
    }
    bad_findings = run_deterministic_preflight("astronote", bad_an, fast_facts)
    bad_claims = [f["claim"] for f in bad_findings]
    assert any("Unconditional absolute magnitude" in c for c in bad_claims)
    assert any("foreground CV / dwarf nova caveat" in c for c in bad_claims)
    assert any("Fast-rise claim without quantitative limit" in c for c in bad_claims)
    assert any("Magnitude system / Milky Way extinction" in c for c in bad_claims)
    assert any("Paper-style Markdown headings" in c for c in bad_claims)


def test_gcn_oauth2_pkce_state_exchange_and_auto_refresh():
    """Verify NASA GCN OAuth2 Authorization Code + PKCE S256 flow and transparent refresh."""
    import base64
    import hashlib
    import json
    from unittest.mock import MagicMock, patch

    from skyportal.utils.gcn_circulars import (
        GCN_SUBMITTER_SCOPE,
        GcnCircularError,
        build_gcn_authorize_url,
        exchange_gcn_authorization_code,
        generate_pkce_pair,
        resolve_valid_gcn_access_token,
        sign_oauth_state,
        verify_oauth_state,
    )

    def _fake_jwt(claims: dict) -> str:
        hdr = base64.urlsafe_b64encode(b'{"alg":"RS256"}').decode().rstrip("=")
        pl = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        return f"{hdr}.{pl}.sig"

    # 1. PKCE S256 verifier/challenge consistency
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    expected_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .decode("ascii")
        .rstrip("=")
    )
    assert challenge == expected_challenge

    # 2. Signed OAuth2 state validation, tamper resistance, and expiry
    state = sign_oauth_state(
        42, "nonce123", "secret-xyz", now_ts=1000, lifetime_seconds=300
    )
    verified = verify_oauth_state(state, "secret-xyz", now_ts=1100)
    assert verified == {"user_id": 42, "expires": 1300, "nonce": "nonce123"}
    assert verify_oauth_state(state, "wrong-secret", now_ts=1100) is None
    assert verify_oauth_state(state, "secret-xyz", now_ts=1400) is None
    assert verify_oauth_state("tampered.state", "secret-xyz", now_ts=1100) is None

    # 3. Authorize URL includes required circular-submitter scope and S256 PKCE
    auth_url = build_gcn_authorize_url(
        client_id="cid-123",
        redirect_uri="https://fritz.science/api/gcn_circulars/auth/callback",
        state=state,
        code_challenge=challenge,
        scopes=["openid"],
    )
    assert "response_type=code" in auth_url
    assert "code_challenge_method=S256" in auth_url
    assert "gcn.nasa.gov%2Fcircular-submitter" in auth_url

    # 4. Authorization code exchange validates username + scope
    good_tok = _fake_jwt(
        {
            "username": "mcoughlin",
            "scope": f"openid {GCN_SUBMITTER_SCOPE}",
            "exp": 2000,
        }
    )
    mock_resp = MagicMock(status_code=200)
    mock_resp.json.return_value = {
        "access_token": good_tok,
        "refresh_token": "rt-initial",
        "expires_in": 3600,
    }
    with patch(
        "skyportal.utils.gcn_circulars.requests.post", return_value=mock_resp
    ) as m_post:
        exchanged = exchange_gcn_authorization_code(
            "auth-code-1",
            client_id="cid-123",
            redirect_uri="https://fritz.science/api/gcn_circulars/auth/callback",
            code_verifier=verifier,
        )
    assert exchanged["username"] == "mcoughlin"
    assert exchanged["refresh_token"] == "rt-initial"
    assert exchanged["expires_at"] == 2000
    assert m_post.call_args.kwargs["data"]["client_id"] == "cid-123"
    assert "Authorization" not in m_post.call_args.kwargs["headers"]

    # 5. Token resolution reuses valid token, transparently refreshes expired token
    tok, updated = resolve_valid_gcn_access_token(exchanged, now_ts=1500)
    assert tok == good_tok
    assert updated is None

    refreshed_tok = _fake_jwt(
        {
            "username": "mcoughlin",
            "scope": f"openid {GCN_SUBMITTER_SCOPE}",
            "exp": 5600,
        }
    )
    mock_ref = MagicMock(status_code=200)
    mock_ref.json.return_value = {"access_token": refreshed_tok, "expires_in": 3600}
    with patch("skyportal.utils.gcn_circulars.requests.post", return_value=mock_ref):
        tok2, updated2 = resolve_valid_gcn_access_token(
            exchanged,
            client_id="cid-123",
            client_secret="csec-456",
            now_ts=1990,
        )
    assert tok2 == refreshed_tok
    assert updated2 is not None
    assert updated2["expires_at"] == 5600
    assert updated2["refresh_token"] == "rt-initial"

    with pytest.raises(GcnCircularError):
        resolve_valid_gcn_access_token(
            {"access_token": good_tok, "expires_at": 1000}, now_ts=1500
        )


def test_parse_tns_astronote_ref():
    """Normalize TNS AstroNote IDs, bibcodes, and wis-tns.org URLs."""
    from skyportal.utils.astronotes import parse_tns_astronote_ref

    for sample in (
        "2026-142",
        "AstroNote 2026-142",
        "TNSAN 2026-142",
        "2026TNSAN.142....1H",
        "https://www.wis-tns.org/astronotes/astronote/2026-142",
    ):
        parsed = parse_tns_astronote_ref(sample)
        assert parsed == {
            "astronote_id": "2026-142",
            "url": "https://www.wis-tns.org/astronotes/astronote/2026-142",
        }

    with pytest.raises(ValueError):
        parse_tns_astronote_ref("not-an-astronote")


def test_summarize_alerts_chronological_jd_sorting():
    """Broker alert summaries sort chronologically by JD ascending so programid sequences stay accurate."""
    from skyportal.utils.broker_alerts import summarize_alerts

    unsorted = [
        {"candidate": {"jd": 2461015.95, "fid": 1, "magpsf": 19.6, "programid": 1}},
        {"candidate": {"jd": 2461016.05, "fid": 2, "magpsf": 19.8, "programid": 2}},
        {"candidate": {"jd": 2461015.85, "fid": 2, "magpsf": 19.1, "programid": 2}},
        {"candidate": {"jd": 2461015.90, "fid": 1, "magpsf": 19.4, "programid": 1}},
    ]
    trimmed = summarize_alerts(unsorted, full=False)
    assert [a["programid"] for a in trimmed] == [2, 1, 1, 2]
    assert [a["jd"] for a in trimmed] == sorted(a["jd"] for a in trimmed)

    full = summarize_alerts(unsorted, full=True)
    assert [a["candidate"]["programid"] for a in full] == [2, 1, 1, 2]


def test_point_localization_offset_and_contradiction_blocker():
    """Exact RA_Dec_RadiusDeg offset math catches 'within error region' contradictions as blockers."""
    from skyportal.utils.gcn_circulars import (
        compute_localization_offset,
        extract_gcn_event_facts,
        parse_point_localization,
    )
    from skyportal.utils.valency import extract_source_facts

    # Swift-XRT point localization (r_err = 0.00100 deg = 3.60") vs ZTF25acgbeof
    loc_name = "200.27240_29.92990_0.00100"
    parsed = parse_point_localization(loc_name)
    assert parsed is not None
    assert parsed["error_radius_arcsec"] == pytest.approx(3.60, abs=1e-3)

    off = compute_localization_offset(loc_name, 200.272177, 29.9288024)
    assert off is not None
    assert off["separation_arcsec"] == pytest.approx(4.012, abs=0.01)
    assert off["within_error_radius"] is False
    assert off["excess_arcsec"] == pytest.approx(0.412, abs=0.01)

    # GCN event facts surface point_localization and candidate localization_offset
    gcn_facts = extract_gcn_event_facts(
        {"dateobs": "2025-12-05T23:39:47", "aliases": [], "tags": ["SWIFT", "GRB"]},
        localizations=[{"localization_name": loc_name, "properties": {}}],
        candidates=[
            {
                "obj_id": "ZTF25acgbeof",
                "tns_name": "AT 2025afws",
                "status": "confirmed",
                "ra": 200.272177,
                "dec": 29.9288024,
            }
        ],
        include_curated_references=False,
    )
    assert (
        gcn_facts["candidates"][0]["localization_offset"]["within_error_radius"]
        is False
    )
    assert "OUTSIDE error radius" in gcn_facts["facts_text"]

    # Source facts also compute localization_offsets from confirmed GCN localizations
    src_facts = extract_source_facts(
        {"id": "ZTF25acgbeof", "ra": 200.272177, "dec": 29.9288024},
        gcn_events=[
            {
                "dateobs": "2025-12-05T23:39:47",
                "aliases": ["GRB 251205A"],
                "tags": ["SWIFT", "GRB"],
                "localizations": [{"localization_name": loc_name}],
            }
        ],
        include_curated_references=False,
    )
    assert len(src_facts["localization_offsets"]) == 1
    assert src_facts["localization_offsets"][0]["within_error_radius"] is False

    # Contradictory draft ("within the XRT error region") triggers a blocker
    bad_draft = {
        "title": "ZTF observations of Swift trigger 2025-12-05T23:39:47",
        "abstract": 'ZTF25acgbeof lies within the 3.60" Swift-XRT error region.',
        "sections": {
            "summary": "The optical counterpart is located within the XRT error circle."
        },
    }
    findings = run_deterministic_preflight("gcn_circular", bad_draft, gcn_facts)
    assert any(
        f["severity"] == "blocker"
        and f["category"] == "data_integrity"
        and "within the error region" in f["claim"].lower()
        for f in findings
    )

    # Inline self-contradiction blocker works even without structured localization_offsets
    inline_draft = {
        "title": "ZTF observations",
        "abstract": (
            'The transient has an angular separation of 4.01" from the XRT center '
            'and lies within the 3.60" XRT error radius.'
        ),
    }
    inline_findings = run_deterministic_preflight("gcn_circular", inline_draft, {})
    assert any(
        f["severity"] == "blocker" and "contradictory" in f["claim"].lower()
        for f in inline_findings
    )

    # Accurate phrasing ("marginally outside ... not within") passes without blocker
    good_draft = {
        "title": "ZTF observations of Swift trigger 2025-12-05T23:39:47",
        "abstract": (
            'ZTF25acgbeof is offset by 4.01" from the Swift-XRT position, marginally outside '
            'the 3.60" error radius (not within the 90% XRT error circle).'
        ),
        "sections": {
            "summary": 'Position lies 0.41" outside the XRT 90% error circle.'
        },
    }
    ok_findings = run_deterministic_preflight("gcn_circular", good_draft, gcn_facts)
    assert not any(f["severity"] == "blocker" for f in ok_findings)

    two_cand_facts = extract_gcn_event_facts(
        {"dateobs": "2025-12-05T23:39:47", "aliases": [], "tags": ["SWIFT", "GRB"]},
        localizations=[{"localization_name": loc_name, "properties": {}}],
        candidates=[
            {
                "obj_id": "ZTF25inside",
                "status": "highlighted",
                "ra": 200.2724,
                "dec": 29.9299,
            },
            {
                "obj_id": "ZTF25acgbeof",
                "status": "highlighted",
                "ra": 200.272177,
                "dec": 29.9288024,
            },
        ],
        include_curated_references=False,
    )
    right_draft = {
        "title": "ZTF observations",
        "abstract": "ZTF25inside lies within the XRT error circle. ZTF25acgbeof is unrelated.",
    }
    findings = run_deterministic_preflight("gcn_circular", right_draft, two_cand_facts)
    assert not any(f["severity"] == "blocker" for f in findings)
    wrong_draft = {
        "title": "ZTF observations",
        "abstract": "ZTF25acgbeof lies within the XRT error circle.",
    }
    findings = run_deterministic_preflight("gcn_circular", wrong_draft, two_cand_facts)
    assert any(
        f["severity"] == "blocker" and "ZTF25acgbeof" in f["claim"] for f in findings
    )


def test_duplicate_source_grounding_and_human_gcn_comments():
    """Sparse duplicate drafting surfaces richer siblings and human comments ground GCN/GRB refs."""
    from skyportal.utils.valency import extract_source_facts

    sparse_facts = extract_source_facts(
        {
            "id": "2025afws",
            "tns_name": "AT 2025afws",
            "ra": 200.272177,
            "dec": 29.9288024,
        },
        duplicate_records=[
            {
                "obj_id": "ZTF25acgbeof",
                "separation_arcsec": 0.0,
                "tns_name": "AT 2025afws",
                "redshift": 1.1,
                "n_classifications": 2,
                "n_photometry": 24,
                "n_comments": 2,
            }
        ],
        include_curated_references=False,
    )
    assert sparse_facts["duplicate_records"][0]["is_richer"] is True
    assert "ZTF25acgbeof" in sparse_facts["facts_text"]
    assert "[RICHER RECORD]" in sparse_facts["facts_text"]

    draft = {
        "title": "AT 2025afws (2025afws) observations",
        "abstract": "AT 2025afws has no recorded redshift or classification.",
    }
    findings = run_deterministic_preflight("valency", draft, sparse_facts)
    assert any(
        f["severity"] == "major"
        and f["category"] == "data_integrity"
        and "ZTF25acgbeof" in f["claim"]
        for f in findings
    )

    # Human comment mentioning GCN 43020 & GRB 251205A grounds both in facts
    rich_facts = extract_source_facts(
        {"id": "ZTF25acgbeof", "tns_name": "AT 2025afws", "redshift": 1.1},
        agent_comments=[
            {
                "origin": "human",
                "text": "afterglow of GRB 251205A identified in ZTF public data: https://gcn.nasa.gov/circulars/43020",
            }
        ],
        include_curated_references=False,
    )
    assert "GRB 251205A" in rich_facts["mentioned_event_names"]
    assert any(c["circular_id"] == 43020 for c in rich_facts["prior_gcn_circulars"])


def test_ungrounded_grb_designation_flagged_while_grounded_passes():
    """Ungrounded GRB YYMMDDR suffixes are flagged; verified aliases, comments, and comparisons pass."""
    gcn_facts_ungrounded = {
        "scope": "gcn_event",
        "dateobs": "2025-12-05T23:39:47",
        "aliases": [],
        "prior_circulars": [],
        "facts_text": "Trigger 2025-12-05T23:39:47 [SWIFT, GRB]",
    }
    bad_draft = {
        "title": "ZTF Optical Counterpart to GRB 251205B",
        "abstract": "We observed the localization of GRB 251205B with ZTF.",
    }
    findings = run_deterministic_preflight(
        "gcn_circular", bad_draft, gcn_facts_ungrounded
    )
    assert any(
        f["severity"] == "major"
        and f["category"] == "data_integrity"
        and "GRB 251205B" in f["claim"]
        for f in findings
    )

    # Provisional marker suppresses false positive
    provisional_draft = {
        "title": "ZTF Optical Counterpart to Swift trigger 2025-12-05T23:39:47",
        "abstract": "Tentatively designated GRB 251205B [confirm] pending GCN notice.",
    }
    prov_findings = run_deterministic_preflight(
        "gcn_circular", provisional_draft, gcn_facts_ungrounded
    )
    assert not any("Ungrounded GRB" in f["claim"] for f in prov_findings)

    # Grounded GRB name + historical comparison pass cleanly
    gcn_facts_grounded = {
        **gcn_facts_ungrounded,
        "aliases": ["GRB 251205A"],
    }
    good_draft = {
        "title": "ZTF Optical Counterpart to GRB 251205A",
        "abstract": (
            "We observed GRB 251205A with ZTF. Its optical decay is similar to GRB 170817A."
        ),
    }
    ok_findings = run_deterministic_preflight(
        "gcn_circular", good_draft, gcn_facts_grounded
    )
    assert not any("Ungrounded GRB" in f["claim"] for f in ok_findings)


def test_historical_replay_as_of_cutoff_filters_late_ingested_fp():
    """as_of / created_before excludes forced photometry ingested after the historical cutoff."""
    from skyportal.utils.publication_review import (
        filter_records_as_of,
        parse_as_of_cutoff,
    )

    phot_points = [
        {
            "mjd": 61356.357766,
            "filter": "ztfr",
            "mag": 19.8867,
            "magerr": 0.1907,
            "origin": None,
            "created_at": "2026-11-12T08:46:29.395001",
        },
        {
            "mjd": 61356.357766,
            "filter": "ztfr",
            "mag": 19.9060,
            "magerr": 0.1199,
            "origin": "fp",
            "created_at": "2026-11-22T07:21:34.186511",
        },
    ]

    cutoff_dt, cutoff_mjd, cutoff_iso = parse_as_of_cutoff("2026-11-12T11:27:07.948Z")
    assert cutoff_dt is not None
    assert cutoff_mjd == pytest.approx(61356.477175, abs=1e-4)
    assert cutoff_iso is not None

    kept = filter_records_as_of(phot_points, cutoff_dt, mjd_cutoff=cutoff_mjd)
    assert len(kept) == 1
    assert kept[0]["origin"] is None
    assert kept[0]["mag"] == pytest.approx(19.8867)

    # Strict created_before + created_after window (as used by MCP get_photometry)
    after_dt, _, _ = parse_as_of_cutoff("2026-11-12T08:00:00Z")
    windowed = filter_records_as_of(
        phot_points
        + [{"mjd": 61356.3, "mag": 20.0, "origin": None, "created_at": None}],
        cutoff_dt,
        after_dt=after_dt,
        allow_missing_timestamp=False,
    )
    assert len(windowed) == 1
    assert windowed[0]["mag"] == pytest.approx(19.8867)


def test_parse_atel_ref_and_context_extraction():
    """Normalize ATel references/URLs/bibcodes and extract prior ATels into source facts."""
    from skyportal.utils.atels import (
        ATEL_BASE_URL,
        extract_atel_context,
        parse_atel_ref,
    )
    from skyportal.utils.valency import extract_source_facts

    for sample in (
        "17123",
        "#17123",
        "ATel #17123",
        "ATel 17123",
        "2025ATel17123....1C",
        "https://www.astronomerstelegram.org/?read=17123",
    ):
        parsed = parse_atel_ref(sample)
        assert parsed == {
            "atel_id": 17123,
            "atel_label": "ATel #17123",
            "url": f"{ATEL_BASE_URL}/?read=17123",
        }

    with pytest.raises(ValueError):
        parse_atel_ref("not-an-atel")

    prior = extract_atel_context(
        {"summary": "Follow-up of ATel #17001"},
        comments=[
            {
                "origin": "human",
                "text": "See https://www.astronomerstelegram.org/?read=17042 and ATel 17001",
            }
        ],
    )
    assert [a["atel_id"] for a in prior] == [17001, 17042]

    facts = extract_source_facts(
        {"id": "ZTF25acgbeof", "summary": "Reported in ATel #17001"},
        agent_comments=[{"origin": "human", "text": "Confirmed in ATel #17042"}],
        include_curated_references=False,
    )
    assert [a["atel_id"] for a in facts["prior_atels"]] == [17001, 17042]
    assert "ATel #17001" in facts["facts_text"]


def test_atel_template_formatting_and_preflight_rules():
    """ATel formatter enforces HTML/auto-link rules and referee catches ATel policy violations."""
    from skyportal.utils.atels import (
        ATEL_MAX_CHARS,
        ATEL_POST_URL,
        build_atel_template_draft,
        format_atel,
    )

    facts = {
        "obj_id": "ZTF25acgbeof",
        "tns_name": "AT 2025afws",
        "ra": 200.272177,
        "dec": 29.9288024,
        "redshift": 1.1,
        "instruments": ["ZTF"],
        "bands": [{"filter": "ztfr", "peak_mag": 19.1, "n_detections": 4}],
        "first_detection": {
            "mjd": 61015.35,
            "utc": "2025-12-06T08:24:00Z",
            "filter": "ztfr",
            "mag": 19.1,
        },
        "last_nondetection": {
            "mjd": 61014.35,
            "filter": "ztfr",
            "limiting_mag": 20.6,
        },
        "classifications": [{"classification": "GRB Afterglow"}],
        "multiwavelength": {"has_xray": True, "has_radio": False},
        "gcn_events": [{"dateobs": "2025-12-05T23:39:47", "tags": ["SWIFT", "GRB"]}],
        "prior_gcn_circulars": [{"circular_id": 43020, "subject": "GRB 251205A"}],
        "prior_atels": [{"atel_id": 17001, "atel_label": "ATel #17001"}],
        "public_page_url": "https://fritz.science/public/sources/ZTF25acgbeof/version/abc",
        "literature": [],
    }

    draft = build_atel_template_draft(facts)
    formatted = format_atel(
        draft,
        facts,
        authors=[
            {
                "name": "M. Coughlin",
                "affiliation": "UMN",
                "email": "cough052@umn.edu",
            }
        ],
    )
    assert formatted["webform_url"] == ATEL_POST_URL
    assert formatted["within_char_limit"] is True
    assert formatted["char_count"] < ATEL_MAX_CHARS
    assert formatted["authors"] == "M. Coughlin (UMN)"
    assert formatted["email"] == "cough052@umn.edu"
    assert "Optical" in formatted["wavebands"]
    assert "X-ray" in formatted["wavebands"]
    assert "Gamma Ray" in formatted["wavebands"]
    assert "Gamma-Ray Burst" in formatted["subjects"]
    assert "Transient" in formatted["subjects"]
    assert "<p>" in formatted["body_html"]
    assert "ATel #17001" in formatted["body_html"]
    assert "GCN #43020" in formatted["body_html"]
    assert "2025 Dec 6.35 UT" in formatted["body_html"]
    assert formatted["optional_link_url"] == facts["public_page_url"]

    # Well-formed ATel template draft passes deterministic pre-flight with 0 blockers/majors
    ok_findings = run_deterministic_preflight("atel", draft, facts)
    assert not any(f["severity"] in ("blocker", "major") for f in ok_findings)

    # GCN event ATel template also works cleanly
    gcn_facts = {
        "scope": "gcn_event",
        "dateobs": "2025-12-05T23:39:47",
        "event_label": "GRB 251205A",
        "tags": ["SWIFT", "GRB"],
        "candidates": [
            {
                "obj_id": "ZTF25acgbeof",
                "tns_name": "AT 2025afws",
                "status": "confirmed",
                "ra": 200.272177,
                "dec": 29.9288024,
                "peak_mag": 19.1,
                "peak_filter": "ztfr",
            }
        ],
        "prior_circulars": [{"circular_id": 43020, "subject": "GRB 251205A"}],
        "literature": [],
    }
    gcn_atel = build_atel_template_draft(gcn_facts)
    assert not any(
        f["severity"] in ("blocker", "major")
        for f in run_deterministic_preflight("atel", gcn_atel, gcn_facts)
    )

    # Referee catches ATel policy violations: >4000 chars, forbidden tags, ALL CAPS, Markdown, missing '#'
    bad_atel = {
        "title": "OPTICAL COUNTERPART DISCOVERY",
        "abstract": "## Observations\nSee ATel 17001 and GCN 43020 <img src='x.png'><font size='3'>text</font> "
        + ("a " * 2100),
        "sections": {"discovery_and_observations": "Details."},
    }
    bad_findings = run_deterministic_preflight("atel", bad_atel, facts)
    claims = [f["claim"] for f in bad_findings]
    assert any("4000-character limit" in c for c in claims)
    assert any("Disallowed HTML tag" in c and "IMG" in c for c in claims)
    assert any("ALL-CAPS" in c for c in claims)
    assert any("Markdown headings" in c for c in claims)
    assert any("Missing '#' for ATel auto-linking" in c for c in claims)
    assert any("<font>" in c for c in claims)

    # Bare object name title flagged as major
    bare_title = {
        "title": "ZTF25acgbeof",
        "abstract": "Observed ZTF25acgbeof at r = 19.1 mag (AB).",
    }
    bare_findings = run_deterministic_preflight("atel", bare_title, facts)
    assert any(
        f["severity"] == "major" and "Non-descriptive ATel title" in f["claim"]
        for f in bare_findings
    )


def test_forced_first_detection_called_an_alert_is_flagged():
    from skyportal.utils.valency import extract_source_facts

    photometry = [
        {"mjd": 61352.3578, "filter": "ztfr", "mag": 19.906, "origin": "fp"},
        {"mjd": 61353.30, "filter": "ztfg", "mag": 19.5, "origin": None},
    ]
    facts = extract_source_facts(
        {"id": "ZTF26achnxhr", "ra": 10.0, "dec": 20.0},
        photometry=photometry,
        include_curated_references=False,
    )
    assert facts["first_detection"]["forced"] is True
    assert facts["last_detection"]["forced"] is False
    assert "(forced photometry, not an alert)" in facts["facts_text"]

    wrong = {
        "title": "GRB 261111A: ZTF candidates",
        "abstract": "Its first alert-level detection was r = 19.91 on Nov 8.",
    }
    findings = run_deterministic_preflight("gcn_circular", wrong, facts)
    assert any(
        f["claim"] == "First detection called an alert detection" for f in findings
    )

    right = {
        "title": "GRB 261111A: ZTF candidates",
        "abstract": "Forced photometry first detects it at r = 19.91 on Nov 8.",
    }
    findings = run_deterministic_preflight("gcn_circular", right, facts)
    assert not any("alert detection" in f["claim"] for f in findings)
