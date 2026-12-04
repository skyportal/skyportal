import io
import json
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
    get_valency_publisher,
    normalize_license,
    parse_valency_work_ref,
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
