import uuid

from playwright.sync_api import expect

from skyportal.tests import api


def _seed_sources_and_comments(api_, public_group, upload_data_token, comment_token):
    obj_id_base = str(uuid.uuid4())
    for i in range(2):
        status, data = api_(
            "POST",
            "sources",
            data={
                "id": f"{obj_id_base}_{i}",
                "ra": 234.22,
                "dec": -22.33,
                "redshift": 3,
                "transient": False,
                "ra_dis": 2.3,
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200
        assert data["data"]["id"] == f"{obj_id_base}_{i}"

        status, data = api_(
            "POST",
            f"sources/{obj_id_base}_{i}/comments",
            data={"text": f"comment_text_{i}"},
            token=comment_token,
        )
        assert status == 200
    return obj_id_base


def _set_num_items(page, value):
    n_items_input = page.locator('//*[@data-testid="numItems"]//input').first
    n_items_input.click()
    n_items_input.press("ControlOrMeta+a")
    n_items_input.press_sequentially(value)


def test_news_feed_refreshes_on_logo_click(
    page, user, public_group, upload_data_token, comment_token
):
    # Load the dashboard first and wait past Main's 1500ms post-render hydrate()
    # timer so the initial news feed is fully fetched and cached before seeding.
    page.goto(f"/become_user/{user.id}")
    page.goto("/")
    expect(page.locator('//h6[.="News feed"]').first).to_be_visible()
    page.wait_for_timeout(1700)
    page.wait_for_load_state("networkidle")

    # Create activity *after* the feed has loaded. With nothing forcing a
    # refetch, the cached feed shouldn't show it yet.
    obj_id_base = _seed_sources_and_comments(
        api, public_group, upload_data_token, comment_token
    )
    new_source_xpath = (
        '//div[@data-testid="newsFeedItem"]'
        '[.//p[contains(text(),"saved to")]]'
        f'[.//a[@href="/source/{obj_id_base}_0"]]'
    )
    expect(page.locator(new_source_xpath).first).to_be_hidden()

    page.locator('//header//a[@href="/"]').first.click()
    expect(page.locator(new_source_xpath).first).to_be_visible()


def test_news_feed_prefs_widget(
    page, user, public_group, upload_data_token, comment_token
):
    obj_id_base = _seed_sources_and_comments(
        api, public_group, upload_data_token, comment_token
    )

    page.goto(f"/become_user/{user.id}")
    page.goto("/")

    expect(page.locator('//span[text()="a few seconds ago"]').first).to_be_visible()
    expect(page.locator('//*[@id="newsFeedSettingsIcon"]').first).to_be_visible()

    page.locator('//*[@id="newsFeedSettingsIcon"]').first.click()
    expect(
        page.locator('//*[@data-testid="categories.includeCommentsFromBots"]').first
    ).to_be_visible()
    page.locator('//*[@data-testid="categories.includeCommentsFromBots"]').first.click()
    page.mouse.move(0, 0)  # dismiss tooltip that can cover the submit button
    page.locator('//form//button[@type="submit" and contains(., "Save")]').first.click()
    expect(page.locator('//span[text()="a few seconds ago"]').first).to_be_visible()
    for i in range(2):
        expect(
            page.locator(
                f'//div[@data-testid="newsFeedItem"][.//p[contains(text(),"saved to")]][.//a[@href="/source/{obj_id_base}_{i}"]]'
            ).first
        ).to_be_visible()
        expect(
            page.locator(f'//p[contains(text(),"comment_text_{i}")]').first
        ).to_be_visible()

    source_added_item_xpath = f'//div[@data-testid="newsFeedItem"][.//p[contains(text(),"saved to")]][.//a[@href="/source/{obj_id_base}_0"]]'

    page.locator('//*[@id="newsFeedSettingsIcon"]').first.click()
    _set_num_items(page, "2")
    page.locator('//form//button[@type="submit" and contains(., "Save")]').first.click()
    expect(page.locator(source_added_item_xpath).first).to_be_hidden()

    page.locator('//*[@id="newsFeedSettingsIcon"]').first.click()
    _set_num_items(page, "4")
    page.locator('//form//button[@type="submit" and contains(., "Save")]').first.click()
    expect(page.locator(source_added_item_xpath).first).to_be_visible()

    page.locator('//*[@id="newsFeedSettingsIcon"]').first.click()
    page.locator('//*[@data-testid="categories.sources"]').first.click()
    page.locator('//form//button[@type="submit" and contains(., "Save")]').first.click()
    for i in range(2):
        expect(
            page.locator(
                f'//div[@data-testid="newsFeedItem"][.//p[contains(text(),"saved to")]][.//a[@href="/source/{obj_id_base}_{i}"]]'
            ).first
        ).to_be_hidden()

    # The seeded comments were posted with a token, so they are bot comments.
    page.locator('//*[@id="newsFeedSettingsIcon"]').first.click()
    page.locator('//*[@data-testid="categories.includeCommentsFromBots"]').first.click()
    page.mouse.move(0, 0)  # dismiss tooltip that can cover the submit button
    page.locator('//form//button[@type="submit" and contains(., "Save")]').first.click()
    for i in range(2):
        expect(
            page.locator(f'//p[contains(text(),"comment_text_{i}")]').first
        ).to_be_hidden()

    # Comments from bots on its own shows the bot comments.
    page.locator('//*[@id="newsFeedSettingsIcon"]').first.click()
    page.locator('//*[@data-testid="categories.comments"]').first.click()
    page.locator('//*[@data-testid="categories.includeCommentsFromBots"]').first.click()
    page.mouse.move(0, 0)
    page.locator('//form//button[@type="submit" and contains(., "Save")]').first.click()
    for i in range(2):
        expect(
            page.locator(f'//p[contains(text(),"comment_text_{i}")]').first
        ).to_be_visible()


def test_news_feed_page_from_widget(
    page, user, public_group, upload_data_token, comment_token
):
    obj_id_base = _seed_sources_and_comments(
        api, public_group, upload_data_token, comment_token
    )

    page.goto(f"/become_user/{user.id}")
    page.goto("/")

    # Front-page widget exposes the For you / Latest toggle before clicking through.
    expect(
        page.locator('//*[@data-testid="widgetNewsFeedMode_for_you"]')
    ).to_be_visible()

    # Clicking the News feed widget header opens the full all-users feed.
    page.locator('//h6//a[@href="/newsfeed"]').first.click()
    page.wait_for_url("**/newsfeed")

    expect(
        page.locator(
            f'//div[@data-testid="activityPost"][.//a[@href="/source/{obj_id_base}_0"]]'
        ).first
    ).to_be_visible()

    # Open the Filters popover: unchecking Sources saved hides saves, and
    # checking Comments from bots shows bot comments.
    page.locator('//*[@data-testid="newsFeedFiltersButton"]').click()
    page.locator('//*[@data-testid="activityKind_sources_saved"]').click()
    expect(
        page.locator(
            f'//div[@data-testid="activityPost"][.//a[@href="/source/{obj_id_base}_0"]]'
        ).first
    ).to_be_hidden()

    page.locator('//*[@data-testid="activityAuto_includeCommentsFromBots"]').click()
    page.keyboard.press("Escape")
    expect(
        page.locator(
            f'//div[@data-testid="activityPost"][.//p[contains(text(),"comment_text_0")]]'
        ).first
    ).to_be_visible()

    # Highlighting a source updates the weekly budget and filters via the Highlighted chip.
    page.locator(f'//*[@data-testid="highlightButton_{obj_id_base}_0"]').first.click()
    expect(page.locator('//*[@data-testid="highlightBudgetLabel"]')).to_contain_text(
        "4 of 5 weekly highlights left"
    )
    # 1-click astronomer reaction toggles count inline on the card.
    reaction_btn = page.locator(
        f'//*[@data-testid="reaction_telescope_{obj_id_base}_0"]'
    ).first
    reaction_btn.click()
    expect(reaction_btn).to_contain_text("1")
    reaction_btn.click()
    page.locator('//*[@data-testid="highlightedQuickChip"]').click()
    expect(
        page.locator(
            f'//div[@data-testid="activityPost"][.//p[contains(text(),"comment_text_0")]]'
        ).first
    ).to_be_visible()
    expect(
        page.locator(
            f'//div[@data-testid="activityPost"][.//p[contains(text(),"comment_text_1")]]'
        ).first
    ).to_be_hidden()

    # Toggling Focus (Reels) view switches to the snap-scroll container and back.
    page.locator('//*[@data-testid="reelsToggleButton"]').click()
    expect(page.locator('//*[@data-testid="reelsFeedContainer"]')).to_be_visible()
    page.locator('//*[@data-testid="reelsToggleButton"]').click()

    # Switching to For you updates the URL and keeps posts visible.
    page.get_by_role("button", name="For you").click()
    page.wait_for_url("**/newsfeed?mode=for_you")
    expect(
        page.locator(
            f'//div[@data-testid="activityPost"][.//p[contains(text(),"comment_text_0")]]'
        ).first
    ).to_be_visible()

    # Remove highlight to leave the shared test user's weekly budget clean.
    page.locator(f'//*[@data-testid="highlightButton_{obj_id_base}_0"]').first.click()
    expect(page.locator('//*[@data-testid="highlightBudgetLabel"]')).to_contain_text(
        "5 of 5 weekly highlights left"
    )
