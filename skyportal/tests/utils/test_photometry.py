import asyncio

import numpy as np
import pytest
import sncosmo
from marshmallow.exceptions import ValidationError

from skyportal.utils.photometry import mag2flux, magerr2fluxerr

# PHOT_ZP = 23.9 (AB mag of a 1 microJansky source)


def test_mag2flux_zeropoint_and_scaling():
    assert np.isclose(mag2flux(23.9), 1.0)  # at the zero point -> 1 uJy
    assert np.isclose(mag2flux(23.9 - 2.5), 10.0)  # 2.5 mag brighter -> 10x flux
    assert np.isclose(mag2flux(23.9 + 5.0), 0.01)  # 5 mag fainter -> 1/100 flux
    np.testing.assert_allclose(mag2flux(np.array([23.9, 21.4])), [1.0, 10.0])


def test_magerr2fluxerr():
    # at the zero point the flux is 1, so fluxerr = magerr * ln(10) / 2.5
    assert np.isclose(magerr2fluxerr(23.9, 0.1), 0.1 * np.log(10) / 2.5)
    # flux error scales with the flux
    assert np.isclose(magerr2fluxerr(21.4, 0.1), 10.0 * 0.1 * np.log(10) / 2.5)


def test_is_forced_photometry_reads_every_forced_origin():
    from skyportal.utils.photometry import is_forced_photometry

    for origin in ("fp", "alert_fp", "Forced Photometry", " forcedphot "):
        assert is_forced_photometry(origin), origin
    for origin in (None, "", "ZTF", "alert"):
        assert not is_forced_photometry(origin), origin


def _sample_photometry_payload(altdata):
    return {
        "obj_id": "ztf-test",
        "instrument_id": 1,
        "mjd": [59418.0, 59419.0, 59420.0],
        "mag": [19.2, 19.3, 19.4],
        "magerr": [0.05, 0.06, 0.07],
        "limiting_mag": [20.0, 20.1, 20.2],
        "magsys": "ab",
        "filter": ["ztfr", "ztfg", "ztfr"],
        "altdata": altdata,
    }


def test_standardize_photometry_altdata_with_nulls(monkeypatch):
    from skyportal.handlers.api.photometry import standardize_photometry_data

    bandpass = sncosmo.Bandpass([4000, 4750, 5500], [0, 1, 0], name="ztfg")
    monkeypatch.setattr("sncosmo.photdata.get_bandpass", lambda name: bandpass)
    refs = ({1: object()}, {"ztf-test"})

    df, _ = asyncio.run(
        standardize_photometry_data(
            _sample_photometry_payload(
                [{"key1": "value1", "empty": ""}, None, {"only_blank": None}]
            ),
            None,
            refs=refs,
        )
    )
    assert df["altdata"].tolist() == [{"key1": "value1"}, None, None]

    df_all_null, _ = asyncio.run(
        standardize_photometry_data(
            _sample_photometry_payload([None, None, None]),
            None,
            refs=refs,
        )
    )
    assert df_all_null["altdata"].isna().all()


@pytest.mark.parametrize("bad_altdata", [["bad", None, None], [{"key1": "value1"}]])
def test_standardize_photometry_invalid_altdata_list(monkeypatch, bad_altdata):
    from skyportal.handlers.api.photometry import standardize_photometry_data

    bandpass = sncosmo.Bandpass([4000, 4750, 5500], [0, 1, 0], name="ztfg")
    monkeypatch.setattr("sncosmo.photdata.get_bandpass", lambda name: bandpass)
    refs = ({1: object()}, {"ztf-test"})

    with pytest.raises(ValidationError):
        asyncio.run(
            standardize_photometry_data(
                _sample_photometry_payload(bad_altdata),
                None,
                refs=refs,
            )
        )
