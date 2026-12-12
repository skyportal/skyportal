"""Tests for sentinel and low-SNR forced-photometry outlier guards in Valency."""

import pytest

from skyportal.utils.valency import extract_source_facts


def test_extract_source_facts_ignores_sentinel_and_low_snr_peak_outliers():
    source = {
        "id": "ZTF25testpeak",
        "ra": 150.0,
        "dec": 2.0,
        "redshift": 0.3,
        "dm": 41.0,
    }
    phot = [
        {
            "mjd": 60500.0,
            "filter": "ztfr",
            "mag": 19.50,
            "magerr": 0.08,
            "origin": "alert",
        },
        {
            "mjd": 60502.0,
            "filter": "ztfr",
            "mag": 19.10,
            "magerr": 0.06,
            "origin": "alert",
        },
        # Sentinel / low-SNR forced-photometry outliers inside the outburst window
        {
            "mjd": 60503.0,
            "filter": "ztfr",
            "mag": 16.50,
            "magerr": 99.0,
            "origin": "ztffps",
        },
        {
            "mjd": 60504.0,
            "filter": "ztfr",
            "mag": 17.20,
            "magerr": 1.60,
            "origin": "ztffps",
        },
        {
            "mjd": 60510.0,
            "filter": "ztfr",
            "mag": 19.80,
            "magerr": 0.10,
            "origin": "alert",
        },
    ]
    facts = extract_source_facts(source, photometry=phot)
    r_band = next(b for b in facts["bands"] if b["filter"] == "ztfr")
    assert r_band["peak_mag"] == pytest.approx(19.10, abs=1e-2)
    assert facts["peak_abs_mag"] == pytest.approx(19.10 - 41.0, abs=0.05)


def test_extract_source_facts_falls_back_gracefully_when_all_points_low_snr():
    source = {"id": "ZTF25lowsnr", "ra": 150.0, "dec": 2.0}
    phot = [
        {"mjd": 60500.0, "filter": "ztfg", "mag": 20.8, "magerr": 0.8},
        {"mjd": 60502.0, "filter": "ztfg", "mag": 20.4, "magerr": 0.9},
    ]
    facts = extract_source_facts(source, photometry=phot)
    g_band = next(b for b in facts["bands"] if b["filter"] == "ztfg")
    assert g_band["peak_mag"] == pytest.approx(20.4, abs=1e-2)


def test_extract_source_facts_omits_peak_lum_decline_when_all_points_sentinel():
    source = {"id": "ZTF25allbad", "ra": 150.0, "dec": 2.0, "redshift": 0.3, "dm": 41.0}
    phot = [
        # Valid upper limit and non-optical radio flux should be preserved
        {"mjd": 60498.0, "filter": "ztfr", "limiting_mag": 20.5},
        {
            "mjd": 60501.0,
            "filter": "vla::6ghz",
            "flux": 0.25,
            "fluxerr": 0.03,
            "flux_unit": "mJy",
        },
        # Optical points all carry sentinel magerr=99.0
        {
            "mjd": 60500.0,
            "filter": "ztfr",
            "mag": 16.50,
            "magerr": 99.0,
            "origin": "ztffps",
        },
        {
            "mjd": 60502.0,
            "filter": "ztfr",
            "mag": 17.10,
            "magerr": 99.0,
            "origin": "ztffps",
        },
        {
            "mjd": 60505.0,
            "filter": "ztfr",
            "mag": 18.20,
            "magerr": 99.0,
            "origin": "ztffps",
        },
    ]
    facts = extract_source_facts(source, photometry=phot)
    assert facts["bands"] == []
    assert facts["peak_abs_mag"] is None
    diag = facts["diagnostics"]
    assert diag["approx_peak_luminosity_erg_s"] is None
    assert diag["decline_rates"] == []
    assert facts["n_upper_limits"] == 1
    assert facts["last_nondetection"]["limiting_mag"] == pytest.approx(20.5, abs=1e-2)
    assert facts["multiwavelength"]["has_radio"] is True
    assert facts["multiwavelength"]["n_radio_detections"] == 1
