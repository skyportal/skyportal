from playwright.sync_api import expect

from skyportal.tests import api

PAYLOAD = {
    "priority": 5,
    "start_date": "3010-09-01",
    "end_date": "3012-09-01",
    "observation_type": "IFU",
    "exposure_time": 300,
    "maximum_airmass": 2,
    "maximum_fwhm": 1.2,
}


def request_followup(obj_id, allocation_id, token):
    status, data = api(
        "POST",
        "followup_request",
        data={"allocation_id": allocation_id, "obj_id": obj_id, "payload": PAYLOAD},
        token=token,
    )
    assert status == 200, data


def test_another_groups_overlapping_request_is_flagged(
    page,
    user,
    public_source_two_groups,
    public_group2,
    public_group_sedm_allocation,
    public_group2_sedm_allocation,
    upload_data_token,
    upload_data_token_two_groups,
):
    obj_id = public_source_two_groups.id
    request_followup(obj_id, public_group_sedm_allocation.id, upload_data_token)
    request_followup(
        obj_id, public_group2_sedm_allocation.id, upload_data_token_two_groups
    )

    page.goto(f"/become_user/{user.id}")
    page.goto("/followup_requests")

    table = page.get_by_test_id("followup-requests-table")
    expect(table.get_by_text(f"{public_group2.name} on SEDM")).to_be_visible()
    expect(table.get_by_text("1 also scheduled by another group")).to_be_visible()
