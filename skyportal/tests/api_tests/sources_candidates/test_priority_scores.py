import uuid
from datetime import UTC, datetime, timedelta

from skyportal.tests import api


def test_priority_metric_crud_and_group_scoping(
    annotation_token, view_only_token, view_only_token_group2, public_group
):
    origin = f"al_{uuid.uuid4().hex[:8]}"
    name = "followup_utility"

    status, data = api(
        "POST",
        "priority_metrics",
        data={
            "origin": origin,
            "name": name,
            "display_name": "Active Learning Utility",
            "description": "Expected classifier information gain",
            "higher_is_better": True,
            "group_ids": [public_group.id],
        },
        token=annotation_token,
    )
    assert status == 200
    metric_id = data["data"]["id"]

    # Duplicate (origin, name) is rejected with 409.
    status, _ = api(
        "POST",
        "priority_metrics",
        data={
            "origin": origin,
            "name": name,
            "group_ids": [public_group.id],
        },
        token=annotation_token,
    )
    assert status == 409

    # Group member sees the metric; user in another group does not.
    status, data = api("GET", "priority_metrics", token=view_only_token)
    assert status == 200
    assert any(m["id"] == metric_id for m in data["data"])

    status, data = api("GET", "priority_metrics", token=view_only_token_group2)
    assert status == 200
    assert not any(m["id"] == metric_id for m in data["data"])

    status, _ = api(
        "GET", f"priority_metrics/{metric_id}", token=view_only_token_group2
    )
    assert status == 404

    # Author can patch and delete.
    status, data = api(
        "PATCH",
        f"priority_metrics/{metric_id}",
        data={"display_name": "AL Utility v2", "higher_is_better": False},
        token=annotation_token,
    )
    assert status == 200
    assert data["data"]["display_name"] == "AL Utility v2"
    assert data["data"]["higher_is_better"] is False

    status, _ = api("DELETE", f"priority_metrics/{metric_id}", token=annotation_token)
    assert status == 200


def test_priority_scores_bulk_upsert_and_source_sorting(
    annotation_token,
    upload_data_token,
    view_only_token,
    view_only_token_group2,
    public_group,
):
    obj_ids = [f"PS_{uuid.uuid4().hex[:10]}" for _ in range(4)]
    for i, obj_id in enumerate(obj_ids):
        status, _ = api(
            "POST",
            "sources",
            data={
                "id": obj_id,
                "ra": 10.0 + i * 0.1,
                "dec": 20.0,
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200

    origin = f"natalia_{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)
    past = (now - timedelta(hours=2)).isoformat()
    future = (now + timedelta(hours=24)).isoformat()

    # Auto-registers the metric on first bulk push and deduplicates obj_ids.
    status, data = api(
        "POST",
        "priority_scores/bulk",
        data={
            "origin": origin,
            "name": "entropy",
            "display_name": "Classifier Entropy",
            "higher_is_better": True,
            "group_ids": [public_group.id],
            "scores": [
                {"obj_id": obj_ids[0], "score": 0.4, "reason": "initial"},
                {"obj_id": obj_ids[0], "score": 0.5, "reason": "Moderate entropy"},
                {
                    "obj_id": obj_ids[1],
                    "score": 0.92,
                    "reason": "High Ia/Ib-c uncertainty",
                    "expires_at": future,
                },
                {
                    "obj_id": obj_ids[2],
                    "score": 0.99,
                    "reason": "Stale score",
                    "expires_at": past,
                },
            ],
        },
        token=annotation_token,
    )
    assert status == 200
    metric_id = data["data"]["metric_id"]
    assert data["data"]["upserted"] == 3

    # Updating an existing score preserves prev_score.
    status, data = api(
        "PUT",
        f"sources/{obj_ids[0]}/priority_scores",
        data={
            "metric_id": metric_id,
            "score": 0.95,
            "reason": "Brightening rapidly",
        },
        token=annotation_token,
    )
    assert status == 200
    assert data["data"]["score"] == 0.95
    assert data["data"]["prev_score"] == 0.5
    assert data["data"]["reason"] == "Brightening rapidly"

    # Default priority query returns only non-expired scored sources ordered highest-first.
    status, data = api(
        "GET",
        "sources",
        params={"priorityMetricId": metric_id, "group_ids": public_group.id},
        token=view_only_token,
    )
    assert status == 200
    returned = data["data"]["sources"]
    assert [s["id"] for s in returned] == [obj_ids[0], obj_ids[1]]
    assert returned[0]["priority_score"]["score"] == 0.95
    assert returned[0]["priority_score"]["prev_score"] == 0.5
    assert returned[0]["priority_score"]["reason"] == "Brightening rapidly"

    # Explicit sortOrder=asc reverses order.
    status, data = api(
        "GET",
        "sources",
        params={
            "priorityMetricId": metric_id,
            "sortBy": "priority",
            "sortOrder": "asc",
            "group_ids": public_group.id,
        },
        token=view_only_token,
    )
    assert status == 200
    assert [s["id"] for s in data["data"]["sources"]] == [obj_ids[1], obj_ids[0]]

    # Including expired scores surfaces the stale high score at the top.
    status, data = api(
        "GET",
        "sources",
        params={
            "priorityMetricId": metric_id,
            "includeExpiredPriorityScores": "true",
            "group_ids": public_group.id,
        },
        token=view_only_token,
    )
    assert status == 200
    assert [s["id"] for s in data["data"]["sources"]] == [
        obj_ids[2],
        obj_ids[0],
        obj_ids[1],
    ]

    # priorityScoredOnly=false keeps unscored sources after scored ones (NULLS LAST).
    status, data = api(
        "GET",
        "sources",
        params={
            "priorityMetricId": metric_id,
            "priorityScoredOnly": "false",
            "group_ids": public_group.id,
        },
        token=view_only_token,
    )
    assert status == 200
    returned_ids = [s["id"] for s in data["data"]["sources"]]
    assert returned_ids[:2] == [obj_ids[0], obj_ids[1]]
    assert obj_ids[3] in returned_ids[2:]
    unscored = next(s for s in data["data"]["sources"] if s["id"] == obj_ids[3])
    assert unscored["priority_score"] is None

    # User without metric access cannot sort by that priority metric.
    status, _ = api(
        "GET",
        "sources",
        params={"priorityMetricId": metric_id},
        token=view_only_token_group2,
    )
    assert status == 400

    # Per-source GET and DELETE work as expected.
    status, data = api(
        "GET", f"sources/{obj_ids[0]}/priority_scores", token=view_only_token
    )
    assert status == 200
    assert len(data["data"]) == 1
    assert data["data"][0]["metric"]["id"] == metric_id

    status, _ = api(
        "DELETE",
        f"sources/{obj_ids[0]}/priority_scores/{metric_id}",
        token=annotation_token,
    )
    assert status == 200
