from playwright.sync_api import expect

from skyportal.tests import api


def test_xray_photometry_is_stacked_in_the_photometry_plot(
    page, public_source, public_group, super_admin_user, super_admin_token
):
    """X-ray photometry has its own panel on the photometry plot's time axis."""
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
    photometry = page.locator("#photometry-container")
    expect(photometry.locator(".xtitle")).to_have_text("MJD")
    expect(photometry.locator(".y4title")).to_contain_text("Energy flux")

    photometry.get_by_text("Time since T0").click()
    expect(photometry.locator(".xtitle")).to_have_text("T - T0 (s)")

    photometry.get_by_role("tab", name="Flux").click()
    photometry.get_by_text("Log flux").click()
    expect(photometry.locator(".y4title")).to_contain_text("Energy flux")
    expect(page.get_by_test_id("upload-xray-photometry-button")).to_be_visible()
