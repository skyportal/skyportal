"""A thumbnail can carry a display label, and an object any number of labeled
'cutout' thumbnails, told apart by (survey, label)."""

import base64
import io
import os
import uuid

import pytest
import sqlalchemy as sa
from PIL import Image
from sqlalchemy.exc import IntegrityError

from skyportal.handlers.api.public_pages.public_source_page import process_thumbnails
from skyportal.models import DBSession, Thumbnail
from skyportal.tests import api

ROMAN_AND_ALMA = [
    ("Roman F213", "ROMAN"),
    ("Roman F062", "ROMAN"),
    ("Roman F158", "ROMAN"),
    ("ALMA 225 GHz continuum", "ALMA"),
]


def _png_b64(color=(10, 20, 30)):
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("utf-8")


def _post(token, obj_id, label=None, survey=None, ttype="cutout", color=(10, 20, 30)):
    data = {"obj_id": obj_id, "data": _png_b64(color), "ttype": ttype}
    if label is not None:
        data["label"] = label
    if survey is not None:
        data["survey"] = survey
    return api("POST", "thumbnail", data=data, token=token)


def _cutouts(obj_id):
    DBSession().expire_all()
    return (
        DBSession()
        .scalars(
            sa.select(Thumbnail)
            .where(Thumbnail.obj_id == obj_id, Thumbnail.type == "cutout")
            .order_by(Thumbnail.id)
        )
        .all()
    )


@pytest.fixture()
def bare_obj_id(upload_data_token, public_group):
    obj_id = f"cutout-{uuid.uuid4().hex[:12]}"
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id, "ra": 83.82, "dec": -5.39, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200, data
    return obj_id


def test_object_carries_more_than_three_labeled_cutouts(upload_data_token, bare_obj_id):
    ids = []
    for label, survey in ROMAN_AND_ALMA:
        status, data = _post(upload_data_token, bare_obj_id, label, survey)
        assert status == 200, data
        ids.append(data["data"]["id"])
    assert len(set(ids)) == len(ROMAN_AND_ALMA)

    status, data = api("GET", f"thumbnail/{ids[0]}", token=upload_data_token)
    assert status == 200
    assert data["data"]["type"] == "cutout"
    assert data["data"]["label"] == "Roman F213"
    assert data["data"]["survey"] == "ROMAN"

    status, data = api(
        "GET", f"sources/{bare_obj_id}?includeThumbnails=true", token=upload_data_token
    )
    assert status == 200
    shown = {
        (t["label"], t["survey"])
        for t in data["data"]["thumbnails"]
        if t["type"] == "cutout"
    }
    assert shown == set(ROMAN_AND_ALMA)

    uris = {t.file_uri for t in _cutouts(bare_obj_id)}
    assert len(uris) == len(ROMAN_AND_ALMA), "two labels wrote to the same file"
    assert all(os.path.isfile(uri) for uri in uris)


def test_reposting_a_label_replaces_its_cutout(upload_data_token, bare_obj_id):
    _, first = _post(upload_data_token, bare_obj_id, "Roman F213", "ROMAN")
    _, second = _post(
        upload_data_token, bare_obj_id, "  Roman F213 ", "roman", color=(200, 0, 0)
    )
    assert first["data"]["id"] == second["data"]["id"]

    _, other = _post(upload_data_token, bare_obj_id, "Roman F062", "ROMAN")
    assert other["data"]["id"] != first["data"]["id"]
    assert [t.label for t in _cutouts(bare_obj_id)] == ["Roman F213", "Roman F062"]


def test_reposting_a_label_without_survey_replaces_its_cutout(
    upload_data_token, bare_obj_id
):
    _, first = _post(upload_data_token, bare_obj_id, "ALMA 225 GHz continuum")
    _, second = _post(upload_data_token, bare_obj_id, "ALMA 225 GHz continuum")
    assert first["data"]["id"] == second["data"]["id"]

    _post(upload_data_token, bare_obj_id, "ALMA 345 GHz continuum")
    cutouts = _cutouts(bare_obj_id)
    assert [t.label for t in cutouts] == [
        "ALMA 225 GHz continuum",
        "ALMA 345 GHz continuum",
    ]
    assert all(t.survey is None for t in cutouts)


@pytest.mark.parametrize("label", [None, "   "])
def test_cutout_needs_a_label(upload_data_token, bare_obj_id, label):
    status, data = _post(upload_data_token, bare_obj_id, label, "ROMAN")
    assert status == 400
    assert "needs a label" in data["message"]
    assert _cutouts(bare_obj_id) == []


def test_label_length_is_capped(upload_data_token, bare_obj_id):
    status, data = _post(upload_data_token, bare_obj_id, "x" * 65, "ROMAN")
    assert status == 400
    assert "longer than 64" in data["message"]


def test_label_titles_an_alert_cutout(upload_data_token, bare_obj_id):
    status, data = _post(
        upload_data_token, bare_obj_id, "Roman F158 science", "ROMAN", ttype="new"
    )
    assert status == 200, data
    status, data = api(
        "GET", f"thumbnail/{data['data']['id']}", token=upload_data_token
    )
    assert data["data"]["type"] == "new"
    assert data["data"]["label"] == "Roman F158 science"


def _insert(obj_id, ttype, survey, label):
    DBSession().execute(
        sa.insert(Thumbnail).values(
            obj_id=obj_id,
            type=ttype,
            survey=survey,
            label=label,
            public_url="/static/images/currently_unavailable.png",
        )
    )
    DBSession().commit()


@pytest.mark.parametrize(
    "ttype, label", [("cutout", "Roman F213"), ("new", None)], ids=["labeled", "plain"]
)
def test_database_rejects_a_duplicate_key(bare_obj_id, ttype, label):
    _insert(bare_obj_id, ttype, "ROMAN", label)
    with pytest.raises(IntegrityError):
        _insert(bare_obj_id, ttype, "ROMAN", label)
    DBSession().rollback()


def test_public_page_titles_cutouts_with_their_label():
    thumbnails = process_thumbnails(
        [
            {"id": 3, "type": "cutout", "label": "Roman F062", "public_url": "/b.png"},
            {"id": 2, "type": "cutout", "label": "Roman F213", "public_url": "/a.png"},
            {"id": 1, "type": "ps1", "label": None, "public_url": "/c.png"},
        ],
        83.82,
        -5.39,
    )
    assert [t["header"] for t in thumbnails] == [
        "PANSTARRS DR2",
        "Roman F213",
        "Roman F062",
    ]
    assert thumbnails[1]["alt"] == "Roman F213"
