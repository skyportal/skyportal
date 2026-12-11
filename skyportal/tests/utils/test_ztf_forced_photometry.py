import asyncio

import numpy as np
import pytest
import sncosmo

from skyportal.facility_apis.ztf import _parse_forced_photometry
from skyportal.handlers.api.photometry import standardize_photometry_data


def test_signed_forced_photometry_survives_ingestion_normalization(monkeypatch):
    # AB-to-AB normalization depends on the zero points, not the bandpass shape.
    bandpass = sncosmo.Bandpass([4000, 4750, 5500], [0, 1, 0], name="ztfg")
    monkeypatch.setattr("sncosmo.photdata.get_bandpass", lambda name: bandpass)
    payload = _parse_forced_photometry(
        """jd, filter, forcediffimflux, forcediffimfluxunc, diffmaglim, zpdiff, procstatus, rfid
2460000.1 ZTF_g -2 4 20 23.9 0 11
2460000.2 ZTF_g 0  2 19 26.4 0 11
2460000.3 ZTF_g 4  5 19 26.4 0 12
2460000.4 ZTF_g 8  1 19 23.9 1 12
2460000.5 ZTF_g 8  0 19 23.9 0 12
2460000.6 ZTF_g null null null 23.9 0 12
"""
    )
    payload.update(obj_id="ztf-test", instrument_id=1, magsys="ab", origin="fp")
    instrument = object()
    df, _ = asyncio.run(
        standardize_photometry_data(payload, None, refs=({1: instrument}, {"ztf-test"}))
    )

    assert df["standardized_flux"].iloc[:3].tolist() == pytest.approx([-2.0, 0.0, 0.4])
    assert df["standardized_fluxerr"].iloc[:3].tolist() == pytest.approx(
        [4.0, 0.2, 0.5]
    )
    assert np.isnan(df["standardized_flux"].iloc[3])
    assert df["standardized_fluxerr"].iloc[3] > 0
    assert df["limiting_mag"].tolist() == [20, 19, 19, 19]
    assert df["altdata"].tolist() == [
        {"rfid": 11},
        {"rfid": 11},
        {"rfid": 12},
        {"rfid": 12},
    ]


def test_no_usable_epochs():
    payload = _parse_forced_photometry(
        """jd filter forcediffimflux forcediffimfluxunc diffmaglim zpdiff procstatus
2460000.1 ZTF_g -2 4 20 23.9 1
"""
    )
    assert not payload["mjd"]
