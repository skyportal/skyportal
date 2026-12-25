import re
import uuid

import pytest
from playwright.sync_api import expect

from baselayer.app.env import load_env
from skyportal.tests import api

_, cfg = load_env()


def test_public_groups_list(page, user, public_group):
    page.goto(f"/become_user/{user.id}")
    page.goto("/groups")
    expect(page.get_by_test_id("showAllGroupsSwitch")).to_be_visible()
    expect(page.locator(f'//div[@data-id="{public_group.id}"]').first).to_be_visible()


def test_super_admin_groups_list(page, super_admin_user, public_group):
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto("/groups")
    page.get_by_test_id("showAllGroupsSwitch").locator("input").check()
    expect(page.locator(f'//div[@data-id="{public_group.id}"]').first).to_be_visible()


def test_add_new_group(page, super_admin_user, user, super_admin_token):
    test_proj_name = str(uuid.uuid4())
    group_description = str(uuid.uuid4())
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto("/")
    page.reload()
    page.goto("/groups")
    page.get_by_test_id("tour-groups-new").click()
    page.locator('//input[@name="name"]').first.fill(test_proj_name)
    page.locator('//input[@name="description"]').first.fill(group_description)
    page.locator('//*[@id="groupAdminsSelect"]').first.click()
    page.locator(f'//li[contains(text(),"{user.username}")]').first.click()
    # close the (multiple) admins select so its menu overlay stops covering the
    # Create Group button
    page.keyboard.press("Escape")
    page.locator('//button[contains(.,"Create Group")]').first.click()
    page.get_by_test_id("showAllGroupsSwitch").locator("input").check()
    expect(page.get_by_role("gridcell", name=test_proj_name).first).to_be_visible()
    # check for group description
    status, data = api("GET", "groups", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    user_groups = data["data"]["user_groups"]
    for group in user_groups:
        if group["description"] == group_description:
            id = group["id"]
            break
    page.goto(f"/group/{id}")
    expect(page.locator('//*[@data-testid="description"]').first).to_be_visible()
    expect(
        page.locator(f'//*[text()[contains(., "{group_description}")]]').first
    ).to_be_visible()


@pytest.mark.parametrize(
    "checkbox, admin, can_save",
    [
        ("adminCheckbox", True, True),
        (None, False, True),
        ("canSaveCheckbox", False, False),
    ],
)
def test_add_new_group_user(
    page,
    super_admin_user,
    super_admin_token,
    user_no_groups,
    public_group,
    checkbox,
    admin,
    can_save,
):
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto("/groups")
    page.get_by_test_id("showAllGroupsSwitch").locator("input").check()
    page.locator(f'//div[@data-id="{public_group.id}"]').first.click()
    page.locator('//*[@data-testid="addMembersButton"]').first.click()
    page.locator('//div[@data-testid="newGroupUserTextInput"]').first.click()
    page.locator(f'//li[text()="{user_no_groups.username}"]').first.click()
    if checkbox is not None:
        page.locator(f'//*[@data-testid="{checkbox}"]').first.click()
    page.locator('//button[contains(.,"Add user")]').first.click()
    expect(
        page.locator('//*[text()="Successfully added user to group."]').first
    ).to_be_visible()
    page.keyboard.press("Escape")
    expect(
        page.locator(f'//a[contains(.,"{user_no_groups.username}")]').first
    ).to_be_visible()
    admin_box = page.get_by_test_id(f"admin-{user_no_groups.username}").locator("input")
    if admin:
        expect(admin_box).to_be_checked()
    else:
        expect(admin_box).not_to_be_checked()

    status, data = api(
        "GET",
        f"groups/{public_group.id}?includeGroupUsers=true",
        token=super_admin_token,
    )
    group_user = None
    for gu in data["data"]["users"]:
        if gu["id"] == user_no_groups.id:
            group_user = gu
    assert group_user is not None
    assert group_user["admin"] == admin
    assert group_user["can_save"] == can_save


@pytest.mark.flaky(reruns=2)
def test_invite_all_users_from_other_group(
    page, super_admin_user, public_group, public_group2, user, user_group2
):
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto("/groups")
    page.get_by_test_id("showAllGroupsSwitch").locator("input").check()
    expect(
        page.locator(f'//a[contains(.,"{user_group2.username}")]').first
    ).to_be_hidden()
    page.locator(f'//div[@data-id="{public_group.id}"]').first.click()
    page.locator('//*[@data-testid="addMembersButton"]').first.click()
    page.get_by_role("tab", name="Add a group of users").click()
    page.locator('//*[@data-testid="addUsersFromGroupsTextField"]').first.click()
    page.locator(f'//li[text()="{public_group2.name}"]').first.click()
    page.locator('//*[text()="Add users"]').first.click()
    expect(
        page.locator(
            "//*[text()='Successfully added users from specified group(s)']"
        ).first
    ).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(f'//*[text()="{user_group2.username}"]').first).to_be_visible()


def test_delete_group_user(page, super_admin_user, user, public_group):
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto("/groups")
    page.get_by_test_id("showAllGroupsSwitch").locator("input").check()
    page.locator(f'//div[@data-id="{public_group.id}"]').first.click()

    expect(page.locator(f'//a[contains(.,"{user.username}")]').first).to_be_visible()
    page.locator(f'//button[@data-testid="delete-{user.username}"]').first.click()
    page.locator(
        f'//button[@data-testid="confirm-delete-{user.username}"]'
    ).first.click()
    expect(page.locator(f'//a[contains(.,"{user.username}")]').first).to_be_hidden()


@pytest.mark.flaky(reruns=2)
def test_delete_group(page, super_admin_user, user, public_group):
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto("/groups")
    page.get_by_test_id("showAllGroupsSwitch").locator("input").check()
    page.locator(f'//div[@data-id="{public_group.id}"]').first.click()
    page.get_by_role("tab", name="Settings", exact=True).click()
    page.locator('//*[@data-testid="deleteGroupButton"]').first.click()
    page.locator('//button[contains(.,"Confirm")]').first.click()
    page.get_by_test_id("showAllGroupsSwitch").locator("input").check()
    expect(page.locator(f'//div[@data-id="{public_group.id}"]').first).to_be_hidden()


@pytest.mark.flaky(reruns=2)
def test_add_stream_add_delete_filter_group(
    page, super_admin_user, super_admin_token, public_group, public_stream2
):
    status, data = api(
        "POST",
        f"streams/{public_stream2.id}/users",
        data={"user_id": super_admin_user.id},
        token=super_admin_token,
    )
    assert status == 200

    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto("/groups")
    page.get_by_test_id("showAllGroupsSwitch").locator("input").check()
    page.locator(f'//div[@data-id="{public_group.id}"]').first.click()
    page.get_by_role("tab", name="Streams and filters").click()

    # Add stream
    page.locator('//button[contains(.,"Add stream")]').first.click()
    page.locator('//*[@id="alert-stream-select-required"]').first.click()
    page.locator(f'//li[contains(.,"{public_stream2.name}")]').first.click()
    page.locator('//button[@data-testid="add-stream-dialog-submit"]').first.click()

    # add filter (via the per-stream "add filter" button)
    filter_name = str(uuid.uuid4())
    page.locator('//button[@aria-label="add filter"]').first.click()
    page.locator('//input[@name="filter_name"]').first.fill(filter_name)
    page.locator('//button[@data-testid="add-filter-dialog-submit"]').first.click()
    expect(page.locator(f'//h6[contains(.,"{filter_name}")]').first).to_be_visible()

    page.go_back()
    page.get_by_role("tab", name="Streams and filters").click()
    expect(page.locator(f'//span[contains(.,"{filter_name}")]')).to_have_count(1)

    # delete filter
    page.locator('//button[@aria-label="delete filter"]').first.click()
    page.locator('//button[@data-testid="confirmDeletetionButton"]').first.click()
    expect(page.locator(f'//a[contains(.,"{filter_name}")]').first).to_be_hidden()


def test_cannot_add_stream_group_users_cant_access(
    page, super_admin_user, user, public_group, public_stream2
):
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto("/groups")
    page.get_by_test_id("showAllGroupsSwitch").locator("input").check()
    page.locator(f'//div[@data-id="{public_group.id}"]').first.click()
    page.get_by_role("tab", name="Streams and filters").click()

    # Cannot add stream that group members don't have access to
    page.locator('//button[contains(.,"Add stream")]').first.click()
    page.locator('//*[@id="alert-stream-select-required"]').first.click()
    page.locator(f'//li[contains(.,"{public_stream2.name}")]').first.click()
    page.locator('//button[@data-testid="add-stream-dialog-submit"]').first.click()
    expect(
        page.locator(
            f'//*[contains(.,"Not all users have access to stream {public_stream2.name}")]'
        ).first
    ).to_be_visible()


def test_add_new_group_with_auto_accept(
    page, super_admin_user, user, super_admin_token
):
    test_proj_name = str(uuid.uuid4())
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto("/groups")
    page.get_by_test_id("tour-groups-new").click()
    page.locator('//input[@name="name"]').first.fill(test_proj_name)
    page.locator('//*[@data-testid="autoAcceptRequestsCheckbox"]').first.click()
    page.locator('//*[@id="groupAdminsSelect"]').first.click()
    page.locator(f'//li[contains(text(),"{user.username}")]').first.click()
    page.keyboard.press("Escape")
    page.locator('//button[contains(.,"Create Group")]').first.click()
    page.get_by_test_id("showAllGroupsSwitch").locator("input").check()
    expect(page.get_by_role("gridcell", name=test_proj_name).first).to_be_visible()

    status, data = api("GET", "groups", token=super_admin_token)
    assert status == 200
    group = next(g for g in data["data"]["user_groups"] if g["name"] == test_proj_name)
    assert group["auto_accept_requests"] is True


def test_edit_group_toggle_auto_accept(
    page, super_admin_user, public_group, super_admin_token
):
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto(f"/group/{public_group.id}?tab=settings")
    expect(page.get_by_role("heading", name=public_group.name).first).to_be_visible()
    checkbox = page.locator('//*[@data-testid="editAutoAcceptRequestsCheckbox"]').first
    expect(checkbox).to_be_visible()
    checkbox.click()
    page.locator('//*[@data-testid="submitEditGroupButton"]').first.click()
    expect(page.get_by_text("Group updated")).to_be_visible()

    status, data = api("GET", f"groups/{public_group.id}", token=super_admin_token)
    assert status == 200
    assert data["data"]["auto_accept_requests"] is True


def test_group_share_data_dialog(
    page,
    super_admin_user,
    super_admin_token,
    user,
    public_source,
    lris,
    ztf_camera,
):
    from_name = f"ShareFrom-{uuid.uuid4().hex[:8]}"
    to_name = f"ShareTo-{uuid.uuid4().hex[:8]}"

    status, data = api(
        "POST",
        "groups",
        data={"name": from_name, "group_admins": [super_admin_user.id]},
        token=super_admin_token,
    )
    assert status == 200, data
    from_group_id = data["data"]["id"]

    status, data = api(
        "POST",
        "groups",
        data={"name": to_name, "group_admins": [super_admin_user.id]},
        token=super_admin_token,
    )
    assert status == 200, data
    to_group_id = data["data"]["id"]

    # Add regular user as non-admin member of from_group
    status, data = api(
        "POST",
        f"groups/{from_group_id}/users",
        data={"userID": user.id, "admin": False},
        token=super_admin_token,
    )
    assert status == 200, data

    # Upload one spectrum and one photometry point to from_group
    status, data = api(
        "POST",
        "spectrum",
        data={
            "obj_id": public_source.id,
            "observed_at": "2020-05-01T00:00:00",
            "instrument_id": lris.id,
            "wavelengths": [664, 665, 666],
            "fluxes": [1.0, 2.0, 3.0],
            "group_ids": [from_group_id],
        },
        token=super_admin_token,
    )
    assert status == 200, data
    spectrum_id = data["data"]["id"]

    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": str(public_source.id),
            "mjd": 59300.0,
            "instrument_id": ztf_camera.id,
            "flux": 14.0,
            "fluxerr": 0.1,
            "zp": 25.0,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [from_group_id],
        },
        token=super_admin_token,
    )
    assert status == 200, data
    photometry_id = data["data"]["ids"][0]

    # Non-admin member does not see Share data button
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/group/{from_group_id}")
    expect(page.get_by_role("heading", name=from_name).first).to_be_visible()
    expect(page.get_by_test_id("shareGroupDataButton")).to_be_hidden()

    # Admin opens Share data dialog, sees warning, confirms, and shares
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto(f"/group/{from_group_id}")
    expect(page.get_by_test_id("shareGroupDataButton")).to_be_visible()
    page.get_by_test_id("shareGroupDataButton").click()

    expect(page.get_by_test_id("shareGroupDataWarning")).to_be_visible()
    submit_btn = page.get_by_test_id("submitShareGroupDataButton")
    expect(submit_btn).to_be_disabled()

    # Select target group
    page.locator("#shareGroupDataTargetGroupsSelect").click()
    page.get_by_role("option", name=to_name).click()
    # Still disabled until confirmation checkbox is checked
    expect(submit_btn).to_be_disabled()

    page.get_by_test_id("confirmShareGroupDataCheckbox").click()
    expect(submit_btn).to_be_enabled()
    submit_btn.click()

    expect(page.get_by_text(f"from {from_name} with {to_name}")).to_be_visible()

    status, spec_data = api("GET", f"spectra/{spectrum_id}", token=super_admin_token)
    assert status == 200, spec_data
    assert to_group_id in {g["id"] for g in spec_data["data"]["groups"]}

    status, phot_data = api(
        "GET", f"photometry/{photometry_id}", token=super_admin_token
    )
    assert status == 200, phot_data
    assert to_group_id in {g["id"] for g in phot_data["data"]["groups"]}


def test_group_candidates_tab(page, user, public_group, public_candidate):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/group/{public_group.id}")
    expect(page.get_by_role("heading", name=public_group.name).first).to_be_visible()
    expect(page.get_by_test_id("valency-group-report-button")).to_have_text(
        "Group Report"
    )

    candidates_tab = page.get_by_test_id("groupCandidatesTab")
    expect(candidates_tab).to_be_visible()
    candidates_tab.click()

    expect(page).to_have_url(re.compile(rf"/group/{public_group.id}\?tab=candidates$"))
    expect(
        page.locator(f'//a[@data-testid="{public_candidate.id}"]').first
    ).to_be_visible()

    full_page_button = page.get_by_test_id("scanGroupCandidatesButton")
    expect(full_page_button).to_be_visible()
    full_page_button.click()

    expect(page).to_have_url(re.compile(rf"/candidates\?groupIDs={public_group.id}$"))
    expect(
        page.locator(f'//a[@data-testid="{public_candidate.id}"]').first
    ).to_be_visible()
