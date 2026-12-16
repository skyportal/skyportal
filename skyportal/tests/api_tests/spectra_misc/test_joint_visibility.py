from skyportal.tests import api, assert_api


def test_joint_visibility_over_requested_dates(
    view_only_token, public_source, keck1_telescope, p60_telescope
):
    begin, end = "2025-10-01T00:00:00", "2025-10-04T00:00:00"
    status, data = api(
        "GET",
        f"internal/across/joint_visibility/{public_source.id}",
        params={
            "telescopeIds": f"{keck1_telescope.id},{p60_telescope.id}",
            "begin": begin,
            "end": end,
        },
        token=view_only_token,
    )
    assert_api(status, data)
    data = data["data"]
    assert (data["begin"], data["end"]) == (begin, end)

    assert [s["id"] for s in data["single"]] == [keck1_telescope.id, p60_telescope.id]
    for single in data["single"]:
        assert single["error"] is None
        assert len(single["windows"]) == 3
    assert len(data["joint"]) == 3
