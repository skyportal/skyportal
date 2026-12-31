import pytest

from skyportal.tests import api

# Keys the ConfigHandler advertises in its docstring schema. If the handler
# ever drops one of these, this test should catch it.
_REQUIRED_KEYS = {
    "slackPreamble",
    "invitationsEnabled",
    "cosmology",
    "cosmologyParams",
    "cosmoref",
    "allowedAllocationTypes",
    "allowedSpectrumTypes",
    "defaultSpectrumType",
    "gcnNoticeTypes",
    "gcnSummaryAcknowledgements",
    "maxNumDaysUsingLocalization",
    "allowedRecurringAPIMethods",
    "classificationsClasses",
    "tnsAllowedInstruments",
    "allowedInstrumentsForSharing",
    "gcnTagsClasses",
    "colorPalette",
    "bandpassesColors",
    "bandpassesWavelengths",
    "useSummarySearch",
    "usePhotometryValidation",
    "summary_apikey_set",
    "summary_parameters",
}


def test_config_returns_required_keys(view_only_token):
    """The /api/config endpoint exposes a known set of frontend-facing keys.

    Any authenticated user can read the config (it's frontend bootstrap
    data, not sensitive). This test pins the contract.
    """
    status, data = api("GET", "config", token=view_only_token)
    assert status == 200
    assert data["status"] == "success"
    cfg = data["data"]
    assert isinstance(cfg, dict)
    missing = _REQUIRED_KEYS - set(cfg)
    assert not missing, f"config missing keys: {sorted(missing)}"

    # Spot-check the types/shapes the frontend depends on.
    assert isinstance(cfg["invitationsEnabled"], bool)
    assert isinstance(cfg["colorPalette"], list) and cfg["colorPalette"]
    assert isinstance(cfg["bandpassesColors"], dict)
    assert isinstance(cfg["bandpassesWavelengths"], dict)
    # In Å, including the bands registered from the config.
    for band, wavelength in {
        "f150w2": 1.710e4,
        "f322w2": 3.269e4,
        "irac-3.6um": 3.55e4,
        "pacs-70um": 7e5,
        "spire-500um": 5e6,
    }.items():
        assert cfg["bandpassesWavelengths"][band] == pytest.approx(wavelength, rel=1e-3)
    # The OpenAI api key should never be exposed to the frontend.
    assert isinstance(cfg["summary_apikey_set"], bool)
    assert "api_key" not in cfg["summary_parameters"]
    assert "base_url" not in cfg["summary_parameters"]


def test_config_cosmology_params_full_precision(view_only_token):
    """cosmologyParams exposes each parameter at full precision; astropy's repr
    rounds some values (e.g. H0 to 67.7 instead of 67.66)."""
    from skyportal.models import cosmo

    status, data = api("GET", "config", token=view_only_token)
    assert status == 200
    params = data["data"]["cosmologyParams"]
    assert isinstance(params, list) and params
    assert all(set(row) == {"name", "value"} for row in params)

    by_name = {row["name"]: row["value"] for row in params}
    assert by_name["name"] == str(cosmo.name)
    # H0 shown exactly as used, not rounded by astropy's repr.
    assert by_name["H0"] == str(cosmo.H0)
    assert str(cosmo.H0.value) in by_name["H0"]


def test_config_requires_authentication():
    """The endpoint is gated by auth_or_token."""
    status, _ = api("GET", "config")  # no token
    assert status == 401
