import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from skyportal.handlers.api.candidate.candidate import (
    fetch_obj_data_by_obj,
    include_requested_obj_data,
)
from skyportal.models import Comment, Photometry, User


def _scalars_result(rows):
    unique = MagicMock()
    unique.all.return_value = rows
    result = MagicMock()
    result.unique.return_value = unique
    return result


def _fake_comment(obj_id, created_at, text):
    author = SimpleNamespace(
        to_dict=lambda: {"username": "alice"},
        gravatar_url="https://example.test/avatar",
    )
    group = SimpleNamespace(to_dict=lambda: {"id": 1, "name": "g1"})
    return SimpleNamespace(
        obj_id=obj_id,
        to_dict=lambda: {
            "text": text,
            "created_at": created_at,
            "attachment_bytes": b"secret",
        },
        author=author,
        groups=[group],
    )


def test_fetch_obj_data_by_obj_batches_into_single_query():
    rows = [
        SimpleNamespace(obj_id="obj1", id=1),
        SimpleNamespace(obj_id="obj2", id=2),
        SimpleNamespace(obj_id="obj1", id=3),
    ]
    session = SimpleNamespace(
        user_or_token=User(id=1, username="synthetic-reader"),
        scalars=AsyncMock(return_value=_scalars_result(rows)),
    )

    grouped = asyncio.run(
        fetch_obj_data_by_obj(Photometry, [], ["obj1", "obj2", "obj3"], session)
    )

    session.scalars.assert_awaited_once()
    stmt = session.scalars.await_args.args[0]
    sql = str(stmt)
    assert "photometry.obj_id IN" in sql
    assert [r.id for r in grouped["obj1"]] == [1, 3]
    assert [r.id for r in grouped["obj2"]] == [2]
    assert grouped["obj3"] == []


def test_fetch_obj_data_by_obj_applies_extra_where():
    session = SimpleNamespace(
        user_or_token=User(id=1, username="synthetic-reader"),
        scalars=AsyncMock(return_value=_scalars_result([])),
    )

    asyncio.run(
        fetch_obj_data_by_obj(
            Comment, [], ["obj1", "obj2"], session, Comment.channel.is_(None)
        )
    )

    session.scalars.assert_awaited_once()
    sql = str(session.scalars.await_args.args[0])
    assert "comments.obj_id IN" in sql
    assert "comments.channel IS NULL" in sql


def test_fetch_obj_data_by_obj_skips_query_for_empty_page():
    session = SimpleNamespace(
        user_or_token=SimpleNamespace(is_admin=True),
        scalars=AsyncMock(),
    )

    grouped = asyncio.run(fetch_obj_data_by_obj(Comment, [], [], session))

    session.scalars.assert_not_awaited()
    assert dict(grouped) == {}


def test_include_requested_obj_data_uses_preloaded_data_without_queries():
    session = SimpleNamespace(
        user_or_token=SimpleNamespace(is_admin=True),
        scalars=AsyncMock(),
    )
    query = SimpleNamespace(
        includePhotometry=True,
        includeSpectra=True,
        includeComments=True,
        includeFollowupRequests=True,
        includeAssociatedObjs=True,
    )
    older = _fake_comment("obj1", datetime(2026, 1, 1, 0, 0), "first")
    newer = _fake_comment("obj1", datetime(2026, 1, 2, 0, 0), "second")
    phot = [SimpleNamespace(id=10)]
    spec = [SimpleNamespace(id=20)]
    followup = [SimpleNamespace(id=30)]
    ann = [SimpleNamespace(origin="b"), SimpleNamespace(origin="a")]

    candidate = asyncio.run(
        include_requested_obj_data(
            "obj1",
            {"id": "obj1", "ra": 10.0, "dec": 20.0},
            query,
            session,
            include_phot_annotations=False,
            annotations=ann,
            super_objs=[],
            photometry=phot,
            spectra=spec,
            comments=[older, newer],
            followup_requests=followup,
        )
    )

    session.scalars.assert_not_awaited()
    assert candidate["photometry"] == phot
    assert candidate["spectra"] == spec
    assert candidate["followup_requests"] == followup
    assert [c["text"] for c in candidate["comments"]] == ["second", "first"]
    assert all("attachment_bytes" not in c for c in candidate["comments"])
    assert [a.origin for a in candidate["annotations"]] == ["a", "b"]
    assert candidate["associated_objs"] == []


def test_include_requested_obj_data_does_not_requery_empty_preloaded_lists():
    session = SimpleNamespace(
        user_or_token=SimpleNamespace(is_admin=True),
        scalars=AsyncMock(),
    )
    query = SimpleNamespace(
        includePhotometry=True,
        includeSpectra=True,
        includeComments=True,
        includeFollowupRequests=True,
        includeAssociatedObjs=True,
    )

    candidate = asyncio.run(
        include_requested_obj_data(
            "obj_empty",
            {"id": "obj_empty", "ra": 10.0, "dec": 20.0},
            query,
            session,
            include_phot_annotations=False,
            annotations=[],
            super_objs=[],
            photometry=[],
            spectra=[],
            comments=[],
            followup_requests=[],
        )
    )

    session.scalars.assert_not_awaited()
    assert candidate["photometry"] == []
    assert candidate["spectra"] == []
    assert candidate["comments"] == []
    assert candidate["followup_requests"] == []
