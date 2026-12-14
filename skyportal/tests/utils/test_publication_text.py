"""Tests for ASCII typography normalization across Valency, GCN, AstroNote, ATel, and preflight."""

from skyportal.utils.astronotes import format_tns_astronote
from skyportal.utils.atels import format_atel
from skyportal.utils.gcn_circulars import format_gcn_circular
from skyportal.utils.publication_review import run_deterministic_preflight
from skyportal.utils.publication_text import normalize_ascii_typography
from skyportal.utils.valency import escape_latex


def test_normalize_ascii_typography_cleans_llm_unicode():
    dirty = "SN\u202f2026ngr reached M\u202f=\u202f\u221221.45 (42\u202f%, 24\u2011h cadence)."
    clean = normalize_ascii_typography(dirty)
    assert "SN 2026ngr" in clean
    assert "M = -21.45" in clean
    assert "24-h" in clean
    assert "\u202f" not in escape_latex(dirty)
    assert "\u2011" not in escape_latex(dirty)


def test_formatters_emit_ascii_object_names_and_numbers():
    dirty = "SN\u202f2026ngr reached M = \u221221.45 mag (24\u2011h cadence)."
    gcn = format_gcn_circular(
        {"title": "SN\u202f2026ngr follow-up", "abstract": dirty}, {}
    )
    assert "SN 2026ngr" in gcn["subject"]
    assert "\u202f" not in gcn["body"]

    note = format_tns_astronote({"title": "SN\u202f2026ngr", "body": dirty}, {})
    assert "SN 2026ngr" in note["title"]
    assert "\u2212" not in note["body"]

    atel = format_atel({"title": "Follow-up of SN\u202f2026ngr", "abstract": dirty}, {})
    assert "SN 2026ngr" in atel["title"]
    assert "\u202f" not in atel["body_html"]


def test_preflight_normalizes_unicode_before_regex_checks():
    draft = {
        "title": "Observations of SN\u202f2026ngr",
        "abstract": "SN\u202f2026ngr reached M = \u221222.30 mag with no spectrum.",
    }
    facts = {"obj_id": "ZTF26aaxhpdm", "tns_name": "SN 2026ngr", "redshift": None}
    findings = run_deterministic_preflight("astronote", draft, facts)
    assert not any("Missing transient identifier" in f["claim"] for f in findings)
    assert any("Unconditional absolute magnitude" in f["claim"] for f in findings)
