import types

import pytest

from skyportal.utils.tns import (
    SNCOSMO_TO_TNSFILTER,
    SURVEYS,
    TNS_OTHER_FILTER_ID,
    TNSFILTER_TO_SNCOSMO,
    get_tns_headers,
    get_tns_object_id_and_data_source_id,
    get_tns_url,
    tns_classification_id,
)


def _phot(filter_name):
    # get_tns_object_id_and_data_source_id only reads `.filter` off photometry
    return types.SimpleNamespace(filter=filter_name)


def test_object_id_ztf_and_decam_passthrough():
    # ZTF/DECAM ids are returned unchanged with their discovery source id
    obj, src = get_tns_object_id_and_data_source_id("ZTF21aaaaaaa", [])
    assert obj == "ZTF21aaaaaaa"
    assert src == SURVEYS["ZTF"]["discovery_data_source_id"]

    decam_id = "A201234561234567p123456"
    obj, src = get_tns_object_id_and_data_source_id(decam_id, [])
    assert obj == decam_id
    assert src == SURVEYS["DECAM"]["discovery_data_source_id"]


@pytest.mark.parametrize(
    "obj_id", ["Roman-J173623.87+730118.9", "ROMAN-3817178161816215762"]
)
def test_object_id_roman_passthrough(obj_id):
    assert get_tns_object_id_and_data_source_id(obj_id, []) == (obj_id, 228)


@pytest.mark.parametrize(
    "obj_id", ["Roman-J173623.87+730118.95", "Roman-J1736+7301", "Roman-173623"]
)
def test_object_id_malformed_roman_name_is_unrecognized(obj_id):
    assert get_tns_object_id_and_data_source_id(obj_id, []) == (None, None)


def test_roman_filters_map_both_ways():
    ids = {
        "f062": 180,
        "f087": 181,
        "f106": 182,
        "f129": 183,
        "f158": 184,
        "f184": 185,
        "f213": 186,
        "f146": 187,
    }
    for name, tns_id in ids.items():
        assert SNCOSMO_TO_TNSFILTER[name] == tns_id
        assert TNSFILTER_TO_SNCOSMO[tns_id] == [name]


@pytest.mark.parametrize(
    "obj_id", ["JWST-J100027.62+022038.1", "JWST-8000001000000002"]
)
def test_object_id_jwst_has_no_data_source(obj_id):
    assert get_tns_object_id_and_data_source_id(obj_id, []) == (obj_id, None)


def test_jwst_filters_map_both_ways():
    ids = {
        "f115w": 102,
        "f150w": 103,
        "f182m": 108,
        "f200w": 100,
        "f210m": 109,
        "f277w": 104,
        "f335m": 106,
        "f356w": 105,
        "f410m": 107,
        "f444w": 101,
    }
    for name, tns_id in ids.items():
        assert SNCOSMO_TO_TNSFILTER[name] == tns_id
        assert TNSFILTER_TO_SNCOSMO[tns_id] == [name]


def test_filters_unknown_to_tns_are_reported_as_other_but_not_read_back():
    assert SNCOSMO_TO_TNSFILTER["f090w"] == TNS_OTHER_FILTER_ID
    assert TNS_OTHER_FILTER_ID not in TNSFILTER_TO_SNCOSMO


def test_object_id_lsst_variants_normalize():
    lsst_src = SURVEYS["LSST"]["discovery_data_source_id"]
    for variant in (
        "LSST-P-DO-12345",
        "LSST12345",
        "LSST_12345",
        "LSST-12345",
        "lsst-p-do-12345",  # case-insensitive
        "diaObject12345",
        "diaObject_12345",
    ):
        obj, src = get_tns_object_id_and_data_source_id(variant, [])
        assert obj == "LSST-P-DO-12345", variant
        assert src == lsst_src, variant


def test_object_id_raw_diaobjectid_uses_photometry_filters():
    lsst_src = SURVEYS["LSST"]["discovery_data_source_id"]

    # raw digits + an LSST-band photometry point -> treated as LSST
    obj, src = get_tns_object_id_and_data_source_id("12345", [_phot("lsstg")])
    assert obj == "LSST-P-DO-12345"
    assert src == lsst_src

    # raw digits without any LSST-band photometry -> unrecognized
    assert get_tns_object_id_and_data_source_id("12345", [_phot("ztfg")]) == (
        None,
        None,
    )
    assert get_tns_object_id_and_data_source_id("12345", []) == (None, None)


def test_object_id_unrecognized():
    assert get_tns_object_id_and_data_source_id("not-an-id", []) == (None, None)


def test_get_tns_headers():
    headers = get_tns_headers(42, "mybot")
    assert headers == {
        "User-Agent": 'tns_marker{"tns_id":42,"type":"bot", "name":"mybot"}'
    }


def test_get_tns_url(monkeypatch):
    monkeypatch.setattr("skyportal.utils.tns.TNS_URL", "https://sandbox.wis-tns.org/")
    assert get_tns_url("search") == "https://sandbox.wis-tns.org/api/get/search"
    assert get_tns_url("object") == "https://sandbox.wis-tns.org/api/get/object"

    with pytest.raises(ValueError, match="Invalid TNS URL type"):
        get_tns_url("not-a-real-type")

    monkeypatch.setattr("skyportal.utils.tns.TNS_URL", None)
    with pytest.raises(ValueError, match="TNS URL is not configured"):
        get_tns_url("search")


def test_classification_id_ia_subtypes():
    # Subtypes TNS has no slot of its own for fall back to their nearest class.
    assert tns_classification_id("Ia-99aa") == tns_classification_id("Ia-91T")
    assert tns_classification_id("Ia-00cx") == tns_classification_id("Ia-pec")
    assert tns_classification_id("Ia-18byg") == tns_classification_id("Ia-pec")
    assert tns_classification_id("Ia-03fg") == tns_classification_id("Ia-SC")


def test_classification_id_is_case_and_space_insensitive():
    assert tns_classification_id("  ia-99AA  ") == tns_classification_id("Ia-99aa")


def test_classification_id_unmapped():
    assert tns_classification_id("RR Lyrae") is None
    assert tns_classification_id(None) is None
