import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import pytest
from astropy import units as u
from astropy.coordinates import AltAz, EarthLocation, SkyCoord
from astropy.time import Time
from astropy.utils import iers

from skyportal.handlers.mcp import TOOLS, MCPHandler
from skyportal.utils.assistant import offered_tools

TELESCOPE = {"name": "Synthetic site", "lat": 14, "lon": -73, "fixed_location": True}


def call_airmass(api, arguments):
    handler = SimpleNamespace(
        api=api,
        request=SimpleNamespace(headers={"Authorization": "Bearer synthetic"}),
        _tool_result=MCPHandler._tool_result,
    )
    with iers.conf.set_temp("auto_download", False):
        return asyncio.run(
            MCPHandler._call_tool(
                handler,
                {"name": "estimate_observation_airmass", "arguments": arguments},
            )
        )


def test_estimates_for_synthetic_exposures():
    times = Time(["2025-05-01T04:00:00", "2025-05-01T06:00:00", "2025-05-01T08:00:00"])
    site = EarthLocation.from_geodetic(-73 * u.deg, 14 * u.deg)
    with iers.conf.set_temp("auto_download", False):
        targets = SkyCoord(
            az=[90, 120, 180] * u.deg,
            alt=[75, 20, -5] * u.deg,
            frame=AltAz(location=site, obstime=times),
        ).icrs
    samples = [{"ra": target.ra.deg, "dec": target.dec.deg} for target in targets]
    samples[0]["utc"] = "2025-05-01T04:00:00Z"
    samples[1]["jd"] = times[1].jd
    samples[2]["utc"] = "2025-05-01 08:00:00"

    api = AsyncMock(side_effect=[{"telescope_id": 9}, TELESCOPE])
    result = call_airmass(api, {"instrument_id": 7, "samples": samples})

    assert not result["isError"], result["content"]
    assert api.await_args_list == [
        call("GET", "/api/instrument/7"),
        call("GET", "/api/telescope/9"),
    ]
    data = result["structuredContent"]
    assert data["telescope_id"] == 9
    assert data["telescope"] == "Synthetic site"
    assert [row["utc"] for row in data["samples"]] == [f"{iso}Z" for iso in times.isot]
    assert [row["altitude_deg"] for row in data["samples"]] == [75.0, 20.0, -5.0]
    assert [row["airmass"] for row in data["samples"]] == [1.04, 2.90, None]


@pytest.mark.parametrize(
    "site", [{**TELESCOPE, "lat": None}, {"fixed_location": False}]
)
def test_rejects_telescopes_without_fixed_sites(site):
    api = AsyncMock(return_value=site)
    result = call_airmass(
        api, {"telescope_id": 9, "samples": [{"ra": 5, "dec": 25, "jd": 2460796.0}]}
    )
    assert result["isError"]
    assert "fixed ground site" in result["content"][0]["text"]
    api.assert_awaited_once_with("GET", "/api/telescope/9")


@pytest.mark.parametrize(
    ("args", "error"),
    [
        ({"samples": []}, "Invalid arguments"),
        ({"samples": [{"ra": 5, "dec": 25, "jd": 2460796.0}]}, "exactly one"),
        (
            {"telescope_id": 9, "samples": [{"ra": 5, "dec": 25, "utc": "yesterday"}]},
            "Sample 1 needs a valid observation timestamp",
        ),
        (
            {
                "telescope_id": 9,
                "samples": [{"ra": 5, "dec": 25, "utc": "2025-05-01", "jd": 2460796.0}],
            },
            "Invalid arguments",
        ),
    ],
)
def test_invalid_airmass_inputs(args, error):
    result = call_airmass(AsyncMock(return_value=TELESCOPE), args)
    assert result["isError"]
    assert error in result["content"][0]["text"]


def test_airmass_tool_is_available_in_chat():
    spec = TOOLS["estimate_observation_airmass"]
    assert spec["annotations"]["readOnlyHint"] is True
    assert offered_tools([spec]) == [spec]
