"""Tests for LaTeX-safe LLM JSON parsing in Valency and publication review."""

from skyportal.utils.publication_review import (
    parse_assistant_json as parse_review_json,
)
from skyportal.utils.valency import parse_assistant_json


def test_parse_assistant_json_recovers_latex_escapes():
    # Reproduces single-escaped LaTeX-in-JSON replies from open-weight LLMs
    raw = (
        "```json\n"
        r'{"title": "ZTF26abwemac", '
        r'"abstract": "Peak $ztfi = 20.46 \pm 0.21$ mag with $M_{\mathrm{LC\_only}}$ '
        r'and spectral index $\beta = 0.8$ and $\theta = 0.1$ rad."}'
        "\n```"
    )
    parsed = parse_assistant_json(raw)
    assert parsed["title"] == "ZTF26abwemac"
    assert r"\pm" in parsed["abstract"]
    assert r"\_" in parsed["abstract"]
    assert r"\beta" in parsed["abstract"]
    assert r"\theta" in parsed["abstract"]
    assert "\x08" not in parsed["abstract"]


def test_parse_assistant_json_preserves_valid_escaped_json():
    raw = r'{"verdict": "revise", "summary": "Check $M_{\\mathrm{peak}} = -21.4 \\pm 0.2$."}'
    parsed = parse_review_json(raw)
    assert parsed["verdict"] == "revise"
    assert r"\pm" in parsed["summary"]
    assert r"\mathrm" in parsed["summary"]
