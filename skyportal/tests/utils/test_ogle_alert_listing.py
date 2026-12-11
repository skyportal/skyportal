from unittest.mock import Mock

import pytest

from skyportal.utils import microlensing_surveys as update_mntleaf


def listing_row(name, ra, dec):
    # OGLE's live page leaves table cells unclosed.
    return (
        "<tr><td><a href='chart'><img src='ongoing.gif'></a>"
        f"<td><a href='blg-0001.html'>{name}</a>"
        f"<td>field<td>123<td>{ra}<td>{dec}<td>2450000</tr>"
    )


def test_ogle_listing_parses_all_event_types_without_detail_requests(monkeypatch):
    html = (
        "<table>"
        + listing_row("2026-BLG-0001", "17:19:55.45", "-30:16:43.4")
        + listing_row("2026-DG-0002", "18:37:22.42", "-4:26:15.3")
        + listing_row("2026-GD-0003", "16:08:05.22", "-54:17:36.0")
        + "</table>"
    ).encode()
    response = Mock(content=html)
    get = Mock(return_value=response)
    monkeypatch.setattr(update_mntleaf.requests, "get", get)
    monkeypatch.setattr(
        update_mntleaf,
        "get_ogle_params",
        lambda source: pytest.fail(f"Fetched detail page for {source}"),
    )

    alerts = update_mntleaf.get_ogle_alerts(2026)

    get.assert_called_once_with(
        "https://ogle.astrouw.edu.pl/ogle4/ews/ews.html", timeout=10
    )
    assert alerts["alert_name"].tolist() == ["OB260001", "OD260002", "OG260003"]
    assert alerts.loc[0, "RA"] == "17:19:55.45"
    assert alerts.loc[0, "Dec"] == "-30:16:43.4"


@pytest.mark.parametrize(
    "html, message",
    [
        ("<table></table>", "No 2026 OGLE alerts"),
        (listing_row("2026-BLG-0001", "bad-ra", "-30:16:43.4"), "Invalid coordinates"),
        (
            listing_row("2026-BLG-0001", "17:19:55.45", "-30:16:43.4") * 2,
            "Duplicate OGLE alert",
        ),
    ],
)
def test_ogle_listing_rejects_incomplete_or_invalid_data(html, message):
    with pytest.raises(ValueError, match=message):
        update_mntleaf._parse_ogle_alerts_html(html, 2026)
