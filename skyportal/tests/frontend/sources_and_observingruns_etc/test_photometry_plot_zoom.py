import re

from playwright.sync_api import expect

from skyportal.tests import api

PLOT = "#photometry-plot .js-plotly-plot"
DRAG_LAYER = f"{PLOT} .nsewdrag"

# Total points drawn across every trace, and the x range currently in view.
POINT_COUNT = f"""() => {{
    const el = document.querySelector({PLOT!r});
    return el?.data ? el.data.reduce((n, t) => n + (t.x ? t.x.length : 0), 0) : -1;
}}"""
X_RANGE = f"""() => {{
    const el = document.querySelector({PLOT!r});
    return el?._fullLayout?.xaxis?.range ?? null;
}}"""


# Plotly is imported as a module, so there is no window.Plotly to relayout
# through: the zoom has to come from real mouse events on the drag layer.
def _drag_zoom(page):
    # not the drag layer: plotly rebuilds it on every redraw
    page.locator(PLOT).first.scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    drag = page.locator(DRAG_LAYER).first
    expect(drag).to_be_visible()
    box = drag.bounding_box()
    assert box, "photometry plot has no drag layer to zoom on"
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + box["width"] * 0.35, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.65, y, steps=10)
    page.mouse.up()
    page.wait_for_timeout(1000)


def test_zoom_survives_new_photometry(
    page, super_admin_user, super_admin_token, public_source, public_group, ztf_camera
):
    """Photometry arriving over the websocket leaves the user's zoom alone.

    Refetched points are the same axes with more data on them. Only a change of
    what an axis represents resets the view.
    """
    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto(f"/source/{public_source.id}")
    page.wait_for_selector(PLOT)
    page.wait_for_timeout(2000)

    before_count = page.evaluate(POINT_COUNT)
    assert before_count > 0, "expected the source to have photometry plotted"

    _drag_zoom(page)
    zoomed = page.evaluate(X_RANGE)
    full = page.evaluate(
        f"""() => {{
        const el = document.querySelector({PLOT!r});
        return el?._fullLayout?.xaxis?._rangeInitial ?? null;
    }}"""
    )
    assert zoomed, "no x range to read after dragging"
    assert zoomed != full, "the drag did not actually zoom the plot"

    # refresh is a query parameter, and defaults to false: without it the
    # server stores the point but pushes nothing, and nothing refetches.
    status, _ = api(
        "POST",
        "photometry",
        data={
            "obj_id": public_source.id,
            "mjd": 59801.3,
            "instrument_id": ztf_camera.id,
            "filter": "ztfg",
            "group_ids": [public_group.id],
            "mag": 18.1,
            "magerr": 0.1,
            "limiting_mag": 22.0,
            "magsys": "ab",
        },
        params={"refresh": "true"},
        token=super_admin_token,
    )
    assert status == 200

    # Wait for the point to land in the plot, so a push that never arrives
    # fails here rather than leaving the zoom assertion below to pass vacuously.
    page.wait_for_function(
        f"""() => {{
        const el = document.querySelector({PLOT!r});
        const n = el?.data ? el.data.reduce((a, t) => a + (t.x ? t.x.length : 0), 0) : -1;
        return n > {before_count};
    }}""",
        timeout=30000,
    )

    after = page.evaluate(X_RANGE)
    assert after == zoomed, (
        f"the zoom was reset by new photometry: {zoomed} became {after}"
    )


def test_reset_fits_the_visible_points(
    page, super_admin_user, super_admin_token, public_source, public_group, sedm
):
    """Reset zooms to the points on screen and leaves hidden bands hidden."""
    night = [59801.30, 59801.32, 59801.34]

    def post_point(mjd):
        status, _ = api(
            "POST",
            "photometry",
            data={
                "obj_id": public_source.id,
                "mjd": mjd,
                "instrument_id": sedm.id,
                "filter": "sdssu",
                "group_ids": [public_group.id],
                "mag": 18.1,
                "magerr": 0.1,
                "limiting_mag": 22.0,
                "magsys": "ab",
            },
            params={"refresh": "true"},
            token=super_admin_token,
        )
        assert status == 200

    for mjd in night:
        post_point(mjd)

    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto(f"/source/{public_source.id}")
    page.wait_for_selector(PLOT)
    page.wait_for_timeout(2000)
    full = page.evaluate(X_RANGE)
    assert full[1] - full[0] > 1000

    def reset():
        page.locator(PLOT).first.hover()
        page.locator(f"{PLOT} .modebar-btn[data-title='Reset']").click()
        page.wait_for_timeout(1000)
        return page.evaluate(X_RANGE)

    assert reset() == full, "with nothing hidden, reset shows everything"

    chip = page.locator(".MuiChip-root", has_text="u").filter(
        has_text=re.compile(r"^\s*u\s*$")
    )
    chip.dblclick()
    lo, hi = reset()
    assert night[0] - 0.01 < lo < night[0]
    assert night[-1] < hi < night[-1] + 0.01

    before_count = page.evaluate(POINT_COUNT)
    post_point(59900.0)
    page.wait_for_function(f"({POINT_COUNT})() > {before_count}", timeout=30000)
    assert page.evaluate(X_RANGE) == [lo, hi], "new photometry widened the view"
