import ast
import asyncio
import base64
import inspect
import json
import math
import uuid

import pytest
import sqlalchemy as sa

from baselayer.app.models import new_session
from skyportal.handlers.mcp import (
    TOOLS,
    ToolError,
    _analyze_band,
    _expr_comparisons,
    _flatten_avro,
    _note_owner,
    _reject_expr_comparisons,
    _versions,
)
from skyportal.models import DBSession, GcnEvent, MCPAPIReadAudit, RomanPointing
from skyportal.tests import api, cfg, session
from skyportal.tests.fixtures import AllocationFactory, InstrumentFactory

VERSION = "2026-07-28"
META = "io.modelcontextprotocol/"
URL = f"http://localhost:{cfg['ports.app']}/mcp"


def mcp(
    method,
    params=None,
    token=None,
    id=1,
    scheme="Bearer",
    headers=None,
    body=None,
    meta=True,
    version=VERSION,
):
    """Post one 2026-07-28 JSON-RPC message to /mcp; returns (status, body or None).

    `headers` overrides the standard transport headers (None removes one).
    """
    h = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if body is None:
        params = dict(params or {})
        if meta:
            params["_meta"] = {
                f"{META}protocolVersion": version,
                f"{META}clientCapabilities": {},
                f"{META}clientInfo": {"name": "pytest", "version": "0"},
            }
        body = {"jsonrpc": "2.0", "method": method, "params": params}
        if id is not None:
            body["id"] = id
        h["Mcp-Method"] = method
        h["MCP-Protocol-Version"] = version
        if method == "tools/call" and "name" in params:
            h["Mcp-Name"] = params["name"]
    if token:
        h["Authorization"] = f"{scheme} {token}"
    for name, value in (headers or {}).items():
        if value is None:
            h.pop(name, None)
        else:
            h[name] = value
    response = session.post(URL, json=body, headers=h)
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, None


def call_tool(name, arguments, token, **kwargs):
    status, data = mcp(
        "tools/call", {"name": name, "arguments": arguments}, token, **kwargs
    )
    assert status == 200, data
    assert "error" not in data, data
    result = data["result"]
    assert result["resultType"] == "complete"
    return result["isError"], result["content"][0]["text"], result


# ─── Auth ───────────────────────────────────────────────────────────────────


def test_mcp_requires_auth():
    status, _ = mcp("server/discover")
    assert status == 401


def test_mcp_rejects_bad_token():
    status, _ = mcp("server/discover", token="not-a-token")
    assert status == 401


# ─── Discovery and listing ──────────────────────────────────────────────────


def test_mcp_discover(view_only_token):
    for scheme in ("Bearer", "token"):
        status, data = mcp("server/discover", token=view_only_token, scheme=scheme)
        assert status == 200
        assert data["id"] == 1
        result = data["result"]
        assert result["resultType"] == "complete"
        assert result["supportedVersions"] == [VERSION]
        assert "tools" in result["capabilities"]
        assert result["_meta"][f"{META}serverInfo"]["name"] == "SkyPortal"
        assert result["ttlMs"] >= 0
        assert result["cacheScope"] in ("public", "private")


def test_mcp_tools_list(view_only_token):
    status, data = mcp("tools/list", token=view_only_token)
    assert status == 200
    result = data["result"]
    assert result["resultType"] == "complete"
    assert result["ttlMs"] >= 0
    assert result["cacheScope"] == "public"
    names = [t["name"] for t in result["tools"]]
    assert set(names) == {
        "get_sources",
        "read_skyportal_api",
        "search_skyportal_openapi",
        "search_code",
        "read_code",
        "post_source",
        "get_photometry",
        "post_photometry",
        "get_spectra",
        "post_spectrum",
        "analyze_light_curve",
        "analyze_solar_system_photometry",
        "list_analysis_services",
        "get_analyses",
        "get_analysis",
        "get_classifications",
        "get_tns_submissions",
        "get_tns_classification_reports",
        "get_roman_coverage",
        "run_analysis",
        "propose_notebook_cell",
        "get_comments",
        "post_comment",
        "get_gcn_events",
        "get_gcn_event",
        "get_localization_offsets",
        "get_gcn_circulars",
        "get_gcn_circular",
        "get_gcn_event_extractions",
        "get_gcn_event_comments",
        "post_gcn_event_comment",
        "get_gcn_counterparts",
        "set_gcn_counterpart_status",
        "get_publication_reports",
        "get_curated_references",
        "check_publication_draft",
        "draft_or_review_gcn_circular",
        "draft_or_review_source_report",
        "review_tns_submission",
        "get_observation_plan_allocations",
        "get_observation_plan_form",
        "post_observation_plan",
        "get_observation_plans",
        "get_filter_targets",
        "get_counterpart_search_defaults",
        "get_alert_schema",
        "search_filters",
        "get_filter_candidates",
        "attach_filter_to_broker",
        "get_broker_filter",
        "diff_broker_filter_versions",
        "convert_time",
        "get_executed_observations",
        "estimate_observation_airmass",
        "run_broker_filter",
        "preview_lasair_filter",
        "post_broker_filter_version",
        "validate_broker_filter_version",
        "activate_broker_filter_version",
        "post_group",
        "post_filter",
        "list_brokers",
        "get_broker_alerts",
        "get_broker_alerts_at_positions",
        "get_broker_alert_photometry",
        "crossmatch_broker_catalogs",
        "crossmatch_catalogs",
        "resolve_catalog_object",
        "find_objects_at_position",
        "get_workflow_help",
        "prepare_source_group_save",
        "get_permissions",
        "get_groups",
        "list_forced_photometry_allocations",
        "get_forced_photometry_request",
        "prepare_valency_draft",
        "prepare_gcn_valency_draft",
        "prepare_group_valency_draft",
    }
    tools = {t["name"]: t for t in result["tools"]}
    for t in tools.values():
        assert t["inputSchema"]["type"] == "object"
        assert t["description"]
    assert tools["post_photometry"]["inputSchema"]["required"] == [
        "obj_id",
        "instrument_id",
        "mjd",
        "filter",
        "magsys",
    ]
    assert tools["read_skyportal_api"]["annotations"]["readOnlyHint"] is True
    assert tools["search_skyportal_openapi"]["annotations"]["readOnlyHint"] is True
    # Deterministic ordering
    _, again = mcp("tools/list", token=view_only_token)
    assert [t["name"] for t in again["result"]["tools"]] == names


# ─── Transport rules ────────────────────────────────────────────────────────


def test_mcp_notification_is_accepted(view_only_token):
    status, data = mcp("notifications/cancelled", token=view_only_token, id=None)
    assert status == 202
    assert data is None


def test_mcp_get_and_delete_not_allowed(view_only_token):
    headers = {"Authorization": f"Bearer {view_only_token}"}
    assert session.get(URL, headers=headers).status_code == 405
    assert session.delete(URL, headers=headers).status_code == 405


def test_mcp_unknown_method(view_only_token):
    status, data = mcp("ping", token=view_only_token)
    assert status == 404
    assert data["error"]["code"] == -32601
    assert data["id"] == 1


LEGACY_VERSION = "2025-06-18"
# The deprecated profile: no Mcp-* headers, no per-request _meta.
LEGACY = {"Mcp-Method": None, "MCP-Protocol-Version": None, "Mcp-Name": None}


def legacy(method, params=None, token=None):
    return mcp(method, params, token=token, headers=LEGACY, meta=False)


def test_mcp_legacy_handshake_is_answered_without_a_session(view_only_token):
    """A pre-2026 client hands over its version and gets one back, and no
    session id, so its later requests stay independent of this process."""
    status, data = legacy(
        "initialize",
        {"protocolVersion": LEGACY_VERSION, "capabilities": {}},
        token=view_only_token,
    )
    assert status == 200, data
    result = data["result"]
    assert result["protocolVersion"] == LEGACY_VERSION
    assert "tools" in result["capabilities"]
    assert result["serverInfo"]["name"] == "SkyPortal"
    assert result["instructions"]
    # resultType is a 2026-07-28 addition and has no place in this response.
    assert "resultType" not in result


def test_mcp_legacy_unknown_version_negotiates_down(view_only_token):
    status, data = legacy(
        "initialize",
        {"protocolVersion": "2025-03-26", "capabilities": {}},
        token=view_only_token,
    )
    assert status == 200, data
    assert data["result"]["protocolVersion"] == LEGACY_VERSION


def test_mcp_legacy_tools_list_and_call(view_only_token, public_source):
    """The whole point: the same tools, reachable without the 2026 envelope."""
    status, data = legacy("tools/list", token=view_only_token)
    assert status == 200, data
    _, current = mcp("tools/list", token=view_only_token)
    names = [t["name"] for t in data["result"]["tools"]]
    assert names == [t["name"] for t in current["result"]["tools"]]

    status, data = legacy(
        "tools/call",
        {"name": "get_sources", "arguments": {"sourceID": public_source.id}},
        token=view_only_token,
    )
    assert status == 200, data
    assert data["result"]["isError"] is False


def test_mcp_legacy_initialized_notification_accepted(view_only_token):
    status, data = mcp(
        "notifications/initialized",
        token=view_only_token,
        headers=LEGACY,
        meta=False,
        id=None,
    )
    assert status == 202
    assert data is None


def test_mcp_initialize_at_our_own_version_is_method_not_found(view_only_token):
    """A client that knows this revision but still handshakes needs to hear that
    the handshake is missing, not that its version is unsupported."""
    status, data = mcp(
        "initialize",
        {"protocolVersion": VERSION, "capabilities": {}},
        token=view_only_token,
        headers={"Mcp-Method": None, "MCP-Protocol-Version": None},
        meta=False,
    )
    assert status == 404
    assert data["error"]["code"] == -32601
    assert "initialize handshake" in data["error"]["message"]
    assert "_meta" in data["error"]["message"]


def test_mcp_unsupported_version(view_only_token):
    status, data = mcp("server/discover", token=view_only_token, version="2025-06-18")
    assert status == 400
    assert data["error"]["code"] == -32022
    assert data["error"]["data"] == {"supported": [VERSION], "requested": "2025-06-18"}


def test_mcp_header_validation(view_only_token):
    def expect_mismatch(**kwargs):
        status, data = mcp("server/discover", token=view_only_token, **kwargs)
        assert status == 400, data
        assert data["error"]["code"] == -32020, data
        assert data["id"] == 1

    # No Mcp-Method selects the deprecated pre-2026 profile, which has no
    # headers to mirror, so it is answered rather than rejected.
    status, data = mcp(
        "server/discover", token=view_only_token, headers={"Mcp-Method": None}
    )
    assert status == 200 and "result" in data, data

    expect_mismatch(headers={"Mcp-Method": "tools/list"})
    expect_mismatch(headers={"MCP-Protocol-Version": None})
    expect_mismatch(headers={"MCP-Protocol-Version": "2025-06-18"})

    call = {"name": "get_sources", "arguments": {"obj_id": "x"}}
    status, data = mcp(
        "tools/call", call, token=view_only_token, headers={"Mcp-Name": None}
    )
    assert status == 400 and data["error"]["code"] == -32020
    status, data = mcp(
        "tools/call", call, token=view_only_token, headers={"Mcp-Name": "other"}
    )
    assert status == 400 and data["error"]["code"] == -32020

    # Base64 sentinel encoding of Mcp-Name is decoded before comparison
    encoded = "=?base64?" + base64.b64encode(b"get_sources").decode() + "?="
    status, data = mcp(
        "tools/call", call, token=view_only_token, headers={"Mcp-Name": encoded}
    )
    assert status == 200 and "result" in data
    status, data = mcp(
        "tools/call", call, token=view_only_token, headers={"Mcp-Name": "=?base64?!?="}
    )
    assert status == 400 and data["error"]["code"] == -32020


def test_mcp_meta_required(view_only_token):
    status, data = mcp("server/discover", token=view_only_token, meta=False)
    assert status == 400
    assert data["error"]["code"] == -32602

    params = {"_meta": {f"{META}protocolVersion": VERSION}}
    status, data = mcp("server/discover", params, token=view_only_token, meta=False)
    assert status == 400
    assert data["error"]["code"] == -32602
    assert "clientCapabilities" in data["error"]["message"]


def test_mcp_origin_validation(view_only_token):
    status, data = mcp(
        "server/discover",
        token=view_only_token,
        headers={"Origin": f"http://localhost:{cfg['ports.app']}"},
    )
    assert status == 200 and "result" in data

    status, data = mcp(
        "server/discover",
        token=view_only_token,
        headers={"Origin": "http://evil.example.com"},
    )
    assert status == 403
    assert "error" in data and "id" not in data


def test_mcp_malformed_requests(view_only_token):
    status, data = mcp(None, token=view_only_token, body=[1, 2])
    assert status == 400 and data["error"]["code"] == -32600

    status, data = mcp(
        None,
        token=view_only_token,
        body={"jsonrpc": "2.0", "id": None, "method": "server/discover"},
    )
    assert status == 400 and data["error"]["code"] == -32600

    response = session.post(
        URL,
        data="{not json",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {view_only_token}",
        },
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32700


# ─── Tools ──────────────────────────────────────────────────────────────────


def test_mcp_unknown_tool_and_invalid_arguments(view_only_token):
    status, data = mcp(
        "tools/call", {"name": "nope", "arguments": {}}, token=view_only_token
    )
    assert status == 200 and data["error"]["code"] == -32602

    is_error, text, _ = call_tool("get_photometry", {}, view_only_token)
    assert is_error and "obj_id" in text

    is_error, text, _ = call_tool("get_sources", {"numPerPage": "ten"}, view_only_token)
    assert is_error and "numPerPage" in text

    is_error, text, _ = call_tool(
        "read_skyportal_api",
        {"operation": "telescope.get", "parameters": {"telescope_id": 42, "limit": 1}},
        view_only_token,
    )
    assert is_error and "Invalid arguments" in text


class FakeHandler:
    """Records REST calls made by a tool and returns canned data."""

    def __init__(self, data=None):
        self.data = data
        self.calls = []

    async def api(self, method, path, query=None, body=None):
        self.calls.append((method, path, query, body))
        return self.data


def run_tool(name, args, data=None):
    handler = FakeHandler(data)
    content = asyncio.run(TOOLS[name]["fn"](handler, dict(args)))
    return handler.calls, content


def test_mcp_tool_request_mapping():
    calls, content = run_tool(
        "get_sources",
        {"obj_id": "X", "includePhotometry": True},
        data={"id": "X", "groups": [{"id": 1}]},
    )
    assert calls == [
        ("GET", "/api/sources/X", {"includePhotometry": True}, None),
        ("GET", "/api/sources/X/colocated_records", None, None),
    ]
    assert content == {"id": "X", "groups": [{"id": 1}]}
    calls, _ = run_tool("get_sources", {"ra": 1, "dec": 2, "radius": 0.1})
    assert calls[0][1] == "/api/sources"

    calls, _ = run_tool("get_photometry", {"obj_id": "X", "format": "flux"})
    query = {"format": "flux", "includeStreamInfo": True}
    assert calls == [("GET", "/api/sources/X/photometry", query, None)]
    calls, _ = run_tool("get_spectra", {"obj_id": "X"})
    assert calls[0][1] == "/api/sources/X/spectra"

    body = {"id": "X", "ra": 1, "dec": 2}
    calls, _ = run_tool("post_source", body)
    assert calls == [("POST", "/api/sources", None, body)]
    assert run_tool("post_photometry", {})[0][0][1] == "/api/photometry"
    assert run_tool("post_spectrum", {})[0][0][1] == "/api/spectrum"

    calls, _ = run_tool("get_comments", {"obj_id": "X"})
    assert calls == [("GET", "/api/sources/X/comments", None, None)]
    calls, _ = run_tool("get_classifications", {"obj_id": "X"})
    assert calls == [("GET", "/api/sources/X/classifications", None, None)]
    calls, _ = run_tool("post_comment", {"obj_id": "X", "text": "triage"})
    assert calls == [("POST", "/api/sources/X/comments", None, {"text": "triage"})]


def test_analysis_tool_request_mapping():
    calls, _ = run_tool("list_analysis_services", {})
    assert calls == [("GET", "/api/analysis_service", None, None)]

    calls, _ = run_tool("get_analyses", {"obj_id": "X"})
    assert calls == [("GET", "/api/obj/X/analysis", {}, None)]

    calls, _ = run_tool("get_analysis", {"analysis_id": 42})
    assert calls == [
        ("GET", "/api/obj/analysis/42", {"includeAnalysisData": "true"}, None)
    ]

    # run_analysis defaults show_plots/show_parameters to true so results render.
    calls, _ = run_tool(
        "run_analysis",
        {
            "obj_id": "X",
            "analysis_service_id": 7,
            "analysis_parameters": {"source": "arnett"},
        },
    )
    method, path, _query, body = calls[0]
    assert (method, path) == ("POST", "/api/obj/X/analysis/7")
    assert body["show_plots"] is True and body["show_parameters"] is True
    assert body["analysis_parameters"] == {"source": "arnett"}


def test_mcp_analyze_band():
    def pt(mjd, mag=None, limit=None):
        return {
            "mjd": mjd,
            "mag": mag,
            "magerr": 0.05 if mag else None,
            "limiting_mag": limit,
        }

    assert _analyze_band([pt(1, 19.0)], 0.3) is None
    assert _analyze_band([pt(1, limit=20.5), pt(2, limit=20.6)], 0.3) is None

    rising = _analyze_band([pt(10, 20.0), pt(12, 19.5), pt(14, 19.0)], 0.3)
    assert rising["status"] == "rising"
    assert rising["peak"] == {"mjd": 14, "mag": 19.0, "magerr": 0.05}
    assert rising["rise_time_days"] == 4 and rising["rise_mag"] == 1.0
    assert rising["rise_rate_mag_per_day"] == 0.25
    assert rising["fade_time_days"] is None and rising["duration_days"] is None

    # Non-detection two days before discovery, peak, then a fade below baseline
    complete = _analyze_band(
        [
            pt(8, limit=20.5),
            pt(10, 20.0),
            pt(12, 19.0),
            pt(13, 19.1),
            pt(16, 19.5),
        ],
        0.3,
    )
    assert complete["status"] == "complete"
    assert complete["n_detections"] == 4 and complete["n_upper_limits"] == 1
    assert complete["fade_time_days"] == 4 and complete["fade_mag"] == 0.5
    assert complete["duration_days"] == 6
    assert complete["last_upper_limit_before_first_detection"] == {
        "mjd": 8,
        "limiting_mag": 20.5,
        "days_before_first_detection": 2,
    }

    fading = _analyze_band([pt(10, 20.0), pt(12, 19.0), pt(13, 19.1)], 0.3)
    assert fading["status"] == "fading"
    assert fading["fade_time_days"] == 1 and fading["duration_days"] is None

    # A pre-peak dip and re-brightening counts as a brightening event
    flare = _analyze_band([pt(1, 20.0), pt(2, 19.5), pt(3, 19.8), pt(4, 19.0)], 0.3)
    assert flare["pre_peak_brightening_events"] == 2
    assert flare["pre_peak_rms"] > 0


def test_mcp_analyze_light_curve(upload_data_token, public_group, ztf_camera):
    obj_id = str(uuid.uuid4())
    is_error, text, _ = call_tool(
        "post_source",
        {"id": obj_id, "ra": 10.0, "dec": 10.0, "group_ids": [public_group.id]},
        upload_data_token,
    )
    assert not is_error, text

    is_error, text, _ = call_tool(
        "analyze_light_curve", {"obj_id": obj_id}, upload_data_token
    )
    assert is_error and "Fewer than two detections" in text

    is_error, text, _ = call_tool(
        "post_photometry",
        {
            "obj_id": obj_id,
            "instrument_id": ztf_camera.id,
            "mjd": [58000.0, 58002.0, 58004.0, 58005.0, 58008.0, 58003.0],
            "filter": ["ztfg"] * 5 + ["ztfr"],
            "magsys": "ab",
            "mag": [None, 20.0, 19.0, 19.1, 19.5, 19.3],
            "magerr": [None, 0.1, 0.1, 0.1, 0.1, 0.1],
            "limiting_mag": [20.5, 21.0, 21.0, 21.0, 21.0, 21.0],
            "group_ids": [public_group.id],
        },
        upload_data_token,
    )
    assert not is_error, text

    is_error, text, result = call_tool(
        "analyze_light_curve", {"obj_id": obj_id}, upload_data_token
    )
    assert not is_error, text
    analysis = result["structuredContent"]
    assert analysis["skipped_filters"] == ["ztfr"]
    band = analysis["bands"]["ztfg"]
    assert band["status"] == "complete"
    assert band["peak"]["mjd"] == 58004.0
    assert band["rise_time_days"] == 2 and band["fade_time_days"] == 4
    assert band["last_upper_limit_before_first_detection"]["mjd"] == 58000.0
    assert analysis["summary"][0].startswith("ztfg: 4 detections")

    is_error, text, result = call_tool(
        "analyze_light_curve",
        {"obj_id": obj_id, "filters": ["ztfg"], "baseline_threshold": 1.0},
        upload_data_token,
    )
    assert not is_error, text
    assert result["structuredContent"]["bands"]["ztfg"]["status"] == "fading"


def test_mcp_source_photometry_spectrum_round_trip(
    upload_data_token, public_group, ztf_camera, lris
):
    obj_id = str(uuid.uuid4())

    is_error, text, result = call_tool(
        "post_source",
        {"id": obj_id, "ra": 234.22, "dec": -22.33, "group_ids": [public_group.id]},
        upload_data_token,
    )
    assert not is_error, text
    assert json.loads(text)["id"] == obj_id
    assert result["structuredContent"]["id"] == obj_id

    is_error, text, result = call_tool(
        "get_sources", {"obj_id": obj_id}, upload_data_token
    )
    assert not is_error, text
    source = json.loads(text)
    assert source["id"] == obj_id
    assert source["ra"] == 234.22
    assert result["structuredContent"] == source

    is_error, text, _ = call_tool(
        "get_sources",
        {"sourceID": obj_id, "group_ids": [public_group.id], "numPerPage": 5},
        upload_data_token,
    )
    assert not is_error, text
    assert [s["id"] for s in json.loads(text)["sources"]] == [obj_id]

    is_error, text, _ = call_tool(
        "post_photometry",
        {
            "obj_id": obj_id,
            "instrument_id": ztf_camera.id,
            "mjd": [58000.0, 58001.0],
            "filter": "ztfg",
            "magsys": "ab",
            "mag": [19.5, 19.7],
            "magerr": [0.1, 0.1],
            "limiting_mag": 20.5,
            "group_ids": [public_group.id],
        },
        upload_data_token,
    )
    assert not is_error, text
    assert len(json.loads(text)["ids"]) == 2

    is_error, text, _ = call_tool(
        "get_photometry", {"obj_id": obj_id, "format": "mag"}, upload_data_token
    )
    assert not is_error, text
    phot = json.loads(text)
    assert sorted(p["mjd"] for p in phot) == [58000.0, 58001.0]
    assert all(p["filter"] == "ztfg" for p in phot)

    is_error, text, _ = call_tool(
        "post_spectrum",
        {
            "obj_id": obj_id,
            "instrument_id": lris.id,
            "observed_at": "2020-01-10T00:00:00",
            "wavelengths": [664, 665, 666],
            "fluxes": [234.3, 232.1, 235.3],
            "group_ids": [public_group.id],
        },
        upload_data_token,
    )
    assert not is_error, text
    spectrum_id = json.loads(text)["id"]

    is_error, text, _ = call_tool("get_spectra", {"obj_id": obj_id}, upload_data_token)
    assert not is_error, text
    spectra = json.loads(text)["spectra"]
    assert [s["id"] for s in spectra] == [spectrum_id]
    assert spectra[0]["wavelengths"] == [664, 665, 666]


def test_mcp_api_errors_become_tool_errors(view_only_token, upload_data_token):
    is_error, text, result = call_tool(
        "get_sources", {"obj_id": "does-not-exist"}, upload_data_token
    )
    assert is_error
    assert text.startswith("Error:")
    assert "structuredContent" not in result

    # Permission checks of the underlying API apply to the token used
    is_error, text, _ = call_tool(
        "post_source",
        {"id": str(uuid.uuid4()), "ra": 1.0, "dec": 1.0},
        view_only_token,
    )
    assert is_error, text


@pytest.fixture()
def telescope_allocation(public_group):
    allocation = AllocationFactory(group=public_group)
    yield allocation
    AllocationFactory.teardown(allocation)


def test_mcp_telescope_read_matches_rest_permissions(
    telescope_allocation,
    view_only_token,
    view_only_token_no_groups,
    user,
    user_no_groups,
):
    allocation_id = telescope_allocation.id
    telescope_id = telescope_allocation.instrument.telescope_id
    args = {"operation": "telescope.get", "parameters": {"telescope_id": telescope_id}}

    for token, actor_id, can_read_allocation in (
        (view_only_token, user.id, True),
        (view_only_token_no_groups, user_no_groups.id, False),
    ):
        status, direct = api("GET", f"telescope/{telescope_id}", token=token)
        assert status == 200, direct
        direct = direct["data"]
        assert (
            any(row["id"] == allocation_id for row in direct["allocations"])
            == can_read_allocation
        )

        is_error, text, result = call_tool("read_skyportal_api", args, token)
        assert not is_error, text
        content = result["structuredContent"]
        assert content["data"] == {
            key: direct[key]
            for key in (
                "id",
                "name",
                "nickname",
                "lat",
                "lon",
                "elevation",
                "diameter",
                "fixed_location",
                "robotic",
            )
        }

        with new_session() as db:
            audit = db.get(MCPAPIReadAudit, content["audit_id"])
            assert audit.user_id == actor_id
            assert audit.operation == args["operation"]
            assert audit.parameters == args["parameters"]
            assert audit.outcome == "success"
            assert audit.http_status == status
            assert audit.duration_ms >= 0

    status, _ = api("GET", f"telescope/{telescope_id}", token="not-a-token")
    mcp_status, _ = mcp(
        "tools/call",
        {"name": "read_skyportal_api", "arguments": args},
        token="not-a-token",
    )
    assert mcp_status == status == 401


def test_mcp_telescope_api_failure_is_audited(view_only_token, user):
    telescope_id = 2_147_483_647
    status, _ = api("GET", f"telescope/{telescope_id}", token=view_only_token)
    assert status != 200
    args = {"operation": "telescope.get", "parameters": {"telescope_id": telescope_id}}
    is_error, text, _ = call_tool("read_skyportal_api", args, view_only_token)

    assert is_error
    audit_id = int(text.split("(audit ")[1].split(")")[0])
    with new_session() as db:
        audit = db.get(MCPAPIReadAudit, audit_id)
        assert audit.user_id == user.id
        assert audit.operation == args["operation"]
        assert audit.parameters == args["parameters"]
        assert audit.outcome == "api_error"
        assert audit.http_status == status


def test_mcp_searches_openapi_operations_and_schemas(view_only_token):
    is_error, text, result = call_tool(
        "search_skyportal_openapi",
        {"query": "observation plan", "limit": 4},
        view_only_token,
    )
    assert not is_error, text
    matches = result["structuredContent"]["operations"]
    assert 1 <= len(matches) <= 4
    assert any("observation_plan" in match["path"] for match in matches), matches
    assert all("/internal/" not in match["path"] for match in matches)

    is_error, text, result = call_tool(
        "search_skyportal_openapi", {"query": "POST /api/sources"}, view_only_token
    )
    assert not is_error, text
    (operation,) = result["structuredContent"]["operations"]
    assert (operation["method"], operation["path"]) == ("POST", "/api/sources")
    schema_ref = operation["requestBody"]["content"]["application/json"]["schema"][
        "$ref"
    ]
    schema_name = schema_ref.rsplit("/", 1)[-1]

    is_error, text, result = call_tool(
        "search_skyportal_openapi", {"query": schema_name}, view_only_token
    )
    assert not is_error, text
    schema = result["structuredContent"]["schema"]
    assert schema["name"] == schema_name
    assert "id" in schema["definition"]["properties"]

    is_error, text, result = call_tool(
        "search_skyportal_openapi", {"query": "MCPAPIReadAudit"}, view_only_token
    )
    assert not is_error, text
    reference = result["structuredContent"]
    assert "schema" not in reference
    assert not any("MCPAPIReadAudit" in name for name in reference["schema_matches"])

    is_error, _, _ = call_tool(
        "read_skyportal_api",
        {"operation": "source.post", "parameters": {"telescope_id": 1}},
        view_only_token,
    )
    assert is_error


@pytest.mark.parametrize(
    ("operation", "path", "parameter", "fixture", "fields"),
    [
        (
            "stream.get",
            "streams",
            "stream_id",
            "public_stream",
            ("id", "name", "auto_join"),
        ),
        (
            "taxonomy.get",
            "taxonomy",
            "taxonomy_id",
            "public_taxonomy",
            ("id", "name", "version", "isLatest"),
        ),
    ],
)
def test_mcp_restricted_read_matches_direct_api(
    operation,
    path,
    parameter,
    fixture,
    fields,
    request,
    view_only_token,
    view_only_token_no_groups_no_streams,
    user,
    user_no_groups_no_streams,
):
    object_id = request.getfixturevalue(fixture).id
    args = {"operation": operation, "parameters": {parameter: object_id}}

    for token, actor_id, authorized in (
        (view_only_token, user.id, True),
        (view_only_token_no_groups_no_streams, user_no_groups_no_streams.id, False),
    ):
        status, direct = api("GET", f"{path}/{object_id}", token=token)
        is_error, text, result = call_tool("read_skyportal_api", args, token)

        if authorized:
            assert status == 200, direct
            assert not is_error, text
            content = result["structuredContent"]
            assert content["data"] == {key: direct["data"][key] for key in fields}
            audit_id = content["audit_id"]
        else:
            assert status != 200, direct
            assert is_error
            assert "structuredContent" not in result
            audit_id = int(text.split("(audit ")[1].split(")")[0])

        with new_session() as db:
            audit = db.get(MCPAPIReadAudit, audit_id)
            assert audit.user_id == actor_id
            assert audit.operation == operation
            assert audit.parameters == args["parameters"]
            assert audit.outcome == ("success" if authorized else "api_error")
            assert audit.http_status == status


def test_mcp_instrument_read_matches_direct_api(telescope_allocation, view_only_token):
    instrument_id = telescope_allocation.instrument_id
    status, direct = api("GET", f"instrument/{instrument_id}", token=view_only_token)
    assert status == 200, direct

    is_error, text, result = call_tool(
        "read_skyportal_api",
        {"operation": "instrument.get", "parameters": {"instrument_id": instrument_id}},
        view_only_token,
    )
    assert not is_error, text
    assert result["structuredContent"]["data"] == {
        key: direct["data"][key]
        for key in ("id", "name", "type", "band", "telescope_id", "filters")
    }


# ─── GCN event tools ────────────────────────────────────────────────────────


def _call(name, args, token):
    return mcp("tools/call", {"name": name, "arguments": args}, token=token)


def test_mcp_get_gcn_event(gcn_GW190814, view_only_token):
    status, data = _call(
        "get_gcn_event", {"dateobs": gcn_GW190814.dateobs.isoformat()}, view_only_token
    )
    assert status == 200, data
    event = data["result"]["structuredContent"]
    assert event["dateobs"].startswith("2019-08-14")
    assert "IGWN#S190814bv" in event["aliases"]


def test_mcp_get_gcn_events_by_alias(gcn_GW190814, view_only_token):
    """The name a circular uses resolves the event, via the alias substring."""
    status, data = _call(
        "get_gcn_events", {"partialdateobs": "S190814bv"}, view_only_token
    )
    assert status == 200, data
    events = data["result"]["structuredContent"]["events"]
    assert any(e["dateobs"].startswith("2019-08-14") for e in events)


def test_mcp_gcn_extractions_are_empty_before_any_are_written(
    gcn_GW190814, view_only_token
):
    status, data = _call(
        "get_gcn_event_extractions",
        {"dateobs": gcn_GW190814.dateobs.isoformat()},
        view_only_token,
    )
    assert status == 200, data
    assert data["result"]["structuredContent"] == []


def test_mcp_get_gcn_circulars_lists_the_newest_first(gcn_GW190814, view_only_token):
    newest = 2_100_000_000 + uuid.uuid4().int % 1_000_000
    DBSession().execute(
        sa.update(GcnEvent)
        .where(GcnEvent.id == gcn_GW190814.id)
        .values(
            circulars={
                str(newest - 1): "LIGO/Virgo S190814bv: Identification",
                str(newest): "LIGO/Virgo S190814bv: Optical upper limits",
                "not-a-number": "skipped",
            }
        )
    )
    DBSession().commit()

    status, data = _call("get_gcn_circulars", {"numPerPage": 2}, view_only_token)
    assert status == 200, data
    circulars = data["result"]["structuredContent"]
    assert [c["circular_id"] for c in circulars] == [newest, newest - 1]
    assert circulars[0]["subject"] == "LIGO/Virgo S190814bv: Optical upper limits"
    assert circulars[0]["url"] == f"https://gcn.nasa.gov/circulars/{newest}"
    assert circulars[0]["dateobs"].startswith("2019-08-14")
    assert "IGWN#S190814bv" in circulars[0]["aliases"]


@pytest.fixture()
def alfosc():
    # A sharing service takes only instruments TNS knows by name.
    instrument = InstrumentFactory(name="ALFOSC")
    yield instrument
    InstrumentFactory.teardown(instrument)


def test_mcp_get_tns_submissions_summarizes_a_sources_reports(
    public_group, public_source, alfosc, super_admin_token, view_only_token
):
    status, data = api(
        "PUT",
        "sharing_service",
        data={
            "name": str(uuid.uuid4()),
            "owner_group_ids": [public_group.id],
            "instrument_ids": [alfosc.id],
            "tns_bot_name": str(uuid.uuid4()),
            "tns_bot_id": 10,
            "tns_reporting_group_id": 200,
            "_tns_altdata": '{"api_key": "test_key"}',
        },
        token=super_admin_token,
    )
    assert status == 200, data
    sharing_service_id = data["data"]["id"]
    try:
        status, data = api(
            "POST",
            "sharing_service/submission",
            data={
                "sharing_service_id": sharing_service_id,
                "obj_id": public_source.id,
                "publish_to_tns": True,
                "publishers": "A. Author, B. Author",
                "archival": False,
            },
            token=super_admin_token,
        )
        assert status == 200, data
        status, data = api(
            "PATCH",
            f"sources/{public_source.id}",
            data={"tns_name": "AT 2026xyz"},
            token=super_admin_token,
        )
        assert status == 200, data

        status, data = _call(
            "get_tns_submissions", {"obj_id": public_source.id}, view_only_token
        )
        assert status == 200, data
        result = data["result"]["structuredContent"]
        assert result["totalMatches"] == 1
        (submission,) = result["submissions"]
        assert submission["obj_id"] == public_source.id
        assert submission["sharing_service_id"] == sharing_service_id
        assert submission["tns_report_type"] == "at_report"
        assert submission["tns_status"] == "pending"
        assert submission["tns_url"] == "https://www.wis-tns.org/object/2026xyz"
        assert "hermes_status" not in submission
        assert "custom_publishing_string" not in submission
    finally:
        api("DELETE", f"sharing_service/{sharing_service_id}", token=super_admin_token)


def test_mcp_get_tns_classification_reports(view_only_token):
    status, data = _call("get_tns_classification_reports", {"days": 7}, view_only_token)
    assert status == 200, data
    assert set(data["result"]["structuredContent"]) == {"reported", "not_reported"}


def test_mcp_gcn_comment_round_trip(gcn_GW190814, super_admin_token):
    """Comments are the discussion on an event, so an assistant can reply there."""
    dateobs = gcn_GW190814.dateobs.isoformat()
    status, data = _call(
        "post_gcn_event_comment",
        {"dateobs": dateobs, "text": "Follow-up requested."},
        super_admin_token,
    )
    assert status == 200, data

    status, data = _call(
        "get_gcn_event_comments", {"dateobs": dateobs}, super_admin_token
    )
    assert status == 200, data
    texts = [c["text"] for c in data["result"]["structuredContent"]]
    assert "Follow-up requested." in texts


def test_mcp_source_comment_round_trip(public_source, super_admin_token):
    """A source comment is where the agent path records an LLM triage verdict."""
    text = f"FLARE triage: needs_spectrum. {uuid.uuid4()}"
    status, data = _call(
        "post_comment",
        {"obj_id": public_source.id, "text": text},
        super_admin_token,
    )
    assert status == 200, data

    status, data = _call(
        "get_comments", {"obj_id": public_source.id}, super_admin_token
    )
    assert status == 200, data
    texts = [c["text"] for c in data["result"]["structuredContent"]]
    assert text in texts


def test_get_roman_coverage_request_mapping():
    calls, _ = run_tool(
        "get_roman_coverage",
        {"obj_id": "Roman-J193839.85+462954.5", "elements": ["F146"], "before": 61315},
    )
    assert calls == [
        (
            "GET",
            "/api/sources/Roman-J193839.85+462954.5/roman_coverage",
            {
                "elements": ["F146"],
                "startMJD": None,
                "endMJD": None,
                "before": 61315,
                "after": None,
                "maxExposuresPerElement": 10,
            },
            None,
        )
    ]
    assert TOOLS["get_roman_coverage"]["annotations"]["readOnlyHint"] is True
    description = TOOLS["get_roman_coverage"]["description"]
    assert "ROMAN_SLITLESS_OSG" in description
    assert "not that a spectrum or a detection will come out" in description


def test_mcp_get_roman_coverage(public_source, view_only_token):
    obs_ids = [
        f"r01043{uuid.uuid4().int % 10**14:014d}_{k:04d}_wfi03_f146" for k in (1, 2)
    ]
    ra, dec = public_source.ra, public_source.dec
    dra = 0.06 / math.cos(math.radians(dec))
    corners = [
        [ra + dra, dec + 0.06],
        [ra + dra, dec - 0.06],
        [ra - dra, dec - 0.06],
        [ra - dra, dec + 0.06],
    ]
    for k, obs_id in enumerate(obs_ids):
        DBSession().add(
            RomanPointing(
                obs_id=obs_id,
                program=1043,
                element="F146",
                detector="WFI03",
                t_min=61311.1 + k,
                t_exptime=60.0,
                s_ra=ra,
                s_dec=dec,
                vertices=corners,
            )
        )
    DBSession().commit()
    try:
        is_error, _, result = call_tool(
            "get_roman_coverage",
            {
                "obj_id": public_source.id,
                "elements": "imaging",
                "max_exposures_per_element": 1,
            },
            view_only_token,
        )
        assert not is_error
        data = result["structuredContent"]
        assert data["covered"] is True
        f146 = data["elements"]["F146"]
        assert f146["count"] == 2
        assert [e["obs_id"] for e in f146["exposures"]] == obs_ids[-1:]
        assert set(data["done"]) == {"slitless", "imaging"}
    finally:
        DBSession().execute(
            sa.delete(RomanPointing).where(RomanPointing.obs_id.in_(obs_ids))
        )
        DBSession().commit()


# ─── Broker filter tools ────────────────────────────────────────────────────


def test_versions_reads_oldest_first():
    record = {
        "fv": [
            {"fid": "a", "pipeline": [{"$match": {}}]},
            {"fid": "b", "pipeline": [{"$project": {}}]},
        ]
    }
    assert [fid for fid, _ in _versions(record)] == ["a", "b"]


def test_versions_skips_entries_without_an_fid():
    # A version with no fid cannot be activated or diffed, so it is not one.
    record = {"fv": [{"pipeline": []}, {"fid": "b", "pipeline": []}]}
    assert [fid for fid, _ in _versions(record)] == ["b"]


def test_versions_of_a_filter_with_no_history():
    assert _versions({}) == []
    assert _versions({"fv": None}) == []


def test_broker_filter_tools_require_their_identifiers():
    for name in (
        "get_broker_filter",
        "diff_broker_filter_versions",
        "run_broker_filter",
        "post_broker_filter_version",
        "validate_broker_filter_version",
        "activate_broker_filter_version",
    ):
        assert "broker_id" in TOOLS[name]["inputSchema"]["required"], name


def test_run_broker_filter_takes_a_pipeline_as_stages():
    # The pipeline is a list of stages; passing a mapping is the mistake that
    # made a broker filter reject every alert.
    schema = TOOLS["run_broker_filter"]["inputSchema"]
    assert schema["properties"]["pipeline"]["type"] == "array"
    assert "pipeline" in schema["required"]


def test_a_sorted_preview_says_when_it_stops_at_its_limit():
    args = {
        "broker_id": 1,
        "pipeline": [],
        "sort_by": "candidate.jd",
        "object_ids": ["X"],
    }
    rows = [{"objectId": str(i)} for i in range(15)]

    _, content = run_tool("run_broker_filter", {**args, "limit": 15}, {"results": rows})
    assert "results_cut_at_limit" in content

    calls, content = run_tool("run_broker_filter", args, {"results": rows})
    assert calls[0][3]["limit"] == 50
    assert "results_cut_at_limit" not in content


def test_activation_can_turn_autosave_on():
    calls, _ = run_tool(
        "activate_broker_filter_version",
        {"broker_id": 1, "filter_id": 2, "active_fid": "a", "autosave": True},
    )
    assert calls == [
        (
            "PATCH",
            "/api/brokers/1/filters/2",
            None,
            {"active_fid": "a", "active": True, "autoSave": True},
        )
    ]


def test_posting_a_version_does_not_activate_it():
    # Activation is a separate step, so a bad version cannot go live by being
    # uploaded.
    assert (
        "active_fid"
        not in TOOLS["post_broker_filter_version"]["inputSchema"]["properties"]
    )
    assert (
        "active_fid"
        in TOOLS["activate_broker_filter_version"]["inputSchema"]["required"]
    )


def test_observation_plan_requires_a_queue_name():
    """A plan without queue_name is rejected before it reaches the API."""
    fn = TOOLS["post_observation_plan"]["fn"]
    args = {
        "allocation_id": 1,
        "gcnevent_id": 2,
        "localization_id": 3,
        "payload": {"scheduler": "m4opt"},
    }
    try:
        asyncio.run(fn(None, args))
    except ToolError as e:
        assert "queue_name" in str(e)
    else:
        raise AssertionError("expected a ToolError")


def test_observation_plan_tool_schemas():
    """The plan tools ask for the ids the API requires."""
    assert TOOLS["post_observation_plan"]["inputSchema"]["required"] == [
        "allocation_id",
        "gcnevent_id",
        "localization_id",
        "payload",
    ]
    # Discovery takes no arguments: it describes every instrument at once.
    assert TOOLS["get_observation_plan_form"]["inputSchema"]["properties"] == {}
    for name in ("get_observation_plan_allocations", "get_observation_plans"):
        assert TOOLS[name]["inputSchema"]["required"] == []


def test_the_plan_tools_point_at_the_cheap_way_to_judge_a_schedule():
    """Statistics come back by default; the pointings are a large response, so a
    caller told only about the latter pulls far more than it needs."""
    description = TOOLS["get_observation_plans"]["description"]
    assert "statistics" in description
    assert "num_observations" in description
    assert "includePlannedObservations" in description


def test_posting_a_plan_says_it_returns_only_a_request_id():
    """Planning is asynchronous, so a caller that reads the response as the
    schedule itself waits for observations that were never in it."""
    description = TOOLS["post_observation_plan"]["description"]
    assert "asynchronously" in description
    assert "get_observation_plans" in description


# Tools that POST yet save nothing, so they are read-only despite the method.
READ_ONLY_POSTS = {
    # estimates airmass for supplied times without recording observations
    "estimate_observation_airmass",
    # previews a pipeline through /filter/test, which runs it and returns matches
    "run_broker_filter",
    # previews Lasair conditions through the same /filter/test endpoint
    "preview_lasair_filter",
    # drafts Valency manuscripts via POST action="draft" without saving or submitting
    "prepare_group_valency_draft",
    # cone-searches many positions in one body through /brokers/{id}/alerts
    "get_broker_alerts_at_positions",
    # checks a draft's text against a source's records without saving it
    "check_publication_draft",
}


def _api_methods(fn_name, functions, seen):
    """HTTP methods a function passes to handler.api, following helpers in mcp.py;
    None stands for a method that is not a string literal."""
    seen.add(fn_name)
    methods = set()
    for node in ast.walk(functions[fn_name]):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute) and node.func.attr == "api":
            method = next(
                (k.value for k in node.keywords if k.arg == "method"),
                node.args[0] if node.args else None,
            )
            methods.add(method.value if isinstance(method, ast.Constant) else None)
        elif (
            isinstance(node.func, ast.Name)
            and node.func.id in functions
            and node.func.id not in seen
        ):
            methods |= _api_methods(node.func.id, functions, seen)
    return methods


def test_writes_flag_matches_the_http_methods_each_tool_issues():
    """A tool writes if it issues anything but GET, read statically from its
    handler.api calls, so a mis-marked write fails here whatever its name."""
    from skyportal.handlers import mcp

    tree = ast.parse(inspect.getsource(mcp))
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    assert READ_ONLY_POSTS <= set(TOOLS)

    mismatched = {}
    for name, tool in TOOLS.items():
        methods = _api_methods(tool["fn"].__name__, functions, set())
        assert None not in methods, f"{name}: cannot read the HTTP method statically"
        issues_writes = bool(methods - {"GET"}) and name not in READ_ONLY_POSTS
        if issues_writes == tool["annotations"]["readOnlyHint"]:
            mismatched[name] = sorted(methods)
    assert not mismatched, f"writes= disagrees with the methods issued: {mismatched}"


# A cut-down ZTF alert schema: nested records, a reused named type
# (prv_nondetections reuses ZtfPrvCandidate), a nullable union, an enum and an
# array, which is every shape the real one uses.
ALERT_SCHEMA = {
    "type": "record",
    "name": "ZtfAlertToFilter",
    "fields": [
        {"name": "objectId", "type": "string"},
        {
            "name": "candidate",
            "type": {
                "type": "record",
                "name": "ZtfCandidate",
                "fields": [
                    {"name": "jd", "type": "double"},
                    {"name": "sgscore1", "type": ["null", "float"]},
                    {
                        "name": "band",
                        "type": {
                            "type": "enum",
                            "name": "Band",
                            "symbols": ["g", "r"],
                        },
                    },
                ],
            },
        },
        {
            "name": "prv_candidates",
            "type": {
                "type": "array",
                "items": {
                    "type": "record",
                    "name": "ZtfPrvCandidate",
                    "fields": [{"name": "magpsf", "type": ["null", "float"]}],
                },
            },
        },
        {
            "name": "prv_nondetections",
            "type": {"type": "array", "items": "ZtfPrvCandidate"},
        },
    ],
}


def test_schema_flattens_to_dotted_paths():
    fields = dict(_flatten_avro(ALERT_SCHEMA))
    assert fields["objectId"] == "string"
    assert fields["candidate.jd"] == "double"


def test_a_nullable_field_is_marked():
    # A null branch is what distinguishes "absent" from zero, and a filter that
    # treats the two alike is the mistake this marking is here to prevent.
    fields = dict(_flatten_avro(ALERT_SCHEMA))
    assert fields["candidate.sgscore1"] == "float?"


def test_an_enum_lists_its_symbols():
    fields = dict(_flatten_avro(ALERT_SCHEMA))
    assert fields["candidate.band"] == "enum(g|r)"


def test_an_array_is_marked_and_descended_into():
    fields = dict(_flatten_avro(ALERT_SCHEMA))
    assert fields["prv_candidates[].magpsf"] == "float?"


def test_a_reused_named_type_is_resolved():
    # Avro names a record once and refers to it by name after; leaving the
    # reference unresolved would hide every field of prv_nondetections.
    fields = dict(_flatten_avro(ALERT_SCHEMA))
    assert fields["prv_nondetections[].magpsf"] == "float?"


def test_a_self_referencing_record_terminates():
    recursive = {
        "type": "record",
        "name": "Node",
        "fields": [
            {"name": "value", "type": "int"},
            {"name": "child", "type": ["null", "Node"]},
        ],
    }
    fields = dict(_flatten_avro(recursive))
    assert fields["value"] == "int"


def test_get_alert_schema_requires_a_survey():
    assert "survey" in TOOLS["get_alert_schema"]["inputSchema"]["required"]


def test_the_schema_carries_what_the_schema_says_about_a_field():
    # Units, the sign of a rate and the meaning of a score are the parts a
    # path cannot convey, and the flattener used to drop them one step before
    # the only reader who needed them.
    notes = {}
    documented = {
        "type": "record",
        "name": "alert",
        "fields": [
            {"name": "rate", "type": "double", "doc": "Magnitudes per day."},
            {"name": "chi2", "type": "double", "nan_possible": True},
            {"name": "plain", "type": "int"},
        ],
    }
    fields = dict(_flatten_avro(documented, notes=notes))
    assert fields["plain"] == "int"
    assert notes["rate"] == "Magnitudes per day."
    assert "NaN" in notes["chi2"]
    # A field with nothing to say does not get an entry, so notes stays short
    # enough to read beside 200 paths.
    assert "plain" not in notes


def test_making_a_group_is_a_write():
    assert TOOLS["post_group"]["annotations"]["readOnlyHint"] is False
    assert TOOLS["post_group"]["inputSchema"]["required"] == ["name"]


def test_get_filter_targets_needs_no_arguments():
    # It is the entry point: the caller has no ids yet.
    assert TOOLS["get_filter_targets"]["inputSchema"]["required"] == []


def test_discovery_tools_do_not_write():
    for name in ("get_filter_targets", "get_alert_schema"):
        assert TOOLS[name]["annotations"]["readOnlyHint"] is True, name


def test_validating_a_version_is_a_write():
    # It records the verdict on the filter, which activation then reads.
    assert (
        TOOLS["validate_broker_filter_version"]["annotations"]["readOnlyHint"] is False
    )


def test_get_filter_targets_returns_ids_to_create_a_filter_with(
    view_only_token, public_group, public_stream
):
    is_error, text, _ = call_tool("get_filter_targets", {}, view_only_token)
    assert not is_error, text
    targets = json.loads(text)
    assert public_group.id in [g["id"] for g in targets["groups"]]
    assert public_stream.id in [s["id"] for s in targets["streams"]]


def test_get_filter_targets_does_not_leak_broker_credentials(
    view_only_token, public_group
):
    # GET /api/brokers returns altdata, which holds the broker's Kafka
    # password; only the fields a filter needs are passed on.
    is_error, text, _ = call_tool("get_filter_targets", {}, view_only_token)
    assert not is_error, text
    for broker in json.loads(text)["brokers"]:
        assert set(broker) == {
            "id",
            "name",
            "active",
            "surveys",
            "filter_kind",
            "filter_pipeline",
        }


def test_search_filters_finds_a_filter_by_name(
    view_only_token, public_filter, public_group
):
    is_error, text, _ = call_tool(
        "search_filters", {"name": public_filter.name}, view_only_token
    )
    assert not is_error, text
    assert public_filter.id in [f["id"] for f in json.loads(text)["filters"]]


def test_search_filters_leaves_the_pipeline_out(view_only_token, public_filter):
    # A catalog row carries the whole compiled pipeline in altdata; the search
    # is for choosing one, and get_broker_filter reads the one chosen.
    is_error, text, _ = call_tool(
        "search_filters", {"name": public_filter.name}, view_only_token
    )
    assert not is_error, text
    for row in json.loads(text)["filters"]:
        assert "altdata" not in row


def test_copying_a_filter_needs_no_broker(view_only_token):
    # Searching is how an unattached filter is found, so brokerID is optional.
    assert TOOLS["search_filters"]["inputSchema"]["required"] == []


def test_a_note_is_reported_once_rather_than_on_every_field_under_it():
    # A record's note applies to everything beneath it, and copying it onto
    # each leaf is what made the schema tool large enough to cost the model its
    # context: `properties` alone covers 58 paths of a ZTF schema.
    notes = {}
    schema = {
        "type": "record",
        "name": "alert",
        "fields": [
            {
                "name": "properties",
                "doc": "Everything enrichment computed.",
                "type": {
                    "type": "record",
                    "name": "Properties",
                    "fields": [
                        {"name": "a", "type": "double"},
                        {"name": "b", "type": "double"},
                        {"name": "c", "type": "double"},
                    ],
                },
            }
        ],
    }
    paths = _flatten_avro(schema, notes=notes)
    owners = {_note_owner(p, notes) for p, _ in paths}
    assert owners == {"properties"}
    # ... and each leaf still finds it, so nothing stops being documented.
    assert _note_owner("properties.a", notes) == "properties"


def test_a_field_compared_inside_expr_is_refused():
    # `{"x": {"$lt": 5}}` compares within a type and passes over an alert whose
    # x is absent; the same cut inside $expr treats absent as lower than every
    # number and keeps all of them. On a night of ZTF a rise-rate cut written
    # the second way selected 23 alerts, every one of them lacking a measured
    # rise, where the first selected none.
    bad = [
        {
            "$match": {
                "$or": [
                    {"$expr": {"$lt": ["$properties.photstats.g.rising.rate", -0.3]}}
                ]
            }
        }
    ]
    with pytest.raises(ToolError) as caught:
        _reject_expr_comparisons(bad)
    # The message has to carry the rewrite, or the caller retries the same cut.
    assert '"properties.photstats.g.rising.rate": {"$lt": -0.3}' in str(caught.value)


def test_the_query_operator_form_is_allowed():
    _reject_expr_comparisons(
        [{"$match": {"properties.photstats.g.rising.rate": {"$lt": -0.3}}}]
    )


def test_expr_comparing_two_fields_is_allowed():
    # Comparing two fields of one alert is what $expr is for, and a query
    # operator cannot express it.
    _reject_expr_comparisons([{"$match": {"$expr": {"$lt": ["$a", "$b"]}}}])


def test_an_expr_nested_deep_in_a_pipeline_is_still_found():
    buried = [
        {"$match": {"x": 1}},
        {"$match": {"$and": [{"$or": [{"$expr": {"$gte": ["$y", 3]}}]}]}},
    ]
    assert _expr_comparisons(buried) == [("y", "$gte", ["$y", 3])]


AGE_CUT = {
    "$expr": {
        "$lte": [
            {
                "$subtract": [
                    "$candidate.jd",
                    "$properties.detection_history.first_activity_jd",
                ]
            },
            6,
        ]
    }
}


def test_arithmetic_on_a_field_that_may_be_missing_is_refused():
    with pytest.raises(ToolError) as caught:
        _reject_expr_comparisons([{"$match": AGE_CUT}])
    assert (
        '{"properties.detection_history.first_activity_jd": {"$exists": true}}'
        in str(caught.value)
    )


def test_arithmetic_is_allowed_once_its_field_is_required():
    _reject_expr_comparisons(
        [
            {
                "$match": {
                    "$and": [
                        {"properties.detection_history.first_activity_jd": {"$gt": 0}},
                        AGE_CUT,
                    ]
                }
            }
        ]
    )


def test_arithmetic_a_missing_field_fails_is_allowed():
    span = {"$subtract": ["$last_jd", "$first_jd"]}
    _reject_expr_comparisons(
        [{"$match": {"$expr": {"$and": [{"$gte": [span, 1]}, {"$lte": [span, 120]}]}}}]
    )
    _reject_expr_comparisons(
        [
            {
                "$match": {
                    "$expr": {
                        "$lte": [
                            {
                                "$subtract": [
                                    "$candidate.jd",
                                    {"$ifNull": ["$first_jd", "$candidate.jd"]},
                                ]
                            },
                            6,
                        ]
                    }
                }
            }
        ]
    )


ALERT = {
    "objectId": "ZTF21aagwbjr",
    "candid": 1526224545015015016,
    "candidate": {
        "jd": 2459249.7,
        "fid": 1,
        "magpsf": 18.2,
        "sigmapsf": 0.05,
        "drb": 0.99,
        "programid": 1,
        "nonsense": "unused",
    },
    "prv_candidates": [{"jd": 2459248.7}, {"jd": 2459247.7}],
    "cutoutScience": {"stampData": "...."},
}


def test_an_alert_is_trimmed_to_its_photometry_and_vetting_fields():
    _, content = run_tool(
        "get_broker_alerts", {"broker_id": 2, "object_id": "ZTF21aagwbjr"}, [ALERT]
    )
    (row,) = content
    assert row["objectId"] == "ZTF21aagwbjr"
    assert row["magpsf"] == 18.2 and row["drb"] == 0.99
    # the heavy parts do not travel, and the history is reported as a count
    assert "cutoutScience" not in row and "prv_candidates" not in row
    assert row["n_prv_candidates"] == 2
    assert "nonsense" not in row


def test_full_returns_the_whole_packet():
    _, content = run_tool(
        "get_broker_alerts",
        {"broker_id": 2, "object_id": "ZTF21aagwbjr", "full": True},
        [ALERT],
    )
    assert content == [ALERT]


def test_object_id_reaches_the_broker_as_objectId():
    calls, _ = run_tool(
        "get_broker_alerts", {"broker_id": 2, "object_id": "ZTF21aagwbjr"}, []
    )
    (method, path, query, _body) = calls[0]
    assert (method, path) == ("GET", "/api/brokers/2/alerts")
    assert query["objectId"] == "ZTF21aagwbjr"


def test_a_time_bounded_positional_search_passes_its_window():
    calls, _ = run_tool(
        "get_broker_alerts",
        {
            "broker_id": 2,
            "ra": 250.3,
            "dec": 57.1,
            "radius": 5,
            "jd_start": 2459080.0,
            "jd_end": 2459090.0,
        },
        [],
    )
    _, _, query, _ = calls[0]
    assert query["jd_start"] == 2459080.0 and query["jd_end"] == 2459090.0


def test_one_alert_is_fetched_by_candid():
    calls, _ = run_tool("get_broker_alerts", {"broker_id": 2, "candid": "12345"}, ALERT)
    (method, path, query, _) = calls[0]
    assert (method, path) == ("GET", "/api/brokers/2/alerts")
    assert query == {"candid": "12345"}


def test_a_search_with_nothing_to_search_on_is_refused():
    with pytest.raises(ToolError):
        run_tool("get_broker_alerts", {"broker_id": 2})


def test_skymap_search_passes_dateobs_and_credible_level():
    lsst_alert = {
        "objectId": "171396288913342552",
        "candidate": {
            "candid": 999001,
            "ra": 61.7,
            "dec": -48.4,
            "jd": 2461401.6,
            "band": "i",
            "psfFlux": 1285.3,
            "psfFluxErr": 217.5,
        },
        "prv_candidates": [{"jd": 2461401.6}],
    }
    calls, content = run_tool(
        "get_broker_alerts",
        {
            "broker_id": 2,
            "dateobs": "2026-12-26T12:00:00",
            "credible_level": 0.9,
            "survey": "LSST",
        },
        [lsst_alert],
    )
    (method, path, query, _) = calls[0]
    assert (method, path) == ("GET", "/api/brokers/2/alerts")
    assert query == {
        "dateobs": "2026-12-26T12:00:00",
        "credible_level": 0.9,
        "survey": "LSST",
    }
    (row,) = content
    assert row["objectId"] == "171396288913342552"
    assert row["psfFlux"] == 1285.3
    assert row["psfFluxErr"] == 217.5


def test_positions_go_to_the_broker_in_one_post_and_come_back_trimmed():
    positions = [
        {"name": "3C273", "ra": 187.27791, "dec": 2.05239},
        {"name": "quiet", "ra": 10.0, "dec": -5.0},
    ]
    calls, content = run_tool(
        "get_broker_alerts_at_positions",
        {"broker_id": 1, "positions": positions, "radius": 2, "jd_start": 2460000.0},
        {"3C273": [ALERT], "quiet": []},
    )
    (method, path, query, body) = calls[0]
    assert (method, path, query) == ("POST", "/api/brokers/1/alerts", None)
    assert body == {"positions": positions, "radius": 2, "jd_start": 2460000.0}
    assert content["quiet"] == []
    (row,) = content["3C273"]
    assert row["magpsf"] == 18.2 and "cutoutScience" not in row


def test_alert_photometry_falls_back_to_the_default_broker():
    calls, _ = run_tool("get_broker_alert_photometry", {"object_id": "ZTF20abwysqy"})
    assert calls[0][1] == "/api/brokers/photometry/ZTF20abwysqy"
    calls, _ = run_tool(
        "get_broker_alert_photometry", {"object_id": "ZTF20abwysqy", "broker_id": 2}
    )
    assert calls[0][1] == "/api/brokers/2/alerts/ZTF20abwysqy/photometry"


def test_the_starting_pipeline_is_accepted_by_the_filter_preview():
    _, content = run_tool("get_counterpart_search_defaults", {})
    pipeline = content["pipeline"]
    assert isinstance(pipeline, list) and pipeline
    assert all(isinstance(stage, dict) for stage in pipeline)
    # run_broker_filter's own schema has to accept it unchanged
    TOOLS["run_broker_filter"]["validator"].validate(
        {"broker_id": 2, "pipeline": pipeline}
    )


def test_editing_the_starting_pipeline_leaves_the_service_cuts_alone():
    from skyportal.utils.gcn_crossmatch import ZTF_QUALITY_CUTS

    _, content = run_tool("get_counterpart_search_defaults", {})
    content["pipeline"][0]["$match"]["candidate.drb"] = {"$gt": 0.999}
    assert ZTF_QUALITY_CUTS[0]["$match"]["candidate.drb"] == {"$gt": 0.5}


def test_the_suggested_window_matches_the_crossmatch_service():
    from skyportal.utils.gcn_crossmatch import DEFAULTS

    _, content = run_tool("get_counterpart_search_defaults", {})
    suggested = content["suggested"]
    assert suggested["credible_level"] == DEFAULTS["credible_level"]
    assert suggested["days_before_trigger"] == DEFAULTS["delta_t_before"]
    assert suggested["days_after_trigger"] == DEFAULTS["delta_t_after"]
    # a search of the past keeps the alerts nearest the trigger
    assert suggested["sort_order"] == "Ascending"


def test_listing_brokers_never_returns_their_credentials():
    brokers = [
        {
            "id": 2,
            "name": "BOOM",
            "active": True,
            "surveys": ["ZTF"],
            "altdata": {"kafka": {"password": "hunter2"}},
            "capabilities": {"query_alerts": True, "create_filter": False},
        }
    ]
    _, content = run_tool("list_brokers", {}, brokers)
    assert content == [
        {
            "id": 2,
            "name": "BOOM",
            "active": True,
            "url": "/brokers/2",
            "surveys": ["ZTF"],
            "supports": ["query_alerts"],
        }
    ]
    assert "hunter2" not in json.dumps(content)


def test_a_julian_date_is_converted_rather_than_reasoned_about():
    # A JD day begins at noon UTC, so the integer part is not the calendar
    # date. Asked what JD 2461310.0261 was, the assistant answered the 25th;
    # it is the 26th, at 12:37 UTC.
    result = asyncio.run(TOOLS["convert_time"]["fn"](None, {"jd": 2461310.0261}))
    assert result["iso"] == "2026-09-26T12:37:35Z"
    assert result["mjd"] == 61309.5261
    assert result["day_of_week"] == "Saturday"


def test_the_calendar_date_turns_over_at_half_a_julian_day():
    # The .5 boundary: same integer part, next calendar day, midnight not noon.
    fn = TOOLS["convert_time"]["fn"]
    before = asyncio.run(fn(None, {"jd": 2461310.25}))
    after = asyncio.run(fn(None, {"jd": 2461310.5}))
    assert before["iso"] == "2026-09-26T18:00:00Z"
    assert after["iso"] == "2026-09-27T00:00:00Z"
    assert after["day_of_week"] == "Sunday"


def test_the_utc_field_spells_out_the_moment_to_quote():
    fn = TOOLS["convert_time"]["fn"]
    assert asyncio.run(fn(None, {"jd": 2461310.5}))["utc"] == (
        "2026-09-27 00:00:00 UTC (Sunday)"
    )
    assert asyncio.run(fn(None, {"jd": 2461310.0261}))["utc"] == (
        "2026-09-26 12:37:35 UTC (Saturday)"
    )


def test_every_time_format_reaches_the_same_moment():
    fn = TOOLS["convert_time"]["fn"]
    by_jd = asyncio.run(fn(None, {"jd": 2461310.0261}))
    by_mjd = asyncio.run(fn(None, {"mjd": 61309.5261}))
    by_iso = asyncio.run(fn(None, {"iso": "2026-09-26T12:37:35"}))
    assert by_jd == by_mjd == by_iso


def test_converting_needs_exactly_one_time():
    fn = TOOLS["convert_time"]["fn"]
    with pytest.raises(ToolError):
        asyncio.run(fn(None, {}))
    with pytest.raises(ToolError):
        asyncio.run(fn(None, {"jd": 2461310.0, "mjd": 61309.5}))
    with pytest.raises(ToolError):
        asyncio.run(fn(None, {"iso": "not a time"}))


def test_a_count_carries_the_window_it_was_taken_over():
    # The span is the one thing the count does not show. The same filter read
    # 80 over thirty days and 1 over two; the difference was attributed to a
    # threshold that changed in between, and the rate was 81/2 nights rather
    # than 81/30.
    from skyportal.handlers.mcp import _with_window

    wide = _with_window({"count": 80}, 2461281.2, 2461311.2)
    assert wide["window"]["nights"] == 30.0
    assert wide["window"]["count_per_night"] == 2.67
    assert wide["window"]["start"] == "2026-08-28T16:48:00Z"

    narrow = _with_window({"count": 1}, 2461309.0, 2461311.0143)
    assert narrow["window"]["nights"] == 2.014
    assert narrow["window"]["count_per_night"] == 0.5


def test_a_result_without_a_window_is_left_alone():
    from skyportal.handlers.mcp import _with_window

    assert _with_window({"count": 3}, None, None) == {"count": 3}
    # Sorted previews return rows rather than a count; nothing to divide.
    assert "count_per_night" not in _with_window({"results": []}, 1.0, 2.0)["window"]


def test_mcp_get_gcn_circulars_of_one_event(gcn_GW190814, view_only_token):
    circular_id = 2_000_000_000 + uuid.uuid4().int % 1_000_000
    DBSession().execute(
        sa.update(GcnEvent)
        .where(GcnEvent.id == gcn_GW190814.id)
        .values(circulars={str(circular_id): "LIGO/Virgo S190814bv: Identification"})
    )
    DBSession().commit()

    dateobs = gcn_GW190814.dateobs.isoformat()
    status, data = _call("get_gcn_circulars", {"dateobs": dateobs}, view_only_token)
    assert status == 200, data
    assert [c["circular_id"] for c in data["result"]["structuredContent"]] == [
        circular_id
    ]

    status, data = _call(
        "get_gcn_circulars", {"dateobs": "2001-01-01T00:00:00"}, view_only_token
    )
    assert status == 200, data
    assert data["result"]["structuredContent"] == []


def test_mcp_get_gcn_circular_reads_the_stored_text(gcn_GW190814, view_only_token):
    from skyportal.models import GcnCircular

    circular_id = 2_000_000_000 + uuid.uuid4().int % 1_000_000
    DBSession().add(
        GcnCircular(
            circular_id=circular_id,
            dateobs=gcn_GW190814.dateobs,
            event_id="LIGO/Virgo S190814bv",
            subject="LIGO/Virgo S190814bv: Optical upper limits",
            body="We observed the localization of S190814bv.",
        )
    )
    DBSession().commit()

    status, data = _call(
        "get_gcn_circular", {"circular_id": circular_id}, view_only_token
    )
    assert status == 200, data
    circular = data["result"]["structuredContent"]
    assert circular["body"] == "We observed the localization of S190814bv."
    assert circular["dateobs"].startswith("2019-08-14")

    status, data = _call(
        "get_gcn_circular", {"circular_id": circular_id + 1}, view_only_token
    )
    assert status == 200, data
    assert data["result"]["isError"] is True
    assert "not stored in SkyPortal" in data["result"]["content"][0]["text"]


def test_mcp_names_the_richer_record_and_checks_drafts_against_it(
    public_group, ztf_camera, upload_data_token, comment_token, view_only_token
):
    ra, dec = 100 + uuid.uuid4().int % 100_000 / 1000, 20.0
    sparse_id = f"tns{uuid.uuid4().hex[:10]}"
    rich_id = f"ZTF{uuid.uuid4().hex[:10]}"
    for obj_id, offset in ((sparse_id, 0.0), (rich_id, 0.3 / 3600)):
        status, data = api(
            "POST",
            "sources",
            data={
                "id": obj_id,
                "ra": ra,
                "dec": dec + offset,
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200, data
    status, data = api(
        "POST",
        f"sources/{rich_id}/comments",
        data={"text": "Afterglow of GRB 251205A, GCN 43020."},
        token=comment_token,
    )
    assert status == 200, data
    # Forced photometry detects it a day before the first alert does.
    for mjd, filt, mag, origin in (
        (59000.0, "ztfr", 19.9, "fp"),
        (59001.0, "ztfg", 19.5, None),
    ):
        status, data = api(
            "POST",
            "photometry",
            data={
                "obj_id": rich_id,
                "instrument_id": ztf_camera.id,
                "mjd": mjd,
                "filter": filt,
                "mag": mag,
                "magerr": 0.1,
                "limiting_mag": 21.0,
                "magsys": "ab",
                "origin": origin,
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200, data

    status, data = _call("get_sources", {"obj_id": sparse_id}, view_only_token)
    assert status == 200, data
    source = data["result"]["structuredContent"]
    [record] = source["colocated_records"]
    assert record["obj_id"] == rich_id
    assert record["is_richer"] is True
    assert (record["n_comments"], record["n_photometry"]) == (1, 2)
    assert source["colocated_note"].startswith(f'{rich_id}, 0.3" away')

    status, data = _call(
        "check_publication_draft",
        {
            "obj_id": sparse_id,
            "title": "GRB 251205A: ZTF counterpart",
            "text": "No redshift, classification or comment is recorded.",
        },
        view_only_token,
    )
    assert status == 200, data
    claims = [f["claim"] for f in data["result"]["structuredContent"]["findings"]]
    assert any(rich_id in claim for claim in claims), claims

    status, data = _call(
        "check_publication_draft",
        {
            "obj_id": rich_id,
            "title": "GRB 251205A: ZTF counterpart",
            "text": "Its first alert detection was r = 19.9.",
        },
        view_only_token,
    )
    assert status == 200, data
    check = data["result"]["structuredContent"]
    assert "First detection called an alert detection" in [
        f["claim"] for f in check["findings"]
    ]
    assert "(forced photometry, not an alert)" in check["facts_text"]


def test_mcp_get_permissions(view_only_token, super_admin_token):
    is_err, text, res = call_tool("get_permissions", {}, view_only_token)
    assert not is_err, text
    data = res["structuredContent"]
    assert data["is_system_admin"] is False
    assert data["token_permissions"] == []
    assert "Manage allocations" not in data["effective_permissions"]
    assert "Manage allocations" in data["all_acls"]
    assert "Super admin" in data["all_roles"]
    assert "Manage allocations" in data["all_roles"]["Super admin"]
    assert view_only_token not in text

    is_err, text, res = call_tool("get_permissions", {}, super_admin_token)
    assert not is_err, text
    admin_data = res["structuredContent"]
    assert admin_data["is_system_admin"] is True
    assert "System admin" in admin_data["effective_permissions"]
    assert "System admin" in admin_data["token_permissions"]
    assert super_admin_token not in text
