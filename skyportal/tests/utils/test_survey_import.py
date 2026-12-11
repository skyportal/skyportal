from argparse import Namespace
from unittest.mock import Mock

import pandas as pd
import pytest
from astropy.coordinates import SkyCoord
from skyportal_py_models.photometric_series import PhotometricSeriesPostBody

from skyportal.utils.microlensing_footprints import roman_gps_membership
from tools import import_survey_data


def test_light_curve_keeps_kmtnet_site_and_sort_order():
    frame = pd.DataFrame(
        {
            "mjd": [61000.5, 61000.0, 61000.2, 61001.0],
            "mag": [18.0, 19.0, 17.0, 17.1],
            "mag_err": [0.2, 0.2, 0.1, float("nan")],
            "telescope_site": ["KMTC", "KMTC", "KMTS", "KMTS"],
            "filter_band": ["I", "I", "I", "I"],
        }
    )
    args = Namespace(
        origin="KMTNET",
        filter="I",
        filter_map=[("I", "standard::i")],
        site_instrument=[("KMTC", 12), ("KMTS", 13)],
        instrument=None,
        group=[42],
        exposure=60,
    )

    chile, south_africa = import_survey_data.light_curve_payloads(
        frame, "KB260001", args, {"ra": 267, "dec": -29}
    )
    assert PhotometricSeriesPostBody.model_validate(chile).instrument_id == 12
    assert chile["data"]["mjd"] == [61000.0, 61000.5]
    assert chile["filter"] == "standard::i"
    assert south_africa["instrument_id"] == 13
    assert south_africa["data"]["mjd"] == [61000.2]


def test_footprint_updates_preserve_other_membership_flags(monkeypatch):
    api = Mock()
    center = SkyCoord(l=0, b=0, unit="deg", frame="galactic").icrs
    api.request.side_effect = [
        {"ra": center.ra.deg, "dec": center.dec.deg},
        [{"id": 12, "origin": "Roman", "data": {"Roman_GBTDS": True}}],
        {},
    ]
    args = Namespace(
        coverage=["gps"],
        source="OB260001",
        update_existing=True,
        group=[42],
        dry_run=False,
    )

    import_survey_data.upload_footprints(api, args)

    api.request.assert_called_with(
        "PUT",
        "sources/OB260001/annotations/12",
        json={"data": {"Roman_GBTDS": True, "Roman_GPS": True}},
    )


def test_roman_gps_rejects_invalid_coordinates():
    with pytest.raises(ValueError):
        roman_gps_membership(317, 91)


def test_analysis_upload_uses_the_configured_service_and_groups(tmp_path):
    import json

    from skyportal_py_models.analysis import AnalysisUploadBody

    plot = tmp_path / "posterior.png"
    plot.write_bytes(b"\x89PNG\r\n\x1a\n")
    plots = tmp_path / "plots.txt"
    plots.write_text("posterior.png\n")
    results = tmp_path / "fit.json"
    results.write_text(json.dumps({"tE": 35, "u0": 0.25}))
    api = Mock()
    api.request.return_value = {"id": 19}
    args = Namespace(
        source="OB260001",
        group=[42],
        service=15,
        model="pspl_par",
        plot_list=plots,
        results=results,
        dry_run=False,
    )

    import_survey_data.upload_analysis(api, args)

    assert api.request.call_args.args == ("POST", "obj/OB260001/analysis_upload/15")
    payload = AnalysisUploadBody.model_validate(api.request.call_args.kwargs["json"])
    assert payload.group_ids == [42]
    assert payload.analysis["plots"][0]["format"] == "png"
    assert payload.analysis["results"]["data"]["parameters"] == ["tE", "u0"]


def test_existing_alert_is_saved_to_the_requested_group(monkeypatch):
    api = Mock()
    api.request.side_effect = [
        {"source_exists": True},
        {"groups": [{"id": 42, "active": True}, {"id": 44, "active": False}]},
        {},
    ]
    args = Namespace(
        survey="OGLE", input=None, dry_run=False, year=2026, group=[42, 44]
    )
    monkeypatch.setattr(
        import_survey_data,
        "alert_payloads",
        lambda *_: [{"id": "OB260001", "group_ids": [42, 44]}],
    )

    import_survey_data.upload_sources(api, args)

    api.request.assert_called_with(
        "POST",
        "source_groups",
        json={"objId": "OB260001", "inviteGroupIds": [44], "saveOnly": True},
    )


def test_local_catalog_preserves_ids_and_uses_configured_origin(tmp_path, capsys):
    catalog = tmp_path / "sources.csv"
    catalog.write_text("id,ra,dec\n001,15.5,-30\nCustom.B,120,45\n")
    import_survey_data.main(
        [
            "--origin",
            "ExampleSurvey",
            "--group",
            "42",
            "--dry-run",
            "sources",
            "--input",
            str(catalog),
        ]
    )
    import json

    rows = [json.loads(row) for row in capsys.readouterr().out.splitlines()]
    assert rows == [
        {
            "id": "001",
            "ra": 15.5,
            "dec": -30.0,
            "origin": "ExampleSurvey",
            "group_ids": [42],
        },
        {
            "id": "Custom.B",
            "ra": 120.0,
            "dec": 45.0,
            "origin": "ExampleSurvey",
            "group_ids": [42],
        },
    ]


def test_local_photometry_uses_the_api_schema_and_disk_safe_series_names(tmp_path):
    catalog = tmp_path / "lightcurve.csv"
    catalog.write_text(
        "mjd,mag,magerr,site,filter\n61000.1,19,0.2,Site One,wide/r\n61000.0,18,0.1,,\n"
    )
    api = Mock()
    api.request.side_effect = [
        {"ra": 10.0, "dec": 20.0},
        {"series": []},
        {"id": 1},
        {"series": []},
        {"id": 2},
    ]
    args = Namespace(
        input=catalog,
        source="Custom.B",
        origin="Custom",
        filter="standard::g",
        instrument=12,
        site_instrument=[("Site One", 14)],
        filter_map=[("wide/r", "standard::r")],
        exposure=30,
        group=[42],
        dry_run=False,
        update_existing=False,
    )

    import_survey_data.upload_light_curve(api, args)

    from skyportal.utils.files import check_path_string

    posts = [
        PhotometricSeriesPostBody.model_validate(call.kwargs["json"])
        for call in api.request.call_args_list
        if call.args[0] == "POST"
    ]
    assert {(post.instrument_id, post.filter) for post in posts} == {
        (12, "standard::g"),
        (14, "standard::r"),
    }
    for post in posts:
        assert post.obj_id == "Custom.B"
        assert post.origin == "Custom"
        check_path_string(post.series_obj_id)
        check_path_string(post.series_name)


def test_local_annotation_dry_run_prints_an_arbitrary_json_payload(tmp_path, capsys):
    annotation = tmp_path / "fit.json"
    annotation.write_text('{"period_days": 1.5}')
    import_survey_data.main(
        [
            "--origin",
            "Pipeline",
            "--group",
            "42",
            "--dry-run",
            "annotation",
            "MyTarget",
            "--input",
            str(annotation),
        ]
    )
    assert capsys.readouterr().out.strip() == '{"period_days": 1.5}'


def test_photometry_dry_run_without_host_uses_no_skyportal_client(tmp_path, capsys):
    photometry = tmp_path / "series.csv"
    photometry.write_text("mjd,mag,magerr\n61000.1,19,0.2\n")
    import_survey_data.main(
        [
            "--origin",
            "Example",
            "--group",
            "42",
            "--dry-run",
            "photometry",
            "EX001",
            "--input",
            str(photometry),
            "--instrument",
            "1",
            "--filter",
            "standard::i",
            "--exposure",
            "60",
        ]
    )

    assert "preview: survey-Example-Example-" in capsys.readouterr().out


@pytest.mark.parametrize("base", ["", "<sub>10</sub>"])
def test_massey_calibration_handles_log_format_and_negative_difference_flux(base):
    from bs4 import BeautifulSoup

    from skyportal.utils.microlensing_surveys import _calibrate_difference_flux

    soup = BeautifulSoup(
        f'<div id="calib">H = 23.7 − 2.5 log{base}(Δ Flux + 100)</div>',
        "html.parser",
    )
    data = pd.DataFrame({"delta_flux": [-150, -50, 100], "flux_err": [10, 5, 2]})

    photometry = _calibrate_difference_flux(data, soup)

    assert photometry["mag"].tolist() == pytest.approx([19.452574989, 17.947425011])
    assert len(photometry) == 2


@pytest.mark.parametrize(
    "survey,source,event,band",
    [
        ("MOA", "MB250002", "MOA-2025-BLG-0002", "R"),
        ("PRIME", "PB260009", "PRIME-2026-BLG-0009", "H"),
    ],
)
def test_massey_adapters_read_linked_photometry_with_survey_band(
    survey, source, event, band
):
    root = "https://moaprime.massey.ac.nz"
    download = f"{root}/data/photometry-{band}-sample.dat"
    session = Mock()
    session.get.side_effect = [
        Mock(
            text=f'''
            <a href="{download}">Photometry data file</a>
            <div id="calib">I = 23.6776 - 2.5 log<sub>10</sub>(Δ Flux + 1157.71)</div>
        '''
        ),
        Mock(text="2461100.5 -10 3 1 2 100 100 0 0\n"),
    ]

    data = import_survey_data.LIGHT_CURVES[survey](source, session=session)

    assert data["filter_band"].tolist() == [band]
    assert data["mjd"].tolist() == [61100.0]
    assert session.get.call_args_list[0].args[0] == f"{root}/alerts/display/{event}"
    assert session.get.call_args_list[1].args[0] == download


@pytest.mark.parametrize("survey,source", [("MOA", "MB250002"), ("PRIME", "PB260009")])
def test_massey_photometry_reports_a_connection_failure(survey, source):
    import requests

    session = Mock()
    session.get.side_effect = requests.ConnectTimeout("survey host timed out")
    with pytest.raises(requests.ConnectTimeout, match="survey host timed out"):
        import_survey_data.LIGHT_CURVES[survey](source, session=session)
