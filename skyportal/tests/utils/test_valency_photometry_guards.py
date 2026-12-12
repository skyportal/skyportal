"""Tests for sentinel and low-SNR forced-photometry outlier guards in Valency."""
import pytest

from skyportal.utils.valency import extract_source_facts


def test_extract_source_facts_ignores_sentinel_and_low_snr_peak_outliers():
    source = {"id": "ZTF25testpeak", "ra": 150.0, "dec": 2.0, "redshift": 0.3, "dm": 41.0}
    phot = [
        {"mjd": 60500.0, "filter": "ztfr", "mag": 19.50, "magerr": 0.08, "origin": "alert"},
        {"mjd": 60502.0, "filter": "ztfr", "mag": 19.10, "magerr": 0.06, "origin": "alert"},
        # Sentinel / low-SNR forced-photometry outliers inside the outburst window
        {"mjd": 60503.0, "filter": "ztfr", "mag": 16.50, "magerr": 99.0, "origin": "ztffps"},
        {"mjd": 60504.0, "filter": "ztfr", "mag": 17.20, "magerr": 1.60, "origin": "ztffps"},
        {"mjd": 60510.0, "filter": "ztfr", "mag": 19.80, "magerr": 0.10, "origin": "alert"},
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
