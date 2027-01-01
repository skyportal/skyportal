import os
import uuid
from datetime import datetime

import pytest
from playwright.sync_api import expect

from baselayer.app.config import load_config
from skyportal.models import DBSession
from skyportal.tests import api, expect_vega_plot
from skyportal.tests.test_util import (
    PLAYWRIGHT_BASE_URL,
    PLAYWRIGHT_DEFAULT_TIMEOUT_MS,
    playwright_login,
)

cfg = load_config()


def open_source_chat(page):
    chat = page.locator('//div[@data-testid="source-chat"]').first
    button = page.locator('//button[@data-testid="source-chat-button"]').first
    expect(chat.or_(button).first).to_be_visible()
    if not chat.is_visible():
        button.click()
    expect(chat).to_be_visible()


def enter_comment_text(page, comment_text, in_chat=True):
    if in_chat:
        open_source_chat(page)
    comment_box = page.locator(
        '//form[@data-testid="comment-form"]//textarea[@name="text"]'
    ).first
    comment_box.click()
    comment_box.fill("")
    if comment_text:
        # type char-by-char so the @-mention autosuggestion fires
        comment_box.press_sequentially(comment_text)


def submit_comment(page):
    page.locator(
        '//form[@data-testid="comment-form"]//*[@name="submitCommentButton"]'
    ).first.click()


def add_comment(page, comment_text, in_chat=True):
    enter_comment_text(page, comment_text, in_chat=in_chat)
    submit_comment(page)


def wait_for_comment_text_found(page, comment_text):
    expect(
        page.locator('//*[@id="comment"]//p', has_text=comment_text.strip()).first
    ).to_be_visible()


def wait_for_comment_display(page, comment_text, in_chat=True):
    # Comments occasionally fail to render on first paint under CI load.
    if in_chat:
        open_source_chat(page)
    try:
        wait_for_comment_text_found(page, comment_text)
    except AssertionError:
        page.reload()
        if in_chat:
            open_source_chat(page)
        else:
            page.locator("//*[@id='expandable-button']").first.click()
        wait_for_comment_text_found(page, comment_text)


def add_comment_and_wait_for_display(page, comment_text, in_chat=True):
    add_comment(page, comment_text, in_chat=in_chat)
    wait_for_comment_display(page, comment_text, in_chat=in_chat)


@pytest.mark.flaky(reruns=2)
def test_public_source_page(page, user, public_source, public_group):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    expect(page.locator(f'//span[text()="{public_group.name}"]').first).to_be_visible()


def test_clear_tns_name(page, user, view_only_user, public_source, super_admin_token):
    source_api = f"sources/{public_source.id}"
    status, _ = api(
        "PATCH",
        source_api,
        token=super_admin_token,
        data={"tns_name": "SN 2002kj", "tns_info": {"objname": "2002kj"}},
    )
    assert status == 200

    tns_chip = page.get_by_test_id("tnsNameChip")

    page.goto(f"/become_user/{view_only_user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(tns_chip).to_have_attribute("href", "https://www.wis-tns.org/object/2002kj")
    page.get_by_test_id("tnsDetailsButton").click()
    expect(page.get_by_role("dialog")).to_be_visible()
    expect(page.get_by_test_id("clearTNSNameButton")).to_have_count(0)

    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    page.get_by_test_id("tnsDetailsButton").click()
    page.get_by_test_id("editTNSNameButton").click()
    page.get_by_test_id("clearTNSNameButton").click()
    page.get_by_test_id("updateTNSNameSubmitButton").click()
    expect(tns_chip).to_have_text("None")

    status, response = api("GET", source_api, token=super_admin_token)
    assert status == 200
    assert response["data"]["tns_name"] is None
    assert response["data"]["tns_info"] is None


@pytest.mark.flaky(reruns=2)
def test_comment_username_autosuggestion(page, user, public_source):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    enter_comment_text(page, f"hey @{user.username[:5]}")
    match_button = (
        f'//button[text()="{user.username} {user.first_name} {user.last_name}"]'
    )
    page.locator(match_button).first.click()
    expect(page.locator(match_button).first).to_be_hidden()
    submit_comment(page)
    wait_for_comment_text_found(page, f"hey @{user.username}")


@pytest.mark.flaky(reruns=2)
def test_comment_user_last_name_autosuggestion(page, user, public_source):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    enter_comment_text(page, f"hey @{user.last_name[:5]}")
    match_button = (
        f'//button[text()="{user.username} {user.first_name} {user.last_name}"]'
    )
    page.locator(match_button).first.click()
    expect(page.locator(match_button).first).to_be_hidden()
    submit_comment(page)
    wait_for_comment_text_found(page, f"hey @{user.username}")


@pytest.mark.flaky(reruns=2)
def test_comment_user_first_name_autosuggestion(page, user, public_source):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    enter_comment_text(page, f"hey @{user.first_name[:5]}")
    match_button = (
        f'//button[text()="{user.username} {user.first_name} {user.last_name}"]'
    )
    page.locator(match_button).first.click()
    expect(page.locator(match_button).first).to_be_hidden()
    submit_comment(page)
    wait_for_comment_text_found(page, f"hey @{user.username}")


@pytest.mark.flaky(reruns=2)
def test_public_source_page_null_z(page, user, public_source, public_group):
    public_source.redshift = None
    DBSession().add(public_source)
    DBSession().commit()

    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    expect(page.locator(f'//span[text()="{public_group.name}"]').first).to_be_visible()


@pytest.mark.flaky(reruns=3)
def test_classifications(page, user, taxonomy_token, public_group, public_source):
    simple = {
        "class": "Cepheid",
        "tags": ["giant/supergiant", "instability strip", "standard candle"],
        "other names": ["Cep", "CEP"],
        "subclasses": [
            {"class": "Anomolous", "other names": ["Anomolous Cepheid", "BLBOO"]},
            {
                "class": "Mult-mode",
                "other names": ["Double-mode Cepheid", "Multi-mode Cepheid", "CEP(B)"],
            },
            {
                "class": "Classical",
                "tags": [],
                "other names": [
                    "Population I Cepheid",
                    "Type I Cepheid",
                    "DCEP",
                    "Delta Cepheid",
                    "Classical Cepheid",
                ],
                "subclasses": [
                    {
                        "class": "Symmetrical",
                        "other names": ["DCEPS", "Delta Cep-type Symmetrical"],
                    }
                ],
            },
        ],
    }

    tax_name = str(uuid.uuid4())
    tax_version = "test0.1"

    status, _ = api(
        "POST",
        "taxonomy",
        data={
            "name": tax_name,
            "hierarchy": simple,
            "group_ids": [public_group.id],
            "version": tax_version,
        },
        token=taxonomy_token,
    )
    assert status == 200

    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()

    classifications_div = page.locator(
        '//div[@data-testid="source-classifications"]'
    ).first
    classifications_div.get_by_test_id("addClassificationButton").click()
    dialog = page.get_by_role("dialog")
    dialog.locator('//div[@id="root_taxonomy"]').first.click()
    page.locator(f'//li[contains(., "{tax_name} ({tax_version})")]').first.click()

    dialog.locator('//*[@id="classification"]').first.click()
    dialog.locator('//*[@id="classification"]').first.fill("Symmetrical")
    page.locator('//div[contains(@id, "Symmetrical")]').first.click()

    dialog.locator('//*[@id="probability"]').first.fill("1")
    dialog.locator("//*[text()='Submit']").first.click()
    expect(page.locator("//*[text()='Classification saved']").first).to_be_visible()

    del_button_xpath = "//button[starts-with(@name, 'deleteClassificationButton')]"
    classifications_div.locator(del_button_xpath).first.click()
    page.locator("//*[text()='Confirm']").first.click()
    expect(classifications_div.locator("//span[text()='100%']").first).to_be_hidden()
    expect(page.locator(f"//span[text()='{tax_name}']").first).to_be_hidden()
    expect(
        page.locator(
            "//span[contains(@class, 'MuiButton-label') and text()='Symmetrical']"
        ).first
    ).to_be_hidden()

    # ensure low probability classifications have a question mark on the label
    classifications_div.get_by_test_id("addClassificationButton").click()
    dialog = page.get_by_role("dialog")
    dialog.locator('//div[@id="root_taxonomy"]').first.click()
    page.locator(f'//li[contains(., "{tax_name} ({tax_version})")]').first.click()

    dialog.locator('//*[@id="classification"]').first.click()
    dialog.locator('//*[@id="classification"]').first.fill("Mult-mode")
    page.locator('//div[contains(@id, "Mult-mode")]').first.click()

    dialog.locator('//*[@id="probability"]').first.fill("0.02")
    dialog.locator("//*[text()='Submit']").first.click()
    expect(page.locator("//*[text()='Classification saved']").first).to_be_visible()

    expect(page.locator("//span[text()='Mult-mode?']").first).to_be_visible()
    expect(classifications_div.locator("//span[text()='2%']").first).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_comments(page, user, public_source):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    comment_text = str(uuid.uuid4())
    add_comment_and_wait_for_display(page, comment_text)


def test_comment_emoji_shortcodes(page, user, public_source, comment_token):
    marker = str(uuid.uuid4())
    text = f"{marker} :smile: at 12:30:45 :notanemoji: :constructor: `:smile:`"
    status, _ = api(
        "POST",
        f"sources/{public_source.id}/comments",
        data={"text": text},
        token=comment_token,
    )
    assert status == 200

    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    open_source_chat(page)
    # a comment posted with a token is a bot comment, hidden by default
    page.locator(
        '//div[@data-testid="source-chat"]//span[text()="Include bots"]'
    ).first.click()
    comment = page.locator('//*[@id="comment"]//p', has_text=marker).first
    # Unknown names and shortcodes inside code are left as written
    expect(comment).to_have_text(
        f"{marker} \U0001f604 at 12:30:45 :notanemoji: :constructor: :smile:"
    )


def test_comment_groups_validation(page, user, public_source, public_group):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()

    comment_text = str(uuid.uuid4())
    add_comment_and_wait_for_display(page, comment_text)

    comment_text = str(uuid.uuid4())
    enter_comment_text(page, comment_text)
    page.locator('//*[@data-testid="customizeGroupsButton"]').first.click()
    page.locator(
        f"//*[@data-testid='commentGroupCheckBox{public_group.id}']"
    ).first.click()
    page.keyboard.press("Escape")
    submit_comment(page)
    wait_for_comment_display(page, comment_text)


@pytest.mark.flaky(reruns=2)
def test_feature_announcement_shown_once(page, user, public_source):
    # Announcements only run for users created before the feature shipped.
    user.created_at = datetime(2020, 1, 1)
    DBSession().add(user)
    DBSession().commit()

    # Own context: the frozen clock would otherwise stay on the shared page.
    context = page.context.browser.new_context(
        base_url=PLAYWRIGHT_BASE_URL, viewport={"width": 1920, "height": 1200}
    )
    context.set_default_timeout(PLAYWRIGHT_DEFAULT_TIMEOUT_MS)
    try:
        own_page = context.new_page()
        # Late enough for the earlier site-wide announcements to have expired.
        own_page.clock.set_fixed_time(datetime(2026, 12, 10))
        playwright_login(own_page)
        own_page.goto(f"/become_user/{user.id}")
        own_page.goto(f"/source/{public_source.id}")
        announcement = own_page.locator('//*[text()="Several quick saves"]').first
        expect(announcement).to_be_visible()
        own_page.locator('//button[text()="Got it"]').first.click()
        expect(announcement).to_be_hidden()

        own_page.reload()
        expect(
            own_page.locator('//div[@data-testid="source-chat"]').first
        ).to_be_visible()
        own_page.wait_for_timeout(2000)
        expect(announcement).to_be_hidden()
    finally:
        context.close()


def test_view_only_user_cannot_comment(page, view_only_user, public_source):
    page.goto(f"/become_user/{view_only_user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    expect(page.locator('//div[@data-testid="source-chat"]').first).to_be_hidden()
    expect(page.locator('//textarea[@name="text"]').first).to_be_hidden()


@pytest.mark.flaky(reruns=2)
def test_delete_comment(page, user, public_source):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    comment_text = str(uuid.uuid4())
    add_comment_and_wait_for_display(page, comment_text)

    comment_p = page.locator(f'//p[text()="{comment_text}"]').first
    expect(comment_p).to_be_visible()
    comment_div = comment_p.locator("xpath=../..")
    comment_id = comment_div.get_attribute("name").split("commentDivSource")[-1]
    comment_div.hover()
    page.locator(f'//*[@name="commentActionsButton{comment_id}"]').first.click()
    page.locator(f'//*[@name="deleteCommentButton{comment_id}"]').first.click()
    expect(comment_p).to_be_hidden()


@pytest.mark.flaky(reruns=2)
def test_regular_user_cannot_delete_unowned_comment(
    page, super_admin_user, user, public_source
):
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    comment_text = str(uuid.uuid4())
    add_comment_and_wait_for_display(page, comment_text)
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    wait_for_comment_display(page, comment_text)
    comment_p = page.locator(f'//p[text()="{comment_text}"]').first
    expect(comment_p).to_be_visible()
    comment_div = comment_p.locator("xpath=../..")
    comment_id = comment_div.get_attribute("name").split("commentDivSource")[-1]
    comment_div.hover()
    expect(
        page.locator(f'//*[@name="deleteCommentButton{comment_id}"]').first
    ).to_be_hidden()


def test_super_user_can_delete_unowned_comment(
    page, super_admin_user, user, public_source
):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    comment_text = str(uuid.uuid4())
    add_comment_and_wait_for_display(page, comment_text)

    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto(f"/source/{public_source.id}")

    wait_for_comment_display(page, comment_text)
    comment_p = page.locator(f'//p[text()="{comment_text}"]').first
    expect(comment_p).to_be_visible()
    comment_div = comment_p.locator("xpath=../..")
    comment_id = comment_div.get_attribute("name").split("commentDivSource")[-1]
    comment_div.hover()
    page.locator(f'//*[@name="commentActionsButton{comment_id}"]').first.click()
    page.locator(f'//*[@name="deleteCommentButton{comment_id}"]').first.click()
    expect(comment_p).to_be_hidden()


def open_starlist(page):
    page.locator('//button[normalize-space(text())="Observing"]').first.click()
    with page.expect_response(lambda r: "/offsets" in r.url) as response_info:
        page.get_by_role("menuitem", name="Show starlist").click()
    if response_info.value.json()["data"]["noffsets"] == 0:
        pytest.skip("Gaia/ZTF offset-star catalog service unavailable")


def test_show_starlist(page, user, public_source):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    open_starlist(page)
    expect(page.locator("//pre[text()[contains(., '_k1')]]").first).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_centroid_plot(
    page, user, public_source, public_group, ztf_camera, upload_data_token
):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")

    expect(page.locator('//div[@id="no-centroid-plot"]').first).to_be_visible()

    discovery_ra = public_source.ra
    discovery_dec = public_source.dec
    status, data = api(
        "POST",
        "photometry?refresh=true",
        data={
            "obj_id": str(public_source.id),
            "mjd": [58000.0, 58001.0, 58002.0],
            "instrument_id": ztf_camera.id,
            "flux": [12.24, 15.24, 12.24],
            "fluxerr": [0.031, 0.029, 0.030],
            "filter": ["ztfg", "ztfg", "ztfg"],
            "zp": [25.0, 30.0, 21.2],
            "magsys": ["ab", "ab", "ab"],
            "ra": [discovery_ra + 0.0001, discovery_ra + 0.0002, discovery_ra + 0.0003],
            "ra_unc": 0.17,
            "dec": [
                discovery_dec + 0.0001,
                discovery_dec + 0.0002,
                discovery_dec + 0.0003,
            ],
            "dec_unc": 0.2,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["ids"]) == 3

    expect(
        page.locator('//div[@id="centroid-plot"]/div[@class="js-plotly-plot"]').first
    ).to_be_visible()


def test_dropdown_facility_change(page, user, public_source):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    open_starlist(page)
    expect(page.locator("//pre[text()[contains(., 'raoffset')]]").first).to_be_visible()
    page.locator('//*[@id="mui-component-select-StarListSelectElement"]').first.click()
    page.locator('//li[@data-value="P200"]').first.click()
    expect(page.locator("//pre[text()[contains(., 'dist')]]").first).to_be_visible()


def test_source_notification(page, user, public_group, public_source):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()

    page.get_by_test_id("sourceNotificationButton").click()
    dialog = page.get_by_role("dialog")
    dialog.locator("//*[@id='selectGroups']").first.click()
    page.locator(f'//div[@data-testid="group_{public_group.id}"]').first.click()
    page.keyboard.press("Escape")
    dialog.locator("//label[@data-testid='soft']").first.click()
    dialog.locator("//button[@data-testid='sendNotificationButton']").first.click()
    expect(
        page.locator("//*[text()='Notification queued up successfully']").first
    ).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_unsave_from_group(
    page, user_two_groups, public_source_two_groups, public_group2
):
    public_source = public_source_two_groups
    page.goto(f"/become_user/{user_two_groups.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    page.locator(f'//*[@data-testid="editGroups_{public_source.id}"]').first.click()
    page.locator(
        f'//*[@data-testid="unsaveGroupCheckbox_{public_group2.id}"]'
    ).first.click()
    page.locator(
        f'//button[@name="editSourceGroupsButton_{public_source.id}"]'
    ).first.click()
    expect(
        page.locator('//*[text()="Source groups updated successfully"]').first
    ).to_be_visible()
    expect(
        page.locator(f'//div[@data-testid="groupChip_{public_group2.id}"]').first
    ).to_be_hidden()


@pytest.mark.flaky(reruns=3)
def test_request_group_to_save_then_save(
    page, user, user_two_groups, public_source, public_group2
):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    page.locator(f'//*[@data-testid="editGroups_{public_source.id}"]').first.click()
    page.locator(
        f'//*[@data-testid="inviteGroupCheckbox_{public_group2.id}"]'
    ).first.click()
    page.locator(
        f'//button[@name="editSourceGroupsButton_{public_source.id}"]'
    ).first.click()
    expect(
        page.locator('//*[text()="Source groups updated successfully"]').first
    ).to_be_visible()
    page.goto(f"/become_user/{user_two_groups.id}")
    page.goto(f"/group_sources/{public_group2.id}")
    page.locator(
        f'//button[@data-testid="saveSourceButton_{public_source.id}"]'
    ).first.click()
    expect(
        page.locator(
            f'//button[@data-testid="saveSourceButton_{public_source.id}"]'
        ).first
    ).to_be_hidden()
    expect(
        page.locator(f"//a[contains(@href, '/source/{public_source.id}')]").first
    ).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_update_redshift_and_history(page, user, public_source):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    page.locator("//*[@data-testid='redshiftChip']").first.click()
    page.locator("//div[@data-testid='updateRedshiftTextfield']//input").first.fill(
        "0.9999"
    )
    page.locator(
        "//div[@data-testid='updateRedshiftErrorTextfield']//input"
    ).first.fill("0.0001")
    page.locator("//button[@data-testid='redshiftType_spectroscopic']").first.click()
    page.locator("//button[@data-testid='updateRedshiftSubmitButton']").first.click()
    expect(
        page.locator("//*[text()='Source redshift successfully updated.']").first
    ).to_be_visible()
    expect(page.locator("//*[contains(., '0.9999')]").first).to_be_visible()
    expect(page.locator("//*[contains(., '0.0001')]").first).to_be_visible()

    page.locator("//*[@data-testid='redshiftChip']").first.click()
    history = "//*[@data-testid='redshiftHistory']"
    expect(
        page.locator(f"{history}//*[text()='0.9999 ± 0.0001']").first
    ).to_be_visible()
    expect(page.locator(f"{history}//*[text()='spec-z']").first).to_be_visible()
    expect(
        page.locator(f"{history}//*[text()='{user.username}']").first
    ).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_update_redshift_and_history_without_error(page, user, public_source):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()
    page.locator("//*[@data-testid='redshiftChip']").first.click()
    page.locator("//div[@data-testid='updateRedshiftTextfield']//input").first.fill(
        "0.9998"
    )
    page.locator("//button[@data-testid='redshiftType_photometric']").first.click()
    page.locator("//button[@data-testid='updateRedshiftSubmitButton']").first.click()
    expect(
        page.locator("//*[text()='Source redshift successfully updated.']").first
    ).to_be_visible()
    expect(page.locator("//*[contains(., '0.9998')]").first).to_be_visible()

    page.locator("//*[@data-testid='redshiftChip']").first.click()
    history = "//*[@data-testid='redshiftHistory']"
    expect(page.locator(f"{history}//*[text()='0.9998']").first).to_be_visible()
    expect(page.locator(f"{history}//*[text()='photo-z']").first).to_be_visible()
    expect(
        page.locator(f"{history}//*[text()='{user.username}']").first
    ).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_set_source_redshift_from_host_popover(page, user, public_source):
    page.route(
        "**/api/brokers/hosts*",
        lambda route: route.fulfill(
            json={
                "status": "success",
                "data": {
                    public_source.id: {
                        "objname": "10995520426219389",
                        "catalog": "LSDR10",
                        "ra": 136.448776419041,
                        "dec": 9.390908129966073,
                        "z": 0.7037,
                        "z_err": 0.0002,
                        "z_type": "spectroscopic",
                        "dist_mpc": None,
                        "sep_arcsec": 0.12,
                        "sep_kpc": None,
                        "d_dlr": 0.11,
                    }
                },
            }
        ),
    )
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()

    host_chip = page.locator("//*[@data-testid='brokerHostChip']").first
    expect(host_chip).to_be_visible()
    host_chip.click()

    set_button = page.locator("//button[@data-testid='setHostRedshiftButton']").first
    expect(set_button).to_be_visible()
    expect(set_button).to_be_enabled()
    expect(set_button).to_have_text("Set as source redshift")
    set_button.click()

    expect(
        page.locator("//*[text()='Source redshift successfully updated.']").first
    ).to_be_visible()
    expect(set_button).to_be_hidden()
    redshift_chip = page.locator("//*[@data-testid='redshiftChip']").first
    expect(redshift_chip).to_contain_text("0.7037 ± 0.0002")
    expect(redshift_chip).to_contain_text("spec-z")

    host_chip.click()
    expect(set_button).to_be_visible()
    expect(set_button).to_be_disabled()
    expect(set_button).to_have_text("Current source redshift")
    page.keyboard.press("Escape")
    expect(set_button).to_be_hidden()

    redshift_chip.click()
    history = "//*[@data-testid='redshiftHistory']"
    expect(
        page.locator(f"{history}//*[text()='0.7037 ± 0.0002']").first
    ).to_be_visible()
    expect(page.locator(f"{history}//*[contains(., 'spec-z')]").first).to_be_visible()
    expect(
        page.locator(f"{history}//*[contains(., 'LSDR10 10995520426219389')]").first
    ).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_obj_page_unsaved_source(public_obj, page, user):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_obj.id}")
    expect(
        page.locator('//div[contains(@data-testid, "groupChip")]').first
    ).to_be_hidden()


@pytest.mark.flaky(reruns=3)
def test_show_photometry_table(public_source, page, user):
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    # Wait for the source page to render before interacting, so a click can't
    # land while the page is still mounting and get dropped (flaky otherwise).
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()

    show_button = page.locator('//*[@data-testid="show-photometry-table-button"]').first
    expect(show_button).to_be_visible()
    photometry_header = page.locator(
        f'//*[contains(text(), "Photometry of {public_source.id}")]'
    ).first
    # The open click occasionally lands during a re-render and gets dropped, so
    # the table never appears; retry the open until its header is visible.
    for _ in range(3):
        show_button.click()
        try:
            expect(photometry_header).to_be_visible(timeout=20000)
            break
        except AssertionError:
            continue
    expect(photometry_header).to_be_visible()

    close_button = page.locator(
        '//*[@data-testid="close-photometry-table-button"]'
    ).first
    expect(close_button).to_be_visible()
    close_button.click()
    expect(close_button).to_be_hidden()


def test_javascript_sexagesimal_conversion(public_source, page, user):
    public_source.ra = 342.0708127
    public_source.dec = 56.1130711
    DBSession().commit()
    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    expect(page.locator('//*[contains(., "22:48:17.00")]').first).to_be_visible()
    expect(page.locator('//*[contains(., "+56:06:47.06")]').first).to_be_visible()
    public_source.ra = 75.6377796
    public_source.dec = 15.606709
    DBSession().commit()
    page.reload()
    expect(page.locator('//*[contains(., "05:02:33.07")]').first).to_be_visible()
    expect(page.locator('//*[contains(., "+15:36:24.15")]').first).to_be_visible()


def test_source_hr_diagram(page, user, public_source, annotation_token):
    page.goto(f"/become_user/{user.id}")

    status, data = api(
        "POST",
        f"sources/{public_source.id}/annotations",
        data={
            "origin": "gaiadr3.gaia_source",
            "data": {"Mag_G": 11.3, "Mag_Bp": 12.8, "Mag_Rp": 11.0, "Plx": 20},
        },
        token=annotation_token,
    )
    assert status == 200

    page.goto(f"/source/{public_source.id}")
    expect(page.locator(f'//h6[text()="{public_source.id}"]').first).to_be_visible()

    # CSS, not XPath: XPath name tests do not match namespaced SVG elements.
    panel = page.locator(f'[data-testid="hr_diagram_{public_source.id}"]')
    expect(panel).to_be_visible()

    # Screenshots are not comparable here (window size, fonts, DPI), so assert
    # on the marks Vega drew.
    expect_vega_plot(panel)
    expect(panel.locator(".role-axis")).not_to_have_count(0)
    expect(panel.locator("[class*='mark-symbol']")).not_to_have_count(0)


@pytest.mark.flaky(reruns=2)
def test_duplicate_sources_render(
    page, public_source, public_group, upload_data_token, user, ztf_camera
):
    obj_id2 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": public_source.ra + 0.0001,
            "dec": public_source.dec + 0.0001,
            "redshift": 3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id2,
            "mjd": 59801.3,
            "instrument_id": ztf_camera.id,
            "filter": "ztfg",
            "group_ids": [public_group.id],
            "mag": 12.4,
            "magerr": 0.3,
            "limiting_mag": 22,
            "magsys": "ab",
        },
        token=upload_data_token,
    )
    assert status == 200

    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    # The duplicate renders as an <a href="/source/{obj_id2}"> link in the
    # "Possible duplicate of:" panel. Target that link directly: a plain
    # text match (//*[contains(text(), obj_id2)]) also resolves the invisible
    # SVG <title> nodes the thumbnails emit, which never become "visible" and
    # made this test very flaky. `source.duplicates` is computed in the source
    # fetch, which can race the become_user session switch on first paint, so
    # reload once and retry if the link has not appeared yet.
    duplicate_link = page.locator(f'//a[contains(@href, "/source/{obj_id2}")]').first
    try:
        expect(duplicate_link).to_be_visible(timeout=30000)
    except AssertionError:
        page.reload()
        expect(duplicate_link).to_be_visible(timeout=30000)
