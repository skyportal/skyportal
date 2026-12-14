from skyportal.tests import api


def test_observation_log_snapshot_uses_explicit_private_groups(
    public_source_two_groups,
    public_group,
    public_group2,
    super_admin_token,
    view_only_token,
    view_only_token_group2,
):
    status, result = api(
        "PUT",
        f"groups/{public_group2.id}",
        data={
            "name": public_group2.name,
            "private": True,
            "discoverable_data": False,
            "auto_accept_requests": False,
        },
        token=super_admin_token,
    )
    assert status == 200, result

    source = f"sources/{public_source_two_groups.id}"
    route = f"{source}/observation_log"
    snapshot = {
        "version": 1,
        "logStatus": "Active",
        "observations": [
            {
                "id": "synthetic-observation",
                "observationDate": "2026-11-30",
                "notes": "test",
            }
        ],
    }
    payload = {"import_snapshot": snapshot, "group_ids": [public_group2.id]}
    status, result = api(
        "GET", route, params={"capabilities": "true"}, token=super_admin_token
    )
    assert status == 200, result
    assert result["data"]["explicit_group_snapshot_import"] is True

    for invalid_groups in ([], [public_group.id], [public_group.id, public_group2.id]):
        status, result = api(
            "POST",
            route,
            data={**payload, "group_ids": invalid_groups},
            token=super_admin_token,
        )
        assert status == (403 if invalid_groups else 400), result

    status, result = api("POST", route, data=payload, token=super_admin_token)
    assert status == 200, result
    imported = result["data"]
    assert imported["group_ids"] == [public_group2.id]
    status, result = api("POST", route, data=payload, token=super_admin_token)
    assert status == 200, result
    assert result["data"] == imported
    status, result = api(
        "POST",
        route,
        data={**payload, "import_snapshot": {**snapshot, "logStatus": "Inactive"}},
        token=super_admin_token,
    )
    assert status == 409, result

    status, result = api("GET", route, token=view_only_token_group2)
    assert status == 200, result
    assert result["data"]["observations"][0]["id"] == "synthetic-observation"
    status, result = api(
        "GET",
        f"{source}/annotations/{imported['annotationIds'][0]}",
        token=view_only_token_group2,
    )
    assert status == 200, result
    assert result["data"]["data"] == snapshot
    status, result = api("GET", source, token=view_only_token)
    assert status == 200, result
    status, result = api("GET", route, token=view_only_token)
    assert status == 200, result
    assert result["data"]["observations"] == []
    status, result = api("GET", f"{source}/annotations", token=view_only_token)
    assert status == 200, result
    assert not any(row["id"] in imported["annotationIds"] for row in result["data"])
