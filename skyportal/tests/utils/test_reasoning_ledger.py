from datetime import UTC, datetime, timedelta, timezone

from skyportal.utils.reasoning_ledger import (
    GENESIS_HASH,
    canonical_hash,
    check_write_policy,
    compute_step_hash,
    export_prov,
    extract_access_policy,
    merge_policies,
    normalize_dateobs,
    verify_hash_chain,
)


def _make_step(
    trace_id, seq_no, prev_hash, tool_name, input_policy, effective_policy, **extra
):
    args_hash = canonical_hash({"seq": seq_no})
    body = {
        "trace_id": trace_id,
        "seq_no": seq_no,
        "user_id": 7,
        "tool_name": tool_name,
        "is_write": extra.get("is_write", False),
        "ok": extra.get("ok", True),
        "arguments_hash": args_hash,
        "input_policy": input_policy,
        "effective_policy": effective_policy,
    }
    rec_hash = compute_step_hash(prev_hash, body)
    return {
        **body,
        "prev_hash": prev_hash,
        "record_hash": rec_hash,
        "status": extra.get("status", "valid"),
        "stale_reason": extra.get("stale_reason"),
    }


def test_hash_chain_and_tamper_detection():
    p1 = {"group_ids": [10], "stream_ids": [], "embargo_until": None, "sources": []}
    s1 = _make_step("t1", 1, GENESIS_HASH, "get_sources", p1, p1)
    s2 = _make_step("t1", 2, s1["record_hash"], "post_comment", p1, p1, is_write=True)
    assert verify_hash_chain([s1, s2]) is True

    # Tampering with effective policy invalidates the chain.
    tampered = {**s1, "effective_policy": {"group_ids": None, "stream_ids": []}}
    assert verify_hash_chain([tampered, s2]) is False

    # Dropped step (sequence gap) invalidates the chain.
    assert verify_hash_chain([s2]) is False


def test_extract_policy_handles_public_group_and_private_records():
    public_payload = {
        "id": "ZTF26aaaa",
        "ra": 120.1,
        "dec": -20.5,
        "groups": [{"id": 1, "name": "Sitewide Group"}, {"id": 2, "name": "Private"}],
    }
    pol_pub = extract_access_policy(
        "get_sources",
        {"obj_id": "ZTF26aaaa"},
        public_payload,
        public_group_id=1,
        public_group_name="Sitewide Group",
    )
    assert pol_pub["group_ids"] is None
    assert any(
        s["source_type"] == "source" and s["source_id"] == "ZTF26aaaa"
        for s in pol_pub["sources"]
    )

    private_payload = {
        "id": "ZTF26bbbb",
        "ra": 120.2,
        "dec": -20.6,
        "groups": [{"id": 2, "name": "LVK"}, {"id": 3, "name": "JointMOU"}],
        "stream_id": 5,
        "embargo_until": "2027-01-01T00:00:00Z",
    }
    pol_priv = extract_access_policy(
        "get_photometry",
        {"obj_id": "ZTF26bbbb"},
        private_payload,
        public_group_id=1,
        public_group_name="Sitewide Group",
    )
    assert pol_priv["group_ids"] == [2, 3]
    assert pol_priv["stream_ids"] == [5]
    assert pol_priv["embargo_until"] == "2027-01-01T00:00:00Z"


def test_extract_policy_reads_streams_as_the_groups_that_have_them():
    def readers(record, **kwargs):
        return extract_access_policy(
            "get_photometry",
            {},
            record,
            public_group_id=1,
            stream_groups={10: {1, 2}, 20: {2, 3}},
            programid_groups={1: {1, 2}, 2: {2, 3}},
            **kwargs,
        )["group_ids"]

    point = {"mjd": 60000.1, "groups": [], "streams": []}
    shared, public, private = [{"id": 4}], [{"id": 10}], [{"id": 20}]
    assert readers({**point, "streams": private}) == [2, 3]
    assert readers({**point, "streams": private, "groups": shared}) == [2, 3, 4]
    assert readers({**point, "streams": private, "groups": [{"id": 1}]}) is None
    assert readers({**point, "streams": private + public}) is None
    assert readers({**point, "groups": shared}) == [4]
    assert readers(point) == []
    assert readers(
        [{"mjd": 1, "mag": 18}], records=[{**point, "streams": private}]
    ) == [
        2,
        3,
    ]

    assert readers({"candidate": {"programid": 2}}) == [2, 3]
    assert readers({"candidate": {"programid": 1}}) is None

    comment = {"text": "a", "hidden_stream_ids": None, "groups": [{"id": 1}]}
    assert readers({**comment, "stream_ids": None}) is None
    assert readers({**comment, "stream_ids": [10]}) is None
    assert readers({**comment, "stream_ids": [20]}) == [2, 3]
    assert readers({**comment, "stream_ids": [10, 20]}) == [2]
    assert readers(
        {**comment, "stream_ids": [20], "groups": [{"id": 2}, {"id": 4}]}
    ) == [2]


def test_merge_policies_intersects_groups_and_takes_latest_embargo():
    merged = merge_policies(
        [
            {"group_ids": None, "stream_ids": [], "embargo_until": None},
            {
                "group_ids": [2, 3],
                "stream_ids": [5],
                "embargo_until": "2027-01-01T00:00:00Z",
            },
            {
                "group_ids": [3, 4],
                "stream_ids": [6],
                "embargo_until": "2027-06-01T00:00:00Z",
            },
        ],
        public_group_id=1,
    )
    assert merged["group_ids"] == [3]
    assert merged["stream_ids"] == [5, 6]
    assert merged["embargo_until"] == "2027-06-01T00:00:00Z"

    disjoint = merge_policies(
        [
            {"group_ids": [2], "stream_ids": [], "embargo_until": None},
            {"group_ids": [4], "stream_ids": [], "embargo_until": None},
        ],
        public_group_id=1,
    )
    assert disjoint["group_ids"] == []


def test_check_write_policy_enforces_groups_embargo_and_completeness():
    now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    future = (now + timedelta(hours=80)).isoformat().replace("+00:00", "Z")
    past = (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z")

    # Incomplete trace blocks write.
    ok, _, reason = check_write_policy(
        {"group_ids": [2]}, [2], public_group_id=1, trace_incomplete=True, now=now
    )
    assert not ok
    assert "missing or unrecorded" in reason

    # Omitted group_ids narrows automatically to allowed groups.
    ok, groups, reason = check_write_policy(
        {"group_ids": [2, 3]}, None, public_group_id=1, now=now
    )
    assert ok and groups == [2, 3] and reason is None

    # Posting restricted read to Sitewide Group (1) is blocked.
    ok, _, reason = check_write_policy(
        {"group_ids": [2, 3]}, [1, 2], public_group_id=1, now=now
    )
    assert not ok
    assert "[1]" in reason

    # Disjoint intersection blocks automatic sharing.
    ok, _, _ = check_write_policy({"group_ids": []}, [2], public_group_id=1, now=now)
    assert not ok

    # Active 80-hour embargo blocks public group; expires automatically afterward.
    ok, _, reason = check_write_policy(
        {"group_ids": None, "embargo_until": future}, [1], public_group_id=1, now=now
    )
    assert not ok
    assert "embargoed" in reason

    ok, groups, _ = check_write_policy(
        {"group_ids": None, "embargo_until": past}, [1], public_group_id=1, now=now
    )
    assert ok and groups == [1]


def test_normalize_dateobs_and_prov_export():
    assert normalize_dateobs("2026-06-04T20:20:37Z") == "2026-06-04T20:20:37"
    assert normalize_dateobs("2026-06-04 20:20:37") == "2026-06-04T20:20:37"
    assert (
        normalize_dateobs(datetime(2026, 6, 4, 20, 20, 37, tzinfo=UTC))
        == "2026-06-04T20:20:37"
    )

    gcn_pol = extract_access_policy(
        "get_gcn_event",
        {"dateobs": "2026-06-04T20:20:37Z"},
        {
            "dateobs": "2026-06-04T20:20:37",
            "gcn_notices": [{"id": 11}],
            "localizations": [{"localization_name": "bayestar.fits.gz", "id": 5}],
        },
    )
    s1 = _make_step(
        "trace-gcn",
        1,
        GENESIS_HASH,
        "get_gcn_event",
        gcn_pol,
        {"group_ids": None, "stream_ids": [], "embargo_until": None},
        status="stale",
        stale_reason="GCN notice 12 (LVC_UPDATE) received",
    )
    prov = export_prov([s1], artifact_type="comment_on_gcn", artifact_id="99")
    assert prov["hashChainValid"] is True
    assert prov["status"] == "stale"
    assert prov["staleReason"] == "GCN notice 12 (LVC_UPDATE) received"
    assert "sp:artifact/comment_on_gcn/99" in prov["entity"]
    assert "sp:data/gcn_event/2026-06-04T20:20:37" in prov["entity"]
