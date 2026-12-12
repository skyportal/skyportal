import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from astropy import units as u
from astropy.coordinates import AltAz, EarthLocation, SkyCoord
from astropy.time import Time
from astropy.utils import iers
from pydantic import ValidationError
from skyportal_py_models.observations import ObservationAirmassPostBody

from skyportal.handlers.api.observation import (
    ObservationAirmassHandler,
    _add_observation_airmass_estimates,
)
from skyportal.handlers.mcp import TOOLS, MCPHandler
from skyportal.models import Telescope, User
from skyportal.utils.assistant import offered_tools


@pytest.fixture
def synthetic_exposures():
    telescope = Telescope(
        id=9, name="Synthetic site", lat=14, lon=-73, fixed_location=True
    )
    times = Time(["2025-05-01T04:00:00", "2025-05-01T06:00:00", "2025-05-01T08:00:00"])
    site = EarthLocation.from_geodetic(-73 * u.deg, 14 * u.deg)
    with iers.conf.set_temp("auto_download", False):
        targets = SkyCoord(
            az=[90, 120, 180] * u.deg,
            alt=[75, 20, -5] * u.deg,
            frame=AltAz(location=site, obstime=times),
        ).icrs
    return telescope, times, targets


def estimate_via_api(site, arguments):
    instrument = SimpleNamespace(telescope=site)
    session = SimpleNamespace(
        user_or_token=User(username="synthetic-reader"),
        scalar=AsyncMock(
            return_value=instrument if "instrument_id" in arguments else site
        ),
    )
    handler = SimpleNamespace(
        AsyncSession=lambda: nullcontext(session),
        parse_body=lambda model: model.model_validate(arguments),
        success=lambda **response: response,
        error=lambda message: {"error": message},
    )
    with iers.conf.set_temp("auto_download", False):
        return asyncio.run(ObservationAirmassHandler.post.__wrapped__(handler))


def call_tool(name, api, arguments):
    handler = SimpleNamespace(
        api=api,
        request=SimpleNamespace(headers={"Authorization": "Bearer synthetic"}),
        _tool_result=MCPHandler._tool_result,
    )
    return asyncio.run(
        MCPHandler._call_tool(handler, {"name": name, "arguments": arguments})
    )


def test_api_estimates_airmass_for_supplied_exposures(synthetic_exposures):
    telescope, times, targets = synthetic_exposures
    samples = [{"ra": target.ra.deg, "dec": target.dec.deg} for target in targets]
    samples[0]["utc"] = "2025-05-01T04:00:00Z"
    samples[1]["jd"] = times[1].jd
    samples[2]["utc"] = "2025-05-01 08:00:00"

    result = estimate_via_api(telescope, {"instrument_id": 7, "samples": samples})[
        "data"
    ]

    assert result["telescope_id"] == 9
    assert [row["utc"] for row in result["samples"]] == [
        f"{iso}Z" for iso in times.isot
    ]
    assert [row["altitude_deg"] for row in result["samples"]] == [75.0, 20.0, -5.0]
    assert [row["airmass"] for row in result["samples"]] == [1.04, 2.90, None]


def test_executed_estimates_preserve_measured_values(synthetic_exposures):
    telescope, times, targets = synthetic_exposures
    observations = [
        SimpleNamespace(
            airmass=measured,
            instrument=SimpleNamespace(telescope=telescope),
            field=SimpleNamespace(ra=target.ra.deg, dec=target.dec.deg),
            obstime=time.datetime,
        )
        for time, target, measured in zip(times, targets, (1.15, None, None))
    ]
    rows = [{"airmass": observation.airmass} for observation in observations]
    with iers.conf.set_temp("auto_download", False):
        _add_observation_airmass_estimates(observations, rows)
    assert rows == [
        {"airmass": 1.15},
        {"airmass": None, "estimated_airmass": 2.90},
        {"airmass": None},
    ]


@pytest.mark.parametrize("fixed", [True, False])
def test_api_rejects_missing_ground_site(fixed):
    telescope = Telescope(
        id=9, name="Synthetic site", lat=None, lon=-73, fixed_location=fixed
    )
    result = estimate_via_api(
        telescope,
        {"telescope_id": 9, "samples": [{"ra": 5, "dec": 25, "jd": 2460796.0}]},
    )
    assert "fixed ground site" in result["error"]


@pytest.mark.parametrize(
    "arguments",
    [
        {"telescope_id": 9, "samples": []},
        {"samples": [{"ra": 5, "dec": 25, "jd": 2460796.0}]},
        {
            "telescope_id": 9,
            "samples": [{"ra": 5, "dec": 25, "utc": "2025-05-01", "jd": 2460796.0}],
        },
    ],
)
def test_airmass_body_validation(arguments):
    with pytest.raises(ValidationError):
        ObservationAirmassPostBody.model_validate(arguments)


def test_api_rejects_invalid_timestamp(synthetic_exposures):
    telescope, _, _ = synthetic_exposures
    result = estimate_via_api(
        telescope,
        {"telescope_id": 9, "samples": [{"ra": 5, "dec": 25, "utc": "yesterday"}]},
    )
    assert "Sample 1 needs a valid observation timestamp" in result["error"]


def test_chat_reads_airmass_from_executed_observations_api():
    args = {"startDate": "2025-05-01T00:00:00Z", "endDate": "2025-05-02T00:00:00Z"}
    observations = [
        {"observation_id": 1, "airmass": 1.15},
        {
            "observation_id": 2,
            "airmass": None,
            "estimated_airmass": 2.90,
            "field": {"field_id": 8},
        },
    ]
    api = AsyncMock(return_value={"totalMatches": 2, "observations": observations})
    result = call_tool("get_executed_observations", api, args)
    api.assert_awaited_once_with(
        "GET",
        "/api/observation",
        query={
            **args,
            "observationStatus": "executed",
            "includeAirmassEstimates": True,
            "numPerPage": 30,
            "sortBy": "obstime",
        },
    )
    data = result["structuredContent"]
    assert data["observations"][0]["airmass"] == 1.15
    assert data["observations"][1]["estimated_airmass"] == 2.90
    assert data["observations"][1]["field_id"] == 8


def test_chat_is_told_when_the_window_is_not_imported_yet():
    args = {
        "startDate": "2025-05-01T00:00:00",
        "endDate": "2025-05-02T00:00:00",
        "instrumentName": "ZTF",
    }
    latest = {"obstime": "2025-04-30T10:04:57"}
    api = AsyncMock(
        side_effect=[
            {"totalMatches": 0, "observations": []},
            {"totalMatches": 1, "observations": [latest]},
        ]
    )
    data = call_tool("get_executed_observations", api, args)["structuredContent"]
    assert api.await_args_list[1].kwargs["query"]["sortOrder"] == "desc"
    assert data["imported_until"] == latest["obstime"]
    assert "not imported yet" in data["note"]

    api = AsyncMock(
        side_effect=[
            {"totalMatches": 1, "observations": [latest]},
            {"totalMatches": 1, "observations": [{"obstime": "2025-05-02T09:00:00"}]},
        ]
    )
    data = call_tool("get_executed_observations", api, args)["structuredContent"]
    assert "note" not in data


def test_chat_falls_back_to_read_only_observations_api_calculation():
    args = {"telescope_id": 9, "samples": [{"ra": 5, "dec": 25, "jd": 2460796.0}]}
    data = {"samples": [{"altitude_deg": 20.0, "airmass": 2.90}]}
    api = AsyncMock(return_value=data)
    result = call_tool("estimate_observation_airmass", api, args)
    api.assert_awaited_once_with("POST", "/api/observation/airmass", body=args)
    assert result["structuredContent"] == data


@pytest.mark.parametrize(
    "name", ["get_executed_observations", "estimate_observation_airmass"]
)
def test_observation_tools_are_available_in_chat(name):
    spec = TOOLS[name]
    assert spec["annotations"]["readOnlyHint"] is True
    assert offered_tools([spec]) == [spec]
