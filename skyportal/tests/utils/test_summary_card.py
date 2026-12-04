"""The summary card of an analysis."""

from skyportal.utils.summary_card import analysis_summary_card


def test_card_sent_by_the_service():
    sent = {"title": "Mine", "blocks": []}
    assert analysis_summary_card({"summary_card": sent, "annotations": {}}) is sent
    assert analysis_summary_card({"summary_card": "text"}) is None
    assert analysis_summary_card({"annotations": {"a": 1}}) is None
    assert analysis_summary_card(None) is None
