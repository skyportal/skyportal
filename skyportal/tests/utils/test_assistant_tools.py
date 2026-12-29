"""Which tools the assistant is allowed to see.

A tool that writes is offered only on the page whose subject it writes to. The
assistant reads circulars, comments and annotations, all written by other
people, so a model talked into a write by that text must have nothing to call.
"""

import json

import pytest

from skyportal.handlers.mcp import TOOLS
from skyportal.utils.assistant import (
    FILTER_WRITE_TOOLS,
    SOURCE_NOTEBOOK_TOOLS,
    SOURCE_PROPOSAL_TOOLS,
    check_analysis_request,
    check_notebook_cell_request,
    format_notebook_context,
    offered_run,
    offered_tools,
    page_refusal,
    targets_page_filter,
)

READ = {"name": "get_alert_schema", "annotations": {"readOnlyHint": True}}
WRITE = {"name": "post_broker_filter_version", "annotations": {"readOnlyHint": False}}
OTHER_WRITE = {"name": "post_source", "annotations": {"readOnlyHint": False}}
RUN = {"name": "run_analysis", "annotations": {"readOnlyHint": False}}
RUNNER = ("Run Analyses",)


def names(tools, context_type=None, permissions=()):
    return {tool["name"] for tool in offered_tools(tools, context_type, permissions)}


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
    gated = FILTER_WRITE_TOOLS | SOURCE_PROPOSAL_TOOLS
    assert gated | SOURCE_NOTEBOOK_TOOLS <= set(TOOLS)
    assert all(not TOOLS[name]["annotations"]["readOnlyHint"] for name in gated)


def test_run_analysis_is_offered_only_on_a_source_page():
    assert names([READ, RUN], "source", RUNNER) == {"get_alert_schema", "run_analysis"}
    for page in (None, "filter", "gcn_event", "sources", "spectrum", "broker_alerts"):
        assert names([READ, RUN], page, RUNNER) == {"get_alert_schema"}, page


def test_run_analysis_needs_the_run_analyses_acl():
    # Offered without it, the Start button could only fail.
    assert names([RUN], "source") == set()
    assert names([RUN], "source", ("Comment", "Upload data")) == set()
    assert names([RUN], "source", ("System admin",)) == {"run_analysis"}


def test_a_source_page_does_not_unlock_other_writes():
    assert names([WRITE, OTHER_WRITE], "source", RUNNER) == set()
    assert names([RUN], "filter", RUNNER) == set()


def test_run_analysis_may_only_name_the_page_source():
    assert page_refusal("run_analysis", {"obj_id": "2026wpy"}, "2026wpy") is None
    assert page_refusal("run_analysis", {"obj_id": "2026zjg"}, "2026wpy")
    assert page_refusal("run_analysis", {"obj_id": "2026wp"}, "2026wpy")
    assert page_refusal("run_analysis", {}, "2026wpy")
    assert page_refusal("run_analysis", {"obj_id": "2026wpy"}, None)
    assert page_refusal("run_analysis", {"obj_id": ""}, "")


def test_page_refusal_still_binds_filter_writes_to_their_page():
    name = "post_broker_filter_version"
    assert page_refusal(name, {"broker_id": 1, "filter_id": 1433}, "1/1433") is None
    assert page_refusal(name, {"broker_id": 1, "filter_id": 1434}, "1/1433")
    assert page_refusal("get_alert_schema", {}, None) is None


ROMAN = {
    "id": 13,
    "name": "ROMAN_SLITLESS_OSG",
    "display_name": "Roman prism/grism spectra (OSG)",
    "upload_only": False,
    "optional_analysis_parameters": {
        "wrapper": ["roman_slitless"],
        "elements": ["PRISM,GRISM", "PRISM", "GRISM"],
        "bin_nm": {"type": "number", "title": "Bin width (nm)", "default": 25},
        "obs_ids": {"type": "string", "title": "Only these exposures"},
        "use_redshift": {"type": "boolean", "default": True},
        "template": {"type": "file"},
    },
}
SNID = {
    "id": 6,
    "name": "SNID_OSG",
    "upload_only": False,
    # Stored as text by some deployments.
    "optional_analysis_parameters": json.dumps(
        {"free_redshift": ["False", "True"], "aperture": ["1.0", "2.0"]}
    ),
}
UPLOADS = {"id": 2, "name": "external_fit", "upload_only": True}
SERVICES = [ROMAN, SNID, UPLOADS]
SCHEMA = TOOLS["run_analysis"]["inputSchema"]


def run(service_id=13, **parameters):
    return {
        "obj_id": "2026wpy",
        "analysis_service_id": service_id,
        "analysis_parameters": parameters,
    }


def test_a_run_with_the_service_own_parameters_checks_out():
    assert check_analysis_request(run(), SERVICES, SCHEMA) is ROMAN
    arguments = run(elements="PRISM", bin_nm=10, obs_ids="r0102", use_redshift=False)
    assert check_analysis_request(arguments, SERVICES, SCHEMA) is ROMAN
    assert check_analysis_request(run(6, free_redshift=True), SERVICES) is SNID
    assert check_analysis_request(run(6, free_redshift="False"), SERVICES) is SNID
    # A listed option given as a number still picks it.
    assert check_analysis_request(run(6, aperture=2), SERVICES) is SNID


@pytest.mark.parametrize(
    "arguments, problem",
    [
        (run(elements="UV"), "elements is one of PRISM,GRISM, PRISM, GRISM"),
        (run(bin_nm="25"), "bin_nm is a number"),
        (run(bin_nm=True), "bin_nm is a number"),
        (run(use_redshift="yes"), "use_redshift is a boolean"),
        (run(template="x.fits"), "template is a file"),
        (run(singularity_image="docker://x"), "singularity_image is not a parameter"),
        (run(6, free_redshift="maybe"), "free_redshift is true or false"),
        (run(99), "no analysis service 99 you can run"),
        (run(2), "only takes uploaded results"),
    ],
)
def test_a_run_the_service_would_not_take_is_refused(arguments, problem):
    with pytest.raises(ValueError, match=problem):
        check_analysis_request(arguments, SERVICES, SCHEMA)


def test_every_parameter_problem_is_named_at_once():
    with pytest.raises(ValueError) as error:
        check_analysis_request(run(elements="UV", bin_nm="x"), SERVICES)
    assert "elements" in str(error.value) and "bin_nm" in str(error.value)


def test_a_run_is_checked_against_the_tool_schema():
    # The chat never sends the call to the MCP server, whose own check this is.
    with pytest.raises(ValueError, match="analysis_service_id"):
        check_analysis_request({**run(), "analysis_service_id": "13"}, SERVICES, SCHEMA)
    with pytest.raises(ValueError, match="Additional properties"):
        check_analysis_request({**run(), "priority": "high"}, SERVICES, SCHEMA)
    with pytest.raises(ValueError, match="obj_id"):
        check_analysis_request({"analysis_service_id": 13}, SERVICES, SCHEMA)


def test_the_model_is_told_the_run_is_offered_not_started():
    result = json.loads(offered_run(run(elements="PRISM"), ROMAN))
    assert result["status"] == "offered, not started"
    assert result["service"] == "Roman prism/grism spectra (OSG)"
    assert result["analysis_parameters"] == {"elements": "PRISM"}
    assert "OSPool" in result["note"]
    assert "OSPool" not in json.loads(offered_run(run(2), UPLOADS))["note"]


def test_the_rewritten_descriptions_explain_osg_runs():
    listing = TOOLS["list_analysis_services"]["description"]
    assert "_OSG" in listing and "optional_analysis_parameters" in listing
    assert "timed_out" in TOOLS["get_analyses"]["description"]
    assert "OSPool" in TOOLS["run_analysis"]["description"]


CELL = TOOLS["propose_notebook_cell"]
CELL_SCHEMA = TOOLS["propose_notebook_cell"]["inputSchema"]


def test_a_notebook_cell_is_offered_only_for_the_page_source():
    # It runs in the person's browser, so it needs no ACL.
    assert names([CELL], "source") == {"propose_notebook_cell"}
    assert names([CELL], "filter") == names([CELL]) == set()
    assert page_refusal(CELL["name"], {"obj_id": "2026wpy"}, "2026wpy") is None
    assert page_refusal(CELL["name"], {"obj_id": "2026zjg"}, "2026wpy")


@pytest.mark.parametrize(
    "code, problem",
    [("print(", "syntax error on line 1"), ("  ", "code must not be empty")],
)
def test_a_cell_that_cannot_run_is_refused(code, problem):
    with pytest.raises(ValueError, match=problem):
        check_notebook_cell_request({"obj_id": "2026wpy", "code": code}, CELL_SCHEMA)


def test_the_notebook_note_keeps_the_failed_cell_when_short_of_room():
    cells = [{"source": "bad()", "error": "x" * 2000 + "NameError: bad"}]
    cells += [{"source": f"print({i})", "output": "y" * 500} for i in range(30)]
    note = format_notebook_context({"obj_id": "2026wpy", "cells": cells}, budget=3000)
    assert "NameError: bad" in note and "print(29)" in note
    assert "print(0)" not in note
    assert "other cells left out" in note
    assert len(note) < 3200
    assert format_notebook_context("not a notebook") is None


def test_mcp_position_search_makes_one_api_call():
    import asyncio
    from unittest.mock import AsyncMock

    from skyportal.handlers.mcp import find_objects_at_position

    handler = AsyncMock()
    handler.api.return_value = {
        "saved_sources": {"matches": []},
        "broker_alerts": {"matches": []},
    }
    args = {
        "ra": 0,
        "dec": 0,
        "radius_arcsec": 5,
        "jd_start": 2461190,
        "jd_end": 2461260,
    }
    assert (
        asyncio.run(find_objects_at_position(handler, args)) == handler.api.return_value
    )
    handler.api.assert_awaited_once_with(
        "GET", "/api/source_position_search", query=args
    )


def test_position_alerts_keep_the_latest_detection_and_sort_by_separation():
    from skyportal.handlers.api.source_position_search import summarize_position_alerts

    rows = [
        {"objectId": "first", "candidate": {"ra": 0.002, "dec": 0, "jd": 2461200}},
        {"objectId": "first", "candidate": {"ra": 0.001, "dec": 0, "jd": 2461250}},
        {"objectId": "second", "candidate": {"ra": 359.9999, "dec": 0, "jd": 2461240}},
        {"objectId": "missing", "candidate": {"jd": 2461251, "ra": -999, "dec": 0}},
    ]
    result = summarize_position_alerts(rows, 7, "ZTF", 0, 0)
    assert result["returned_alert_count"] == 4
    assert result["distinct_objects_in_returned_alerts"] == 3
    assert [row["objectId"] for row in result["matches"]] == [
        "second",
        "first",
        "missing",
    ]
    assert result["matches"][1]["jd"] == 2461250
    assert result["matches"][1]["separation_arcsec"] == 3.6
    assert result["matches"][0]["separation_arcsec"] == 0.36
    assert result["matches"][2]["separation_arcsec"] is None


def test_broker_crossmatch_details_preserve_coverage_and_rank_matches():
    from skyportal.handlers.api.broker import catalog_cone_details

    data = {
        "catalogs_searched": ["Gaia_DR3", "AllWISE"],
        "catalogs_failed": ["PS1_PSC"],
        "matches": {
            "Gaia_DR3": [
                {"_id": "farther", "ra": 1.001, "dec": 2},
                {"_id": "center", "ra": 1, "dec": 2},
            ],
        },
    }
    result = catalog_cone_details(data, 7, 1, 2, 5)
    assert result["catalogs_failed"] == ["PS1_PSC"]
    assert result["catalogs_searched"] == ["Gaia_DR3", "AllWISE"]
    matches = result["matches"]["Gaia_DR3"]
    assert matches["returned_count"] == 2
    assert [entry["_id"] for entry in matches["entries"]] == ["center", "farther"]
    assert matches["entries"][0]["separation_arcsec"] == 0


def test_mcp_catalog_crossmatch_makes_one_api_call():
    import asyncio
    from unittest.mock import AsyncMock

    from skyportal.handlers.mcp import crossmatch_catalogs

    handler = AsyncMock()
    handler.api.return_value = {"matches": [], "truncated": False}
    args = {"ra": 1, "dec": 2, "radius_arcsec": 36}
    assert asyncio.run(crossmatch_catalogs(handler, args)) == handler.api.return_value
    handler.api.assert_awaited_once_with("GET", "/api/catalogs/crossmatch", query=args)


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
                    "user_groups": [{"id": 3}, {"id": 4}],
                    "user_accessible_groups": [
                        {"id": 3, "name": "Requested"},
                        {"id": 4, "name": "Saved"},
                    ],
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
                    "payload": {},
                    "status": "complete",
                    "obj_id": "source",
                    "allocation_id": 7,
                },
                {"allocation": {"types": ["forced_photometry"]}},
                {
                    "points": [
                        {"mjd": 60000.1, "filter": "ztfg", "flux": -1.0, "fluxerr": 2.0}
                    ]
                },
                [{"mjd": 60000.1, "streams": [{"id": 2}]}, {"mjd": 60001.1}],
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
        call("GET", "/api/allocation/7", query={"numPerPage": 1}),
        call("GET", "/api/followup_request/1/photometry", query={"limit": 50}),
        call(
            "GET", "/api/sources/source/photometry", query={"includeStreamInfo": True}
        ),
    ]
    assert result["photometry"]["points"][0]["flux"] == -1.0
    assert handler.policy_records == [{"mjd": 60000.1, "streams": [{"id": 2}]}]


def test_localization_offsets_compare_each_error_circle_with_its_radius():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, call

    from skyportal.handlers.mcp import get_localization_offsets

    event = {
        "localizations": [
            {"localization_name": "200.27240_29.92990_0.00100"},
            {"localization_name": "200.27070_29.92960_0.00140"},
            {"localization_name": "200.24340_29.96250_0.05000"},
            {"localization_name": "glg_healpix_all_bn251205991.fit"},
        ]
    }
    handler = SimpleNamespace(
        api=AsyncMock(side_effect=[{"ra": 200.272177, "dec": 29.9288024}, event])
    )
    dateobs = "2025-12-05T23:39:47"
    result = asyncio.run(
        get_localization_offsets(
            handler, {"dateobs": dateobs, "obj_id": "ZTF25acgbeof"}
        )
    )
    assert handler.api.await_args_list == [
        call("GET", "/api/sources/ZTF25acgbeof"),
        call("GET", f"/api/gcn_event/{dateobs}"),
    ]
    assert [(o["within_error_radius"], o["error_radius_arcsec"]) for o in result] == [
        (False, 3.6),
        (False, 5.04),
        (True, 180.0),
    ]
    assert result[0]["separation_arcsec"] == 4.012

    handler = SimpleNamespace(api=AsyncMock(return_value={"localizations": []}))
    assert (
        asyncio.run(
            get_localization_offsets(handler, {"dateobs": dateobs, "ra": 1, "dec": 2})
        )
        == "This event has no circular localization."
    )
    handler.api.assert_awaited_once_with("GET", f"/api/gcn_event/{dateobs}")


def _run(tool, handler, args):
    import asyncio

    return asyncio.run(tool(handler, args))


def test_a_looked_up_source_names_the_richer_record_of_its_transient():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, call

    from skyportal.handlers.mcp import get_sources

    colocated = {
        "records": [
            {
                "obj_id": "ZTF25acgbeof",
                "separation_arcsec": 0.04,
                "redshift": 1.1,
                "n_classifications": 2,
                "n_photometry": 24,
                "n_comments": 1,
                "is_richer": True,
            }
        ]
    }
    handler = SimpleNamespace(
        api=AsyncMock(side_effect=[{"id": "2025afws", "groups": [1]}, colocated])
    )
    source = _run(get_sources, handler, {"obj_id": "2025afws"})
    assert handler.api.await_args_list == [
        call("GET", "/api/sources/2025afws", query={}),
        call("GET", "/api/sources/2025afws/colocated_records"),
    ]
    assert source["colocated_records"] == colocated["records"]
    assert source["colocated_note"].startswith(
        'ZTF25acgbeof, 0.0" away, is very likely the same transient and holds '
        "redshift 1.1, 2 classifications, 1 comment, 24 detections."
    )


def test_a_colocated_record_with_nothing_more_gets_no_note():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from skyportal.handlers.mcp import APIError, get_sources

    record = {"obj_id": "ZTF25other", "separation_arcsec": 1.0, "is_richer": False}
    handler = SimpleNamespace(
        api=AsyncMock(side_effect=[{"id": "a", "groups": [1]}, {"records": [record]}])
    )
    source = _run(get_sources, handler, {"obj_id": "a"})
    assert source["colocated_records"] == [record]
    assert "colocated_note" not in source

    # A failed lookup of the neighbours still returns the source.
    handler = SimpleNamespace(
        api=AsyncMock(side_effect=[{"id": "a", "groups": [1]}, APIError(500, "x")])
    )
    assert _run(get_sources, handler, {"obj_id": "a"}) == {"id": "a", "groups": [1]}


def test_photometry_marks_forced_points_in_both_shapes():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from skyportal.handlers.mcp import get_photometry

    points = [
        {"mjd": 61352.36, "filter": "ztfr", "mag": 19.906, "origin": "fp"},
        {"mjd": 61352.36, "filter": "ztfr", "mag": None, "origin": None},
    ]
    handler = SimpleNamespace(api=AsyncMock(return_value=[dict(p) for p in points]))
    rows = _run(get_photometry, handler, {"obj_id": "ZTF26achnxhr"})
    assert [p["forced"] for p in rows] == [True, False]

    handler = SimpleNamespace(api=AsyncMock(return_value=[dict(p) for p in points]))
    table = _run(
        get_photometry, handler, {"obj_id": "ZTF26achnxhr", "columns": ["mag"]}
    )
    assert table == {
        "columns": ["mag", "forced"],
        "rows": [[19.906, True], [None, False]],
    }


def test_circular_tools_read_by_number_and_by_event():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from skyportal.handlers.mcp import get_gcn_circular, get_gcn_circulars

    handler = SimpleNamespace(api=AsyncMock(return_value={"circular_id": 43020}))
    _run(get_gcn_circular, handler, {"circular_id": 43020})
    handler.api.assert_awaited_once_with("GET", "/api/gcn_circulars/43020")

    handler = SimpleNamespace(api=AsyncMock(return_value=[]))
    args = {"dateobs": "2025-12-05T23:39:47", "numPerPage": 50}
    _run(get_gcn_circulars, handler, dict(args))
    handler.api.assert_awaited_once_with("GET", "/api/gcn_event/circulars", query=args)


def test_checking_a_draft_posts_it_to_the_source_check():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from skyportal.handlers.mcp import check_publication_draft

    handler = SimpleNamespace(api=AsyncMock(return_value={"findings": []}))
    _run(
        check_publication_draft,
        handler,
        {"obj_id": "ZTF25acgbeof", "title": "GRB 251205A: ZTF", "text": "We..."},
    )
    handler.api.assert_awaited_once_with(
        "POST",
        "/api/sources/ZTF25acgbeof/publication_report/check",
        body={"title": "GRB 251205A: ZTF", "text": "We..."},
    )


def test_the_chat_is_offered_the_draft_check_and_circular_reader():
    # The chat sees only read-only tools; these must be among them.
    for name in ("check_publication_draft", "get_gcn_circular", "get_permissions"):
        assert TOOLS[name]["annotations"]["readOnlyHint"] is True, name
        assert names([TOOLS[name]]) == {name}


def test_get_permissions_returns_acls_without_leaking_profile_secrets():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock, call

    from baselayer.app.models import Token
    from skyportal.handlers.mcp import get_permissions

    handler = SimpleNamespace(
        current_user=Mock(spec=Token, permissions=["Upload data", "Comment"]),
        api=AsyncMock(
            side_effect=[
                {
                    "username": "ann",
                    "roles": ["Full user"],
                    "acls": ["Manage shifts"],
                    "permissions": ["Upload data", "Comment", "Manage shifts"],
                    "isGroupAdmin": True,
                    "tokens": [{"id": "secret-token-id", "name": "cli"}],
                    "contact_email": "ann@example.edu",
                    "contact_phone": "+15551234567",
                    "preferences": {"theme": "dark"},
                },
                [
                    {"id": "Full user", "acls": ["Upload data", "Comment"]},
                    {
                        "id": "Super admin",
                        "acls": ["System admin", "Manage allocations"],
                    },
                ],
                ["Upload data", "Comment", "Manage allocations", "System admin"],
            ]
        ),
    )

    result = _run(get_permissions, handler, {})
    assert handler.api.await_args_list == [
        call("GET", "/api/internal/profile"),
        call("GET", "/api/roles"),
        call("GET", "/api/acls"),
    ]
    assert result == {
        "username": "ann",
        "roles": ["Full user"],
        "direct_acls": ["Manage shifts"],
        "effective_permissions": ["Comment", "Manage shifts", "Upload data"],
        "is_system_admin": False,
        "is_group_admin": True,
        "token_permissions": ["Comment", "Upload data"],
        "admin_only_acls": ["System admin", "Become user"],
        "all_roles": {
            "Full user": ["Comment", "Upload data"],
            "Super admin": ["Manage allocations", "System admin"],
        },
        "all_acls": ["Comment", "Manage allocations", "System admin", "Upload data"],
    }
    assert "secret-token-id" not in str(result)
    assert "ann@example.edu" not in str(result)
