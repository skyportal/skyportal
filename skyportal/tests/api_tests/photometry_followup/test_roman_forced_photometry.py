import uuid
from datetime import timedelta

import pytest
import sqlalchemy as sa

from skyportal.facility_apis.analysis_photometry import (
    commit_photometry,
    photometry_data,
)
from skyportal.facility_apis.roman import analysis_parameters
from skyportal.handlers.api.analysis import start_request_timeout_message
from skyportal.models import (
    AnalysisService,
    DBSession,
    FacilityTransactionRequest,
    FollowupRequest,
    ObjAnalysis,
)
from skyportal.tests import api
from skyportal.tests.fixtures import AllocationFactory, InstrumentFactory
from skyportal.utils.naive_datetime import utcnow_naive

# The form sends times; the API also takes dates alone.
DATES = {"start_date": "2026-11-10", "end_date": "2026-12-10 00:00:00"}
POINTS = [
    {
        "mjd": mjd,
        "filter": "f146",
        "flux": flux,
        "fluxerr": 45.0,
        "zp": 31.4,
        "ref_flux": 3000.0,
        "ref_fluxerr": 30.0,
        "ref_zp": 31.4,
        "obs_id": f"r0104301001001006001_{n:04d}_wfi03_f146",
        "templates": ["r0104301001001001001_0001_wfi03_f146"],
        "zp_stars": 12,
        "zp_offset": 0.013,
    }
    for n, (mjd, flux) in enumerate([(61355.9, 818.7), (61374.9, -20.0)], start=1)
]


def test_dates_and_filters_reach_the_service():
    parameters = analysis_parameters(
        {**DATES, "filters": ["f129", "f158"], "max_visits": 3}
    )
    assert parameters == {
        **DATES,
        "filters": "F129,F158",
        "max_visits": 3,
    }
    assert analysis_parameters(DATES)["filters"] == ""
    with pytest.raises(ValueError, match="are required"):
        analysis_parameters({"start_date": "2026-11-10"})
    with pytest.raises(ValueError, match="must come before"):
        analysis_parameters({**DATES, "end_date": "2026-11-09"})


@pytest.fixture()
def roman_allocation(public_group, public_analysis_service):
    # The port is closed, so starting the analysis fails without leaving the machine.
    public_analysis_service.url = "http://localhost:9/analysis/roman_forced_phot"
    public_analysis_service.input_data_types = []
    DBSession().commit()
    instrument = InstrumentFactory(
        name=f"ROMAN_{uuid.uuid4().hex}",
        filters=["f129", "f146", "f158"],
        api_classname="ROMANAPI",
    )
    allocation = AllocationFactory(
        instrument=instrument,
        group=public_group,
        pi=str(uuid.uuid4()),
        proposal_id=str(uuid.uuid4()),
        hours_allocated=100,
        types=["forced_photometry"],
        _altdata=f'{{"analysis_service_id": {public_analysis_service.id}}}',
        validity_ranges=[
            {
                "start_date": "2021-02-27T00:00:00.000Z",
                "end_date": "3021-07-20T00:00:00.000Z",
            }
        ],
    )
    yield allocation
    AllocationFactory.teardown(allocation)


def test_points_without_a_reference_flux_are_saved(roman_allocation, public_source):
    request = FollowupRequest(obj_id=public_source.id, allocation=roman_allocation)
    without = {k: v for k, v in POINTS[0].items() if not k.startswith("ref_")}
    assert "ref_flux" not in photometry_data([without], request)
    hidden = {**POINTS[0], "ref_flux": None, "ref_fluxerr": None}
    assert photometry_data([hidden, POINTS[1]], request)["ref_flux"] == [None, 3000.0]


def submit(allocation, source, token):
    return api(
        "POST",
        "followup_request",
        data={
            "allocation_id": allocation.id,
            "obj_id": source.id,
            "payload": {
                "request_type": "forced_photometry",
                **DATES,
                "filters": ["f146"],
            },
        },
        token=token,
    )


def test_photometry_of_a_finished_analysis_is_saved(
    roman_allocation, public_source, upload_data_token, view_only_token
):
    status, data = submit(roman_allocation, public_source, upload_data_token)
    assert status == 200, data
    session = DBSession()
    request = session.get(FollowupRequest, data["data"]["id"])
    transaction = session.scalar(
        sa.select(FacilityTransactionRequest).where(
            FacilityTransactionRequest.followup_request_id == request.id
        )
    )
    assert request.status == "submitted"
    analysis_id = transaction.data["analysis_id"]
    analysis = session.get(ObjAnalysis, analysis_id)
    assert analysis.analysis_parameters["filters"] == "F146"

    analysis.status = "pending"
    session.commit()
    assert commit_photometry(analysis_id, request, session) is None

    # completed, with its results still on their way
    analysis.status, analysis.last_activity = "completed", utcnow_naive()
    session.commit()
    assert commit_photometry(analysis_id, request, session) is None

    analysis.status_message = "2 Roman flux(es) in F146"
    analysis._data = {"results": {"format": "json", "data": {"photometry": POINTS}}}
    analysis.save_data()
    session.commit()
    assert (
        commit_photometry(analysis_id, request, session)
        == "complete: 2 Roman flux(es) in F146"
    )
    session.commit()
    assert session.get(ObjAnalysis, analysis_id) is None

    status, data = api(
        "GET",
        f"sources/{public_source.id}/photometry",
        params={"format": "flux", "magsys": "ab"},
        token=view_only_token,
    )
    assert status == 200
    saved = sorted(
        (p for p in data["data"] if p["filter"] == "f146"), key=lambda p: p["mjd"]
    )
    # nJy to the microjansky-based zero point SkyPortal stores
    assert [p["flux"] * 10 ** (0.4 * (31.4 - p["zp"])) for p in saved] == pytest.approx(
        [818.7, -20.0]
    )
    assert [p["tot_flux"] * 10 ** (0.4 * (31.4 - p["zp"])) for p in saved] == (
        pytest.approx([3818.7, 2980.0])
    )
    assert all(p["origin"] == "fp" for p in saved)
    assert saved[0]["altdata"]["obs_id"] == POINTS[0]["obs_id"]
    assert saved[0]["altdata"]["zp_offset"] == POINTS[0]["zp_offset"]


def test_an_analysis_that_ends_without_photometry_is_an_error(
    roman_allocation, public_source, upload_data_token
):
    status, data = submit(roman_allocation, public_source, upload_data_token)
    assert status == 200, data
    session = DBSession()
    request = session.get(FollowupRequest, data["data"]["id"])
    analysis_id = session.scalar(
        sa.select(FacilityTransactionRequest.data).where(
            FacilityTransactionRequest.followup_request_id == request.id
        )
    )["analysis_id"]
    analysis = session.get(ObjAnalysis, analysis_id)
    analysis.status, analysis.status_message = "failure", "No Roman image covers this"
    session.commit()
    assert commit_photometry(analysis_id, request, session) == (
        "error: No Roman image covers this"
    )

    analysis.status_message = '{"error": "insufficient_data", "reason": "No image"}'
    session.commit()
    assert commit_photometry(analysis_id, request, session) == "error: No image"

    # A service too slow to answer the start request can still send its results.
    analysis.status_message = start_request_timeout_message(
        analysis.analysis_service.url
    )
    session.commit()
    assert commit_photometry(analysis_id, request, session) is None

    analysis.status = "completed"
    analysis.last_activity = utcnow_naive() - timedelta(hours=1)
    session.commit()
    assert commit_photometry(analysis_id, request, session) == (
        "error: the analysis returned no photometry"
    )

    analysis.status = "pending"
    analysis.invalid_after = utcnow_naive() - timedelta(hours=1)
    session.commit()
    assert commit_photometry(analysis_id, request, session) == (
        "error: the analysis timed out"
    )
    assert commit_photometry(-1, request, session) == "error: the analysis was deleted"

    status, data = api(
        "DELETE", f"followup_request/{request.id}", token=upload_data_token
    )
    assert status == 200, data
    session.expire_all()
    assert session.get(ObjAnalysis, analysis_id) is None


def test_the_service_must_be_shared_with_the_requester(
    roman_allocation, public_group2, public_source, upload_data_token
):
    service = DBSession().get(
        AnalysisService, roman_allocation.altdata["analysis_service_id"]
    )
    service.groups = [public_group2]
    DBSession().commit()
    status, data = submit(roman_allocation, public_source, upload_data_token)
    assert status == 400
    assert "is not shared with the requester" in data["message"]
