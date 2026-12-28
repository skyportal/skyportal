import asyncio
import uuid
from types import SimpleNamespace

import pytest

from skyportal.facility_apis import atlas
from skyportal.handlers.api.photometry import commit_external_photometry
from skyportal.models import DBSession, FollowupRequest
from skyportal.tests import api
from skyportal.tests.fixtures import AllocationFactory, InstrumentFactory

# A significant dimming, a non-detection, two detections and a poor PSF fit
RESULT = """###MJD m dm uJy duJy F err chi/N RA Dec x y maj min phi apfit mag5sig Sky Obs
60000.1 -15.647 0.010 -2000 20 o 0 1.2 10 20 1 1 3 3 0 -0.4 19.30 21 a
60001.1 21.400 2.000 10 20 o 0 1.1 10 20 1 1 3 3 0 -0.4 19.31 21 b
60002.1 16.400 0.020 1000 20 o 0 1.0 10 20 1 1 3 3 0 -0.4 19.32 21 c
60003.1 11.400 0.002 99985 150 c 0 1.0 10 20 1 1 3 3 0 -0.4 19.33 21 d
60004.1 16.400 0.020 1000 20 o 0 50 10 20 1 1 3 3 0 -0.4 19.34 21 e
"""


@pytest.fixture()
def atlas_request(public_group, public_source, super_admin_user):
    instrument = InstrumentFactory(
        name=f"ATLAS_{uuid.uuid4().hex}",
        filters=["atlasc", "atlaso"],
        api_classname="ATLASAPI",
    )
    allocation = AllocationFactory(
        instrument=instrument,
        group=public_group,
        pi=str(uuid.uuid4()),
        proposal_id=str(uuid.uuid4()),
        hours_allocated=100,
        types=["forced_photometry"],
    )
    request = FollowupRequest(
        obj_id=public_source.id,
        allocation_id=allocation.id,
        requester_id=super_admin_user.id,
        last_modified_by_id=super_admin_user.id,
        payload={},
        status="submitted",
    )
    DBSession().add(request)
    DBSession().commit()
    yield request
    AllocationFactory.teardown(allocation)


def test_new_request_updates_stored_points(
    atlas_request, super_admin_user, view_only_token, monkeypatch
):
    monkeypatch.setattr(
        atlas.requests,
        "get",
        lambda *args, **kwargs: SimpleNamespace(
            text=RESULT, raise_for_status=lambda: None
        ),
    )
    obj_id = atlas_request.obj_id
    allocation = atlas_request.allocation
    # The same epochs stored in magnitudes, with fluxes only for the detections
    ids = asyncio.run(
        commit_external_photometry(
            {
                "obj_id": obj_id,
                "instrument_id": allocation.instrument_id,
                "group_ids": [allocation.group_id],
                "mjd": [60000.1, 60001.1, 60002.1, 60003.1, 60004.1],
                "mag": [None, None, 16.4, 11.4, None],
                "magerr": [None, None, 0.02, 0.002, None],
                "limiting_mag": [19.3, 19.31, 19.32, 19.33, 19.34],
                "filter": ["atlaso", "atlaso", "atlaso", "atlasc", "atlaso"],
                "magsys": "ab",
                "origin": "fp",
            },
            super_admin_user.id,
        )
    )
    assert len(ids) == 5

    def saved(format):
        status, data = api(
            "GET",
            f"sources/{obj_id}/photometry",
            params={"format": format, "magsys": "ab"},
            token=view_only_token,
        )
        assert status == 200
        return sorted(
            (p for p in data["data"] if p["filter"].startswith("atlas")),
            key=lambda p: p["mjd"],
        )

    for _ in range(2):
        atlas.commit_photometry(
            {"result_url": "http://localhost:9/result.txt"},
            {"api_token": "test"},
            atlas_request.id,
            allocation.instrument_id,
            super_admin_user.id,
            parent_session=DBSession(),
            duplicates="update",
        )
        fluxes = saved("flux")
        assert [p["id"] for p in fluxes] == ids
        assert [p["flux"] for p in fluxes] == [
            pytest.approx(-2000),
            pytest.approx(10),
            pytest.approx(1000),
            pytest.approx(99985),
            None,
        ]
        assert [p["fluxerr"] for p in fluxes[:4]] == pytest.approx([20, 20, 20, 150])

    mags = saved("mag")
    assert mags[0]["mag"] is None
    assert mags[2]["mag"] == pytest.approx(16.4, abs=1e-3)
    assert mags[3]["mag"] == pytest.approx(11.4, abs=1e-3)
    assert mags[4]["mag"] is None
    assert [p["limiting_mag"] for p in mags] == pytest.approx(
        [19.3, 19.31, 19.32, 19.33, 19.34]
    )
