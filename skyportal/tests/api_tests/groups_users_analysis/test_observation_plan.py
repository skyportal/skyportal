import os
import uuid

import numpy as np
from astropy.table import Table

from skyportal.tests import api, retry_until
from skyportal.tests.external.test_moving_objects import (
    add_telescope_and_instrument,
    remove_telescope_and_instrument,
)


def test_observation_plan_tiling(super_admin_token, public_group, gcn_GW190814):
    dateobs = gcn_GW190814.dateobs.strftime("%Y-%m-%dT%H:%M:%S")
    gcnevent_id = gcn_GW190814.id
    localization_id = gcn_GW190814.localizations[0].id

    telescope_id, instrument_id, _, _ = add_telescope_and_instrument(
        "ZTF", super_admin_token, list(range(200, 250))
    )

    request_data = {
        "group_id": public_group.id,
        "instrument_id": instrument_id,
        "pi": "Shri Kulkarni",
        "hours_allocated": 200,
        "validity_ranges": [
            {
                "start_date": "2021-02-27T00:00:00.000Z",
                "end_date": "3021-07-20T00:00:00.000Z",
            }
        ],
        "proposal_id": "COO-2020A-P01",
        "types": ["observation_plan"],
    }

    status, data = api("POST", "allocation", data=request_data, token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    allocation_id = data["data"]["id"]

    requests_data = [
        {
            "allocation_id": allocation_id,
            "gcnevent_id": gcnevent_id,
            "localization_id": localization_id,
            "payload": {
                "start_date": "2020-07-16 01:01:01",
                "end_date": "2020-07-17 01:01:01",
                "filter_strategy": "block",
                "schedule_strategy": "tiling",
                "schedule_type": "greedy_slew",
                "exposure_time": 300,
                "filters": "ztfr",
                "maximum_airmass": 2.0,
                "integrated_probability": 100,
                "minimum_time_difference": 30,
                "queue_name": str(uuid.uuid4()),
                "program_id": "Partnership",
                "subprogram_name": "GRB",
                "galactic_latitude": 10,
            },
        }
        for _ in range(2)
    ]

    for request_data in requests_data:
        status, data = api(
            "POST", "observation_plan", data=request_data, token=super_admin_token
        )
        assert status == 200
        assert data["status"] == "success"

    def plans_ready():
        status, data = api(
            "GET",
            "observation_plan",
            params={
                "includePlannedObservations": "true",
                "dateobs": dateobs,
                "instrumentID": instrument_id,
            },
            token=super_admin_token,
        )
        assert status == 200
        assert data["status"] == "success"

        # get those which have been created on the right event
        requests = [
            d
            for d in data["data"]["requests"]
            if d["gcnevent_id"] == gcnevent_id and d["allocation_id"] == allocation_id
        ]
        assert len(requests) == len(requests_data)
        for d in requests:
            # the server records which skymap the plan was made from, so the
            # stored payload is the submitted one plus that key
            stored = {k: v for k, v in d["payload"].items() if k != "localization_name"}
            assert "localization_name" in d["payload"]
            assert any(
                stored == request_data["payload"] for request_data in requests_data
            )
            observation_plans = d["observation_plans"]
            assert len(observation_plans) == 1
            observation_plan = observation_plans[0]

            assert any(
                observation_plan["plan_name"] == request_data["payload"]["queue_name"]
                for request_data in requests_data
            )
            assert any(
                observation_plan["validity_window_start"]
                == request_data["payload"]["start_date"].replace(" ", "T")
                for request_data in requests_data
            )
            assert any(
                observation_plan["validity_window_end"]
                == request_data["payload"]["end_date"].replace(" ", "T")
                for request_data in requests_data
            )

            planned_observations = observation_plan["planned_observations"]

            assert all(
                obs["filt"] == requests_data[0]["payload"]["filters"]
                for obs in planned_observations
            )
            assert all(
                obs["exposure_time"]
                == int(requests_data[0]["payload"]["exposure_time"])
                for obs in planned_observations
            )
        return [d["id"] for d in requests]

    request_ids = retry_until(plans_ready, timeout=60)

    # exercise the (async) delete path: DELETE each request and verify it is gone
    for request_id in request_ids:
        status, data = api(
            "DELETE", f"observation_plan/{request_id}", token=super_admin_token
        )
        assert status == 200, data
        assert data["status"] == "success"

    status, data = api(
        "GET",
        "observation_plan",
        params={"dateobs": dateobs, "instrumentID": instrument_id},
        token=super_admin_token,
    )
    assert status == 200
    remaining = [
        d
        for d in data["data"]["requests"]
        if d["gcnevent_id"] == gcnevent_id and d["allocation_id"] == allocation_id
    ]
    assert len(remaining) == 0

    remove_telescope_and_instrument(telescope_id, instrument_id, super_admin_token)


def test_observation_plan_combined(super_admin_token, public_group, gcn_GW190814):
    """Exercise the combined (submit_multiple) plan-generation path and delete."""
    dateobs = gcn_GW190814.dateobs.strftime("%Y-%m-%dT%H:%M:%S")
    gcnevent_id = gcn_GW190814.id
    localization_id = gcn_GW190814.localizations[0].id

    telescope_id, instrument_id, _, _ = add_telescope_and_instrument(
        "ZTF", super_admin_token, list(range(200, 250))
    )

    allocation_data = {
        "group_id": public_group.id,
        "instrument_id": instrument_id,
        "pi": "Shri Kulkarni",
        "hours_allocated": 200,
        "validity_ranges": [
            {
                "start_date": "2021-02-27T00:00:00.000Z",
                "end_date": "3021-07-20T00:00:00.000Z",
            }
        ],
        "proposal_id": "COO-2020A-P01",
        "types": ["observation_plan"],
    }

    status, data = api(
        "POST", "allocation", data=allocation_data, token=super_admin_token
    )
    assert status == 200
    assert data["status"] == "success"
    allocation_id = data["data"]["id"]

    observation_plans = [
        {
            "allocation_id": allocation_id,
            "gcnevent_id": gcnevent_id,
            "localization_id": localization_id,
            "payload": {
                "start_date": "2020-07-16 01:01:01",
                "end_date": "2020-07-17 01:01:01",
                "filter_strategy": "block",
                "schedule_strategy": "tiling",
                "schedule_type": "greedy_slew",
                "exposure_time": 300,
                "filters": "ztfr",
                "maximum_airmass": 2.0,
                "integrated_probability": 100,
                "minimum_time_difference": 30,
                "queue_name": str(uuid.uuid4()),
                "program_id": "Partnership",
                "subprogram_name": "GRB",
                "galactic_latitude": 10,
            },
        }
        for _ in range(2)
    ]

    # combine_plans=True groups the requests so the queue calls submit_multiple
    status, data = api(
        "POST",
        "observation_plan",
        data={"observation_plans": observation_plans, "combine_plans": True},
        token=super_admin_token,
    )
    assert status == 200, data
    assert data["status"] == "success"

    def combined_plans_ready():
        status, data = api(
            "GET",
            "observation_plan",
            params={
                "includePlannedObservations": "true",
                "dateobs": dateobs,
                "instrumentID": instrument_id,
            },
            token=super_admin_token,
        )
        assert status == 200
        assert data["status"] == "success"

        requests = [
            d
            for d in data["data"]["requests"]
            if d["gcnevent_id"] == gcnevent_id and d["allocation_id"] == allocation_id
        ]
        assert len(requests) == len(observation_plans)
        # every request should be combined (share a combined_id) and complete
        assert all(d["combined_id"] is not None for d in requests)
        assert all(d["status"] == "complete" for d in requests)
        for d in requests:
            assert len(d["observation_plans"]) == 1
        return [d["id"] for d in requests]

    request_ids = retry_until(combined_plans_ready, timeout=60)

    # exercise the (async) delete path on the combined requests
    for request_id in request_ids:
        status, data = api(
            "DELETE", f"observation_plan/{request_id}", token=super_admin_token
        )
        assert status == 200, data
        assert data["status"] == "success"

    remove_telescope_and_instrument(telescope_id, instrument_id, super_admin_token)


def test_observation_plan_galaxy(
    super_admin_token, view_only_token, public_group, gcn_GW190814
):
    gcnevent_id = gcn_GW190814.id
    localization_id = gcn_GW190814.localizations[0].id

    catalog_name = "test_galaxy_catalog"
    # in case the catalog already exists, delete it.
    status, data = api(
        "DELETE", f"galaxy_catalog/{catalog_name}", token=super_admin_token
    )

    datafile = f"{os.path.dirname(__file__)}/../../../../data/CLU_mini.hdf5"
    data = {
        "catalog_name": catalog_name,
        "catalog_data": Table.read(datafile)
        .to_pandas()
        .replace({np.nan: None})
        .to_dict(orient="list"),
    }

    status, data = api("POST", "galaxy_catalog", data=data, token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"

    telescope_id, instrument_id, _, _ = add_telescope_and_instrument(
        "ZTF", super_admin_token, list(range(200, 250))
    )

    def galaxies_loaded():
        status, data = api(
            "GET",
            "galaxy_catalog",
            token=view_only_token,
            params={"catalog_name": catalog_name},
        )
        assert status == 200
        galaxies = data["data"]["galaxies"]
        assert len(galaxies) == 92
        assert any(
            d["name"] == "6dFgs gJ0001313-055904" and d["mstar"] == 336.60756522868667
            for d in galaxies
        )

    retry_until(galaxies_loaded, timeout=50)

    request_data = {
        "group_id": public_group.id,
        "instrument_id": instrument_id,
        "pi": "Shri Kulkarni",
        "hours_allocated": 200,
        "validity_ranges": [
            {
                "start_date": "2021-02-27T00:00:00.000Z",
                "end_date": "3021-07-20T00:00:00.000Z",
            }
        ],
        "proposal_id": "COO-2020A-P01",
        "types": ["observation_plan"],
    }

    status, data = api("POST", "allocation", data=request_data, token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    allocation_id = data["data"]["id"]

    requests_data = [
        {
            "allocation_id": allocation_id,
            "gcnevent_id": gcnevent_id,
            "localization_id": localization_id,
            "payload": {
                "start_date": "2020-07-16 01:01:01",
                "end_date": "2020-07-17 01:01:01",
                "filter_strategy": "block",
                "schedule_strategy": "galaxy",
                "galaxy_catalog": catalog_name,
                "schedule_type": "greedy_slew",
                "exposure_time": 300,
                "filters": "ztfr",
                "maximum_airmass": 2.5,
                "integrated_probability": 100,
                "minimum_time_difference": 30,
                "queue_name": str(uuid.uuid4()),
                "program_id": "Partnership",
                "subprogram_name": "GRB",
                "galactic_latitude": 10,
            },
        }
        for _ in range(2)
    ]

    for request_data in requests_data:
        status, data = api(
            "POST", "observation_plan", data=request_data, token=super_admin_token
        )
        assert status == 200
        assert data["status"] == "success"

    def galaxy_plans_ready():
        status, data = api(
            "GET",
            "observation_plan",
            params={"includePlannedObservations": "true"},
            token=super_admin_token,
        )
        assert status == 200
        assert data["status"] == "success"

        # get those which have been created on the right event
        requests = [
            d
            for d in data["data"]["requests"]
            if d["gcnevent_id"] == gcnevent_id and d["allocation_id"] == allocation_id
        ]
        assert len(requests) == len(requests_data)

        for i, d in enumerate(requests):
            assert any(
                d["payload"]["queue_name"] == request_data["payload"]["queue_name"]
                for request_data in requests_data
            )
            observation_plans = d["observation_plans"]
            assert len(observation_plans) == 1
            observation_plan = observation_plans[0]

            assert any(
                observation_plan["plan_name"] == request_data["payload"]["queue_name"]
                for request_data in requests_data
            )
            assert observation_plan["validity_window_start"] == requests_data[0][
                "payload"
            ]["start_date"].replace(" ", "T")
            assert observation_plan["validity_window_end"] == requests_data[0][
                "payload"
            ]["end_date"].replace(" ", "T")

            planned_observations = observation_plan["planned_observations"]
            assert len(planned_observations) >= 2

            assert all(
                obs["filt"] == requests_data[i]["payload"]["filters"]
                for obs in planned_observations
            )
            assert all(
                obs["exposure_time"]
                == int(requests_data[i]["payload"]["exposure_time"])
                for obs in planned_observations
            )

    retry_until(galaxy_plans_ready, timeout=60)

    remove_telescope_and_instrument(telescope_id, instrument_id, super_admin_token)


def test_rejected_manual_observation_plan_persists_nothing(
    super_admin_token, public_group, gcn_GW190814
):
    telescope_id, instrument_id, _, _ = add_telescope_and_instrument(
        "ZTF", super_admin_token
    )
    allocation_data = {
        "group_id": public_group.id,
        "instrument_id": instrument_id,
        "pi": "Shri Kulkarni",
        "hours_allocated": 200,
        "validity_ranges": [
            {
                "start_date": "2021-02-27T00:00:00.000Z",
                "end_date": "3021-07-20T00:00:00.000Z",
            }
        ],
        "proposal_id": "COO-2020A-P01",
        "types": ["observation_plan"],
    }
    status, data = api(
        "POST", "allocation", data=allocation_data, token=super_admin_token
    )
    assert status == 200
    allocation_id = data["data"]["id"]

    planned_observation = {
        "dateobs": "2019-08-14T22:00:00",
        "field_id": 1,
        "exposure_time": 30,
        "weight": 1.0,
        "filt": "ztfg",
        "planned_observation_id": 0,
        "overhead_per_exposure": 10,
    }
    manual_plan = {
        "gcnevent_id": gcn_GW190814.id,
        "localization_id": gcn_GW190814.localizations[0].id,
        "allocation_id": allocation_id,
        "status": "complete",
        "payload": {},
        "plan_name": str(uuid.uuid4()),
        "observation_plans": [
            {
                "validity_window_start": "2019-08-14T21:00:00",
                "validity_window_end": "2019-08-15T21:00:00",
                "status": "complete",
                "planned_observations": [planned_observation],
            }
        ],
    }

    status, data = api(
        "POST",
        "observation_plan/manual",
        data={**manual_plan, "allocation_id": 99999999},
        token=super_admin_token,
    )
    assert status == 403
    assert "Cannot access allocation with ID: 99999999" in data["message"]

    # ztfg is not one of the instrument's filters
    status, data = api(
        "POST", "observation_plan/manual", data=manual_plan, token=super_admin_token
    )
    assert status == 400
    assert "filter" in data["message"]

    # Nothing was kept, so the same plan name gets past the plan insert this time.
    planned_observation["filt"] = "ztfr"
    planned_observation["dateobs"] = "not a date"
    status, data = api(
        "POST", "observation_plan/manual", data=manual_plan, token=super_admin_token
    )
    assert status == 400
    assert "Invalid planned observation dateobs" in data["message"]

    status, data = api(
        "GET",
        "observation_plan",
        params={"instrumentID": instrument_id},
        token=super_admin_token,
    )
    assert status == 200
    assert data["data"]["requests"] == []

    remove_telescope_and_instrument(telescope_id, instrument_id, super_admin_token)


def test_observation_plan_geojson_field_ids_delete_fields(
    super_admin_token, public_group, gcn_GW190814
):
    telescope_id, instrument_id, _, _ = add_telescope_and_instrument(
        "ZTF", super_admin_token, [200, 201]
    )
    allocation_data = {
        "group_id": public_group.id,
        "instrument_id": instrument_id,
        "pi": "Shri Kulkarni",
        "hours_allocated": 200,
        "validity_ranges": [
            {
                "start_date": "2021-02-27T00:00:00.000Z",
                "end_date": "3021-07-20T00:00:00.000Z",
            }
        ],
        "proposal_id": "COO-2020A-P01",
        "types": ["observation_plan"],
    }
    status, data = api(
        "POST", "allocation", data=allocation_data, token=super_admin_token
    )
    assert status == 200
    allocation_id = data["data"]["id"]

    manual_plan = {
        "gcnevent_id": gcn_GW190814.id,
        "localization_id": gcn_GW190814.localizations[0].id,
        "allocation_id": allocation_id,
        "status": "complete",
        "payload": {},
        "plan_name": str(uuid.uuid4()),
        "observation_plans": [
            {
                "validity_window_start": "2019-08-14T21:00:00",
                "validity_window_end": "2019-08-15T21:00:00",
                "status": "complete",
                "planned_observations": [
                    {
                        "dateobs": "2019-08-14T22:00:00",
                        "field_id": field_id,
                        "exposure_time": 30,
                        "weight": 1.0,
                        "filt": "ztfr",
                        "planned_observation_id": i,
                        "overhead_per_exposure": 10,
                    }
                    for i, field_id in enumerate([200, 201])
                ],
            }
        ],
    }
    status, data = api(
        "POST", "observation_plan/manual", data=manual_plan, token=super_admin_token
    )
    assert status == 200, data
    request_id = data["data"]["id"]

    # the skymap selects fields by tile number and deletes them by field_ids
    status, data = api(
        "GET", f"observation_plan/{request_id}/geojson", token=super_admin_token
    )
    assert status == 200, data
    tiles = [f["properties"]["field_id"] for f in data["data"]["geojson"]]
    assert sorted(tiles) == [200, 201]
    field_ids = data["data"]["field_ids"]
    assert len(field_ids) == len(tiles)

    status, data = api(
        "DELETE",
        f"observation_plan/{request_id}/fields",
        data={"fieldIds": [field_ids[tiles.index(200)]]},
        token=super_admin_token,
    )
    assert status == 200, data

    status, data = api(
        "GET", f"observation_plan/{request_id}/geojson", token=super_admin_token
    )
    assert status == 200, data
    assert [f["properties"]["field_id"] for f in data["data"]["geojson"]] == [201]
    assert data["data"]["field_ids"] == [field_ids[tiles.index(201)]]

    status, data = api(
        "DELETE", f"observation_plan/{request_id}", token=super_admin_token
    )
    assert status == 200, data

    remove_telescope_and_instrument(telescope_id, instrument_id, super_admin_token)


def test_get_observation_plans_returns_newest_first(
    super_admin_token, public_group, gcn_GW190814
):
    telescope_id, instrument_id, _, _ = add_telescope_and_instrument(
        "ZTF", super_admin_token, [200, 201]
    )
    request_data = {
        "group_id": public_group.id,
        "instrument_id": instrument_id,
        "pi": "Shri Kulkarni",
        "hours_allocated": 200,
        "validity_ranges": [
            {
                "start_date": "2021-02-27T00:00:00.000Z",
                "end_date": "3021-07-20T00:00:00.000Z",
            }
        ],
        "proposal_id": "COO-2020A-P01",
        "types": ["observation_plan"],
    }
    status, data = api("POST", "allocation", data=request_data, token=super_admin_token)
    assert status == 200, data
    allocation_id = data["data"]["id"]

    created_ids = []
    for _ in range(2):
        manual_plan = {
            "gcnevent_id": gcn_GW190814.id,
            "localization_id": gcn_GW190814.localizations[0].id,
            "allocation_id": allocation_id,
            "status": "complete",
            "payload": {"scheduler": "m4opt"},
            "plan_name": str(uuid.uuid4()),
            "observation_plans": [
                {
                    "validity_window_start": "2019-08-14T21:00:00",
                    "validity_window_end": "2019-08-15T21:00:00",
                    "status": "complete",
                    "planned_observations": [
                        {
                            "dateobs": "2019-08-14T22:00:00",
                            "field_id": 200,
                            "exposure_time": 30,
                            "weight": 1.0,
                            "filt": "ztfr",
                            "planned_observation_id": 0,
                            "overhead_per_exposure": 10,
                        }
                    ],
                }
            ],
        }
        status, data = api(
            "POST", "observation_plan/manual", data=manual_plan, token=super_admin_token
        )
        assert status == 200, data
        created_ids.append(data["data"]["id"])

    status, data = api(
        "GET",
        "observation_plan",
        params={"numPerPage": 1, "pageNumber": 1},
        token=super_admin_token,
    )
    assert status == 200, data
    assert len(data["data"]["requests"]) == 1
    assert data["data"]["requests"][0]["id"] == created_ids[-1]

    for request_id in created_ids:
        api("DELETE", f"observation_plan/{request_id}", token=super_admin_token)
    remove_telescope_and_instrument(telescope_id, instrument_id, super_admin_token)


def test_default_observation_plan_campaign_link(super_admin_token, public_group):
    telescope_id, instrument_id, _, _ = add_telescope_and_instrument(
        "ZTF", super_admin_token, [200, 201]
    )
    status, data = api(
        "POST",
        "allocation",
        data={
            "group_id": public_group.id,
            "instrument_id": instrument_id,
            "pi": "Shri Kulkarni",
            "hours_allocated": 200,
            "validity_ranges": [
                {
                    "start_date": "2021-02-27T00:00:00.000Z",
                    "end_date": "3021-07-20T00:00:00.000Z",
                }
            ],
            "proposal_id": "COO-2020A-P01",
            "types": ["observation_plan"],
        },
        token=super_admin_token,
    )
    assert status == 200, data
    allocation_id = data["data"]["id"]

    base_payload = {
        "filter_strategy": "block",
        "schedule_strategy": "tiling",
        "schedule_type": "greedy_slew",
        "exposure_time": 300,
        "filters": "ztfr",
        "maximum_airmass": 2.0,
        "integrated_probability": 100,
        "minimum_time_difference": 30,
        "program_id": "Partnership",
        "subprogram_name": "GW",
    }

    # 1. Standalone default observation plan (no campaign_plan_id) still works unchanged
    standalone_name = f"standalone-{uuid.uuid4()}"
    status, data = api(
        "POST",
        "default_observation_plan",
        data={
            "allocation_id": allocation_id,
            "default_plan_name": standalone_name,
            "payload": dict(base_payload),
        },
        token=super_admin_token,
    )
    assert status == 200, data
    standalone_id = data["data"]["id"]

    status, data = api(
        "GET", f"default_observation_plan/{standalone_id}", token=super_admin_token
    )
    assert status == 200, data
    assert data["data"]["campaign_plan_id"] is None
    assert data["data"]["campaign_plan"] is None

    # 2. Publish a campaign plan and link a new default observation plan to it
    plan_key = f"ztf-gw-{uuid.uuid4().hex[:8]}"
    status, data = api(
        "POST",
        f"campaign_plans/{public_group.id}",
        data={
            "group_id": public_group.id,
            "plan_key": plan_key,
            "trigger_type": "gw",
            "mode": "rehearsal",
            "dry_run": True,
            "steps": [
                {
                    "key": "ztf-search",
                    "phase": "search",
                    "allocation_id": allocation_id,
                    "start_minute": 60,
                    "end_minute": 1440,
                    "payload": dict(base_payload),
                }
            ],
        },
        token=super_admin_token,
    )
    assert status == 200, data
    campaign_plan_id = data["data"]["id"]

    # Linked plan can enable auto_send without standalone GCN filters (campaign gates it)
    linked_name = f"campaign-linked-{uuid.uuid4()}"
    status, data = api(
        "POST",
        "default_observation_plan",
        data={
            "allocation_id": allocation_id,
            "default_plan_name": linked_name,
            "payload": dict(base_payload),
            "auto_send": True,
            "campaign_plan_id": campaign_plan_id,
        },
        token=super_admin_token,
    )
    assert status == 200, data
    linked_id = data["data"]["id"]

    status, data = api(
        "GET", f"default_observation_plan/{linked_id}", token=super_admin_token
    )
    assert status == 200, data
    assert data["data"]["campaign_plan_id"] == campaign_plan_id
    assert data["data"]["campaign_plan"]["plan_key"] == plan_key

    # 3. A campaign plan step can reference default_observation_plan_id and omit allocation_id
    status, data = api(
        "POST",
        f"campaign_plans/{public_group.id}",
        data={
            "group_id": public_group.id,
            "plan_key": plan_key,
            "trigger_type": "gw",
            "mode": "rehearsal",
            "dry_run": True,
            "steps": [
                {
                    "key": "ztf-from-default",
                    "phase": "search",
                    "default_observation_plan_id": linked_id,
                    "start_minute": 60,
                    "end_minute": 1440,
                    "payload": {"exposure_time": 180},
                }
            ],
        },
        token=super_admin_token,
    )
    assert status == 200, data
    saved_step = data["data"]["definition"]["steps"][0]
    assert saved_step["allocation_id"] == allocation_id
    assert saved_step["default_observation_plan_id"] == linked_id
    assert saved_step["payload"]["exposure_time"] == 180
    assert saved_step["payload"]["filters"] == "ztfr"

    api("DELETE", f"default_observation_plan/{standalone_id}", token=super_admin_token)
    api("DELETE", f"default_observation_plan/{linked_id}", token=super_admin_token)
    remove_telescope_and_instrument(telescope_id, instrument_id, super_admin_token)
