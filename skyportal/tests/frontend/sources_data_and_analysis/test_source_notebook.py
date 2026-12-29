import json

import matplotlib
import matplotlib.pyplot as plt
import pytest
from playwright.sync_api import expect

from skyportal.tests import api


def _run(notebook, **first_cell_overrides):
    """Run the notebook's code cells in order, overriding names the first cell sets."""
    matplotlib.use("Agg")
    namespace = {"display": lambda *args: None}
    code_cells = [cell for cell in notebook["cells"] if cell["cell_type"] == "code"]
    for index, cell in enumerate(code_cells):
        exec("".join(cell["source"]), namespace)
        if index == 0:
            namespace.update(first_cell_overrides)
    plt.close("all")
    return namespace


def _ids(rows):
    return sorted(row["id"] for row in rows)


@pytest.mark.flaky(reruns=2)
def test_source_notebook_runs_from_saved_data_and_from_the_api(
    page,
    user,
    public_group,
    public_source,
    annotation_token,
    view_only_token,
    tmp_path,
    monkeypatch,
):
    status, data = api(
        "POST",
        f"sources/{public_source.id}/annotations",
        data={
            "origin": "notebook_test",
            "data": {"tE": 30.2},
            "group_ids": [public_group.id],
        },
        token=annotation_token,
    )
    assert status == 200, data

    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{public_source.id}")
    page.locator('[data-testid="open-notebook-dialog"]').click()
    expect(page.locator('[data-testid="notebook-summary"]')).to_contain_text(
        "1 annotation and"
    )
    with page.expect_download() as download:
        page.locator('[data-testid="notebook-download"]').click()
    assert download.value.suggested_filename == f"{public_source.id}.ipynb"
    path = tmp_path / "source.ipynb"
    download.value.save_as(path)
    notebook = json.loads(path.read_text())

    first = next(cell for cell in notebook["cells"] if cell["cell_type"] == "code")
    assert first["metadata"]["jupyter"] == {"source_hidden": True}

    monkeypatch.setattr(plt, "show", lambda: None)
    saved = _run(notebook)
    assert saved["OBJ_ID"] == public_source.id
    _, photometry = api(
        "GET",
        f"sources/{public_source.id}/photometry",
        params={"format": "both"},
        token=view_only_token,
    )
    _, spectra = api(
        "GET", f"sources/{public_source.id}/spectra", token=view_only_token
    )
    assert sorted(saved["photometry"]["id"]) == _ids(photometry["data"])
    assert _ids(saved["spectra"]) == _ids(spectra["data"]["spectra"])
    assert len(saved["spectra"]) > 0
    assert [a["origin"] for a in saved["annotations"]] == ["notebook_test"]

    # The same cells reload the data through the API with a token.
    monkeypatch.setenv("SKYPORTAL_TOKEN", view_only_token)
    reloaded = _run(notebook, REFRESH=True)
    assert "TOKEN" in reloaded
    assert sorted(reloaded["photometry"]["id"]) == _ids(photometry["data"])
    assert _ids(reloaded["spectra"]) == _ids(saved["spectra"])
    assert _ids(reloaded["annotations"]) == _ids(saved["annotations"])
    assert reloaded["source"]["id"] == saved["source"]["id"] == public_source.id
