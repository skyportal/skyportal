import math
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from skyportal_py_models.priority_scores import (
    MAX_PRIORITY_SCORES_BULK,
    ObjPriorityScoreBulkPostBody,
    ObjPriorityScoreItem,
    ObjPriorityScorePutBody,
    PriorityMetricPatchBody,
    PriorityMetricPostBody,
    SourcePriorityScoreResponse,
)
from skyportal_py_models.sources import SourceGetQuery, SourceResponse
from sqlalchemy.dialects import postgresql

from skyportal.handlers.api.priority_score import _to_utc_naive
from skyportal.handlers.api.sources import SORT_BY, _order_by_clause
from skyportal.models import ObjPriorityScore


def test_priority_metric_body_validation():
    body = PriorityMetricPostBody(origin="natalia_al", name="entropy", group_ids=[1])
    assert body.higher_is_better is True
    assert body.display_name is None

    with pytest.raises(ValidationError):
        PriorityMetricPostBody(origin="", name="entropy", group_ids=[1])

    with pytest.raises(ValidationError):
        PriorityMetricPostBody(origin="natalia_al", name="entropy")

    patch = PriorityMetricPatchBody(display_name="Updated", higher_is_better=False)
    assert patch.model_fields_set == {"display_name", "higher_is_better"}


def test_bulk_and_put_score_body_validation():
    # Rejects missing metric reference or ambiguous metric reference.
    with pytest.raises(ValidationError):
        ObjPriorityScoreBulkPostBody(
            scores=[ObjPriorityScoreItem(obj_id="ZTF26aaa", score=0.5)]
        )

    with pytest.raises(ValidationError):
        ObjPriorityScoreBulkPostBody(
            metric_id=1,
            origin="al",
            name="entropy",
            scores=[ObjPriorityScoreItem(obj_id="ZTF26aaa", score=0.5)],
        )

    # Rejects NaN / infinite scores and empty batches.
    with pytest.raises(ValidationError):
        ObjPriorityScoreItem(obj_id="ZTF26aaa", score=math.nan)

    with pytest.raises(ValidationError):
        ObjPriorityScoreItem(obj_id="ZTF26aaa", score=math.inf)

    with pytest.raises(ValidationError):
        ObjPriorityScoreBulkPostBody(metric_id=1, scores=[])

    # Accepts valid bulk and single payloads.
    bulk = ObjPriorityScoreBulkPostBody(
        origin="al",
        name="entropy",
        scores=[
            ObjPriorityScoreItem(obj_id="ZTF26aaa", score=0.87, reason="High entropy")
        ],
    )
    assert len(bulk.scores) == 1
    assert MAX_PRIORITY_SCORES_BULK == 5000

    single = ObjPriorityScorePutBody(metric_id=3, score=0.42)
    assert single.metric_id == 3


def test_source_query_and_response_priority_fields():
    q = SourceGetQuery(priorityMetricId=7, priorityScoredOnly=False)
    assert q.priorityMetricId == 7
    assert q.priorityScoredOnly is False
    assert q.includeExpiredPriorityScores is False

    resp = SourceResponse(
        id="ZTF26aaa",
        priority_score=SourcePriorityScoreResponse(
            metric_id=7, score=0.91, prev_score=0.8, reason="Near peak"
        ),
    )
    assert resp.priority_score.score == 0.91


def test_to_utc_naive():
    assert _to_utc_naive(None) is None
    aware = datetime(2026, 12, 2, 16, 0, tzinfo=UTC)
    naive = _to_utc_naive(aware)
    assert naive == datetime(2026, 12, 2, 16, 0)
    assert naive.tzinfo is None


def test_priority_order_by_and_upsert_sql():
    assert "priority" in SORT_BY
    clause = _order_by_clause(
        sort_by="priority",
        sort_order="desc",
        annotation_sort=False,
        sort_ann_origin=None,
        sort_ann_key=None,
        is_admin=False,
        user_accessible_group_ids=[1],
        query_params=[],
    )
    assert clause == "ORDER BY MAX(obj_priority_scores.score) DESC NULLS LAST"

    stmt = postgresql.insert(ObjPriorityScore).values(
        [
            {
                "obj_id": "ZTF26aaa",
                "metric_id": 1,
                "score": 0.9,
                "author_id": 1,
            }
        ]
    )
    upsert = stmt.on_conflict_do_update(
        index_elements=["obj_id", "metric_id"],
        set_={
            "prev_score": ObjPriorityScore.__table__.c.score,
            "score": stmt.excluded.score,
        },
    )
    compiled = str(upsert.compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT (obj_id, metric_id) DO UPDATE" in compiled
    assert "prev_score = obj_priority_scores.score" in compiled
    assert "score = excluded.score" in compiled
