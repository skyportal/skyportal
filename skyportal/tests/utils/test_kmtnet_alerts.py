import pytest

from skyportal.utils.microlensing_surveys import _parse_kmtnet_alerts_html


@pytest.mark.parametrize(
    "year,headers,values",
    [
        (
            2025,
            "Event,Field,Star ID,EF Classification,AL Classification,RA,Dec,Ibase",
            "KMT-2025-BLG-0006,BLG01,043377,clear,clear,17:52:35.01,-31:22:15.31,19.91",
        ),
        (
            2026,
            "Event,Field,Star ID,Classification,RA,Dec,Ibase",
            "KMT-2026-BLG-0006,BLG01,043377,clear,17:58:46.53,-28:00:31.72,19.91",
        ),
    ],
)
def test_kmtnet_alerts_follow_headers_and_event_id(year, headers, values):
    def cells(items):
        return "".join(f"<td>{item}</td>" for item in items.split(","))

    row = cells(values).replace(
        f"<td>KMT-{year}-BLG-0006</td>",
        f'<td><a href="view.php?event=KMT-{year}-BLG-0006">KMT-{year}-BLG-0006</a></td>',
    )
    html = f"<table><tr>{cells(headers)}</tr><tr>{row}</tr></table>"

    result = _parse_kmtnet_alerts_html(
        html, year, f"https://kmtnet.kasi.re.kr/~ulens/event/{year}/"
    )

    assert result.to_dict("records") == [
        {
            "alert_name": f"KB{str(year)[2:]}0006",
            "RA": "17:52:35.01" if year == 2025 else "17:58:46.53",
            "Dec": "-31:22:15.31" if year == 2025 else "-28:00:31.72",
            "alert_url": f"https://kmtnet.kasi.re.kr/~ulens/event/{year}/view.php?event=KMT-{year}-BLG-0006",
        }
    ]


def test_kmtnet_alerts_reject_photometry_as_coordinates():
    html = (
        "<table><tr><td>Event</td><td>RA</td><td>Dec</td></tr>"
        '<tr><td><a href="view.php">KMT-2025-BLG-0006</a></td>'
        "<td>19.91</td><td>1.00</td></tr></table>"
    )

    with pytest.raises(
        ValueError, match="Invalid KMTNet coordinates for KMT-2025-BLG-0006"
    ):
        _parse_kmtnet_alerts_html(
            html, 2025, "https://kmtnet.kasi.re.kr/~ulens/event/2025/"
        )
