from playwright.sync_api import expect

from skyportal.tests import api


def test_xray_panel_shares_log_axes_with_photometry_plot(
    page, public_source, public_group, super_admin_user, super_admin_token
):
    """The X-ray panel and the photometry plot share their log and T0 switches."""
    status, data = api(
        "GET", f"sources/{public_source.id}/photometry", token=super_admin_token
    )
    assert status == 200
    t0 = min(point["mjd"] for point in data["data"]) - 1
    status, data = api(
        "PATCH", f"sources/{public_source.id}", data={"t0": t0}, token=super_admin_token
    )
    assert status == 200, data
    epochs = [
        {
            "mjd": t0 + day,
            "energy_min": 0.3,
            "energy_max": 10,
            "value": 1e-13 / day,
            "error_minus": 1e-14 / day,
            "error_plus": 1e-14 / day,
            "upper_limit": None,
            "obsid": None,
        }
        for day in [3, 20, 100]
    ]
    status, data = api(
        "POST",
        f"sources/{public_source.id}/annotations",
        data={
            "origin": "X-ray photometry/test",
            "data": {
                "version": 1,
                "instrument": "Chandra ACIS",
                "quantity": "energy_flux",
                "epochs": epochs,
            },
            "group_ids": [public_group.id],
        },
        token=super_admin_token,
    )
    assert status == 200, data

    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto(f"/source/{public_source.id}")
    xray = page.locator(
        ".MuiAccordion-root", has=page.locator("#xray-photometry-header")
    )
    photometry = page.locator("#photometry-container")
    expect(xray.locator(".xtitle")).to_have_text("MJD")

    photometry.get_by_text("Time since T0").click()
    expect(xray.get_by_role("switch", name="Log time since T0")).to_be_checked()
    expect(xray.locator(".xtitle")).to_have_text("T - T0 (s)")

    xray.get_by_text("Log flux").click()
    photometry.get_by_role("tab", name="Flux").click()
    expect(
        photometry.get_by_role("switch", name="Log flux", exact=True)
    ).to_be_checked()

    xray.get_by_text("Log time since T0").click()
    expect(
        photometry.get_by_role("switch", name="Time since T0", exact=True)
    ).not_to_be_checked()
    expect(xray.locator(".xtitle")).to_have_text("MJD")
