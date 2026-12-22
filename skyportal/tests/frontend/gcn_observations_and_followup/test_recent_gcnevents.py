import os
import uuid

import pytest
import sqlalchemy as sa
from playwright.sync_api import expect

from skyportal.models import DBSession, User
from skyportal.tests import api


def _select_tag(page, field_test_id, tag_text):
    field_input = page.locator(f'//*[@data-testid="{field_test_id}"]//input').first
    field_input.click()
    field_input.fill(tag_text)
    page.locator(f'//li[@role="option" and text()="{tag_text}"]').first.click()


@pytest.mark.flaky(reruns=2)
def test_recent_gcnevents(page, user, super_admin_token):
    datafile = (
        f"{os.path.dirname(__file__)}/../../data/GRB180116A_Fermi_GBM_Gnd_Pos.xml"
    )
    with open(datafile, "rb") as fid:
        payload = fid.read()
    data = {"xml": payload}

    status, data = api("POST", "gcn_event", data=data, token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"

    page.goto(f"/become_user/{user.id}")
    page.goto("/")

    expect(page.locator('//*[text()="180116 00:36:53"]').first).to_be_visible()
    expect(page.locator('//*[text()="Fermi"]').first).to_be_visible()
    expect(page.locator('//*[text()="GRB"]').first).to_be_visible()


@pytest.mark.flaky(reruns=2)
def test_recent_gcnevents_tag_filters(page, user, super_admin_token):
    data_dir = f"{os.path.dirname(__file__)}/../../data"
    for filename in ("GRB180116A_Fermi_GBM_Gnd_Pos.xml", "GW190425_initial.xml"):
        with open(f"{data_dir}/{filename}", "rb") as fid:
            status, data = api(
                "POST", "gcn_event", data={"xml": fid.read()}, token=super_admin_token
            )
            assert status == 200, data

    suffix = uuid.uuid4().hex[:6]
    drop_tag = f"ep-drop-{suffix}"
    keep_tag = f"gw-keep-{suffix}"
    for dateobs, tag_text in (
        ("2018-01-16T00:36:53", drop_tag),
        ("2019-04-25T08:18:05", keep_tag),
    ):
        status, data = api(
            "POST",
            "gcn_event/tags",
            data={"dateobs": dateobs, "text": tag_text},
            token=super_admin_token,
        )
        assert status == 200, data

    orig_prefs = DBSession().scalar(
        sa.select(User.preferences).where(User.id == user.id)
    )
    try:
        page.goto(f"/become_user/{user.id}")
        page.goto("/")

        # Restrict to our two tagged events so both appear regardless of other events.
        page.locator('//*[@id="recentGcnEventsSettingsIcon"]').first.click()
        _select_tag(page, "gcnTagKeep", drop_tag)
        _select_tag(page, "gcnTagKeep", keep_tag)
        page.locator(
            '//form//button[@type="submit" and contains(., "Save")]'
        ).first.click()

        expect(page.locator('//*[text()="180116 00:36:53"]').first).to_be_visible()
        expect(page.locator('//*[text()="190425 08:18:05"]').first).to_be_visible()
        expect(
            page.locator('//*[@data-testid="recentGcnEventsFilterSummary"]').first
        ).to_contain_text(f"Only: {drop_tag}, {keep_tag}")

        # Excluding drop_tag hides the 2018 event while keeping the 2019 event.
        page.locator('//*[@id="recentGcnEventsSettingsIcon"]').first.click()
        _select_tag(page, "gcnTagRemove", drop_tag)
        page.locator(
            '//form//button[@type="submit" and contains(., "Save")]'
        ).first.click()

        expect(page.locator('//*[text()="180116 00:36:53"]').first).to_be_hidden()
        expect(page.locator('//*[text()="190425 08:18:05"]').first).to_be_visible()
        expect(
            page.locator('//*[@data-testid="recentGcnEventsFilterSummary"]').first
        ).to_contain_text(f"Excluding: {drop_tag}")
    finally:
        DBSession().execute(
            sa.update(User).where(User.id == user.id).values(preferences=orig_prefs)
        )
        DBSession().commit()
        for dateobs, tag_text in (
            ("2018-01-16T00:36:53", drop_tag),
            ("2019-04-25T08:18:05", keep_tag),
        ):
            api(
                "DELETE",
                f"gcn_event/tags/{dateobs}",
                data={"tag": tag_text},
                token=super_admin_token,
            )
