from skyportal.tests import api


def test_source_allocation_trigger_decisions(
    public_source,
    public_group_generic_allocation,
    public_group2_sedm_allocation,
    super_admin_token,
    view_only_token,
    view_only_token_no_groups,
):
    allocation_id = public_group_generic_allocation.id
    collection = f"sources/{public_source.id}/triggers"
    url = f"{collection}/{allocation_id}"

    status, data = api("GET", collection, token=view_only_token_no_groups)
    assert status == 404, data
    status, data = api("PUT", url, data={"triggered": True}, token=view_only_token)
    assert status in (401, 403), data

    for triggered in (True, True, False):
        status, data = api(
            "PUT", url, data={"triggered": triggered}, token=super_admin_token
        )
        assert status == 200, data
        status, data = api("GET", collection, token=view_only_token)
        assert status == 200, data
        assert data["data"] == [
            {"allocation_id": allocation_id, "triggered": triggered}
        ]

    private_url = f"{collection}/{public_group2_sedm_allocation.id}"
    status, data = api(
        "PUT", private_url, data={"triggered": True}, token=super_admin_token
    )
    assert status == 200, data
    status, data = api("GET", private_url, token=view_only_token)
    assert status == 200, data
    assert data["data"] == []

    status, data = api("DELETE", url, token=super_admin_token)
    assert status == 200, data
    status, data = api("GET", collection, token=view_only_token)
    assert status == 200, data
    assert data["data"] == []
