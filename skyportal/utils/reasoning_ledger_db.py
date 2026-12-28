"""Database helpers for recording agent provenance, enforcing policies, and flagging staleness."""

from __future__ import annotations

from datetime import UTC, datetime, timezone
from typing import Any

import sqlalchemy as sa

from baselayer.app.models import new_async_session
from baselayer.log import make_log

from ..models.assistant import ReasoningDependency, ReasoningStep
from ..models.group import Group
from ..models.group_joins import GroupStream, GroupUser
from ..models.stream import Stream
from .reasoning_ledger import (
    GENESIS_HASH,
    canonical_hash,
    check_write_policy,
    compute_step_hash,
    extract_access_policy,
    merge_policies,
    normalize_dateobs,
    verify_hash_chain,
)

log = make_log("reasoning_ledger")


def _utcnow_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _trace_lock(trace_id: str):
    return sa.select(
        sa.func.pg_advisory_xact_lock(sa.func.hashtextextended(trace_id, 0))
    )


def step_to_dict(step: ReasoningStep) -> dict[str, Any]:
    return {
        "id": step.id,
        "trace_id": step.trace_id,
        "seq_no": step.seq_no,
        "prev_hash": step.prev_hash,
        "record_hash": step.record_hash,
        "user_id": step.user_id,
        "tool_name": step.tool_name,
        "is_write": step.is_write,
        "ok": step.ok,
        "arguments_hash": step.arguments_hash,
        "input_policy": step.input_policy,
        "effective_policy": step.effective_policy,
        "artifact_type": step.artifact_type,
        "artifact_id": step.artifact_id,
        "status": step.status,
        "stale_reason": step.stale_reason,
        "stale_at": step.stale_at.isoformat() if step.stale_at else None,
        "created_at": step.created_at.isoformat() if step.created_at else None,
    }


async def _public_group_id_async(session, public_group_name: str | None) -> int | None:
    if not public_group_name:
        return None
    return await session.scalar(
        sa.select(Group.id).where(Group.name == public_group_name)
    )


def _public_group_id_sync(session, public_group_name: str | None) -> int | None:
    if not public_group_name:
        return None
    return session.scalar(sa.select(Group.id).where(Group.name == public_group_name))


async def check_trace_write_policy_async(
    session,
    trace_id: str | None,
    requested_group_ids: list[int] | None,
    *,
    user_id: int | None,
    public_group_name: str | None = None,
) -> tuple[bool, list[int] | None, str | None]:
    """Check whether a write tool call respects policies of prior steps in the trace."""
    if not trace_id:
        return True, requested_group_ids, None

    steps = (
        await session.scalars(
            sa.select(ReasoningStep)
            .where(ReasoningStep.trace_id == trace_id)
            .order_by(ReasoningStep.seq_no)
        )
    ).all()
    if not steps:
        return True, requested_group_ids, None
    if steps[0].user_id != user_id:
        return False, None, "This trace belongs to another user."

    public_group_id = await _public_group_id_async(session, public_group_name)
    step_dicts = [step_to_dict(s) for s in steps]
    incomplete = (not verify_hash_chain(step_dicts)) or any(
        s.status == "incomplete" for s in steps
    )
    allowed, resolved, refusal = check_write_policy(
        steps[-1].effective_policy,
        requested_group_ids,
        public_group_id=public_group_id,
        trace_incomplete=incomplete,
    )
    if allowed and resolved and not requested_group_ids:
        resolved = sorted(
            await session.scalars(
                sa.select(GroupUser.group_id).where(
                    GroupUser.user_id == user_id, GroupUser.group_id.in_(resolved)
                )
            )
        )
        if not resolved:
            return False, None, "None of your groups can read all the data used."
    return allowed, resolved, refusal


async def record_mcp_step_async(
    session,
    *,
    trace_id: str,
    user_id: int,
    tool_name: str,
    arguments: dict[str, Any],
    payload: Any,
    records: Any = None,
    is_write: bool = False,
    ok: bool = True,
    artifact_type: str | None = None,
    artifact_id: str | None = None,
    public_group_name: str | None = None,
) -> ReasoningStep:
    """Append one hash-chained ReasoningStep and its upstream dependencies."""
    public_group_id = await _public_group_id_async(session, public_group_name)
    stream_groups: dict[int, set[int]] = {}
    programid_groups: dict[int, set[int]] = {}
    for stream_id, altdata, group_id in await session.execute(
        sa.select(Stream.id, Stream.altdata, GroupStream.group_id).join(
            GroupStream, GroupStream.stream_id == Stream.id
        )
    ):
        stream_groups.setdefault(stream_id, set()).add(group_id)
        if str((altdata or {}).get("collection")).startswith("ZTF"):
            for programid in altdata.get("selector") or []:
                programid_groups.setdefault(int(programid), set()).add(group_id)
    input_policy = extract_access_policy(
        tool_name,
        arguments,
        payload,
        public_group_id=public_group_id,
        public_group_name=public_group_name,
        stream_groups=stream_groups,
        programid_groups=programid_groups,
        records=records,
    )

    await session.execute(_trace_lock(trace_id))
    last_step = await session.scalar(
        sa.select(ReasoningStep)
        .where(ReasoningStep.trace_id == trace_id)
        .order_by(ReasoningStep.seq_no.desc())
        .limit(1)
    )
    if last_step is not None and last_step.user_id != user_id:
        raise ValueError(f"trace {trace_id} belongs to another user")
    seq_no = (last_step.seq_no + 1) if last_step is not None else 1
    prev_hash = last_step.record_hash if last_step is not None else GENESIS_HASH

    policies_to_merge = []
    if last_step is not None and isinstance(last_step.effective_policy, dict):
        policies_to_merge.append(last_step.effective_policy)
    policies_to_merge.append(input_policy)
    effective_policy = merge_policies(
        policies_to_merge, public_group_id=public_group_id
    )

    arguments_hash = canonical_hash(arguments)
    record_body = {
        "trace_id": trace_id,
        "seq_no": seq_no,
        "user_id": user_id,
        "tool_name": tool_name,
        "is_write": bool(is_write),
        "ok": bool(ok),
        "arguments_hash": arguments_hash,
        "input_policy": input_policy,
        "effective_policy": effective_policy,
    }
    record_hash = compute_step_hash(prev_hash, record_body)

    step = ReasoningStep(
        trace_id=trace_id,
        seq_no=seq_no,
        prev_hash=prev_hash,
        record_hash=record_hash,
        user_id=user_id,
        tool_name=tool_name,
        is_write=bool(is_write),
        ok=bool(ok),
        arguments_hash=arguments_hash,
        input_policy=input_policy,
        effective_policy=effective_policy,
        artifact_type=artifact_type,
        artifact_id=str(artifact_id) if artifact_id is not None else None,
        status=last_step.status if last_step is not None else "valid",
        stale_reason=last_step.stale_reason if last_step is not None else None,
        stale_at=last_step.stale_at if last_step is not None else None,
    )
    session.add(step)
    await session.flush()

    for src in input_policy.get("sources") or []:
        session.add(
            ReasoningDependency(
                step_id=step.id,
                trace_id=trace_id,
                source_type=src["source_type"],
                source_id=src["source_id"],
                source_version=src.get("source_version"),
            )
        )

    await session.commit()
    return step


async def invalidate_dependents_async(
    source_type: str, source_id: str, reason: str
) -> int:
    """Flag every trace that depends on (source_type, source_id) as stale."""
    if not source_id:
        return 0
    normalized_id = (
        normalize_dateobs(source_id)
        if source_type == "gcn_event"
        else str(source_id).strip()
    )
    # Its own session: an error here must not abort the caller's ingestion.
    try:
        async with new_async_session() as session:
            trace_ids = (
                await session.scalars(
                    sa.select(ReasoningDependency.trace_id)
                    .where(
                        ReasoningDependency.source_type == source_type,
                        ReasoningDependency.source_id == normalized_id,
                    )
                    .distinct()
                )
            ).all()
            if not trace_ids:
                return 0
            result = await session.execute(
                sa.update(ReasoningStep)
                .where(ReasoningStep.trace_id.in_(trace_ids))
                .values(status="stale", stale_reason=reason, stale_at=_utcnow_naive())
            )
            await session.commit()
            return result.rowcount or 0
    except Exception as exc:
        log(f"Failed to flag dependents of {source_type} {normalized_id}: {exc}")
        return 0


async def get_provenance_map_async(
    session, artifact_type: str, artifact_ids: list[str | int]
) -> dict[str, dict[str, Any]]:
    """Batch-fetch provenance status for a list of artifacts in one query."""
    ids = [str(aid) for aid in artifact_ids if aid is not None]
    if not ids:
        return {}
    rows = (
        await session.scalars(
            sa.select(ReasoningStep)
            .where(
                ReasoningStep.artifact_type == artifact_type,
                ReasoningStep.artifact_id.in_(ids),
            )
            .order_by(ReasoningStep.id.desc())
        )
    ).all()
    summary: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.artifact_id in summary:
            continue
        summary[row.artifact_id] = {
            "trace_id": row.trace_id,
            "status": row.status,
            "stale_reason": row.stale_reason,
            "stale_at": row.stale_at.isoformat() if row.stale_at else None,
            "effective_policy": row.effective_policy,
        }
    return summary


async def get_trace_for_artifact_async(
    session, artifact_type: str, artifact_id: str
) -> list[ReasoningStep]:
    """Return the ordered steps that led to an artifact, its own step last."""
    artifact_step = await session.scalar(
        sa.select(ReasoningStep)
        .where(
            ReasoningStep.artifact_type == artifact_type,
            ReasoningStep.artifact_id == str(artifact_id),
        )
        .order_by(ReasoningStep.id.desc())
        .limit(1)
    )
    if artifact_step is None:
        return []
    return (
        await session.scalars(
            sa.select(ReasoningStep)
            .where(
                ReasoningStep.trace_id == artifact_step.trace_id,
                ReasoningStep.seq_no <= artifact_step.seq_no,
            )
            .order_by(ReasoningStep.seq_no)
        )
    ).all()


def enforce_triage_groups_sync(
    session,
    trace_id: str | None,
    requested_group_ids: list[int],
    *,
    public_group_name: str | None = None,
) -> list[int]:
    """Intersect triage comment target groups with propagated trace policies."""
    if not trace_id or not requested_group_ids:
        return list(requested_group_ids or [])

    steps = (
        session.scalars(
            sa.select(ReasoningStep)
            .where(ReasoningStep.trace_id == trace_id)
            .order_by(ReasoningStep.seq_no)
        )
    ).all()
    if not steps:
        return list(requested_group_ids)

    public_group_id = _public_group_id_sync(session, public_group_name)
    step_dicts = [step_to_dict(s) for s in steps]
    incomplete = (not verify_hash_chain(step_dicts)) or any(
        s.status == "incomplete" for s in steps
    )
    if incomplete:
        return []

    policy = steps[-1].effective_policy or {}
    allowed_raw = policy.get("group_ids")
    if allowed_raw is None:
        allowed, resolved, _ = check_write_policy(
            policy,
            requested_group_ids,
            public_group_id=public_group_id,
            trace_incomplete=False,
        )
        return list(resolved or []) if allowed else []

    narrowed = [g for g in requested_group_ids if int(g) in set(allowed_raw)]
    if not narrowed:
        return []
    allowed, resolved, _ = check_write_policy(
        policy,
        narrowed,
        public_group_id=public_group_id,
        trace_incomplete=False,
    )
    return list(resolved or []) if allowed else []


def record_artifact_link_sync(
    session,
    *,
    trace_id: str,
    user_id: int,
    tool_name: str,
    artifact_type: str,
    artifact_id: str | int,
    metadata: dict[str, Any] | None = None,
    public_group_name: str | None = None,
) -> ReasoningStep | None:
    """Append a terminal step linking a saved assistant reply or bot comment to its trace."""
    try:
        with session.begin_nested():
            session.execute(_trace_lock(trace_id))
            last_step = session.scalar(
                sa.select(ReasoningStep)
                .where(ReasoningStep.trace_id == trace_id)
                .order_by(ReasoningStep.seq_no.desc())
                .limit(1)
            )
            if last_step is None:
                return None
            public_group_id = _public_group_id_sync(session, public_group_name)
            meta = metadata or {}
            input_policy = {
                "group_ids": None,
                "stream_ids": [],
                "embargo_until": None,
                "payload_hash": canonical_hash(meta),
                "sources": [],
            }
            effective_policy = merge_policies(
                [last_step.effective_policy or {}], public_group_id=public_group_id
            )
            seq_no = last_step.seq_no + 1
            prev_hash = last_step.record_hash
            arguments_hash = canonical_hash(meta)
            record_body = {
                "trace_id": trace_id,
                "seq_no": seq_no,
                "user_id": user_id,
                "tool_name": tool_name,
                "is_write": True,
                "ok": True,
                "arguments_hash": arguments_hash,
                "input_policy": input_policy,
                "effective_policy": effective_policy,
            }
            step = ReasoningStep(
                trace_id=trace_id,
                seq_no=seq_no,
                prev_hash=prev_hash,
                record_hash=compute_step_hash(prev_hash, record_body),
                user_id=user_id,
                tool_name=tool_name,
                is_write=True,
                ok=True,
                arguments_hash=arguments_hash,
                input_policy=input_policy,
                effective_policy=effective_policy,
                artifact_type=artifact_type,
                artifact_id=str(artifact_id),
                status=last_step.status,
                stale_reason=last_step.stale_reason,
                stale_at=last_step.stale_at,
            )
            session.add(step)
            return step
    except Exception as exc:
        log(f"Failed to link {artifact_type} {artifact_id} to its trace: {exc}")
        return None
