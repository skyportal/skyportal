import uuid

import pytest
from playwright.sync_api import expect

from skyportal.tests import api

# Python and its packages come from a CDN the first time.
START = 120_000


def _add_and_run(page, code):
    page.locator('[data-testid="notebook-add-code"]').click()
    cell = page.locator('[data-testid^="notebook-cell-"]').last
    cell.get_by_label("Cell code").fill(code)
    cell.get_by_label("Run cell").click()
    return cell


@pytest.mark.flaky(reruns=2)
def test_source_notebook_runs_in_the_browser(
    page,
    super_admin_user,
    public_group,
    public_source,
    analysis_service_token,
    analysis_token,
):
    name = str(uuid.uuid4())
    status, data = api(
        "POST",
        "analysis_service",
        data={
            "name": name,
            "display_name": name,
            "description": "Results from notebooks",
            "version": "1.0",
            "contact_name": "Vera Rubin",
            "contact_email": "vr@ls.st",
            "url": "http://example.com",
            "authentication_type": "none",
            "analysis_type": "meta_analysis",
            "upload_only": True,
            "group_ids": [public_group.id],
        },
        token=analysis_service_token,
    )
    assert status == 200, data

    page.goto(f"/become_user/{super_admin_user.id}")
    page.goto(f"/source/{public_source.id}")
    page.locator('[data-testid="notebook-button"]').click()
    page.wait_for_url(f"**/source/{public_source.id}/notebook")

    # Running one cell runs the cells that define the data first.
    cell = _add_and_run(page, "print(source['id'], len(photometry))")
    expect(cell).to_contain_text(f"{public_source.id} ", timeout=START)

    plot = page.locator('[data-testid="notebook-cell-light-curve"]')
    plot.get_by_label("Run cell").click()
    expect(plot.get_by_alt_text("Plot from this cell").first).to_be_visible(
        timeout=START
    )

    # Cells read the API as the user, but cannot write or read their tokens.
    cell = _add_and_run(page, "fetch(f'sources/{OBJ_ID}')['id']")
    expect(cell).to_contain_text(f"'{public_source.id}'")
    cell = _add_and_run(
        page,
        "import js\n"
        "request = js.XMLHttpRequest.new()\n"
        "request.open('DELETE', f'/api/sources/{OBJ_ID}', False)",
    )
    expect(cell).to_contain_text("can only read the SkyPortal API")
    cell = _add_and_run(page, "fetch('internal/profile')")
    expect(cell).to_contain_text("can only read the SkyPortal API")

    # An upload waits for its button.
    cell = _add_and_run(
        page,
        "import numpy as np\n"
        "import matplotlib.pyplot as plt\n"
        "figure = plt.figure()\n"
        f"upload_analysis('{name}', {{'slope': np.float64(0.5)}}, [figure])",
    )
    button = cell.get_by_role("button", name="Upload results")
    expect(button).to_be_visible()
    runs = {"objID": public_source.id}
    _, data = api("GET", "obj/analysis", params=runs, token=analysis_token)
    assert data["data"] == []
    button.click()
    expect(cell).to_contain_text("Uploaded as")
    _, data = api("GET", "obj/analysis", params=runs, token=analysis_token)
    [analysis] = data["data"]
    path = f"obj/analysis/{analysis['id']}"
    _, data = api("GET", f"{path}/results", token=analysis_token)
    assert data["data"] == {"slope": 0.5}
    _, data = api("GET", path, token=analysis_token)
    assert data["data"]["num_plots"] == 1

    # And its results load back into a cell.
    page.locator('[data-testid="notebook-toggle-analyses"]').click()
    page.locator(f'[data-testid="load-analysis-{analysis["id"]}"]').click()
    cell = page.locator('[data-testid^="notebook-cell-"]').last
    expect(cell).to_contain_text("{'slope': 0.5}")

    # Dates keep their decimals in tables.
    cell = _add_and_run(page, "pd.DataFrame({'mjd': [61403.12345]})")
    expect(cell.get_by_role("cell")).to_have_text("61403.12345")

    # A restart ends a cell that never would.
    _add_and_run(page, "while True: pass")
    status = page.locator('[data-testid="notebook-status"]')
    expect(status).to_have_text("Running")
    page.get_by_role("button", name="Restart Python").click()
    cell = _add_and_run(page, "OBJ_ID")
    expect(cell).to_contain_text(f"'{public_source.id}'", timeout=START)
