import os
import time
import uuid

import pandas as pd
import pytest

from skyportal.tests import api


@pytest.mark.flaky(reruns=3)
def test_spatial_catalog(super_admin_token, upload_data_token, view_only_token):
    catalog_name = str(uuid.uuid4())

    datafile = f"{os.path.dirname(__file__)}/../../data/gll_psc_v27_small.csv"
    data_out = pd.read_csv(datafile)
    # uppercase, like real catalog names (e.g. 4FGL), to exercise case handling
    entries = [str(uuid.uuid4()).upper() for _ in range(len(data_out))]
    data_out["name"] = entries

    data = {
        "catalog_name": catalog_name,
        "catalog_data": data_out.to_dict(orient="list"),
    }

    status, data = api("POST", "spatial_catalog", data=data, token=super_admin_token)
    assert status == 200

    catalog_id = data["data"]["id"]

    # wait for catalog to load
    for n_times in range(26):
        status, data = api(
            "GET", f"spatial_catalog/{catalog_id}", token=super_admin_token
        )
        if data["status"] == "success" and len(data["data"]["entries"]) == 2:
            break
        time.sleep(2)
    assert n_times < 25

    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 33.043637,
            "dec": 53.36078,
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api("GET", f"sources/{obj_id}", token=view_only_token)
    assert status == 200

    params = {
        "spatialCatalogName": catalog_name,
        "spatialCatalogEntryName": entries[1],
    }
    status, data = api("GET", "sources", token=view_only_token, params=params)
    assert len(data["data"]["sources"]) >= 1
    assert any(source["id"] == obj_id for source in data["data"]["sources"])

    params["spatialCatalogEntryName"] = str(uuid.uuid4())
    status, data = api("GET", "sources", token=view_only_token, params=params)
    assert status == 400
    assert "spatial catalog entry not found" in data["message"]

    status, data = api(
        "DELETE", f"spatial_catalog/{catalog_id}", data=data, token=super_admin_token
    )
    assert status == 200

    status, data = api("GET", f"spatial_catalog/{catalog_id}", token=super_admin_token)
    assert status == 400


def test_spatial_catalog_numeric_strings(super_admin_token):
    catalog_name = str(uuid.uuid4())
    catalog_data = {
        "name": [str(uuid.uuid4())],
        "ra": ["275.112"],
        "dec": ["-12.5"],
        "radius": ["0.1"],
    }

    for ra in (["not a number"], [None], "275.112"):
        status, data = api(
            "POST",
            "spatial_catalog",
            data={
                "catalog_name": catalog_name,
                "catalog_data": {**catalog_data, "ra": ra},
            },
            token=super_admin_token,
        )
        assert status == 400
        assert data["message"] == "ra must be a list of finite numbers."

    status, data = api(
        "POST",
        "spatial_catalog",
        data={"catalog_name": catalog_name, "catalog_data": catalog_data},
        token=super_admin_token,
    )
    assert status == 200
    catalog_id = data["data"]["id"]

    for n_times in range(26):
        status, data = api(
            "GET", f"spatial_catalog/{catalog_id}", token=super_admin_token
        )
        if data["status"] == "success" and len(data["data"]["entries"]) == 1:
            break
        time.sleep(2)
    assert n_times < 25
    assert data["data"]["entries"][0]["data"] == {
        "ra": 275.112,
        "dec": -12.5,
        "radius": 0.1,
    }

    status, data = api(
        "DELETE", f"spatial_catalog/{catalog_id}", token=super_admin_token
    )
    assert status == 200


def test_spatial_catalog_circular_ellipse_keeps_name(super_admin_token):
    catalog_name = str(uuid.uuid4())
    entry_name = str(uuid.uuid4())

    # amaj == amin is ingested as a cone, which must still keep the given name
    data = {
        "catalog_name": catalog_name,
        "catalog_data": {
            "name": [entry_name],
            "ra": [33.04],
            "dec": [53.36],
            "amaj": [0.1],
            "amin": [0.1],
            "phi": [0.0],
        },
    }
    status, data = api("POST", "spatial_catalog", data=data, token=super_admin_token)
    assert status == 200
    catalog_id = data["data"]["id"]

    for n_times in range(26):
        status, data = api(
            "GET", f"spatial_catalog/{catalog_id}", token=super_admin_token
        )
        if data["status"] == "success" and len(data["data"]["entries"]) == 1:
            break
        time.sleep(2)
    assert n_times < 25
    assert data["data"]["entries"][0]["entry_name"] == entry_name

    status, data = api(
        "DELETE", f"spatial_catalog/{catalog_id}", token=super_admin_token
    )
    assert status == 200
