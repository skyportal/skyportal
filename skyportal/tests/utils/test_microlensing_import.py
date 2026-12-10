from argparse import Namespace
from unittest.mock import Mock

import pandas as pd
import pytest
from astropy.coordinates import SkyCoord
from skyportal_py_models.photometric_series import PhotometricSeriesPostBody

from skyportal.utils.microlensing_footprints import roman_gps_membership
from skyportal.utils.paper_corner import microlensing_designations
from tools import import_microlensing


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
        survey="KMTNET",
        filter="I",
        filter_map=[("I", "standard::i")],
        site_instrument=[("KMTC", 12), ("KMTS", 13)],
        instrument=None,
        group=[42],
        exposure=60,
    )

    chile, south_africa = import_microlensing.light_curve_payloads(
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

    import_microlensing.upload_footprints(api, args)

    api.request.assert_called_with(
        "PUT",
        "sources/OB260001/annotations/12",
        json={"data": {"Roman_GBTDS": True, "Roman_GPS": True}},
    )


def test_roman_gps_rejects_invalid_coordinates():
    with pytest.raises(ValueError):
        roman_gps_membership(317, 91)


def test_moa_literature_aliases_cover_both_number_spellings():
    assert microlensing_designations("MB190284") == [
        "MOA-2019-BLG-0284",
        "MOA-2019-BLG-284",
    ]


def test_bagle_upload_uses_the_configured_service_and_groups(tmp_path):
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

    import_microlensing.upload_bagle(api, args)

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
    args = Namespace(survey="OGLE", dry_run=False, year=2026, group=[42, 44])
    monkeypatch.setattr(
        import_microlensing,
        "alert_payloads",
        lambda *_: [{"id": "OB260001", "group_ids": [42, 44]}],
    )

    import_microlensing.upload_alerts(api, args)

    api.request.assert_called_with(
        "POST",
        "source_groups",
        json={"objId": "OB260001", "inviteGroupIds": [44], "saveOnly": True},
    )
