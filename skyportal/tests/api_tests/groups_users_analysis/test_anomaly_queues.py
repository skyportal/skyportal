import uuid

import pytest
import sqlalchemy as sa
from astropy.time import Time

from baselayer.app.models import init_db, new_session
from skyportal.broker_apis.interface import survey_permissions
from skyportal.models import Broker, Comment, DBSession, Group, User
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


def add_comment(obj_id, text, author, group, **kwargs):
    """Comments posted with a token count as bot posts, so write to the database."""
    comment = Comment(
        obj_id=obj_id,
        text=text,
        author=DBSession().get(User, author.id),
        groups=[DBSession().get(Group, group.id)],
        **kwargs,
    )
    DBSession().add(comment)
    DBSession().commit()
    return comment.id


@pytest.fixture()
def sitewide_group():
    return DBSession().scalar(
        sa.select(Group).where(Group.name == cfg["misc"]["public_group_name"])
    )


@pytest.fixture()
def service():
    """The service's import-time init_db() rebinds the session; undo it."""
    from services.anomaly_review import anomaly_review

    init_db(**cfg["database"])
    return anomaly_review


@pytest.fixture()
def neighbors(service, public_group, public_stream, monkeypatch):
    """What an active broker answers to a similarity search, by object ID."""
    broker = Broker(name=uuid.uuid4().hex, broker_classname="BOOMBROKER", active=True)
    DBSession().add(broker)
    DBSession().commit()
    answers = {}

    def similar_objects(_broker, obj_id, _session, top_k=10, permissions=None):
        assert permissions == survey_permissions([public_stream])
        found = answers[obj_id]
        if isinstance(found, Exception):
            raise found
        return found and [{"object_id": i, "score": 0.9} for i in found]

    monkeypatch.setattr(
        broker.broker_class, "similar_objects", staticmethod(similar_objects)
    )
    yield answers
    DBSession().delete(broker)
    DBSession().commit()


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


def test_flagging_comments_put_a_source_first_until_reviewed(
    service,
    light_curves,
    queue,
    public_source,
    public_group,
    public_group2,
    sitewide_group,
    user,
    group_admin_user,
    group_admin_token,
    annotation_token,
    view_only_token,
):
    steady, middle, variable = light_curves
    path = f"/{queue['id']}"
    assert (queue["commenter_ids"], queue["flags"]) == ([], [])
    assert "wiggl" in queue["comment_terms"]
    # Without words, following someone would find nothing.
    edited = _call(
        "PATCH",
        public_group,
        path,
        group_admin_token,
        data={"commenter_ids": [user.id], "comment_terms": []},
    )
    assert edited["comment_terms"] == queue["comment_terms"]
    settings = {"commenter_ids": [user.id], "comment_terms": [" Wiggl ", "d rise"]}
    edited = _call("PATCH", public_group, path, group_admin_token, data=settings)
    assert edited["comment_terms"] == ["d rise", "wiggl"]

    add_comment(steady, "wiggly LC", user, public_group)
    latest = add_comment(steady, "a 50d rise", user, public_group)
    add_comment(steady, "SNIa", user, public_group)
    # Too few detections to be scored on its light curve.
    add_comment(public_source.id, "Wiggles?", user, sitewide_group)
    for text, author, group, extra in (
        ("wiggly", group_admin_user, public_group, {}),
        ("wiggly", user, public_group2, {}),
        ("wiggly", user, public_group, {"bot": True}),
        ("red rise, unwiggly", user, public_group, {}),
    ):
        add_comment(middle, text, author, group, **extra)

    (listed,) = _call("GET", public_group, token=view_only_token)
    flags = {flag["obj_id"]: flag for flag in listed["flags"]}
    assert set(flags) == {steady, public_source.id}
    assert flags[steady]["comment_id"] == latest
    assert flags[steady]["text"] == "a 50d rise"

    service.score_queue(queue["id"])
    ranking = _ranking(queue["metric_id"], view_only_token)
    assert set(ranking[:2]) == {steady, public_source.id}
    assert set(ranking[2:]) == {middle, variable}

    _call(
        "PUT",
        public_group,
        f"{path}/reviews/{steady}",
        annotation_token,
        data={"verdict": "interesting"},
    )
    service.score_queue(queue["id"])
    ranking = _ranking(queue["metric_id"], view_only_token)
    assert ranking[0] == public_source.id
    assert steady not in ranking


def test_only_group_members_can_be_followed(
    queue, public_group, user_group2, group_admin_token
):
    _call(
        "PATCH",
        public_group,
        f"/{queue['id']}",
        group_admin_token,
        expect=400,
        data={"commenter_ids": [user_group2.id]},
    )


def test_look_alikes_of_commented_sources_are_suggested(
    service,
    neighbors,
    light_curves,
    queue,
    public_source,
    public_group,
    user,
    group_admin_token,
    annotation_token,
    view_only_token,
):
    steady, middle, variable = light_curves
    path = f"/{queue['id']}"
    _call(
        "PATCH",
        public_group,
        path,
        group_admin_token,
        data={"commenter_ids": [user.id], "comment_terms": ["wiggl"]},
    )
    for obj_id in (steady, variable):
        add_comment(obj_id, "wiggly", user, public_group)
        neighbors[obj_id] = [public_source.id]

    def suggested():
        service.score_queue(queue["id"])
        (listed,) = _call("GET", public_group, token=view_only_token)
        assert listed["last_error"] is None
        return {
            item["obj_id"]: set(item["similar_to"]) for item in listed["look_alikes"]
        }

    def review(verdict):
        _call(
            "PUT",
            public_group,
            f"{path}/reviews/{steady}",
            annotation_token,
            data={"verdict": verdict},
        )

    matched = {public_source.id: {steady, variable}}
    assert suggested() == matched
    ranking = _ranking(queue["metric_id"], view_only_token)
    assert set(ranking[:2]) == {steady, variable}
    assert set(ranking[2:]) == {public_source.id, middle}

    review("interesting")
    assert suggested() == matched
    # A comment the group overruled no longer counts.
    review("routine")
    assert suggested() == {}


def test_look_alikes_of_interesting_sources_are_suggested(
    service,
    neighbors,
    light_curves,
    queue,
    public_source,
    public_source_group2,
    public_group,
    annotation_token,
    view_only_token,
):
    steady, middle, variable = light_curves
    path = f"/{queue['id']}"

    def suggested():
        service.score_queue(queue["id"])
        (listed,) = _call("GET", public_group, token=view_only_token)
        assert listed["last_error"] is None
        return {
            item["obj_id"]: set(item["similar_to"]) for item in listed["look_alikes"]
        }

    def review(obj_id, verdict):
        _call(
            "PUT",
            public_group,
            f"{path}/reviews/{obj_id}",
            annotation_token,
            data={"verdict": verdict},
        )

    review(middle, "routine")
    assert suggested() == {}
    assert public_source.id not in _ranking(queue["metric_id"], view_only_token)

    # Only what the group has saved can be suggested.
    neighbors[variable] = [variable, public_source.id, public_source_group2.id]
    neighbors[steady] = [public_source.id, public_source_group2.id, middle]
    review(variable, "interesting")
    assert suggested() == {}
    review(steady, "interesting")
    matched = {public_source.id: {variable, steady}}
    assert suggested() == matched
    assert _ranking(queue["metric_id"], view_only_token) == [public_source.id]

    # An outage keeps the last answer.
    neighbors[variable] = RuntimeError("broker down")
    assert suggested() == matched

    neighbors[variable] = None
    assert suggested() == {}
