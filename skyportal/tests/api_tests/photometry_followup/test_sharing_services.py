import json
import uuid

import pytest
import sqlalchemy as sa

from skyportal.model_util import create_token, delete_token
from skyportal.models import (
    DBSession,
    Obj,
    Role,
    SharingService,
    SharingServiceSubmission,
    Spectrum,
    User,
)
from skyportal.tests import api
from skyportal.tests.fixtures import InstrumentFactory, UserFactory
from skyportal.utils.data_access import get_publishable_source_and_photometry
from skyportal.utils.tns_submission import submit_to_tns


@pytest.fixture()
def alfosc():
    instrument = InstrumentFactory(name="ALFOSC")
    yield instrument
    InstrumentFactory.teardown(instrument)


def test_post_and_delete_sharing_service(
    public_group,
    super_admin_token,
    view_only_token,
    super_admin_user,
    view_only_user,
    public_source,
    ztf_camera,
):
    # get all external sharing services
    status, data = api("GET", "sharing_service", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    initial_count = len(data["data"])

    # first, add a private group
    status, data = api(
        "POST", "groups", data={"name": str(uuid.uuid4())}, token=super_admin_token
    )
    assert status == 200
    private_group_id = data["data"]["id"]

    request_data = {
        "name": str(uuid.uuid4()),
        "owner_group_ids": [private_group_id],
        "tns_bot_name": str(uuid.uuid4()),
        "tns_bot_id": 10,
        "tns_reporting_group_id": 200,
        "_tns_altdata": '{"api_key": "test_key"}',
    }

    # add an external sharing service without specifying any instruments (should fail)
    status, data = api(
        "PUT", "sharing_service", data=request_data, token=super_admin_token
    )
    assert status == 400
    assert "At least one instrument must be specified for sharing" in data["message"]

    # add an external sharing service with instruments that are not valid (should fail)
    request_data["instrument_ids"] = [ztf_camera.id]
    status, data = api(
        "PUT", "sharing_service", data=request_data, token=super_admin_token
    )
    assert status == 400
    assert f"Instrument {ztf_camera.name} not supported for sharing" in data["message"]

    # post an instrument which name is supported for sharing, like ZTF
    status, data = api(
        "POST",
        "instrument",
        data={"name": "ZTF", "telescope_id": ztf_camera.telescope_id, "type": "imager"},
        token=super_admin_token,
    )
    assert status == 200
    assert "data" in data
    assert "id" in data["data"]
    ztf_instrument_id = data["data"]["id"]

    # add an external sharing service with instruments
    request_data["instrument_ids"] = [ztf_instrument_id]
    status, data = api(
        "PUT", "sharing_service", data=request_data, token=super_admin_token
    )
    assert status == 200
    assert data["status"] == "success"
    id = data["data"]["id"]

    # get all external sharing services
    status, data = api("GET", "sharing_service", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]) == initial_count + 1

    # get the external sharing service
    status, data = api("GET", f"sharing_service/{id}", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["groups"]) == 1

    for key in request_data:
        if key == "_tns_altdata":
            continue
        if key == "instrument_ids":
            for instrument_id in request_data[key]:
                assert any(
                    i["id"] == instrument_id for i in data["data"]["instruments"]
                )
            continue
        assert data["data"][key] == request_data[key]

    # get all sharing services with view only token (should not see it)
    status, data = api("GET", "sharing_service", token=view_only_token)
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]) == 0

    # get the sharing service with view only token (should not see it)
    status, data = api("GET", f"sharing_service/{id}", token=view_only_token)
    assert status == 400
    assert "No sharing service with" in data["message"]

    # add a group to the sharing service
    status, data = api(
        "PUT",
        f"sharing_service/{id}/group",
        data={"group_id": public_group.id},
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # get the sharing service again, should have the new group
    status, data = api("GET", f"sharing_service/{id}", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["groups"]) == 2

    # edit the sharing service, to give it ownership and to set auto_share_to_tns to True
    status, data = api(
        "PUT",
        f"sharing_service/{id}/group/{public_group.id}",
        data={"owner": True, "auto_share_to_tns": True},
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # get the sharing service again, should have the new group edited
    status, data = api("GET", f"sharing_service/{id}", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    group = [g for g in data["data"]["groups"] if g["group_id"] == public_group.id]
    assert len(group) == 1
    assert group[0]["owner"] is True
    assert group[0]["auto_share_to_tns"] is True
    assert group[0]["auto_share_to_hermes"] is False

    # try adding a coauthor with no affiliations to the sharing service
    status, data = api(
        "POST",
        f"sharing_service/{id}/coauthor/{super_admin_user.id}",
        token=super_admin_token,
    )
    assert status == 400
    assert "has no affiliation(s), required to be a coauthor" in data["message"]

    # add an affiliation to the user
    status, data = api(
        "PATCH",
        f"internal/profile/{super_admin_user.id}",
        data={"affiliations": ["CIT"]},
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # now add the coauthor
    status, data = api(
        "POST",
        f"sharing_service/{id}/coauthor/{super_admin_user.id}",
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # get the sharing service again, should have the new coauthor
    status, data = api("GET", f"sharing_service/{id}", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["coauthors"]) == 1
    assert data["data"]["coauthors"][0]["user_id"] == super_admin_user.id

    # try adding the viewonly user as an auto_publisher of the sharing service public group, will fail (no affiliation)
    status, data = api(
        "POST",
        f"sharing_service/{id}/group/{public_group.id}/auto_publisher",
        data={"user_ids": [view_only_user.id]},
        token=super_admin_token,
    )
    assert status == 400
    assert (
        "has no affiliation(s), required to be an auto_publisher of" in data["message"]
    )

    # add an affiliation to the user
    status, data = api(
        "PATCH",
        f"internal/profile/{view_only_user.id}",
        data={"affiliations": ["CIT"]},
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # add a second coauthor, appended at the end of the author list
    status, data = api(
        "POST",
        f"sharing_service/{id}/coauthor/{view_only_user.id}",
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api("GET", f"sharing_service/{id}", token=super_admin_token)
    assert status == 200
    coauthors = sorted(data["data"]["coauthors"], key=lambda c: c["order"])
    assert [c["user_id"] for c in coauthors] == [
        super_admin_user.id,
        view_only_user.id,
    ]

    # reordering with anything else than the exact coauthor list should fail
    status, data = api(
        "PATCH",
        f"sharing_service/{id}/coauthor",
        data={"user_ids": [view_only_user.id]},
        token=super_admin_token,
    )
    assert status == 400
    assert "must be exactly the coauthors" in data["message"]

    # reorder the coauthors
    status, data = api(
        "PATCH",
        f"sharing_service/{id}/coauthor",
        data={"user_ids": [view_only_user.id, super_admin_user.id]},
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api("GET", f"sharing_service/{id}", token=super_admin_token)
    assert status == 200
    coauthors = sorted(data["data"]["coauthors"], key=lambda c: c["order"])
    assert [c["user_id"] for c in coauthors] == [
        view_only_user.id,
        super_admin_user.id,
    ]

    # removing a coauthor renumbers the remaining ones
    status, data = api(
        "DELETE",
        f"sharing_service/{id}/coauthor/{view_only_user.id}",
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    status, data = api("GET", f"sharing_service/{id}", token=super_admin_token)
    assert status == 200
    assert len(data["data"]["coauthors"]) == 1
    assert data["data"]["coauthors"][0]["user_id"] == super_admin_user.id
    assert data["data"]["coauthors"][0]["order"] == 0

    # now add the auto_publisher
    status, data = api(
        "POST",
        f"sharing_service/{id}/group/{public_group.id}/auto_publisher",
        data={"user_ids": [view_only_user.id]},
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # get the sharing service again, should have the new auto_publisher
    status, data = api("GET", f"sharing_service/{id}", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["groups"]) == 2
    group = [g for g in data["data"]["groups"] if g["group_id"] == public_group.id]
    assert len(group) == 1
    assert len(group[0]["auto_publishers"]) == 1
    assert group[0]["auto_publishers"][0]["user_id"] == view_only_user.id

    # publish the public source but don't specify the service to publish to (hermes or tns), should fail
    request_data = {
        "obj_id": public_source.id,
        "sharing_service_id": id,
        "publishers": "test publisher string",
        "remarks": "test remark string",
        "archival": False,
    }
    status, data = api(
        "POST",
        f"sharing_service/submission",
        data=request_data,
        token=super_admin_token,
    )
    assert status == 400
    assert (
        "At least one of publish to TNS, Hermes or TROVE must be set to True"
        in data["message"]
    )

    # publish the public source to Hermes and TNS, should fail because hermes token is not set in config
    request_data = {
        "sharing_service_id": id,
        "obj_id": public_source.id,
        "publish_to_hermes": True,
        "publish_to_tns": True,
        "publishers": "test publisher string",
        "remarks": "test remark string",
        "archival": False,
    }
    status, data = api(
        "POST",
        f"sharing_service/submission",
        data=request_data,
        token=super_admin_token,
    )
    assert status == 400
    assert "This instance is not configured to use Hermes" in data["message"]

    # publish the public source to TNS
    request_data = {
        "sharing_service_id": id,
        "obj_id": public_source.id,
        "publish_to_tns": True,
        "publishers": "test publisher string",
        "remarks": "test remark string",
        "archival": False,
    }
    status, data = api(
        "POST",
        f"sharing_service/submission",
        data=request_data,
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # get the submission from the sharing service
    status, data = api(
        "GET",
        f"sharing_service/submission",
        params={"sharing_service_id": id},
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert data["data"]["sharing_service_id"] == id
    submissions = data["data"]["submissions"]
    assert len(submissions) >= 1
    assert submissions[0]["obj_id"] == public_source.id
    assert submissions[0]["custom_publishing_string"] == "test publisher string"
    assert submissions[0]["custom_remarks_string"] == "test remark string"
    assert submissions[0]["archival"] is False
    # TNS status should be pending
    assert "pending" in submissions[0]["tns_status"]
    # Hermes status should be None
    assert submissions[0]["hermes_status"] is None

    # remove the coauthor
    status, data = api(
        "DELETE",
        f"sharing_service/{id}/coauthor/{super_admin_user.id}",
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # remove the auto_publisher
    status, data = api(
        "DELETE",
        f"sharing_service/{id}/group/{public_group.id}/auto_publisher/{view_only_user.id}",
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # get the sharing service again, should have no auto publishers and no coauthors
    status, data = api("GET", f"sharing_service/{id}", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["groups"]) == 2
    group = [g for g in data["data"]["groups"] if g["group_id"] == public_group.id]
    assert len(group) == 1
    assert len(group[0]["auto_publishers"]) == 0
    assert len(data["data"]["coauthors"]) == 0

    # delete the public group
    status, data = api(
        "DELETE",
        f"sharing_service/{id}/group/{public_group.id}",
        token=super_admin_token,
    )
    assert status == 200
    assert data["status"] == "success"

    # try deleting the sharing service group (should fail as we always need at least one owner group)
    status, data = api(
        "DELETE",
        f"sharing_service/{id}/group/{private_group_id}",
        token=super_admin_token,
    )
    assert status == 400
    assert (
        "Cannot delete the only group owning this sharing service, add another group as an owner first."
        in data["message"]
    )

    status, data = api("DELETE", f"sharing_service/{id}", token=super_admin_token)
    assert status == 200
    assert data["status"] == "success"


def test_trove_submission(public_group, super_admin_token, public_source, alfosc):
    status, data = api(
        "PUT",
        "sharing_service",
        data={
            "name": str(uuid.uuid4()),
            "owner_group_ids": [public_group.id],
            "instrument_ids": [alfosc.id],
            "enable_sharing_with_tns": False,
            "enable_sharing_with_trove": True,
            "_trove_altdata": {"username": "user", "password": "password"},
        },
        token=super_admin_token,
    )
    assert status == 200
    sharing_service_id = data["data"]["id"]

    request_data = {
        "sharing_service_id": sharing_service_id,
        "obj_id": public_source.id,
        "publish_to_trove": True,
        "publishers": "test publisher string",
        "archival": False,
    }
    status, data = api(
        "POST", "sharing_service/submission", data=request_data, token=super_admin_token
    )
    assert status == 200

    status, data = api(
        "GET",
        "sharing_service/submission",
        params={"sharing_service_id": sharing_service_id},
        token=super_admin_token,
    )
    assert status == 200
    (submission,) = data["data"]["submissions"]
    assert submission["trove_status"] == "pending"
    assert submission["tns_status"] is None
    assert submission["hermes_status"] is None

    status, data = api(
        "POST", "sharing_service/submission", data=request_data, token=super_admin_token
    )
    assert status == 400
    assert "Submission request for TROVE" in data["message"]

    status, data = api(
        "PUT",
        f"sharing_service/{sharing_service_id}",
        data={"_trove_altdata": {}},
        token=super_admin_token,
    )
    assert status == 200

    status, data = api(
        "POST", "sharing_service/submission", data=request_data, token=super_admin_token
    )
    assert status == 400
    assert "Missing TROVE information" in data["message"]

    status, data = api(
        "DELETE", f"sharing_service/{sharing_service_id}", token=super_admin_token
    )
    assert status == 200


def test_classification_report_names_its_spectrum_and_classification(
    public_group,
    super_admin_token,
    public_source,
    public_source_spectrum,
    public_obj,
    public_taxonomy,
    alfosc,
):
    status, data = api(
        "PUT",
        "sharing_service",
        data={
            "name": str(uuid.uuid4()),
            "owner_group_ids": [public_group.id],
            "instrument_ids": [alfosc.id],
            "tns_bot_name": str(uuid.uuid4()),
            "tns_bot_id": 10,
            "tns_reporting_group_id": 200,
            "_tns_altdata": {"api_key": "test_key"},
        },
        token=super_admin_token,
    )
    assert status == 200
    sharing_service_id = data["data"]["id"]

    # TNS only classifies an object it already has a name for.
    status, data = api(
        "PATCH",
        f"sources/{public_source.id}",
        data={"tns_name": "2026abc"},
        token=super_admin_token,
    )
    assert status == 200

    classification_ids = {}
    for obj in (public_source, public_obj):
        status, data = api(
            "POST",
            "classification",
            data={
                "obj_id": obj.id,
                "classification": "Ia",
                "taxonomy_id": public_taxonomy.id,
                "group_ids": [public_group.id],
            },
            token=super_admin_token,
        )
        assert status == 200, data
        classification_ids[obj.id] = data["data"]["classification_id"]

    request_data = {
        "sharing_service_id": sharing_service_id,
        "obj_id": public_source.id,
        "publish_to_tns": True,
        "tns_report_type": "classification_report",
        "publishers": "test publisher string",
        "archival": False,
    }

    # Another object's classification or spectrum is refused.
    for key, other_id in (
        ("tns_report_classification_id", classification_ids[public_obj.id]),
        ("tns_report_spectrum_id", public_obj.spectra[0].id),
    ):
        status, data = api(
            "POST",
            "sharing_service/submission",
            data={**request_data, key: other_id},
            token=super_admin_token,
        )
        assert status == 400
        assert f"{other_id} is not one of {public_source.id}'s" in data["message"]

    status, data = api(
        "POST",
        "sharing_service/submission",
        data={
            **request_data,
            "tns_report_classification_id": classification_ids[public_source.id],
            "tns_report_spectrum_id": public_source_spectrum.id,
        },
        token=super_admin_token,
    )
    assert status == 200, data

    # An AT report does not check the ids, so it does not store them.
    status, data = api(
        "POST",
        "sharing_service/submission",
        data={
            **request_data,
            "tns_report_type": "at_report",
            "tns_report_classification_id": classification_ids[public_obj.id],
            "tns_report_spectrum_id": 2**31 - 1,
        },
        token=super_admin_token,
    )
    assert status == 200, data

    status, data = api(
        "GET",
        "sharing_service/submission",
        params={"sharing_service_id": sharing_service_id},
        token=super_admin_token,
    )
    assert status == 200
    submissions = {s["tns_report_type"]: s for s in data["data"]["submissions"]}
    assert submissions.keys() == {"classification_report", "at_report"}
    submission = submissions["classification_report"]
    assert (
        submission["tns_report_classification_id"]
        == classification_ids[public_source.id]
    )
    assert submission["tns_report_spectrum_id"] == public_source_spectrum.id
    assert submissions["at_report"]["tns_report_classification_id"] is None
    assert submissions["at_report"]["tns_report_spectrum_id"] is None

    status, data = api(
        "DELETE", f"sharing_service/{sharing_service_id}", token=super_admin_token
    )
    assert status == 200


def _post_tns_sharing_service(group_id, instrument_id, token):
    status, data = api(
        "PUT",
        "sharing_service",
        data={
            "name": str(uuid.uuid4()),
            "owner_group_ids": [group_id],
            "instrument_ids": [instrument_id],
            "tns_bot_name": str(uuid.uuid4()),
            "tns_bot_id": 10,
            "tns_reporting_group_id": 200,
            "_tns_altdata": '{"api_key": "test_key"}',
        },
        token=token,
    )
    assert status == 200
    return data["data"]["id"]


def test_submissions_without_a_service_list_across_services(
    public_group, public_source, super_admin_token, view_only_token, alfosc
):
    service_ids = [
        _post_tns_sharing_service(public_group.id, alfosc.id, super_admin_token)
        for _ in range(2)
    ]
    try:
        for sharing_service_id in service_ids:
            status, data = api(
                "POST",
                "sharing_service/submission",
                data={
                    "sharing_service_id": sharing_service_id,
                    "obj_id": public_source.id,
                    "publish_to_tns": True,
                    "publishers": "test publisher string",
                    "archival": False,
                },
                token=super_admin_token,
            )
            assert status == 200, data

        status, data = api(
            "GET",
            "sharing_service/submission",
            params={"objectID": public_source.id},
            token=view_only_token,
        )
        assert status == 200, data
        assert data["data"]["sharing_service_id"] is None
        submissions = data["data"]["submissions"]
        assert [s["sharing_service_id"] for s in submissions] == service_ids[::-1]

        status, data = api(
            "GET",
            f"sharing_service/submission/{submissions[0]['id']}",
            token=view_only_token,
        )
        assert status == 200, data
        assert data["data"]["sharing_service_id"] == service_ids[1]
    finally:
        for sharing_service_id in service_ids:
            api(
                "DELETE",
                f"sharing_service/{sharing_service_id}",
                token=super_admin_token,
            )


@pytest.fixture(
    params=[("Roman-J173623.87+730118.9", "ROMAN", ["f087", "f106", "f184"])]
)
def space_report(
    request,
    public_group,
    super_admin_token,
    super_admin_user,
    upload_data_token,
    monkeypatch,
):
    """Build the TNS report on a source holding the given photometry, of Roman
    unless parametrized."""

    def no_network(*args, **kwargs):
        raise AssertionError("nothing may be sent to TNS")

    monkeypatch.setattr("requests.post", no_network)
    obj_id, instrument_name, filters = request.param
    group_id, user_id = public_group.id, super_admin_user.id
    instrument = InstrumentFactory(name=instrument_name, filters=filters)
    instrument_id = instrument.id
    service_id = _post_tns_sharing_service(group_id, instrument_id, super_admin_token)
    status, data = api(
        "POST",
        "sources",
        data={
            "id": obj_id,
            "ra": 264.099458,
            "dec": 73.021917,
            "group_ids": [group_id],
        },
        token=upload_data_token,
    )
    assert status == 200, data

    def report(photometry, **request):
        for points in photometry:
            status, data = api(
                "POST",
                "photometry",
                data={
                    "obj_id": obj_id,
                    "instrument_id": instrument_id,
                    "magsys": "ab",
                    "group_ids": [group_id],
                    **points,
                },
                token=upload_data_token,
            )
            assert status == 200, data
        session = DBSession()
        service = session.get(SharingService, service_id)
        assert service.testing
        submission = SharingServiceSubmission(
            sharing_service_id=service_id,
            obj_id=obj_id,
            user_id=user_id,
            publish_to_tns=True,
            tns_status="processing",
            **request,
        )
        session.add(submission)
        session.commit()
        _, phot, stream_ids = get_publishable_source_and_photometry(
            session,
            session.get(User, user_id),
            service_id,
            obj_id,
            None,
            None,
            {},
            False,
        )
        submit_to_tns(
            submission, service, phot, {}, stream_ids, "A. Person", "", None, session
        )
        payload = submission.tns_payload
        return submission.tns_status, payload and json.loads(payload)["at_report"]["0"]

    yield report

    api("DELETE", f"sharing_service/{service_id}", token=super_admin_token)
    DBSession().execute(sa.delete(Obj).where(Obj.id == obj_id))
    DBSession().commit()
    InstrumentFactory.teardown(instrument)


# Changes in flux (uJy) since earlier images: a dip, noise, a rise, a faint point.
ROMAN_CHANGES = {
    "mjd": [61316.97, 61330.64, 61342.62, 61350.21, 61380.85, 61396.69],
    "filter": ["f184", "f106", "f184", "f184", "f087", "f184"],
    "flux": [-0.25, 0.10, 0.4786, 0.9872, 2.0094, 0.03],
    "fluxerr": [0.025, 0.08, 0.0487, 0.0595, 0.0408, 0.03],
    "zp": 23.9,
}


def test_roman_source_reports_to_tns(space_report):
    """A Roman report carries TNS's own ids, and the last limit before the rise."""
    limits = {
        "mjd": [61320.1, 61327.3],
        "filter": ["f106", "f106"],
        "mag": [None, None],
        "magerr": [None, None],
        "limiting_mag": [26.1, 25.6],
    }
    status, report = space_report([limits, ROMAN_CHANGES])
    assert status == "Testing mode, not submitted"
    assert report["internal_name"] == "Roman-J173623.87+730118.9"
    assert report["discovery_data_source_id"] == 228
    assert report["discovery_datetime"].startswith("2026-10-29 14:5")

    first, last = report["photometry"]["photometry_group"].values()
    assert first["obsdate"] == pytest.approx(2461343.12, abs=1e-4)
    assert first["flux"] == pytest.approx(24.7, abs=1e-3)
    assert (first["instrument_value"], first["filter_value"]) == (312, 185)
    assert last["obsdate"] == pytest.approx(2461381.35, abs=1e-4)
    assert last["flux"] == pytest.approx(23.142, abs=1e-3)
    assert (last["instrument_value"], last["filter_value"]) == (312, 181)

    limit = report["non_detection"]
    assert limit["obsdate"] == pytest.approx(2461327.8, abs=1e-4)
    assert limit["limiting_flux"] == pytest.approx(25.6)
    assert (limit["instrument_value"], limit["filter_value"]) == (312, 182)


def test_roman_changes_alone_need_an_archival_report(space_report):
    """Measured fluxes below five sigma, negative ones included, are not limits."""
    status, report = space_report([ROMAN_CHANGES])
    assert "at least one non-detection" in status
    assert report is None

    status, report = space_report(
        [], archival=True, archival_comment="No change in earlier Roman images"
    )
    assert status == "Testing mode, not submitted"
    assert report["non_detection"] == {
        "archiveid": "0",
        "archival_remarks": "No change in earlier Roman images",
    }
    first, last = report["photometry"]["photometry_group"].values()
    assert first["obsdate"] == pytest.approx(2461343.12, abs=1e-4)
    assert last["obsdate"] == pytest.approx(2461381.35, abs=1e-4)


@pytest.mark.parametrize(
    "space_report",
    [("JWST-J100027.62+022038.1", "JWST_NIRCAM", ["f090w", "f150w"])],
    indirect=True,
)
def test_jwst_source_reports_to_tns(space_report):
    """The reporting group is the data source, and a filter that TNS lacks is Other,
    with its name in the comments."""
    photometry = {
        "mjd": [60303.52, 60303.61],
        "filter": ["f150w", "f090w"],
        "flux": [0.2252, 0.1215],
        "fluxerr": [0.0051, 0.0051],
        "zp": 23.9,
    }
    status, report = space_report(
        [photometry], archival=True, archival_comment="Absent in earlier JWST images"
    )
    assert status == "Testing mode, not submitted"
    assert report["internal_name"] == "JWST-J100027.62+022038.1"
    assert report["discovery_data_source_id"] == report["reporting_group_id"] == 200
    first, last = report["photometry"]["photometry_group"].values()
    assert first["flux"] == pytest.approx(25.519, abs=1e-3)
    assert (first["instrument_value"], first["filter_value"]) == (185, 103)
    assert (last["instrument_value"], last["filter_value"]) == (185, 0)
    assert last["comments"] == "filter=F090W"
    assert "comments" not in first


def _update_spectra(obj_id, data, token):
    for spectrum_id in DBSession().scalars(
        sa.select(Spectrum.id).where(Spectrum.obj_id == obj_id)
    ):
        status, _ = api("PUT", f"spectrum/{spectrum_id}", data=data, token=token)
        assert status == 200


@pytest.fixture()
def tns_classification_service(
    public_group, public_source, super_admin_token, user, alfosc
):
    """A TNS sharing service whose group reports `user`'s classifications."""
    sharing_service_id = _post_tns_sharing_service(
        public_group.id, alfosc.id, super_admin_token
    )
    status, _ = api(
        "PUT",
        f"sharing_service/{sharing_service_id}/group/{public_group.id}",
        data={"auto_share_classifications_to_tns": True},
        token=super_admin_token,
    )
    assert status == 200
    status, _ = api(
        "PATCH",
        f"internal/profile/{user.id}",
        data={"affiliations": ["CIT"]},
        token=super_admin_token,
    )
    assert status == 200
    status, _ = api(
        "POST",
        f"sharing_service/{sharing_service_id}/group/{public_group.id}/auto_publisher",
        data={"user_ids": [user.id]},
        token=super_admin_token,
    )
    assert status == 200
    _update_spectra(
        public_source.id,
        {
            "pi": [user.id],
            "observed_by": [user.id],
            "reduced_by": [user.id],
            "auto_report_to_tns": True,
        },
        super_admin_token,
    )
    yield sharing_service_id
    api("DELETE", f"sharing_service/{sharing_service_id}", token=super_admin_token)


def _update_obj(obj_id, data, token):
    status, _ = api("PATCH", f"sources/{obj_id}", data=data, token=token)
    assert status == 200


def _classify(obj_id, taxonomy_id, group_id, token, ml=False, classification="Ia"):
    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": obj_id,
            "classification": classification,
            "taxonomy_id": taxonomy_id,
            "probability": 1.0,
            "ml": ml,
            "group_ids": [group_id],
        },
        token=token,
    )
    assert status == 200
    return data["data"]["classification_id"]


def _submissions(sharing_service_id, token):
    status, data = api(
        "GET",
        "sharing_service/submission",
        params={"sharing_service_id": sharing_service_id},
        token=token,
    )
    assert status == 200
    return data["data"]["submissions"]


def test_a_human_classification_queues_a_tns_classification_report(
    tns_classification_service,
    public_source,
    public_group,
    public_taxonomy,
    classification_token,
    super_admin_token,
    user,
):
    _update_obj(public_source.id, {"tns_name": "2026abc"}, super_admin_token)
    _classify(
        public_source.id, public_taxonomy.id, public_group.id, classification_token
    )

    (submission,) = _submissions(tns_classification_service, super_admin_token)
    assert submission["obj_id"] == public_source.id
    assert submission["user_id"] == user.id
    assert submission["auto_submission"] is True
    assert submission["tns_report_type"] == "classification_report"
    assert submission["tns_status"] == "pending"


def test_a_spectrum_not_opted_in_is_listed_as_needing_a_manual_report(
    tns_classification_service,
    public_source,
    public_group,
    public_taxonomy,
    classification_token,
    super_admin_token,
):
    _update_obj(public_source.id, {"tns_name": "2026abc"}, super_admin_token)
    _update_spectra(public_source.id, {"auto_report_to_tns": False}, super_admin_token)
    _classify(
        public_source.id, public_taxonomy.id, public_group.id, classification_token
    )

    assert _submissions(tns_classification_service, super_admin_token) == []
    status, data = api(
        "GET", "sharing_service/tns_classifications", token=super_admin_token
    )
    assert status == 200
    (row,) = [
        r for r in data["data"]["not_reported"] if r["obj_id"] == public_source.id
    ]
    assert row["reason_code"] == "manual"
    assert row["reason"] == "Manual report needed: spectrum not opted in"


def test_a_sent_tns_classification_report_is_listed_as_reported(
    tns_classification_service,
    public_source,
    public_group,
    public_taxonomy,
    classification_token,
    super_admin_token,
):
    _update_obj(public_source.id, {"tns_name": "2026abc"}, super_admin_token)
    _classify(
        public_source.id, public_taxonomy.id, public_group.id, classification_token
    )
    (sent,) = _submissions(tns_classification_service, super_admin_token)
    report = {"classifier": "A. Classifier", "objtypeid": 3, "redshift": 0.05}
    DBSession().execute(
        sa.update(SharingServiceSubmission)
        .where(SharingServiceSubmission.id == sent["id"])
        .values(
            tns_status="complete",
            tns_payload=json.dumps({"classification_report": {"0": report}}),
        )
    )
    DBSession().commit()

    status, data = api(
        "GET", "sharing_service/tns_classifications", token=super_admin_token
    )
    assert status == 200
    (row,) = [r for r in data["data"]["reported"] if r["id"] == sent["id"]]
    assert row["redshift"] == 0.05
    assert row["authors"] == "A. Classifier"


def test_an_ml_classification_queues_no_tns_report(
    tns_classification_service,
    public_source,
    public_group,
    public_taxonomy,
    classification_token,
    super_admin_token,
):
    _update_obj(public_source.id, {"tns_name": "2026abc"}, super_admin_token)
    _classify(
        public_source.id,
        public_taxonomy.id,
        public_group.id,
        classification_token,
        ml=True,
    )
    assert _submissions(tns_classification_service, super_admin_token) == []

    # the same classification by a human is reported
    _classify(
        public_source.id, public_taxonomy.id, public_group.id, classification_token
    )
    assert len(_submissions(tns_classification_service, super_admin_token)) == 1


def test_a_class_tns_does_not_know_queues_no_tns_report(
    tns_classification_service,
    public_source,
    public_group,
    public_taxonomy,
    classification_token,
    super_admin_token,
):
    _update_obj(public_source.id, {"tns_name": "2026abc"}, super_admin_token)
    # RRab has no TNS object type, so the queue could only fail the report
    _classify(
        public_source.id,
        public_taxonomy.id,
        public_group.id,
        classification_token,
        classification="RRab",
    )
    assert _submissions(tns_classification_service, super_admin_token) == []

    _classify(
        public_source.id, public_taxonomy.id, public_group.id, classification_token
    )
    assert len(_submissions(tns_classification_service, super_admin_token)) == 1


def test_a_withheld_object_queues_no_tns_report(
    tns_classification_service,
    public_source,
    public_group,
    public_taxonomy,
    classification_token,
    super_admin_token,
):
    _update_obj(
        public_source.id,
        {"tns_name": "2026abc", "withhold_from_tns": True},
        super_admin_token,
    )
    _classify(
        public_source.id, public_taxonomy.id, public_group.id, classification_token
    )
    assert _submissions(tns_classification_service, super_admin_token) == []

    _update_obj(public_source.id, {"withhold_from_tns": False}, super_admin_token)
    _classify(
        public_source.id, public_taxonomy.id, public_group.id, classification_token
    )
    assert len(_submissions(tns_classification_service, super_admin_token)) == 1


def test_a_manual_tns_submission_of_a_withheld_object_is_refused(
    tns_classification_service, public_source, super_admin_token
):
    _update_obj(public_source.id, {"withhold_from_tns": True}, super_admin_token)
    status, data = api(
        "POST",
        "sharing_service/submission",
        data={
            "sharing_service_id": tns_classification_service,
            "obj_id": public_source.id,
            "publish_to_tns": True,
            "publishers": "test publisher string",
            "archival": False,
        },
        token=super_admin_token,
    )
    assert status == 400
    assert "withheld from TNS" in data["message"]


def test_a_group_put_can_set_only_the_classification_flag(
    public_group, super_admin_token, alfosc
):
    sharing_service_id = _post_tns_sharing_service(
        public_group.id, alfosc.id, super_admin_token
    )
    status, data = api(
        "PUT",
        f"sharing_service/{sharing_service_id}/group/{public_group.id}",
        data={"auto_share_classifications_to_tns": True},
        token=super_admin_token,
    )
    assert status == 200

    status, data = api(
        "GET", f"sharing_service/{sharing_service_id}", token=super_admin_token
    )
    assert status == 200
    (group,) = [g for g in data["data"]["groups"] if g["group_id"] == public_group.id]
    assert group["auto_share_classifications_to_tns"] is True
    assert group["auto_share_to_tns"] is False

    status, data = api(
        "DELETE", f"sharing_service/{sharing_service_id}", token=super_admin_token
    )
    assert status == 200


def test_a_child_class_repoints_the_pending_tns_classification_report(
    tns_classification_service,
    public_source,
    public_group,
    public_taxonomy,
    classification_token,
    super_admin_token,
):
    _update_obj(public_source.id, {"tns_name": "2026abc"}, super_admin_token)
    # MultipleClassificationsForm posts the parent class first
    _classify(
        public_source.id,
        public_taxonomy.id,
        public_group.id,
        classification_token,
        classification="Supernova",
    )
    child_id = _classify(
        public_source.id, public_taxonomy.id, public_group.id, classification_token
    )

    (submission,) = _submissions(tns_classification_service, super_admin_token)
    assert submission["tns_status"] == "pending"
    assert submission["tns_report_classification_id"] == child_id


def test_a_manual_tns_report_replaces_one_waiting_for_its_delay(
    tns_classification_service,
    public_source,
    public_group,
    public_taxonomy,
    classification_token,
    super_admin_token,
):
    status, _ = api(
        "PUT",
        f"sharing_service/{tns_classification_service}/group/{public_group.id}",
        data={"auto_share_classifications_delay_hours": 48},
        token=super_admin_token,
    )
    assert status == 200
    _update_obj(public_source.id, {"tns_name": "2026abc"}, super_admin_token)
    _classify(
        public_source.id, public_taxonomy.id, public_group.id, classification_token
    )
    (automatic,) = _submissions(tns_classification_service, super_admin_token)
    assert automatic["tns_status"] == "pending"

    request_data = {
        "sharing_service_id": tns_classification_service,
        "obj_id": public_source.id,
        "publish_to_tns": True,
        "tns_report_type": "classification_report",
        "publishers": "test publisher string",
        "archival": False,
    }
    status, data = api(
        "POST", "sharing_service/submission", data=request_data, token=super_admin_token
    )
    assert status == 200, data

    manual, replaced = _submissions(tns_classification_service, super_admin_token)
    assert manual["auto_submission"] is False
    assert manual["tns_status"] == "pending"
    assert replaced["id"] == automatic["id"]
    assert replaced["tns_status"] == "Error: replaced by a manual submission"

    status, data = api(
        "POST", "sharing_service/submission", data=request_data, token=super_admin_token
    )
    assert status == 400
    assert "already exists and is: pending" in data["message"]


def test_a_reclassification_after_a_sent_tns_report_files_another(
    tns_classification_service,
    public_source,
    public_group,
    public_taxonomy,
    classification_token,
    super_admin_token,
):
    _update_obj(public_source.id, {"tns_name": "2026abc"}, super_admin_token)
    _classify(
        public_source.id,
        public_taxonomy.id,
        public_group.id,
        classification_token,
        classification="Supernova",
    )
    (sent,) = _submissions(tns_classification_service, super_admin_token)
    DBSession().execute(
        sa.update(SharingServiceSubmission)
        .where(SharingServiceSubmission.id == sent["id"])
        .values(tns_status="complete")
    )
    DBSession().commit()

    # the same TNS type again files nothing
    _classify(
        public_source.id,
        public_taxonomy.id,
        public_group.id,
        classification_token,
        classification="Supernova",
    )
    assert len(_submissions(tns_classification_service, super_admin_token)) == 1

    ia_id = _classify(
        public_source.id, public_taxonomy.id, public_group.id, classification_token
    )
    submissions = _submissions(tns_classification_service, super_admin_token)
    (new,) = [s for s in submissions if s["tns_status"] == "pending"]
    assert new["tns_report_classification_id"] == ia_id


@pytest.mark.parametrize(
    "person_class, reports_person", [("Ia", True), ("Supernova", False)]
)
def test_a_bot_reports_the_classification_of_a_person_it_agrees_with(
    person_class,
    reports_person,
    tns_classification_service,
    public_source,
    public_group,
    public_taxonomy,
    classification_token,
    super_admin_token,
    user,
):
    bot = UserFactory(
        groups=[public_group],
        roles=[DBSession().scalar(sa.select(Role).where(Role.id == "Full user"))],
        affiliations=["CIT"],
        is_bot=True,
    )
    bot_id = bot.id
    bot_token = create_token(ACLs=["Classify"], user_id=bot_id, name=str(uuid.uuid4()))
    try:
        group_url = (
            f"sharing_service/{tns_classification_service}/group/{public_group.id}"
        )
        status, data = api(
            "PUT",
            group_url,
            data={"auto_sharing_allow_bots": True},
            token=super_admin_token,
        )
        assert status == 200, data
        status, data = api(
            "POST",
            f"{group_url}/auto_publisher",
            data={"user_ids": [bot_id]},
            token=super_admin_token,
        )
        assert status == 200, data
        _update_obj(public_source.id, {"tns_name": "2026abc"}, super_admin_token)

        _update_spectra(
            public_source.id, {"auto_report_to_tns": False}, super_admin_token
        )
        person_id = _classify(
            public_source.id,
            public_taxonomy.id,
            public_group.id,
            classification_token,
            classification=person_class,
        )
        assert _submissions(tns_classification_service, super_admin_token) == []
        _update_spectra(
            public_source.id, {"auto_report_to_tns": True}, super_admin_token
        )
        classification_id = _classify(
            public_source.id, public_taxonomy.id, public_group.id, bot_token
        )

        (submission,) = _submissions(tns_classification_service, super_admin_token)
        assert submission["user_id"] == (user.id if reports_person else bot_id)
        assert submission["tns_report_classification_id"] == (
            person_id if reports_person else classification_id
        )
    finally:
        api(
            "DELETE",
            f"sharing_service/{tns_classification_service}",
            token=super_admin_token,
        )
        delete_token(bot_token)
        UserFactory.teardown(bot_id)
