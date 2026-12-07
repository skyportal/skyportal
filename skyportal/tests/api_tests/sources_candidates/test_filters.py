import uuid

from skyportal.tests import api


def test_filter_list(view_only_token, public_filter):
    status, data = api("GET", "filters", token=view_only_token)
    assert status == 200
    assert data["status"] == "success"
    assert all(k in data["data"][0] for k in ["name", "group_id", "stream_id"])


def test_token_user_retrieving_filter(view_only_token, public_filter):
    status, data = api("GET", f"filters/{public_filter.id}", token=view_only_token)
    assert status == 200
    assert data["status"] == "success"
    assert all(k in data["data"] for k in ["name", "group_id", "stream_id"])


def test_token_user_update_filter(manage_groups_token, public_filter):
    status, data = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"name": "new_name"},
        token=manage_groups_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api("GET", f"filters/{public_filter.id}", token=manage_groups_token)
    assert status == 200
    assert data["status"] == "success"
    assert data["data"]["name"] == "new_name"


def test_cannot_update_filter_group_stream(view_only_token, public_filter):
    status, data = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"group_id": 0},
        token=view_only_token,
    )
    assert status == 403
    assert data["status"] == "error"

    status, data = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"stream_id": 0},
        token=view_only_token,
    )
    assert status == 403
    assert data["status"] == "error"


def test_token_user_post_delete_filter(
    manage_groups_token, group_with_stream, public_stream
):
    status, data = api(
        "POST",
        "filters",
        data={
            "name": str(uuid.uuid4()),
            "stream_id": public_stream.id,
            "group_id": group_with_stream.id,
        },
        token=manage_groups_token,
    )
    assert status == 200
    filter_id = data["data"]["id"]

    status, data = api("GET", f"filters/{filter_id}", token=manage_groups_token)
    assert status == 200
    assert data["data"]["id"] == filter_id

    status, data = api("DELETE", f"filters/{filter_id}", token=manage_groups_token)
    assert status == 200

    status, data = api("GET", f"filters/{filter_id}", token=manage_groups_token)
    assert status == 400
    assert "Cannot find a filter with ID" in data["message"]


def test_post_filter_on_stream_not_in_group(
    manage_groups_token, group_with_stream, public_stream2
):
    status, data = api(
        "POST",
        "filters",
        data={
            "name": str(uuid.uuid4()),
            "stream_id": public_stream2.id,
            "group_id": group_with_stream.id,
        },
        token=manage_groups_token,
    )
    assert status == 400
    assert "is not one of group" in data["message"]


def _force_active(broker_id):
    """Activate a credential-gated broker without the live connection check."""
    import sqlalchemy as sa

    from skyportal.models import Broker, DBSession

    DBSession().execute(
        sa.update(Broker).where(Broker.id == broker_id).values(active=True)
    )
    DBSession().commit()


def _mark_broker_managed(filter_id, broker_id):
    """Point a filter at a broker the way BOOM filter creation does."""
    import sqlalchemy as sa
    from sqlalchemy.orm.attributes import flag_modified

    from skyportal.models import DBSession, Filter

    f = DBSession().scalars(sa.select(Filter).where(Filter.id == filter_id)).first()
    f.altdata = {"boom": {"filter_id": "boom-test-id"}}
    f.broker_id = broker_id
    flag_modified(f, "altdata")
    DBSession().commit()


def test_rename_requires_group_admin(upload_data_token, public_filter):
    """A rename is an admin action even for a user who may otherwise post data."""
    status, data = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"name": f"nope_{uuid.uuid4().hex[:8]}"},
        token=upload_data_token,
    )
    assert status == 403, data
    assert "group admin" in data["message"]


def test_rename_is_blocked_when_the_broker_rename_fails(
    super_admin_token, public_filter
):
    """The local name must not drift from the broker's.

    The broker here is unreachable, so the propagation attempt fails -- and that
    has to abort the whole rename rather than leaving the two names disagreeing.
    """
    status, data = api(
        "POST",
        "brokers",
        data={
            "name": str(uuid.uuid4()),
            "broker_classname": "BOOMBROKER",
            "altdata": {"host": "boom.invalid", "username": "x", "password": "y"},
        },
        token=super_admin_token,
    )
    assert status == 200, data
    broker_id = data["data"]["id"]
    _force_active(broker_id)

    status, data = api("GET", f"filters/{public_filter.id}", token=super_admin_token)
    original_name = data["data"]["name"]

    _mark_broker_managed(public_filter.id, broker_id)

    new_name = f"renamed_{uuid.uuid4().hex[:8]}"
    status, data = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"name": new_name},
        token=super_admin_token,
    )
    assert status == 400, data
    assert "rename" in data["message"].lower()

    status, data = api("GET", f"filters/{public_filter.id}", token=super_admin_token)
    assert data["data"]["name"] == original_name, "local rename outlived the failure"


def test_group_admin_can_rename_filter(group_admin_token, public_filter):
    """The admin gate must not be so tight that it blocks the group's own admin."""
    new_name = f"renamed_by_group_admin_{uuid.uuid4().hex[:8]}"
    status, data = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"name": new_name},
        token=group_admin_token,
    )
    assert status == 200, data

    status, data = api("GET", f"filters/{public_filter.id}", token=group_admin_token)
    assert data["data"]["name"] == new_name


def test_super_admin_can_rename_filter(super_admin_token, public_filter):
    """A system admin needs no group membership to rename."""
    new_name = f"renamed_by_super_admin_{uuid.uuid4().hex[:8]}"
    status, data = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"name": new_name},
        token=super_admin_token,
    )
    assert status == 200, data

    status, data = api("GET", f"filters/{public_filter.id}", token=super_admin_token)
    assert data["data"]["name"] == new_name


def test_delete_requires_group_admin(upload_data_token, public_filter):
    """Deleting a filter drops its candidates too, so it is an admin action."""
    status, data = api("DELETE", f"filters/{public_filter.id}", token=upload_data_token)
    assert status == 403, data
    assert "group admin" in data["message"]

    status, data = api("GET", f"filters/{public_filter.id}", token=upload_data_token)
    assert status == 200


def test_creator_can_delete_own_filter(upload_data_token, public_group, public_stream):
    status, data = api(
        "POST",
        "filters",
        data={
            "name": str(uuid.uuid4()),
            "stream_id": public_stream.id,
            "group_id": public_group.id,
        },
        token=upload_data_token,
    )
    assert status == 200, data
    filter_id = data["data"]["id"]

    status, data = api("DELETE", f"filters/{filter_id}", token=upload_data_token)
    assert status == 200, data


def test_group_admin_can_delete_filter(group_admin_token, public_filter):
    status, data = api("DELETE", f"filters/{public_filter.id}", token=group_admin_token)
    assert status == 200, data

    status, data = api("GET", f"filters/{public_filter.id}", token=group_admin_token)
    assert status == 400


def test_update_filter_autosave(manage_groups_token, public_filter):
    """Ingestion honours the autosave column, so the API must be able to set it."""
    status, data = api("GET", f"filters/{public_filter.id}", token=manage_groups_token)
    assert status == 200
    assert data["data"]["autosave"] is False

    status, _ = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"autosave": True},
        token=manage_groups_token,
    )
    assert status == 200

    status, data = api("GET", f"filters/{public_filter.id}", token=manage_groups_token)
    assert status == 200
    assert data["data"]["autosave"] is True

    status, _ = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"autosave": False},
        token=manage_groups_token,
    )
    assert status == 200
    status, data = api("GET", f"filters/{public_filter.id}", token=manage_groups_token)
    assert data["data"]["autosave"] is False


def test_update_filter_autosave_writes_no_altdata_mirror(
    manage_groups_token, public_filter
):
    """The column is the only store: nothing mirrors it into altdata, where it
    could drift and let a filter auto-save while the UI shows it off."""
    status, _ = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"autosave": True},
        token=manage_groups_token,
    )
    assert status == 200

    status, data = api("GET", f"filters/{public_filter.id}", token=manage_groups_token)
    assert status == 200
    assert data["data"]["autosave"] is True
    assert "autoSave" not in (data["data"].get("altdata") or {})


def test_attach_a_broker_to_an_existing_filter(super_admin_token, public_filter):
    """A filter created without a broker can be given one.

    Without this the only repair is recreating the filter: POST takes broker_id
    but PATCH used to reject it, and a filter with no broker is never ingested.
    """
    status, data = api("GET", f"filters/{public_filter.id}", token=super_admin_token)
    assert status == 200, data
    assert data["data"].get("broker_id") is None, "fixture already has a broker"

    name = str(uuid.uuid4())
    status, data = api(
        "POST",
        "brokers",
        data={
            "name": name,
            "broker_classname": "GENERICBROKER",
            "altdata": {"base_url": "https://broker.test", "token": "secret"},
        },
        token=super_admin_token,
    )
    assert status == 200, data
    broker_id = data["data"]["id"]

    status, data = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"broker_id": broker_id},
        token=super_admin_token,
    )
    assert status == 200, data

    status, data = api("GET", f"filters/{public_filter.id}", token=super_admin_token)
    assert status == 200, data
    assert data["data"]["broker_id"] == broker_id

    # moving it again would orphan whatever the first broker holds for it
    status, data = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"broker_id": broker_id + 1},
        token=super_admin_token,
    )
    assert status == 400, data

    # the same broker is a no-op, not an error
    status, data = api(
        "PATCH",
        f"filters/{public_filter.id}",
        data={"broker_id": broker_id},
        token=super_admin_token,
    )
    assert status == 200, data


def test_attach_an_unknown_broker_to_a_filter(super_admin_token, public_filter2):
    status, data = api(
        "PATCH",
        f"filters/{public_filter2.id}",
        data={"broker_id": 10**7},
        token=super_admin_token,
    )
    assert status == 400, data
