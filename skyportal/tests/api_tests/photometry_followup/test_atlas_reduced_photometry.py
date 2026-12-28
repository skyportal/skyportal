import uuid
from types import SimpleNamespace

import pytest

from skyportal.facility_apis import atlas
from skyportal.models import DBSession, FollowupRequest
from skyportal.tests import api
from skyportal.tests.fixtures import AllocationFactory, InstrumentFactory

RESULT = """###MJD m dm uJy duJy F err chi/N RA Dec x y maj min phi apfit mag5sig Sky Obs
60000.1 16.400 0.020 {flux} 20 o 0 1.0 10 20 1 1 3 3 0 -0.4 19.30 21 a
60001.1 16.400 0.020 {flux} 20 c 0 1.0 10 20 1 1 3 3 0 -0.4 19.30 21 b
"""


@pytest.fixture()
def atlas_allocation(public_group):
    allocation = AllocationFactory(
        instrument=InstrumentFactory(
            name=f"ATLAS_{uuid.uuid4().hex}",
            filters=["atlasc", "atlaso"],
            api_classname="ATLASAPI",
        ),
        group=public_group,
        pi=str(uuid.uuid4()),
        proposal_id=str(uuid.uuid4()),
        hours_allocated=100,
        types=["forced_photometry"],
    )
    yield allocation
    AllocationFactory.teardown(allocation)


def test_reduced_and_difference_points_are_stored_apart(
    atlas_allocation, public_source, super_admin_user, view_only_token, monkeypatch
):
    """Both kinds share epochs, and here fluxes, yet neither replaces the other."""
    monkeypatch.setattr(
        atlas.requests,
        "get",
        lambda *args, **kwargs: SimpleNamespace(
            text=RESULT.format(flux=1000), raise_for_status=lambda: None
        ),
    )
    instrument_id = atlas_allocation.instrument_id
    requests = [
        FollowupRequest(
            obj_id=public_source.id,
            allocation_id=atlas_allocation.id,
            requester_id=super_admin_user.id,
            last_modified_by_id=super_admin_user.id,
            payload=payload,
            status="submitted",
        )
        for payload in ({}, {"use_reduced": True})
    ]
    DBSession().add_all(requests)
    DBSession().commit()

    for request in [*requests, *requests]:
        atlas.commit_photometry(
            {"result_url": "http://localhost:9/result.txt"},
            {"api_token": "test"},
            request.id,
            instrument_id,
            super_admin_user.id,
            parent_session=DBSession(),
            duplicates="update",
        )

    status, data = api(
        "GET", f"sources/{public_source.id}/photometry", token=view_only_token
    )
    assert status == 200
    points = [p for p in data["data"] if p["instrument_id"] == instrument_id]
    assert sorted((p["origin"], p["mjd"]) for p in points) == [
        ("fp", 60000.1),
        ("fp", 60001.1),
        ("fp_reduced", 60000.1),
        ("fp_reduced", 60001.1),
    ]

    for request in requests:
        status, data = api(
            "GET", f"followup_request/{request.id}/photometry", token=view_only_token
        )
        assert status == 200
        assert len(data["data"]["points"]) == 2
