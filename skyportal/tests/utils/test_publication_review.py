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
            "id": "source:ZTF24lhc:valency",
            "scope": "source",
            "resource_id": "ZTF24lhc",
            "channel": "valency",
            "title": "AT 2024lhc Draft",
            "status": "needs_revision",
            "draft": {"title": "AT 2024lhc Draft", "abstract": "...", "sections": {}},
            "review": {
                "verdict": "revise",
                "counts": {"blocker": 0, "major": 1, "minor": 0},
            },
            "updated_at": "2026-12-05T10:00:00+00:00",
        },
        {
            "id": "source:ZTF24lhc:valency",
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
            "abstract": "We observed 84% of the localization probability with ZTF.",
            "sections": {
                "counterpart_candidates": "No viable kilonova candidate found."
            },
        },
        {
            "primary_alias": "S261205a",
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
    from skyportal.utils.gcn_circulars import format_gcn_circular
    from skyportal.utils.valency_reports import (
        build_gcn_template_draft,
        extract_gcn_event_facts,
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
