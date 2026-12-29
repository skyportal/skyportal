import re

import sqlalchemy as sa
from playwright.sync_api import expect

from baselayer.app.models import new_session
from skyportal.models import AnomalyQueue
from skyportal.tests.api_tests.groups_users_analysis.test_anomaly_queues import (  # noqa: F401
    light_curves,
    service,
)


def test_admin_turns_on_a_queue_and_reviews_a_source(
    page,
    group_admin_user,
    public_group,
    ztf_camera,
    light_curves,  # noqa: F811
    service,  # noqa: F811
):
    variable = light_curves[-1]
    page.goto(f"/become_user/{group_admin_user.id}")
    page.goto(f"/group/{public_group.id}?tab=settings")
    section = page.get_by_test_id("anomalyQueues")
    section.get_by_role("button", name="New queue").click()

    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Instrument").fill(ztf_camera.name)
    page.get_by_role("option", name=ztf_camera.name, exact=True).first.click()
    dialog.get_by_label("Bands").click()
    for band in ("ztfg", "ztfr"):
        page.get_by_role("option", name=band, exact=True).click()
    page.keyboard.press("Escape")
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).to_be_hidden()

    expect(section.get_by_text("Scoring…")).to_be_visible()
    with new_session() as session:
        queue_id = session.scalar(
            sa.select(AnomalyQueue.id).where(AnomalyQueue.group_id == public_group.id)
        )
    # The open page hears about the run over the websocket.
    service.score_queue(queue_id)
    expect(section.get_by_text("3 sources to review")).to_be_visible(timeout=30000)

    section.get_by_role("link", name="Review").click()
    pill = page.get_by_test_id(f"priority-score-pill-{variable}")
    expect(pill).to_be_visible(timeout=30000)
    review = page.locator(f'//*[@data-id="{variable}"]//*[@role="combobox"]')
    review.scroll_into_view_if_needed()
    review.click()
    page.get_by_role("option", name="Interesting").click()
    expect(pill).to_be_hidden(timeout=30000)

    page.get_by_label("Scored only").uncheck()
    expect(review).to_have_text("Interesting", timeout=30000)

    service.score_queue(queue_id)
    page.goto(f"/group/{public_group.id}?tab=settings")
    expect(section.get_by_text("2 sources to review")).to_be_visible(timeout=30000)
    section.get_by_role("switch", name=re.compile("Turn on")).click()
    expect(section.get_by_text("Off", exact=True)).to_be_visible()
    expect(section.get_by_role("link", name="Review")).to_be_hidden()
