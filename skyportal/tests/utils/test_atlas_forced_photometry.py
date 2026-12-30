import asyncio

import numpy as np
import pytest
import sncosmo

from skyportal.facility_apis.atlas import _parse_forced_photometry
from skyportal.handlers.api.photometry import standardize_photometry_data

HEADER = "###MJD m dm uJy duJy F err chi/N RA Dec x y maj min phi apfit mag5sig Sky Obs"


def row(mjd, flux, error, chi=1.0, filt="o", limit=19.3):
    return (
        f"{mjd} 0 0 {flux} {error} {filt} 0 {chi} 10 20 1 1 3 3 0 -0.4 {limit} 21 obs"
    )


def test_signed_and_faint_fluxes_are_kept(monkeypatch):
    # AB-to-AB normalization depends on the zero points, not the bandpass shape.
    bandpass = sncosmo.Bandpass([5600, 6790, 8200], [0, 1, 0], name="atlaso")
    monkeypatch.setattr("sncosmo.photdata.get_bandpass", lambda name: bandpass)
    payload = _parse_forced_photometry(
        "\n".join(
            [
                HEADER,
                row(60000.1, -2000, 20, chi=50),
                row(60000.2, 10, 20),
                row(60000.3, 1000, 20, filt="c"),
            ]
        ),
        request_id=1,
    )
    assert payload["filter"] == ["atlaso", "atlaso", "atlasc"]
    assert payload["limiting_mag"] == [19.3] * 3

    payload.update(obj_id="atlas-test", instrument_id=1, magsys="ab", origin="fp")
    df, _ = asyncio.run(
        standardize_photometry_data(payload, None, refs=({1: object()}, {"atlas-test"}))
    )
    assert df["standardized_flux"].tolist() == pytest.approx([-2000, 10, 1000])
    assert df["standardized_fluxerr"].tolist() == pytest.approx([20, 20, 20])


@pytest.mark.parametrize(
    "flux, error, chi",
    [
        (-2000, 20, 101),
        (2000, 20, 101),
        (200, 20, 10.1),
        (2000, 0, 1),
        ("nan", 20, 1),
        (5, "nan", 1),
    ],
)
def test_bad_points_are_limits_without_a_flux(flux, error, chi):
    payload = _parse_forced_photometry(
        f"{HEADER}\n{row(60000.1, flux, error, chi=chi)}", request_id=1
    )
    assert payload["flux"] == [None]
    # The 3 sigma flux error whose limit is mag5sig.
    assert 23.9 - 2.5 * np.log10(3 * payload["fluxerr"][0]) == pytest.approx(19.3)
    assert payload["limiting_mag"] == [19.3]


def test_unusable_points_are_dropped():
    payload = _parse_forced_photometry(
        "\n".join(
            [HEADER, row(60000.1, 2000, 0, limit="nan"), row(60000.2, 50, 10, filt="w")]
        ),
        request_id=1,
    )
    assert payload["mjd"] == []
    assert _parse_forced_photometry(HEADER, request_id=1)["mjd"] == []
