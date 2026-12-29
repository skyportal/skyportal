from types import SimpleNamespace

import jsonschema
import pytest

from skyportal.facility_apis.atlas import ATLASAPI, ATLASRequest, photometry_origin
from skyportal.models import PhotStat
from skyportal.utils.photometry import is_forced_photometry

DATES = {"start_date": "2026-01-01 00:00:00", "end_date": "2026-01-11 00:00:00"}


@pytest.mark.parametrize("option", [{}, {"use_reduced": False}])
def test_default_payload_has_no_reduced_flag(option):
    request = SimpleNamespace(
        payload={**DATES, **option}, obj=SimpleNamespace(ra=10.0, dec=20.0)
    )
    assert ATLASRequest()._build_payload(request) == {
        "ra": 10.0,
        "dec": 20.0,
        "mjd_min": 61041.0,
        "mjd_max": 61051.0,
        "send_email": False,
    }
    assert photometry_origin(request.payload) == "fp"


def test_reduced_option_reaches_the_payload_and_the_origin():
    request = SimpleNamespace(
        payload={**DATES, "use_reduced": True}, obj=SimpleNamespace(ra=10.0, dec=20.0)
    )
    assert ATLASRequest()._build_payload(request)["use_reduced"] is True
    assert photometry_origin(request.payload) == "fp_reduced"
    assert is_forced_photometry("fp_reduced")


def test_form_option_is_optional_and_off():
    schema = ATLASAPI.form_json_schema_forced_photometry
    assert schema["properties"]["use_reduced"]["default"] is False
    jsonschema.validate(DATES, schema)
    jsonschema.validate({**DATES, "use_reduced": True}, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**DATES, "use_reduced": "yes"}, schema)


def test_reduced_points_stay_out_of_the_photometry_statistics():
    difference = {
        "filter": "atlaso",
        "mjd": 61045.0,
        "flux": 100.0,
        "fluxerr": 5.0,
        "origin": "fp",
    }
    reduced = {**difference, "mjd": 61041.0, "flux": 9000.0, "origin": "fp_reduced"}

    stats = PhotStat(obj_id="atlas-test")
    stats.full_update([reduced, difference])
    stats.add_photometry_point(reduced)
    assert stats.num_obs_global == 1
    assert stats.first_detected_mjd == 61045.0
    assert stats.peak_mag_global == pytest.approx(18.9)

    stats.full_update([reduced])
    assert stats.num_obs_global == 0
