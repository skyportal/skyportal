"""Pure-Python provenance hash-chaining, policy propagation, and W3C PROV export."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timezone
from typing import Any

GENESIS_HASH = "0" * 64

_EMBARGO_KEYS = ("embargo_until", "proprietary_until", "release_date")

_GROUP_LISTING_TOOLS = {"get_groups", "get_filter_targets", "prepare_source_group_save"}


def canonical_hash(payload: Any) -> str:
    """Return a deterministic SHA-256 hex digest for JSON-serializable data."""
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_step_hash(prev_hash: str | None, record_body: dict[str, Any]) -> str:
    """Chain one step record to the previous record hash."""
    return canonical_hash(
        {"prev_hash": prev_hash or GENESIS_HASH, "record": record_body}
    )


def verify_hash_chain(steps: list[dict[str, Any]]) -> bool:
    """Verify sequential numbering and SHA-256 hash links across a trace."""
    expected_prev = GENESIS_HASH
    for expected_seq, step in enumerate(steps, start=1):
        if step.get("seq_no") != expected_seq:
            return False
        if step.get("prev_hash") != expected_prev:
            return False
        body = {
            "trace_id": step["trace_id"],
            "seq_no": step["seq_no"],
            "user_id": step["user_id"],
            "tool_name": step["tool_name"],
            "is_write": bool(step.get("is_write", False)),
            "ok": bool(step.get("ok", True)),
            "arguments_hash": step["arguments_hash"],
            "input_policy": step["input_policy"],
            "effective_policy": step["effective_policy"],
        }
        expected_hash = compute_step_hash(expected_prev, body)
        if step.get("record_hash") != expected_hash:
            return False
        expected_prev = expected_hash
    return True


def _parse_iso_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return (
            value.astimezone(UTC)
            if value.tzinfo is not None
            else value.replace(tzinfo=UTC)
        )
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _format_iso_dt(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _extract_group_set(
    record: dict[str, Any],
    public_group_id: int | None,
    public_group_name: str | None,
) -> set[int] | None:
    """Return restricting group IDs on one record, or None if public/unscoped."""
    group_ids: set[int] = set()
    has_group_field = False

    groups = record.get("groups")
    if isinstance(groups, list):
        has_group_field = True
        for item in groups:
            if isinstance(item, dict):
                gid = item.get("id")
                gname = item.get("name")
                if (public_group_id is not None and gid == public_group_id) or (
                    public_group_name and gname == public_group_name
                ):
                    return None
                if isinstance(gid, int):
                    group_ids.add(gid)
            elif isinstance(item, int):
                if public_group_id is not None and item == public_group_id:
                    return None
                group_ids.add(item)

    if not has_group_field and isinstance(record.get("group_ids"), list):
        has_group_field = True
        for gid in record["group_ids"]:
            if isinstance(gid, int):
                if public_group_id is not None and gid == public_group_id:
                    return None
                group_ids.add(gid)

    if not has_group_field and isinstance(record.get("group_id"), int):
        has_group_field = True
        gid = record["group_id"]
        if public_group_id is not None and gid == public_group_id:
            return None
        group_ids.add(gid)

    if not has_group_field or not group_ids:
        return None
    return group_ids


def _extract_stream_ids(record: dict[str, Any]) -> set[int]:
    stream_ids: set[int] = set()
    if isinstance(record.get("stream_id"), int):
        stream_ids.add(record["stream_id"])
    for key in ("stream_ids", "streams"):
        items = record.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, int):
                    stream_ids.add(item)
                elif isinstance(item, dict) and isinstance(item.get("id"), int):
                    stream_ids.add(item["id"])
    return stream_ids


def _extract_readers(
    record: dict[str, Any],
    public_group_id: int | None,
    public_group_name: str | None,
    stream_groups: dict[int, set[int]],
    programid_groups: dict[int, set[int]],
) -> set[int] | None:
    """Return the groups whose members can read one record, or None if public."""
    readers = _extract_group_set(record, public_group_id, public_group_name)
    stream_ids = _extract_stream_ids(record)
    programid = record.get("programid")
    if isinstance(programid, int) and programid > 1:
        readers = programid_groups.get(programid, set())
    elif "mjd" in record and "streams" in record:
        # Any one of a point's groups or streams is enough to read it.
        if readers is None and record.get("groups"):
            return None
        readers = (readers or set()).union(
            *(stream_groups.get(sid, set()) for sid in stream_ids)
        )
    elif "hidden_stream_ids" in record and stream_ids:
        # A comment needs all of its streams, on top of one of its groups.
        holders = set.intersection(
            *(stream_groups.get(sid, set()) for sid in stream_ids)
        )
        if public_group_id not in holders:
            readers = holders if readers is None else readers & holders
    if readers is not None and public_group_id in readers:
        return None
    return readers


def normalize_dateobs(value: Any) -> str:
    """Normalize a GCN event dateobs value so API, MCP, and DB lookups match."""
    dt = _parse_iso_dt(value)
    if dt is not None:
        return dt.replace(tzinfo=None, microsecond=0).isoformat()
    return str(value).strip().rstrip("Z").replace(" ", "T")


def _record_sources(
    tool_name: str, arguments: dict[str, Any], payload: Any
) -> list[dict[str, str | None]]:
    """Extract normalized upstream dependency identifiers for change alerts."""
    seen: set[tuple[str, str]] = set()
    sources: list[dict[str, str | None]] = []

    def add(source_type: str, source_id: Any, version: Any = None) -> None:
        if source_id is None or str(source_id).strip() == "":
            return
        sid = (
            normalize_dateobs(source_id)
            if source_type == "gcn_event"
            else str(source_id).strip()
        )
        key = (source_type, sid)
        if key in seen:
            return
        seen.add(key)
        sources.append(
            {
                "source_type": source_type,
                "source_id": sid,
                "source_version": str(version) if version is not None else None,
            }
        )

    def walk(node: Any, depth: int = 0) -> None:
        if depth > 4:
            return
        if isinstance(node, list):
            for item in node[:100]:
                walk(item, depth + 1)
            return
        if not isinstance(node, dict):
            return

        if "dateobs" in node and (
            "localizations" in node
            or "gcn_notices" in node
            or "gcn" in tool_name
            or "localization" in tool_name
        ):
            notices = node.get("gcn_notices")
            version = None
            if isinstance(notices, list) and notices:
                notice_ids = [
                    n.get("id")
                    for n in notices
                    if isinstance(n, dict) and n.get("id") is not None
                ]
                if notice_ids:
                    version = f"notice:{max(notice_ids)}"
            add("gcn_event", node["dateobs"], version)

        if "localization_name" in node and node.get("dateobs"):
            add(
                "localization",
                f"{node['dateobs']}:{node['localization_name']}",
                node.get("id") or node.get("modified"),
            )

        if "obj_id" in node and ("mjd" in node or "flux" in node or "mag" in node):
            add(
                "source", node["obj_id"], node.get("modified") or node.get("created_at")
            )
        elif (
            "id" in node
            and "ra" in node
            and "dec" in node
            and isinstance(node["id"], str)
        ):
            add("source", node["id"], node.get("modified"))

        for child_key in (
            "sources",
            "photometry",
            "spectra",
            "localizations",
            "events",
            "comments",
            "data",
        ):
            if child_key in node:
                walk(node[child_key], depth + 1)

    walk(payload)
    if isinstance(arguments, dict):
        if arguments.get("dateobs"):
            add("gcn_event", arguments["dateobs"])
        if arguments.get("obj_id"):
            add("source", arguments["obj_id"])
        if arguments.get("circular_id") is not None:
            add("gcn_circular", arguments["circular_id"])
        if arguments.get("spectrum_id") is not None:
            add("spectrum", arguments["spectrum_id"])
    return sources


def extract_access_policy(
    tool_name: str,
    arguments: dict[str, Any],
    payload: Any,
    *,
    public_group_id: int | None = None,
    public_group_name: str | None = None,
    stream_groups: dict[int, set[int]] | None = None,
    programid_groups: dict[int, set[int]] | None = None,
    records: Any = None,
) -> dict[str, Any]:
    """Extract access restrictions and upstream dependencies from one tool call.

    ``records`` is the data the payload was computed from, when the payload itself
    no longer says who can read it.
    """
    restricted_group_sets: list[set[int]] = []
    stream_ids: set[int] = set()
    latest_embargo: datetime | None = None

    def walk(node: Any) -> None:
        nonlocal latest_embargo
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return

        gset = _extract_readers(
            node,
            public_group_id,
            public_group_name,
            stream_groups or {},
            programid_groups or {},
        )
        if gset is not None:
            restricted_group_sets.append(gset)
        stream_ids.update(_extract_stream_ids(node))

        for key in _EMBARGO_KEYS:
            dt = _parse_iso_dt(node.get(key))
            if dt is not None and (latest_embargo is None or dt > latest_embargo):
                latest_embargo = dt

        for val in node.values():
            if isinstance(val, (dict, list)):
                walk(val)

    if tool_name not in _GROUP_LISTING_TOOLS:
        walk(payload if records is None else records)

    merged_groups: list[int] | None = None
    if restricted_group_sets:
        common = set.intersection(*restricted_group_sets)
        merged_groups = sorted(common)

    return {
        "group_ids": merged_groups,
        "stream_ids": sorted(stream_ids),
        "embargo_until": _format_iso_dt(latest_embargo),
        "payload_hash": canonical_hash(payload),
        "sources": _record_sources(tool_name, arguments, payload),
    }


def merge_policies(
    policies: list[dict[str, Any]], *, public_group_id: int | None = None
) -> dict[str, Any]:
    """Combine policies component-wise: intersect readers, union streams, max embargo."""
    effective_groups: set[int] | None = None
    stream_ids: set[int] = set()
    latest_embargo: datetime | None = None

    for policy in policies:
        if not isinstance(policy, dict):
            continue
        raw_groups = policy.get("group_ids")
        if raw_groups is not None:
            gset = {int(g) for g in raw_groups}
            if public_group_id is not None and public_group_id in gset:
                # A record visible to the sitewide public group does not restrict.
                pass
            elif effective_groups is None:
                effective_groups = gset
            else:
                effective_groups = effective_groups & gset

        for sid in policy.get("stream_ids") or []:
            stream_ids.add(int(sid))

        dt = _parse_iso_dt(policy.get("embargo_until"))
        if dt is not None and (latest_embargo is None or dt > latest_embargo):
            latest_embargo = dt

    return {
        "group_ids": sorted(effective_groups) if effective_groups is not None else None,
        "stream_ids": sorted(stream_ids),
        "embargo_until": _format_iso_dt(latest_embargo),
    }


def check_write_policy(
    effective_policy: dict[str, Any] | None,
    requested_group_ids: list[int] | None,
    *,
    public_group_id: int | None = None,
    trace_incomplete: bool = False,
    now: datetime | None = None,
) -> tuple[bool, list[int] | None, str | None]:
    """Validate or narrow target group_ids against propagated input policies.

    Returns ``(allowed, resolved_group_ids, refusal_reason)``.
    """
    if trace_incomplete:
        return (
            False,
            None,
            "Trace has missing or unrecorded steps; refusing broader write.",
        )

    policy = effective_policy or {}
    now_utc = now or datetime.now(UTC)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=UTC)

    embargo_dt = _parse_iso_dt(policy.get("embargo_until"))
    embargo_active = embargo_dt is not None and embargo_dt > now_utc

    allowed_raw = policy.get("group_ids")
    requested = (
        [int(g) for g in requested_group_ids]
        if requested_group_ids is not None
        else None
    )

    if embargo_active and public_group_id is not None:
        if requested is not None and public_group_id in requested:
            return (
                False,
                None,
                f"Output depends on embargoed data (until {_format_iso_dt(embargo_dt)}) "
                "and cannot be posted to the public group.",
            )
        if allowed_raw is None and requested is None:
            return (
                False,
                None,
                f"Output depends on embargoed data (until {_format_iso_dt(embargo_dt)}); "
                "specify restricted group_ids explicitly.",
            )

    if allowed_raw is None:
        return True, requested, None

    allowed_set = {int(g) for g in allowed_raw}
    if not allowed_set:
        return (
            False,
            None,
            "Trace combined inputs with disjoint group access rules; output cannot "
            "be shared automatically.",
        )

    if requested is None or len(requested) == 0:
        return True, sorted(allowed_set), None

    disallowed = sorted(set(requested) - allowed_set)
    if disallowed:
        return (
            False,
            None,
            f"Requested group_ids {disallowed} exceed propagated input policy "
            f"(allowed groups: {sorted(allowed_set)}).",
        )

    return True, sorted(set(requested)), None


def export_prov(
    steps: list[dict[str, Any]],
    *,
    artifact_type: str | None = None,
    artifact_id: str | None = None,
) -> dict[str, Any]:
    """Serialize a reasoning trace as a W3C PROV JSON-LD document."""
    entities: dict[str, dict[str, Any]] = {}
    activities: dict[str, dict[str, Any]] = {}
    used: dict[str, dict[str, Any]] = {}
    was_generated_by: dict[str, dict[str, Any]] = {}
    was_derived_from: dict[str, dict[str, Any]] = {}

    last_step_entity: str | None = None
    effective_policy: dict[str, Any] = {
        "group_ids": None,
        "stream_ids": [],
        "embargo_until": None,
    }
    status = "valid"
    stale_reason = None

    for step in steps:
        seq = step["seq_no"]
        act_id = f"sp:step/{step['trace_id']}/{seq}"
        out_id = f"sp:output/{step['trace_id']}/{seq}"
        activities[act_id] = {
            "prov:type": "sp:AgentToolCall",
            "sp:toolName": step["tool_name"],
            "sp:isWrite": bool(step.get("is_write", False)),
            "sp:ok": bool(step.get("ok", True)),
            "sp:userId": step["user_id"],
            "sp:recordHash": step["record_hash"],
            "sp:prevHash": step["prev_hash"],
        }
        entities[out_id] = {
            "prov:type": "sp:StepOutput",
            "sp:status": step.get("status", "valid"),
            "sp:effectivePolicy": step.get("effective_policy"),
        }
        was_generated_by[f"_:wgb_{seq}"] = {
            "prov:entity": out_id,
            "prov:activity": act_id,
        }
        if last_step_entity is not None:
            was_derived_from[f"_:wdf_chain_{seq}"] = {
                "prov:generatedEntity": out_id,
                "prov:usedEntity": last_step_entity,
            }

        input_policy = step.get("input_policy") or {}
        for idx, src in enumerate(input_policy.get("sources") or []):
            ent_id = f"sp:data/{src['source_type']}/{src['source_id']}"
            entities.setdefault(
                ent_id,
                {
                    "prov:type": f"sp:{src['source_type']}",
                    "sp:sourceId": src["source_id"],
                    "sp:sourceVersion": src.get("source_version"),
                },
            )
            used[f"_:used_{seq}_{idx}"] = {
                "prov:activity": act_id,
                "prov:entity": ent_id,
            }
            was_derived_from[f"_:wdf_{seq}_{idx}"] = {
                "prov:generatedEntity": out_id,
                "prov:usedEntity": ent_id,
            }

        last_step_entity = out_id
        effective_policy = step.get("effective_policy") or effective_policy
        if step.get("status") == "stale":
            status = "stale"
            stale_reason = step.get("stale_reason") or stale_reason
        elif step.get("status") == "incomplete" and status != "stale":
            status = "incomplete"

    if artifact_type and artifact_id and last_step_entity is not None:
        art_ent = f"sp:artifact/{artifact_type}/{artifact_id}"
        entities[art_ent] = {
            "prov:type": f"sp:{artifact_type}",
            "sp:artifactId": str(artifact_id),
            "sp:status": status,
            "sp:staleReason": stale_reason,
            "sp:effectivePolicy": effective_policy,
        }
        was_derived_from["_:wdf_artifact"] = {
            "prov:generatedEntity": art_ent,
            "prov:usedEntity": last_step_entity,
        }

    return {
        "@context": {
            "prov": "http://www.w3.org/ns/prov#",
            "sp": "https://skyportal.io/ns/reasoning-ledger#",
        },
        "traceId": steps[0]["trace_id"] if steps else None,
        "status": status,
        "staleReason": stale_reason,
        "hashChainValid": verify_hash_chain(steps),
        "effectivePolicy": effective_policy,
        "entity": entities,
        "activity": activities,
        "used": used,
        "wasGeneratedBy": was_generated_by,
        "wasDerivedFrom": was_derived_from,
    }
