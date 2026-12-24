import asyncio
import uuid
from datetime import timedelta
from unittest.mock import Mock

import pytest
import sqlalchemy as sa
from astropy.time import Time

from skyportal.models import FollowupRequest, init_db
from skyportal.tests import api, cfg, retry_until

from ....utils.naive_datetime import utcnow_naive


@pytest.mark.parametrize(
    ("method", "missing_event"),
    [
        ("rise_time", "next_sunset"),
        ("rise_time", "next_sunrise"),
        ("set_time", "next_sunset"),
    ],
)
def test_followup_request_time_without_solar_event(method, missing_event):
    request = Mock()
    telescope = request.allocation.instrument.telescope
    telescope.next_sunset.return_value = Time("2026-01-01T01:00:00")
    telescope.next_sunrise.return_value = Time("2026-01-01T13:00:00")
    getattr(telescope, missing_event).return_value = None

    assert getattr(FollowupRequest, method)(request) is None
    telescope.observer.target_rise_time.assert_not_called()
    telescope.observer.target_set_time.assert_not_called()


def test_token_user_post_robotic_followup_request(
    public_group_sedm_allocation, public_source, upload_data_token
):
    request_data = {
        "allocation_id": public_group_sedm_allocation.id,
        "obj_id": public_source.id,
        "payload": {
            "priority": 5,
            "start_date": "3010-09-01",
            "end_date": "3012-09-01",
            "observation_type": "IFU",
            "exposure_time": 300,
            "maximum_airmass": 2,
            "maximum_fwhm": 1.2,
        },
    }

    status, data = api(
        "POST", "followup_request", data=request_data, token=upload_data_token
    )
    assert status == 200
    assert data["status"] == "success"
    id = data["data"]["id"]

    status, data = api("GET", f"followup_request/{id}", token=upload_data_token)
    assert status == 200
    assert data["status"] == "success"

    for key in request_data:
        assert data["data"][key] == request_data[key]


def test_gemini_followup_blank_note_title(
    public_group_gemini_allocation, public_source, upload_data_token
):
    # Regression guard: a blank note title must not crash the Gemini submit.
    # An unset optional param became None and yarl rejected it in `params=`.
    request_data = {
        "allocation_id": public_group_gemini_allocation.id,
        "obj_id": public_source.id,
        "payload": {
            "template_ids": "21",
            "start_date": "2026-05-08 04:00:00",
            "end_date": "2026-05-08 05:00:00",
            "l_exptime": 0,
            "l_elmin": 1.0,
            "l_elmax": 1.6,
            "note_title": "",
        },
    }

    status, data = api(
        "POST", "followup_request", data=request_data, token=upload_data_token
    )
    assert status == 200, data
    assert data["status"] == "success"


def test_winter_followup_submit(
    public_group_winter_allocation, public_source, upload_data_token
):
    # Regression guard: the submit_trigger flag (a bool) must not crash the
    # WINTER submit (yarl rejects bool in aiohttp params=).
    request_data = {
        "allocation_id": public_group_winter_allocation.id,
        "obj_id": public_source.id,
        "payload": {
            "filter": "J",
            "start_date": "2026-05-08 04:00:00",
            "end_date": "2026-05-08 05:00:00",
        },
    }

    status, data = api(
        "POST", "followup_request", data=request_data, token=upload_data_token
    )
    assert status == 200, data
    assert data["status"] == "success"


def test_token_user_delete_owned_followup_request(
    public_group_generic_allocation, public_source, upload_data_token
):
    request_data = {
        "allocation_id": public_group_generic_allocation.id,
        "obj_id": public_source.id,
        "payload": {
            "priority": 5,
            "start_date": "3010-09-01",
            "end_date": "3012-09-01",
            "observation_choices": public_group_generic_allocation.instrument.to_dict()[
                "filters"
            ],
            "exposure_time": 300,
            "exposure_counts": 1,
            "maximum_airmass": 2,
            "minimum_lunar_distance": 30,
        },
    }

    status, data = api(
        "POST", "followup_request", data=request_data, token=upload_data_token
    )
    assert status == 200
    assert data["status"] == "success"
    id = data["data"]["id"]

    status, data = api("DELETE", f"followup_request/{id}", token=upload_data_token)
    assert status == 200
    assert data["status"] == "success"


def test_token_user_modify_owned_followup_request(
    public_group_sedm_allocation, public_source, upload_data_token
):
    request_data = {
        "allocation_id": public_group_sedm_allocation.id,
        "obj_id": public_source.id,
        "payload": {
            "priority": 5,
            "start_date": "3010-09-01",
            "end_date": "3012-09-01",
            "observation_type": "IFU",
            "exposure_time": 300,
            "maximum_airmass": 2,
            "maximum_fwhm": 1.2,
        },
    }

    status, data = api(
        "POST", "followup_request", data=request_data, token=upload_data_token
    )
    assert status == 200
    assert data["status"] == "success"
    id = data["data"]["id"]

    new_request_data = {
        "allocation_id": public_group_sedm_allocation.id,
        "obj_id": public_source.id,
        "payload": {
            "priority": 4,
            "start_date": "3010-09-01",
            "end_date": "3012-09-01",
            "observation_type": "IFU",
            "exposure_time": 300,
            "maximum_airmass": 2,
            "maximum_fwhm": 1.2,
        },
    }

    status, data = api(
        "PUT", f"followup_request/{id}", data=new_request_data, token=upload_data_token
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api("GET", f"followup_request/{id}", token=upload_data_token)
    assert status == 200

    for k in new_request_data:
        assert data["data"][k] == new_request_data[k]


def test_modify_generic_followup_request_on_email_allocation(
    generic_instrument, public_group, public_source, super_admin_token
):
    # An email allocation's altdata has no API endpoint, so update() must
    # notify by email rather than read altdata["endpoint"].
    allocation_data = {
        "group_id": public_group.id,
        "instrument_id": generic_instrument.id,
        "pi": "Shri Kulkarni",
        "hours_allocated": 200,
        "validity_ranges": [
            {
                "start_date": "2021-02-27T00:00:00.000Z",
                "end_date": "3021-07-20T00:00:00.000Z",
            }
        ],
        "proposal_id": str(uuid.uuid4()),
        "_altdata": {"notification_type": "email", "email": "test@example.com"},
    }
    status, data = api(
        "POST", "allocation", data=allocation_data, token=super_admin_token
    )
    assert status == 200, data
    allocation_id = data["data"]["id"]

    request_data = {
        "allocation_id": allocation_id,
        "obj_id": public_source.id,
        "payload": {
            "priority": 5,
            "start_date": "3010-09-01",
            "end_date": "3012-09-01",
            "observation_choices": generic_instrument.to_dict()["filters"],
            "exposure_time": 300,
            "exposure_counts": 1,
            "maximum_airmass": 2,
            "minimum_lunar_distance": 30,
        },
    }
    status, data = api(
        "POST", "followup_request", data=request_data, token=super_admin_token
    )
    assert status == 200, data
    id = data["data"]["id"]

    request_data["payload"]["priority"] = 4
    status, data = api(
        "PUT", f"followup_request/{id}", data=request_data, token=super_admin_token
    )
    assert status == 200, data

    status, data = api("GET", f"followup_request/{id}", token=super_admin_token)
    assert status == 200
    assert data["data"]["status"] == "submitted"
    assert data["data"]["payload"]["priority"] == 4


def test_regular_user_delete_super_admin_followup_request(
    public_group_generic_allocation,
    public_source,
    upload_data_token,
    super_admin_token,
):
    request_data = {
        "allocation_id": public_group_generic_allocation.id,
        "obj_id": public_source.id,
        "payload": {
            "priority": 5,
            "start_date": "3010-09-01",
            "end_date": "3012-09-01",
            "observation_choices": public_group_generic_allocation.instrument.to_dict()[
                "filters"
            ],
            "exposure_time": 300,
            "exposure_counts": 1,
            "maximum_airmass": 2,
            "minimum_lunar_distance": 30,
        },
    }

    status, data = api(
        "POST", "followup_request", data=request_data, token=super_admin_token
    )
    assert status == 200
    assert data["status"] == "success"
    id = data["data"]["id"]

    status, data = api("DELETE", f"followup_request/{id}", token=upload_data_token)
    assert status == 200
    assert data["status"] == "success"


def test_group1_user_cannot_see_group2_followup_request(
    public_group2_sedm_allocation,
    public_source_group2,
    super_admin_token,
    view_only_token,
):
    request_data = {
        "allocation_id": public_group2_sedm_allocation.id,
        "obj_id": public_source_group2.id,
        "payload": {
            "priority": 5,
            "start_date": "3010-09-01",
            "end_date": "3012-09-01",
            "observation_type": "IFU",
            "exposure_time": 300,
            "maximum_airmass": 2,
            "maximum_fwhm": 1.2,
        },
    }

    status, data = api(
        "POST", "followup_request", data=request_data, token=super_admin_token
    )
    assert status == 200
    assert data["status"] == "success"
    id = data["data"]["id"]

    status, data = api("GET", f"followup_request/{id}", token=view_only_token)
    assert status == 400
    assert data["status"] == "error"

    status, data = api("GET", "followup_request/", token=view_only_token)
    assert status == 200
    assert id not in [a["id"] for a in data["data"]["followup_requests"]]


def test_filter_followup_request(
    public_group_sedm_allocation,
    public_source,
    upload_data_token,
    view_only_token,
):
    request_data = {
        "allocation_id": public_group_sedm_allocation.id,
        "obj_id": public_source.id,
        "payload": {
            "priority": 5,
            "start_date": "3010-09-01",
            "end_date": "3012-09-01",
            "observation_type": "IFU",
            "exposure_time": 300,
            "maximum_airmass": 2,
            "maximum_fwhm": 1.2,
        },
    }

    time_before_post = utcnow_naive().isoformat()
    status, data = api(
        "POST", "followup_request", data=request_data, token=upload_data_token
    )
    assert status == 200
    assert data["status"] == "success"

    params = {"startDate": time_before_post}

    status, data = api(
        "GET",
        "followup_request",
        params=params,
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert any(
        s["obj_id"] == public_source.id for s in data["data"]["followup_requests"]
    )

    time_after_post = utcnow_naive().isoformat()

    params = {"startDate": time_after_post}

    status, data = api(
        "GET",
        "followup_request",
        params=params,
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert not any(
        s["obj_id"] == public_source.id for s in data["data"]["followup_requests"]
    )

    params = {"sourceID": public_source.id}

    status, data = api(
        "GET",
        "followup_request",
        params=params,
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert any(
        s["obj_id"] == public_source.id for s in data["data"]["followup_requests"]
    )


def _default_followup_payload(public_group, allocation, **extra):
    data = {
        "allocation_id": allocation.id,
        "default_followup_name": str(uuid.uuid4()),
        "source_filter": {"name": ".*", "group_id": public_group.id},
        "target_group_ids": [public_group.id],
        "payload": {
            "priority": 5,
            "observation_type": "IFU",
            "exposure_time": 300,
            "maximum_airmass": 2,
            "maximum_fwhm": 1.2,
        },
    }
    data.update(extra)
    return data


def test_default_followup_request_stores_constraints(
    public_group, public_group_sedm_allocation, super_admin_token
):
    request_data = _default_followup_payload(
        public_group,
        public_group_sedm_allocation,
        not_if_classified=True,
        not_if_duplicates=True,
        radius=2.0,
        priority_order="desc",
        validity_days=3,
        comment="auto-trigger test",
        implements_update=False,
    )

    status, data = api(
        "POST",
        "default_followup_request",
        data=request_data,
        token=super_admin_token,
    )
    assert status == 200, data
    new_id = data["data"]["id"]

    status, data = api("GET", "default_followup_request", token=super_admin_token)
    assert status == 200
    match = next(r for r in data["data"] if r["id"] == new_id)
    constraints = match["constraints"]
    assert constraints is not None
    assert constraints["not_if_classified"] is True
    assert constraints["not_if_duplicates"] is True
    # radius is always added alongside any other constraint
    assert constraints["radius"] == 2.0
    # constraints not supplied are absent (not defaulted)
    assert "not_if_spectra_exist" not in constraints
    # priority_order / validity_days / comment are stored for the auto-trigger path
    assert match["priority_order"] == "desc"
    assert match["validity_days"] == 3
    assert match["comment"] == "auto-trigger test"
    assert match["implements_update"] is False


def test_default_followup_request_source_filter_regex_validation(
    public_group, public_group_sedm_allocation, super_admin_token
):
    def make(name):
        return _default_followup_payload(
            public_group,
            public_group_sedm_allocation,
            source_filter={"name": name, "group_id": public_group.id},
        )

    # A valid regex is accepted.
    status, data = api(
        "POST",
        "default_followup_request",
        data=make("^ZTF2[0-9].*"),
        token=super_admin_token,
    )
    assert status == 200, data
    assert data["status"] == "success"

    # A malformed regex is rejected at creation (would otherwise error in
    # Postgres on every source save).
    status, data = api(
        "POST",
        "default_followup_request",
        data=make("([unterminated"),
        token=super_admin_token,
    )
    assert status == 400
    assert "valid regular expression" in data["message"]

    # A catastrophic-backtracking pattern is rejected at creation (ReDoS guard).
    status, data = api(
        "POST",
        "default_followup_request",
        data=make("(a+)+$"),
        token=super_admin_token,
    )
    assert status == 400
    assert "catastrophic backtracking" in data["message"]

    # An oversized pattern is rejected.
    status, data = api(
        "POST",
        "default_followup_request",
        data=make("a" * 1001),
        token=super_admin_token,
    )
    assert status == 400
    assert "at most" in data["message"]


def test_default_followup_request_without_constraints_is_null(
    public_group, public_group_sedm_allocation, super_admin_token
):
    request_data = _default_followup_payload(public_group, public_group_sedm_allocation)

    status, data = api(
        "POST",
        "default_followup_request",
        data=request_data,
        token=super_admin_token,
    )
    assert status == 200, data
    new_id = data["data"]["id"]

    status, data = api("GET", "default_followup_request", token=super_admin_token)
    assert status == 200
    match = next(r for r in data["data"] if r["id"] == new_id)
    # no constraint keys supplied -> stored as null (always submit)
    assert match["constraints"] is None


def test_auto_followup_request_flushes_before_submit(
    public_group_generic_allocation, super_admin_user
):
    # The auto-followup path (refresh_source=False) must flush the new request
    # before the facility submit() re-queries it by id; otherwise submit() gets
    # None -> "'NoneType' object has no attribute 'obj'". Call it directly: the
    # DefaultFollowupRequest firing path runs via run_async, whose executor
    # thread lacks the async session factory under the test harness.
    from baselayer.app import models as baselayer_models
    from skyportal.handlers.api.followup_request import post_followup_request_async
    from skyportal.models import DBSession, FollowupRequest, Obj, User
    from skyportal.tests.fixtures import ObjFactory

    alloc = public_group_generic_allocation
    obj = ObjFactory(groups=[alloc.group])
    DBSession().commit()
    obj_id = obj.id
    data = {
        "obj_id": obj_id,
        "allocation_id": alloc.id,
        "requester_id": super_admin_user.id,
        "last_modified_by_id": super_admin_user.id,
        "target_group_ids": [alloc.group_id],
        "payload": {
            "priority": 5,
            "start_date": "3010-09-01",
            "end_date": "3012-09-01",
            "observation_choices": alloc.instrument.to_dict()["filters"],
            "exposure_time": 300,
            "exposure_counts": 1,
            "maximum_airmass": 2,
            "minimum_lunar_distance": 30,
        },
    }

    async def _run():
        async with baselayer_models.async_plain_session_factory() as session:
            session.user_or_token = await session.get(User, super_admin_user.id)
            await post_followup_request_async(data, None, session, refresh_source=False)
            await session.commit()

    asyncio.run(_run())

    DBSession().expire_all()
    followup_request = DBSession().scalar(
        sa.select(FollowupRequest).where(
            FollowupRequest.obj_id == obj_id,
            FollowupRequest.allocation_id == alloc.id,
        )
    )
    try:
        assert followup_request is not None, "auto-followup request was not created"
        # Without the flush fix, submit() re-queries a None id -> None.obj.
        assert "NoneType" not in (followup_request.status or ""), (
            followup_request.status
        )
        assert followup_request.status == "submitted", followup_request.status
    finally:
        if followup_request is not None:
            DBSession().delete(followup_request)
        DBSession().execute(sa.delete(Obj).where(Obj.id == obj_id))
        DBSession().commit()


def test_default_followup_request_rejects_a_duplicate_name(
    public_group, public_group_sedm_allocation, super_admin_token
):
    """A repeated name is a rejected request, not an uncaught IntegrityError.

    The name is unique in the database, so a second POST used to surface as a
    500 with a traceback rather than telling the user the name was taken.
    """
    request_data = _default_followup_payload(public_group, public_group_sedm_allocation)

    status, data = api(
        "POST", "default_followup_request", data=request_data, token=super_admin_token
    )
    assert status == 200, data
    default_id = data["data"]["id"]

    status, data = api(
        "POST", "default_followup_request", data=request_data, token=super_admin_token
    )
    assert status == 400, data
    assert "already exists" in data["message"], data["message"]

    # the first one is untouched, and the name is still usable elsewhere
    status, data = api(
        "GET", f"default_followup_request/{default_id}", token=super_admin_token
    )
    assert status == 200, data

    api("DELETE", f"default_followup_request/{default_id}", token=super_admin_token)


def test_default_followup_request_patch(
    public_group, public_group_sedm_allocation, super_admin_token
):
    """A patch changes the fields it names and leaves the rest alone."""
    request_data = _default_followup_payload(
        public_group,
        public_group_sedm_allocation,
        not_if_classified=True,
        radius=2.0,
        validity_days=3,
        comment="before",
    )
    status, data = api(
        "POST", "default_followup_request", data=request_data, token=super_admin_token
    )
    assert status == 200, data
    new_id = data["data"]["id"]

    renamed = str(uuid.uuid4())
    status, data = api(
        "PATCH",
        f"default_followup_request/{new_id}",
        data={
            "default_followup_name": renamed,
            "comment": "after",
            "not_if_spectra_exist": True,
            "source_filter": {"group_id": public_group.id},
        },
        token=super_admin_token,
    )
    assert status == 200, data

    status, data = api("GET", "default_followup_request", token=super_admin_token)
    assert status == 200
    match = next(r for r in data["data"] if r["id"] == new_id)

    assert match["default_followup_name"] == renamed
    assert match["comment"] == "after"
    # a source_filter with no name is allowed: it matches every object in the group
    assert match["source_filter"] == {"group_id": public_group.id}
    # the named constraint is added and the ones already stored survive
    assert match["constraints"]["not_if_spectra_exist"] is True
    assert match["constraints"]["not_if_classified"] is True
    assert match["constraints"]["radius"] == 2.0
    # fields the patch did not mention are untouched
    assert match["validity_days"] == 3
    assert match["allocation_id"] == public_group_sedm_allocation.id


def test_default_followup_request_patch_rejects_duplicate_name(
    public_group, public_group_sedm_allocation, super_admin_token
):
    ids = []
    for _ in range(2):
        status, data = api(
            "POST",
            "default_followup_request",
            data=_default_followup_payload(public_group, public_group_sedm_allocation),
            token=super_admin_token,
        )
        assert status == 200, data
        ids.append(data["data"]["id"])

    status, data = api("GET", "default_followup_request", token=super_admin_token)
    assert status == 200
    first_name = next(r for r in data["data"] if r["id"] == ids[0])[
        "default_followup_name"
    ]

    status, data = api(
        "PATCH",
        f"default_followup_request/{ids[1]}",
        data={"default_followup_name": first_name},
        token=super_admin_token,
    )
    assert status == 400
    assert "must be unique" in data["message"]

    # renaming to its own name is not a conflict with itself
    status, data = api(
        "PATCH",
        f"default_followup_request/{ids[0]}",
        data={"default_followup_name": first_name},
        token=super_admin_token,
    )
    assert status == 200, data


def test_default_followup_request_patch_validates_payload(
    public_group, public_group_sedm_allocation, super_admin_token
):
    status, data = api(
        "POST",
        "default_followup_request",
        data=_default_followup_payload(public_group, public_group_sedm_allocation),
        token=super_admin_token,
    )
    assert status == 200, data
    new_id = data["data"]["id"]

    # dates are set when the request fires, so they cannot be stored on the default
    status, data = api(
        "PATCH",
        f"default_followup_request/{new_id}",
        data={"payload": {"observation_type": "IFU", "start_date": "2026-01-01"}},
        token=super_admin_token,
    )
    assert status == 400
    assert "start_date" in data["message"]

    # an empty patch says so rather than silently succeeding
    status, data = api(
        "PATCH",
        f"default_followup_request/{new_id}",
        data={},
        token=super_admin_token,
    )
    assert status == 400
    assert "Nothing to update" in data["message"]


def test_followup_status_categories(
    public_group_sedm_allocation, public_source, upload_data_token, view_only_token
):
    from skyportal.models import DBSession

    status, data = api(
        "POST",
        "followup_request",
        data={
            "allocation_id": public_group_sedm_allocation.id,
            "obj_id": public_source.id,
            "payload": {
                "priority": 5,
                "start_date": "3010-09-01",
                "end_date": "3012-09-01",
                "observation_type": "IFU",
                "exposure_time": 300,
                "maximum_airmass": 2,
                "maximum_fwhm": 1.2,
            },
        },
        token=upload_data_token,
    )
    assert status == 200
    request_id = data["data"]["id"]
    DBSession().execute(
        sa.update(FollowupRequest)
        .where(FollowupRequest.id == request_id)
        .values(status="rejected: invalid token")
    )
    DBSession().commit()

    def matching_ids(**params):
        status, data = api(
            "GET",
            "followup_request",
            params={"sourceID": public_source.id, **params},
            token=view_only_token,
        )
        assert status == 200
        return {r["id"] for r in data["data"]["followup_requests"]}

    assert request_id in matching_ids(status="failed")
    assert request_id not in matching_ids(status="other")
    assert request_id in matching_ids(status="rejected")
    assert request_id in matching_ids(status="failed", statusReason="rejected")
    assert request_id not in matching_ids(status="failed", statusReason="error")

    status, data = api(
        "GET",
        "followup_request",
        params={"sourceID": public_source.id, "statusCounts": True},
        token=view_only_token,
    )
    assert status == 200
    assert {
        "status": "rejected: invalid token",
        "category": "failed",
        "count": 1,
    } in data["data"]["statusCounts"]


def test_infer_followup_purpose():
    from skyportal.handlers.api.followup_request import infer_followup_purpose

    assert infer_followup_purpose("classification", None) == "classification"
    assert (
        infer_followup_purpose("follow-up", {"purpose": "Classification"})
        == "follow-up"
    )
    assert (
        infer_followup_purpose(None, {"purpose": "Classification"}) == "classification"
    )
    assert infer_followup_purpose(None, {"purpose": "Follow-up"}) == "follow-up"
    assert infer_followup_purpose(None, {"purpose": "something else"}) is None
    assert infer_followup_purpose(None, {}) is None


def test_classification_withdraws_what_was_waiting_for_it(
    public_group_generic_allocation,
    red_transients_run,
    public_group,
    public_source,
    public_taxonomy,
    upload_data_token,
    classification_token,
):
    request_ids = {}
    for purpose in ("classification", "follow-up"):
        status, data = api(
            "POST",
            "followup_request",
            data={
                "allocation_id": public_group_generic_allocation.id,
                "obj_id": public_source.id,
                "purpose": purpose,
                "payload": {
                    "priority": 5,
                    "start_date": "3010-09-01",
                    "end_date": "3012-09-01",
                    "observation_choices": ["sdssg"],
                    "exposure_time": 300,
                    "exposure_counts": 1,
                    "maximum_airmass": 2,
                    "minimum_lunar_distance": 30,
                },
            },
            token=upload_data_token,
        )
        assert status == 200, data
        request_ids[purpose] = data["data"]["id"]

    status, data = api(
        "POST",
        "assignment",
        data={
            "obj_id": public_source.id,
            "run_id": red_transients_run.id,
            "priority": "3",
            "purpose": "classification",
        },
        token=upload_data_token,
    )
    assert status == 200, data
    assignment_id = data["data"]["id"]

    def request_status(purpose):
        status, data = api(
            "GET", f"followup_request/{request_ids[purpose]}", token=upload_data_token
        )
        assert status == 200, data
        return data["data"]["status"]

    follow_up_status = request_status("follow-up")

    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": public_source.id,
            "taxonomy_id": public_taxonomy.id,
            "classification": "Algol",
            "group_ids": [public_group.id],
        },
        token=classification_token,
    )
    assert status == 200, data

    def check_withdrawn():
        assert request_status("classification") == "deleted"
        status, _ = api("GET", f"assignment/{assignment_id}", token=upload_data_token)
        assert status == 400

    retry_until(check_withdrawn)
    assert request_status("follow-up") == follow_up_status


def test_withdrawal_leaves_what_changed_purpose_meanwhile(
    public_group_generic_allocation,
    red_transients_run,
    user,
    public_group,
    public_taxonomy,
    public_source,
    monkeypatch,
):
    from baselayer.app import models as baselayer_models
    from skyportal.facility_apis import GENERICAPI
    from skyportal.handlers.api.followup_request import withdraw_classified_requests
    from skyportal.models import ClassicalAssignment, DBSession
    from skyportal.tests.fixtures import (
        ClassicalAssignmentFactory,
        ClassificationFactory,
        FollowupRequestFactory,
    )

    request_ids = {
        FollowupRequestFactory(
            obj=public_source,
            allocation=public_group_generic_allocation,
            payload={},
            purpose="classification",
            status="submitted",
            requester=user,
            last_modified_by=user,
            target_groups=[public_group],
        ).id
        for _ in range(2)
    }
    assignment_id = ClassicalAssignmentFactory(
        obj=public_source,
        run=red_transients_run,
        purpose="classification",
        requester=user,
        last_modified_by=user,
    ).id
    classification_id = ClassificationFactory(
        obj=public_source,
        taxonomy=public_taxonomy,
        classification="Algol",
        probability=1.0,
        author=user,
        groups=[public_group],
    ).id
    withdrawn_ids = []

    async def delete(request, session, **kwargs):
        withdrawn_ids.append(request.id)
        async with baselayer_models.async_plain_session_factory() as other_session:
            for model, ids in (
                (FollowupRequest, request_ids - {request.id}),
                (ClassicalAssignment, {assignment_id}),
            ):
                await other_session.execute(
                    sa.update(model)
                    .where(model.id.in_(ids))
                    .values(purpose="follow-up")
                )
            await other_session.commit()
        request.status = "deleted"

    monkeypatch.setattr(GENERICAPI, "delete", staticmethod(delete))

    asyncio.run(withdraw_classified_requests([classification_id]))

    DBSession().expire_all()
    assert len(withdrawn_ids) == 1
    (kept_id,) = request_ids - set(withdrawn_ids)
    assert DBSession().get(FollowupRequest, kept_id).status == "submitted"
    assert DBSession().get(ClassicalAssignment, assignment_id) is not None


def test_failed_withdrawal_is_retried(
    public_group_generic_allocation,
    user,
    public_group,
    public_taxonomy,
    public_source,
    monkeypatch,
):
    from services.followup_status_refresh import followup_status_refresh
    from skyportal.facility_apis import GENERICAPI
    from skyportal.handlers.api.followup_request import withdraw_classified_requests
    from skyportal.models import DBSession
    from skyportal.tests.fixtures import ClassificationFactory, FollowupRequestFactory

    init_db(**cfg["database"])  # undo the service's import-time init_db()

    waiting_id, edited_id = (
        FollowupRequestFactory(
            obj=public_source,
            allocation=public_group_generic_allocation,
            payload={},
            purpose="classification",
            status="submitted",
            requester=user,
            last_modified_by=user,
            target_groups=[public_group],
            modified=modified,
        ).id
        for modified in (utcnow_naive(), utcnow_naive() + timedelta(days=1))
    )
    classification_id = ClassificationFactory(
        obj=public_source,
        taxonomy=public_taxonomy,
        classification="Algol",
        probability=1.0,
        author=user,
        groups=[public_group],
    ).id
    attempts = []

    async def delete(request, session, **kwargs):
        attempts.append(request.id)
        if len(attempts) == 1:
            raise ConnectionError("Facility unreachable")
        request.status = "deleted"

    monkeypatch.setattr(GENERICAPI, "delete", staticmethod(delete))

    async def withdraw_then_retry():
        await withdraw_classified_requests([classification_id])
        await followup_status_refresh.retry_withdrawals()

    asyncio.run(withdraw_then_retry())

    DBSession().expire_all()
    assert attempts == [waiting_id, waiting_id]
    assert DBSession().get(FollowupRequest, waiting_id).status == "deleted"
    assert DBSession().get(FollowupRequest, edited_id).status == "submitted"


def test_followup_request_purpose_and_classification_queue(
    public_group_sedm_allocation,
    public_source,
    upload_data_token,
    view_only_token,
):
    from skyportal.models import DBSession

    base_payload = {
        "priority": 5,
        "start_date": "3010-09-01",
        "end_date": "3012-09-01",
        "observation_type": "IFU",
        "exposure_time": 300,
        "maximum_airmass": 2,
        "maximum_fwhm": 1.2,
    }

    # Invalid purpose rejected
    status, _ = api(
        "POST",
        "followup_request",
        data={
            "allocation_id": public_group_sedm_allocation.id,
            "obj_id": public_source.id,
            "purpose": "bogus",
            "payload": base_payload,
        },
        token=upload_data_token,
    )
    assert status == 400

    # Post one classification request and one follow-up request
    status, data = api(
        "POST",
        "followup_request",
        data={
            "allocation_id": public_group_sedm_allocation.id,
            "obj_id": public_source.id,
            "purpose": "classification",
            "payload": base_payload,
        },
        token=upload_data_token,
    )
    assert status == 200, data
    cls_id = data["data"]["id"]

    status, data = api(
        "POST",
        "followup_request",
        data={
            "allocation_id": public_group_sedm_allocation.id,
            "obj_id": public_source.id,
            "purpose": "follow-up",
            "payload": base_payload,
        },
        token=upload_data_token,
    )
    assert status == 200, data
    fu_id = data["data"]["id"]

    # Ensure both are active in the classification queue regardless of mock submit status
    DBSession().execute(
        sa.update(FollowupRequest)
        .where(FollowupRequest.id.in_([cls_id, fu_id]))
        .values(status="submitted")
    )
    DBSession().commit()

    # Filter /api/followup_request by purpose
    status, data = api(
        "GET",
        "followup_request",
        params={"sourceID": public_source.id, "purpose": "classification"},
        token=view_only_token,
    )
    assert status == 200
    cls_ids = {r["id"] for r in data["data"]["followup_requests"]}
    assert cls_id in cls_ids
    assert fu_id not in cls_ids

    # Filter /api/classification_queue by purpose
    status, data = api(
        "GET",
        "classification_queue",
        params={"sourceID": public_source.id, "purpose": "classification"},
        token=view_only_token,
    )
    assert status == 200, data
    queue_sources = {s["obj_id"]: s for s in data["data"]["sources"]}
    assert public_source.id in queue_sources
    queue_items = {
        item["id"]: item
        for item in queue_sources[public_source.id]["items"]
        if item["type"] == "followup_request"
    }
    assert cls_id in queue_items
    assert queue_items[cls_id]["purpose"] == "classification"
    assert fu_id not in queue_items

    # Metadata-only PUT updates and clears purpose without facility API calls
    status, data = api(
        "PUT",
        f"followup_request/{cls_id}",
        data={"purpose": "follow-up"},
        token=upload_data_token,
    )
    assert status == 200, data
    status, data = api("GET", f"followup_request/{cls_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["purpose"] == "follow-up"

    status, data = api(
        "PUT",
        f"followup_request/{cls_id}",
        data={"purpose": None},
        token=upload_data_token,
    )
    assert status == 200, data
    status, data = api("GET", f"followup_request/{cls_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["purpose"] is None


def test_default_followup_request_purpose(
    public_group, public_group_sedm_allocation, super_admin_token
):
    name = f"default-purpose-{uuid.uuid4()}"
    status, data = api(
        "POST",
        "default_followup_request",
        data={
            "allocation_id": public_group_sedm_allocation.id,
            "target_group_ids": [public_group.id],
            "default_followup_name": name,
            "source_filter": {"group_id": public_group.id},
            "purpose": "classification",
            "payload": {
                "priority": 3,
                "observation_type": "IFU",
            },
        },
        token=super_admin_token,
    )
    assert status == 200, data
    dfr_id = data["data"]["id"]

    status, data = api(
        "GET", f"default_followup_request/{dfr_id}", token=super_admin_token
    )
    assert status == 200
    assert data["data"]["purpose"] == "classification"

    status, data = api(
        "PATCH",
        f"default_followup_request/{dfr_id}",
        data={"purpose": "follow-up"},
        token=super_admin_token,
    )
    assert status == 200, data
    status, data = api(
        "GET", f"default_followup_request/{dfr_id}", token=super_admin_token
    )
    assert status == 200
    assert data["data"]["purpose"] == "follow-up"

    status, data = api(
        "PATCH",
        f"default_followup_request/{dfr_id}",
        data={"purpose": None},
        token=super_admin_token,
    )
    assert status == 200, data
    status, data = api(
        "GET", f"default_followup_request/{dfr_id}", token=super_admin_token
    )
    assert status == 200
    assert data["data"]["purpose"] is None


def test_default_followup_request_campaign_link(
    public_group_sedm_allocation, public_group, super_admin_token
):
    from skyportal.models import Broker, DBSession, Filter

    # Create a broker filter so a counterpart-targeted campaign plan can be published
    broker = Broker(
        name=f"test-broker-{uuid.uuid4().hex[:8]}",
        url="https://example.org",
        active=True,
    )
    DBSession().add(broker)
    DBSession().flush()
    broker_filter = Filter(
        name=f"test-filter-{uuid.uuid4().hex[:8]}",
        group_id=public_group.id,
        broker_id=broker.id,
    )
    DBSession().add(broker_filter)
    DBSession().commit()
    filter_id = broker_filter.id

    # 1. Standalone default follow-up request (no campaign_plan_id) still works unchanged
    standalone_name = f"standalone-dfr-{uuid.uuid4()}"
    status, data = api(
        "POST",
        "default_followup_request",
        data={
            "allocation_id": public_group_sedm_allocation.id,
            "target_group_ids": [public_group.id],
            "default_followup_name": standalone_name,
            "source_filter": {"group_id": public_group.id},
            "payload": {"priority": 3, "observation_type": "IFU"},
        },
        token=super_admin_token,
    )
    assert status == 200, data
    standalone_id = data["data"]["id"]

    status, data = api(
        "GET", f"default_followup_request/{standalone_id}", token=super_admin_token
    )
    assert status == 200, data
    assert data["data"]["campaign_plan_id"] is None
    assert data["data"]["campaign_plan"] is None

    # 2. Create a campaign plan and a campaign-linked default follow-up request (omitting source_filter)
    plan_key = f"sedm-gw-{uuid.uuid4().hex[:8]}"
    status, data = api(
        "POST",
        f"campaign_plans/{public_group.id}",
        data={
            "group_id": public_group.id,
            "plan_key": plan_key,
            "trigger_type": "gw",
            "mode": "rehearsal",
            "dry_run": True,
            "broker_filter_ids": [filter_id],
            "steps": [
                {
                    "key": "sedm-char",
                    "phase": "characterization",
                    "request_kind": "followup",
                    "counterpart": "confirmed",
                    "allocation_id": public_group_sedm_allocation.id,
                    "start_minute": 1440,
                    "end_minute": 4320,
                    "payload": {"priority": 3, "observation_type": "IFU"},
                }
            ],
        },
        token=super_admin_token,
    )
    assert status == 200, data
    campaign_plan_id = data["data"]["id"]

    linked_name = f"campaign-dfr-{uuid.uuid4()}"
    status, data = api(
        "POST",
        "default_followup_request",
        data={
            "allocation_id": public_group_sedm_allocation.id,
            "target_group_ids": [public_group.id],
            "default_followup_name": linked_name,
            "campaign_plan_id": campaign_plan_id,
            "payload": {"priority": 3, "observation_type": "IFU"},
        },
        token=super_admin_token,
    )
    assert status == 200, data
    linked_id = data["data"]["id"]

    status, data = api(
        "GET", f"default_followup_request/{linked_id}", token=super_admin_token
    )
    assert status == 200, data
    assert data["data"]["campaign_plan_id"] == campaign_plan_id
    assert data["data"]["campaign_plan"]["plan_key"] == plan_key
    assert data["data"]["source_filter"] == {}

    # PATCH can unlink and relink campaign_plan_id
    status, data = api(
        "PATCH",
        f"default_followup_request/{linked_id}",
        data={"campaign_plan_id": None},
        token=super_admin_token,
    )
    assert status == 200, data
    status, data = api(
        "GET", f"default_followup_request/{linked_id}", token=super_admin_token
    )
    assert status == 200, data
    assert data["data"]["campaign_plan_id"] is None
    assert data["data"]["campaign_plan"] is None

    status, data = api(
        "PATCH",
        f"default_followup_request/{linked_id}",
        data={"campaign_plan_id": campaign_plan_id},
        token=super_admin_token,
    )
    assert status == 200, data

    # 3. Publish a campaign plan step referencing default_followup_request_id (omitting allocation_id)
    status, data = api(
        "POST",
        f"campaign_plans/{public_group.id}",
        data={
            "group_id": public_group.id,
            "plan_key": plan_key,
            "trigger_type": "gw",
            "mode": "rehearsal",
            "dry_run": True,
            "broker_filter_ids": [filter_id],
            "steps": [
                {
                    "key": "sedm-from-default",
                    "phase": "characterization",
                    "request_kind": "followup",
                    "counterpart": "confirmed",
                    "default_followup_request_id": linked_id,
                    "start_minute": 1440,
                    "end_minute": 4320,
                    "payload": {"priority": 5},
                }
            ],
        },
        token=super_admin_token,
    )
    assert status == 200, data
    saved_step = data["data"]["definition"]["steps"][0]
    assert saved_step["allocation_id"] == public_group_sedm_allocation.id
    assert saved_step["default_followup_request_id"] == linked_id
    assert saved_step["payload"]["observation_type"] == "IFU"
    assert saved_step["payload"]["priority"] == 5

    api("DELETE", f"default_followup_request/{standalone_id}", token=super_admin_token)
    api("DELETE", f"default_followup_request/{linked_id}", token=super_admin_token)
