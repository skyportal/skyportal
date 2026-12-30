import re

import sqlalchemy as sa
from playwright.sync_api import expect

from baselayer.app.models import new_session
from skyportal.models import AnomalyQueue
from skyportal.tests.api_tests.groups_users_analysis.test_anomaly_queues import (  # noqa: F401
    add_comment,
    light_curves,
    neighbors,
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


def test_followed_comments_are_confirmed_and_a_look_alike_suggested(
    page,
    group_admin_user,
    user,
    public_group,
    ztf_camera,
    light_curves,  # noqa: F811
    service,  # noqa: F811
    neighbors,  # noqa: F811
):
    steady, middle, variable = light_curves
    neighbors[steady] = neighbors[variable] = [middle]
    with new_session() as session:
        queue = AnomalyQueue(
            group_id=public_group.id,
            instrument_id=ztf_camera.id,
            author_id=group_admin_user.id,
            bands=["ztfg", "ztfr"],
            days=90,
            comment_terms=["wiggl"],
        )
        session.add(queue)
        session.commit()
        queue_id = queue.id
    add_comment(steady, "wiggly LC, a second peak?", user, public_group)
    add_comment(variable, "wiggles again", user, public_group)

    page.goto(f"/become_user/{group_admin_user.id}")
    page.goto(f"/group/{public_group.id}?tab=settings")
    section = page.get_by_test_id("anomalyQueues")
    section.get_by_role("button", name=re.compile("Edit")).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_label("Words to look for")).to_be_hidden()
    dialog.get_by_label("Follow comments by").fill(user.first_name)
    page.get_by_role("option", name=f"{user.first_name} {user.last_name}").click()
    page.keyboard.press("Escape")
    expect(dialog.get_by_text("wiggl", exact=True)).to_be_visible()
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).to_be_hidden()

    service.score_queue(queue_id)
    expect(section.get_by_text("3 sources to review")).to_be_visible(timeout=30000)
    section.get_by_role("link", name="Review").click()
    quote = page.get_by_text("wiggly LC, a second peak?")
    expect(quote).to_be_visible(timeout=30000)
    page.get_by_role("button", name=f"Mark {steady} as interesting").click()
    expect(quote).to_be_hidden(timeout=30000)
    page.get_by_role("button", name=f"Mark {variable} as interesting").click()
    expect(page.get_by_text("wiggles again")).to_be_hidden(timeout=30000)

    page.get_by_label("Scored only").uncheck()
    expect(page.locator(f'//*[@data-id="{steady}"]//*[@role="combobox"]')).to_have_text(
        "Interesting", timeout=30000
    )

    service.score_queue(queue_id)
    look_alike = page.locator(f'//*[@data-id="{middle}"]')
    similar = look_alike.get_by_text(re.compile(r"Similar to .+ and 1 more"))
    expect(similar).to_be_visible(timeout=30000)
    expect(look_alike.get_by_role("combobox")).to_have_text("Interesting?")
