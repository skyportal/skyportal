import uuid

import pytest
from astropy.time import Time

from baselayer.app.models import init_db, new_session
from skyportal.tests import api, cfg


def _call(method, group, path="", token=None, expect=200, **kwargs):
    status, data = api(
        method, f"groups/{group.id}/anomaly_queues{path}", token=token, **kwargs
    )
    assert status == expect, data
    return data.get("data")


@pytest.fixture()
def queue(group_admin_token, public_group, ztf_camera):
    return _call(
        "POST",
        public_group,
        token=group_admin_token,
        data={"instrument_id": ztf_camera.id, "bands": ["ztfr", "ztfg", "ztfr"]},
    )


@pytest.fixture()
def light_curves(upload_data_token, public_group, ztf_camera):
    """Three sources saved to the group, the last one varying the most."""
    obj_ids = []
    now = Time.now().mjd
    for step in (0, 5, 60):
        obj_id = f"anomaly{uuid.uuid4().hex[:10]}"
        status, data = api(
            "POST",
            "sources",
            data={
                "id": obj_id,
                "ra": 10.0,
                "dec": 10.0,
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200, data
        status, data = api(
            "POST",
            "photometry",
            data={
                "obj_id": obj_id,
                "instrument_id": ztf_camera.id,
                "mjd": [now - 10 + epoch for epoch in range(6)],
                "flux": [100.0 + step * epoch for epoch in range(6)],
                "fluxerr": 1.0,
                "zp": 25.0,
                "magsys": "ab",
                "filter": ["ztfg", "ztfg", "ztfg", "ztfr", "ztfr", "ztfr"],
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200, data
        obj_ids.append(obj_id)
    return obj_ids


def _ranking(metric_id, token):
    status, data = api(
        "GET", "sources", params={"priorityMetricId": metric_id}, token=token
    )
    assert status == 200, data
    return [source["id"] for source in data["data"]["sources"]]


@pytest.fixture()
def service():
    """The service's import-time init_db() rebinds the session; undo it."""
    from services.anomaly_review import anomaly_review

    init_db(**cfg["database"])
    return anomaly_review


def is_due(service, queue_id):
    with new_session() as session:
        return queue_id in service.due_queue_ids(session)


def test_only_group_admins_manage_queues(
    queue,
    public_group,
    ztf_camera,
    group_admin_token,
    annotation_token,
    view_only_token_group2,
):
    assert queue["bands"] == ["ztfg", "ztfr"]
    assert (queue["days"], queue["active"]) == (90, True)
    body = {"instrument_id": ztf_camera.id, "bands": ["ztfg"]}
    path = f"/{queue['id']}"

    _call("POST", public_group, token=annotation_token, expect=400, data=body)
    _call(
        "PATCH",
        public_group,
        path,
        annotation_token,
        expect=404,
        data={"active": False},
    )
    _call("DELETE", public_group, path, annotation_token, expect=404)

    listed = _call("GET", public_group, token=annotation_token)
    assert [q["id"] for q in listed] == [queue["id"]]
    assert _call("GET", public_group, token=view_only_token_group2) == []

    _call(
        "POST",
        public_group,
        token=group_admin_token,
        expect=400,
        data={**body, "bands": ["bessellb"]},
    )


def test_switching_a_queue_withdraws_and_restores_its_metric(
    service, queue, public_group, group_admin_token, view_only_token
):
    path = f"/{queue['id']}"

    def metric_ids():
        _, data = api("GET", "priority_metrics", token=view_only_token)
        return [metric["id"] for metric in data["data"]]

    assert queue["metric_id"] in metric_ids()
    off = _call("PATCH", public_group, path, group_admin_token, data={"active": False})
    assert off["metric_id"] is None
    assert queue["metric_id"] not in metric_ids()
    assert not is_due(service, queue["id"])

    on = _call("PATCH", public_group, path, group_admin_token, data={"active": True})
    assert on["metric_id"] in metric_ids()

    _call("DELETE", public_group, path, group_admin_token)
    assert on["metric_id"] not in metric_ids()


def test_review_leaves_the_ranking_and_makes_the_queue_due(
    service,
    light_curves,
    queue,
    public_group,
    group_admin_token,
    annotation_token,
    annotation_token_two_groups,
    comment_token,
    view_only_token,
):
    steady, _, variable = light_curves
    path = f"/{queue['id']}"
    service.score_queue(queue["id"])
    (scored,) = _call("GET", public_group, token=view_only_token)
    assert (scored["num_scored"], scored["last_error"]) == (3, None)
    assert not is_due(service, queue["id"])
    ranking = _ranking(queue["metric_id"], view_only_token)
    assert set(ranking) == set(light_curves)
    assert ranking[0] == variable

    review = f"{path}/reviews/{variable}"
    body = {"verdict": "routine"}
    status, _ = api(
        "PUT",
        f"groups/{public_group.id}/anomaly_queues{review}",
        data=body,
        token=comment_token,
    )
    assert status == 403
    _call("PUT", public_group, review, annotation_token, data=body)
    assert variable not in _ranking(queue["metric_id"], view_only_token)

    assert is_due(service, queue["id"])

    # Another member may change the verdict.
    _call(
        "PUT",
        public_group,
        review,
        annotation_token_two_groups,
        data={"verdict": "interesting"},
    )
    status, data = api("GET", f"sources/{variable}/annotations", token=view_only_token)
    assert status == 200
    assert [a["data"] for a in data["data"]] == [{"verdict": "interesting"}]

    service.score_queue(queue["id"])
    assert not is_due(service, queue["id"])
    assert steady in _ranking(queue["metric_id"], view_only_token)

    # Verdicts survive the queue being switched off and on.
    for active in (False, True):
        switched = _call(
            "PATCH", public_group, path, group_admin_token, data={"active": active}
        )
    service.score_queue(queue["id"])
    ranking = _ranking(switched["metric_id"], view_only_token)
    assert ranking
    assert variable not in ranking


def test_failed_scoring_is_recorded_and_not_retried_at_once(
    service, queue, public_group, view_only_token, monkeypatch
):
    def fail(*args):
        raise RuntimeError("no photometry")

    monkeypatch.setattr(service, "rank_queue", fail)
    service.score_queue(queue["id"])
    (failed,) = _call("GET", public_group, token=view_only_token)
    assert failed["last_error"]
    assert not is_due(service, queue["id"])


def test_review_requires_a_source_of_the_group(
    queue, public_group, public_source_group2, annotation_token
):
    _call(
        "PUT",
        public_group,
        f"/{queue['id']}/reviews/{public_source_group2.id}",
        annotation_token,
        expect=404,
        data={"verdict": "skip"},
    )
