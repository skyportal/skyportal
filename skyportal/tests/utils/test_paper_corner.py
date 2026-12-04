import json
from unittest.mock import Mock

import pytest
import requests

from skyportal.utils.paper_corner import (
    ADSClient,
    ADSRequestLimit,
    ValencyBondClient,
    ValencyRequestLimit,
    collect_papers,
    paper_corner_enabled,
    search_valency_papers,
    valency_search_enabled,
)


def ads_page(docs, total=None, status=200, headers=None):
    response = Mock(status_code=status, headers=headers or {})
    response.json.return_value = {
        "response": {"docs": docs, "numFound": len(docs) if total is None else total}
    }
    return response


def mock_ads(monkeypatch, *pages):
    get = Mock(side_effect=pages)
    monkeypatch.setattr(requests, "get", get)
    return get


def test_ads_checks_exact_designation_and_accepts_tns_name_spacing(monkeypatch):
    get = mock_ads(
        monkeypatch,
        ads_page(
            [
                {
                    "bibcode": "exact",
                    "title": ["Light curves"],
                    "abstract": "SN 2023ixf.",
                },
                {"bibcode": "prior", "title": ["AT 2023ixf: First impressions"]},
                {"bibcode": "prefix", "title": ["SN 2023ixff"]},
                {"bibcode": "suffix", "title": ["XSN2023ixf"]},
            ]
        ),
    )

    results = ADSClient("token", 1).search(["SN2023ixf"])["SN2023ixf"]

    assert [result["bibcode"] for result in results] == ["exact", "prior"]
    assert 'abs:"SN 2023ixf"' in get.call_args.kwargs["params"]["q"]
    assert [result["designations"] for result in results] == [
        ["SN 2023ixf"],
        ["AT 2023ixf"],
    ]


def test_deduplication_preserves_first_date_and_all_matches(monkeypatch):
    journal = {
        "bibcode": "2026ApJ...999..123E",
        "alternate_bibcode": ["2025arXiv250812345E"],
        "identifier": ["arXiv:2508.12345v2"],
        "title": ["A study of AT2025abc"],
        "abstract": "Observations of ZTF25aabcxyz and AT2025abc.",
        "first_author": "Example, A.",
        "pubdate": "2026-02-00",
    }
    preprint = {
        "bibcode": "2025arXiv250812345E",
        "identifier": ["arXiv:2508.12345"],
        "title": ["Preprint on ZTF25aabcxyz"],
        "pubdate": "2025-08-21",
    }
    recent = {
        "bibcode": "2026ApJ...999..456F",
        "title": ["New observations of AT2025abc"],
        "pubdate": "2026-01-00",
    }
    get = mock_ads(monkeypatch, ads_page([journal, preprint, recent]))
    results = ADSClient("token", 1).search(["AT2025abc", "ZTF25aabcxyz"])
    matches = [("a", match) for match in results["AT2025abc"]] + [
        ("b", match) for match in results["ZTF25aabcxyz"]
    ]
    get.assert_called_once()
    query = get.call_args.kwargs["params"]["q"]
    assert 'abs:"AT 2025abc"' in query
    assert 'abs:"ZTF25aabcxyz"' in query

    papers = collect_papers(matches, 5)

    assert [paper["bibcode"] for paper in papers] == [
        recent["bibcode"],
        journal["bibcode"],
    ]
    assert papers[1] == {
        "bibcode": journal["bibcode"],
        "first_author": "Example, A.",
        "arxiv_id": "2508.12345",
        "title": journal["title"][0],
        "date": "2025-08-21",
        "sources": [
            {"id": "a", "designations": ["AT 2025abc"]},
            {"id": "b", "designations": ["ZTF25aabcxyz"]},
        ],
    }
    assert collect_papers(matches, 1) == papers[:1]


def test_ads_paginates_and_keeps_matches_with_their_sources(monkeypatch):
    first = {"bibcode": "a", "title": ["SN 2023ixf"]}
    second = {"bibcode": "b", "title": ["A study of AT 2025abc"]}
    get = mock_ads(monkeypatch, ads_page([first], 2), ads_page([second], 2))
    ads = ADSClient("token", 2)

    results = ads.search(["SN2023ixf", "AT2025abc", "AT2025xyz"])

    assert [call.kwargs["params"]["start"] for call in get.call_args_list] == [0, 1]
    assert [record["bibcode"] for record in results["SN2023ixf"]] == ["a"]
    assert [record["bibcode"] for record in results["AT2025abc"]] == ["b"]
    assert results["AT2025xyz"] == []
    assert ads.remaining == 0


def test_ads_respects_refresh_budget_between_pages(monkeypatch):
    first = {"bibcode": "a", "title": ["SN 2023ixf"]}
    get = mock_ads(monkeypatch, ads_page([first], 2))

    with pytest.raises(ADSRequestLimit):
        ADSClient("token", 1).search(["SN2023ixf", "AT2025abc"])
    get.assert_called_once()


@pytest.mark.parametrize("status", [200, 429])
def test_ads_respects_provider_quota_and_reset(monkeypatch, status):
    get = mock_ads(
        monkeypatch,
        ads_page(
            [],
            status=status,
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1795392000"},
        ),
    )
    ads = ADSClient("token", 10)
    if status == 200:
        assert ads.search(["SN2023ixf"]) == {"SN2023ixf": []}
    with pytest.raises(ADSRequestLimit):
        ads.search(["AT2025abc"])
    assert ads.resume_at == 1795392000
    get.assert_called_once()


def test_ads_errors_are_distinct_from_empty_results(monkeypatch):
    response = ads_page([], status=503)
    response.raise_for_status.side_effect = requests.HTTPError
    mock_ads(monkeypatch, ads_page([]), response)
    ads = ADSClient("token", 2)

    assert ads.search(["SN2023ixf"]) == {"SN2023ixf": []}
    with pytest.raises(requests.HTTPError):
        ads.search(["SN2023ixf"])


def test_ads_read_timeout_consumes_one_request_without_retrying(monkeypatch):
    get = Mock(side_effect=requests.ReadTimeout)
    monkeypatch.setattr(requests, "get", get)
    ads = ADSClient("token", 2)

    with pytest.raises(requests.ReadTimeout):
        ads.search(["SN2023ixf", "AT2025abc"])

    get.assert_called_once()
    assert get.call_args.kwargs["timeout"] == (5, 60)
    assert get.call_args.kwargs["params"]["rows"] == 500
    assert ads.remaining == 1


def _mcp_json_response(payload, status=200, headers=None):
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    resp = Mock(status_code=status, headers=hdrs, text=json.dumps(payload))
    resp.json.return_value = payload
    return resp


def _mcp_sse_response(payload, status=200, headers=None):
    hdrs = {"Content-Type": "text/event-stream", **(headers or {})}
    body = f"event: message\ndata: {json.dumps(payload)}\n\n"
    resp = Mock(status_code=status, headers=hdrs, text=body)
    return resp


def test_paper_corner_enabled_accepts_ads_or_valency():
    assert paper_corner_enabled({}) is False
    assert paper_corner_enabled({"paper_corner.ads_token": "ads"}) is True
    assert paper_corner_enabled({"paper_corner.valency_token": "val"}) is True
    assert (
        paper_corner_enabled(
            {"paper_corner.ads_token": "ads", "paper_corner.valency_token": "val"}
        )
        is True
    )


def test_valency_bond_mcp_batch_search_and_hub_work_matching(monkeypatch):
    init_resp = _mcp_json_response(
        {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-11-25"}},
        headers={"Mcp-Session-Id": "sess-42"},
    )
    notif_resp = Mock(status_code=202, headers={}, text="")
    tools_resp = _mcp_json_response(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {
                "tools": [
                    {
                        "name": "search_by_abstract_batch",
                        "inputSchema": {
                            "properties": {
                                "queries": {"type": "array"},
                                "limit": {"type": "integer"},
                            }
                        },
                    }
                ]
            },
        }
    )
    search_resp = _mcp_json_response(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "papers": [
                                    {
                                        "id": "vlnc:W_v57sv5av_v1",
                                        "title": "Public GCN-style Analysis of AT 2026xyz",
                                        "abstract": "Early photometry of AT 2026xyz.",
                                        "authors": [{"name": "Coughlin, M."}],
                                        "published_date": "2026-11-28",
                                    },
                                    {
                                        "id": "arXiv:2611.12345v1",
                                        "title": "Unrelated object AT 2026xyzz",
                                        "abstract": "Should not match boundary.",
                                        "authors": ["Other, A."],
                                        "published_date": "2026-11-27",
                                    },
                                ]
                            }
                        ),
                    }
                ]
            },
        }
    )

    post = Mock(side_effect=[init_resp, notif_resp, tools_resp, search_resp])
    monkeypatch.setattr(requests, "post", post)

    client = ValencyBondClient("val-token", max_requests=5)
    results = client.search(["AT2026xyz"])["AT2026xyz"]

    assert len(results) == 1
    assert results[0]["valency_id"] == "W_v57sv5av"
    assert results[0]["valency_url"] == "https://hub.valency.io/works/W_v57sv5av"
    assert results[0]["bibcode"] is None
    assert results[0]["first_author"] == "Coughlin, M."
    assert results[0]["designations"] == ["AT 2026xyz"]
    assert client.remaining == 4

    # Verify protocol version and session ID headers are forwarded after initialize.
    call_headers = post.call_args_list[-1].kwargs["headers"]
    assert call_headers["Authorization"] == "Bearer val-token"
    assert call_headers["MCP-Protocol-Version"] == "2025-11-25"
    assert call_headers["Mcp-Session-Id"] == "sess-42"


def test_valency_bond_mcp_sse_and_single_tool_fallback(monkeypatch):
    init_resp = _mcp_sse_response(
        {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-11-25"}}
    )
    notif_resp = Mock(status_code=202, headers={}, text="")
    tools_resp = _mcp_sse_response(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {
                "tools": [
                    {
                        "name": "search_by_abstract",
                        "inputSchema": {"properties": {"query": {"type": "string"}}},
                    }
                ]
            },
        }
    )
    hit_resp = _mcp_sse_response(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "result": {
                "structuredContent": {
                    "results": [
                        {
                            "arxiv_id": "2508.12345",
                            "title": "Valency-indexed preprint on AT 2025abc",
                            "abstract": "Follow-up of AT 2025abc.",
                            "first_author": "Example, A.",
                            "published_date": "2025-08-21",
                        }
                    ]
                }
            },
        }
    )
    empty_resp = _mcp_sse_response(
        {"jsonrpc": "2.0", "id": 4, "result": {"structuredContent": {"results": []}}}
    )
    post = Mock(
        side_effect=[
            init_resp,
            notif_resp,
            tools_resp,
            hit_resp,
            empty_resp,
            empty_resp,
        ]
    )
    monkeypatch.setattr(requests, "post", post)

    results = ValencyBondClient("val-token", max_requests=10).search(["AT2025abc"])[
        "AT2025abc"
    ]
    assert len(results) == 1
    assert results[0]["arxiv_id"] == "2508.12345"


def test_valency_bond_respects_rate_limit(monkeypatch):
    init_resp = _mcp_json_response(
        {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-11-25"}}
    )
    notif_resp = Mock(status_code=202, headers={}, text="")
    tools_resp = _mcp_json_response(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {
                "tools": [{"name": "search_by_abstract_batch", "inputSchema": {}}]
            },
        }
    )
    limited = Mock(
        status_code=429,
        headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1795392000"},
        text="",
    )
    monkeypatch.setattr(
        requests, "post", Mock(side_effect=[init_resp, notif_resp, tools_resp, limited])
    )

    client = ValencyBondClient("val-token", max_requests=5)
    with pytest.raises(ValencyRequestLimit):
        client.search(["AT2026xyz"])
    assert client.remaining == 0
    assert client.resume_at == 1795392000


def test_collect_papers_merges_ads_and_valency_and_keeps_hub_only():
    ads_match = {
        "bibcode": "2026ApJ...999..123E",
        "keys": ["ads:2026ApJ...999..123E", "arxiv:2508.12345"],
        "arxiv_id": "2508.12345",
        "title": "A study of AT2025abc",
        "first_author": "Example, A.",
        "date": "2025-08-21",
        "designations": ["AT 2025abc"],
    }
    valency_same_paper = {
        "bibcode": None,
        "keys": ["valency:W_mz5tsfna", "arxiv:2508.12345"],
        "arxiv_id": "2508.12345",
        "valency_id": "W_mz5tsfna",
        "valency_url": "https://hub.valency.io/works/W_mz5tsfna",
        "title": "A study of AT2025abc",
        "first_author": "Example, A.",
        "date": "2025-08-21",
        "designations": ["SN 2025abc"],
    }
    valency_hub_only = {
        "bibcode": None,
        "keys": ["valency:W_v57sv5av"],
        "arxiv_id": None,
        "valency_id": "W_v57sv5av",
        "valency_url": "https://hub.valency.io/works/W_v57sv5av",
        "title": "Public Analysis of AT2026xyz",
        "first_author": "Coughlin, M.",
        "date": "2026-11-28",
        "designations": ["AT 2026xyz"],
    }

    papers = collect_papers(
        [
            ("2025abc", ads_match),
            ("2025abc", valency_same_paper),
            ("2026xyz", valency_hub_only),
        ],
        10,
    )

    assert len(papers) == 2
    # Newest first: native Valency Hub work without ADS bibcode
    assert papers[0]["bibcode"] is None
    assert papers[0]["valency_id"] == "W_v57sv5av"
    assert papers[0]["valency_url"] == "https://hub.valency.io/works/W_v57sv5av"
    # Merged ADS + Valency entry preserves both bibcode and Valency link
    assert papers[1]["bibcode"] == "2026ApJ...999..123E"
    assert papers[1]["arxiv_id"] == "2508.12345"
    assert papers[1]["valency_id"] == "W_mz5tsfna"
    assert papers[1]["sources"] == [
        {"id": "2025abc", "designations": ["AT 2025abc", "SN 2025abc"]}
    ]


def test_valency_bond_tool_error_raises_instead_of_caching_empty(monkeypatch):
    init_resp = _mcp_json_response(
        {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-11-25"}}
    )
    notif_resp = Mock(status_code=202, headers={}, text="")
    tools_resp = _mcp_json_response(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {
                "tools": [{"name": "search_by_abstract_batch", "inputSchema": {}}]
            },
        }
    )
    timeout_resp = _mcp_json_response(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "error": {
                                    "code": "REQUEST_TIMEOUT",
                                    "message": "Query timed out",
                                }
                            }
                        ),
                    }
                ]
            },
        }
    )
    monkeypatch.setattr(
        requests,
        "post",
        Mock(side_effect=[init_resp, notif_resp, tools_resp, timeout_resp]),
    )
    with pytest.raises(RuntimeError, match="REQUEST_TIMEOUT"):
        ValencyBondClient("val-token", max_requests=5).search(["SN2023ixf"])


def test_valency_interactive_semantic_and_keyword_search(monkeypatch):
    assert valency_search_enabled({}) is False
    assert valency_search_enabled({"paper_corner.valency_token": "tok"}) is True

    init_resp = _mcp_json_response(
        {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-11-25"}}
    )
    notif_resp = Mock(status_code=202, headers={}, text="")
    tools_resp = _mcp_json_response(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {
                "tools": [
                    {"name": "list_sources", "inputSchema": {"properties": {}}},
                    {
                        "name": "semantic_search_papers",
                        "inputSchema": {
                            "properties": {
                                "query": {"type": "string"},
                                "limit": {"type": "integer"},
                                "sources": {"type": "array"},
                                "max_authors": {"type": "integer"},
                                "enrich_citations": {"type": "boolean"},
                                "include_abstract": {"type": "boolean"},
                                "hub_works_only": {"type": "boolean"},
                            }
                        },
                    },
                    {
                        "name": "search_by_abstract",
                        "inputSchema": {
                            "properties": {
                                "query": {"type": "string"},
                                "limit": {"type": "integer"},
                                "sources": {"type": "array"},
                                "category": {"type": "string"},
                                "max_authors": {"type": "integer"},
                                "enrich_citations": {"type": "boolean"},
                                "include_abstract": {"type": "boolean"},
                            }
                        },
                    },
                ]
            },
        }
    )
    sources_resp = _mcp_json_response(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "sources": [
                                    {"source": "arxiv", "enabled": True},
                                    {"source": "hub", "enabled": True},
                                ]
                            }
                        ),
                    }
                ]
            },
        }
    )
    semantic_resp = _mcp_json_response(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "papers": [
                                    {
                                        "id": "1710.05843v1",
                                        "title": "Optical emission from a kilonova",
                                        "abstract": "Kilonova ejecta analysis.",
                                        "authors": ["D. Kasen"],
                                        "dates": {
                                            "first_available": {"value": "2017-10-16"}
                                        },
                                    }
                                ]
                            }
                        ),
                    }
                ]
            },
        }
    )
    kw_hub_resp = _mcp_json_response(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "papers": [
                                    {
                                        "id": "W_9cqwebmd_v1",
                                        "title": "GRB Redshift Clustering",
                                        "abstract": "Long-duration GRBs.",
                                        "authors": ["J. S. Bloom"],
                                        "dates": {
                                            "first_available": {"value": "2026-10-02"}
                                        },
                                        "url": "https://hub.valency.io/works/W_9cqwebmd",
                                    }
                                ]
                            }
                        ),
                    }
                ]
            },
        }
    )

    post = Mock(
        side_effect=[
            init_resp,
            notif_resp,
            tools_resp,
            sources_resp,
            semantic_resp,
            kw_hub_resp,
        ]
    )
    monkeypatch.setattr(requests, "post", post)

    cfg = {"paper_corner.valency_token": "tok-interactive"}
    sem_papers = search_valency_papers(
        cfg,
        "kilonova optical emission",
        mode="semantic",
        limit=5,
        include_abstract=True,
    )
    assert len(sem_papers) == 1
    assert sem_papers[0]["arxiv_id"] == "1710.05843"
    assert sem_papers[0]["date"] == "2017-10-16"
    assert sem_papers[0]["abstract"] == "Kilonova ejecta analysis."

    # Second call reuses the cached session (no second initialize handshake)
    hub_papers = search_valency_papers(
        cfg, "GRB", mode="keyword", limit=5, hub_works_only=True
    )
    assert len(hub_papers) == 1
    assert hub_papers[0]["valency_id"] == "W_9cqwebmd"
    assert hub_papers[0]["valency_url"] == "https://hub.valency.io/works/W_9cqwebmd"
    assert post.call_count == 6


def test_collect_papers_date_filtering_and_validation():
    from skyportal.utils.paper_corner import validate_valency_date

    assert validate_valency_date("2025") == "2025"
    assert validate_valency_date("2025-08") == "2025-08"
    assert validate_valency_date("2025-08-15") == "2025-08-15"
    assert validate_valency_date("") is None
    with pytest.raises(ValueError):
        validate_valency_date("2025/08/15")
    with pytest.raises(ValueError):
        validate_valency_date("not-a-date")

    matches = [
        (
            "ZTF22a",
            {
                "keys": ["arxiv:2211.16530"],
                "bibcode": "2022Natur.612..430A",
                "title": "AT2022cmc Jetted TDE",
                "first_author": "Andreoni, I.",
                "date": "2022-11-30",
                "arxiv_id": "2211.16530",
                "designations": ["AT 2022cmc"],
            },
        ),
        (
            "ZTF25b",
            {
                "keys": ["arxiv:2508.00001"],
                "bibcode": "2025ApJ...990....1B",
                "title": "Recent 2025 Transient",
                "first_author": "Bellm, E.",
                "date": "2025-08-12",
                "arxiv_id": "2508.00001",
                "designations": ["AT 2025xyz"],
            },
        ),
    ]
    recent = collect_papers(matches, 10, start_date="2024", end_date="2025-12")
    assert [p["arxiv_id"] for p in recent] == ["2508.00001"]

    older = collect_papers(matches, 10, end_date="2023-12-31")
    assert [p["arxiv_id"] for p in older] == ["2211.16530"]


def test_valency_filters_author_date_similar_and_citing(monkeypatch):
    from skyportal.utils.paper_corner import (
        find_similar_valency_papers,
        get_citing_valency_papers,
    )

    init_resp = _mcp_json_response(
        {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-11-25"}}
    )
    notif_resp = Mock(status_code=202, headers={}, text="")
    common_props = {
        "query": {"type": "string"},
        "author": {"type": "string"},
        "category": {"type": "string"},
        "start_date": {"type": "string"},
        "end_date": {"type": "string"},
        "sort_by": {"type": "string"},
        "limit": {"type": "integer"},
        "sources": {"type": "array"},
        "max_authors": {"type": "integer"},
        "enrich_citations": {"type": "boolean"},
        "include_abstract": {"type": "boolean"},
        "hub_works_only": {"type": "boolean"},
        "paper_id": {"type": "string"},
    }
    tools_resp = _mcp_json_response(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {
                "tools": [
                    {"name": "list_sources", "inputSchema": {"properties": {}}},
                    {
                        "name": "semantic_search_papers",
                        "inputSchema": {"properties": common_props},
                    },
                    {
                        "name": "search_by_title",
                        "inputSchema": {"properties": common_props},
                    },
                    {
                        "name": "search_by_author",
                        "inputSchema": {"properties": common_props},
                    },
                    {
                        "name": "filter_by_date_range",
                        "inputSchema": {"properties": common_props},
                    },
                    {
                        "name": "find_similar_papers",
                        "inputSchema": {"properties": common_props},
                    },
                    {
                        "name": "get_citing_papers",
                        "inputSchema": {"properties": common_props},
                    },
                ]
            },
        }
    )
    sources_resp = _mcp_json_response(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "sources": [
                                    {"source": "arxiv", "enabled": True},
                                    {"source": "hub", "enabled": True},
                                ]
                            }
                        ),
                    }
                ]
            },
        }
    )

    def _paper_resp(rpc_id, paper_id, title, citations=42):
        return _mcp_json_response(
            {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {
                                    "papers": [
                                        {
                                            "id": paper_id,
                                            "title": title,
                                            "authors": ["I. Andreoni"],
                                            "citation_count": citations,
                                            "dates": {
                                                "first_available": {
                                                    "value": "2024-05-01"
                                                }
                                            },
                                        }
                                    ]
                                }
                            ),
                        }
                    ]
                },
            }
        )

    post = Mock(
        side_effect=[
            init_resp,
            notif_resp,
            tools_resp,
            sources_resp,
            _paper_resp(4, "2405.00001v1", "Filtered Semantic Paper", citations=88),
            _paper_resp(5, "2405.00002v1", "Author Only Paper", citations=15),
            _paper_resp(6, "2405.00003v1", "Date Range Paper", citations=3),
            _paper_resp(7, "2405.00004v1", "Similar Paper", citations=19),
            _paper_resp(8, "2405.00005v1", "Citing Paper", citations=27),
        ]
    )
    monkeypatch.setattr(requests, "post", post)

    cfg = {"paper_corner.valency_token": "tok-filters-test"}

    # 1. Semantic search with date, author, category, citation sort
    p1 = search_valency_papers(
        cfg,
        "relativistic TDE",
        mode="semantic",
        start_date="2023-01-01",
        end_date="2025",
        author="Andreoni",
        category="astro-ph.HE",
        sort_by="citations",
        limit=5,
    )
    assert p1[0]["citation_count"] == 88
    call1_args = post.call_args_list[4].kwargs["json"]["params"]["arguments"]
    assert call1_args["start_date"] == "2023-01-01"
    assert call1_args["end_date"] == "2025"
    assert call1_args["author"] == "Andreoni"
    assert call1_args["category"] == "astro-ph.HE"
    assert call1_args["sort_by"] == "citations"
    assert call1_args["enrich_citations"] is True

    # 2. Author-only routes to search_by_author
    p2 = search_valency_papers(cfg, "", author="Andreoni", start_date="2024")
    assert p2[0]["arxiv_id"] == "2405.00002"
    assert post.call_args_list[5].kwargs["json"]["params"]["name"] == "search_by_author"

    # 3. Date-only routes to filter_by_date_range
    p3 = search_valency_papers(cfg, "", start_date="2024-05-01", category="astro-ph.HE")
    assert p3[0]["arxiv_id"] == "2405.00003"
    assert (
        post.call_args_list[6].kwargs["json"]["params"]["name"]
        == "filter_by_date_range"
    )

    # 4. find_similar_papers
    p4 = find_similar_valency_papers(
        cfg, "2211.16530", start_date="2023", include_abstract=True
    )
    assert p4[0]["arxiv_id"] == "2405.00004"
    assert (
        post.call_args_list[7].kwargs["json"]["params"]["name"] == "find_similar_papers"
    )

    # 5. get_citing_papers
    p5 = get_citing_valency_papers(cfg, "2211.16530", sort_by="year")
    assert p5[0]["arxiv_id"] == "2405.00005"
    assert (
        post.call_args_list[8].kwargs["json"]["params"]["name"] == "get_citing_papers"
    )
    assert (
        post.call_args_list[8].kwargs["json"]["params"]["arguments"]["sort_by"]
        == "year"
    )
