import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from skyportal.facility_apis.analysis_photometry import (
    commit_photometry,
    photometry_data,
)
from skyportal.models import (
    DBSession,
    FacilityTransactionRequest,
    FollowupRequest,
    ObjAnalysis,
)
from skyportal.tests import api
from skyportal.tests.fixtures import AllocationFactory, InstrumentFactory
from skyportal.utils.photometry import is_forced_photometry

DATES = {"start_date": "2026-09-10 00:00:00", "end_date": "2026-10-10 00:00:00"}
LOGIN = {"irsa_username": "someone@x.test", "irsa_password": "not-to-be-stored"}
POINT = {
    "mjd": 61300.2,
    "filter": "ztfr",
    "flux": 5200.0,
    "fluxerr": 900.0,
    "zp": 31.4,
    "obs_id": "ztf_20260916200000_000504_zr_c16_o_q1",
    "programid": 2,
    "released": False,
}


@pytest.fixture()
def service_requests():
    """What the analysis service is sent, and its URL."""
    received, arrived = [], threading.Event()

    class Service(BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers["Content-Length"])
            received.append(json.loads(self.rfile.read(size)))
            arrived.set()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status": "pending"}')

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Service)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield received, arrived, f"http://127.0.0.1:{server.server_port}/ztf_forced_phot"
    server.shutdown()


@pytest.fixture()
def allocation(public_group, public_analysis_service, service_requests):
    public_analysis_service.url = service_requests[2]
    public_analysis_service.input_data_types = []
    DBSession().commit()
    allocation = AllocationFactory(
        instrument=InstrumentFactory(
            name=f"ZTF_{uuid.uuid4().hex}",
            filters=["ztfg", "ztfr", "ztfi"],
            api_classname="ZTFAPI",
        ),
        group=public_group,
        pi=str(uuid.uuid4()),
        proposal_id=str(uuid.uuid4()),
        hours_allocated=100,
        types=["forced_photometry"],
        _altdata=json.dumps(
            {"analysis_service_id": public_analysis_service.id, **LOGIN}
        ),
        validity_ranges=[
            {
                "start_date": "2021-02-27T00:00:00.000Z",
                "end_date": "3021-07-20T00:00:00.000Z",
            }
        ],
    )
    yield allocation
    AllocationFactory.teardown(allocation)


def submit(allocation, source, token, **payload):
    return api(
        "POST",
        "followup_request",
        data={
            "allocation_id": allocation.id,
            "obj_id": source.id,
            "payload": {"request_type": "forced_photometry", **DATES, **payload},
        },
        token=token,
    )


def test_an_allocation_with_a_service_measures_with_it(
    allocation, service_requests, public_source, upload_data_token, view_only_token
):
    status, data = submit(allocation, public_source, upload_data_token)
    assert status == 200, data
    received, arrived, _ = service_requests
    assert arrived.wait(20)
    inputs = received[0]["inputs"]
    assert {key: inputs[key] for key in LOGIN} == LOGIN
    assert inputs["obj"] == {
        "id": public_source.id,
        "ra": public_source.ra,
        "dec": public_source.dec,
    }
    assert inputs["analysis_parameters"] == {
        **DATES,
        "max_images": 300,
        "stack_days": 0,
    }

    session = DBSession()
    request = session.get(FollowupRequest, data["data"]["id"])
    transaction = session.scalar(
        sa.select(FacilityTransactionRequest).where(
            FacilityTransactionRequest.followup_request_id == request.id
        )
    )
    analysis_id = transaction.data["analysis_id"]
    analysis = session.get(ObjAnalysis, analysis_id)
    for table in (ObjAnalysis, FollowupRequest, FacilityTransactionRequest):
        for row in session.execute(sa.select(table.__table__)).all():
            assert LOGIN["irsa_password"] not in str(row)

    analysis.status, analysis.status_message = "completed", "1 ZTF flux(es)"
    analysis._data = {"results": {"format": "json", "data": {"photometry": [POINT]}}}
    analysis.save_data()
    session.commit()
    assert commit_photometry(analysis_id, request, session) == (
        "complete: 1 ZTF flux(es)"
    )
    session.commit()

    status, data = api(
        "GET",
        f"sources/{public_source.id}/photometry",
        params={"format": "flux", "magsys": "ab"},
        token=view_only_token,
    )
    assert status == 200
    (saved,) = (p for p in data["data"] if p["mjd"] == pytest.approx(POINT["mjd"]))
    assert saved["flux"] * 10 ** (0.4 * (31.4 - saved["zp"])) == pytest.approx(5200)
    assert saved["origin"] == "fp"
    assert saved["altdata"]["programid"] == 2
    assert saved["altdata"]["released"] is False


def test_a_stacked_request_asks_for_stacks(
    allocation, service_requests, public_source, upload_data_token
):
    status, data = submit(allocation, public_source, upload_data_token, stack_days=7)
    assert status == 200, data
    received, arrived, _ = service_requests
    assert arrived.wait(20)
    assert received[0]["inputs"]["analysis_parameters"]["stack_days"] == 7


def test_stacks_are_refused_without_a_service(
    allocation, public_source, upload_data_token
):
    allocation._altdata = json.dumps({"ipac_email": "someone@x.test"})
    DBSession().commit()
    status, data = submit(allocation, public_source, upload_data_token, stack_days=7)
    assert status == 400
    assert "ztf_forced_phot" in data["message"]


def test_stacks_are_saved_apart_from_single_images(allocation, public_source):
    stacked = {key: value for key, value in POINT.items() if key != "obs_id"}
    stacked.update(exposures=5, first_mjd=61299.0, last_mjd=61305.0)
    request = SimpleNamespace(allocation=allocation, obj_id=public_source.id)
    saved = photometry_data([POINT, stacked], request)
    assert saved["origin"] == ["fp", "fp_stacked"]
    assert saved["altdata"][1]["exposures"] == 5
    assert all(is_forced_photometry(origin) for origin in saved["origin"])


def test_deleting_a_request_deletes_its_analysis(
    allocation, public_source, upload_data_token
):
    status, data = submit(allocation, public_source, upload_data_token)
    assert status == 200, data
    request_id = data["data"]["id"]
    session = DBSession()
    analysis_id = session.scalar(
        sa.select(FacilityTransactionRequest.data).where(
            FacilityTransactionRequest.followup_request_id == request_id
        )
    )["analysis_id"]
    status, data = api(
        "DELETE", f"followup_request/{request_id}", token=upload_data_token
    )
    assert status == 200, data
    session.expire_all()
    assert session.get(ObjAnalysis, analysis_id) is None
    assert session.get(FollowupRequest, request_id) is None
