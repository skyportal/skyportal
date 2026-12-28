import json
import uuid

import sqlalchemy as sa

from skyportal.models import (
    DBSession,
    FacilityTransaction,
    FacilityTransactionRequest,
)
from skyportal.tests import api

SECRET = "dummy-s3cret-value-0123456789"


def test_api_never_returns_stored_credentials(
    public_group_generic_allocation, public_source, upload_data_token, super_admin_token
):
    status, data = api(
        "POST",
        "followup_request",
        data={
            "allocation_id": public_group_generic_allocation.id,
            "obj_id": public_source.id,
            "payload": {
                "priority": 5,
                "start_date": "3010-09-01",
                "end_date": "3012-09-01",
                "observation_choices": public_group_generic_allocation.instrument.to_dict()[
                    "filters"
                ],
                "exposure_time": 300,
                "exposure_counts": 1,
                "maximum_airmass": 2,
                "minimum_lunar_distance": 30,
            },
        },
        token=upload_data_token,
    )
    assert status == 200, data
    request_id = data["data"]["id"]

    marker = str(uuid.uuid4())
    headers = {"Authorization": f"Token {SECRET}", "Accept": "application/json"}
    session = DBSession()
    session.add_all(
        [
            FacilityTransaction(
                followup_request_id=request_id,
                request={"headers": headers, "url": f"https://x.test/{marker}"},
                response={"content": json.dumps({"id": marker, "token": SECRET})},
            ),
            FacilityTransactionRequest(
                followup_request_id=request_id,
                method="GET",
                endpoint=f"https://x.test/{marker}?userpass={SECRET}",
                headers=headers,
                status="complete",
            ),
        ]
    )
    session.commit()

    try:
        for endpoint in (
            f"followup_request/{request_id}",
            f"sources/{public_source.id}",
        ):
            status, data = api("GET", endpoint, token=super_admin_token)
            assert status == 200
            assert marker in json.dumps(data)
            assert SECRET not in json.dumps(data)

        status, data = api(
            "GET", f"followup_request/{request_id}", token=super_admin_token
        )
        queued = data["data"]["transaction_requests"][0]
        assert queued["headers"] == {
            "Authorization": "REDACTED",
            "Accept": "application/json",
        }
        assert queued["endpoint"] == f"https://x.test/{marker}?userpass=REDACTED"
    finally:
        for model in (FacilityTransaction, FacilityTransactionRequest):
            session.execute(
                sa.delete(model).where(model.followup_request_id == request_id)
            )
        session.commit()
