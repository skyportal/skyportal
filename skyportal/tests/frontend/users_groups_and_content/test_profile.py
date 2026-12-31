import time
import uuid

import pytest
import sqlalchemy as sa
from playwright.sync_api import expect
from tdtax import __version__, taxonomy

from baselayer.app.psa import TornadoStorage
from skyportal.model_util import role_acls
from skyportal.models import DBSession
from skyportal.tests import api, open_preferences_panel, retry_until


def test_token_acls_options_rendering1(page, user):
    """The form offers exactly the ACLs the user's role grants, and no others."""
    page.goto(f"/become_user/{user.id}")
    page.goto("/profile")
    open_preferences_panel(page, "api-tokens")
    granted = len(role_acls["Full user"])
    for i in range(granted):
        expect(page.locator(f'//*[@data-testid="acls[{i}]"]').first).to_be_visible()
    expect(page.locator(f'//*[@data-testid="acls[{granted}]"]').first).to_be_hidden()


def test_token_acls_options_rendering2(page, super_admin_user):
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto("/profile")
    open_preferences_panel(page, "api-tokens")
    for i in range(6):
        expect(page.locator(f'//*[@data-testid="acls[{i}]"]').first).to_be_visible()


def test_add_and_see_realname_in_user_profile(page, user):
    page.goto(f"/become_user/{user.id}")
    page.goto("/profile")
    time.sleep(2)  # give it enough time to load the current profile

    page.locator('//*[@id="editProfileButton"]').first.click()

    first_name = str(uuid.uuid4())
    page.locator('//input[@name="firstName"]').first.fill(first_name)
    last_name = str(uuid.uuid4())
    page.locator('//input[@name="lastName"]').first.fill(last_name)

    page.locator('//*[@id="updateProfileButton"]').first.click()

    expect(
        page.locator(
            f'//*[@id="userRealname"][contains(text(), "{first_name}") and contains(text(), "{last_name}")]'
        ).first
    ).to_be_visible()


def test_add_and_see_affiliations_in_user_profile(page, user):
    page.goto(f"/become_user/{user.id}")
    page.goto("/profile")
    time.sleep(1)

    page.locator('//*[@id="editProfileButton"]').first.click()

    affiliations_entry = page.locator('//input[@name="affiliations"]').first
    affiliation_1 = str(uuid.uuid4())
    affiliations_entry.fill(affiliation_1)
    affiliations_entry.press("Enter")
    affiliation_2 = str(uuid.uuid4())
    affiliations_entry.fill(affiliation_2)
    affiliations_entry.press("Enter")

    page.locator('//*[@id="updateProfileButton"]').first.click()

    expect(
        page.locator(
            f'//*[@id="userAffiliations"]/em[contains(text(), "{affiliation_1}") and contains(text(), "{affiliation_2}")]'
        ).first
    ).to_be_visible()


def test_add_data_to_user_profile(page, user):
    page.goto(f"/become_user/{user.id}")
    page.goto("/profile")
    time.sleep(1)

    page.locator('//*[@id="editProfileButton"]').first.click()

    first_name = str(uuid.uuid4())
    page.locator('//input[@name="firstName"]').first.fill(first_name)
    last_name = str(uuid.uuid4())
    page.locator('//input[@name="lastName"]').first.fill(last_name)

    affiliations_entry = page.locator('//input[@name="affiliations"]').first
    affiliation = str(uuid.uuid4())
    affiliations_entry.fill(affiliation)
    affiliations_entry.press("Enter")

    email = f"{str(uuid.uuid4())[:5]}@hotmail.com"
    page.locator('//input[@name="email"]').first.fill(email)

    phone = "+12128675309"
    page.locator('//input[@name="phone"]').first.fill(phone)

    page.locator('//*[@id="updateProfileButton"]').first.click()


@pytest.mark.flaky(reruns=3)
def test_insufficient_name_entry_in_profile(page, user):
    page.goto(f"/become_user/{user.id}")
    page.goto("/profile")
    time.sleep(1)

    page.locator('//*[@id="editProfileButton"]').first.click()

    page.locator('//input[@name="firstName"]').first.fill("")
    last_name = str(uuid.uuid4())
    page.locator('//input[@name="lastName"]').first.fill(last_name)

    page.locator('//*[@id="updateProfileButton"]').first.click()

    expect(page.locator('//p[@id="firstName_id-helper-text"]').first).to_have_text(
        "Required"
    )


@pytest.mark.flaky(reruns=2)
def test_profile_dropdown(page, user):
    test_add_data_to_user_profile(page, user)

    page.locator("//span[contains(@data-testid, 'avatar')]").first.click()

    expect(
        page.locator("//p[contains(@data-testid, 'firstLastName')]").first
    ).to_be_visible()
    expect(
        page.locator("//p[contains(@data-testid, 'username')]").first
    ).to_be_visible()
    expect(
        page.locator("//a[contains(@data-testid, 'signOutButton')]").first
    ).to_be_visible()


def test_join_auto_join_stream(page, user, super_admin_token):
    # Create a public (auto-join) stream
    stream_name = str(uuid.uuid4())
    status, data = api(
        "POST",
        "streams",
        data={"name": stream_name, "auto_join": True},
        token=super_admin_token,
    )
    assert status == 200
    stream_id = data["data"]["id"]

    page.goto(f"/become_user/{user.id}")
    page.goto("/profile")
    open_preferences_panel(page, "streams")

    join_button = page.locator(f'//*[@data-testid="joinStreamButton{stream_id}"]').first
    expect(join_button).to_be_visible()
    join_button.click()

    # After joining, the stream drops out of the "streams you can join" list
    expect(
        page.locator(f'//*[@data-testid="joinStreamButton{stream_id}"]').first
    ).to_be_hidden()


def add_classification_shortcut(page, user, public_group, taxonomy_token):
    status, _ = api(
        "POST",
        "taxonomy",
        data={
            "name": "test taxonomy" + str(uuid.uuid4()),
            "hierarchy": taxonomy,
            "group_ids": [public_group.id],
            "provenance": f"tdtax_{__version__}",
            "version": __version__,
            "isLatest": True,
        },
        token=taxonomy_token,
    )
    assert status == 200
    page.goto(f"/become_user/{user.id}")
    page.goto("/profile")
    time.sleep(2)  # let the profile load and the taxonomies hydrate
    open_preferences_panel(page, "sources")

    page.locator('//*[@id="classifications-select"]').first.click()
    page.locator('//li[@data-value="AGN"]').first.click()
    expect(page.locator('//span[contains(text(), "AGN")]').first).to_be_visible()
    page.locator('//li[@data-value="AM CVn"]').first.click()
    expect(page.locator('//span[contains(text(), "AM CVn")]').first).to_be_visible()
    page.keyboard.press("Escape")

    shortcut_name = str(uuid.uuid4())
    page.locator('//input[@name="shortcutName"]').first.fill(shortcut_name)

    page.locator('//button[@data-testid="addShortcutButton"]').first.click()
    expect(
        page.locator(f'//span[contains(text(), "{shortcut_name}")]').first
    ).to_be_visible()
    return shortcut_name


@pytest.mark.flaky(reruns=2)
def test_classification_shortcut(page, user, public_group, taxonomy_token):
    shortcut_name = add_classification_shortcut(
        page, user, public_group, taxonomy_token
    )
    page.goto("/candidates")
    page.locator("//button[@data-testid='scanFiltersButton']").first.click()
    page.locator(f'//button[@data-testid="{shortcut_name}"]').first.click()
    expect(page.locator('//span[contains(text(), "AGN")]').first).to_be_visible()
    expect(page.locator('//span[contains(text(), "AM CVn")]').first).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_delete_classification_shortcut(page, user, public_group, taxonomy_token):
    shortcut_name = add_classification_shortcut(
        page, user, public_group, taxonomy_token
    )
    page.locator('//*[contains(@class,"MuiChip-deleteIcon")]').first.click()
    expect(
        page.locator(f'//span[contains(text(), "{shortcut_name}")]').first
    ).to_be_hidden()


def test_public_profile_view_and_shared_fields(page, user, super_admin_user):
    page.goto(f"/become_user/{user.id}")
    page.goto("/profile")
    edit_profile = page.locator("#editProfileButton")
    edit_profile.click()

    first_name = str(uuid.uuid4())
    page.locator('//input[@name="firstName"]').first.fill(first_name)
    affiliation = str(uuid.uuid4())
    affiliations_entry = page.locator('//input[@name="affiliations"]').first
    affiliations_entry.fill(affiliation)
    affiliations_entry.press("Enter")
    page.locator("#updateProfileButton").click()
    # The save re-renders the link when Settings exits edit mode.
    expect(edit_profile).to_be_visible()

    public_profile = page.get_by_test_id("profile-public-view")
    public_profile.click()
    page.wait_for_url(f"**/user/{user.id}")
    expect(
        page.locator(
            f'//*[@id="publicProfileRealname"][contains(text(), "{first_name}")]'
        ).first
    ).to_be_visible()
    expect(page.get_by_text(affiliation).first).to_be_visible()

    page.get_by_test_id("profile-settings-view").click()
    page.locator("#userAffiliations").hover()
    with page.expect_response(
        lambda response: (
            response.url.endswith("/api/internal/profile")
            and response.request.method == "PATCH"
        )
    ) as preferences_update:
        page.get_by_test_id("public-toggle-affiliations").click()
    assert preferences_update.value.ok
    public_profile.click()
    page.wait_for_url(f"**/user/{user.id}")
    expect(page.get_by_text(affiliation)).to_have_count(0)

    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto(f"/user/{user.id}")
    expect(
        page.locator(
            f'//*[@id="publicProfileRealname"][contains(text(), "{first_name}")]'
        ).first
    ).to_be_visible()
    expect(page.get_by_text(affiliation)).to_have_count(0)


def test_set_automatically_visible_photometry(page, user, upload_data_token):
    page.goto(f"/become_user/{user.id}")
    page.goto("/profile")
    open_preferences_panel(page, "plotting")

    page.locator('//*[@id="filterSelectAutomaticallyVisiblePhotometry"]').first.click()
    page.locator('//li[@data-value="2massh"]').first.click()
    page.keyboard.press("Escape")

    def preference_saved():
        status, data = api("GET", "internal/profile", token=upload_data_token)
        assert status == 200
        preferences = data["data"]["preferences"]
        assert preferences.get("automaticallyVisibleFilters") == ["2massh"]

    retry_until(preference_saved, timeout=20)


def test_photometry_buttons_form(page, user, upload_data_token):
    page.goto(f"/become_user/{user.id}")
    page.goto("/profile")
    open_preferences_panel(page, "plotting")

    page.locator('//*[@id="filterSelectPhotometryButtonsForm"]').first.click()
    page.locator('//li[@data-value="2massh"]').first.click()
    page.keyboard.press("Escape")

    photometry_button_name = str(uuid.uuid4())
    page.locator('//input[@name="photometryButtonName"]').first.fill(
        photometry_button_name
    )
    page.locator('//button[@id="addPhotometryButtonButton"]').first.click()
    expect(
        page.locator(f'//span[contains(text(), "{photometry_button_name}")]').first
    ).to_be_visible()

    def button_saved():
        status, data = api("GET", "internal/profile", token=upload_data_token)
        assert status == 200
        buttons = data["data"]["preferences"].get("photometryButtons", {})
        assert buttons.get(photometry_button_name, {}).get("filters") == ["2massh"]

    retry_until(button_saved, timeout=20)


def test_photometry_buttons_form_keeps_input_when_save_fails(page, user):
    page.goto(f"/become_user/{user.id}")
    page.goto("/profile")
    open_preferences_panel(page, "plotting")

    def fail_save(route):
        if route.request.method == "PATCH":
            return route.fulfill(
                json={"status": "error", "message": "Simulated failure"}
            )
        return route.continue_()

    page.route("**/api/internal/profile", fail_save)
    # The page is shared by the whole session, so later tests must save normally
    try:
        page.locator('//*[@id="filterSelectPhotometryButtonsForm"]').first.click()
        page.locator('//li[@data-value="2massh"]').first.click()
        page.keyboard.press("Escape")

        photometry_button_name = str(uuid.uuid4())
        name_input = page.locator('//input[@name="photometryButtonName"]').first
        name_input.fill(photometry_button_name)
        page.locator('//button[@id="addPhotometryButtonButton"]').first.click()
        expect(
            page.locator('//*[contains(text(), "Simulated failure")]').first
        ).to_be_visible()
        expect(name_input).to_have_value(photometry_button_name)
    finally:
        page.unroute("**/api/internal/profile", fail_save)


def test_profile_multiple_same_provider_logins(page, user):
    Login = TornadoStorage.user
    email_gmail = f"user-{uuid.uuid4().hex[:6]}@gmail.com"
    email_umn = f"user-{uuid.uuid4().hex[:6]}@umn.edu"
    try:
        DBSession().add_all(
            [
                Login(
                    user_id=user.id,
                    provider="google-oauth2",
                    uid=f"sub-gmail-{uuid.uuid4().hex[:8]}",
                    extra_data={"email": email_gmail},
                ),
                Login(
                    user_id=user.id,
                    provider="google-oauth2",
                    uid=f"sub-umn-{uuid.uuid4().hex[:8]}",
                    extra_data={"email": email_umn},
                ),
            ]
        )
        DBSession().commit()

        page.goto(f"/become_user/{user.id}")
        page.goto("/profile")

        gmail_chip = page.locator(
            f'.MuiChip-root:has-text("Google · {email_gmail}")'
        ).first
        umn_chip = page.locator(f'.MuiChip-root:has-text("Google · {email_umn}")').first
        expect(gmail_chip).to_be_visible()
        expect(umn_chip).to_be_visible()

        link_another = page.get_by_role("link", name="Link another Google account")
        expect(link_another).to_be_visible()
        expect(link_another).to_have_attribute(
            "href", "/login/google-oauth2/?next=/profile"
        )

        # Unlink the second Google account; the first remains without a delete icon.
        umn_chip.locator(".MuiChip-deleteIcon").click()
        expect(umn_chip).to_be_hidden()
        expect(gmail_chip).to_be_visible()
        expect(gmail_chip.locator(".MuiChip-deleteIcon")).to_have_count(0)
        expect(link_another).to_be_visible()
    finally:
        DBSession().execute(sa.delete(Login).where(Login.user_id == user.id))
        DBSession().commit()
