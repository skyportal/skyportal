import io
import json
import math
import tarfile
import tomllib
import zipfile
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from skyportal.utils.valency import (
    VALENCY_SUBMIT_URL,
    ExportBundlePublisher,
    ValencyHubCliClient,
    ValencyHubCliPublisher,
    build_template_draft,
    build_valency_bundle,
    build_valency_tarball,
    draft_valency_analysis,
    escape_latex,
    extract_source_facts,
    format_latex_prose,
    get_valency_publisher,
    normalize_license,
    parse_valency_work_ref,
    render_valency_latex,
)


def _sample_source():
    return {
        "id": "ZTF26aaabbbb",
        "tns_name": "AT2026xyz",
        "ra": 180.123456,
        "dec": 15.654321,
        "gal_lon": 255.4,
        "gal_lat": 74.2,
        "ebv": 0.032,
        "redshift": 0.045,
        "redshift_error": 0.001,
        "summary": "Fast-rising blue optical transient in a nearby spiral galaxy.",
    }


def _sample_photometry():
    return [
        {
            "mjd": 61200.1,
            "mag": None,
            "magerr": None,
            "limiting_mag": 20.6,
            "filter": "ztfg",
            "instrument_name": "ZTF",
            "origin": "alert",
        },
        {
            "mjd": 61201.2,
            "mag": 18.42,
            "magerr": 0.06,
            "limiting_mag": 20.5,
            "filter": "ztfg",
            "instrument_name": "ZTF",
            "origin": "alert",
        },
        {
            "mjd": 61202.3,
            "mag": 17.85,
            "magerr": 0.04,
            "limiting_mag": 20.4,
            "filter": "ztfg",
            "instrument_name": "ZTF",
            "origin": "alert",
        },
        {
            "mjd": 61202.35,
            "mag": 18.10,
            "magerr": 0.05,
            "limiting_mag": 20.3,
            "filter": "ztfr",
            "instrument_name": "ZTF",
            "origin": "alert",
        },
    ]


def _sample_spectra():
    return [
        {
            "id": 42,
            "instrument": "SEDM",
            "telescope": "P60",
            "observed_at": "2026-06-05T04:15:00",
            "wavelengths": [3800.0, 5500.0, 9100.0],
            "fluxes": [1.0, 2.0, 1.5],
            "type": "source",
            "label": "initial",
        }
    ]


def _sample_classifications():
    return [
        {
            "classification": "Type Ia",
            "probability": 0.94,
            "ml": False,
            "taxname": "Sitewide Taxonomy",
        },
        {
            "classification": "SN",
            "probability": 0.88,
            "ml": True,
            "taxname": "BTSbot",
        },
    ]


def test_parse_valency_work_ref_and_license_normalization():
    bare = parse_valency_work_ref("W_v57sv5av")
    assert bare["work_id"] == "W_v57sv5av"
    assert bare["permalink_id"] == "vlnc:W_v57sv5av"
    assert bare["url"] == "https://hub.valency.io/works/W_v57sv5av"

    versioned = parse_valency_work_ref("vlnc:W_v57sv5av_v2")
    assert versioned["version"] == 2
    assert versioned["url"] == "https://hub.valency.io/works/W_v57sv5av_v2"

    sub_url = parse_valency_work_ref(
        "https://hub.valency.io/submit/continue/11111111-2222-3333-4444-555555555555"
    )
    assert sub_url["work_id"] == "11111111-2222-3333-4444-555555555555"
    assert sub_url["permalink_id"].startswith("valency-draft:")

    uid = parse_valency_work_ref("11111111-2222-3333-4444-555555555555")
    assert uid["work_id"] == "11111111-2222-3333-4444-555555555555"

    assert normalize_license("CC BY 4.0") == "CC-BY-4.0"
    assert normalize_license("CC-BY-SA-4.0") == "CC-BY-SA-4.0"
    with pytest.raises(ValueError):
        normalize_license("MIT")

    with pytest.raises(ValueError):
        parse_valency_work_ref("W_01iloabc")
    with pytest.raises(ValueError):
        parse_valency_work_ref("https://example.com/not-valency")


def test_extract_source_facts_computes_verified_metrics():
    facts = extract_source_facts(
        _sample_source(),
        photometry=_sample_photometry(),
        spectroscopy=_sample_spectra(),
        classifications=_sample_classifications(),
        gcn_events=[
            {
                "dateobs": datetime(2026, 6, 3, 12),
                "aliases": ["S260603a"],
                "tags": ["BNS"],
            }
        ],
        public_page_url="https://fritz.science/public/sources/ZTF26aaabbbb/version/abc",
    )
    assert facts["obj_id"] == "ZTF26aaabbbb"
    assert facts["tns_name"] == "AT2026xyz"
    assert facts["n_detections"] == 3
    assert facts["n_upper_limits"] == 1
    assert facts["coords"]["hms"].startswith("12:00:")
    assert facts["dm"] is not None
    assert facts["luminosity_distance_mpc"] > 150
    assert facts["peak_abs_mag"] is not None
    assert facts["last_nondetection"]["limiting_mag"] == 20.6
    assert len(facts["bands"]) == 2
    assert facts["spectroscopy"][0]["wavelength_min_angstrom"] == 3800.0
    assert "S260603a" in facts["facts_text"]
    assert facts["gcn_events"][0]["dateobs"] == "2026-06-03T12:00:00"
    assert (
        "2026-06-03T12:00:00"
        in build_template_draft(facts)["sections"]["discovery_and_observations"]
    )


def test_draft_valency_analysis_template_and_assistant_fallback():
    facts = extract_source_facts(_sample_source(), photometry=_sample_photometry())
    tpl = draft_valency_analysis(facts, assistant_cfg={}, use_assistant=True)
    assert tpl["draft_mode"] == "template"
    assert tpl["machine_contribution"]["used_ai"] is False

    llm_json = {
        "title": "ZTF26aaabbbb (AT2026xyz): Early Photometry and SEDM Spectroscopy",
        "abstract": "We report public ZTF photometry of ZTF26aaabbbb at z=0.045.",
        "sections": {
            "discovery_and_observations": "Discovered at MJD 61201.2000.",
            "photometry_and_spectroscopy": "Peaked at ztfg = 17.85 AB mag.",
            "interpretation": "Consistent with a nearby Type Ia supernova.",
            "followup_recommendations": "Continued optical monitoring is encouraged.",
        },
        "keywords": ["supernovae", "ZTF", "AT2026xyz"],
        "version_notes": "Initial v1 public report.",
    }
    ok_resp = MagicMock()
    ok_resp.raise_for_status.return_value = None
    ok_resp.json.return_value = {
        "choices": [{"message": {"content": f"```json\n{json.dumps(llm_json)}\n```"}}]
    }

    with patch("skyportal.utils.valency.requests.post") as mock_post:
        mock_post.side_effect = [RuntimeError("primary down"), ok_resp]
        draft = draft_valency_analysis(
            facts,
            assistant_cfg={
                "base_url": "http://primary/v1",
                "model": "qwen-primary",
                "fallback": [
                    {
                        "base_url": "http://fallback/v1",
                        "model": "qwen-fallback",
                    }
                ],
            },
            use_assistant=True,
            author_notes="Highlight rapid rise.",
        )

    assert mock_post.call_count == 2
    assert draft["draft_mode"] == "assistant"
    assert draft["assistant_model"] == "qwen-fallback"
    assert draft["machine_contribution"]["used_ai"] is True


def test_extract_source_facts_diagnostics_and_fritz_agents():
    phot = _sample_photometry() + [
        {
            "mjd": 61212.3,
            "mag": 18.95,
            "magerr": 0.05,
            "limiting_mag": 20.5,
            "filter": "ztfg",
            "instrument_name": "ZTF",
        },
        {
            "mjd": 61212.35,
            "mag": 18.70,
            "magerr": 0.05,
            "limiting_mag": 20.4,
            "filter": "ztfr",
            "instrument_name": "ZTF",
        },
    ]
    facts = extract_source_facts(
        _sample_source(),
        photometry=phot,
        analyses=[
            {
                "service_name": "FLARE (OSG)",
                "analysis_type": "lightcurve_fitting",
                "status_message": "FLARE: SN_Ia (p=0.79), 90% set {SN_Ia, TDE}",
            },
            {
                "service_name": "NGSF (OSG)",
                "analysis_type": "spectrum_fitting",
                "status_message": "NGSF matched Ia-norm at z=0.045 (chi2/dof=1.9)",
            },
        ],
        agent_comments=[
            {
                "origin": "skybot",
                "text": "Reading: Evidence favors a SN Ia at z=0.045 with FLARE/ORACLE agreement.",
            }
        ],
        literature=[
            {
                "title": "Early-time optical observations of Type Ia supernovae",
                "year": 2024,
                "bibcode": "2024ApJ...999...10A",
                "authors": ["A. Astronomer"],
            }
        ],
    )
    diag = facts["diagnostics"]
    assert diag["obs_baseline_days"] > 10.0
    assert diag["rest_baseline_days"] < diag["obs_baseline_days"]
    assert diag["approx_peak_luminosity_erg_s"] is not None
    assert diag["optical_spectral_index_beta"] is not None
    assert any(
        r["filter"] == "ztfg" and "overall_powerlaw_alpha" in r
        for r in diag["decline_rates"]
    )
    assert any(
        c["color"] == "g-r" and "first_spectral_index_beta" in c for c in diag["colors"]
    )
    assert "FLARE (OSG)" in facts["facts_text"]
    assert "[skybot]" in facts["facts_text"]
    assert "2024ApJ...999...10A" in facts["facts_text"]

    tpl = build_template_draft(facts)
    assert tpl["machine_contribution"]["used_ai"] is True
    tool_names = [t["name"] for t in tpl["machine_contribution"]["tools"]]
    assert "FLARE (OSG)" in tool_names
    assert "NGSF (OSG)" in tool_names
    assert any("skybot" in name for name in tool_names)

    # Verify spectroscopy plot + bibliography rendering in build_valency_bundle
    dense_spec = [
        {
            "id": 99,
            "instrument": "LRIS",
            "telescope": "Keck I",
            "observed_at": "2026-06-05T04:15:00",
            "wavelengths": [3500.0 + i * 200.0 for i in range(30)],
            "fluxes": [1.0 + 0.05 * (i % 5) for i in range(30)],
        }
    ]
    bundle = build_valency_bundle(
        tpl,
        facts,
        photometry=phot,
        spectroscopy=dense_spec,
        include_lightcurve_plot=True,
    )
    assert bundle["has_spectra_plot"] is True
    assert r"\begin{thebibliography}" in bundle["latex"]
    assert r"\bibitem{ref1}" in bundle["latex"]
    assert r"figures/spectra.png" in bundle["latex"]
    with zipfile.ZipFile(io.BytesIO(bundle["bundle_bytes"]), "r") as zf:
        assert "figures/spectra.png" in zf.namelist()
        assert zf.read("figures/spectra.png").startswith(b"\x89PNG")


def test_build_valency_bundle_generates_valid_toml_zip_and_deterministic_tarball():
    facts = extract_source_facts(
        _sample_source(),
        photometry=_sample_photometry(),
        spectroscopy=_sample_spectra(),
        classifications=_sample_classifications(),
    )
    draft = build_template_draft(facts, author_notes="50% flux drop & 100_days check")
    bundle = build_valency_bundle(
        draft,
        facts,
        photometry=_sample_photometry(),
        authors=[
            {
                "given_names": "Michael",
                "family_name": "Coughlin",
                "email": "mcoughlin@umn.edu",
                "affiliation": "University of Minnesota",
                "me": True,
            }
        ],
        license_name="CC BY 4.0",
        primary_field="physics-and-astronomy",
        include_lightcurve_plot=True,
    )

    assert bundle["filename"] == "valency_ZTF26aaabbbb.zip"
    assert bundle["has_lightcurve_plot"] is True
    assert r"50\%" in bundle["latex"]
    assert r"100\_days" in bundle["latex"]

    # Verify valency.toml is valid TOML matching CLI v1 schema
    parsed_toml = tomllib.loads(bundle["valency_toml"])
    assert parsed_toml["schema_version"] == 1
    assert parsed_toml["tex"] == "main.tex"
    assert parsed_toml["license"] == "CC-BY-4.0"
    assert parsed_toml["attested"] is True
    assert parsed_toml["fields"]["primary"] == "physics-and-astronomy"
    assert parsed_toml["authors"][0]["given_names"] == "Michael"
    assert parsed_toml["authors"][0]["family_name"] == "Coughlin"
    assert parsed_toml["authors"][0]["me"] is True
    assert parsed_toml["ai"]["none"] is True
    assert parsed_toml["ancillary"]["answer"] == "no"

    # ZIP includes valency.toml for terminal `valency submit`
    with zipfile.ZipFile(io.BytesIO(bundle["bundle_bytes"]), "r") as zf:
        names = set(zf.namelist())
        assert {
            "valency.toml",
            "main.tex",
            "valency_metadata.json",
            "ancillary/facts.json",
            "ancillary/photometry.csv",
            "figures/lightcurve.png",
        } <= names
        assert zf.read("figures/lightcurve.png").startswith(b"\x89PNG")

    # Deterministic .tar.gz excludes valency.toml (matching valency-cli)
    tarball = bundle["tarball"]
    with tarfile.open(fileobj=io.BytesIO(tarball["tar_bytes"]), mode="r:gz") as tf:
        tar_names = set(tf.getnames())
        assert "valency.toml" not in tar_names
        assert "main.tex" in tar_names
        assert "figures/lightcurve.png" in tar_names

    # Re-packing identical files produces identical sha256
    t1 = build_valency_tarball({"main.tex": b"hello", "valency.toml": b"ignored"})
    t2 = build_valency_tarball({"main.tex": b"hello"})
    assert t1["sha256"] == t2["sha256"]
    assert [m["path"] for m in t1["manifest"]] == ["main.tex"]
    assert escape_latex("a_b & c% $1 #2") == r"a\_b \& c\% \$1 \#2"


def test_valency_hub_cli_v1_publisher_end_to_end_and_dry_run():
    facts = extract_source_facts(_sample_source(), photometry=_sample_photometry())
    draft = build_template_draft(facts)
    draft["draft_mode"] = "assistant"
    draft["assistant_model"] = "qwen3-27b"
    draft["machine_contribution"] = {
        "used_ai": True,
        "statement": "Drafted via assistant.",
        "tools": [
            {
                "name": "SkyPortal Assistant (qwen3-27b)",
                "roles": ["Writing — original draft"],
            }
        ],
    }
    bundle = build_valency_bundle(draft, facts, photometry=_sample_photometry())

    # Export mode when no token configured
    exp_pub = get_valency_publisher({})
    assert isinstance(exp_pub, ExportBundlePublisher)
    assert exp_pub.direct_publish_enabled is False
    exp_res = exp_pub.publish(bundle, draft)
    assert exp_res["status"] == "ready_for_terminal"
    assert "valency submit" in exp_res["cli_command"]

    # HTTPS enforcement
    with pytest.raises(ValueError):
        ValencyHubCliClient("tok_secret", hub_url="http://hub.valency.io")
    assert (
        ValencyHubCliClient("tok_secret", hub_url="http://localhost:8080").hub_url
        == "http://localhost:8080"
    )

    def _resp(status, body=None):
        m = MagicMock(status_code=status, headers={})
        m.text = json.dumps(body) if body is not None else ""
        m.json.return_value = body if body is not None else {}
        return m

    ref_payload = {
        "licenses": [{"id": "CC-BY-4.0"}],
        "credit_roles": [
            {"key": "Writing — original draft"},
            {"key": "Formal Analysis"},
        ],
        "domains": [{"fields": [{"slug": "physics-and-astronomy"}]}],
        "machine_templates": [
            {
                "id": "tmpl-uuid-1",
                "display_name": "Other LLM",
                "components": [],
                "requires_display_name": True,
            }
        ],
    }
    sub_uuid = "11111111-2222-3333-4444-555555555555"
    work_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    # 1. Dry-run validates via /reference + /check only
    pub = get_valency_publisher({}, token_override="tok_123456789012345678901234")
    assert isinstance(pub, ValencyHubCliPublisher)
    with patch("skyportal.utils.valency.requests.request") as mock_req:
        mock_req.side_effect = [_resp(200, ref_payload), _resp(204)]
        dry = pub.publish(bundle, draft, dry_run=True)
    assert dry["status"] == "validated"
    assert dry["answers"]["ai"]["kind"] == "contributors"
    assert dry["answers"]["ai"]["contributors"][0]["template_id"] == "tmpl-uuid-1"
    assert mock_req.call_count == 2

    # 2. Full submit: reference -> check -> create -> presigned upload -> poll -> metadata -> PATCH -> finalize
    with (
        patch("skyportal.utils.valency.requests.request") as mock_req,
        patch("skyportal.utils.valency.requests.post") as mock_upload,
        patch("skyportal.utils.valency.time.sleep", return_value=None),
    ):
        mock_req.side_effect = [
            _resp(200, ref_payload),  # GET /reference
            _resp(204),  # POST /check
            _resp(
                201,
                {
                    "id": sub_uuid,
                    "upload": {
                        "url": "https://storage.valency.io/upload",
                        "fields": {"key": "uploads/abc", "policy": "sig"},
                        "expires_at": "2026-12-02T20:00:00Z",
                    },
                },
            ),  # POST /submissions
            _resp(200, {"id": sub_uuid, "status": "processing"}),  # poll 1
            _resp(
                200,
                {
                    "id": sub_uuid,
                    "status": "ready_to_finalize",
                    "submission_url": f"https://hub.valency.io/submit/continue/{sub_uuid}",
                },
            ),  # poll 2
            _resp(
                200,
                {
                    "metadata": {"title": "Parsed"},
                    "etag": "etag-99",
                    "authors_read_only": False,
                },
            ),  # GET /metadata
            _resp(204),  # PATCH /submissions/{id}
            _resp(
                200,
                {
                    "id": sub_uuid,
                    "status": "finalized",
                    "work_id": work_uuid,
                    "submission_url": f"https://hub.valency.io/submit/continue/{sub_uuid}",
                },
            ),  # POST /finalize
        ]
        mock_upload.return_value = _resp(204)

        res = pub.publish(bundle, draft, target_work_id=None, dry_run=False)

    assert res["status"] == "finalized"
    assert res["submission_id"] == sub_uuid
    assert res["work_id"] == work_uuid
    assert res["review_url"] == f"https://hub.valency.io/submit/continue/{sub_uuid}"

    # Verify presigned upload omitted Authorization header and put fields before file
    upload_headers = mock_upload.call_args.kwargs["headers"]
    assert "Authorization" not in upload_headers
    upload_files = mock_upload.call_args.kwargs["files"]
    assert upload_files[-1][0] == "file"
    assert upload_files[-1][1][0] == "archive.tar.gz"

    # Verify PATCH sent If-Match with quoted etag
    patch_call = mock_req.call_args_list[6]
    assert patch_call.args[0] == "PATCH"
    assert (
        patch_call.kwargs[
            "extra_headers" if "extra_headers" in patch_call.kwargs else "headers"
        ]["If-Match"]
        == '"etag-99"'
    )

    # 3. finalize_refused (names_not_set) preserves draft URL + profile URL cleanly
    with (
        patch("skyportal.utils.valency.requests.request") as mock_req,
        patch("skyportal.utils.valency.requests.post") as mock_upload,
        patch("skyportal.utils.valency.time.sleep", return_value=None),
    ):
        mock_req.side_effect = [
            _resp(200, ref_payload),
            _resp(204),
            _resp(
                201,
                {
                    "id": sub_uuid,
                    "upload": {
                        "url": "https://storage.valency.io/upload",
                        "fields": {"key": "uploads/abc"},
                    },
                },
            ),
            _resp(
                200,
                {
                    "id": sub_uuid,
                    "status": "ready_to_finalize",
                    "submission_url": f"https://hub.valency.io/submit/continue/{sub_uuid}",
                },
            ),
            _resp(200, {"metadata": {}, "etag": "etag-1", "authors_read_only": False}),
            _resp(204),
            _resp(
                422,
                {
                    "code": "finalize_refused",
                    "reason": "names_not_set",
                    "message": "Set your given and family name before you finalize.",
                },
            ),
        ]
        mock_upload.return_value = _resp(204)
        refused = pub.publish(bundle, draft, dry_run=False)

    assert refused["status"] == "names_not_set"
    assert refused["submission_id"] == sub_uuid
    assert refused["review_url"] == f"https://hub.valency.io/submit/continue/{sub_uuid}"
    assert refused["profile_url"] == "https://hub.valency.io/account/settings"

    # 4. Updating an existing work checks GET /works/{work_id}:
    #    - short-circuits if raw_sha256 is unchanged
    #    - submits target_work_id on check + create_submission when archive changed
    with patch("skyportal.utils.valency.requests.request") as mock_req:
        mock_req.side_effect = [
            _resp(
                200,
                {
                    "id": work_uuid,
                    "title": "Existing work",
                    "removed": False,
                    "raw_sha256": bundle["tarball"]["sha256"],
                    "open_submission_id": None,
                },
            )
        ]
        unchanged = pub.publish(bundle, draft, target_work_id=work_uuid, dry_run=False)
    assert unchanged["status"] == "unchanged"
    assert unchanged["work_id"] == work_uuid

    with (
        patch("skyportal.utils.valency.requests.request") as mock_req,
        patch("skyportal.utils.valency.requests.post") as mock_upload,
        patch("skyportal.utils.valency.time.sleep", return_value=None),
    ):
        mock_req.side_effect = [
            _resp(
                200,
                {
                    "id": work_uuid,
                    "title": "Existing work",
                    "removed": False,
                    "raw_sha256": "0" * 64,
                    "open_submission_id": None,
                },
            ),  # GET /works/{work_id}
            _resp(200, ref_payload),
            _resp(204),  # POST /check with target
            _resp(
                201,
                {
                    "id": sub_uuid,
                    "upload": {
                        "url": "https://storage.valency.io/upload",
                        "fields": {"key": "uploads/v2"},
                    },
                },
            ),
            _resp(
                200,
                {
                    "id": sub_uuid,
                    "status": "ready_to_finalize",
                    "submission_url": f"https://hub.valency.io/submit/continue/{sub_uuid}",
                },
            ),
            _resp(200, {"metadata": {}, "etag": "etag-v2", "authors_read_only": True}),
            _resp(204),
            _resp(
                200,
                {
                    "id": sub_uuid,
                    "status": "finalized",
                    "work_id": work_uuid,
                    "submission_url": f"https://hub.valency.io/submit/continue/{sub_uuid}",
                },
            ),
        ]
        mock_upload.return_value = _resp(204)
        v2 = pub.publish(bundle, draft, target_work_id=work_uuid, dry_run=False)

    assert v2["status"] == "finalized"
    assert v2["is_new_version"] is True
    assert v2["work_id"] == work_uuid
    assert mock_req.call_args_list[2].kwargs["json"]["target"] == work_uuid
    assert mock_req.call_args_list[3].kwargs["json"]["target"] == work_uuid

    # 5. In-place resolution of integrity_response_required via /integrity-answer -> PATCH -> finalize
    finding_uuid = "22222222-3333-4444-5555-666666666666"
    with patch("skyportal.utils.valency.requests.request") as mock_req:
        mock_req.side_effect = [
            _resp(
                200,
                {
                    "answer": "new_version",
                    "notice_status": "answered",
                    "version_of": work_uuid,
                    "submission": {
                        "id": sub_uuid,
                        "status": "ready_to_finalize",
                        "submission_url": f"https://hub.valency.io/submit/continue/{sub_uuid}",
                    },
                },
            ),  # POST /integrity-answer
            _resp(200, ref_payload),  # GET /reference
            _resp(
                200,
                {"metadata": {}, "etag": "etag-after-link", "authors_read_only": False},
            ),  # GET /metadata
            _resp(204),  # PATCH /submissions/{id}
            _resp(
                200,
                {
                    "id": sub_uuid,
                    "status": "finalized",
                    "work_id": work_uuid,
                    "submission_url": f"https://hub.valency.io/submit/continue/{sub_uuid}",
                },
            ),  # POST /finalize
        ]
        resolved = pub.resolve_integrity(
            sub_uuid, finding_uuid, "new_version", bundle, draft
        )

    assert resolved["status"] == "finalized"
    assert resolved["is_new_version"] is True
    assert resolved["work_id"] == work_uuid
    assert resolved["version_of"] == work_uuid
    assert mock_req.call_args_list[0].kwargs["json"] == {
        "finding_id": finding_uuid,
        "answer": "new_version",
    }


def test_render_lightcurve_handles_sentinel_errors_and_distant_limits():
    from skyportal.utils.valency import render_lightcurve_png

    phot = _sample_photometry() + [
        {
            "mjd": 61250.0,
            "mag": 24.5,
            "magerr": 99.0,  # sentinel error value
            "limiting_mag": None,
            "filter": "sdssg",
            "instrument_name": "LMI",
        },
        {
            "mjd": 62100.0,  # distant archival limit ~850d later
            "mag": None,
            "magerr": None,
            "limiting_mag": 20.1,
            "filter": "ztfr",
            "instrument_name": "ZTF",
        },
    ]
    png = render_lightcurve_png("ZTF26aaabbbb", phot)
    assert png is not None
    assert png.startswith(b"\x89PNG")


def test_skyportal_fitter_results_table_and_fit_plots():
    from skyportal.utils.valency import summarize_analysis_results

    redback = summarize_analysis_results(
        "Redback (OSG)",
        {
            "source": "arnett",
            "medians": {"t0": 61354.77, "f_nickel": 0.372, "mej": 3.93, "vej": 10324.7},
            "log_evidence": -19.43,
            "log_evidence_error": 0.21,
        },
    )
    assert redback["model"] == "arnett"
    assert redback["parameters"]["mej"] == "3.930"
    assert "-19.43 +/- 0.21" in redback["parameters"]["lnZ"]

    mosfit = summarize_analysis_results(
        "MOSFiT (OSG)",
        {
            "model": "default",
            "posterior_medians": {
                "mejecta": 11.005,
                "fnickel": 0.489,
                "avhost": 0.0047,
            },
        },
    )
    assert mosfit["model"] == "default"
    assert "mejecta=11.005" in mosfit["summary_line"]

    fiesta = summarize_analysis_results(
        "Fiesta (OSG)",
        {
            "models": {
                "BazinModel": {"t0": 7.46, "log10_tau_rise": 0.58},
                "EvolvingBlackbodyModel": {"log10_temperature_0": 4.16},
            }
        },
    )
    assert "BazinModel" in fiesta["model"]
    assert "Bazin" in fiesta["parameters"]

    salt = summarize_analysis_results(
        "jax-snana (OSG)",
        {
            "source": "SALT3.DOVEKIE",
            "PKMJD": 61371.98,
            "PKMJD_err": 1.31,
            "x1": -2.123,
            "x1_err": 1.965,
            "c": -0.025,
            "mB": 17.85,
            "chi_squared": 15.0,
            "ndof": 30,
        },
    )
    assert salt["model"] == "SALT3.DOVEKIE"
    assert salt["parameters"]["chi2/dof"] == "0.50"

    snid = summarize_analysis_results(
        "SNID-SAGE (OSG)",
        {
            "classification": {
                "type": "Ia",
                "subtype": "Ia-norm",
                "redshift": 0.0595,
                "age": 1.0,
                "age_error": 3.7,
                "match_quality": "Medium",
            },
            "template_matches": [{"template": "sn2000dn", "score": 6.43}],
        },
    )
    assert snid["parameters"]["top_template"] == "sn2000dn"

    ngsf = summarize_analysis_results(
        "NGSF (OSG)",
        {
            "passes": {
                "free_z": {
                    "rows": [
                        {
                            "SN": "Ia-norm/2015N/LRIS",
                            "GALAXY": "Sc",
                            "Z": 0.069,
                            "Phase": -2.0,
                            "Frac(SN)": 0.648,
                        }
                    ]
                }
            }
        },
    )
    assert ngsf["parameters"]["template"] == "Ia-norm/2015N/LRIS"

    facts = extract_source_facts(
        _sample_source(),
        photometry=_sample_photometry(),
        analyses=[
            {
                "id": 142368,
                "service_name": "Redback (OSG)",
                "analysis_type": "lightcurve_fitting",
                "status_message": "redback fit complete (model=arnett)",
                "results": {
                    "source": "arnett",
                    "medians": {"mej": 3.93, "vej": 10324.7},
                    "log_evidence": -19.43,
                },
            }
        ],
    )
    assert "Fitted parameters:" in facts["facts_text"]
    assert "mej=3.930" in facts["facts_text"]

    tpl = build_template_draft(facts)
    fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    bundle = build_valency_bundle(
        tpl,
        facts,
        photometry=_sample_photometry(),
        analysis_plots=[
            {
                "service_name": "SNID-SAGE (OSG)",
                "format": "png",
                "bytes": fake_png,
                "caption": "SNID-SAGE best-fit spectral template match.",
            }
        ],
    )
    assert bundle["analysis_plot_count"] == 1
    assert r"\label{tab:analyses}" in bundle["latex"]
    assert "figures/analysis_1_snid_sage_osg.png" in bundle["latex"]
    with zipfile.ZipFile(io.BytesIO(bundle["bundle_bytes"]), "r") as zf:
        names = set(zf.namelist())
        assert "ancillary/analyses.json" in names
        assert "figures/analysis_1_snid_sage_osg.png" in names


def test_blackbody_sed_fitting_recovers_temperature_and_luminosity():
    """Rest-frame blackbody SED fitter uses sncosmo/G23 bandpasses to recover T_BB and R_BB."""
    import math

    from skyportal.utils.valency import (
        _C_CGS,
        _MPC_TO_CM,
        _planck_b_nu,
        resolve_bandpass_properties,
    )

    z = 0.05
    dl_mpc = 220.0
    ebv = 0.04
    t_true = 14000.0
    r_true = 1.2e15
    dl_cm = dl_mpc * _MPC_TO_CM

    # Verify native sncosmo bandpass resolution (bessell* are built into sncosmo)
    # alongside UV/optical/NIR survey filters.
    filters = ("uvot::uvw1", "bessellb", "bessellv", "bessellr", "besselli", "2massj")
    phot = []
    for filt in filters:
        props = resolve_bandpass_properties(filt)
        assert props is not None
        wave_a, a_over_ebv = props
        nu_obs = _C_CGS / (wave_a * 1e-8)
        nu_rest = nu_obs * (1.0 + z)
        l_nu = 4.0 * math.pi * math.pi * (r_true**2) * _planck_b_nu(nu_rest, t_true)
        f_nu = l_nu * (1.0 + z) / (4.0 * math.pi * dl_cm**2)
        mag0 = -2.5 * math.log10(f_nu) - 48.6
        mag_obs = mag0 + a_over_ebv * ebv
        phot.append(
            {
                "mjd": 60300.1,
                "filter": filt,
                "mag": mag_obs,
                "magerr": 0.04,
                "instrument_name": "UVOT/Optical/NIR",
            }
        )

    src = {**_sample_source(), "redshift": z, "luminosity_distance": dl_mpc, "ebv": ebv}
    facts = extract_source_facts(src, photometry=phot)
    bb_list = facts["diagnostics"]["blackbody_epochs"]
    assert len(bb_list) == 1
    bb = bb_list[0]
    assert 12500.0 <= bb["temperature_k"] <= 15500.0
    assert 0.8e15 <= bb["radius_cm"] <= 1.6e15
    assert bb["luminosity_bol_erg_s"] > 1e42
    assert "bessellv" in bb["bands"]
    assert "2massj" in bb["bands"]
    assert "Rest-frame blackbody SED fit" in facts["facts_text"]


def test_host_context_and_fitter_plausibility_guardrails():
    """Host offset/kpc, public catalog annotations, and fitter sanity checks surface cleanly."""
    from skyportal.utils.valency import assess_analysis_plausibility

    src = {
        **_sample_source(),
        "redshift": 0.08,
        "host": {
            "name": "SDSS J1000+2000",
            "catalog_name": "GLADE",
            "redshift": 0.0801,
        },
        "host_offset": 2.5,
    }
    anns = [
        {"origin": "LegacySurvey", "data": {"z_phot_median": 0.079}},
        {"origin": "AllWISE", "data": {"w1mpro": 14.2, "w2mpro": 13.1}},
        {"origin": "PS1", "data": {"sgscore1": 0.08}},
        {"origin": "valency:ignored", "data": {"work_id": "abc"}},
    ]
    bad_mosfit = {
        "id": 99,
        "service_name": "MOSFiT",
        "analysis_type": "lightcurve_fitting",
        "status_message": "mosfit complete",
        "results": {
            "model": "default",
            "posterior_medians": {"mejecta": 81.4, "vejecta": 62000.0},
            "chi_squared": 250.0,
            "ndof": 10,
        },
    }
    clss = [{"classification": "AGN", "probability": 0.94, "ml": True}]
    facts = extract_source_facts(
        src,
        photometry=_sample_photometry(),
        classifications=clss,
        analyses=[bad_mosfit],
        annotations=anns,
    )
    hctx = facts["host_context"]
    assert hctx["host_galaxy"]["name"] == "SDSS J1000+2000"
    assert hctx["host_offset_arcsec"] == 2.5
    assert (
        hctx["projected_offset_kpc"] is not None and hctx["projected_offset_kpc"] > 1.0
    )
    assert any("photo-z=0.079" in c for c in hctx["catalog_crossmatches"])
    assert any("W1-W2=+1.10" in c for c in hctx["catalog_crossmatches"])
    assert not any("valency:ignored" in c for c in hctx["catalog_crossmatches"])

    warnings = assess_analysis_plausibility(
        "MOSFiT", "default", bad_mosfit["results"], classifications=clss
    )
    assert len(warnings) >= 3
    assert "PLAUSIBILITY CAVEAT:" in facts["facts_text"]


def test_format_latex_prose_and_claim_verification():
    """format_latex_prose handles \\cite{}, safe inline math, and blocks unsafe TeX macros."""
    from skyportal.utils.valency import format_latex_prose, verify_valency_draft

    prose = (
        r"At $z = 1.193$, $\nu L_\nu \approx 10^{45}$ erg/s matches jetted TDEs [1, 3] "
        r"and earlier studies [1--3]. Cost was $500 and 100% public. "
        r"Evil $\input{/etc/passwd}$ must be escaped."
    )
    rendered = format_latex_prose(prose, n_literature=3)
    assert r"$z = 1.193$" in rendered
    assert r"$\nu L_\nu \approx 10^{45}$" in rendered
    assert r"\cite{ref1,ref3}" in rendered
    assert r"\cite{ref1,ref2,ref3}" in rendered
    assert r"100\%" in rendered
    assert r"\input{" not in rendered
    assert r"\textbackslash{}input" in rendered

    facts = extract_source_facts(
        _sample_source(),
        photometry=_sample_photometry(),
        literature=[{"title": "Paper One", "year": 2022, "arxiv_id": "2211.16530"}],
    )
    good_draft = build_template_draft(facts)
    v_good = verify_valency_draft(good_draft, facts, n_tables=2, n_figures=2)
    assert v_good["passed"] is True

    bad_draft = {
        **good_draft,
        "abstract": "See [9], Table 5, Figure 4, and z = 2.500.",
    }
    v_bad = verify_valency_draft(bad_draft, facts, n_tables=2, n_figures=1)
    assert v_bad["passed"] is False
    joined = " ".join(v_bad["warnings"])
    assert "[9]" in joined
    assert "Table 5" in joined
    assert "Figure 4" in joined
    assert "z = 2.5" in joined


def test_cutout_phase_space_color_panel_spectra_csv_and_tns_related():
    """Verify new cutout/phase-space/color figures, spectra CSV ancillary, and TNS [[related]]."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    # Create a real tiny valid PNG in memory for cutout test.
    fig, ax = plt.subplots(figsize=(1, 1), dpi=32)
    ax.imshow(np.zeros((16, 16)))
    img_buf = io.BytesIO()
    fig.savefig(img_buf, format="png")
    plt.close(fig)
    thumb_png = img_buf.getvalue()

    phot = []
    for day in range(5):
        mjd = 60300.0 + day * 2.0
        phot.append(
            {"mjd": mjd, "filter": "ztfg", "mag": 18.0 + 0.1 * day, "magerr": 0.05}
        )
        phot.append(
            {
                "mjd": mjd + 0.05,
                "filter": "ztfr",
                "mag": 18.2 + 0.06 * day,
                "magerr": 0.05,
            }
        )
    specs = [
        {
            "id": 777,
            "telescope": "Keck I",
            "instrument": "LRIS",
            "observed_at": "2024-01-03T05:00:00",
            "wavelengths": [4000.0 + 100.0 * i for i in range(25)],
            "fluxes": [1e-16] * 25,
            "errors": [1e-17] * 25,
        }
    ]
    facts = extract_source_facts(
        _sample_source(),
        photometry=phot,
        spectroscopy=specs,
        public_page_url="https://fritz.science/public/sources/ZTF24aaabbb/version/abc",
    )
    tpl = build_template_draft(facts)
    bundle = build_valency_bundle(
        tpl,
        facts,
        photometry=phot,
        spectroscopy=specs,
        thumbnails=[
            {"type": "new", "bytes": thumb_png, "survey": "ZTF"},
            {"type": "ref", "bytes": thumb_png, "survey": "ZTF"},
            {"type": "sub", "bytes": thumb_png, "survey": "ZTF"},
            {"type": "ls", "bytes": thumb_png},
        ],
    )
    assert bundle["has_cutout_plot"] is True
    assert bundle["has_lightcurve_plot"] is True
    assert bundle["has_spectra_plot"] is True
    assert bundle["has_phase_space_plot"] is True
    assert bundle["verification"]["passed"] is True
    assert "https://www.wis-tns.org/object/2026xyz" in bundle["valency_toml"]
    assert "figures/cutout.png" in bundle["latex"]
    assert "figures/phase_space.png" in bundle["latex"]
    with zipfile.ZipFile(io.BytesIO(bundle["bundle_bytes"]), "r") as zf:
        names = set(zf.namelist())
        assert "figures/cutout.png" in names
        assert "figures/phase_space.png" in names
        assert "ancillary/spectrum_777.csv" in names


def test_gcn_event_and_group_digest_valency_bundles():
    """GCN multi-messenger report and Group sample digest build valid Valency bundles."""
    from skyportal.utils.valency_reports import (
        build_gcn_template_draft,
        build_gcn_valency_bundle,
        build_group_template_draft,
        build_group_valency_bundle,
        extract_gcn_event_facts,
        extract_group_digest_facts,
    )

    gcn_facts = extract_gcn_event_facts(
        {
            "dateobs": "2024-04-22T21:35:13",
            "aliases": ["LVC#S240422ed"],
            "tags": ["BNS", "Significant"],
            "properties": {"BNS": 0.92, "FAR": 1e-10},
        },
        localizations=[
            {
                "id": 1,
                "localization_name": "bayestar.multiorder.fits",
                "properties": {
                    "area_50": 45.0,
                    "area_90": 210.0,
                    "distmean": 188.0,
                    "diststd": 42.0,
                },
            }
        ],
        observation_plans=[
            {
                "instrument": "ZTF",
                "status": "complete",
                "statistics": {"probability": 0.72, "area": 180.0},
                "num_observations": 42,
            }
        ],
        candidates=[
            {
                "obj_id": "ZTF24aakxyza",
                "tns_name": "AT 2024xyz",
                "status": "rejected",
                "redshift": 0.041,
                "peak_mag": 18.8,
                "classification": "SN Ia",
                "explanation": "Spectroscopically classified as unrelated SN Ia.",
            }
        ],
    )
    gcn_draft = build_gcn_template_draft(gcn_facts)
    gcn_bundle = build_gcn_valency_bundle(gcn_draft, gcn_facts)
    assert gcn_bundle["verification"]["passed"] is True
    assert "LVC\\#S240422ed" in gcn_bundle["latex"]
    assert r"\label{tab:gcn_candidates}" in gcn_bundle["latex"]
    with zipfile.ZipFile(io.BytesIO(gcn_bundle["bundle_bytes"]), "r") as zf:
        names = set(zf.namelist())
        assert "main.tex" in names
        assert "valency.toml" in names
        assert "ancillary/candidates.csv" in names

    group_sources = [
        {
            "obj_id": "ZTF24aa0001",
            "tns_name": "SN 2024aaa",
            "ra": 150.1,
            "dec": 20.2,
            "redshift": 0.032,
            "peak_mag": 17.5,
            "peak_filter": "ztfg",
            "classification": "SN Ia",
            "n_detections": 3,
            "n_spectra": 1,
            "photometry": _sample_photometry(),
        },
        {
            "obj_id": "ZTF24aa0002",
            "ra": 152.3,
            "dec": 21.4,
            "redshift": 0.085,
            "peak_mag": 18.9,
            "peak_filter": "ztfr",
            "classification": "TDE",
            "n_detections": 3,
            "n_spectra": 0,
            "photometry": _sample_photometry(),
        },
    ]
    grp_facts = extract_group_digest_facts(
        {
            "id": 42,
            "name": "RCF Bright Transients",
            "description": "Volume-limited ZTF sample.",
        },
        group_sources,
        start_date="2024-01-01",
        end_date="2024-06-30",
    )
    grp_draft = build_group_template_draft(grp_facts)
    grp_bundle = build_group_valency_bundle(
        grp_draft, grp_facts, source_entries=group_sources
    )
    assert grp_bundle["has_sample_grid"] is True
    assert grp_bundle["verification"]["passed"] is True
    assert "figures/sample_grid.png" in grp_bundle["latex"]
    with zipfile.ZipFile(io.BytesIO(grp_bundle["bundle_bytes"]), "r") as zf:
        names = set(zf.namelist())
        assert "figures/sample_grid.png" in names
        assert "ancillary/sample_catalog.csv" in names


def test_multiwavelength_radio_xray_diagnostics_and_broadband_sed():
    """Radio (mJy/GHz) and X-ray observations produce equipartition stats, stacked LC, and broadband SED."""
    import math

    # Construct AT 2022cmc-like multi-wavelength photometry (optical + VLA/SMA radio + Swift/XRT).
    def _mjy_to_ab(mjy: float) -> float:
        return -2.5 * math.log10(mjy * 1e-26) - 48.6

    def _nufnu_to_ab(nu_f_nu: float, wave_a: float) -> float:
        freq_hz = 2.99792458e10 / (wave_a * 1e-8)
        return -2.5 * math.log10(nu_f_nu / freq_hz) - 48.6

    phot = [
        # Optical ZTF detections
        {
            "mjd": 59622.0,
            "filter": "ztfg",
            "mag": 19.3,
            "magerr": 0.08,
            "instrument_name": "ZTF",
        },
        {
            "mjd": 59622.05,
            "filter": "ztfr",
            "mag": 19.0,
            "magerr": 0.06,
            "instrument_name": "ZTF",
        },
        {
            "mjd": 59622.1,
            "filter": "ztfi",
            "mag": 18.8,
            "magerr": 0.07,
            "instrument_name": "ZTF",
        },
        {
            "mjd": 59630.0,
            "filter": "ztfr",
            "mag": 21.5,
            "magerr": 0.12,
            "instrument_name": "ZTF",
        },
        # Multi-frequency radio/sub-mm (self-absorbed rising to 15 GHz, optically thin at 230 GHz)
        {
            "mjd": 59635.0,
            "filter": "radio-6GHz",
            "mag": _mjy_to_ab(0.18),
            "magerr": 0.1,
            "instrument_name": "VLA",
        },
        {
            "mjd": 59635.2,
            "filter": "radio-15GHz",
            "mag": _mjy_to_ab(0.95),
            "magerr": 0.08,
            "instrument_name": "VLA",
        },
        {
            "mjd": 59635.3,
            "filter": "sma-230GHz",
            "mag": _mjy_to_ab(0.45),
            "magerr": 0.12,
            "instrument_name": "SMA",
        },
        {
            "mjd": 59660.0,
            "filter": "radio-15GHz",
            "mag": _mjy_to_ab(1.4),
            "magerr": 0.07,
            "instrument_name": "VLA",
        },
        # X-ray Swift/XRT decay
        {
            "mjd": 59625.0,
            "filter": "swiftxrt",
            "mag": _nufnu_to_ab(1.5e-11, 31.0),
            "magerr": 0.15,
            "instrument_name": "Swift/XRT",
        },
        {
            "mjd": 59635.0,
            "filter": "swiftxrt",
            "mag": _nufnu_to_ab(3.0e-12, 31.0),
            "magerr": 0.18,
            "instrument_name": "Swift/XRT",
        },
        {
            "mjd": 59655.0,
            "filter": "swiftxrt",
            "mag": _nufnu_to_ab(6.0e-13, 31.0),
            "magerr": 0.2,
            "instrument_name": "Swift/XRT",
        },
    ]

    src = {
        **_sample_source(),
        "id": "ZTF22aaajecp",
        "tns_name": "AT 2022cmc",
        "redshift": 1.193,
        "ebv": 0.011,
    }
    facts = extract_source_facts(src, photometry=phot)

    # Optical band summaries must exclude radio/X-ray so peak AB mag is not polluted.
    opt_filters = {b["filter"] for b in facts["bands"]}
    assert opt_filters == {"ztfg", "ztfr", "ztfi"}

    mw = facts["multiwavelength"]
    assert mw["has_radio"] is True
    assert mw["has_xray"] is True
    assert mw["n_radio_detections"] == 4
    assert mw["n_xray_detections"] == 3
    assert mw["radio_spectral_index"] is not None
    assert mw["radio_equipartition"] is not None
    assert mw["radio_equipartition"]["r_eq_cm"] > 1e16
    assert mw["radio_equipartition"]["e_eq_erg"] > 1e47
    assert mw["xray_decay_alpha"] is not None and mw["xray_decay_alpha"] > 0.5
    assert mw["xray_to_optical_ratio"] is not None and mw["xray_to_optical_ratio"] > 0.0
    assert "Minimal synchrotron equipartition estimate" in facts["facts_text"]
    assert "X-ray temporal power-law decay index" in facts["facts_text"]

    draft = build_template_draft(facts)
    bundle = build_valency_bundle(draft, facts, photometry=phot)
    assert bundle["has_lightcurve_plot"] is True
    assert bundle["has_multiwavelength_lc"] is True
    assert bundle["has_broadband_sed"] is True
    assert bundle["verification"]["passed"] is True
    assert r"\label{tab:multiwavelength}" in bundle["latex"]
    assert "figures/multiwavelength_lc.png" in bundle["latex"]
    assert "figures/broadband_sed.png" in bundle["latex"]
    with zipfile.ZipFile(io.BytesIO(bundle["bundle_bytes"]), "r") as zf:
        names = set(zf.namelist())
        assert "figures/multiwavelength_lc.png" in names
        assert "figures/broadband_sed.png" in names
        assert "ancillary/multiwavelength.csv" in names


def test_latex_date_defaults_to_today_and_preserves_angstrom_and_concise_abstract():
    from datetime import UTC, datetime

    facts = extract_source_facts(_sample_source(), photometry=_sample_photometry())
    draft = build_template_draft(facts)

    # Concise abstract avoids dumping raw coordinates or detection/upper-limit counts.
    assert "RA =" not in draft["abstract"]
    assert "upper limit" not in draft["abstract"].lower()

    today_utc = datetime.now(UTC).strftime("%Y-%m-%d")
    latex_default = render_valency_latex(draft, facts)
    assert rf"\date{{{today_utc}}}" in latex_default

    latex_explicit = render_valency_latex(draft, facts, date_utc="2026-06-15")
    assert r"\date{2026-06-15}" in latex_explicit

    # \AA and Unicode Å render cleanly without double-escaping.
    prose = format_latex_prose(r"Range 3781--9599 \AA and 4000 Å [1].", n_literature=1)
    assert r"\textbackslash{}AA" not in prose
    assert prose.count(r"\AA{}") == 2
    assert r"\cite{ref1}" in prose


def test_grb_prompt_amati_plane_bpl_jet_break_and_fiesta_redback_joint():
    import math

    t0 = 61109.21
    phot = []
    # Construct achromatic broken power-law afterglow (t_b = 7.5 d, alpha1 = 0.5 -> alpha2 = 1.5)
    # with an emerging late-time SN bump around +25 d across sdssg and sdssr.
    dts = [0.5, 1.0, 1.8, 2.8, 4.0, 5.5, 7.5, 10.0, 13.0, 16.5, 22.0, 25.0, 28.0, 32.0]
    for filt, m_b in (("sdssg", 19.0), ("sdssr", 18.6)):
        for dt in dts:
            ratio = dt / 7.5
            s = 3.0
            m_ag = m_b + (2.5 / s) * math.log10(
                0.5 * (ratio ** (s * 0.5) + ratio ** (s * 1.5))
            )
            # Add a late SN bump peaking ~0.9 mag brighter than extrapolated afterglow at dt=25 d.
            if dt >= 20.0:
                sn_boost = -0.95 * math.exp(-0.5 * ((dt - 25.5) / 5.0) ** 2)
                m_obs = m_ag + sn_boost
            else:
                m_obs = m_ag
            phot.append(
                {
                    "mjd": t0 + dt,
                    "filter": filt,
                    "mag": round(m_obs, 3),
                    "magerr": 0.04,
                    "instrument_name": "SEDM",
                }
            )

    gcn_events = [
        {
            "dateobs": "2026-03-10T05:02:24",
            "trigger_id": "794811749",
            "aliases": ["GRB 260310A", "Fermi#794811749"],
            "tags": ["Fermi", "GBM", "GRB", "long"],
            "properties": {
                "T90": 45.0,
                "fluence": 5.9e-6,
                "E_peak": 165.0,
            },
        }
    ]
    analyses = [
        {
            "id": 2059,
            "service_name": "Fiesta_OSG",
            "status_message": "fiesta grouped fit: 2/2 models",
            "results": {
                "models": {
                    "AfterglowModel": {"log10_E0": 52.8, "thetaObs": 0.05},
                    "BazinModel": {"t0": 61109.3, "tau_fall": 12.0},
                }
            },
            "model_lightcurves": {
                "AfterglowModel": {
                    "sdssr": [
                        [t0 + d, 18.0 + 0.08 * d, 17.8 + 0.08 * d, 18.2 + 0.08 * d]
                        for d in (1.0, 7.5, 15.0, 25.0)
                    ]
                }
            },
        },
        {
            "id": 2060,
            "service_name": "Redback_OSG",
            "status_message": "redback fit complete (model=arnett)",
            "results": {
                "source": "arnett",
                "medians": {"f_nickel": 0.10, "mej": 3.5, "vej": 10000.0},
                "log_evidence": -38.2,
                "log_evidence_error": 0.4,
            },
        },
    ]

    src = {
        **_sample_source(),
        "id": "ZTF26aakjzdt",
        "tns_name": "AT 2026fgk",
        "redshift": 0.153,
        "ebv": 0.030,
    }
    facts = extract_source_facts(
        src,
        photometry=phot,
        classifications=[
            {"classification": "long GRB", "probability": 1.0, "ml": False}
        ],
        gcn_events=gcn_events,
        analyses=analyses,
    )

    gp = facts["grb_prompt"]
    assert gp is not None
    assert gp["grb_name"] == "GRB 260310A"
    assert gp["mission"] == "Fermi-GBM"
    assert gp["e_iso_erg"] is not None and gp["e_iso_erg"] > 1e50
    assert (
        gp["e_peak_rest_kev"] is not None
        and abs(gp["e_peak_rest_kev"] - 165.0 * 1.153) < 1.0
    )
    assert gp["amati_offset_dex"] is not None
    assert "Prompt GRB / Fermi-GBM properties" in facts["facts_text"]

    jb = facts["diagnostics"]["jet_break"]
    assert jb is not None
    assert jb["achromatic"] is True
    assert 5.0 <= jb["median_t_break_days"] <= 10.5
    assert jb["median_alpha2"] > jb["median_alpha1"] + 0.4
    assert (
        jb["theta_jet_deg_fiducial"] is not None and jb["theta_jet_deg_fiducial"] > 2.0
    )
    assert jb.get("late_rebrightening_bump") is not None
    assert "Broken power-law achromatic jet-break detection" in facts["facts_text"]

    joint = facts["joint_afterglow_sn"]
    assert joint is not None
    assert joint["afterglow_service"] == "Fiesta_OSG"
    assert joint["sn_service"] == "Redback_OSG"
    assert joint["sn_parameters"]["M_Ni_Msun"] == "0.350"
    assert "E_K_erg" in joint["sn_parameters"]
    assert "Joint Afterglow + Supernova model synthesis" in facts["facts_text"]

    draft = build_template_draft(facts)
    bundle = build_valency_bundle(draft, facts, photometry=phot, analyses=analyses)
    assert bundle["has_amati_plot"] is True
    assert bundle["has_lightcurve_plot"] is True
    assert bundle["verification"]["passed"] is True
    assert "figures/amati_plane.png" in bundle["latex"]
    with zipfile.ZipFile(io.BytesIO(bundle["bundle_bytes"]), "r") as zf:
        assert "figures/amati_plane.png" in set(zf.namelist())


def test_ngsf_spectral_diagnostics_unpacking():
    from skyportal.utils.valency import summarize_analysis_results

    ngsf_results = {
        "passes": {
            "fixed_z": {
                "rows": [
                    {
                        "SN": "Ic-BL/sn1998bw",
                        "GALAXY": "Sc",
                        "Z": 0.153,
                        "Phase": 21.0,
                        "Frac(SN)": 0.85,
                    }
                ]
            }
        },
        "spectral_diagnostics": {
            "summary": {
                "v_phot_km_s": 16545.4,
                "v_phot_err_km_s": 777.9,
                "v_phot_line": "Si II 6355",
                "continuum_model": "powerlaw+blackbody",
                "continuum_temp_k": 6720.0,
                "powerlaw_beta_lambda": 0.91,
                "balmer_ebv_host": 0.301,
            },
            "absorption_lines": [
                {"line": "O I 7774", "velocity_km_s": 14570.0, "pew_a": 95.2},
                {"line": "Si II 6355", "velocity_km_s": 16545.4, "pew_a": 107.0},
            ],
            "host_emission_lines": [
                {
                    "line": "[O II] 3727",
                    "z_measured": 0.1530,
                    "ew_a": 26.4,
                    "snr": 15.9,
                },
                {"line": "Halpha", "z_measured": 0.1530, "ew_a": 34.6, "snr": 13.9},
            ],
        },
    }
    res = summarize_analysis_results("NGSF_Analysis", ngsf_results)
    assert res["model"] == "NGSF"
    assert res["parameters"]["v_phot"] == "16545 +/- 778 km/s (Si II 6355)"
    assert "T=6720 K" in res["parameters"]["continuum"]
    assert "O I 7774 14570 km/s" in res["parameters"]["abs_lines"]
    assert "Halpha" in res["parameters"]["host_lines"]
    assert res["parameters"]["balmer_E(B-V)_host"] == "0.301 mag"


def test_forced_photometry_outburst_filtering_and_characteristic_duration():
    """Pre-flare forced-photometry noise spikes are stripped while preserving real outburst & t_1/2."""
    # Pre-flare 2019-2022 isolated forced-photometry noise spikes.
    phot = [
        {"mjd": 58522.5, "mag": 21.5, "magerr": 0.35, "filter": "ztfr", "origin": "fp"},
        {"mjd": 59309.2, "mag": 21.4, "magerr": 0.32, "filter": "ztfg", "origin": "fp"},
        {"mjd": 59504.5, "mag": 18.2, "magerr": 0.25, "filter": "ztfr", "origin": "fp"},
    ]
    # Sustained 2024 TDE flare peaking at MJD 60500 (mag 18.0), FWHM ~ 60 d obs.
    for dt in range(-30, 95, 5):
        mag = 18.0 + 0.75 * ((dt / 30.0) ** 2)
        phot.append(
            {
                "mjd": 60500.0 + dt,
                "mag": round(mag, 3),
                "magerr": 0.06,
                "filter": "ztfg",
                "instrument_name": "ZTF",
            }
        )
    source = {
        "id": "ZTF24tde01",
        "ra": 180.0,
        "dec": 35.0,
        "redshift": 0.20,
        "ebv": 0.02,
    }
    facts = extract_source_facts(source, photometry=phot)
    assert facts["diagnostics"]["n_pre_outburst_filtered"] == 3
    assert facts["first_detection"]["mjd"] == pytest.approx(60470.0, abs=0.5)
    assert facts["diagnostics"]["obs_baseline_days"] < 150.0

    cd = facts["diagnostics"]["characteristic_duration"]
    assert cd is not None
    assert cd["t_half_obs_days"] == pytest.approx(60.0, rel=0.15)
    assert cd["t_half_rest_days"] == pytest.approx(50.0, rel=0.15)

    # Phase space renders cleanly using t_1/2.
    from skyportal.utils.valency import render_phase_space_png

    png = render_phase_space_png("ZTF24tde01", facts)
    assert png is not None and png[:8] == b"\x89PNG\r\n\x1a\n"


def test_jet_break_rejects_rising_turnaround_and_spectra_handles_dict_instrument():
    """Rising-to-falling peaks do not trigger false jet breaks; dict instruments render cleanly."""
    from skyportal.utils.valency import _fit_single_band_bpl, render_spectra_png

    # Rising-to-falling curve: alpha1 < 0 before peak, alpha2 > 0 after peak.
    t0 = 60420.0
    pts = [
        (t0 + dt, 19.2 + 0.8 * ((math.log10(dt) - math.log10(60.0)) ** 2), 0.05)
        for dt in [5, 10, 18, 30, 45, 60, 80, 110, 150, 200, 260, 320]
    ]
    assert _fit_single_band_bpl(pts, t0) is None

    # Spectrum with SkyPortal API nested dict in sp["instrument"] must not dump dict text.
    spec = {
        "id": 101,
        "instrument": {
            "id": 3,
            "name": "LRIS",
            "telescope": {"id": 62, "name": "Keck I 10m"},
        },
        "observed_at": "2024-07-02T05:00:00",
        "wavelengths": [3500.0 + 10.0 * i for i in range(400)],
        "fluxes": [1.0 + 0.01 * math.sin(i / 5.0) for i in range(400)],
    }
    facts = extract_source_facts(
        {"id": "ZTF24spec1", "ra": 250.0, "dec": 30.0, "redshift": 0.2},
        spectroscopy=[spec],
    )
    assert facts["spectroscopy"][0]["instrument"] == "LRIS"
    assert facts["spectroscopy"][0]["telescope"] == "Keck I 10m"
    png = render_spectra_png("ZTF24spec1", [spec], redshift=0.2, first_mjd=60450.0)
    assert png is not None and png[:8] == b"\x89PNG\r\n\x1a\n"


def test_tde_blackbody_evolution_boom_thermal_and_substructure():
    """Blackbody evolution, BOOM thermal ingestion, and precursor/rebrightening detection work end-to-end."""
    z = 0.19
    dl_cm = 950.0 * 3.0856775814913673e24
    c_cgs, h_cgs, kb_cgs = 2.99792458e10, 6.62607015e-27, 1.380649e-16

    def _bb_mag(wave_a: float, temp_k: float, r_cm: float) -> float:
        nu_rest = (c_cgs / (wave_a * 1e-8)) * (1.0 + z)
        x = (h_cgs * nu_rest) / (kb_cgs * temp_k)
        b_nu = (2.0 * h_cgs * (nu_rest**3) / (c_cgs**2)) / math.expm1(x)
        l_nu = 4.0 * (math.pi**2) * (r_cm**2) * b_nu
        f_nu = l_nu * (1.0 + z) / (4.0 * math.pi * (dl_cm**2))
        return -2.5 * math.log10(f_nu) - 48.6

    phot = []
    # Precursor (day +2 peaking at ~19.5 -> dipping to ~21.2 at day +8),
    # main flare (day +45 peaking at ~18.0 with UVOT),
    # decline (day +150), and late rebrightening (day +340).
    schedule = [
        (60462.0, 19.5, None),
        (60465.0, 20.4, None),
        (60469.0, 21.3, None),
        (60485.0, 19.6, None),
        (60495.0, 18.6, None),
        (60505.0, 18.0, (20000.0, 2.0e15)),
        (60520.0, 18.2, (19500.0, 1.8e15)),
        (60550.0, 18.7, None),
        (60600.0, 19.3, (18000.0, 1.3e15)),
        (60720.0, 21.2, None),
        (60750.0, 21.3, None),
        (60810.0, 20.2, None),
        (60830.0, 20.1, None),
    ]
    uv_bands = [
        ("uvot::uvw2", 2030.0),
        ("uvot::uvm2", 2231.0),
        ("uvot::uvw1", 2634.0),
        ("ztfg", 4770.0),
        ("ztfr", 6231.0),
    ]
    for mjd, g_mag, bb_spec in schedule:
        phot.append({"mjd": mjd, "mag": g_mag, "magerr": 0.06, "filter": "ztfg"})
        if bb_spec is not None:
            t_k, r_cm = bb_spec
            for filt, wa in uv_bands:
                if filt == "ztfg":
                    continue
                phot.append(
                    {
                        "mjd": mjd + 0.1,
                        "mag": round(_bb_mag(wa, t_k, r_cm), 3),
                        "magerr": 0.06,
                        "filter": filt,
                    }
                )

    annotations = [
        {
            "origin": "boom:lightcurve_fitting",
            "data": {
                "thermal_log_temp_peak": 4.30,
                "thermal_cooling_rate": -0.0004,
                "thermal_chi2": 1.2,
            },
        }
    ]
    source = {"id": "ZTF24kmq_syn", "ra": 180.6, "dec": 35.4, "redshift": z, "ebv": 0.0}
    facts = extract_source_facts(source, photometry=phot, annotations=annotations)
    diag = facts["diagnostics"]
    bb_evo = diag["blackbody_evolution"]
    assert bb_evo is not None
    assert bb_evo["n_uv_epochs"] >= 3
    assert bb_evo["n_fixed_tbb_epochs"] >= 2
    assert bb_evo["peak_temperature_k"] == pytest.approx(20000.0, rel=0.25)
    assert bb_evo["boom_thermal"]["temp_peak_k"] == pytest.approx(19952.6, rel=0.02)

    sub = diag["substructure"]
    assert sub["precursor"] is not None
    assert sub["precursor"]["significance_sigma"] >= 3.0
    assert sub["rebrightening"] is not None
    assert sub["rebrightening"]["amplitude_mag"] >= 0.8

    draft = build_template_draft(facts)
    bundle = build_valency_bundle(draft, facts, photometry=phot)
    assert bundle["has_blackbody_evolution_plot"] is True
    assert bundle["has_precursor_plot"] is True
    assert "figures/blackbody_evolution.png" in bundle["latex"]
    assert "figures/precursor_flux.png" in bundle["latex"]


def test_tde_host_decomposition_smbh_xray_variability_and_multi_source():
    """Host+BB decomposition, SMBH scaling, rapid X-ray variability, FP check, and multi-source comparison."""
    from skyportal.utils.valency_tde import (
        build_multi_source_comparison,
        run_bimodality_bootstrap,
    )

    z = 0.2045
    w_rest = [3100.0 + 8.0 * i for i in range(520)]
    w_obs = [w * (1.0 + z) for w in w_rest]
    # Synthetic passive red host (flat-red continuum) + 20,000 K TDE blackbody at early epochs.
    host_flux = [1e-16 * ((w / 5000.0) ** 0.7) for w in w_rest]

    def _bb_flam(w: float, t_k: float) -> float:
        x = 1.438776877e8 / (w * t_k)
        xp = 1.438776877e8 / (5000.0 * t_k)
        return math.exp(
            -5.0 * math.log(w / 5000.0)
            - math.log(math.expm1(x))
            + math.log(math.expm1(xp))
        )

    specs = [
        {
            "id": 1,
            "instrument_name": "LRIS",
            "observed_at": "2024-07-02T05:00:00",
            "wavelengths": w_obs,
            "fluxes": [
                h + 1.2e-16 * _bb_flam(w, 20000.0) for h, w in zip(host_flux, w_rest)
            ],
        },
        {
            "id": 2,
            "instrument_name": "KAST",
            "observed_at": "2024-08-28T05:00:00",
            "wavelengths": w_obs,
            "fluxes": [
                h + 0.6e-16 * _bb_flam(w, 18000.0) for h, w in zip(host_flux, w_rest)
            ],
        },
        {
            "id": 3,
            "instrument_name": "LRIS",
            "observed_at": "2025-06-01T05:00:00",
            "wavelengths": w_obs,
            "fluxes": host_flux,
        },
    ]

    # X-ray photometry showing a 3x change in 2 hours (0.083 d) + hard Gamma=2.1 + deep VLA radio limit.
    # Convert 1e-12 erg/s/cm^2 at 2 keV (~4.84e17 Hz) to AB mag via f_nu = nu*F_nu / nu.
    def _xray_mag(nu_f_nu_cgs: float) -> float:
        f_nu = nu_f_nu_cgs / 4.835978e17
        return -2.5 * math.log10(f_nu) - 48.6

    phot = [
        {"mjd": 60430.0, "mag": 19.2, "magerr": 0.05, "filter": "ztfg"},
        {"mjd": 60500.0, "mag": 19.0, "magerr": 0.05, "filter": "ztfg"},
        {
            "mjd": 60510.00,
            "mag": _xray_mag(5.0e-13),
            "magerr": 0.12,
            "filter": "swiftxrt",
            "photon_index": 2.1,
        },
        {
            "mjd": 60510.08,
            "mag": _xray_mag(1.6e-12),
            "magerr": 0.12,
            "filter": "swiftxrt",
            "photon_index": 2.0,
        },
        {
            "mjd": 60520.0,
            "mag": None,
            "limiting_mag": 21.8,  # ~7 uJy at 6 GHz -> L_R << J1644
            "filter": "radio-6GHz",
        },
    ]

    source = {
        "id": "ZTF24lhc_syn",
        "tns_name": "AT 2024lhc",
        "ra": 252.7,
        "dec": 32.8,
        "redshift": z,
        "ebv": 0.02,
    }
    facts = extract_source_facts(
        source,
        photometry=phot,
        spectroscopy=specs,
        host_properties={
            "sigma_star_km_s": 230.5,
            "sigma_star_err_km_s": 19.8,
            "log_m_gal": 11.39,
        },
        annotations=[{"origin": "allwise", "data": {"w1mpro": 14.28, "w2mpro": 13.99}}],
    )

    smbh = facts["smbh"]
    assert smbh["log_mbh_sigma"] == pytest.approx(8.76, abs=0.02)
    assert smbh["log_mbh_mgal"] == pytest.approx(8.81, abs=0.02)
    assert smbh["exceeds_schwarzschild_hills_mass"] is True

    tde_spec = facts["tde_spectroscopy"]
    assert tde_spec is not None
    assert tde_spec["is_featureless"] is True
    assert tde_spec["oiii_5007_detected"] is False
    assert tde_spec["radiative_agn_ruled_out"] is True

    xrt = facts["xray_radio_tde"]
    assert xrt is not None
    assert xrt["xray_variability"]["min_dt_rest_hours"] < 2.5
    assert xrt["xray_variability"]["r_x_upper_limit_rg"] < 15.0
    assert xrt["xray_spectral_state"]["state"] == "hard/coronal"
    assert xrt["radio_jet_constraints"]["j1644_like_jet_disfavored"] is True

    # Bootstrap bimodality test on bimodal vs unimodal distributions.
    bim = run_bimodality_bootstrap(
        [43.2, 43.3, 43.4, 43.5, 44.8, 44.9, 45.0, 45.1, 45.2]
    )
    assert bim["is_bimodal"] is True

    # Multi-source comparison bundle compiles cleanly and includes population plot.
    facts2 = dict(facts)
    facts2["obj_id"] = "ZTF24kmq_syn"
    facts2["tns_name"] = "AT 2024kmq"
    facts2["diagnostics"] = {
        "blackbody_evolution": {
            "peak_log_l_bb": 44.7,
            "peak_log_r_bb": 15.25,
            "peak_temperature_k": 20000.0,
        },
        "characteristic_duration": {"t_half_rest_days": 62.0},
        "substructure": {
            "precursor": {"filter": "ztfg"},
            "rebrightening": {"filter": "sdssg"},
        },
    }
    facts["diagnostics"]["blackbody_evolution"] = {
        "peak_log_l_bb": 44.4,
        "peak_log_r_bb": 15.0,
        "peak_temperature_k": 21000.0,
    }
    comp = build_multi_source_comparison([facts2, facts])
    assert comp["has_population_plot"] is True
    assert "figures/tde_population.png" in comp["files"]
    assert "AT 2024kmq" in comp["latex"] and "AT 2024lhc" in comp["latex"]
    assert comp["bimodality"]["TDE-featureless_log_l_bb"]["is_bimodal"] is True


def test_lfbot_uv_separation_double_peaked_emission_and_radio_ssa():
    """UV/optical spectrum separation, E_rad/v_ph/NIR excess, double-peaked Halpha, SF host, and radio SSA."""
    z = 0.0868
    c_km_s = 299792.458

    # 1. Optical + HST/COS FUV spectra + late-time double-peaked Halpha (0 & -6600 km/s) + SF host lines.
    w_opt_rest = [3400.0 + 5.0 * i for i in range(900)]
    w_opt_obs = [w * (1.0 + z) for w in w_opt_rest]
    w_uv_obs = [1150.0 + 3.0 * i for i in range(400)]

    def _gauss(w: float, center: float, sig: float, amp: float) -> float:
        return amp * math.exp(-0.5 * ((w - center) / sig) ** 2)

    ha_blue = 6562.8 * (1.0 - 6600.0 / c_km_s)
    late_flux = [
        1e-16
        * (
            1.0
            + _gauss(w, 6562.8, 20.0, 0.35)
            + _gauss(w, ha_blue, 20.0, 0.32)
            + _gauss(w, 5875.6 * (1.0 - 6600.0 / c_km_s), 18.0, 0.25)
        )
        for w in w_opt_rest
    ]
    sf_host_flux = [
        1e-16
        * (
            1.0
            + _gauss(w, 4861.3, 2.2, 0.50)
            + _gauss(w, 5006.8, 2.2, 1.40)
            + _gauss(w, 6562.8, 2.5, 1.75)
            + _gauss(w, 6583.5, 2.5, 0.45)
        )
        for w in w_opt_rest
    ]
    specs = [
        {
            "id": 10,
            "instrument_name": "SEDM",
            "observed_at": "2024-09-26T10:00:00",
            "wavelengths": [3800.0 + 25.0 * i for i in range(200)],
            "fluxes": [1e-15] * 200,
        },
        {
            "id": 11,
            "instrument_name": "COS",
            "observed_at": "2024-10-16T10:00:00",
            "wavelengths": w_uv_obs,
            "fluxes": [2e-15 * ((w / 1500.0) ** -2.0) for w in w_uv_obs],
        },
        {
            "id": 12,
            "instrument_name": "LRIS",
            "observed_at": "2024-11-08T10:00:00",
            "wavelengths": w_opt_obs,
            "fluxes": late_flux,
        },
        {
            "id": 13,
            "instrument_name": "FORS2_VLT",
            "observed_at": "2024-11-21T10:00:00",
            "wavelengths": w_opt_obs,
            "fluxes": late_flux,
        },
        {
            "id": 14,
            "instrument_name": "KCWI",
            "observed_at": "2025-01-01T10:00:00",
            "wavelengths": w_opt_obs,
            "fluxes": sf_host_flux,
        },
    ]

    # 2. Multi-epoch VLA/ALMA radio SSA detections at +30 d (peak ~55 GHz, 1.8 mJy)
    # and +70 d (peak ~18 GHz, 1.7 mJy), plus optical detections for t0.
    def _mjy_to_ab(f_mjy: float) -> float:
        return -2.5 * math.log10(f_mjy * 1e-26) - 48.6

    def _ssa_mjy(nu_ghz: float, nup: float, fp: float) -> float:
        return (
            fp
            * (((nu_ghz / nup) ** -3.0 + (nu_ghz / nup) ** 1.5) ** (-1.0 / 1.5))
            * (2.0 ** (1.0 / 1.5))
        )

    phot = [
        {"mjd": 60578.44, "mag": 20.8, "magerr": 0.1, "filter": "ztfg"},
        {"mjd": 60580.65, "mag": 16.4, "magerr": 0.04, "filter": "ztfg"},
    ]
    for dt_obs, nup, fp in ((33.0, 55.0, 1.8), (72.0, 18.0, 1.7)):
        for nu in (6.0, 15.0, 33.0, 100.0, 200.0):
            phot.append(
                {
                    "mjd": 60578.44 + dt_obs,
                    "mag": _mjy_to_ab(_ssa_mjy(nu * (1.0 + z), nup, fp)),
                    "magerr": 0.08,
                    "filter": f"radio-{nu:.0f}GHz",
                }
            )

    source = {
        "id": "ZTF24wpp_syn",
        "tns_name": "AT 2024wpp",
        "ra": 40.52,
        "dec": -16.96,
        "redshift": z,
        "ebv": 0.026,
    }
    facts = extract_source_facts(
        source,
        photometry=phot,
        spectroscopy=specs,
        classifications=[{"classification": "FBOT", "probability": 1.0, "ml": False}],
    )

    # Nuclear AGN check is NOT misapplied to an FBOT; SF host diagnostics run instead.
    tde_spec = facts["tde_spectroscopy"]
    assert tde_spec["is_nuclear_or_tde"] is False
    assert tde_spec["radiative_agn_ruled_out"] is None
    hsf = tde_spec["host_star_formation"]
    assert hsf is not None
    assert "Halpha" in hsf["lines_detected"]
    assert hsf["balmer_av_mag"] is not None
    assert hsf["metallicity_12_log_oh_o3n2"] is not None

    # Double-peaked Halpha emission recovered at 0 & -6600 km/s.
    lep = facts["late_emission_profiles"]
    assert lep is not None
    ha = next(line for line in lep["lines"] if line["line"] == "Halpha")
    assert ha["double_peaked"] is True
    assert ha["velocity_separation_km_s"] == pytest.approx(6600.0, abs=600.0)

    # Multi-epoch Chevalier SSA radio shock evolution recovered (~0.1-0.3c, declining n_e(R)).
    ssa = facts["radio_ssa_evolution"]
    assert ssa is not None
    assert ssa["n_epochs"] == 2
    assert 0.05 <= ssa["median_beta_sh"] <= 0.6
    assert ssa["csm_density_slope_s"] is not None and ssa["csm_density_slope_s"] > 1.0

    # Dedicated UV spectrum & late emission profile figures generated and wired into LaTeX.
    draft = build_template_draft(facts)
    bundle = build_valency_bundle(draft, facts, photometry=phot, spectroscopy=specs)
    assert bundle["has_uv_spectrum_plot"] is True
    assert bundle["has_late_emission_profiles_plot"] is True
    assert "figures/uv_spectrum.png" in bundle["latex"]
    assert "figures/late_emission_profiles.png" in bundle["latex"]
