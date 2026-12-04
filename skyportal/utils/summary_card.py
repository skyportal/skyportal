"""The `summary_card` of an analysis (doc/analysis.md)."""


def analysis_summary_card(data):
    """The card a service sent with its analysis, None when it sent none."""
    if isinstance(data, dict) and isinstance(data.get("summary_card"), dict):
        return data["summary_card"]
    return None
