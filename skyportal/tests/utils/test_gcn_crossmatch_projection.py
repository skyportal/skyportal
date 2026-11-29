import pytest

from skyportal.utils.gcn_crossmatch import (
    NDETHIST_FIELD,
    POSITION_FIELD,
    lsst_alert_count_stages,
    with_fields_projected,
)


@pytest.mark.parametrize(
    ("config", "survey", "archival", "expected"),
    [
        (
            {"min_lsst_alert_detections": 2},
            "LSST",
            False,
            [{"$match": {"candidate.ndethist": {"$gte": 2}}}],
        ),
        ({"min_lsst_alert_detections": 2}, "LSST", True, []),
        ({"min_lsst_alert_detections": 2}, "ZTF", False, []),
        ({}, "LSST", False, []),
    ],
)
def test_lsst_alert_count_only_limits_opted_in_forward_searches(
    config, survey, archival, expected
):
    assert lsst_alert_count_stages(config, survey, archival) == expected


def test_an_inclusion_without_position_gains_it():
    assert with_fields_projected(
        [{"$project": {"objectId": 1, "candidate": 1}}],
        (POSITION_FIELD, NDETHIST_FIELD),
    ) == [
        {
            "$project": {
                "objectId": 1,
                "candidate": 1,
                "coordinates.radec_geojson": 1,
            }
        }
    ]


def test_an_inclusion_of_galactic_coordinates_still_gains_position():
    assert with_fields_projected(
        [{"$project": {"objectId": 1, "coordinates.b": 1}}], (POSITION_FIELD,)
    ) == [
        {
            "$project": {
                "objectId": 1,
                "coordinates.b": 1,
                "coordinates.radec_geojson": 1,
            }
        }
    ]


def test_an_exclusion_stops_excluding_position():
    assert with_fields_projected(
        [{"$project": {"coordinates.radec_geojson": 0, "coordinates.b": 0}}],
        (POSITION_FIELD,),
    ) == [{"$project": {"coordinates.b": 0}}]
