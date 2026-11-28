"""Which tools the assistant is allowed to see.

A tool that writes is offered only on the page whose subject it writes to. The
assistant reads circulars, comments and annotations, all written by other
people, so a model talked into a write by that text must have nothing to call.
"""

from skyportal.handlers.mcp import TOOLS
from skyportal.utils.assistant import (
    FILTER_WRITE_TOOLS,
    offered_tools,
    targets_page_filter,
)

READ = {"name": "get_alert_schema", "annotations": {"readOnlyHint": True}}
WRITE = {"name": "post_broker_filter_version", "annotations": {"readOnlyHint": False}}
OTHER_WRITE = {"name": "post_source", "annotations": {"readOnlyHint": False}}


def names(tools, context_type=None):
    return {tool["name"] for tool in offered_tools(tools, context_type)}


def test_reading_tools_are_always_offered():
    assert names([READ]) == {"get_alert_schema"}
    assert names([READ], "filter") == {"get_alert_schema"}


def test_no_writing_tool_is_offered_off_a_filter_page():
    assert names([READ, WRITE]) == {"get_alert_schema"}
    assert names([READ, WRITE], "source") == {"get_alert_schema"}
    assert names([READ, WRITE], "gcn_event") == {"get_alert_schema"}


def test_filter_writing_tools_are_offered_on_a_filter_page():
    assert names([READ, WRITE], "filter") == {
        "get_alert_schema",
        "post_broker_filter_version",
    }


def test_a_filter_page_does_not_unlock_unrelated_writes():
    # Saving a source is a write the filter page has no business doing.
    assert names([OTHER_WRITE], "filter") == set()


def test_a_tool_with_no_annotations_is_treated_as_writing():
    assert names([{"name": "mystery"}]) == set()


def test_every_allowed_tool_exists_and_writes():
    # A name that drifts would silently stop being offered; one that is
    # read-only does not belong on the list at all.
    for name in FILTER_WRITE_TOOLS:
        assert name in TOOLS, name
        assert TOOLS[name]["annotations"]["readOnlyHint"] is False, name


def test_a_filter_page_cannot_create_filters_or_groups():
    for name in ("post_filter", "post_group"):
        tool = {"name": name, "annotations": {"readOnlyHint": False}}
        assert names([tool], "filter") == set()


def test_filter_writes_must_name_the_page_filter():
    assert targets_page_filter({"broker_id": 1, "filter_id": 1433}, "1/1433")
    assert not targets_page_filter({"broker_id": 1, "filter_id": 1434}, "1/1433")
    assert not targets_page_filter({"broker_id": 2, "filter_id": 1433}, "1/1433")
    assert not targets_page_filter({"filter_id": 1433}, "1/1433")
    assert not targets_page_filter({"broker_id": 1, "filter_id": 1433}, None)


def test_every_gated_tool_is_a_tool_that_exists():
    # A name that drifts is a tool silently never offered, which reads from the
    # chat panel as the assistant refusing to do something it can do.
    assert FILTER_WRITE_TOOLS <= set(TOOLS)
    assert all(
        not TOOLS[name]["annotations"]["readOnlyHint"] for name in FILTER_WRITE_TOOLS
    )


def test_position_search_queries_alerts_when_saved_sources_are_empty():
    import asyncio
    from unittest.mock import AsyncMock

    from skyportal.handlers.mcp import find_objects_at_position

    handler = AsyncMock()
    handler.api.side_effect = [
        {"sources": [], "totalMatches": 0},
        [
            {
                "id": 7,
                "name": "BOOM",
                "broker_classname": "BOOMBROKER",
                "active": True,
                "surveys": ["ZTF"],
                "capabilities": {"query_alerts": True},
            }
        ],
        [
            {
                "objectId": "ZTF18abjkrup",
                "candidate": {"ra": 0.001, "dec": 0, "jd": 2461200},
            },
            {
                "objectId": "ZTF18abjkrup",
                "candidate": {"ra": 0.001, "dec": 0, "jd": 2461250},
            },
        ],
    ]
    result = asyncio.run(
        find_objects_at_position(
            handler,
            {
                "ra": 0,
                "dec": 0,
                "radius_arcsec": 5,
                "jd_start": 2461190,
                "jd_end": 2461260,
            },
        )
    )
    assert result["saved_sources"]["total_matches"] == 0
    alerts = result["broker_alerts"]
    assert alerts["returned_alert_count"] == 2
    assert alerts["distinct_objects_in_returned_alerts"] == 1
    assert alerts["matches"][0]["jd"] == 2461250
    assert alerts["matches"][0]["separation_arcsec"] == 3.6
    assert "jd_start=2461190" in alerts["url"]
    assert handler.api.await_args_list[-1].kwargs["query"]["jd_end"] == 2461260


def test_position_search_keeps_saved_matches_when_boom_fails():
    import asyncio
    from unittest.mock import AsyncMock

    from skyportal.handlers.mcp import APIError, find_objects_at_position

    handler = AsyncMock()
    handler.api.side_effect = [
        {"sources": [{"id": "saved", "ra": 44, "dec": -2}], "totalMatches": 1},
        APIError(503, "Broker discovery unavailable"),
    ]
    result = asyncio.run(
        find_objects_at_position(handler, {"ra": 44, "dec": -2, "radius_arcsec": 3})
    )
    assert result["saved_sources"]["matches"][0]["separation_arcsec"] == 0
    assert result["broker_alerts"]["error"] == "Broker discovery unavailable"


def test_broker_crossmatch_preserves_coverage_and_cites_simbad():
    import asyncio
    from unittest.mock import AsyncMock

    from skyportal.handlers.mcp import crossmatch_broker_catalogs

    handler = AsyncMock()
    handler.api.return_value = {
        "catalogs_searched": ["SIMBAD", "Gaia_DR3"],
        "catalogs_failed": ["PS1_PSC"],
        "matches": {
            "SIMBAD": [
                {
                    "main_id": "V* V3721 Oph",
                    "identifiers": ["MAXI J1820+070"],
                    "ra": 275.091417,
                    "dec": 7.185333,
                }
            ]
        },
    }
    result = asyncio.run(
        crossmatch_broker_catalogs(
            handler,
            {
                "broker_id": 7,
                "ra": 275.091417,
                "dec": 7.185333,
                "radius": 5,
                "include_catalog_status": True,
            },
        )
    )
    assert result["catalogs_failed"] == ["PS1_PSC"]
    assert result["catalogs_searched"] == ["SIMBAD", "Gaia_DR3"]
    entry = result["matches"]["SIMBAD"]["entries"][0]
    assert entry["identifiers"] == ["MAXI J1820+070"]
    assert entry["separation_arcsec"] == 0
    assert entry["reference_url"].endswith("Ident=V%2A+V3721+Oph")


def test_crossmatch_skyportal_catalogs_uses_existing_galaxy_and_spatial_apis():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, call

    from skyportal.handlers.mcp import crossmatch_skyportal_catalogs

    handler = SimpleNamespace(
        api=AsyncMock(
            side_effect=[
                {
                    "galaxies": [
                        {"name": "Galaxy", "catalog_id": 5, "ra": 1, "dec": 2}
                    ],
                    "totalMatches": 1,
                },
                [
                    {
                        "catalog_id": 5,
                        "catalog_name": "Local",
                        "catalog_url": "https://example.org/catalog",
                    }
                ],
                {
                    "matches": [
                        {"catalog": "4FGL-DR2", "entry": "Region", "region": {}}
                    ],
                    "truncated": False,
                },
            ]
        )
    )
    result = asyncio.run(
        crossmatch_skyportal_catalogs(handler, {"ra": 1, "dec": 2, "radius_arcsec": 36})
    )

    assert handler.api.await_args_list == [
        call(
            "GET",
            "/api/galaxy_catalog",
            query={
                "ra": 1,
                "dec": 2,
                "radius": 0.01,
                "numPerPage": 25,
                "sortBy": "separation",
                "sortOrder": "asc",
            },
        ),
        call(
            "GET",
            "/api/galaxy_catalog",
            query={"catalogNamesOnly": True, "includeCatalogInfo": True},
        ),
        call("GET", "/api/spatial_catalog/contains", query={"ra": 1, "dec": 2}),
    ]
    galaxy = result["galaxy_catalogs"]["matches"][0]
    assert galaxy["catalog"] == "Local"
    assert galaxy["catalog_url"] == "https://example.org/catalog"
    assert galaxy["separation_arcsec"] == 0
    assert result["spatial_catalogs"]["matches"][0]["catalog"] == "4FGL-DR2"


def test_prepare_source_save_uses_api_save_permissions_and_active_membership():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, call

    from skyportal.handlers.mcp import prepare_source_group_save

    handler = SimpleNamespace(
        api=AsyncMock(
            side_effect=[
                [{"id": 4}],
                {
                    "user_accessible_groups": [
                        {"id": 3, "name": "Requested"},
                        {"id": 4, "name": "Saved"},
                    ]
                },
            ]
        )
    )
    result = asyncio.run(prepare_source_group_save(handler, {"obj_id": "ZTF18abjkrup"}))
    assert handler.api.await_args_list == [
        call("GET", "/api/sources/ZTF18abjkrup/groups", query={"activeOnly": True}),
        call(
            "GET",
            "/api/groups",
            query={"canSaveOnly": True, "includeSingleUserGroups": True},
        ),
    ]
    assert [group["already_saved"] for group in result["groups"]] == [False, True]


def test_forced_photometry_reads_request_and_results_via_api():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, call

    from skyportal.handlers.mcp import get_forced_photometry_request

    handler = SimpleNamespace(
        api=AsyncMock(
            side_effect=[
                {
                    "payload": {"request_type": "forced_photometry"},
                    "status": "complete",
                    "obj_id": "source",
                },
                {
                    "points": [
                        {"mjd": 60000.1, "filter": "ztfg", "flux": -1.0, "fluxerr": 2.0}
                    ]
                },
            ]
        )
    )
    result = asyncio.run(
        get_forced_photometry_request(
            handler, {"request_id": 1, "include_photometry": True}
        )
    )
    assert handler.api.await_args_list == [
        call("GET", "/api/followup_request/1", query={"includeObjThumbnails": False}),
        call("GET", "/api/followup_request/1/photometry", query={"limit": 50}),
    ]
    assert result["photometry"]["points"][0]["flux"] == -1.0
