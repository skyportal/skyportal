import base64
import json
import os
import socketserver
import time
import uuid

from tdtax import __version__, taxonomy

from skyportal.tests import api, retry_until

analysis_port = 6802


def test_post_new_analysis_service(analysis_service_token, public_group):
    name = str(uuid.uuid4())

    optional_analysis_parameters = {"test_parameters": ["test_value_1", "test_value_2"]}

    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:5000/analysis/{name}",
        "optional_analysis_parameters": json.dumps(optional_analysis_parameters),
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]
    status, data = api(
        "GET", f"analysis_service/{analysis_service_id}", token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"
    for key in post_data:
        if key != "group_ids":
            assert data["data"][key] == post_data[key]
        else:
            assert sorted(g["id"] for g in data["data"]["groups"]) == sorted(
                post_data["group_ids"]
            )

    status, data = api(
        "DELETE",
        f"analysis_service/{analysis_service_id}",
        token=analysis_service_token,
    )
    assert status == 200
    assert data["status"] == "success"


def test_update_analysis_service(analysis_service_token, public_group):
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:5000/analysis/{name}",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    new_post_data = {"version": "2.0", "timeout": 120.0}

    status, data = api(
        "PATCH",
        f"analysis_service/{analysis_service_id}",
        data=new_post_data,
        token=analysis_service_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api(
        "GET", f"analysis_service/{analysis_service_id}", token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    for key in new_post_data:
        assert data["data"][key] == new_post_data[key]

    status, data = api(
        "DELETE",
        f"analysis_service/{analysis_service_id}",
        token=analysis_service_token,
    )
    assert status == 200
    assert data["status"] == "success"


def test_update_analysis_service_groups(super_admin_token, public_group, public_group2):
    # Super admin, so the group-membership check passes and we reach the
    # groups reassignment (the fixed code path).
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:5000/analysis/{name}",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=super_admin_token
    )
    assert status == 200
    assert data["status"] == "success"
    analysis_service_id = data["data"]["id"]

    # Reassigning groups on an existing service must not raise the async
    # greenlet_spawn error from lazy-loading the old groups collection to diff it.
    status, data = api(
        "PATCH",
        f"analysis_service/{analysis_service_id}",
        data={"group_ids": [public_group.id, public_group2.id]},
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api(
        "GET", f"analysis_service/{analysis_service_id}", token=super_admin_token
    )
    assert status == 200
    assert sorted(g["id"] for g in data["data"]["groups"]) == sorted(
        [public_group.id, public_group2.id]
    )

    status, data = api(
        "DELETE",
        f"analysis_service/{analysis_service_id}",
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"


def test_update_default_analysis(super_admin_token, public_group, public_group2):
    # Super admin so the group-membership check passes for both groups.
    name = str(uuid.uuid4())
    optional_analysis_parameters = {"first": ["a", "b"], "second": ["x"]}
    post_data = {
        "name": name,
        "display_name": "test default analysis update",
        "description": "A test default analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:5000/analysis/{name}",
        "optional_analysis_parameters": json.dumps(optional_analysis_parameters),
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }
    status, data = api(
        "POST", "analysis_service", data=post_data, token=super_admin_token
    )
    assert status == 200
    analysis_service_id = data["data"]["id"]

    url = f"analysis_service/{analysis_service_id}/default_analysis"
    status, data = api(
        "POST",
        url,
        data={
            "default_analysis_parameters": {"first": "a"},
            "source_filter": {"group_id": public_group.id},
            "daily_limit": 1,
            "group_ids": [public_group.id],
        },
        token=super_admin_token,
    )
    assert status == 200
    default_analysis_id = data["data"]["id"]

    # Partial update: change params + source_filter + reassign groups (the group
    # reassignment is the lazy-load path that must not raise greenlet_spawn).
    status, data = api(
        "PATCH",
        f"{url}/{default_analysis_id}",
        data={
            "default_analysis_parameters": {"first": "b", "second": "x"},
            "source_filter": {"group_id": public_group2.id},
            "daily_limit": 5,
            "group_ids": [public_group.id, public_group2.id],
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api("GET", f"{url}/{default_analysis_id}", token=super_admin_token)
    assert status == 200
    d = data["data"]
    assert d["default_analysis_parameters"] == {"first": "b", "second": "x"}
    assert d["source_filter"] == {"group_id": public_group2.id}
    assert sorted(g["id"] for g in d["groups"]) == sorted(
        [public_group.id, public_group2.id]
    )

    # A param key not declared in optional_analysis_parameters is rejected.
    status, data = api(
        "PATCH",
        f"{url}/{default_analysis_id}",
        data={"default_analysis_parameters": {"undeclared_key": "z"}},
        token=super_admin_token,
    )
    assert status == 400

    status, data = api(
        "DELETE", f"{url}/{default_analysis_id}", token=super_admin_token
    )
    assert status == 200


def test_get_default_analyses_of_all_services(super_admin_token, public_group):
    default_analysis_ids = []
    for _ in range(2):
        name = str(uuid.uuid4())
        status, data = api(
            "POST",
            "analysis_service",
            data={
                "name": name,
                "display_name": "test default analysis list",
                "url": f"http://localhost:5000/analysis/{name}",
                "authentication_type": "none",
                "analysis_type": "lightcurve_fitting",
                "input_data_types": ["photometry"],
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200
        analysis_service_id = data["data"]["id"]

        status, data = api(
            "POST",
            f"analysis_service/{analysis_service_id}/default_analysis",
            data={
                "source_filter": {"group_id": public_group.id},
                "daily_limit": 1,
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200
        default_analysis_ids.append(data["data"]["id"])

    status, data = api(
        "GET", "analysis_service/default_analysis", token=super_admin_token
    )
    assert status == 200
    listed = {d["id"]: d for d in data["data"]}
    for default_analysis_id in default_analysis_ids:
        assert default_analysis_id in listed
        assert listed[default_analysis_id]["groups"][0]["id"] == public_group.id

    # Writes still need a service ID.
    status, data = api(
        "POST",
        "analysis_service/default_analysis",
        data={"source_filter": {"group_id": public_group.id}, "daily_limit": 1},
        token=super_admin_token,
    )
    assert status == 400
    assert "analysis service ID is required" in data["message"]


def test_get_two_analysis_services(analysis_service_token, public_group):
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:5000/analysis/{name}",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"
    analysis_service_id = data["data"]["id"]

    name_1 = str(uuid.uuid4())
    post_data_1 = {
        "name": name_1,
        "display_name": "another test analysis service name",
        "description": "Another test analysis service description",
        "version": "1.1",
        "contact_name": "Henrietta Swan Leavitt",
        "contact_email": "hsl@harvard.edu",
        "url": f"http://localhost:5000/analysis/{name_1}",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["spectra"],
        "timeout": 1200.0,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data_1, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"
    analysis_service_id_1 = data["data"]["id"]

    status, data = api("GET", "analysis_service", token=analysis_service_token)
    assert status == 200
    assert data["status"] == "success"

    as_ids = [a["id"] for a in data["data"]]
    assert {analysis_service_id, analysis_service_id_1} == set(as_ids)

    for as_id in [analysis_service_id, analysis_service_id_1]:
        status, data = api(
            "DELETE", f"analysis_service/{as_id}", token=analysis_service_token
        )
        assert status == 200
        assert data["status"] == "success"


def test_missing_required_analysis_service_parameter(
    analysis_service_token, public_group
):
    # Do not send `analysis_type` as required

    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "authentication_type": "none",
        "url": f"http://localhost:5000/analysis/{name}",
        "contact_name": "Vera Rubin",
        "input_data_types": ["photometry", "redshift"],
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 400
    assert "Invalid/missing parameters" in data["message"]


def test_duplicate_analysis_service(analysis_service_token, public_group):
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "url": f"http://localhost:5000/analysis/{name}",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )

    assert status == 200
    assert data["status"] == "success"
    analysis_service_id = data["data"]["id"]

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 400
    assert "duplicate key value violates unique constraint" in data["message"]

    status, data = api(
        "DELETE",
        f"analysis_service/{analysis_service_id}",
        token=analysis_service_token,
    )
    assert status == 200
    assert data["status"] == "success"


def test_bad_url(analysis_service_token, public_group):
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "url": f"my_code_{name}.py",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )

    assert status == 400
    assert "a valid `url` is required" in data["message"]


def test_bad_authentication_type(analysis_service_token, public_group):
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "url": f"http://localhost:5000/analysis/{name}",
        "authentication_type": "oauth2",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )

    assert status == 400
    assert (
        "`authentication_type` must be one of: none, header_token," in data["message"]
    )


def test_authentication_credentials(analysis_service_token, public_group):
    name = str(uuid.uuid4())

    authinfo = {"header_token": {"Authorization": "Bearer MY_TOKEN"}}
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "url": f"http://localhost:5000/analysis/{name}",
        "authentication_type": "header_token",
        "_authinfo": json.dumps(authinfo),
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    analysis_service_id = data["data"]["id"]
    status, data = api(
        "GET", f"analysis_service/{analysis_service_id}", token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    # do the credentials match?
    data["data"]["authinfo"] = authinfo

    status, data = api(
        "DELETE",
        f"analysis_service/{analysis_service_id}",
        token=analysis_service_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # Send auth info but for the wrong authentication type
    name = str(uuid.uuid4())
    authinfo = {"header_token": {"Authorization": "Bearer MY_TOKEN"}}
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "url": f"http://localhost:5000/analysis/{name}",
        "authentication_type": "api_key",
        "_authinfo": json.dumps(authinfo),
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 400
    assert """`_authinfo` must contain a key for "api_key".""" in data["message"]


def test_add_and_retrieve_analysis_service_group_access(
    analysis_service_token_two_groups,
    public_group2,
    public_group,
    analysis_service_token,
):
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:5000/analysis/{name}",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group2.id],
    }

    status, data = api(
        "POST",
        "analysis_service",
        data=post_data,
        token=analysis_service_token_two_groups,
    )
    assert status == 200
    assert data["status"] == "success"
    analysis_service_id = data["data"]["id"]

    # This token does not belong to public_group2
    status, data = api(
        "GET", f"analysis_service/{analysis_service_id}", token=analysis_service_token
    )
    assert status == 403

    # Both tokens should be able to view this analysis service
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:5000/analysis/{name}",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id, public_group2.id],
    }
    status, data = api(
        "POST",
        "analysis_service",
        data=post_data,
        token=analysis_service_token_two_groups,
    )
    assert status == 200
    assert data["status"] == "success"
    analysis_service_id = data["data"]["id"]

    status, data = api(
        "GET", f"analysis_service/{analysis_service_id}", token=analysis_service_token
    )
    assert status == 200
    status, data = api(
        "GET",
        f"analysis_service/{analysis_service_id}",
        token=analysis_service_token_two_groups,
    )
    assert status == 200


def test_run_analysis_with_correct_and_incorrect_token(
    analysis_service_token, analysis_token, public_group, public_source
):
    name = str(uuid.uuid4())

    optional_analysis_parameters = {"test_parameters": ["test_value_1", "test_value_2"]}

    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        # this is the URL/port of the SN analysis service that will be running during testing
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "optional_analysis_parameters": json.dumps(optional_analysis_parameters),
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_id = data["data"].get("id")
    assert analysis_id is not None

    params = {"includeAnalysisData": True}

    def analysis_started():
        status, data = api(
            "GET", f"obj/analysis/{analysis_id}", token=analysis_token, params=params
        )
        assert status == 200
        assert data["data"]["analysis_service_id"] == analysis_service_id
        assert data["data"]["status"] != "queued", (
            f"analysis was not started properly ({data['data']['status_message']})"
        )
        return data

    data = retry_until(analysis_started, timeout=100)
    analysis_status = data["data"]["status"]

    # Since this is random data, this fit might succeed (usually) or fail (seldom)
    # that's ok because it means we're getting the
    # roundtrip return of the webhhook
    if analysis_status == "success":
        assert set(data["data"]["data"].keys()) == {
            "inference_data",
            "plots",
            "results",
        }

    # try to start an analysis with the wrong token access
    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_service_token,
    )
    assert status == 403


def test_run_analysis_with_bad_inputs(
    analysis_service_token, analysis_token, public_group, public_source
):
    name = str(uuid.uuid4())

    optional_analysis_parameters = {"test_parameters": ["test_value_1", "test_value_2"]}

    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "optional_analysis_parameters": json.dumps(optional_analysis_parameters),
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    # bad analysis service id
    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/999999999",
        token=analysis_token,
    )
    assert status == 403
    assert data["message"].find("Could not access Analysis Service") != -1

    # bad obj id
    status, data = api(
        "POST",
        f"obj/badObjectName1/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 404
    assert data["message"].find("not found") != -1

    # bad resource type. This route does not exist.
    status, data = api(
        "POST",
        f"candidate/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 405


def test_run_analysis_with_down_and_wrong_analysis_service(
    analysis_service_token, analysis_token, public_group, public_source
):
    name = str(uuid.uuid4())

    optional_analysis_parameters = {"test_parameters": ["test_value_1", "test_value_2"]}

    # get an unused port on localhost
    with socketserver.TCPServer(("localhost", 0), None) as s:
        unused_port = s.server_address[1]

    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{unused_port}/analysis/demo_analysis",
        "optional_analysis_parameters": json.dumps(optional_analysis_parameters),
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    # this should still go through but the analysis
    # itself should not work because we're sending this off
    # to a service that does not exist
    assert status == 200
    assert data["status"] == "success"

    analysis_id = data["data"].get("id")
    assert analysis_id is not None

    def analysis_done():
        status, data = api("GET", f"obj/analysis/{analysis_id}", token=analysis_token)
        assert status == 200
        assert data["data"]["status"] != "queued"
        return data["data"]["status"]

    assert retry_until(analysis_done, timeout=100) == "failure"

    # now try a bad endpoint
    name_bad_endpoint = str(uuid.uuid4())

    post_data = {
        "name": name_bad_endpoint,
        "display_name": "a bad endpoint test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/bad_endpoint_analysis",
        "optional_analysis_parameters": json.dumps(optional_analysis_parameters),
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    # this should still go through but the analysis
    # itself should not work
    assert status == 200
    assert data["status"] == "success"

    assert retry_until(analysis_done, timeout=10) == "failure"


def test_delete_analysis(
    analysis_service_token, analysis_token, public_group, public_source
):
    name = str(uuid.uuid4())

    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_id = data["data"].get("id")
    assert analysis_id is not None

    status, data = api(
        "DELETE",
        f"obj/analysis/{analysis_id}",
        token=analysis_token,
    )
    assert status == 200
    assert data["status"] == "success"


def test_get_analyses_by_date(
    analysis_service_token, analysis_token, public_group, public_source
):
    post_data = {
        "name": str(uuid.uuid4()),
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }
    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    analysis_service_id = data["data"]["id"]

    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 200
    analysis_id = data["data"]["id"]

    def matching_ids(**params):
        status, data = api(
            "GET",
            "obj/analysis",
            params={"analysisServiceID": analysis_service_id, **params},
            token=analysis_token,
        )
        assert status == 200
        return [a["id"] for a in data["data"]]

    assert analysis_id in matching_ids(startDate="2000-01-01")
    assert analysis_id not in matching_ids(startDate="2100-01-01")
    assert analysis_id not in matching_ids(endDate="2000-01-01")
    assert analysis_id in matching_ids(startDate="2000-01-01", endDate="2100-01-01")

    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 200
    analysis_ids = {analysis_id, data["data"]["id"]}

    def get(**params):
        status, data = api(
            "GET",
            "obj/analysis",
            params={"analysisServiceID": analysis_service_id, **params},
            token=analysis_token,
        )
        assert status == 200
        return data["data"]

    def settled():
        analyses = get()
        assert all(a["status"] not in ["queued", "pending"] for a in analyses)
        return {a["id"]: a["status"] for a in analyses}

    statuses = retry_until(settled, timeout=100)
    counts = get(statusCounts=True)["statusCounts"]
    assert sum(row["count"] for row in counts) == 2
    assert all(row["message"] for row in counts)

    first = get(numPerPage=1, sortOrder="asc")
    assert first["totalMatches"] == 2
    assert [a["id"] for a in first["analyses"]] == [min(analysis_ids)]
    second = get(numPerPage=1, pageNumber=2, sortOrder="asc")
    assert [a["id"] for a in second["analyses"]] == [max(analysis_ids)]

    a_status = statuses[analysis_id]
    page = get(numPerPage=10, status=a_status)
    assert analysis_id in [a["id"] for a in page["analyses"]]
    assert all(a["status"] == a_status for a in page["analyses"])

    reason = next(row["message"] for row in counts if row["status"] == a_status)
    page = get(numPerPage=10, status=a_status, statusReason=reason.split(": ")[0])
    assert page["totalMatches"] >= 1

    status, data = api(
        "GET", "obj/analysis", params={"status": "bogus"}, token=analysis_token
    )
    assert status == 400


def test_delete_analysis_service_cascades_to_delete_associated_analysis(
    analysis_service_token, analysis_token, public_group, public_source
):
    name = str(uuid.uuid4())

    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_id = data["data"].get("id")
    assert analysis_id is not None

    def analysis_done():
        status, data = api("GET", f"obj/analysis/{analysis_id}", token=analysis_token)
        assert status == 200
        assert data["data"]["status"] != "queued"
        return data["data"]["status"]

    analysis_status = retry_until(analysis_done, timeout=100)

    # get the analysis associated with the
    # analysis service
    params = {"includeFilename": True}
    status, data = api(
        "GET",
        f"obj/analysis/{analysis_id}",
        token=analysis_token,
        params=params,
    )
    assert status == 200
    if analysis_status == "completed":
        # there should be a filename if the analysis succeeded
        filename = data["data"]["filename"]
        assert os.path.exists(filename)

    # delete the analysis service...
    status, data = api(
        "DELETE",
        f"analysis_service/{analysis_service_id}",
        token=analysis_service_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # now to try get the analysis associated with the
    # deleted analysis service
    status, data = api(
        "GET",
        f"obj/analysis/{analysis_id}",
        token=analysis_token,
    )
    assert status == 403
    assert data["status"] == "error"
    if analysis_status == "completed":
        # this file should be removed if it was
        # created when the analysis service completed
        assert not os.path.exists(filename)


def test_retrieve_data_products(
    analysis_service_token, analysis_token, public_group, public_source
):
    name = str(uuid.uuid4())
    optional_analysis_parameters = {"test_parameters": ["test_value_1", "test_value_2"]}
    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        # this is the URL/port of the SN analysis service that will be running during testing
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "optional_analysis_parameters": json.dumps(optional_analysis_parameters),
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_id = data["data"].get("id")
    assert analysis_id is not None

    def analysis_started():
        status, data = api(
            "GET",
            f"obj/analysis/{analysis_id}",
            token=analysis_token,
        )
        assert status == 200
        assert data["data"]["analysis_service_id"] == analysis_service_id
        assert data["data"]["status"] not in ["queued", "pending"], (
            f"analysis was not started properly ({data['data']['status_message']})"
        )
        return data["data"]["status"]

    analysis_status = retry_until(analysis_started, timeout=60)

    if analysis_status == "completed":
        # try to get a plot
        response = api(
            "GET",
            f"obj/analysis/{analysis_id}/plots/0",
            token=analysis_token,
            raw_response=True,
        )
        status = response.status_code
        data = response.text
        assert status == 200
        assert isinstance(data, str)
        assert data[0:10].find("PNG") != -1
        assert response.headers.get("Content-Type", "Empty").find("image/png") != -1

        # try to get a plot which should not be there
        response = api(
            "GET",
            f"obj/analysis/{analysis_id}/plots/99999",
            token=analysis_token,
            raw_response=True,
        )
        status = response.status_code
        data = response.text
        assert status == 404

        # try to get the results
        status, data = api(
            "GET",
            f"obj/analysis/{analysis_id}/results",
            token=analysis_token,
        )
        assert status == 200
        assert data["status"] == "success"
        assert isinstance(data["data"], dict)
    else:
        # try to get a plot which does not exist
        response = api(
            "GET",
            f"obj/analysis/{analysis_id}/plots/0",
            token=analysis_token,
            raw_response=True,
        )
        status = response.status_code
        data = response.text
        assert status == 404

        # try to get a non-existing results
        status, data = api(
            "GET",
            f"obj/analysis/{analysis_id}/results",
            token=analysis_token,
        )
        assert status == 404
        assert data["message"].find("No data found") != -1


def test_upload_analysis(
    analysis_service_token, analysis_token, public_group, public_source, view_only_token
):
    name = str(uuid.uuid4())

    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vesto Slipher",
        "contact_email": "vs@ls.st",
        "url": "http://example.com",
        "authentication_type": "none",
        "analysis_type": "meta_analysis",
        "upload_only": True,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    # this should fail because the analysis service is an upload_only service
    # and the normal analysis endpoint (which kicks off a webhook) is
    # not allowed.
    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 403
    assert data["message"].find("analysis_upload endpoint") != -1

    # this should succeed as the correct endpoint is being used for an
    # upload_only service
    summary_card = {
        "version": 1,
        "title": "Test classifier",
        "prediction": {"label": "Ia", "probability": 0.9},
        "blocks": [
            {"type": "scores", "scores": {"Ia": 0.9, "II": 0.1}},
            {"type": "text", "text": "a note"},
        ],
    }
    params = {
        "show_parameters": True,
        "analysis": {
            "results": {
                "format": "json",
                "data": {"external_provenance_id": str(uuid.uuid4())},
            },
            "summary_card": summary_card,
        },
    }
    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis_upload/{analysis_service_id}",
        token=analysis_token,
        data=params,
    )
    assert status == 200
    assert data["status"] == "success"
    analysis_id = data["data"]["id"]

    # the summary card comes back with the analysis on request and with the
    # source's list
    status, data = api("GET", f"obj/analysis/{analysis_id}", token=analysis_token)
    assert status == 200
    assert "summary_card" not in data["data"]
    status, data = api(
        "GET",
        f"obj/analysis/{analysis_id}",
        params={"includeSummaryCard": True},
        token=analysis_token,
    )
    assert status == 200
    assert data["data"]["summary_card"] == summary_card
    status, data = api(
        "GET",
        "obj/analysis",
        params={"objID": public_source.id},
        token=analysis_token,
    )
    assert status == 200
    assert [a["summary_card"] for a in data["data"] if a["id"] == analysis_id] == [
        summary_card
    ]

    # a newer run gets the full card; the older one keeps what its history reads
    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis_upload/{analysis_service_id}",
        token=analysis_token,
        data=params,
    )
    assert status == 200
    newer_id = data["data"]["id"]
    status, data = api(
        "GET",
        "obj/analysis",
        params={"objID": public_source.id},
        token=analysis_token,
    )
    assert status == 200
    cards = {a["id"]: a["summary_card"] for a in data["data"]}
    assert cards[newer_id] == summary_card
    assert cards[analysis_id] == {**summary_card, "blocks": summary_card["blocks"][:1]}

    # this should succeed but we should be warned that we didn't
    # provide any analysis results
    params = {"show_parameters": True}
    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis_upload/{analysis_service_id}",
        token=analysis_token,
        data=params,
    )
    assert status == 200
    assert data["status"] == "success"
    assert data["data"]["message"].find("empty analysis upload_only results") != -1

    # this should fail because the user's token does not have "Run Analyses"
    # persmissions
    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis_upload/{analysis_service_id}",
        token=view_only_token,
        data=params,
    )
    assert status == 403


def test_run_analysis_with_file_input(
    analysis_service_token, analysis_token, public_group, public_source
):
    name = str(uuid.uuid4())

    optional_analysis_parameters = {
        "image_data": {"type": "file", "required": "True", "description": "Image data"},
        "fluxcal_data": {"type": "file", "description": "Fluxcal data"},
        "centroid_X": {"type": "number"},
        "centroid_Y": {"type": "number"},
        "spaxel_buffer": {"type": "number"},
    }

    post_data = {
        "name": name,
        "display_name": "Spectral_Cube_Analysis",
        "description": "Spectral_Cube_Analysis description",
        "version": "1.0",
        "contact_name": "Michael Coughlin",
        # this is the URL/port of the Spectral_Cube_Analysis service that will be running during testing
        "url": "http://localhost:7003/analysis/spectral_cube_analysis",
        "optional_analysis_parameters": json.dumps(optional_analysis_parameters),
        "authentication_type": "none",
        "analysis_type": "spectrum_fitting",
        "input_data_types": [],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    datafile = f"{os.path.dirname(__file__)}/../../data/spectral_cube_analysis.fits"
    with open(datafile, "rb") as fid:
        payload = fid.read()

    payload = f"data:image/fits;name=spectral_cube_analysis.fits;base64,{base64.b64encode(payload).decode('utf-8')}"

    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
        data={
            "show_parameters": True,
            "show_plots": True,
            "show_corner": True,
            "analysis_parameters": {"image_data": payload},
        },
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_id = data["data"].get("id")
    assert analysis_id is not None

    params = {"includeAnalysisData": True}

    def analysis_started():
        status, data = api(
            "GET", f"obj/analysis/{analysis_id}", token=analysis_token, params=params
        )
        assert status == 200
        assert data["data"]["analysis_service_id"] == analysis_service_id
        assert data["data"]["status"] != "queued", (
            f"analysis was not started properly ({data['data']['status_message']})"
        )

    retry_until(analysis_started, timeout=100)


def test_default_analysis(
    analysis_service_token,
    analysis_token,
    public_group,
    public_source,
    taxonomy_token,
    classification_token,
):
    taxonomy_name = "test taxonomy" + str(uuid.uuid4())
    status, data = api(
        "POST",
        "taxonomy",
        data={
            "name": taxonomy_name,
            "hierarchy": taxonomy,
            "group_ids": [public_group.id],
            "provenance": f"tdtax_{__version__}",
            "version": __version__,
            "isLatest": True,
        },
        token=taxonomy_token,
    )
    assert status == 200
    taxonomy_id = data["data"]["taxonomy_id"]

    name = str(uuid.uuid4())

    optional_analysis_parameters = {"test_parameters": ["test_value_1", "test_value_2"]}

    post_data = {
        "name": name,
        "display_name": "test default analysis service name",
        "description": "A test default analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        # this is the URL/port of the SN analysis service that will be running during testing
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "optional_analysis_parameters": json.dumps(optional_analysis_parameters),
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    data = {
        "default_analysis_parameters": {
            "test_parameters": "test_value_1",
        },
        "group_ids": [public_group.id],
        "source_filter": {"classifications": [{"name": "Algol", "probability": 0.5}]},
        "daily_limit": 1,
    }

    url = f"analysis_service/{analysis_service_id}/default_analysis"

    status, data = api(
        "POST",
        url,
        data=data,
        token=analysis_token,
    )

    assert status == 200
    assert data["status"] == "success"
    default_analysis_id = data["data"]["id"]

    # insert a classification which probability is too low to trigger the default analysis
    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": public_source.id,
            "classification": "Algol",
            "taxonomy_id": taxonomy_id,
            "probability": 0.4,
            "group_ids": [public_group.id],
        },
        token=classification_token,
    )
    assert status == 200

    n_retries = 0
    while n_retries < 10:
        status, data = api(
            "GET",
            "obj/analysis",
            params={
                "objID": public_source.id,
                "analysisServiceID": analysis_service_id,
            },
            token=analysis_token,
        )
        if len(data["data"]) == 1:
            assert False
        else:
            time.sleep(1)
            n_retries += 1

    # insert a classification which probability is high enough to trigger the default analysis
    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": public_source.id,
            "classification": "Algol",
            "taxonomy_id": taxonomy_id,
            "probability": 0.9,
            "group_ids": [public_group.id],
        },
        token=classification_token,
    )
    assert status == 200

    n_retries = 0
    while n_retries < 20:
        status, data = api(
            "GET",
            "obj/analysis",
            params={
                "objID": public_source.id,
                "analysisServiceID": analysis_service_id,
            },
            token=analysis_token,
        )
        if status == 200 and data["status"] == "success" and len(data["data"]) == 1:
            break
        else:
            time.sleep(1)
            n_retries += 1

    assert n_retries < 20

    # verify that the daily limit is respected, i.e. that the default analysis is not run again
    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": public_source.id,
            "classification": "Algol",
            "taxonomy_id": taxonomy_id,
            "probability": 0.9,
            "group_ids": [public_group.id],
        },
        token=classification_token,
    )
    assert status == 200

    n_retries = 0
    while n_retries < 10:
        status, data = api(
            "GET",
            "obj/analysis",
            params={
                "objID": public_source.id,
                "analysisServiceID": analysis_service_id,
            },
            token=analysis_token,
        )
        if len(data["data"]) == 2:
            assert False
        else:
            time.sleep(1)
            n_retries += 1

    status, data = api(
        "DELETE",
        f"{url}/{default_analysis_id}",
        token=analysis_token,
    )
    assert status == 200


def test_source_analysis(
    analysis_service_token, view_only_token, analysis_token, public_group, public_source
):
    name = str(uuid.uuid4())

    post_data = {
        "name": name,
        "display_name": "test analysis service name",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }

    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_service_id = data["data"]["id"]

    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 200
    assert data["status"] == "success"

    analysis_id = data["data"].get("id")
    assert analysis_id is not None

    params = {"includeAnalyses": True}
    status, data = api(
        "GET", f"sources/{public_source.id}", token=view_only_token, params=params
    )
    assert status == 200
    assert data["status"] == "success"
    assert "analyses" in data["data"]
    assert any(analysis["id"] == analysis_id for analysis in data["data"]["analyses"])


def test_default_analysis_on_save(
    analysis_service_token,
    analysis_token,
    upload_data_token,
    public_group,
):
    # A (non-upload_only) analysis service backed by the demo analysis server.
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test default analysis on save",
        "description": "A test default analysis (save-to-group trigger)",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": [],
        "timeout": 60,
        "group_ids": [public_group.id],
    }
    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200, data
    analysis_service_id = data["data"]["id"]

    # A default analysis that triggers when a source is saved to public_group
    # (source_filter pins a group_id rather than a classification).
    status, data = api(
        "POST",
        f"analysis_service/{analysis_service_id}/default_analysis",
        data={
            "default_analysis_parameters": {},
            "group_ids": [public_group.id],
            "source_filter": {"group_id": public_group.id},
            "daily_limit": 5,
        },
        token=analysis_token,
    )
    assert status == 200, data
    assert data["status"] == "success"

    # Saving a NEW source to that group should auto-trigger the default analysis.
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 24.6258,
            "dec": -32.9024,
            "redshift": 0.1,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    n_retries = 0
    while n_retries < 20:
        status, data = api(
            "GET",
            "obj/analysis",
            params={"objID": obj_id, "analysisServiceID": analysis_service_id},
            token=analysis_token,
        )
        if status == 200 and data["status"] == "success" and len(data["data"]) == 1:
            break
        time.sleep(1)
        n_retries += 1

    assert n_retries < 20, (
        "default analysis was not triggered by saving the source to the group"
    )


def test_default_analysis_on_spectrum(
    analysis_service_token,
    analysis_token,
    upload_data_token,
    public_group,
    public_source,
    lris,
):
    # A spectrum_fitting service backed by the demo analysis server.
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test default analysis on spectrum",
        "description": "A test default analysis (spectrum-upload trigger)",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "authentication_type": "none",
        "analysis_type": "spectrum_fitting",
        "input_data_types": [],
        "timeout": 60,
        "group_ids": [public_group.id],
    }
    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200, data
    analysis_service_id = data["data"]["id"]

    # A default analysis that fires for any uploaded spectrum (source_filter pins
    # "spectrum": "any" rather than a group_id or classification).
    status, data = api(
        "POST",
        f"analysis_service/{analysis_service_id}/default_analysis",
        data={
            "default_analysis_parameters": {},
            "group_ids": [public_group.id],
            "source_filter": {"spectrum": "any"},
            "daily_limit": 5,
        },
        token=analysis_token,
    )
    assert status == 200, data
    assert data["status"] == "success"

    # Uploading a spectrum to an existing source should auto-trigger it.
    status, data = api(
        "POST",
        "spectrum",
        data={
            "obj_id": str(public_source.id),
            "observed_at": "2020-01-01T00:00:00",
            "instrument_id": lris.id,
            "wavelengths": [664, 665, 666],
            "fluxes": [234.2, 232.1, 235.3],
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    n_retries = 0
    while n_retries < 20:
        status, data = api(
            "GET",
            "obj/analysis",
            params={
                "objID": str(public_source.id),
                "analysisServiceID": analysis_service_id,
            },
            token=analysis_token,
        )
        if status == 200 and data["status"] == "success" and len(data["data"]) == 1:
            break
        time.sleep(1)
        n_retries += 1

    assert n_retries < 20, "default analysis was not triggered by uploading a spectrum"


def _make_spectrum_default_service(
    analysis_service_token, analysis_token, public_group, source_filter
):
    """A spectrum_fitting service + a default analysis with the given source_filter.
    Returns the analysis_service_id."""
    name = str(uuid.uuid4())
    status, data = api(
        "POST",
        "analysis_service",
        data={
            "name": name,
            "display_name": name,
            "description": "spectrum-trigger test service",
            "version": "1.0",
            "contact_name": "Vera Rubin",
            "contact_email": "vr@ls.st",
            "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
            "authentication_type": "none",
            "analysis_type": "spectrum_fitting",
            "input_data_types": [],
            "timeout": 60,
            "group_ids": [public_group.id],
        },
        token=analysis_service_token,
    )
    assert status == 200, data
    analysis_service_id = data["data"]["id"]
    status, data = api(
        "POST",
        f"analysis_service/{analysis_service_id}/default_analysis",
        data={
            "default_analysis_parameters": {},
            "group_ids": [public_group.id],
            "source_filter": source_filter,
            "daily_limit": 5,
        },
        token=analysis_token,
    )
    assert status == 200, data
    return analysis_service_id


def test_default_analysis_on_spectrum_group_match(
    analysis_service_token,
    analysis_token,
    upload_data_token,
    public_group,
    public_source,
    lris,
):
    # Restricted to public_group; a spectrum shared with public_group must trigger.
    analysis_service_id = _make_spectrum_default_service(
        analysis_service_token,
        analysis_token,
        public_group,
        {"spectrum": "any", "group_id": public_group.id},
    )
    status, data = api(
        "POST",
        "spectrum",
        data={
            "obj_id": str(public_source.id),
            "observed_at": "2020-01-01T00:00:00",
            "instrument_id": lris.id,
            "wavelengths": [664, 665, 666],
            "fluxes": [234.2, 232.1, 235.3],
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    n_retries = 0
    while n_retries < 20:
        status, data = api(
            "GET",
            "obj/analysis",
            params={
                "objID": str(public_source.id),
                "analysisServiceID": analysis_service_id,
            },
            token=analysis_token,
        )
        if status == 200 and data["status"] == "success" and len(data["data"]) == 1:
            break
        time.sleep(1)
        n_retries += 1
    assert n_retries < 20, (
        "group-restricted default was not triggered for a spectrum in that group"
    )


def test_default_analysis_on_spectrum_group_mismatch(
    analysis_service_token,
    analysis_token,
    upload_data_token,
    public_group,
    public_group2,
    public_source,
    lris,
):
    # Restricted to public_group2; a spectrum shared only with public_group must NOT
    # trigger it.
    analysis_service_id = _make_spectrum_default_service(
        analysis_service_token,
        analysis_token,
        public_group,
        {"spectrum": "any", "group_id": public_group2.id},
    )
    status, data = api(
        "POST",
        "spectrum",
        data={
            "obj_id": str(public_source.id),
            "observed_at": "2020-01-01T00:00:00",
            "instrument_id": lris.id,
            "wavelengths": [664, 665, 666],
            "fluxes": [234.2, 232.1, 235.3],
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    # Give any (incorrect) trigger time to fire, then confirm none did.
    for _ in range(8):
        status, data = api(
            "GET",
            "obj/analysis",
            params={
                "objID": str(public_source.id),
                "analysisServiceID": analysis_service_id,
            },
            token=analysis_token,
        )
        assert not (status == 200 and len(data["data"]) > 0), (
            "group-restricted default fired for a spectrum outside its group"
        )
        time.sleep(1)


def test_spectrum_analysis_excludes_shared_groups(
    analysis_service_token,
    analysis_token,
    upload_data_token_two_groups,
    public_group,
    public_group2,
    public_source,
    lris,
):
    rule = {"spectrum": "any", "group_id": public_group.id, "excluded_group_ids": []}
    service_id = _make_spectrum_default_service(
        analysis_service_token, analysis_token, public_group, rule
    )
    url = f"analysis_service/{service_id}/default_analysis"
    status, data = api("GET", url, token=analysis_token)
    assert status == 200, data
    rule_id = data["data"][0]["id"]

    for invalid in (public_group2.id, [True], [0]):
        status, data = api(
            "PATCH",
            f"{url}/{rule_id}",
            data={"source_filter": {**rule, "excluded_group_ids": invalid}},
            token=analysis_token,
        )
        assert status == 400, data
    status, data = api(
        "PATCH",
        f"{url}/{rule_id}",
        data={"source_filter": {**rule, "excluded_group_ids": [public_group2.id]}},
        token=analysis_token,
    )
    assert status == 200, data

    spectrum = {
        "obj_id": str(public_source.id),
        "instrument_id": lris.id,
        "wavelengths": [664, 665, 666],
        "fluxes": [234.2, 232.1, 235.3],
    }
    status, data = api(
        "POST",
        "spectrum",
        data={
            **spectrum,
            "observed_at": "2020-01-01T00:00:00",
            "group_ids": [public_group.id, public_group2.id],
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200, data
    excluded_spectrum_id = data["data"]["id"]

    status, data = api(
        "POST",
        "spectrum",
        data={
            **spectrum,
            "observed_at": "2020-01-02T00:00:00",
            "group_ids": [public_group.id],
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200, data
    allowed_spectrum_id = data["data"]["id"]
    assert allowed_spectrum_id != excluded_spectrum_id

    for _ in range(20):
        status, data = api(
            "GET",
            "obj/analysis",
            params={"objID": str(public_source.id), "analysisServiceID": service_id},
            token=analysis_token,
        )
        assert status == 200, data
        if data["data"]:
            break
        time.sleep(1)
    assert len(data["data"]) == 1, data
    assert data["data"][0]["input_filters"]["spectra"]["ids"] == [allowed_spectrum_id]


def test_default_analysis_multiple_per_service(
    analysis_service_token,
    analysis_token,
    public_group,
):
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test multiple default analyses",
        "description": "A test service allowing multiple default analyses",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": [],
        "timeout": 60,
        "group_ids": [public_group.id],
    }
    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200, data
    analysis_service_id = data["data"]["id"]
    url = f"analysis_service/{analysis_service_id}/default_analysis"

    # Multiple default analyses on the SAME service are allowed (repeats):
    # different triggers, or the same trigger with different parameters.
    for source_filter in (
        {"classifications": [{"name": "Algol", "probability": 0.5}]},
        {"group_id": public_group.id},
    ):
        status, data = api(
            "POST",
            url,
            data={
                "default_analysis_parameters": {},
                "group_ids": [public_group.id],
                "source_filter": source_filter,
                "daily_limit": 5,
            },
            token=analysis_token,
        )
        assert status == 200, data
        assert data["status"] == "success"

    status, data = api("GET", url, token=analysis_token)
    assert status == 200
    assert len(data["data"]) == 2


def test_patch_analysis_group_sharing(
    analysis_service_token,
    analysis_token,
    view_only_token2,
    user,
    public_group,
    public_source,
):
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "sharing test service",
        "description": "A test analysis service description",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": ["photometry", "redshift"],
        "timeout": 60,
        "group_ids": [public_group.id],
    }
    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200
    analysis_service_id = data["data"]["id"]

    # Run it privately: scope to the requester's single-user group only.
    status, data = api(
        "POST",
        f"obj/{public_source.id}/analysis/{analysis_service_id}",
        data={"group_ids": [user.single_user_group.id]},
        token=analysis_token,
    )
    assert status == 200
    analysis_id = data["data"].get("id")
    assert analysis_id is not None

    def analysis_group_ids():
        status, data = api("GET", f"obj/analysis/{analysis_id}", token=analysis_token)
        assert status == 200
        return {g["id"] for g in data["data"]["groups"]}

    assert analysis_group_ids() == {user.single_user_group.id}

    # Share it with a group.
    status, data = api(
        "PATCH",
        f"obj/analysis/{analysis_id}",
        data={"group_ids": [public_group.id]},
        token=analysis_token,
    )
    assert status == 200
    assert analysis_group_ids() == {public_group.id}

    # Make it private again.
    status, data = api(
        "PATCH",
        f"obj/analysis/{analysis_id}",
        data={"group_ids": [user.single_user_group.id]},
        token=analysis_token,
    )
    assert status == 200
    assert analysis_group_ids() == {user.single_user_group.id}

    # A different user cannot change its sharing (author only / no access).
    status, data = api(
        "PATCH",
        f"obj/analysis/{analysis_id}",
        data={"group_ids": [public_group.id]},
        token=view_only_token2,
    )
    assert status in (400, 401, 403)
    assert analysis_group_ids() == {user.single_user_group.id}


def test_summary_analysis_is_refused_on_a_gcnevent(
    analysis_service_token, analysis_token, public_group, public_gcnevent
):
    """A summary is written to a source's summary history, which a GCN event has
    none of, so the run is refused rather than left to fail on the webhook."""
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test summary analysis service",
        "description": "A test summary analysis service",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": [],
        "is_summary": True,
        "timeout": 60,
        "group_ids": [public_group.id],
    }
    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200, data
    analysis_service_id = data["data"]["id"]

    dateobs = public_gcnevent.dateobs.isoformat()
    status, data = api(
        "POST",
        f"gcn_event/{dateobs}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 400, data
    assert "cannot run on a GCN event" in data["message"]


def test_run_gcnevent_analysis(
    analysis_service_token, analysis_token, public_group, public_gcnevent
):
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test gcn-event analysis service",
        "description": "A test GCN-event analysis service",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        # GCN-event analyses receive the event dateobs/GPS, not exported datasets.
        "input_data_types": [],
        "timeout": 60,
        "group_ids": [public_group.id],
    }
    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200, data
    analysis_service_id = data["data"]["id"]

    dateobs = public_gcnevent.dateobs.isoformat()
    status, data = api(
        "POST",
        f"gcn_event/{dateobs}/analysis/{analysis_service_id}",
        token=analysis_token,
    )
    assert status == 200, data
    analysis_id = data["data"].get("id")
    assert analysis_id is not None

    params = {"includeAnalysisData": True}

    def analysis_started():
        status, data = api(
            "GET",
            f"gcn_event/analysis/{analysis_id}",
            token=analysis_token,
            params=params,
        )
        assert status == 200, data
        assert data["data"]["analysis_service_id"] == analysis_service_id
        # status != queued means the service was called and the webhook returned
        assert data["data"]["status"] != "queued", data["data"]["status_message"]
        return data

    retry_until(analysis_started, timeout=100)

    # list analyses for the event
    status, data = api("GET", f"gcn_event/{dateobs}/analysis", token=analysis_token)
    assert status == 200, data
    assert any(a["id"] == analysis_id for a in data["data"])

    # delete
    status, data = api(
        "DELETE", f"gcn_event/analysis/{analysis_id}", token=analysis_token
    )
    assert status == 200, data


def test_default_gcnevent_analysis_on_grb_tag(
    analysis_service_token,
    analysis_token,
    super_admin_token,
    public_group,
    public_gcnevent,
):
    # A gcn_event default analysis auto-runs when a matching tag lands on an event.
    name = str(uuid.uuid4())
    post_data = {
        "name": name,
        "display_name": "test gcn-event default analysis service",
        "description": "A test GCN-event analysis service",
        "version": "1.0",
        "contact_name": "Vera Rubin",
        "contact_email": "vr@ls.st",
        "url": f"http://localhost:{analysis_port}/analysis/demo_analysis",
        "authentication_type": "none",
        "analysis_type": "lightcurve_fitting",
        "input_data_types": [],
        "timeout": 60,
        "group_ids": [public_group.id],
    }
    status, data = api(
        "POST", "analysis_service", data=post_data, token=analysis_service_token
    )
    assert status == 200, data
    analysis_service_id = data["data"]["id"]

    status, data = api(
        "POST",
        f"analysis_service/{analysis_service_id}/default_analysis",
        data={
            "analysis_resource_type": "gcn_event",
            "source_filter": {"gcn_tags": ["GRB"]},
            "group_ids": [public_group.id],
            "daily_limit": 5,
        },
        token=analysis_token,
    )
    assert status == 200, data

    dateobs = public_gcnevent.dateobs.isoformat()

    # A non-matching tag must not trigger the default analysis.
    status, data = api(
        "POST",
        "gcn_event/tags",
        data={"dateobs": dateobs, "text": "GW"},
        token=super_admin_token,
    )
    assert status == 200, data

    # The GRB tag should trigger it.
    status, data = api(
        "POST",
        "gcn_event/tags",
        data={"dateobs": dateobs, "text": "GRB"},
        token=super_admin_token,
    )
    assert status == 200, data

    # Only the GRB tag matches, so exactly one analysis should be auto-created,
    # and it should leave "queued" once the service has been called.
    def analysis_started():
        status, data = api(
            "GET",
            f"gcn_event/{dateobs}/analysis",
            token=analysis_token,
        )
        assert status == 200, data
        matches = [
            a for a in data["data"] if a["analysis_service_id"] == analysis_service_id
        ]
        assert len(matches) == 1, f"expected one auto-run analysis, got {len(matches)}"
        assert matches[0]["status"] != "queued", matches[0]["status_message"]
        return matches[0]

    analysis = retry_until(analysis_started, timeout=100)

    status, data = api(
        "DELETE", f"gcn_event/analysis/{analysis['id']}", token=analysis_token
    )
    assert status == 200, data

    # Remove the tags we added so the public_gcnevent fixture can delete the
    # event (gcntags.dateobs is NOT NULL, so a nullifying cascade would fail).
    for tag_text in ("GW", "GRB"):
        api(
            "DELETE",
            f"gcn_event/tags/{dateobs}",
            data={"tag": tag_text},
            token=super_admin_token,
        )
