import datetime
import time
import uuid

import numpy.testing as npt
from tdtax import __version__, taxonomy

from skyportal.tests import api, assert_api

from ....utils.naive_datetime import utcnow_naive


def test_candidate_list(view_only_token, public_candidate):
    status, data = api("GET", "candidates", token=view_only_token)
    assert status == 200
    assert data["status"] == "success"


def test_candidate_existence(view_only_token, public_candidate):
    status, _ = api("HEAD", f"candidates/{public_candidate.id}", token=view_only_token)
    assert status == 200

    status, _ = api(
        "HEAD", f"candidates/{public_candidate.id[:-1]}", token=view_only_token
    )
    assert status == 404


def test_token_user_retrieving_candidate(view_only_token, public_candidate):
    status, data = api(
        "GET", f"candidates/{public_candidate.id}", token=view_only_token
    )
    assert status == 200
    assert data["status"] == "success"
    assert all(k in data["data"] for k in ["ra", "dec", "redshift", "dm"])
    assert "photometry" not in data["data"]


def test_token_user_retrieving_candidate_with_phot(view_only_token, public_candidate):
    status, data = api(
        "GET",
        f"candidates/{public_candidate.id}?includePhotometry=true",
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert all(k in data["data"] for k in ["ra", "dec", "redshift", "dm", "photometry"])


def test_token_user_retrieving_candidate_with_spec(view_only_token, public_candidate):
    status, data = api(
        "GET",
        f"candidates/{public_candidate.id}?includeSpectra=true",
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"
    assert all(k in data["data"] for k in ["ra", "dec", "redshift", "dm", "spectra"])


def test_token_user_post_delete_new_candidate(
    upload_data_token,
    view_only_token,
    public_filter,
):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api("GET", f"candidates/{obj_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["id"] == obj_id
    npt.assert_almost_equal(data["data"]["ra"], 234.22)
    redshift_history = data["data"]["redshift_history"]
    assert redshift_history is not None
    assert redshift_history[-1]["value"] == 3

    status, data = api(
        "DELETE",
        f"candidates/{obj_id}/{public_filter.id}",
        token=upload_data_token,
    )
    assert status == 200


def test_token_user_post_candidate_numeric_id(
    upload_data_token,
    view_only_token,
    public_filter,
):
    # Survey ids (e.g. LSST diaObject) arrive as JSON numbers, but Obj.id is a
    # string column: without coercion Postgres rejects the varchar = bigint
    # comparison and the post 500s.
    obj_id = 170591539488620622
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api("GET", f"candidates/{obj_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["id"] == str(obj_id)


def test_candidate_autosave_group_ids(
    upload_data_token_two_groups, public_filter, public_group, public_group2
):
    """autosaveGroupIds is a comma-separated list; it used to be handed to
    post_source_async as a raw string, whose per-element int() then ran on
    single characters."""
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200

    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id}",
            "autosave": "true",
            "autosaveGroupIds": f"{public_group.id},{public_group2.id}",
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200

    status, data = api("GET", f"sources/{obj_id}", token=upload_data_token_two_groups)
    assert status == 200
    saved_group_ids = {g["id"] for g in data["data"]["groups"]}
    assert {public_group.id, public_group2.id}.issubset(saved_group_ids)


def test_candidate_name_only_search(
    upload_data_token,
    view_only_token,
    public_filter,
):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200

    # nameOnly autocomplete (toolbar quick-search): any part of the obj_id
    # returns the candidate's obj_id.
    status, data = api(
        "GET",
        f"candidates?objID={obj_id[4:]}&nameOnly=true&numPerPage=25",
        token=view_only_token,
    )
    assert status == 200
    assert obj_id in [c["id"] for c in data["data"]["candidates"]]

    # a non-matching name does not return it
    status, data = api(
        "GET",
        "candidates?objID=zzz-no-such-candidate&nameOnly=true",
        token=view_only_token,
    )
    assert status == 200
    assert obj_id not in [c["id"] for c in data["data"]["candidates"]]


def test_cannot_add_candidate_without_filter_id(upload_data_token):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 400


def test_cannot_add_candidate_without_passed_at(upload_data_token, public_filter):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
        },
        token=upload_data_token,
    )
    assert status == 400


def test_token_user_post_two_candidates_same_obj_filter(
    upload_data_token, view_only_token, public_filter
):
    obj_id = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api("GET", f"candidates/{obj_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["id"] == obj_id
    npt.assert_almost_equal(data["data"]["ra"], 234.22)

    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200


def test_token_user_repost_same_obj_filter_passed_at_is_idempotent(
    upload_data_token, view_only_token, public_filter
):
    obj_id = str(uuid.uuid4())
    passed_at = str(utcnow_naive())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": passed_at,
        },
        token=upload_data_token,
    )
    assert status == 200
    first_ids = data["data"]["ids"]

    status, data = api("GET", f"candidates/{obj_id}", token=view_only_token)
    assert status == 200
    assert data["data"]["id"] == obj_id
    npt.assert_almost_equal(data["data"]["ra"], 234.22)

    # Re-posting the same obj/filter/passed_at reuses the existing row instead of
    # 400-ing on the unique index; it returns the same candidate id.
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": passed_at,
        },
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["ids"] == first_ids


def test_repost_candidate_reuses_duplicate_and_adds_new_filter(
    upload_data_token_two_groups, public_filter, public_filter2
):
    obj_id = str(uuid.uuid4())
    passed_at = str(utcnow_naive())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "filter_ids": [public_filter.id],
            "passed_at": passed_at,
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    first_ids = data["data"]["ids"]
    assert len(first_ids) == 1

    # public_filter is a duplicate (reused), public_filter2 is genuinely new: a
    # duplicate on one filter must not drop the new candidate for the other.
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "filter_ids": [public_filter.id, public_filter2.id],
            "passed_at": passed_at,
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    ids = data["data"]["ids"]
    assert len(ids) == 2
    assert first_ids[0] in ids


def test_candidate_list_sorting_basic(
    annotation_token, view_only_token, public_candidate, public_candidate2
):
    origin = str(uuid.uuid4())
    status, data = api(
        "POST",
        f"sources/{public_candidate.id}/annotations",
        data={
            "origin": origin,
            "data": {"numeric_field": 1},
        },
        token=annotation_token,
    )
    assert status == 200

    status, data = api(
        "POST",
        f"sources/{public_candidate2.id}/annotations",
        data={
            "origin": origin,
            "data": {"numeric_field": 2},
        },
        token=annotation_token,
    )
    assert status == 200

    # Sort by the numeric field so that public_candidate is returned first,
    # instead of by last_detected_at (which would put public_candidate2 first)
    status, data = api(
        "GET",
        "candidates",
        params={
            "sortByAnnotationOrigin": f"{origin}",
            "sortByAnnotationKey": "numeric_field",
        },
        token=view_only_token,
    )
    assert status == 200
    assert data["data"]["candidates"][0]["id"] == public_candidate.id
    assert data["data"]["candidates"][1]["id"] == public_candidate2.id


def test_candidate_list_sorting_different_origins(
    annotation_token, view_only_token, public_candidate, public_candidate2
):
    origin = str(uuid.uuid4())
    origin2 = str(uuid.uuid4())
    status, data = api(
        "POST",
        f"sources/{public_candidate.id}/annotations",
        data={
            "origin": origin,
            "data": {"numeric_field": 1},
        },
        token=annotation_token,
    )
    assert_api(status, data)

    status, data = api(
        "POST",
        f"sources/{public_candidate2.id}/annotations",
        data={
            "origin": origin2,
            "data": {"numeric_field": 2},
        },
        token=annotation_token,
    )
    assert_api(status, data)
    assert status == 200

    # If just sorting on numeric_field, public_candidate should be returned first
    # but since we specify origin2 (which is not the origin for the
    # public_candidate annotation) public_candidate2 is returned first
    status, data = api(
        "GET",
        "candidates",
        params={
            "sortByAnnotationOrigin": f"{origin2}",
            "sortByAnnotationKey": "numeric_field",
        },
        token=view_only_token,
    )
    assert_api(status, data)
    assert status == 200
    assert data["data"]["candidates"][0]["id"] == public_candidate2.id
    assert data["data"]["candidates"][1]["id"] == public_candidate.id


def test_candidate_list_sorting_hidden_group(
    annotation_token_two_groups,
    view_only_token,
    public_candidate_two_groups,
    public_candidate2,
    public_group2,
):
    # Post an annotation that belongs only to public_group2 (not allowed for view_only_token)
    status, data = api(
        "POST",
        f"sources/{public_candidate_two_groups.id}/annotations",
        data={
            "origin": f"{public_group2.id}",
            "data": {"numeric_field": 1},
            "group_ids": [public_group2.id],
        },
        token=annotation_token_two_groups,
    )
    assert status == 200

    # This one belongs to both public groups and is thus visible
    status, data = api(
        "POST",
        f"sources/{public_candidate2.id}/annotations",
        data={
            "origin": f"{public_group2.id}",
            "data": {"numeric_field": 2},
        },
        token=annotation_token_two_groups,
    )
    assert status == 200

    status, data = api(
        "GET",
        "candidates",
        params={
            "sortByAnnotationOrigin": f"{public_group2.id}",
            "sortByAnnotationKey": "numeric_field",
        },
        token=view_only_token,
    )
    assert status == 200
    candidates = data["data"]["candidates"]
    assert candidates[0]["id"] == public_candidate2.id
    assert all(
        c["annotations"] == []
        for c in candidates
        if c["id"] == public_candidate_two_groups.id
    )


def test_candidate_list_sorting_null_value(
    annotation_token, view_only_token, public_candidate, public_candidate2
):
    origin = str(uuid.uuid4())
    status, data = api(
        "POST",
        f"sources/{public_candidate.id}/annotations",
        data={
            "origin": origin,
            "data": {"numeric_field": 1},
        },
        token=annotation_token,
    )
    assert status == 200

    status, data = api(
        "POST",
        f"sources/{public_candidate2.id}/annotations",
        data={
            "origin": origin,
            "data": {"some_other_field": 2},
        },
        token=annotation_token,
    )
    assert status == 200

    # The second candidate does not have "numeric_field" in the annotations, and
    # should thus show up after the first candidate, even though it was posted
    # latest
    status, data = api(
        "GET",
        "candidates",
        params={
            "sortByAnnotationOrigin": f"{origin}",
            "sortByAnnotationKey": "numeric_field",
        },
        token=view_only_token,
    )

    assert status == 200
    assert data["data"]["candidates"][0]["id"] == public_candidate.id
    assert data["data"]["candidates"][1]["id"] == public_candidate2.id


def test_candidate_list_filtering_numeric(
    annotation_token, view_only_token, public_candidate, public_candidate2
):
    origin = str(uuid.uuid4())
    status, data = api(
        "POST",
        f"sources/{public_candidate.id}/annotations",
        data={
            "origin": origin,
            "data": {"numeric_field": 1},
        },
        token=annotation_token,
    )
    assert status == 200

    status, data = api(
        "POST",
        f"sources/{public_candidate2.id}/annotations",
        data={
            "origin": origin,
            "data": {"numeric_field": 2},
        },
        token=annotation_token,
    )
    assert status == 200

    # Filter by the numeric field with max value 1.5 so that only public_candidate
    # is returned
    status, data = api(
        "GET",
        "candidates",
        params={
            "annotationFilterList": f'{{"origin":"{origin}","key":"numeric_field","min":0,"max":1.5}}',
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == public_candidate.id


def test_candidate_list_filtering_boolean(
    annotation_token, view_only_token, public_candidate, public_candidate2
):
    origin = str(uuid.uuid4())
    status, data = api(
        "POST",
        f"sources/{public_candidate.id}/annotations",
        data={
            "origin": origin,
            "data": {"bool_field": True},
        },
        token=annotation_token,
    )
    assert status == 200

    status, data = api(
        "POST",
        f"sources/{public_candidate2.id}/annotations",
        data={
            "origin": origin,
            "data": {"bool_field": False},
        },
        token=annotation_token,
    )
    assert status == 200

    # Filter by the numeric field with value == true so that only public_candidate
    # is returned
    status, data = api(
        "GET",
        "candidates",
        params={
            "annotationFilterList": f'{{"origin": "{origin}", "key": "bool_field", "value": "true"}}',
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == public_candidate.id


def test_candidate_list_filtering_string(
    annotation_token, view_only_token, public_candidate, public_candidate2
):
    origin = str(uuid.uuid4())
    status, data = api(
        "POST",
        f"sources/{public_candidate.id}/annotations",
        data={
            "origin": origin,
            "data": {"string_field": "a"},
        },
        token=annotation_token,
    )
    assert status == 200

    status, data = api(
        "POST",
        f"sources/{public_candidate2.id}/annotations",
        data={
            "origin": origin,
            "data": {"string_field": "b"},
        },
        token=annotation_token,
    )
    assert status == 200

    # Filter by the numeric field with value == "a" so that only public_candidate
    # is returned
    status, data = api(
        "GET",
        "candidates",
        params={
            "annotationFilterList": f'{{"origin": "{origin}", "key": "string_field", "value": "a"}}',
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == public_candidate.id


def test_candidate_list_classifications(
    upload_data_token,
    taxonomy_token,
    classification_token,
    view_only_token,
    public_filter,
    public_group,
):
    # Post a candidate with a classification, and one without
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200

    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id1},
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "taxonomy",
        data={
            "name": "test taxonomy" + str(uuid.uuid4()),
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

    # Filter for candidates with classification 'Algol' - should only get obj_id1 back
    status, data = api(
        "GET",
        "candidates",
        params={"classifications": "Algol", "groupIDs": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == obj_id1


def test_candidate_list_redshift_range(
    upload_data_token, view_only_token, public_filter, public_group
):
    # Post candidates with different redshifts
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 0,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 1,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200

    # Filter for candidates redshift between 0 and 0.5 - should only get obj_id1 back
    status, data = api(
        "GET",
        "candidates",
        params={
            "minRedshift": "0",
            "maxRedshift": "0.5",
            "groupIDs": f"{public_group.id}",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == obj_id1


def test_exclude_by_outdated_annotations(
    annotation_token, view_only_token, public_group, public_candidate, public_candidate2
):
    status, data = api(
        "GET",
        "candidates",
        params={"groupIDs": f"{public_group.id}"},
        token=view_only_token,
    )

    assert status == 200
    num_candidates = len(data["data"]["candidates"])

    origin = str(uuid.uuid4())
    t0 = utcnow_naive()  # recall when it was created
    time_offset = (utcnow_naive() - datetime.datetime.now()) / datetime.timedelta(
        hours=1
    )
    t0 += datetime.timedelta(
        hours=time_offset
    )  # adjust for time zone of PC running the tests
    t0 += datetime.timedelta(seconds=60)  # give some extra time

    # add an annotation from this origin
    status, data = api(
        "POST",
        f"sources/{public_candidate.id}/annotations",
        data={"origin": origin, "data": {"value1": 1}},
        token=annotation_token,
    )
    assert status == 200


def test_candidate_list_saved_to_all_selected_groups(
    upload_data_token_two_groups,
    view_only_token_two_groups,
    public_filter,
    public_group,
    public_group2,
):
    # Post three candidates for the same filter
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    obj_id3 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id3,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200

    # Save the two candidates as sources
    # obj_id1 is saved to both public groups
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id1, "group_ids": [public_group.id, public_group2.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1
    # obj_id2 is saved to only public_group
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id2, "group_ids": [public_group.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # Now get candidates saved to both public_group and public_group2
    # Should not get obj_id3 back since it was not saved
    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id},{public_group2.id}",
            "savedStatus": "savedToAllSelected",
        },
        token=view_only_token_two_groups,
    )
    assert status == 200
    # Should only get obj_id1 back
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == obj_id1


def test_candidate_list_saved_groups(
    upload_data_token_two_groups,
    view_only_token_two_groups,
    public_filter,
    public_group,
    public_group2,
):
    """Each candidate on a page carries only its own active saved groups."""
    start = str(utcnow_naive())
    saved_to = {
        str(uuid.uuid4()): {public_group.id, public_group2.id},
        str(uuid.uuid4()): {public_group.id},
        str(uuid.uuid4()): set(),
    }
    for obj_id, group_ids in saved_to.items():
        status, data = api(
            "POST",
            "candidates",
            data={
                "id": obj_id,
                "ra": 234.22,
                "dec": -22.33,
                "filter_ids": [public_filter.id],
                "passed_at": str(utcnow_naive()),
            },
            token=upload_data_token_two_groups,
        )
        assert status == 200, data
        if group_ids:
            status, data = api(
                "POST",
                "sources",
                data={"id": obj_id, "group_ids": list(group_ids)},
                token=upload_data_token_two_groups,
            )
            assert status == 200, data

    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id},{public_group2.id}",
            "startDate": start,
            "numPerPage": 100,
        },
        token=view_only_token_two_groups,
    )
    assert status == 200, data
    candidates = {c["id"]: c for c in data["data"]["candidates"]}
    for obj_id, group_ids in saved_to.items():
        assert candidates[obj_id]["is_source"] is bool(group_ids)
        if group_ids:
            assert {g["id"] for g in candidates[obj_id]["saved_groups"]} == group_ids
        else:
            assert "saved_groups" not in candidates[obj_id]


def test_candidate_list_saved_to_any_selected_groups(
    upload_data_token_two_groups,
    view_only_token_two_groups,
    public_filter,
    public_group,
    public_group2,
):
    # Post three candidates for the same filter
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    obj_id3 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id3,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200

    # Save the two candidates as sources
    # obj_id1 is saved to only public_group2
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id1, "group_ids": [public_group2.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1
    # obj_id2 is saved to only public_group
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id2, "group_ids": [public_group.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # Now get candidates saved to any of public_group and public_group2
    # Should not get obj_id3 back since it was not saved
    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id},{public_group2.id}",
            "savedStatus": "savedToAnySelected",
        },
        token=view_only_token_two_groups,
    )
    assert status == 200
    # Should get obj_id1 and obj_id2 back
    assert len(data["data"]["candidates"]) == 2
    assert (
        len({obj_id1, obj_id2}.difference(x["id"] for x in data["data"]["candidates"]))
        == 0
    )


def test_candidate_list_saved_to_any_accessible_groups(
    upload_data_token_two_groups,
    view_only_token_two_groups,
    public_filter,
    public_group,
    public_group2,
):
    # Post two candidates for filter belonging to public_group
    obj_id = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200

    # obj_id is saved to only public_group2
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id, "group_ids": [public_group2.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id

    # Select for candidates passing public_filter, which belongs to public_group
    # Since we set "savedToAnyAccessible", should still get back obj_id even if
    # is saved to only public_group2
    # Should not get obj_id2 back since it was not saved
    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id}",
            "savedStatus": "savedToAnyAccessible",
        },
        token=view_only_token_two_groups,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == obj_id


def test_candidate_list_not_saved_to_any_accessible_groups(
    upload_data_token_two_groups,
    view_only_token,
    public_filter,
    public_group,
    public_group2,
):
    # Post three candidates for the same filter
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    obj_id3 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id3,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200

    # Obj_id1 is saved to public_group2
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id1, "group_ids": [public_group2.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    # Obj_id3 is saved to public_group
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id3, "group_ids": [public_group.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id3

    # Select for candidates passing public_filter, which belongs to public_group
    # Since we set "notSavedToAnyAccessible", should get back obj_id even though
    # it is saved, since view_only_user doesn"t have public_group2 access
    # Should also get back obj_id2 since it is not saved at all
    # Should not get back obj_id3 since it is saved to public_group
    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id}",
            "savedStatus": "notSavedToAnyAccessible",
        },
        token=view_only_token,
    )
    assert status == 200
    # Should get obj_id1 and obj_id2 back
    assert len(data["data"]["candidates"]) == 2
    assert (
        len({obj_id1, obj_id2}.difference(x["id"] for x in data["data"]["candidates"]))
        == 0
    )


def test_candidate_list_not_saved_to_any_selected_groups(
    upload_data_token_two_groups,
    view_only_token_two_groups,
    public_filter,
    public_group,
    public_group2,
):
    # Post three candidates for the same filter
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    obj_id3 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id3,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200

    # Obj_id1 is saved to public_group2
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id1, "group_ids": [public_group2.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    # Obj_id3 is saved to public_group
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id3, "group_ids": [public_group.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id3

    # Select for candidates using public_group and public_group2
    # Should not get back obj_id1 since it is saved to public_group2
    # Should get back obj_id2 since it is not saved at all
    # Should not get back obj_id3 since it is saved to public_group
    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id},{public_group2.id}",
            "savedStatus": "notSavedToAnySelected",
        },
        token=view_only_token_two_groups,
    )
    assert status == 200
    # Should get obj_id1 back
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == obj_id2


def test_candidate_list_not_saved_to_other_group(
    upload_data_token_two_groups,
    view_only_token_two_groups,
    public_filter,
    public_group,
    public_group2,
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    for obj_id in [obj_id1, obj_id2]:
        status, data = api(
            "POST",
            "candidates",
            data={
                "id": obj_id,
                "ra": 234.22,
                "dec": -22.33,
                "redshift": 3,
                "transient": False,
                "ra_dis": 2.3,
                "filter_ids": [public_filter.id],
                "passed_at": str(utcnow_naive()),
            },
            token=upload_data_token_two_groups,
        )
        assert status == 200

    for obj_id, group in [(obj_id1, public_group2), (obj_id2, public_group)]:
        status, data = api(
            "POST",
            "sources",
            data={"id": obj_id, "group_ids": [group.id]},
            token=upload_data_token_two_groups,
        )
        assert status == 200

    # scan public_group's filter, checking saved status against public_group2
    params = {
        "groupIDs": f"{public_group.id}",
        "savedStatus": "notSavedToAnySelected",
        "startDate": str(utcnow_naive() - datetime.timedelta(minutes=5)),
    }
    status, data = api(
        "GET",
        "candidates",
        params={**params, "savedGroupIDs": f"{public_group2.id}"},
        token=view_only_token_two_groups,
    )
    assert status == 200
    ids = {c["id"] for c in data["data"]["candidates"]}
    assert obj_id1 not in ids
    assert obj_id2 in ids

    # without savedGroupIDs, or with only inaccessible ones, the check is
    # against public_group
    for extra in [{}, {"savedGroupIDs": "999999999"}]:
        status, data = api(
            "GET",
            "candidates",
            params={**params, **extra},
            token=view_only_token_two_groups,
        )
        assert status == 200
        ids = {c["id"] for c in data["data"]["candidates"]}
        assert obj_id1 in ids
        assert obj_id2 not in ids


def test_candidate_list_not_saved_to_all_selected_groups(
    upload_data_token_two_groups,
    view_only_token_two_groups,
    public_filter,
    public_group,
    public_group2,
):
    # Post three candidates for the same filter
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    obj_id3 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id3,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200

    # Obj_id1 is saved to both groups
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id1, "group_ids": [public_group.id, public_group2.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    # Obj_id3 is saved to public_group
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id3, "group_ids": [public_group.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id3

    # Select for candidates using public_group and public_group2
    # Should not get back obj_id since it is saved to both selected groups
    # Should get back obj_id2 since it is not saved at all
    # Should get back obj_id3 since it is saved to only public_group
    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id},{public_group2.id}",
            "savedStatus": "notSavedToAllSelected",
        },
        token=view_only_token_two_groups,
    )
    if status != 200:
        print(data["message"])
    assert status == 200
    # Should get obj_id2 and obj_id3 back
    assert len(data["data"]["candidates"]) == 2
    assert (
        len({obj_id2, obj_id3}.difference(x["id"] for x in data["data"]["candidates"]))
        == 0
    )


def test_correct_spectra_and_photometry_returned_by_candidate(
    public_candidate,
    public_candidate2,  # adds phot and spec that should not be returned
    view_only_token_two_groups,
):
    status, data = api(
        "GET",
        f"candidates/{public_candidate.id}?includePhotometry=t&includeSpectra=t",
        token=view_only_token_two_groups,
    )

    assert status == 200
    assert data["status"] == "success"

    assert len(public_candidate.photometry) == len(data["data"]["photometry"])
    assert len(public_candidate.spectra) == len(data["data"]["spectra"])

    phot_ids_db = sorted(p.id for p in public_candidate.photometry)
    phot_ids_api = sorted(p["id"] for p in data["data"]["photometry"])
    assert phot_ids_db == phot_ids_api

    spec_ids_db = sorted(p.id for p in public_candidate.spectra)
    spec_ids_api = sorted(p["id"] for p in data["data"]["spectra"])
    assert spec_ids_db == spec_ids_api


def test_candidates_hidden_photometry_not_leaked(
    public_candidate,
    ztf_camera,
    public_group,
    public_group2,
    view_only_token,
    upload_data_token_two_groups,
):
    obj_id = str(public_candidate.id)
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

    # Check the photometry sent back with the candidate
    status, data = api(
        "GET",
        "candidates",
        params={"groupIDs": f"{public_group.id}", "includePhotometry": "true"},
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == obj_id
    assert len(public_candidate.photometry) - 1 == len(
        data["data"]["candidates"][0]["photometry"]
    )
    assert photometry_id not in (
        x["id"] for x in data["data"]["candidates"][0]["photometry"]
    )

    # Check for single GET call as well
    status, data = api(
        "GET",
        f"candidates/{obj_id}",
        params={"includePhotometry": "true"},
        token=view_only_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id
    assert len(public_candidate.photometry) - 1 == len(data["data"]["photometry"])
    assert photometry_id not in (x["id"] for x in data["data"]["photometry"])


def test_candidate_list_include_photometry_multiple_objects(
    upload_data_token,
    view_only_token,
    public_filter,
    public_group,
    ztf_camera,
):
    """Each candidate on a page carries only its own photometry."""
    start = str(utcnow_naive())
    obj_with_phot_1 = str(uuid.uuid4())
    obj_with_phot_2 = str(uuid.uuid4())
    obj_without_phot = str(uuid.uuid4())

    for obj_id in (obj_with_phot_1, obj_with_phot_2, obj_without_phot):
        status, data = api(
            "POST",
            "candidates",
            data={
                "id": obj_id,
                "ra": 234.22,
                "dec": -22.33,
                "filter_ids": [public_filter.id],
                "passed_at": str(utcnow_naive()),
            },
            token=upload_data_token,
        )
        assert status == 200, data

    expected_phot_ids = {obj_without_phot: set()}
    for obj_id, mjd in ((obj_with_phot_1, 59001.0), (obj_with_phot_2, 59002.0)):
        status, data = api(
            "POST",
            "photometry",
            data={
                "obj_id": obj_id,
                "mjd": mjd,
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
        assert status == 200, data
        expected_phot_ids[obj_id] = set(data["data"]["ids"])

    status, data = api(
        "GET",
        "candidates",
        params={
            "filterIDs": f"{public_filter.id}",
            "startDate": start,
            "numPerPage": 100,
            "includePhotometry": "true",
        },
        token=view_only_token,
    )
    assert status == 200, data
    candidates = {c["id"]: c for c in data["data"]["candidates"]}
    for obj_id, phot_ids in expected_phot_ids.items():
        assert obj_id in candidates
        assert {p["id"] for p in candidates[obj_id]["photometry"]} == phot_ids


def test_candidate_list_pagination(
    view_only_token,
    upload_data_token,
    public_group,
    public_filter,
):
    # Upload two candidates with know passed_at order
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive() + datetime.timedelta(days=1)),
        },
        token=upload_data_token,
    )
    assert status == 200

    # Default order is descending passed_at
    status, data = api(
        "GET",
        "candidates",
        params={"numPerPage": 1, "pageNumber": 2, "groupIDs": f"{public_group.id}"},
        token=view_only_token,
    )
    assert status == 200
    assert data["data"]["candidates"][0]["id"] == obj_id1
    assert "queryID" in data["data"]
    query_id = data["data"]["queryID"]

    status, data = api(
        "GET",
        "candidates",
        params={"pageNumber": 1, "queryID": query_id},
        token=view_only_token,
    )
    assert status == 200
    assert data["data"]["queryID"] == query_id

    # Wait until cache is expired
    time.sleep(3)

    # Submit new request, which will create new (unrelated) cache, triggering
    # cleanup of expired cache files
    status, data = api(
        "GET",
        "candidates",
        token=view_only_token,
    )
    assert status == 200

    # Cache should now be removed, so we expect a new query ID
    status, data = api(
        "GET",
        "candidates",
        params={"pageNumber": 1, "queryID": query_id},
        token=view_only_token,
    )
    assert status == 200
    assert data["data"]["queryID"] != query_id

    # Invalid page
    status, data = api(
        "GET",
        "candidates",
        params={"numPerPage": 1, "pageNumber": 4},
        token=view_only_token,
    )
    assert status == 400
    assert "Page number out of range" in data["message"]


def test_candidates_annotation_filtering(
    public_candidate,
    ztf_camera,
    public_group,
    view_only_token,
    upload_data_token_two_groups,
    annotation_token,
):
    obj_id = str(public_candidate.id)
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
            "group_ids": [public_group.id],
            "altdata": {"some_key": "some_value"},
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["status"] == "success"
    photometry_id = data["data"]["ids"][0]

    status, data = api(
        "POST",
        f"photometry/{photometry_id}/annotations",
        data={
            "origin": "kowalski",
            "data": {"gaia_G": 15.7},
            "group_ids": [public_group.id],
        },
        token=annotation_token,
    )
    assert status == 200

    # Check the photometry sent back with the candidate
    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id}",
            "photometryAnnotationsFilterOrigin": "kowalski",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == obj_id

    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id}",
            "photometryAnnotationsFilter": "gaia_G",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == obj_id

    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id}",
            "photometryAnnotationsFilter": "gaia_G : 15.0 : ge",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == obj_id

    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id}",
            "photometryAnnotationsFilter": "gaia_G : 15.0 : le",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 0

    # Date-bounded filters on the photometry annotation's created_at. These
    # exercise the AnnotationOnPhotometry.created_at (timestamp) comparison: the
    # date string must be coerced to a datetime or psycopg3 raises "operator
    # does not exist: timestamp without time zone = character varying".
    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id}",
            "photometryAnnotationsFilterOrigin": "kowalski",
            "photometryAnnotationsFilterAfter": "2000-01-01T00:00:00",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 1
    assert data["data"]["candidates"][0]["id"] == obj_id

    status, data = api(
        "GET",
        "candidates",
        params={
            "groupIDs": f"{public_group.id}",
            "photometryAnnotationsFilterOrigin": "kowalski",
            "photometryAnnotationsFilterBefore": "2000-01-01T00:00:00",
        },
        token=view_only_token,
    )
    assert status == 200
    assert len(data["data"]["candidates"]) == 0


def test_candidate_savers(
    upload_data_token,
    upload_data_token_two_groups,
    view_only_token,
    public_filter,
    public_group,
):
    # Post three candidates for the same filter
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    obj_id3 = str(uuid.uuid4())
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id1,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id2,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200
    status, data = api(
        "POST",
        "candidates",
        data={
            "id": obj_id3,
            "ra": 234.22,
            "dec": -22.33,
            "redshift": 3,
            "transient": False,
            "ra_dis": 2.3,
            "filter_ids": [public_filter.id],
            "passed_at": str(utcnow_naive()),
        },
        token=upload_data_token_two_groups,
    )
    assert status == 200

    # Save the three candidates as sources
    # obj_id1 is saved by the upload_data_token token
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id1, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id1

    # obj_id2 is also saved by the upload_data_token token
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id2, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id2

    # obj_id3 is saved by the upload_data_token_two_groups token
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id3, "group_ids": [public_group.id]},
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert data["data"]["id"] == obj_id3

    # Check scanning statistics
    status, data = api(
        "GET",
        "internal/source_savers",
        token=view_only_token,
    )
    assert status == 200
    assert data["status"] == "success"

    assert len(data["data"]) == 2
    assert data["data"][0]["saves"] == 2
    assert data["data"][1]["saves"] == 1


def test_candidate_savers_skip_share_requests(
    user,
    upload_data_token,
    upload_data_token_two_groups,
    public_filter,
    public_group,
    public_group2,
):
    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    for obj_id in [obj_id1, obj_id2]:
        status, data = api(
            "POST",
            "candidates",
            data={
                "id": obj_id,
                "ra": 234.22,
                "dec": -22.33,
                "redshift": 3,
                "transient": False,
                "ra_dis": 2.3,
                "filter_ids": [public_filter.id],
                "passed_at": str(utcnow_naive()),
            },
            token=upload_data_token,
        )
        assert status == 200

    # The user saves obj_id1 and only asks public_group2, which they are not
    # in, to save obj_id2
    status, data = api(
        "POST",
        "sources",
        data={"id": obj_id1, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200
    status, data = api(
        "POST",
        "source_groups",
        data={"objId": obj_id2, "inviteGroupIds": [public_group2.id]},
        token=upload_data_token,
    )
    assert status == 200

    # A member of public_group2 can read both rows, but only one is a save
    status, data = api(
        "GET",
        "internal/source_savers",
        token=upload_data_token_two_groups,
    )
    assert status == 200
    assert len(data["data"]) == 1
    assert data["data"][0]["author"]["id"] == user.id
    assert data["data"][0]["saves"] == 1


def test_top_classifiers_leaderboard(
    user,
    user_two_groups,
    public_group,
    upload_data_token,
    classification_token,
    classification_token_two_groups,
    super_admin_token,
    view_only_token,
):
    status, before_data = api(
        "GET",
        "internal/top_contributors",
        params={"mode": "classifiers"},
        token=view_only_token,
    )
    assert status == 200, before_data
    before_by_uid = {
        row["author"]["id"]: row["classifications"] for row in before_data["data"]
    }

    obj_id1 = str(uuid.uuid4())
    obj_id2 = str(uuid.uuid4())
    for oid in (obj_id1, obj_id2):
        status, data = api(
            "POST",
            "sources",
            data={"id": oid, "ra": 120.0, "dec": 15.0, "group_ids": [public_group.id]},
            token=upload_data_token,
        )
        assert status == 200, data

    status, data = api(
        "POST",
        "taxonomy",
        data={
            "name": f"top classifiers taxonomy {uuid.uuid4()}",
            "hierarchy": {
                "class": "Transient",
                "subclasses": [{"class": "Ia"}, {"class": "II"}],
            },
            "group_ids": [public_group.id],
            "provenance": "test",
            "version": "1.0",
            "isLatest": True,
        },
        token=super_admin_token,
    )
    assert status == 200, data
    tax_id = data["data"]["taxonomy_id"]

    # user classifies 2 distinct objects; user_two_groups classifies 1; ML classification is ignored.
    for oid in (obj_id1, obj_id2):
        status, data = api(
            "POST",
            "classification",
            data={
                "obj_id": oid,
                "classification": "Ia",
                "taxonomy_id": tax_id,
                "probability": 1.0,
                "ml": False,
                "group_ids": [public_group.id],
            },
            token=classification_token,
        )
        assert status == 200, data

    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": obj_id1,
            "classification": "II",
            "taxonomy_id": tax_id,
            "probability": 1.0,
            "ml": False,
            "group_ids": [public_group.id],
        },
        token=classification_token_two_groups,
    )
    assert status == 200, data

    status, data = api(
        "POST",
        "classification",
        data={
            "obj_id": obj_id2,
            "classification": "II",
            "taxonomy_id": tax_id,
            "probability": 0.95,
            "ml": True,
            "group_ids": [public_group.id],
        },
        token=classification_token_two_groups,
    )
    assert status == 200, data

    status, data = api(
        "GET",
        "internal/top_contributors",
        params={"mode": "classifiers"},
        token=view_only_token,
    )
    assert status == 200, data
    by_uid = {row["author"]["id"]: row for row in data["data"]}
    assert by_uid[user.id]["classifications"] == before_by_uid.get(user.id, 0) + 2
    assert (
        by_uid[user_two_groups.id]["classifications"]
        == before_by_uid.get(user_two_groups.id, 0) + 1
    )
    assert by_uid[user.id]["count"] == by_uid[user.id]["classifications"]

    status, data = api(
        "GET",
        "internal/top_contributors",
        params={"mode": "invalid"},
        token=view_only_token,
    )
    assert status == 400


def test_candidate_filter_list(view_only_token, public_candidate):
    status, data = api("GET", "candidates_filter", token=view_only_token)
    assert status == 200
    assert data["status"] == "success"
    assert len(data["data"]["candidates"]) >= 1
    assert "totalMatches" in data["data"]
    assert isinstance(data["data"]["totalMatches"], int)
    assert "passing_alert_id" in data["data"]["candidates"][0]
    assert "obj_id" in data["data"]["candidates"][0]


def test_bulk_delete_old_unsaved_candidates(
    super_admin_token, upload_data_token, view_only_token, public_filter, public_group
):
    old = str(utcnow_naive() - datetime.timedelta(days=400))
    recent = str(utcnow_naive())

    old_unsaved = str(uuid.uuid4())  # old + never saved -> should be deleted
    old_saved = str(uuid.uuid4())  # old but actively saved -> should be kept
    recent_unsaved = str(uuid.uuid4())  # unsaved but recent -> should be kept

    for obj_id, passed_at in [
        (old_unsaved, old),
        (old_saved, old),
        (recent_unsaved, recent),
    ]:
        status, data = api(
            "POST",
            "candidates",
            data={
                "id": obj_id,
                "ra": 10.0,
                "dec": 10.0,
                "filter_ids": [public_filter.id],
                "passed_at": passed_at,
            },
            token=upload_data_token,
        )
        assert status == 200, data

    # save old_saved as an active source so it is protected
    status, data = api(
        "POST",
        "sources",
        data={"id": old_saved, "group_ids": [public_group.id]},
        token=upload_data_token,
    )
    assert status == 200, data

    # non-admins cannot call the purge
    status, data = api("POST", "candidates/bulk_delete", data={}, token=view_only_token)
    assert status == 403

    # dry run deletes nothing but reports the old, unsaved candidate
    status, data = api(
        "POST",
        "candidates/bulk_delete",
        data={"maxAgeDays": 30, "dryRun": True},
        token=super_admin_token,
    )
    assert status == 200, data
    assert data["data"]["deleted"] == 0
    assert data["data"]["remaining"] >= 1
    # dry run did not actually delete
    status, _ = api("HEAD", f"candidates/{old_unsaved}", token=view_only_token)
    assert status == 200

    # real purge
    status, data = api(
        "POST",
        "candidates/bulk_delete",
        data={"maxAgeDays": 30},
        token=super_admin_token,
    )
    assert status == 200, data
    assert data["data"]["deleted"] >= 1

    # old + unsaved was deleted
    status, _ = api("HEAD", f"candidates/{old_unsaved}", token=view_only_token)
    assert status == 404
    # old + saved was kept (has an active source)
    status, _ = api("HEAD", f"candidates/{old_saved}", token=view_only_token)
    assert status == 200
    # recent + unsaved was kept (too new)
    status, _ = api("HEAD", f"candidates/{recent_unsaved}", token=view_only_token)
    assert status == 200


def test_candidate_passing_group_ids(
    annotation_token_two_groups,
    view_only_token,
    public_candidate_two_groups,
    public_candidate,
    public_group,
    public_group2,
):
    # passing_group_ids is built for the whole page at once, so check both that
    # each candidate keeps its own groups and that a filter the caller cannot
    # see is left out.
    def passing_group_ids(token):
        status, data = api("GET", "candidates", token=token)
        assert status == 200, data
        return {
            candidate["id"]: set(candidate["passing_group_ids"])
            for candidate in data["data"]["candidates"]
        }

    both_groups = passing_group_ids(annotation_token_two_groups)
    assert both_groups[public_candidate_two_groups.id] == {
        public_group.id,
        public_group2.id,
    }
    assert both_groups[public_candidate.id] == {public_group.id}

    # view_only_token is not in public_group2, so that filter is not its own.
    one_group = passing_group_ids(view_only_token)
    assert one_group[public_candidate_two_groups.id] == {public_group.id}
