import base64
import io
import uuid

from PIL import Image
from playwright.sync_api import expect

from skyportal.tests import api

CUTOUTS = [
    ("Roman F213", "ROMAN", (40, 40, 40)),
    ("Roman F062", "ROMAN", (80, 80, 80)),
    ("Roman F158", "ROMAN", (120, 120, 120)),
    ("ALMA 225 GHz continuum", "ALMA", (160, 160, 160)),
]


def _png_b64(color):
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("utf-8")


def test_cutout_tiles_are_titled_with_their_labels(
    page, user, upload_data_token, public_group
):
    obj_id = f"cutout-{uuid.uuid4().hex[:12]}"
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id, "ra": 83.82, "dec": -5.39, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200, data
    for label, survey, color in CUTOUTS:
        status, data = api(
            "POST",
            "thumbnail",
            data={
                "obj_id": obj_id,
                "data": _png_b64(color),
                "ttype": "cutout",
                "survey": survey,
                "label": label,
            },
            token=upload_data_token,
        )
        assert status == 200, data

    page.goto(f"/become_user/{user.id}")
    page.goto(f"/source/{obj_id}")
    for label, _, _ in CUTOUTS:
        expect(page.locator(f'//img[@alt="{label}"]').first).to_be_visible()
        expect(page.get_by_text(label, exact=True).first).to_be_visible()
    expect(page.get_by_text("CUTOUT", exact=True)).to_have_count(0)
