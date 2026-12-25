"""The SED tab of the photometry plot, with Herschel and ALMA photometry."""

import uuid

import pytest
from playwright.sync_api import expect

from skyportal.tests import api

SED_PLOT = '[data-testid="sed-plot"] .js-plotly-plot'

# Every plotted point as {instrument: [[wavelength, flux], ...]}.
SED_POINTS = f"""() => {{
    const el = document.querySelector({SED_PLOT!r});
    const points = {{}};
    (el?.data ?? []).forEach((t) => {{
        points[t.name] = t.x.map((x, i) => [x, t.y[i]]);
    }});
    return points;
}}"""

MJD = 58000.0


@pytest.fixture()
def far_infrared_photometry(super_admin_token, public_source, public_group, ztf_camera):
    names = {}
    for name, filters in (
        ("PACS", ["pacs-70um", "pacs-160um"]),
        ("ALMA", ["alma-band6"]),
    ):
        names[name] = f"{name}-{uuid.uuid4()}"
        status, data = api(
            "POST",
            "instrument",
            data={
                "name": names[name],
                "type": "imager",
                "band": "IR",
                "telescope_id": ztf_camera.telescope_id,
                "filters": filters,
            },
            token=super_admin_token,
        )
        assert status == 200, data
        instrument_id = data["data"]["id"]
        # In µJy: a 1 day window holds the first epoch only.
        epochs = [
            (filters[0], MJD, 100000.0, 1000.0),
            (filters[0], MJD + 50, 200000.0, 1000.0),
            *([(filters[1], MJD, 1000.0, 1000.0)] if len(filters) > 1 else []),
        ]
        for band, mjd, flux, fluxerr in epochs:
            status, data = api(
                "POST",
                "photometry",
                data={
                    "obj_id": public_source.id,
                    "instrument_id": instrument_id,
                    "group_ids": [public_group.id],
                    "filter": band,
                    "mjd": mjd,
                    "flux": flux,
                    "fluxerr": fluxerr,
                    "zp": 23.9,
                    "magsys": "ab",
                },
                token=super_admin_token,
            )
            assert status == 200, data
    return names


def _choose(page, label, option):
    page.get_by_role("combobox", name=label).click()
    page.get_by_role("option", name=option, exact=True).click()


def test_sed_tab(page, super_admin_user, public_source, far_infrared_photometry):
    pacs, alma = far_infrared_photometry["PACS"], far_infrared_photometry["ALMA"]
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto(f"/source/{public_source.id}")
    page.locator("#photometry-container").get_by_role("tab", name="SED").click()
    expect(page.locator(SED_PLOT)).to_be_visible()

    # The two epochs of a band are averaged; the faint 160 µm flux is a limit.
    points = page.evaluate(SED_POINTS)
    assert points[pacs] == [pytest.approx([70, 150000], rel=1e-3)]
    assert points[f"{pacs} (limit)"] == [pytest.approx([160, 4000], rel=1e-3)]
    assert points[alma] == [pytest.approx([1255, 150000], rel=1e-2)]

    _choose(page, "SED flux unit", "mJy")
    assert page.evaluate(SED_POINTS)[pacs][0][1] == pytest.approx(150)

    _choose(page, "SED y axis", "νFν")
    expect(page.locator(f"{SED_PLOT} .ytitle")).to_contain_text("erg")
    # 150 mJy at 70 µm.
    assert page.evaluate(SED_POINTS)[pacs][0][1] == pytest.approx(6.424e-12, rel=1e-2)
    _choose(page, "SED y axis", "Fν")

    # The window opens on the epoch with the most bands.
    _choose(page, "SED time window", "1 day")
    points = page.evaluate(SED_POINTS)
    assert points[pacs][0][1] == pytest.approx(100)
    assert points[alma][0][1] == pytest.approx(100)

    page.get_by_role("switch", name="Upper limits").click()
    expect(page.locator(SED_PLOT)).to_be_visible()
    assert f"{pacs} (limit)" not in page.evaluate(SED_POINTS)

    page.get_by_role("tab", name="Mag").click()
    expect(page.locator(SED_PLOT)).to_have_count(0)
    expect(page.locator("#photometry-plot .js-plotly-plot").first).to_be_visible()
