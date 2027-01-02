import pytest

from skyportal.utils.survey import (
    SPACE_BASED_MATCH_RADIUS_ARCSEC,
    match_radius_arcsec,
    survey_from_object_id,
)


@pytest.mark.parametrize(
    "obj_id, other_id, expected",
    [
        (
            "Roman-J100101.98+015455.0",
            "ROMAN-3817178161816215762",
            SPACE_BASED_MATCH_RADIUS_ARCSEC,
        ),
        (
            "ROMAN-3817189373447421744",
            "ROMAN-3817178161816215762",
            SPACE_BASED_MATCH_RADIUS_ARCSEC,
        ),
        (
            "JWST-J100027.62+022038.1",
            "Roman-J100027.62+022038.1",
            SPACE_BASED_MATCH_RADIUS_ARCSEC,
        ),
        (
            "JWST-8000001000000002",
            "JWST-J100027.62+022038.1",
            SPACE_BASED_MATCH_RADIUS_ARCSEC,
        ),
        ("ROMAN-3817189373447421744", "ZTF25acgbeof", 4.0),
        ("ZTF25acgbeof", "2025afws", 4.0),
        ("Roman-J100101.98+015455.0", None, 4.0),
    ],
)
def test_match_radius_arcsec(obj_id, other_id, expected):
    assert match_radius_arcsec(obj_id, other_id, 4.0) == expected


def test_only_catalog_ids_name_the_jwst_survey():
    assert survey_from_object_id("JWST-8000001000000002") == "JWST"
    assert survey_from_object_id("JWST-J100027.62+022038.1") is None
