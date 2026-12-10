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


@pytest.mark.parametrize(
    "year,classes,t0,t_e",
    [(2025, "1 1", 60748.35834, 9.99), (2026, "1", 61114.14070, 199.92)],
)
def test_kmtnet_fit_table_uses_coordinates_to_locate_fit_fields(
    monkeypatch, year, classes, t0, t_e
):
    from unittest.mock import Mock

    from skyportal.utils import microlensing_surveys

    event = f"KMT-{year}-BLG-0001"
    line = (
        f"{event} BLG01K0303.006782 {classes} 17:52:40.01 -30:42:01.51 "
        f"{t0} {t_e} 0.839 23.88 19.96 19.96 1 2.23 OB250100"
    )
    response = Mock(text=line)
    monkeypatch.setattr(
        microlensing_surveys.requests, "get", Mock(return_value=response)
    )

    fit = microlensing_surveys.get_kmtnet_params(f"KB{year % 100:02d}0001").iloc[0]

    assert fit["t0"] == pytest.approx(t0 - 0.5)
    assert fit["tE"] == t_e
    assert fit["srcfrac"] == pytest.approx(10 ** (-0.4 * (23.88 - 19.96)))
    assert fit["A_I"] == 2.23
    assert "Amax" not in fit
