import re
import uuid

from playwright.sync_api import expect

from skyportal.tests import api


def test_source_explorer_page_opens_team_sample_with_microlensing_defaults(
    page, super_admin_user, super_admin_token
):
    """The sidebar page asks for a team, opens on its GBTDS and OGLE sources, and keeps
    the table while photometry statistics is shown."""
    status, data = api(
        "POST", "groups", data={"name": str(uuid.uuid4())}, token=super_admin_token
    )
    assert status == 200, data
    group_id = data["data"]["id"]
    team_name = str(uuid.uuid4())
    status, data = api(
        "POST",
        "teams",
        data={
            "name": team_name,
            "group_ids": [group_id],
            "features": ["annotation_explorer"],
        },
        token=super_admin_token,
    )
    assert status == 200, data
    team_id = data["data"]["id"]

    inside, outside = (f"explorer{uuid.uuid4().hex[:10]}" for _ in range(2))
    for obj_id, in_gbtds in ((inside, True), (outside, False)):
        status, data = api(
            "POST",
            "sources",
            data={
                "id": obj_id,
                "ra": 270.0,
                "dec": -30.0,
                "origin": "OGLE",
                "group_ids": [group_id],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        for origin, values in (
            ("OGLE", {"tE": 150.0, "t0": 61000.0}),
            ("Roman", {"Roman_GBTDS": in_gbtds}),
        ):
            status, data = api(
                "POST",
                f"sources/{obj_id}/annotations",
                data={"origin": origin, "data": values, "group_ids": [group_id]},
                token=super_admin_token,
            )
            assert status == 200, data

    try:
        page.goto(f"/become_user/{super_admin_user.id}")
        page.goto("/")
        page.locator('[name="sidebarSource ExplorerButton"]').click()
        page.get_by_role("button", name=team_name).click()

        expect(page.get_by_role("link", name=inside)).to_be_visible()
        expect(page.get_by_role("link", name=outside)).to_have_count(0)
        expect(page.get_by_role("columnheader", name="default.tE")).to_be_visible()

        page.get_by_role("tab", name="Scatter plot").click()
        expect(page).to_have_url(re.compile(r"view=plot"))
        expect(page.locator(".js-plotly-plot").first).to_be_visible()

        page.get_by_role("tab", name="Photometry statistics").click()
        expect(page.get_by_role("button", name="Object list")).to_be_visible()

        page.get_by_role("tab", name="Table").click()
        expect(page.get_by_role("link", name=inside)).to_be_visible()
    finally:
        api("DELETE", f"teams/{team_id}", token=super_admin_token)
