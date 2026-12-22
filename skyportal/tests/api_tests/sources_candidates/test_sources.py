import uuid
from datetime import UTC, datetime, timedelta

import arrow
import astropy.units as u
import healpix_alchemy as ha
import numpy as np
import numpy.testing as npt
import pytest
from astropy.time import Time
from dateutil import parser
from tdtax import __version__, taxonomy

from skyportal.models import DBSession, cosmo
from skyportal.tests import api

from ....utils.naive_datetime import utcnow_naive


def test_source_list(view_only_token):
    status, data = api("GET", "sources", token=view_only_token)
    assert status == 200
    assert data["status"] == "success"


def test_group_sources_list_includes_source_without_coordinates(
    view_only_token, public_group, public_galaxy, public_source, public_source_no_data
):
    public_source.ra = None
    public_source.host_id = public_galaxy.id
    public_source_no_data.host_id = public_galaxy.id
    DBSession.commit()

    status, response = api(
        "GET",
        "sources",
        params={
            "group_ids": [public_group.id],
            "includeHosts": True,
            "includeGeoJSON": True,
        },
        token=view_only_token,
    )
    assert status == 200
    data = response["data"]
    sources = {source["id"]: source for source in data["sources"]}
    missing_position = sources[public_source.id]
    assert missing_position["gal_lon"] is None
    assert missing_position["gal_lat"] is None
    assert missing_position["host"]["id"] == public_galaxy.id
    assert missing_position["host_offset"] is None
    at_zero = sources[public_source_no_data.id]
    assert np.isfinite(
        [at_zero["gal_lon"], at_zero["gal_lat"], at_zero["host_offset"]]
    ).all()
    assert {
        feature["properties"]["url"] for feature in data["geojson"]["features"]
    } == {f"/source/{public_source_no_data.id}"}


def test_source_existence(view_only_token, public_source):
    status, _ = api("HEAD", f"sources/{public_source.id}", token=view_only_token)
    assert status == 200

    status, _ = api("HEAD", f"sources/{public_source.id[:-1]}", token=view_only_token)

    assert status == 404


def test_token_user_retrieving_source(view_only_token, public_source):
    status, data = api("GET", f"sources/{public_source.id}", token=view_only_token)
    assert status == 200
    assert data["status"] == "success"
    assert all(
        k in data["data"] for k in ["ra", "dec", "redshift", "dm", "created_at", "id"]
    )
    assert "photometry" not in data["data"]


def test_token_user_retrieving_source_with_phot(view_only_token, public_source):
    status, data = api(
        "GET",
        f"sources/{public_source.id}",
        params={"includePhotometry": "true"},
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert all(
        k in data["data"]
        for k in ["ra", "dec", "redshift", "dm", "created_at", "id", "photometry"]
    )


def test_token_user_retrieving_source_with_phot_exists(view_only_token, public_source):
    status, data = api(
        "GET",
        f"sources/{public_source.id}",
        params={"includePhotometryExists": "true"},
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert all(
        k in data["data"]
        for k in [
            "ra",
            "dec",
            "redshift",
            "dm",
            "created_at",
            "id",
            "photometry_exists",
        ]
    )


@pytest.mark.flaky(reruns=2)
def test_token_user_retrieving_source_with_thumbnails(view_only_token, public_source):
    status, data = api(
        "GET",
        f"sources/{public_source.id}",
        params={"includeThumbnails": True},
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert all(
        k in data["data"]
        for k in ["ra", "dec", "redshift", "dm", "created_at", "id", "thumbnails"]
    )


def test_token_user_retrieving_source_without_nested(
    view_only_token, public_group, upload_data_token
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api(
        "GET",
        "sources",
        params={"removeNested": True, "group_ids": [public_group.id]},
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["sources"]) == 2
    assert all(
        k in data["data"]["sources"][0]
        for k in ["ra", "dec", "redshift", "created_at", "id"]
    )
    assert all(
        k not in data["data"]["sources"][0]
        for k in ["annotations", "groups", "thumbnails", "classifications"]
    )


def test_duplicate_sources(public_group, upload_data_token, ztf_camera):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    ra = 200.0 * np.random.random()
    dec = 90.0 * np.random.random()
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": ra,
            "dec": dec,
            "redshift": 3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": ra + 0.0001,
            "dec": dec + 0.0005,
            "redshift": 3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id1,
            "mjd": 59801.4,
            "instrument_id": ztf_camera.id,
            "filter": "ztfg",
            "group_ids": [public_group.id],
            "mag": 12.4,
            "magerr": 0.3,
            "limiting_mag": 22,
            "magsys": "ab",
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id2,
            "mjd": 59801.3,
            "instrument_id": ztf_camera.id,
            "filter": "ztfg",
            "group_ids": [public_group.id],
            "mag": 12.4,
            "magerr": 0.3,
            "limiting_mag": 22,
            "magsys": "ab",
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api(
        "GET",
        f"sources/{obj_id1}",
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["duplicates"]) == 1
    assert "ra" in data["data"]["duplicates"][0]
    assert "dec" in data["data"]["duplicates"][0]
    assert "obj_id" in data["data"]["duplicates"][0]
    assert "separation" in data["data"]["duplicates"][0]
    assert data["data"]["duplicates"][0]["ra"] == ra + 0.0001
    assert data["data"]["duplicates"][0]["dec"] == dec + 0.0005
    assert data["data"]["duplicates"][0]["obj_id"] == obj_id2
    assert np.isclose(data["data"]["duplicates"][0]["separation"], 1.82, atol=0.05)

    status, data = api(
        "GET",
        f"sources/{obj_id2}",
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["duplicates"]) == 1
    assert "ra" in data["data"]["duplicates"][0]
    assert "dec" in data["data"]["duplicates"][0]
    assert "obj_id" in data["data"]["duplicates"][0]
    assert "separation" in data["data"]["duplicates"][0]
    assert data["data"]["duplicates"][0]["ra"] == ra
    assert data["data"]["duplicates"][0]["dec"] == dec
    assert data["data"]["duplicates"][0]["obj_id"] == obj_id1
    assert np.isclose(data["data"]["duplicates"][0]["separation"], 1.82, atol=0.05)


def test_token_user_update_source(super_admin_token, upload_data_token, public_source):
    status, data = api(
        "PATCH",
        f"sources/{public_source.id}",
        data={
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api("GET", f"sources/{public_source.id}", token=upload_data_token)
    assert status == 200
    assert data["status"] == "success"
    npt.assert_almost_equal(data["data"]["ra"], 234.22)
    npt.assert_almost_equal(data["data"]["redshift"], 3.0)
    npt.assert_almost_equal(
        cosmo.luminosity_distance(3.0).value, data["data"]["luminosity_distance"]
    )


def test_distance_modulus(super_admin_token, upload_data_token, public_source):
    status, data = api(
        "PATCH",
        f"sources/{public_source.id}",
        data={
            "ra": 234.22,
            "dec": -22.33,
            "altdata": {"dm": 28.5},
            "transient": False,
            "ra_dis": 2.3,
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api("GET", f"sources/{public_source.id}", token=upload_data_token)
    assert status == 200
    assert data["status"] == "success"
    npt.assert_almost_equal(10 ** ((28.5 / 5) - 5), data["data"]["luminosity_distance"])
    npt.assert_almost_equal(28.5, data["data"]["dm"])
    npt.assert_almost_equal(
        10 ** ((28.5 / 5) - 5), data["data"]["angular_diameter_distance"]
    )


def test_parallax(super_admin_token, upload_data_token, public_source):
    parallax = 0.001  # in arcsec = 1 kpc
    d_pc = 1 / parallax
    dm = 5.0 * np.log10(d_pc / (10.0))

    status, data = api(
        "PATCH",
        f"sources/{public_source.id}",
        data={
            "ra": 234.22,
            "dec": -22.33,
            "altdata": {"parallax": parallax},
            "transient": False,
            "ra_dis": 2.3,
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api("GET", f"sources/{public_source.id}", token=upload_data_token)
    assert status == 200
    assert data["status"] == "success"

    npt.assert_almost_equal(dm, data["data"]["dm"])


def test_low_redshift(super_admin_token, upload_data_token, public_source):
    status, data = api(
        "PATCH",
        f"sources/{public_source.id}",
        data={
            "ra": 234.22,
            "dec": -22.33,
            "transient": False,
            "ra_dis": 2.3,
            "redshift": 0.00001,
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api("GET", f"sources/{public_source.id}", token=upload_data_token)
    assert status == 200
    assert data["status"] == "success"

    assert data["data"]["dm"] is None


def test_cannot_update_source_without_permission(view_only_token, public_source):
    status, data = api(
        "PATCH",
        f"sources/{public_source.id}",
        data={
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
        },
        token=view_only_token,
    )
    assert status == 403
    assert data["status"] == "error"


def test_only_groups_that_saved_a_source_can_update_it(
    upload_data_token, upload_data_token_group2, public_source
):
    for token, expected in ((upload_data_token_group2, 403), (upload_data_token, 200)):
        status, _ = api(
            "PATCH", f"sources/{public_source.id}", data={"redshift": 3}, token=token
        )
        assert status == expected


def test_token_user_post_new_source(upload_data_token, view_only_token, public_group):
    obj_id = str(uuid.uuid4())
    alias = str(uuid.uuid4())
    origin = str(uuid.uuid4())
    t0 = datetime.now(UTC)
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "group_ids": [public_group.id],
            "alias": [alias],
            "origin": origin,
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id

    status, data = api("GET", f"sources/{obj_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["id"] == obj_id
    npt.assert_almost_equal(data["data"]["ra"], 234.22)

    saved_at = parser.parse(data["data"]["groups"][0]["saved_at"] + " UTC")
    assert abs(saved_at - t0) < timedelta(seconds=60)

    assert alias == data["data"]["alias"][0]
    assert origin == data["data"]["origin"]


def test_cannot_post_source_with_null_radec(
    upload_data_token, view_only_token, public_group
):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": None,
            "dec": None,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 400


def test_add_source_without_group_id(upload_data_token, view_only_token, public_group):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api("GET", f"sources/{obj_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["id"] == obj_id
    npt.assert_almost_equal(data["data"]["ra"], 234.22)


def test_admin_save_source_as_other_user(
    upload_data_token,
    view_only_token,
    super_admin_token,
    view_only_user,
    super_admin_user,
    public_group,
):
    obj_id = str(uuid.uuid4())

    # we shouldn't be able to save as the super admin user using
    # the upload_data_token (which is not an admin token)
    source_data = {
        "id": obj_id,
        "ra": 234.22,
        "dec": -22.33,
        "group_ids": [public_group.id],
        "saver_per_group_id": {public_group.id: super_admin_user.id},
    }
    status, data = api(
        "POST",
        "sources",
        data=source_data,
        token=upload_data_token,
    )
    assert status == 400
    assert (
        "Failed to post source: You must be an admin to specify a saver_per_group_id field."
        in data["message"]
    )

    # now save it to the public group as the view only user, using the super admin token
    source_data["saver_per_group_id"] = {public_group.id: view_only_user.id}
    status, data = api(
        "POST",
        "sources",
        data=source_data,
        token=super_admin_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id

    # check that the source was saved by the view only user successfully
    status, data = api("GET", f"sources/{obj_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["id"] == obj_id
    assert len(data["data"]["groups"]) > 0
    assert data["data"]["groups"][0]["saved_by"]["id"] == view_only_user.id


def test_saved_by_omits_unshared_contact_details(
    upload_data_token, view_only_token, view_only_token2, user, public_group
):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    def saved_by():
        status, data = api("GET", f"sources/{obj_id}", token=view_only_token2)
        assert status == 200, data
        group = next(g for g in data["data"]["groups"] if g["id"] == public_group.id)
        assert group["saved_by"]["id"] == user.id
        return group["saved_by"]

    assert not {"contact_email", "contact_phone", "oauth_uid"} & set(saved_by())

    # The saver still sees their own details
    status, data = api("GET", "internal/profile", token=view_only_token)
    assert status == 200, data
    assert data["data"]["contact_email"] == user.contact_email
    assert "oauth_uid" in data["data"]

    status, data = api(
        "PATCH",
        "internal/profile",
        data={"preferences": {"publicProfile": {"contact_email": True, "bio": False}}},
        token=view_only_token,
    )
    assert status == 200, data
    assert saved_by()["contact_email"] == user.contact_email
    assert "bio" not in saved_by()


def test_source_notifications_unauthorized(
    source_notification_user_token, public_group, public_source
):
    status, data = api(
        "POST",
        "source_notifications",
        data={
            "groupIds": [public_group.id],
            "sourceId": public_source.id,
            "level": "hard",
            "additionalNotes": "",
        },
        token=source_notification_user_token,
    )
    assert status == 403
    assert "Missing permission: Upload data" in data["message"]


def test_token_user_source_summary(
    public_group, public_source, view_only_token_two_groups, public_group2
):
    now = utcnow_naive().isoformat()

    status, data = api(
        "GET",
        f"sources?saveSummary=true&group_ids={public_group.id}",
        token=view_only_token_two_groups,
    )
    assert status == 200
    assert "sources" in data["data"]
    sources = data["data"]["sources"]

    assert len(sources) == 1
    source = sources[0]
    assert "ra" not in source
    assert "dec" not in source

    assert source["obj_id"] == public_source.id
    assert source["group_id"] == public_group.id

    status, data = api(
        "GET",
        "sources",
        params={
            "saveSummary": "true",
            "savedAfter": f"{now}",
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token_two_groups,
    )
    assert status == 200
    assert "sources" in data["data"]
    sources = data["data"]["sources"]

    assert len(sources) == 0

    status, data = api(
        "GET",
        "sources",
        params={"saveSummary": "true", "group_ids": f"{public_group2.id}"},
        token=view_only_token_two_groups,
    )
    assert status == 200
    assert "sources" in data["data"]
    sources = data["data"]["sources"]
    assert len(sources) == 0

    status, data = api(
        "GET",
        "sources",
        params={
            "saveSummary": "true",
            "savedBefore": f"{now}",
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token_two_groups,
    )
    assert status == 200
    assert "sources" in data["data"]
    sources = data["data"]["sources"]

    assert len(sources) == 1
    source = sources[0]

    assert source["obj_id"] == public_source.id
    assert source["group_id"] == public_group.id

    # check the datetime formatting is properly validated
    status, data = api(
        "GET",
        "sources",
        params={
            "saveSummary": "true",
            "savedBefore": "2020-104-01T00:00:01.2412",
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token_two_groups,
    )
    assert status == 400


def test_source_summary_pagination(super_admin_user, super_admin_token):
    group_name = str(uuid.uuid4())
    status, data = api(
        "POST",
        "groups",
        data={"name": group_name, "group_admins": [super_admin_user.id]},
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"
    new_group_id = data["data"]["id"]
    ids = set()
    for _ in range(1, 51):
        id = str(uuid.uuid4())
        ids.add(id)
        status, data = api(
            "POST",
            "sources",
            data={
                "id": id,
                "ra": 234.22,
                "dec": 22.33,
                "group_ids": [new_group_id],
            },
            token=super_admin_token,
        )
        assert status == 200
        assert data["status"] == "success"

    status, data = api(
        "GET",
        f"sources?saveSummary=true&group_ids={new_group_id}",
        token=super_admin_token,
    )
    assert status == 200
    assert "sources" in data["data"]
    sources = data["data"]["sources"]
    assert len(sources) == 50
    source = sources[0]
    assert "ra" not in source
    assert "dec" not in source

    fetched_ids = set()
    for i in range(1, 6):
        status, data = api(
            "GET",
            f"sources?saveSummary=true&group_ids={new_group_id}&pageNumber={i}&numPerPage=10",
            token=super_admin_token,
        )
        assert status == 200
        assert "sources" in data["data"]
        sources = data["data"]["sources"]
        assert len(sources) == 10
        source = sources[0]
        assert "ra" not in source
        assert "dec" not in source
        for source in sources:
            assert source["obj_id"] in ids
            fetched_ids.add(source["obj_id"])

    assert len(fetched_ids) == 50


def test_sources_sorting(upload_data_token, view_only_token, public_group):
    obj_id = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    ra1 = 230
    ra2 = 240

    # Upload two new sources
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": ra1,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "group_ids": [public_group.id],
            "altdata": {"Einstein Radius": 0.2, "nested": {"key": 2}},
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id

    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": ra2,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "group_ids": [public_group.id],
            "altdata": {"Einstein Radius": 0.3, "nested": {"key": 1}},
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # Sort sources by ra, desc and check that source 2 is first
    status, data = api(
        "GET",
        "sources",
        params={"sortBy": "ra", "sortOrder": "desc", "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert data["data"]["sources"][0]["id"] == obj_id2
    npt.assert_almost_equal(data["data"]["sources"][0]["ra"], ra2)
    assert data["data"]["sources"][1]["id"] == obj_id
    npt.assert_almost_equal(data["data"]["sources"][1]["ra"], ra1)

    # next let's sort by the altdata.Einstein Radius descending
    status, data = api(
        "GET",
        "sources",
        params={
            "sortBy": "altdata.Einstein Radius",
            "sortOrder": "desc",
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert data["data"]["sources"][0]["id"] == obj_id2
    npt.assert_almost_equal(
        data["data"]["sources"][0]["altdata"]["Einstein Radius"], 0.3
    )
    assert data["data"]["sources"][1]["id"] == obj_id
    npt.assert_almost_equal(
        data["data"]["sources"][1]["altdata"]["Einstein Radius"], 0.2
    )

    # let's try the same but ascending, which should reverse the order
    status, data = api(
        "GET",
        "sources",
        params={
            "sortBy": "altdata.Einstein Radius",
            "sortOrder": "asc",
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert data["data"]["sources"][0]["id"] == obj_id
    npt.assert_almost_equal(
        data["data"]["sources"][0]["altdata"]["Einstein Radius"], 0.2
    )
    assert data["data"]["sources"][1]["id"] == obj_id2
    npt.assert_almost_equal(
        data["data"]["sources"][1]["altdata"]["Einstein Radius"], 0.3
    )

    # let's try sorting on an altdata nested field
    status, data = api(
        "GET",
        "sources",
        params={
            "sortBy": "altdata.nested.key",
            "sortOrder": "asc",
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert data["data"]["sources"][0]["id"] == obj_id2
    assert data["data"]["sources"][1]["id"] == obj_id

    # try it in descending order to validate
    status, data = api(
        "GET",
        "sources",
        params={
            "sortBy": "altdata.nested.key",
            "sortOrder": "desc",
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert data["data"]["sources"][0]["id"] == obj_id
    assert data["data"]["sources"][1]["id"] == obj_id2


def test_sources_sorting_by_annotation(
    upload_data_token, super_admin_token, public_group, annotation_token
):
    obj_id = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    origin = str(uuid.uuid4())
    key = "t_E"

    for oid, ra in [(obj_id, 210), (obj_id2, 220)]:
        status, data = api(
            "POST",
            "sources",
            data={
                "id": oid,
                "ra": ra,
                "dec": -22.33,
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200

    # Values 9 and 10 are chosen so numeric and lexicographic order disagree.
    for oid, value in [(obj_id, 9), (obj_id2, 10)]:
        status, data = api(
            "POST",
            f"sources/{oid}/annotations",
            data={"origin": origin, "data": {key: value}},
            token=annotation_token,
        )
        assert status == 200

    # Descending: 10 (obj_id2) must come first; a text sort would rank "9" first.
    status, data = api(
        "GET",
        "sources",
        params={
            "sortBy": f"annotation.{origin}.{key}",
            "sortOrder": "desc",
            "group_ids": f"{public_group.id}",
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["data"]["sources"][0]["id"] == obj_id2
    assert data["data"]["sources"][1]["id"] == obj_id

    # Ascending reverses the order.
    status, data = api(
        "GET",
        "sources",
        params={
            "sortBy": f"annotation.{origin}.{key}",
            "sortOrder": "asc",
            "group_ids": f"{public_group.id}",
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["data"]["sources"][0]["id"] == obj_id
    assert data["data"]["sources"][1]["id"] == obj_id2


def test_sources_sorting_by_annotation_no_leakage(
    upload_data_token,
    annotation_token,
    annotation_token_two_groups,
    view_only_token,
    super_admin_token,
    public_group,
    public_group2,
):
    # Two sources both saved to public_group (so a public_group-only user sees
    # both). obj_visible has an annotation in public_group; obj_hidden's only
    # annotation is shared with public_group2, which that user cannot access.
    obj_visible = str(uuid.uuid4())
    obj_hidden = str(uuid.uuid4())
    origin = str(uuid.uuid4())
    key = "t_E"

    for oid, ra in [(obj_visible, 210), (obj_hidden, 220)]:
        status, data = api(
            "POST",
            "sources",
            data={
                "id": oid,
                "ra": ra,
                "dec": -22.33,
                "group_ids": [public_group.id],
            },
            token=upload_data_token,
        )
        assert status == 200

    # Accessible annotation (small value) on obj_visible.
    status, data = api(
        "POST",
        f"sources/{obj_visible}/annotations",
        data={"origin": origin, "data": {key: 5}, "group_ids": [public_group.id]},
        token=annotation_token,
    )
    assert status == 200

    # Larger-valued annotation on obj_hidden, shared only with public_group2.
    status, data = api(
        "POST",
        f"sources/{obj_hidden}/annotations",
        data={"origin": origin, "data": {key: 100}, "group_ids": [public_group2.id]},
        token=annotation_token_two_groups,
    )
    assert status == 200

    # A user who can access public_group2 (here the admin) sees the value 100
    # and sorts obj_hidden first when descending.
    status, data = api(
        "GET",
        "sources",
        params={
            "sortBy": f"annotation.{origin}.{key}",
            "sortOrder": "desc",
            "group_ids": f"{public_group.id}",
        },
        token=super_admin_token,
    )
    assert status == 200
    ids = [s["id"] for s in data["data"]["sources"]]
    assert ids[0] == obj_hidden
    assert ids[1] == obj_visible

    # A public_group-only user must NOT see the public_group2 annotation, so its
    # value cannot influence the sort: obj_hidden has no accessible annotation
    # and sorts last (NULLS LAST), while obj_visible (value 5) comes first. If
    # the hidden value leaked, obj_hidden (value 100) would sort first here.
    status, data = api(
        "GET",
        "sources",
        params={
            "sortBy": f"annotation.{origin}.{key}",
            "sortOrder": "desc",
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    ids = [s["id"] for s in data["data"]["sources"]]
    assert obj_visible in ids and obj_hidden in ids
    assert ids[0] == obj_visible
    assert ids[-1] == obj_hidden


def test_object_last_detected(
    upload_data_token,
    view_only_token,
    public_source,
    ztf_camera,
    public_group,
    upload_data_token_two_groups,
    public_group2,
):
    # Some very high mjd to make this the latest point
    # This is not a detection though
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": str(public_source.id),
            "mjd": 99999.0,
            "instrument_id": ztf_camera.id,
            "mag": None,
            "magerr": None,
            "limiting_mag": 22.3,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # Another high mjd, but this time a photometry point not visible to the user
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": str(public_source.id),
            "mjd": 99900.0,
            "instrument_id": ztf_camera.id,
            "mag": None,
            "magerr": None,
            "limiting_mag": 22.3,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [public_group2.id],
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["status"] == "success"

    # A high mjd, but lower than the first point
    # Since this is a detection, it should be returned as "last_detected"
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": str(public_source.id),
            "mjd": 90000.0,
            "instrument_id": ztf_camera.id,
            "flux": 12.24,
            "fluxerr": 0.031,
            "zp": 25.0,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api(
        "GET",
        f"sources/{public_source.id}",
        params={"includeDetectionStats": "true"},
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert arrow.get(
        Time(data["data"]["photstats"][-1]["last_detected_mjd"], format="mjd").datetime
    ) == arrow.get((90000.0 - 40_587) * 86400.0)


def test_source_photometry_summary_info(
    upload_data_token, view_only_token, public_source_no_data, ztf_camera, public_group
):
    pt1 = {"mjd": 58001.0, "flux": 13.24}
    pt2 = {"mjd": 58002.0, "flux": 15.24}
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": str(public_source_no_data.id),
            "mjd": [pt1["mjd"], pt2["mjd"]],
            "instrument_id": ztf_camera.id,
            "flux": [pt1["flux"], pt2["flux"]],
            "fluxerr": [0.031, 0.031],
            "filter": ["ztfg", "ztfg"],
            "zp": [25.0, 25.0],
            "magsys": ["ab", "ab"],
            "ra": 264.1947917,
            "dec": [50.5478333, 50.5478333],
            "dec_unc": 0.2,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["ids"]) == 2

    mag1_ab = -2.5 * np.log10(pt1["flux"]) + 25.0
    mag2_ab = -2.5 * np.log10(pt2["flux"]) + 25.0

    status, data = api(
        "GET",
        f"sources/{public_source_no_data.id}",
        params={"includeDetectionStats": "true"},
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"

    assert data["data"]["photstats"][-1]["first_detected_mjd"] == pt1["mjd"]
    assert data["data"]["photstats"][-1]["first_detected_mag"] == mag1_ab
    assert data["data"]["photstats"][-1]["peak_mjd_global"] == pt2["mjd"]
    assert data["data"]["photstats"][-1]["peak_mag_global"] == mag2_ab


# Sources filtering tests
def test_sources_filter_by_name_or_id(upload_data_token, view_only_token, public_group):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())

    # Upload two new sources
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id1, "ra": 230, "dec": -22.33, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id2, "ra": 230, "dec": -22.33, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # Filter for obj 1 only, using a substring not matched in the other one
    status, data = api(
        "GET",
        "sources",
        params={"sourceID": f"{obj_id1[0:5]}", "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1

    # Filter for obj 1 only, rejecting object 2
    status, data = api(
        "GET",
        "sources",
        params={"rejectedSourceIDs": obj_id2, "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1

    # Reject object 1 and 2
    status, data = api(
        "GET",
        "sources",
        params={
            "rejectedSourceIDs": f"{obj_id1},{obj_id2}",
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 0


def test_sources_filter_by_position(upload_data_token, view_only_token, public_group):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())

    # Upload two new sources
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id1, "ra": 230, "dec": -22.33, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id2, "ra": 500, "dec": 0, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # Filter for obj 1 only
    status, data = api(
        "GET",
        "sources",
        params={"ra": 229, "dec": -22, "radius": 5, "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1


def test_sources_filter_by_position_small_radius(
    upload_data_token, view_only_token, public_group
):
    # Two sources 3 arcsec apart in dec; exercises the healpix cone prefilter
    # at arcsec scale and its radius boundary.
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    ra, dec = 100.0, 20.0
    for oid, d in [(obj_id1, dec), (obj_id2, dec + 3 / 3600)]:
        status, data = api(
            "POST",
            "sources",
            data={"id": oid, "ra": ra, "dec": d, "group_ids": [public_group.id]},
            token=upload_data_token,
        )
        assert status == 200

    # 2 arcsec radius: only obj 1 (obj 2 is 3 arcsec away, outside).
    status, data = api(
        "GET",
        "sources",
        params={
            "ra": ra,
            "dec": dec,
            "radius": 2 / 3600,
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert {s["id"] for s in data["data"]["sources"]} == {obj_id1}

    # 4 arcsec radius: both sources are within.
    status, data = api(
        "GET",
        "sources",
        params={
            "ra": ra,
            "dec": dec,
            "radius": 4 / 3600,
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert {s["id"] for s in data["data"]["sources"]} == {obj_id1, obj_id2}


def test_sources_filter_by_time_saved(upload_data_token, view_only_token, public_group):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())

    # Upload two new sources
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1
    test_time = datetime.now(UTC)
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # Filter for obj 1 only
    status, data = api(
        "GET",
        "sources",
        params={
            "savedBefore": test_time.isoformat(),
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1

    # Filter for obj 2 only
    status, data = api(
        "GET",
        "sources",
        params={"savedAfter": test_time.isoformat(), "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id2


def test_sources_filter_by_saved_by_current_user(
    upload_data_token, view_only_token2, public_group
):
    # upload_data_token and view_only_token2 are different users, both in
    # public_group; only the former saves the source below.
    obj_id = str(uuid.uuid4())

    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id

    # The saver sees it when filtering to their own saves
    status, data = api(
        "GET",
        "sources",
        params={"savedByCurrentUser": "true", "group_ids": f"{public_group.id}"},
        token=upload_data_token,
    )
    assert status == 200
    assert obj_id in [s["id"] for s in data["data"]["sources"]]

    # Another group member who did not save it does not see it
    status, data = api(
        "GET",
        "sources",
        params={"savedByCurrentUser": "true", "group_ids": f"{public_group.id}"},
        token=view_only_token2,
    )
    assert status == 200
    assert obj_id not in [s["id"] for s in data["data"]["sources"]]


def test_sources_filter_by_time_spectrum(
    upload_data_token, view_only_token, public_group, lris
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())

    # Upload two new sources
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # Add spectrum to source 1
    status, data = api(
        "POST",
        "spectrum",
        data={
            "obj_id": obj_id1,
            "observed_at": str(datetime.now(UTC) - timedelta(days=1)),
            "instrument_id": lris.id,
            "wavelengths": [664, 665, 666],
            "fluxes": [234.2, 232.1, 235.3],
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"

    test_time = datetime.now(UTC)
    # Add spectrum to source 2
    status, data = api(
        "POST",
        "spectrum",
        data={
            "obj_id": obj_id2,
            "observed_at": str(datetime.now(UTC) + timedelta(days=1)),
            "instrument_id": lris.id,
            "wavelengths": [664, 665, 666],
            "fluxes": [234.2, 232.1, 235.3],
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # Filter for obj 1 only
    status, data = api(
        "GET",
        "sources",
        params={
            "hasSpectrumBefore": test_time.isoformat(),
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1

    # Filter for obj 2 only
    status, data = api(
        "GET",
        "sources",
        params={
            "hasSpectrumAfter": test_time.isoformat(),
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id2


def test_sources_filter_by_last_detected(
    upload_data_token, view_only_token, public_group, ztf_camera
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())

    # Upload two new sources
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # Add a detection to obj 1
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id1,
            "mjd": [59000.0],
            "instrument_id": ztf_camera.id,
            "flux": 12.24,
            "fluxerr": 0.031,
            "zp": 25.0,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # Filter for obj 1 only
    status, data = api(
        "GET",
        "sources",
        params={
            "startDate": arrow.get((58500 - 40_587) * 86400.0).isoformat(),
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1

    status, data = api(
        "GET",
        "sources",
        params={
            "endDate": arrow.get((59000 - 40_587) * 86400.0).isoformat(),
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1


def test_sources_filter_by_simbad_class(
    upload_data_token, view_only_token, public_group
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    simbad_class = str(uuid.uuid4())

    # Upload two new sources
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "altdata": {"simbad": {"class": simbad_class}},
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # Filter for obj 1 only
    status, data = api(
        "GET",
        "sources",
        params={"simbadClass": simbad_class, "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1


def test_sources_filter_by_classifications(
    upload_data_token,
    taxonomy_token,
    classification_token,
    view_only_token,
    public_group,
):
    # Post a source with a classification, and one without
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200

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

    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": obj_id1,
            "classification": "Algol",
            "taxonomy_id": taxonomy_id,
            "probability": 1.0,
            "group_ids": [public_group.id],
        },
        token=classification_token,
    )
    assert status == 200

    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": obj_id2,
            "classification": "AGN",
            "taxonomy_id": taxonomy_id,
            "probability": 1.0,
            "group_ids": [public_group.id],
        },
        token=classification_token,
    )
    assert status == 200

    # Filter for sources with classification "Algol" - should only get obj_id1 back
    status, data = api(
        "GET",
        "sources",
        params={
            "classifications": f"{taxonomy_name}: Algol",
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1

    # Filter for sources with nonclassification "Algol" - should at least get obj_id2 back
    status, data = api(
        "GET",
        "sources",
        params={
            "nonclassifications": f"{taxonomy_name}: Algol",
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert any(source["id"] == obj_id2 for source in data["data"]["sources"])


def test_sources_filter_by_unclassified(
    upload_data_token,
    taxonomy_token,
    classification_token,
    view_only_token,
    public_group,
):
    # Post a source with a classification, and one without
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200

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

    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": obj_id,
            "classification": "Algol",
            "taxonomy_id": taxonomy_id,
            "probability": 1.0,
            "group_ids": [public_group.id],
        },
        token=classification_token,
    )
    assert status == 200
    classification_id = data["data"]["classification_id"]

    # Filter for all sources
    status, data = api(
        "GET",
        "sources",
        params={
            "unclassified": False,
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id

    # Filter for unclassified sources
    status, data = api(
        "GET",
        "sources",
        params={
            "unclassified": True,
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 0

    # now delete that classification
    status, data = api(
        "DELETE",
        f"classification/{classification_id}",
        token=classification_token,
    )
    assert status == 200

    # now filter for unclassified sources again
    status, data = api(
        "GET",
        "sources",
        params={
            "unclassified": True,
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id


def test_sources_filter_by_redshift(upload_data_token, view_only_token, public_group):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())

    # Upload two new sources
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 1,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # Filter for obj 1 only
    status, data = api(
        "GET",
        "sources",
        params={"minRedshift": 2, "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1

    # Filter for obj 2 only
    status, data = api(
        "GET",
        "sources",
        params={"maxRedshift": 2, "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id2


def test_sources_filter_by_peak_mag(
    upload_data_token, view_only_token, public_group, ztf_camera
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())

    # Upload two new sources with differing large mags
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id1,
            "mjd": 58000.0,
            "instrument_id": ztf_camera.id,
            "mag": 55,
            "magerr": 0.1,
            "limiting_mag": 22.3,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id2,
            "mjd": 58000.0,
            "instrument_id": ztf_camera.id,
            "mag": 50,
            "magerr": 0.1,
            "limiting_mag": 22.3,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # Filter for obj 1 only
    status, data = api(
        "GET",
        "sources",
        params={"minPeakMagnitude": 51, "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id2

    # Filter for obj 2 only
    status, data = api(
        "GET",
        "sources",
        params={"maxPeakMagnitude": 51, "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1


def test_sources_filter_by_latest_mag(
    upload_data_token, view_only_token, public_group, ztf_camera
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())

    # Upload two new sources with differing latest mags
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id1,
            "mjd": 59000.0,
            "instrument_id": ztf_camera.id,
            "mag": 25,
            "magerr": 0.1,
            "limiting_mag": 22.3,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id2,
            "mjd": 59000.0,
            "instrument_id": ztf_camera.id,
            "mag": 22,
            "magerr": 0.1,
            "limiting_mag": 22.3,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # Filter for obj 1 only
    status, data = api(
        "GET",
        "sources",
        params={"maxLatestMagnitude": 23, "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1

    # Filter for obj 2 only
    status, data = api(
        "GET",
        "sources",
        params={"minLatestMagnitude": 23, "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id2


def test_sources_filter_by_is_roid(upload_data_token, view_only_token, public_group):
    roid_id, static_id = str(uuid.uuid4()), str(uuid.uuid4())
    for obj_id, is_roid in ((roid_id, True), (static_id, False)):
        status, data = api(
            "POST",
            "sources",
            data={
                "id": obj_id,
                "ra": 234.22,
                "dec": -22.33,
                "group_ids": [public_group.id],
                "is_roid": is_roid,
            },
            token=upload_data_token,
        )
        assert status == 200

    # Query one object at a time: the group accumulates sources across tests, so
    # an unscoped listing would page the new ones out.
    def matches(obj_id, **params):
        status, data = api(
            "GET",
            "sources",
            params={
                "sourceID": obj_id,
                "group_ids": f"{public_group.id}",
                **params,
            },
            token=view_only_token,
        )
        assert status == 200
        return [s["id"] for s in data["data"]["sources"]]

    assert matches(roid_id, isRoid="true") == [roid_id]
    assert matches(static_id, isRoid="true") == []
    assert matches(static_id, isNotRoid="true") == [static_id]
    assert matches(roid_id, isNotRoid="true") == []

    # An explicit "false" must not enable the filter.
    assert matches(roid_id, isRoid="false") == [roid_id]


def test_sources_filter_by_has_tns_name(
    upload_data_token, view_only_token, public_group
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())

    # Upload two new sources
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
            "tns_name": "test_tns_name",
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # Filter for obj 1 only
    status, data = api(
        "GET",
        "sources",
        params={"hasTNSname": "true", "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id1

    # An explicit "false" must not enable the filter (it used to be truthy)
    status, data = api(
        "GET",
        "sources",
        params={"hasTNSname": "false", "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    returned_ids = {s["id"] for s in data["data"]["sources"]}
    assert {obj_id1, obj_id2}.issubset(returned_ids)


def test_sources_filter_by_has_spectrum(
    view_only_token,
    public_group,
    public_source,
    public_source_no_data,
):
    # Filter for obj 1 only, since the no data source will not have spectra
    status, data = api(
        "GET",
        "sources",
        params={"hasSpectrum": "true", "group_ids": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == public_source.id


def test_sources_hidden_photometry_not_leaked(
    public_source,
    ztf_camera,
    public_group,
    public_group2,
    view_only_token,
    upload_data_token_two_groups,
):
    obj_id = str(public_source.id)
    # Post photometry to the object belonging to a different group
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id,
            "mjd": 58000.0,
            "instrument_id": ztf_camera.id,
            "flux": 12.24,
            "fluxerr": 0.031,
            "zp": 25.0,
            "magsys": "ab",
            "filter": "ztfg",
            "group_ids": [public_group2.id],
            "altdata": {"some_key": "some_value"},
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["status"] == "success"
    photometry_id = data["data"]["ids"][0]

    # Check for single GET call as well
    status, data = api(
        "GET",
        f"sources/{obj_id}",
        params={"includePhotometry": "true"},
        token=view_only_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id
    assert len(public_source.photometry) - 1 == len(data["data"]["photometry"])
    assert photometry_id not in (x["id"] for x in data["data"]["photometry"])


def test_source_healpix(upload_data_token, view_only_token, public_group):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 229.9620403,
            "dec": 34.8442757,
            "redshift": 3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api("GET", f"sources/{obj_id}", token=view_only_token)
    assert status == 200
    healpix = ha.constants.HPX.lonlat_to_healpix(
        229.9620403 * u.deg, 34.8442757 * u.deg
    )
    assert data["data"]["healpix"] == healpix


def test_filter_sources_by_created_at(
    super_admin_token, upload_data_token, view_only_token, public_group
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())

    time_before_both = datetime.now(UTC)

    # Upload two new sources
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    partition_time = datetime.now(UTC)

    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    time_after_both = datetime.now(UTC)

    # Filter for obj 2 only
    status, data = api(
        "GET",
        "sources",
        params={
            "createdOrModifiedAfter": str(partition_time),
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id2

    # Fetch both
    status, data = api(
        "GET",
        "sources",
        params={
            "createdOrModifiedAfter": str(time_before_both),
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 2

    # Filter both out
    status, data = api(
        "GET",
        "sources",
        params={
            "createdOrModifiedAfter": str(time_after_both),
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 0


def test_filter_sources_by_modified(
    super_admin_token, upload_data_token, view_only_token, public_group
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())

    time_before_both = datetime.now(UTC)

    # Upload two new sources
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    partition_time = datetime.now(UTC)

    status, data = api(
        "PATCH",
        f"sources/{obj_id2}",
        data={
            "ra": 234.11,
            "dec": -22.11,
        },
        token=super_admin_token,
    )
    assert status == 200

    time_after_both = datetime.now(UTC)

    # Filter for obj 2 only
    status, data = api(
        "GET",
        "sources",
        params={
            "createdOrModifiedAfter": str(partition_time),
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 1
    assert data["data"]["sources"][0]["id"] == obj_id2

    # Fetch both
    status, data = api(
        "GET",
        "sources",
        params={
            "createdOrModifiedAfter": str(time_before_both),
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 2

    # Filter both out
    status, data = api(
        "GET",
        "sources",
        params={
            "createdOrModifiedAfter": str(time_after_both),
            "group_ids": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["sources"]) == 0


def test_token_user_retrieving_source_with_period_exists(
    view_only_token, public_source, annotation_token
):
    status, data = api(
        "POST",
        f"sources/{public_source.id}/annotations",
        data={
            "origin": "kowalski",
            "data": {"period": 1.5},
        },
        token=annotation_token,
    )
    assert status == 200

    status, data = api(
        "GET",
        f"sources/{public_source.id}",
        params={"includePeriodExists": "true"},
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert data["data"]["period_exists"]


def test_token_user_retrieving_source_with_annotation_filter(
    super_admin_token, public_source, public_source_two_groups, annotation_token
):
    annotation_name_1 = str(uuid.uuid4())
    annotation_name_2 = str(uuid.uuid4())

    status, data = api(
        "POST",
        f"sources/{public_source.id}/annotations",
        data={
            "origin": "kowalski",
            "data": {annotation_name_1: 1.5, annotation_name_2: 0.0},
        },
        token=annotation_token,
    )
    assert status == 200

    status, data = api(
        "POST",
        f"sources/{public_source_two_groups.id}/annotations",
        data={
            "origin": "gloria",
            "data": {annotation_name_1: 1.5, annotation_name_2: 1.0},
        },
        token=annotation_token,
    )
    assert status == 200

    status, data = api(
        "GET",
        "sources",
        params={
            "annotationsFilter": f"{annotation_name_1}",
            "sortBy": "saved_at",
            "sortOrder": "desc",
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["sources"]) == 2

    status, data = api(
        "GET",
        "sources",
        params={
            "annotationsFilter": f"{annotation_name_1}:2.0:le",
            "sortBy": "saved_at",
            "sortOrder": "desc",
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["sources"]) == 2

    status, data = api(
        "GET",
        "sources",
        params={
            "annotationsFilter": f"{annotation_name_1}:2.0:le",
            "annotationsFilterOrigin": "kowalski",
            "sortBy": "saved_at",
            "sortOrder": "desc",
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["sources"]) == 1

    status, data = api(
        "GET",
        "sources",
        params={
            "annotationsFilter": f"{annotation_name_1}:2.0:ge",
            "sortBy": "saved_at",
            "sortOrder": "desc",
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["sources"]) == 0

    status, data = api(
        "GET",
        "sources",
        params={
            "annotationsFilter": f"{annotation_name_1}:2.0:le,{annotation_name_2}:0.5:le",
            "sortBy": "saved_at",
            "sortOrder": "desc",
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["sources"]) == 1


def test_add_source_redshift_origin(upload_data_token, view_only_token, public_group):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "redshift_origin": "host-spectrum",
            "transient": False,
            "ra_dis": 2.3,
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api("GET", f"sources/{obj_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["id"] == obj_id

    assert np.isclose(data["data"]["redshift"], 3)
    assert data["data"]["redshift_origin"] == "host-spectrum"


def test_token_user_retrieving_source_with_comment_filter(
    super_admin_token, public_source, public_source_two_groups, comment_token
):
    comment_text = str(uuid.uuid4())
    comment_text_less = comment_text[:-4]

    status, data = api(
        "POST",
        f"sources/{public_source.id}/comments",
        data={
            "text": comment_text,
        },
        token=comment_token,
    )
    assert status == 200

    status, data = api(
        "POST",
        f"sources/{public_source_two_groups.id}/comments",
        data={
            "text": comment_text_less,
        },
        token=comment_token,
    )
    assert status == 200

    status, data = api(
        "GET",
        "sources",
        params={
            "commentsFilter": f"{comment_text_less}",
            "sortBy": "saved_at",
            "sortOrder": "desc",
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"
    # we support partial matches now, so we should get 2 sources here
    assert len(data["data"]["sources"]) == 2

    status, data = api(
        "GET",
        "sources",
        params={
            "commentsFilter": f"{comment_text}",
            "sortBy": "saved_at",
            "sortOrder": "desc",
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"
    # but only one source here with the full comment
    assert len(data["data"]["sources"]) == 1


def test_patch_healpix(
    super_admin_token, upload_data_token, view_only_token, public_group
):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "redshift": 3,
            "group_ids": [public_group.id],
            "ra": 234.22,
            "dec": -22.33,
        },
        token=upload_data_token,
    )
    assert status == 200

    assert status == 200
    status, data = api("GET", f"sources/{obj_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["id"] == obj_id
    assert data["data"]["healpix"] == 3120579787410559663

    status, data = api(
        "PATCH",
        f"sources/{obj_id}",
        data={
            "ra": 230.22,
            "dec": -22.33,
            "transient": False,
            "ra_dis": 2.3,
            "redshift": 0.00001,
        },
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api("GET", f"sources/{obj_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["id"] == obj_id
    assert data["data"]["healpix"] == 3126137476541327364


def test_filter_followup_request(
    upload_data_token, view_only_token, public_group, public_group_sedm_allocation
):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api("GET", f"sources/{obj_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["id"] == obj_id

    request_data = {
        "allocation_id": public_group_sedm_allocation.id,
        "obj_id": obj_id,
        "payload": {
            "priority": 5,
            "start_date": "3010-09-01",
            "end_date": "3012-09-01",
            "observation_type": "IFU",
            "exposure_time": 300,
            "maximum_airmass": 2,
            "maximum_fwhm": 1.2,
        },
    }

    status, data = api(
        "POST", "followup_request", data=request_data, token=upload_data_token
    )
    assert status == 200
    assert data["status"] == "success"

    params = {
        "hasFollowupRequest": True,
    }
    status, data = api("GET", "sources", token=view_only_token, params=params)
    assert status == 200
    assert any(obj["id"] == obj_id for obj in data["data"]["sources"])


def test_sources_filter_by_analysis(
    super_admin_token,
    view_only_token,
    view_only_token_two_groups,
    public_group,
    public_group2,
    public_source,
    public_source_two_groups,
):
    service_ids = []
    for _ in range(2):
        status, data = api(
            "POST",
            "analysis_service",
            data={
                "name": str(uuid.uuid4()),
                "display_name": "test analysis service",
                "contact_name": "Vera Rubin",
                "url": "http://example.com",
                "authentication_type": "none",
                "analysis_type": "lightcurve_fitting",
                "upload_only": True,
                "group_ids": [public_group.id, public_group2.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        service_ids.append(data["data"]["id"])
    fitted, never_run = service_ids

    for obj_id, group_id in [
        (public_source.id, public_group.id),
        (public_source_two_groups.id, public_group2.id),
    ]:
        status, data = api(
            "POST",
            f"obj/{obj_id}/analysis_upload/{fitted}",
            data={"group_ids": [group_id]},
            token=super_admin_token,
        )
        assert status == 200, data

    def matches(token, **params):
        status, data = api("GET", "sources", params=params, token=token)
        assert status == 200, data
        return {s["id"] for s in data["data"]["sources"]}

    both = {public_source.id, public_source_two_groups.id}
    assert matches(view_only_token_two_groups, analysisServiceIds=fitted) == both
    assert matches(view_only_token_two_groups, analysisServiceIds=never_run) == set()
    assert (
        matches(view_only_token_two_groups, analysisServiceIds=f"{fitted},{never_run}")
        == both
    )

    # Both sources are visible to a group 1 member, but only one analysis is.
    assert matches(view_only_token, analysisServiceIds=fitted) == {public_source.id}

    # Service and status must hold for the same analysis.
    assert (
        matches(
            view_only_token_two_groups,
            analysisServiceIds=fitted,
            analysisStatus="completed",
        )
        == both
    )
    assert (
        matches(
            view_only_token_two_groups,
            analysisServiceIds=fitted,
            analysisStatus="queued",
        )
        == set()
    )

    status, data = api(
        "GET", "sources", params={"analysisStatus": "done"}, token=view_only_token
    )
    assert status == 400


def test_add_and_delete_source_label(upload_data_token, view_only_token, public_group):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
        },
        token=upload_data_token,
    )
    assert status == 200

    params = {"includeLabellers": True}
    status, data = api("GET", f"sources/{obj_id}", token=view_only_token, params=params)
    assert status == 200
    assert data["data"]["id"] == obj_id

    assert len(data["data"]["labellers"]) == 0

    status, data = api(
        "POST",
        f"sources/{obj_id}/labels",
        data={
            "groupIds": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200

    params = {"includeLabellers": True}
    status, data = api("GET", f"sources/{obj_id}", token=view_only_token, params=params)
    assert status == 200
    assert data["data"]["id"] == obj_id

    assert len(data["data"]["labellers"]) == 1

    status, data = api(
        "DELETE",
        f"sources/{obj_id}/labels",
        data={
            "groupIds": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200

    params = {"includeLabellers": True}
    status, data = api("GET", f"sources/{obj_id}", token=view_only_token, params=params)
    assert status == 200
    assert data["data"]["id"] == obj_id

    assert len(data["data"]["labellers"]) == 0


def test_request_save_to_group_requester_is_not_in(
    user, upload_data_token, upload_data_token_two_groups, public_group, public_group2
):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200

    def request_save(token):
        return api(
            "POST",
            "source_groups",
            data={"objId": obj_id, "inviteGroupIds": [public_group2.id]},
            token=token,
        )

    # A member saves it. The requester is not in public_group2 and can't read
    # that Source row, but is still told it is already saved
    status, data = request_save(upload_data_token_two_groups)
    assert status == 200
    status, data = request_save(upload_data_token)
    assert status == 400
    assert "already saved" in data["message"]

    # Once unsaved, it can be requested again, even when already requested
    status, data = api(
        "POST",
        "source_groups",
        data={"objId": obj_id, "unsaveGroupIds": [public_group2.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = request_save(upload_data_token)
    assert status == 200
    status, data = request_save(upload_data_token)
    assert status == 200

    status, data = api(
        "GET",
        f"sources/{obj_id}",
        params={"includeRequested": True},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    group = next(g for g in data["data"]["groups"] if g["id"] == public_group2.id)
    assert group["requested"] and not group["active"]
    assert group["saved_by"]["id"] == user.id


def test_copy_photometry_sources(
    public_group, upload_data_token, ztf_camera, sedm, view_only_token
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    ra = 200.0 * np.random.random()
    dec = 89.0 * np.random.random()
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id1,
            "ra": ra,
            "dec": dec,
            "redshift": 3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id2,
            "ra": ra + 0.0001,
            "dec": dec + 0.0005,
            "redshift": 3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id1,
            "mjd": 59801.4,
            "instrument_id": ztf_camera.id,
            "filter": "ztfg",
            "group_ids": [public_group.id],
            "mag": 12.4,
            "magerr": 0.3,
            "limiting_mag": 22,
            "magsys": "ab",
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id2,
            "mjd": 59801.3,
            "instrument_id": ztf_camera.id,
            "filter": "ztfg",
            "group_ids": [public_group.id],
            "mag": 12.4,
            "magerr": 0.3,
            "limiting_mag": 22,
            "magsys": "ab",
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id2,
            "mjd": 59801.2,
            "instrument_id": sedm.id,
            "filter": "sdssg",
            "group_ids": [public_group.id],
            "mag": 12.6,
            "magerr": 0.3,
            "limiting_mag": 22,
            "magsys": "ab",
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api(
        "POST",
        f"sources/{obj_id1}/copy_photometry",
        data={
            "origin_id": obj_id2,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api(
        "GET",
        f"sources/{obj_id1}",
        params={"includePhotometry": "true"},
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    photometry = data["data"]["photometry"]
    # each copied point keeps its own instrument
    points = {(p["instrument_id"], p["filter"], round(p["mjd"], 1)) for p in photometry}
    assert points == {
        (ztf_camera.id, "ztfg", 59801.4),
        (ztf_camera.id, "ztfg", 59801.3),
        (sedm.id, "sdssg", 59801.2),
    }


def test_deduplicate_photometry(
    public_group, upload_data_token, ztf_camera, view_only_token
):
    obj_id = str(uuid.uuid4())
    ra = 200.0 * np.random.random()
    dec = 89.0 * np.random.random()
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": ra,
            "dec": dec,
            "redshift": 3,
            "group_ids": [public_group.id],
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id,
            "mjd": 59801.4,
            "instrument_id": ztf_camera.id,
            "filter": "ztfg",
            "group_ids": [public_group.id],
            "mag": 12.4,
            "magerr": 0.3,
            "limiting_mag": 22,
            "magsys": "ab",
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "photometry",
        data={
            "obj_id": obj_id,
            "mjd": 59801.4,
            "instrument_id": ztf_camera.id,
            "filter": "ztfg",
            "group_ids": [public_group.id],
            "mag": 12.8,
            "magerr": 0.3,
            "limiting_mag": 22,
            "magsys": "ab",
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api(
        "GET",
        f"sources/{obj_id}",
        params={"includePhotometry": "true"},
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["photometry"]) == 2

    status, data = api(
        "GET",
        f"sources/{obj_id}",
        params={"includePhotometry": "true", "deduplicatePhotometry": "true"},
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["photometry"]) == 1
    # should be the second one (which is first in the list)
    assert np.isclose(data["data"]["photometry"][0]["mag"], 12.8)


def test_source_gcn_crossmatch_event_filters(upload_data_token, public_source):
    # The crossmatch endpoint accepts GCN/localization tag+property cuts. A
    # malformed property filter is rejected synchronously (before the async
    # crossmatch), via the shared apply_gcn_event_filters helper.
    status, data = api(
        "POST",
        f"sources/{public_source.id}/gcn_event",
        data={
            "startDate": "2019-08-13T08:18:05",
            "endDate": "2019-08-19T08:18:05",
            "gcnPropertiesFilter": ["BNS:0.5"],  # 2 parts -> invalid (needs 1 or 3)
        },
        token=upload_data_token,
    )
    assert status == 400
    assert "gcnPropertiesFilter" in data["message"]

    # Well-formed tag/property cuts are accepted (no matching events in range is
    # reported separately, so just confirm the filter params parse and apply).
    status, data = api(
        "POST",
        f"sources/{public_source.id}/gcn_event",
        data={
            "startDate": "2019-08-13T08:18:05",
            "endDate": "2019-08-19T08:18:05",
            "gcnTagKeep": ["GW"],
            "gcnPropertiesFilter": ["FAR:1.0:lt"],
        },
        token=upload_data_token,
    )
    # No GCN events exist in that window in this test, so the endpoint reports
    # that rather than a filter error.
    assert status == 400
    assert "Cannot find GcnEvents" in data["message"]


def test_source_gcn_crossmatch_returns_associated_events(
    super_admin_token, super_admin_user, public_source
):
    # includeGCNCrossmatches reports every event an obj is associated with,
    # rejections included: the source page hangs its keep/reject control off
    # this list, so hiding a rejection would leave no way to revisit it.
    import sqlalchemy as sa

    from skyportal.models import DBSession, GcnEvent, GcnEventObj

    dateobs = datetime(2019, 4, 25, 8, 18, 5)
    rejected_dateobs = datetime(2019, 4, 26, 8, 18, 5)

    session = DBSession()
    for d in (dateobs, rejected_dateobs):
        session.add(GcnEvent(dateobs=d, sent_by_id=super_admin_user.id))
    session.add(
        GcnEventObj(
            obj_id=public_source.id,
            dateobs=dateobs,
            status="confirmed",
            confirmer_id=super_admin_user.id,
        )
    )
    session.add(
        GcnEventObj(
            obj_id=public_source.id,
            dateobs=rejected_dateobs,
            status="rejected",
            confirmer_id=super_admin_user.id,
        )
    )
    session.commit()

    try:
        status, data = api(
            "GET",
            f"sources/{public_source.id}",
            params={"includeGCNCrossmatches": "true"},
            token=super_admin_token,
        )
        assert status == 200, data
        crossmatches = data["data"]["gcn_crossmatch"]
        found = {arrow.get(c["dateobs"]).naive for c in crossmatches}
        assert dateobs in found, crossmatches
        assert rejected_dateobs in found, (
            "a rejected association vanished, leaving no way to undo it"
        )
    finally:
        session = DBSession()
        for row in session.scalars(
            sa.select(GcnEventObj).where(GcnEventObj.obj_id == public_source.id)
        ).all():
            session.delete(row)
        for d in (dateobs, rejected_dateobs):
            event = session.scalar(sa.select(GcnEvent).where(GcnEvent.dateobs == d))
            if event is not None:
                session.delete(event)
        session.commit()
