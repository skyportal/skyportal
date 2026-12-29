import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from astropy.table import Table

from skyportal.handlers.api import unsourced_finder
from skyportal.handlers.api.unsourced_finder import UnsourcedFinderHandler


def _invoke_get(params):
    errors = []
    sent = []

    def error(message, status=400):
        errors.append((status, message))
        return {"status": status, "message": message}

    async def send_file(data, filename, output_type=None):
        sent.append((filename, output_type, data.getvalue()))

    handler = SimpleNamespace(
        parse_query=lambda model: model.model_validate(params),
        error=error,
        push_notification=MagicMock(),
        send_file=send_file,
    )
    asyncio.run(UnsourcedFinderHandler.get.__wrapped__(handler))
    return errors, sent


def test_unsourced_finder_returns_503_when_gaia_unavailable():
    gaia_instance = MagicMock()
    gaia_instance.__enter__.return_value = gaia_instance
    gaia_instance.query.return_value = None

    with patch.object(unsourced_finder, "GaiaQuery", return_value=gaia_instance):
        errors, sent = _invoke_get(
            {
                "location_type": "gaia_dr3",
                "catalog_id": "2965526415099990144",
                "obstime": "2026-12-17T22:16:22",
                "type": "pdf",
            }
        )

    assert sent == []
    assert len(errors) == 1
    status, message = errors[0]
    assert status == 503
    assert "Gaia TAP servers are currently unavailable" in message
    gaia_instance.__enter__.assert_called_once()
    gaia_instance.__exit__.assert_called_once()


def test_unsourced_finder_returns_400_when_catalog_id_not_found():
    gaia_instance = MagicMock()
    gaia_instance.__enter__.return_value = gaia_instance
    gaia_instance.query.return_value = Table()

    with patch.object(unsourced_finder, "GaiaQuery", return_value=gaia_instance):
        errors, sent = _invoke_get(
            {
                "location_type": "gaia_dr3",
                "catalog_id": "2965526415099990144",
                "obstime": "2026-12-17T22:16:22",
                "type": "pdf",
            }
        )

    assert sent == []
    assert len(errors) == 1
    status, message = errors[0]
    assert status == 400
    assert "2965526415099990144" in message


def test_unsourced_finder_succeeds_with_gaia_row():
    gaia_row = Table(
        {
            "source_id": [2965526415099990144],
            "ra": [80.0],
            "dec": [-20.0],
            "pmra": [1.2345],
            "pmdec": [-2.3456],
            "ra_obs": [80.001],
            "dec_obs": [-20.002],
        }
    )
    gaia_instance = MagicMock()
    gaia_instance.__enter__.return_value = gaia_instance
    gaia_instance.query.return_value = gaia_row

    fake_finder = MagicMock(
        return_value={"success": True, "name": "finder.pdf", "data": b"%PDF-1.4"}
    )

    with (
        patch.object(unsourced_finder, "GaiaQuery", return_value=gaia_instance),
        patch.object(unsourced_finder, "get_finding_chart", fake_finder),
    ):
        errors, sent = _invoke_get(
            {
                "location_type": "gaia_dr3",
                "catalog_id": "2965526415099990144",
                "obstime": "2026-12-17T22:16:22",
                "type": "pdf",
            }
        )

    assert errors == []
    assert sent == [("finder.pdf", "pdf", b"%PDF-1.4")]
    assert fake_finder.call_args.args[:3] == (
        80.001,
        -20.002,
        "dr3 2965526415099990144",
    )
    assert fake_finder.call_args.kwargs["extra_display_string"] == (
        "1.234 E \u2033/yr -2.346 N \u2033/yr"
    )
