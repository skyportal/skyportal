"""Frontend (Playwright) test for meta-object (SuperObj) read-aggregation.

Links two sources under a SuperObj and verifies that the source page renders a
classification belonging to the *other* underlying source, tagged with a
clickable provenance chip pointing back to that source.
"""

import uuid

import sqlalchemy as sa
from playwright.sync_api import expect

from skyportal.models import DBSession, Obj, SuperObj
from skyportal.tests import api

SIMPLE_TAXONOMY = {
    "class": "Cepheid",
    "tags": ["giant/supergiant", "instability strip", "standard candle"],
    "other names": ["Cep", "CEP"],
    "subclasses": [
        {"class": "Anomolous", "other names": ["Anomolous Cepheid", "BLBOO"]},
    ],
}


def _link_super_obj(obj_ids):
    """Link the given Objs under a fresh SuperObj; return (super_obj_id, teardown)."""
    session = DBSession()
    objs = [session.scalar(sa.select(Obj).where(Obj.id == oid)) for oid in obj_ids]
    super_obj = SuperObj(name="meta-" + str(uuid.uuid4()))
    super_obj.objs = objs
    session.add(super_obj)
    session.commit()
    super_obj_id = super_obj.id

    def teardown():
        s = DBSession()
        so = s.scalar(sa.select(SuperObj).where(SuperObj.id == super_obj_id))
        if so is not None:
            so.objs = []
            s.commit()
            s.delete(so)
            s.commit()

    return super_obj_id, teardown


def test_super_obj_classification_provenance_on_source_page(
    page,
    user,
    upload_data_token,
    taxonomy_token,
    classification_token,
    public_group,
    public_source,
):
    """A classification on a linked source shows up on this source's page with a
    provenance chip linking back to the source it came from."""
    obj1 = public_source.id
    obj2 = f"{uuid.uuid4().hex[:10]}_meta2"

    status, _ = api(
        "POST",
        "sources",
        data={"id": obj2, "ra": 234.22, "dec": -22.33, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200

    tax_name = str(uuid.uuid4())
    status, data = api(
        "POST",
        "taxonomy",
        data={
            "name": tax_name,
            "hierarchy": SIMPLE_TAXONOMY,
            "group_ids": [public_group.id],
            "version": "test0.1",
        },
        token=taxonomy_token,
    )
    assert status == 200, data
    taxonomy_id = data["data"]["taxonomy_id"]

    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": obj2,
            "classification": "Cepheid",
            "taxonomy_id": taxonomy_id,
            "probability": 1.0,
            "group_ids": [public_group.id],
        },
        token=classification_token,
    )
    assert status == 200, data

    _, teardown = _link_super_obj([obj1, obj2])
    try:
        page.goto(f"/become_user/{user.id}")
        page.goto(f"/source/{obj1}")
        expect(page.locator(f'//h6[text()="{obj1}"]').first).to_be_visible()

        # The aggregated classification from the linked source is shown ...
        expect(page.locator("//*[contains(text(), 'Cepheid')]").first).to_be_visible()
        # ... tagged with a provenance chip linking back to that source.
        expect(
            page.locator(f'//a[contains(@href, "/source/{obj2}")]').first
        ).to_be_visible()
    finally:
        teardown()


def test_super_obj_photometry_on_source_page(
    page, user, upload_data_token, public_group, public_source, ztf_camera
):
    obj2 = f"{uuid.uuid4().hex[:10]}_meta2"

    status, _ = api(
        "POST",
        "sources",
        data={"id": obj2, "ra": 234.22, "dec": -22.33, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200

    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj2,
            "mjd": 58000.0,
            "instrument_id": ztf_camera.id,
            "flux": 12.24,
            "fluxerr": 0.031,
            "zp": 25.0,
            "magsys": "ab",
            "filter": "ztfr",
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    _, teardown = _link_super_obj([public_source.id, obj2])
    try:
        page.goto(f"/become_user/{user.id}")
        page.goto(f"/source/{public_source.id}")
        expect(
            page.locator("#photometry-plot .legendtext", has_text=obj2).first
        ).to_be_visible()
    finally:
        teardown()


def test_super_obj_spectroscopy_on_source_page(
    page, user, super_admin_token, public_group, public_group2, public_source, lris
):
    shared_id, restricted_id = (
        f"{uuid.uuid4().hex[:10]}_{label}" for label in ("shared", "restricted")
    )
    for obj_id, group in (
        (shared_id, public_group),
        (restricted_id, public_group2),
    ):
        status, data = api(
            "POST",
            "sources",
            data={
                "id": obj_id,
                "ra": 234.22,
                "dec": -22.33,
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        status, data = api(
            "POST",
            "spectrum",
            data={
                "obj_id": obj_id,
                "observed_at": "2025-01-01T00:00:00",
                "instrument_id": lris.id,
                "wavelengths": [4000, 4100, 4200],
                "fluxes": [1.0, 2.0, 1.0],
                "group_ids": [group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data

    _, teardown = _link_super_obj([public_source.id, shared_id, restricted_id])
    try:
        page.goto(f"/become_user/{user.id}")
        with page.expect_response(
            lambda response: response.url.endswith(
                f"/api/sources/{restricted_id}/spectra"
            )
        ) as restricted_request:
            page.goto(f"/source/{public_source.id}")
        assert restricted_request.value.json()["data"]["spectra"] == []
        legend = page.locator("#spectroscopy-plot .legendtext")
        expect(legend.filter(has_text=shared_id)).to_be_visible()
        expect(legend.filter(has_text=restricted_id)).to_have_count(0)
    finally:
        teardown()
