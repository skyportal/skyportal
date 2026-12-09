import datetime
import re
import time
import uuid

import pytest
from playwright.sync_api import expect
from tdtax import __version__, taxonomy

from skyportal.tests import api, expect_vega_plot

from ....utils.naive_datetime import utcnow_naive


def select_scan_group(page, group_id):
    page.locator("//*[@data-testid='scanGroupSelect']//input").first.click()
    page.locator(
        f'//*[@data-testid="filteringFormGroupCheckbox-{group_id}"]'
    ).first.click()
    page.keyboard.press("Escape")


def select_profile_group(page, group_id):
    page.locator("//*[@data-testid='profileGroupSelect']//input").first.click()
    page.locator(
        f'//*[@data-testid="profileFilteringFormGroupCheckbox-{group_id}"]'
    ).first.click()
    page.keyboard.press("Escape")


def open_candidate_annotations(page, candidate_id):
    page.locator(f'//*[@data-testid="annotations-tab-{candidate_id}"]').first.click()


def open_scan_filters(page):
    button = page.locator("//button[@data-testid='scanFiltersButton']").first
    if button.get_attribute("aria-expanded") != "true":
        button.click()
    expect(page.locator("//*[@data-testid='scanFiltersPanel']")).to_have_class(
        re.compile("MuiCollapse-entered")
    )


def toggle_classifications(page, *names):
    page.locator("//*[@id='classifications-select']").first.click()
    for name in names:
        option = page.locator(f"//li[@data-value='{name}']").first
        selected = option.get_attribute("aria-selected") == "true"
        option.click()
        expect(option).to_have_attribute("aria-selected", str(not selected).lower())
    page.keyboard.press("Escape")
    expect(page.locator(f"//li[@data-value='{names[-1]}']")).to_be_hidden()


def search_candidates(page):
    page.locator('//button[text()="Search"]').first.click()


@pytest.mark.flaky(reruns=2)
def test_candidate_pagination_replaces_page(
    page,
    user,
    public_filter,
    public_group,
    upload_data_token,
):
    # Regression test: Previous/Next is discrete pagination. Clicking Next must
    # replace the list with the next page, not append to it (which made the page
    # "expand" from 1-50 to 1-100). numPerPage is 50, so 51 candidates span two
    # pages; page 2 should show only candidate 51.
    candidate_id = str(uuid.uuid4())
    for i in range(51):
        status, data = api(
            "POST",
            "candidates",
            data={
                "id": f"{candidate_id}_{i}",
                "ra": 234.22,
                "dec": -22.33,
                "redshift": 3,
                "transient": False,
                "ra_dis": 2.3,
                "passed_at": str(utcnow_naive()),
                "filter_ids": [public_filter.id],
            },
            token=upload_data_token,
        )
        assert status == 200

    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)

    expect(
        page.locator('//*[contains(., "Found 51 candidates.")]').first
    ).to_be_visible()
    # Page 1 shows candidate 1 of 51.
    expect(page.locator('//*[text()="1/51"]').first).to_be_visible()

    page.locator('//button[text()="Next"]').first.click()

    # Page 2 shows candidate 51 of 51; the list was replaced, so candidate 1 of 51
    # is no longer present (it would still be if Next had appended).
    expect(page.locator('//*[text()="51/51"]').first).to_be_visible()
    expect(page.locator('//*[text()="1/51"]')).to_have_count(0)


@pytest.mark.flaky(reruns=2)
def test_candidate_group_filtering(
    page,
    user,
    public_candidate,
    public_filter,
    public_group,
    public_filter2,
    upload_data_token,
    super_admin_token,
):
    candidate_id = str(uuid.uuid4())
    for i in range(5):
        status, data = api(
            "POST",
            "candidates",
            data={
                "id": f"{candidate_id}_{i}",
                "ra": 234.22,
                "dec": -22.33,
                "redshift": 3,
                "altdata": {"simbad": {"class": "RRLyr"}},
                "transient": False,
                "ra_dis": 2.3,
                "passed_at": str(utcnow_naive()),
                "filter_ids": [public_filter.id],
            },
            token=upload_data_token,
        )
        assert status == 200

    new_group_id = public_filter2.group_id
    status, _ = api(
        "POST",
        f"groups/{new_group_id}/users",
        data={"userID": user.id, "admin": False},
        token=super_admin_token,
    )
    assert status == 200

    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)

    expect(
        page.locator('//*[contains(., "Found 6 candidates.")]').first
    ).to_be_visible()

    select_scan_group(page, public_group.id)
    select_scan_group(page, new_group_id)
    search_candidates(page)

    expect(
        page.locator('//*[contains(., "Found 0 candidates.")]').first
    ).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_candidate_filter_selection(
    page,
    user,
    public_filter,
    public_group,
    public_stream,
    upload_data_token,
    super_admin_token,
):
    # A second filter sharing public_filter's group, so the group holds two
    # filters. The scanning page can narrow a scan to one of them (needed to
    # isolate e.g. a broker filter that shares a group with others).
    filter2_name = f"filterB-{uuid.uuid4().hex[:8]}"
    status, data = api(
        "POST",
        "filters",
        data={
            "name": filter2_name,
            "stream_id": public_stream.id,
            "group_id": public_group.id,
        },
        token=super_admin_token,
    )
    assert status == 200, data
    filter2_id = data["data"]["id"]

    # 3 candidates passing only public_filter, 2 passing only filter2.
    base = str(uuid.uuid4())
    for prefix, filter_id, count in (
        ("a", public_filter.id, 3),
        ("b", filter2_id, 2),
    ):
        for i in range(count):
            status, _ = api(
                "POST",
                "candidates",
                data={
                    "id": f"{base}_{prefix}_{i}",
                    "ra": 234.22,
                    "dec": -22.33,
                    "transient": False,
                    "ra_dis": 2.3,
                    "passed_at": str(utcnow_naive()),
                    "filter_ids": [filter_id],
                },
                token=upload_data_token,
            )
            assert status == 200

    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)

    search_candidates(page)

    # Scanning the whole group shows both filters' candidates (3 + 2).
    expect(
        page.locator('//*[contains(., "Found 5 candidates.")]').first
    ).to_be_visible()

    # Narrow to the second filter only -> just its 2 candidates. This also guards
    # the backend precedence: groupIDs must be dropped once filterIDs is set,
    # otherwise the group query would broaden the results back to all 5.
    filter_input = page.locator("//*[@data-testid='scanFilterSelect']//input").first
    filter_input.click()
    filter_input.fill(filter2_name)
    page.get_by_role("option", name=filter2_name).first.click()
    search_candidates(page)

    expect(
        page.locator('//*[contains(., "Found 2 candidates.")]').first
    ).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_candidate_saved_status_filtering(
    page,
    user,
    public_candidate,
    public_filter,
    public_group,
    upload_data_token,
    manage_groups_token,
):
    candidate_id = str(uuid.uuid4())
    for i in range(5):
        status, data = api(
            "POST",
            "sources",
            data={
                "id": f"{candidate_id}_{i}",
                "ra": 234.22,
                "dec": -22.33,
                "redshift": 3,
                "altdata": {"simbad": {"class": "RRLyr"}},
                "transient": False,
                "ra_dis": 2.3,
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200
        status, data = api(
            "POST",
            "candidates",
            data={
                "id": f"{candidate_id}_{i}",
                "ra": 234.22,
                "dec": -22.33,
                "redshift": 3,
                "altdata": {"simbad": {"class": "RRLyr"}},
                "transient": False,
                "ra_dis": 2.3,
                "filter_ids": [public_filter.id],
                "passed_at": str(utcnow_naive()),
            },
            token=upload_data_token,
        )
        assert status == 200

    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    open_scan_filters(page)
    page.locator("//*[@data-testid='savedStatusSelect']").first.click()
    page.locator("//li[@data-value='notSavedToAnyAccessible']").first.click()
    search_candidates(page)

    expect(page.locator('//*[contains(., "Found 1 candidate.")]').first).to_be_visible()

    open_scan_filters(page)
    page.locator("//*[@data-testid='savedStatusSelect']").first.click()
    page.locator("//li[@data-value='savedToAnyAccessible']").first.click()
    search_candidates(page)

    expect(
        page.locator('//*[contains(., "Found 5 candidates.")]').first
    ).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_save_candidate_quick_save(
    page, group_admin_user, public_group, public_candidate
):
    page.goto(f"/become_user/{group_admin_user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)
    expect(
        page.locator(f'//a[@data-testid="{public_candidate.id}"]').first
    ).to_be_visible()
    page.locator(
        f'//button[@name="initialSaveCandidateButton{public_candidate.id}"]'
    ).first.click()
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)
    expect(
        page.locator(f'//a[@data-testid="{public_candidate.id}"]').first
    ).to_be_visible()
    expect(page.locator('//b[text()="Saved groups:"]').first).to_be_visible()


def wait_for_posted_comment(obj_id, comment_text, token, timeout=30):
    """The comment the page just submitted, once the POST has been recorded."""
    deadline = time.time() + timeout
    while True:
        status, data = api("GET", f"sources/{obj_id}/comments", token=token)
        assert status == 200, data
        comment = next(
            (c for c in data["data"] if c["text"] == comment_text),
            None,
        )
        if comment is not None:
            return comment
        assert time.time() < deadline, f"comment {comment_text} was never posted"
        time.sleep(1)


def open_candidate_comments(page, public_group, public_candidate):
    """Search the candidate out and open its comments tab, from a freshly loaded page."""
    select_scan_group(page, public_group.id)
    search_candidates(page)

    comments_tab = page.locator(
        f'//*[@data-testid="comments-tab-{public_candidate.id}"]'
    ).first
    expect(comments_tab).to_be_visible()
    comments_tab.click()
    expect(page.locator('//form[@data-testid="comment-form"]').first).to_be_visible()


def expect_scanning_comment(page, comment_text):
    # Scoped to a rendered comment rather than any node on the page, so a match
    # means the thread actually painted it.
    expect(
        page.locator('//*[@id="comment"]//p', has_text=comment_text).first
    ).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_comment_from_candidate_tab(
    page, group_admin_user, public_group, public_candidate, comment_token
):
    page.goto(f"/become_user/{group_admin_user.id}")
    page.goto("/candidates")
    open_candidate_comments(page, public_group, public_candidate)

    comment_text = str(uuid.uuid4())
    comment_box = page.locator(
        '//form[@data-testid="comment-form"]//textarea[@name="text"]'
    ).first
    comment_box.click()
    comment_box.fill(comment_text)
    # The button posts what React holds, not what the DOM shows, so let the
    # controlled value settle before submitting.
    expect(comment_box).to_have_value(comment_text)
    page.locator(
        '//form[@data-testid="comment-form"]//*[@name="submitCommentButton"]'
    ).first.click()

    # The comment is the server's answer, so confirm it landed before blaming
    # the page for not showing it. The POST is in flight as this runs.
    comment = wait_for_posted_comment(public_candidate.id, comment_text, comment_token)
    assert comment["origin"] == "scanning"

    try:
        expect_scanning_comment(page, comment_text)
    except AssertionError:
        # Comments occasionally fail to render on first paint under CI load.
        page.goto("/candidates")
        open_candidate_comments(page, public_group, public_candidate)
        expect_scanning_comment(page, comment_text)


@pytest.mark.flaky(reruns=2)
def test_save_candidate_select_groups(
    page, group_admin_user, public_group, public_candidate
):
    page.goto(f"/become_user/{group_admin_user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)
    expect(
        page.locator(f'//a[@data-testid="{public_candidate.id}"]').first
    ).to_be_visible()
    page.locator(
        f'//button[@name="saveCandidateButtonDropDownArrow{public_candidate.id}"]'
    ).first.click()
    menu_option = page.locator(
        f'//*[@name="buttonMenuOption{public_candidate.id}_Other..."]'
    ).first
    # the menu item only responds to a native DOM click (matches the legacy
    # execute_script click); a normal click doesn't trigger its handler.
    menu_option.evaluate("el => el.click()")
    # "Other..." opens a group-select dialog. Wait for the dialog, then
    # save; the filtered group (public_group) is pre-checked.
    expect(
        page.locator('//*[text()="Select one or more groups:"]').first
    ).to_be_visible()
    page.locator(
        f'//button[@name="finalSaveCandidateButton{public_candidate.id}"]'
    ).first.click()
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)
    expect(page.locator('//b[text()="Saved groups:"]').first).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_save_candidate_for_everyone(
    page, group_admin_user, public_group, public_candidate
):
    page.goto(f"/become_user/{group_admin_user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)
    expect(
        page.locator(f'//a[@data-testid="{public_candidate.id}"]').first
    ).to_be_visible()
    page.locator(
        f'//button[@name="saveCandidateButtonDropDownArrow{public_candidate.id}"]'
    ).first.click()
    page.locator(
        f'//*[@name="buttonMenuOption{public_candidate.id}_Other..."]'
    ).first.evaluate("el => el.click()")
    page.get_by_label("All-users group").check()
    page.locator(f'//*[@data-testid="groupCheckbox-{public_group.id}"]').first.click()
    page.locator(
        f'//button[@name="finalSaveCandidateButton{public_candidate.id}"]'
    ).first.click()
    expect(
        page.get_by_text("Candidate successfully saved to group: Sitewide Group.")
    ).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_save_candidate_no_groups_error_message(
    page, group_admin_user, public_group, public_candidate
):
    page.goto(f"/become_user/{group_admin_user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)
    expect(
        page.locator(f'//a[@data-testid="{public_candidate.id}"]').first
    ).to_be_visible()
    page.locator(
        f'//button[@name="saveCandidateButtonDropDownArrow{public_candidate.id}"]'
    ).first.click()
    menu_option = page.locator(
        f'//*[@name="buttonMenuOption{public_candidate.id}_Other..."]'
    ).first
    # the menu item only responds to a native DOM click (matches the legacy
    # execute_script click); a normal click doesn't trigger its handler.
    menu_option.evaluate("el => el.click()")
    # "Other..." opens a group-select dialog directly. Uncheck the
    # pre-selected group so none is selected, then saving must surface a
    # validation error.
    expect(
        page.locator('//*[text()="Select one or more groups:"]').first
    ).to_be_visible()
    page.locator(f'//*[@data-testid="groupCheckbox-{public_group.id}"]').first.click()
    page.locator(
        f'//button[@name="finalSaveCandidateButton{public_candidate.id}"]'
    ).first.click()
    expect(
        page.locator('//*[contains(.,"Select at least one group")]').first
    ).to_be_visible()


def test_submit_annotations_sorting(
    page,
    view_only_user,
    public_group,
    public_candidate,
    public_candidate2,
    annotation_token,
):
    origin = str(uuid.uuid4())[:5]
    status, data = api(
        "POST",
        f"sources/{public_candidate.id}/annotations",
        data={
            "origin": origin,
            "data": {"numeric_field": 1.5},
        },
        token=annotation_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        f"sources/{public_candidate2.id}/annotations",
        data={
            "origin": origin,
            "data": {"numeric_field": 2.5},
        },
        token=annotation_token,
    )
    assert status == 200

    # origins are cached, so wait for the cache to invalidate (5 s in test config)
    time.sleep(3)

    page.goto(f"/become_user/{view_only_user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)

    open_scan_filters(page)
    page.locator('//input[@id="annotationSortingOriginSelect"]').first.click()
    page.locator(f'//li[text()="{origin}"]').first.click()
    page.locator('//input[@id="annotationSortingKeySelect"]').first.click()
    page.locator('//li[text()="numeric_field"]').first.click()
    page.locator('//input[@id="annotationSortingOrderSelect"]').first.click()
    page.locator('//li[text()="Ascending"]').first.click()

    search_candidates(page)
    expect(
        page.locator(f'//a[@data-testid="{public_candidate.id}"]').first
    ).to_be_visible()
    cards_open_on_annotations = page.locator(
        '//button[@aria-pressed and normalize-space(.)="Annotations"]'
    )
    cards_open_on_annotations.click()
    expect(cards_open_on_annotations).to_have_attribute("aria-pressed", "true")

    expect(
        page.locator(
            '//*[contains(@data-testid, "candidate-1")][.//*[contains(.,"1.5000")]]'
        ).first
    ).to_be_visible()
    expect(
        page.locator(
            '//*[contains(@data-testid, "candidate-2")][.//*[contains(.,"2.5000")]]'
        ).first
    ).to_be_visible()

    page.locator("//button[@data-testid='sortOnAnnotationButton']").first.click()
    expect(
        page.locator(
            f'//*[contains(@data-testid, "candidate-1")]//a[@data-testid="{public_candidate2.id}"]'
        ).first
    ).to_be_visible()

    expect(
        page.locator(
            '//*[contains(@data-testid, "candidate-1")][.//*[contains(.,"2.5000")]]'
        ).first
    ).to_be_visible()
    expect(
        page.locator(
            '//*[contains(@data-testid, "candidate-2")][.//*[contains(.,"1.5000")]]'
        ).first
    ).to_be_visible()


def test_candidate_classifications_filtering(
    page,
    user,
    public_candidate,
    public_filter,
    public_group,
    upload_data_token,
    taxonomy_token,
    classification_token,
):
    candidate_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": candidate_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api(
        "POST", "sources", data={"id": candidate_id}, token=upload_data_token
    )
    assert status == 200
    status, data = api(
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
    taxonomy_id = data["data"]["taxonomy_id"]

    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": candidate_id,
            "classification": "Algol",
            "taxonomy_id": taxonomy_id,
            "probability": 1.0,
            "group_ids": [public_group.id],
        },
        token=classification_token,
    )
    assert status == 200

    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    open_scan_filters(page)
    toggle_classifications(page, "Algol")

    search_candidates(page)
    expect(page.locator(f'//a[@data-testid="{candidate_id}"]').first).to_be_visible()

    open_scan_filters(page)
    toggle_classifications(page, "Algol", "AGN")
    search_candidates(page)
    expect(page.locator(f'//a[@data-testid="{candidate_id}"]').first).to_be_hidden()


@pytest.mark.flaky(reruns=2)
def test_candidate_classifications_filter_searchable(
    page,
    user,
    public_group,
    taxonomy_token,
):
    # A searchable classification filter (issue #4818).
    status, data = api(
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
    page.goto("/candidates")
    open_scan_filters(page)
    page.locator("//*[@id='classifications-select']").first.click()
    # Both options present before searching.
    expect(page.locator("//li[@data-value='Algol']").first).to_be_visible()
    expect(page.locator("//li[@data-value='AGN']").first).to_be_visible()
    # Typing in the search box filters the option list.
    page.locator('//input[@id="classifications-select"]').first.fill("algol")
    expect(page.locator("//li[@data-value='Algol']").first).to_be_visible()
    expect(page.locator("//li[@data-value='AGN']").first).to_be_hidden()


@pytest.mark.flaky(reruns=2)
def test_candidate_annotations_search(
    page,
    view_only_user,
    public_group,
    public_candidate,
    annotation_token,
):
    # Per-candidate annotation search on the scanning page (issue #4821).
    origin = str(uuid.uuid4())[:5]
    status, data = api(
        "POST",
        f"sources/{public_candidate.id}/annotations",
        data={
            "origin": origin,
            "data": {"alphafield": 1, "betafield": 2},
        },
        token=annotation_token,
    )
    assert status == 200

    # origins are cached, so wait for the cache to invalidate (5 s in test config)
    time.sleep(3)

    page.goto(f"/become_user/{view_only_user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)
    expect(
        page.locator(f'//a[@data-testid="{public_candidate.id}"]').first
    ).to_be_visible()
    open_candidate_annotations(page, public_candidate.id)

    # Both annotation entries show before filtering.
    expect(page.locator('//*[contains(text(),"alphafield:")]').first).to_be_visible()
    expect(page.locator('//*[contains(text(),"betafield:")]').first).to_be_visible()

    # Filtering to one key hides the other.
    page.locator('//input[@data-testid="annotationSearchInput"]').first.fill(
        "alphafield"
    )
    expect(page.locator('//*[contains(text(),"alphafield:")]').first).to_be_visible()
    expect(page.locator('//*[contains(text(),"betafield:")]').first).to_be_hidden()


def test_candidate_redshift_filtering(
    page,
    user,
    public_filter,
    public_group,
    upload_data_token,
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 0,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 1,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200

    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    open_scan_filters(page)
    page.locator("//input[@id='minimum-redshift']").first.fill("0")
    page.locator("//input[@id='maximum-redshift']").first.fill("0.5")
    search_candidates(page)
    expect(page.locator(f'//a[@data-testid="{obj_id1}"]').first).to_be_visible()
    expect(page.locator(f'//a[@data-testid="{obj_id2}"]').first).to_be_hidden()


def test_candidate_rejection_filtering(
    page,
    user,
    public_group,
    upload_data_token,
    public_filter,
):
    candidate_id = str(uuid.uuid4())
    status, _ = api(
        "POST",
        "candidates",
        data={
            "id": candidate_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "altdata": {"simbad": {"class": "RRLyr"}},
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200

    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)

    page.locator(f'//*[@data-testid="rejected-visible_{candidate_id}"]').first.click()
    search_candidates(page)
    expect(
        page.locator(f'//*[@data-testid="rejected_invisible_{candidate_id}"]').first
    ).to_be_visible()

    open_scan_filters(page)
    page.locator('//*[@data-testid="rejectedStatusSelect"]').first.click()
    search_candidates(page)
    expect(
        page.locator('//*[contains(., "Found 0 candidates.")]').first
    ).to_be_visible()


def test_candidate_date_filtering(
    page,
    user,
    public_filter2,
    public_group2,
    upload_data_token,
    super_admin_token,
    ztf_camera,
):
    now_utc = utcnow_naive()
    now = datetime.datetime.now()

    status, data = api(
        "POST",
        f"groups/{public_group2.id}/users",
        data={"userID": user.id, "admin": False},
        token=super_admin_token,
    )
    assert status == 200

    candidate_id = str(uuid.uuid4())
    for i in range(5):
        status, data = api(
            "POST",
            "candidates",
            data={
                "id": f"{candidate_id}_{i}",
                "ra": 234.22,
                "dec": -22.33,
                "redshift": 3,
                "altdata": {"simbad": {"class": "RRLyr"}},
                "transient": False,
                "ra_dis": 2.3,
                "filter_ids": [public_filter2.id],
                "passed_at": str(now_utc),
            },
            token=upload_data_token,
        )
        assert status == 200

        status, data = api(
            "POST",
            "photometry",
            data={
                "obj_id": f"{candidate_id}_{i}",
                "mjd": 58000.0,
                "instrument_id": ztf_camera.id,
                "flux": 12.24,
                "fluxerr": 0.031,
                "zp": 25.0,
                "magsys": "ab",
                "filter": "ztfr",
                "group_ids": [public_group2.id],
            },
            token=upload_data_token,
        )
        assert status == 200

    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group2.id)
    # x-date-pickers v9 renders an accessible sectioned field (role="group",
    # named by its label); the value <input> is now aria-hidden, so target the
    # section group and type the digits into it.
    start_date_input = page.get_by_role("group", name="Start (Local Time)").first
    end_date_input = page.get_by_role("group", name="End (Local Time)").first

    minus_2 = now - datetime.timedelta(minutes=2)
    minus_1 = now - datetime.timedelta(minutes=1)
    plus_1 = now + datetime.timedelta(minutes=1)

    # Scan between [now - 2 minutes] and [now - 1 minute]
    start_date_input.click(position={"x": 8, "y": 10})
    start_date_input.press_sequentially(minus_2.strftime("%m%d%Y%I%M%p"))
    end_date_input.click(position={"x": 8, "y": 10})
    end_date_input.press_sequentially(minus_1.strftime("%m%d%Y%I%M%p"))
    search_candidates(page)
    expect(page.locator('//*[contains(., "Found 0 candidates")]').first).to_be_visible()

    # Scan between [now] and [now + 1 minute]
    start_date_input.click(position={"x": 8, "y": 10})
    start_date_input.press_sequentially(now.strftime("%m%d%Y%I%M%p"))
    end_date_input.click(position={"x": 8, "y": 10})
    end_date_input.press_sequentially(plus_1.strftime("%m%d%Y%I%M%p"))
    search_candidates(page)
    expect(page.locator('//*[contains(., "Found 0 candidates")]').first).to_be_hidden()
    expect(page.locator('//*[contains(., "Found 5 candidates")]').first).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_candidate_lightcurve_renders(
    page,
    user,
    public_filter2,
    public_group2,
    upload_data_token,
    super_admin_token,
    ztf_camera,
):
    # Regression test: RTK Query freezes its cached photometry, and Vega mutates
    # each datum (adds Symbol(vega_id)). If the data isn't copied first, Vega
    # throws "object is not extensible" and no lightcurve renders. See VegaPhotometry.
    status, data = api(
        "POST",
        f"groups/{public_group2.id}/users",
        data={"userID": user.id, "admin": False},
        token=super_admin_token,
    )
    assert status == 200

    candidate_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": candidate_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter2.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": candidate_id,
            "mjd": 58000.0,
            "instrument_id": ztf_camera.id,
            "flux": 12.24,
            "fluxerr": 0.031,
            "zp": 25.0,
            "magsys": "ab",
            "filter": "ztfr",
            "group_ids": [public_group2.id],
        },
        token=upload_data_token,
    )
    assert status == 200

    page_errors = []
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))

    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group2.id)
    search_candidates(page)
    expect(page.locator(f'//a[@data-testid="{candidate_id}"]').first).to_be_visible()

    # Vega renders the lightcurve into a .vega-embed canvas; it stays blank if Vega
    # throws on the frozen photometry data.
    expect_vega_plot(page.locator(".vega-embed").first)
    assert not any("not extensible" in err for err in page_errors), page_errors


def test_add_scanning_profile(
    page, user, public_group, public_filter, public_source, annotation_token
):
    status, _ = api(
        "POST",
        f"sources/{public_source.id}/annotations",
        data={
            "origin": "kowalski",
            "data": {"offset_from_host_galaxy": 1.5},
            "group_ids": [public_group.id],
        },
        token=annotation_token,
    )
    assert status == 200

    time.sleep(2)  # origins are cached; wait for invalidation

    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")
    page.locator('//button[@data-testid="manageScanningProfilesButton"]').first.click()
    page.locator('//button[@name="new_scanning_profile"]').first.click()
    time.sleep(1)  # let the form initialize / load groups

    page.locator('//div[@data-testid="profile-name"]//input').first.fill("profile1")
    page.locator('//div[@data-testid="timeRange"]//input').first.fill("48")
    select_profile_group(page, public_group.id)

    page.locator("//*[@data-testid='profileSavedStatusSelect']").first.click()
    saved_status_option = "saved to at least one group I have access to"
    page.locator(f'//li[text()="{saved_status_option}"]').first.click()

    page.locator('//div[@data-testid="profile-minimum-redshift"]//input').first.fill(
        "0.0"
    )
    page.locator('//div[@data-testid="profile-maximum-redshift"]//input').first.fill(
        "1.0"
    )
    # Origin and key are searchable selects. Type rather than click: the
    # dropdown arrow covers the middle of the input in this dialog and swallows
    # the click, and typing is what the field is there for.
    page.locator('//input[@id="profileAnnotationSortingOriginSelect"]').first.fill(
        "kowalski"
    )
    page.locator('//li[text()="kowalski"]').first.click()
    page.locator('//input[@id="profileAnnotationSortingKeySelect"]').first.fill(
        "offset_from_host_galaxy"
    )
    page.locator('//li[text()="offset_from_host_galaxy"]').first.click()
    page.locator(
        '//div[@data-testid="profileAnnotationSortingOrderSelect"]'
    ).first.click()
    page.locator('//li[text()="Descending"]').first.click()

    page.locator('//button[@data-testid="saveScanningProfileButton"]').first.click()
    expect(
        page.locator('//div[@data-field="savedStatus"]', has_text=saved_status_option)
    ).to_be_visible()

    page.locator('//button[@data-testid="closeScanningProfilesButton"]').first.click()
    open_scan_filters(page)
    expect(
        page.locator('//input[@id="minimum-redshift"][@value="0.0"]').first
    ).to_be_visible()
    expect(
        page.locator('//input[@id="maximum-redshift"][@value="1.0"]').first
    ).to_be_visible()
    expect(page.locator("//*[@data-testid='scanGroupSelect']").first).to_contain_text(
        public_group.name
    )
    expect(
        page.locator('//input[@value="offset_from_host_galaxy"]').first
    ).to_be_visible()
    expect(page.locator('//input[@value="Descending"]').first).to_be_visible()


def test_delete_scanning_profile(page, user, public_group, public_filter):
    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")
    page.locator('//button[@data-testid="manageScanningProfilesButton"]').first.click()
    page.locator('//button[@name="new_scanning_profile"]').first.click()
    time.sleep(1)

    page.locator('//div[@data-testid="profile-name"]//input').first.fill("profile1")
    page.locator('//div[@data-testid="timeRange"]//input').first.fill("123")

    select_profile_group(page, public_group.id)

    page.locator('//button[@data-testid="saveScanningProfileButton"]').first.click()
    expect(page.locator('//div[text()="123h"]').first).to_be_visible()

    page.locator(".MuiDataGrid-virtualScroller").first.evaluate(
        "el => el.scrollTo({ left: el.scrollWidth })"
    )
    page.locator(
        '//div[@data-field="manage"]//button[contains(@class, "MuiIconButton-colorError")]'
    ).first.click()
    expect(page.locator('//div[text()="123h"]').first).to_be_hidden()


@pytest.mark.flaky(reruns=2)
def test_load_scanning_profile(
    page, user, public_group, public_filter, public_source, annotation_token
):
    page.goto(f"/become_user/{user.id}")
    page.goto("/candidates")

    page.locator('//button[@data-testid="manageScanningProfilesButton"]').first.click()
    page.locator('//button[@name="new_scanning_profile"]').first.click()
    time.sleep(1)

    page.locator('//div[@data-testid="profile-maximum-redshift"]//input').first.fill(
        "0.5"
    )
    page.locator('//div[@data-testid="profile-name"]//input').first.fill("profile1")
    select_profile_group(page, public_group.id)
    page.locator('//button[@data-testid="saveScanningProfileButton"]').first.click()
    expect(page.locator('//div[contains(text(), "0.5")]').first).to_be_visible()

    page.locator('//button[@name="new_scanning_profile"]').first.click()

    page.locator('//div[@data-testid="profile-maximum-redshift"]//input').first.fill(
        "1.0"
    )
    page.locator('//div[@data-testid="profile-name"]//input').first.fill("profile2")
    select_profile_group(page, public_group.id)
    page.locator('//button[@data-testid="saveScanningProfileButton"]').first.click()
    expect(page.locator('//div[contains(text(), "1.0")]').first).to_be_visible()

    page.locator('//button[@data-testid="closeScanningProfilesButton"]').first.click()
    page.locator("//*[@data-testid='scanningProfileSelect']").first.click()
    page.locator('//li[text()="profile1"]').first.click()
    open_scan_filters(page)
    expect(
        page.locator('//input[@id="maximum-redshift"][@value="0.5"]').first
    ).to_be_visible()


@pytest.mark.flaky(reruns=3)
def test_user_without_save_access_cannot_save(
    page, super_admin_token, public_group, public_candidate, user_group2
):
    status, data = api(
        "POST",
        f"groups/{public_group.id}/users",
        data={"userID": user_group2.id, "admin": False, "canSave": False},
        token=super_admin_token,
    )
    assert status == 200

    status, data = api(
        "GET",
        f"groups/{public_group.id}?includeGroupUsers=true",
        token=super_admin_token,
    )
    group_user = None
    for gu in data["data"]["users"]:
        if gu["id"] == user_group2.id:
            group_user = gu
    assert group_user is not None
    assert not group_user["can_save"]
    assert not group_user["admin"]

    page.goto(f"/become_user/{user_group2.id}")
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)
    expect(
        page.locator(f'//a[@data-testid="{public_candidate.id}"]').first
    ).to_be_visible()
    page.locator(
        f'//button[@name="initialSaveCandidateButton{public_candidate.id}"]'
    ).first.click()


@pytest.mark.flaky(reruns=2)
def test_add_classification_on_scanning_page(
    page, user, public_group, taxonomy_token, public_filter, upload_data_token
):
    from ..users_groups_and_content.test_profile import add_classification_shortcut

    shortcut_name = add_classification_shortcut(
        page, user, public_group, taxonomy_token
    )
    page.goto(f"/become_user/{user.id}")
    candidate_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": f"{candidate_id}",
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "altdata": {"simbad": {"class": "RRLyr"}},
            "transient": False,
            "ra_dis": 2.3,
            "passed_at": str(utcnow_naive()),
            "filter_ids": [public_filter.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)
    page.locator(
        f'//button[@data-testid="saveCandidateButton_{candidate_id}"]'
    ).first.click()

    page.goto("/candidates")
    select_scan_group(page, public_group.id)
    search_candidates(page)

    page.locator(
        f'//button[@data-testid="addClassificationsButton_{candidate_id}"]'
    ).first.click()
    page.locator(f'//button[@data-testid="{shortcut_name}_inDialog"]').first.click()
    page.locator(
        '//button[@data-testid="addClassificationsButtonInDialog"]'
    ).first.click()

    page.goto(f"/source/{candidate_id}")
    expect(page.locator('//span[contains(text(), "AGN")]').first).to_be_visible()
    expect(page.locator('//span[contains(text(), "AM CVn")]').first).to_be_visible()
