from unittest.mock import MagicMock

import pytest
from astropy.table import MaskedColumn, Table

from skyportal.handlers.api import source_gaia


def test_gaia_astrometry_retains_exact_identifier_and_counts_all_candidates(
    monkeypatch,
):
    gaia = MagicMock()
    table = Table(
        {
            "dist": [0.00001, 0.00002, 0.00003],
            "source_id": [
                5851169777377292032,
                5851169777377292033,
                5851169777377292034,
            ],
        }
    )
    for name in source_gaia.GAIA_FIELDS.values():
        table[name] = [1.0, 2.0, 3.0]
    table["phot_g_mean_mag"] = [21.0, 18.0, 17.0]
    table["pmra"] = MaskedColumn([1.0, 2.0, 3.0], mask=[False, True, False])
    gaia.return_value.__enter__.return_value.query.return_value = table
    monkeypatch.setattr(source_gaia, "GaiaQuery", gaia)

    result = source_gaia.lookup_gaia_dr3(260.0, -28.0, 2.0, 20.5)

    gaia.assert_called_once_with(db="gaiadr3.gaia_source")
    assert result["gaia_dr3_id"] == "Gaia DR3 5851169777377292033"
    assert result["astrometry"]["source_id"] == "5851169777377292033"
    assert result["astrometry"]["pmra_mas_per_year"] is None
    assert result["astrometry"]["candidate_count_within_radius"] == 3
    assert result["astrometry"]["match_separation_arcsec"] == pytest.approx(0.072)


def test_gaia_outage_is_distinct_from_an_empty_cone(monkeypatch):
    gaia = MagicMock()
    query = gaia.return_value.__enter__.return_value.query
    monkeypatch.setattr(source_gaia, "GaiaQuery", gaia)

    query.return_value = None
    with pytest.raises(ConnectionError):
        source_gaia.lookup_gaia_dr3(0.0, 0.0, 2.0, 20.5)

    query.return_value = Table()
    assert source_gaia.lookup_gaia_dr3(0.0, 0.0, 2.0, 20.5) == {
        "gaia_dr3_id": None,
        "astrometry": None,
    }
