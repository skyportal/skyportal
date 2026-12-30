import numpy as np
import pytest

from skyportal.utils.anomaly_review import (
    add_flags,
    add_look_alikes,
    light_curve_features,
    matched_examples,
    multiband_light_curve_features,
    rank_anomalies,
)


def test_light_curve_features_use_distinct_clear_detections():
    points = [(60000 + day, 100, 2) for day in range(5)]
    points.extend([(60000, 50, 10), (60050, np.nan, 1), (60055, 100, -1)])
    assert light_curve_features(points, 5) == pytest.approx((0, np.log(5), 0))
    assert light_curve_features(points[1:], 6) is None


def test_multiband_features_pool_epochs_and_remove_band_offsets():
    points = {
        "ztfg": [(1, 100, 1), (2, 100, 1), (3, 100, 1)],
        "ztfr": [(2, 10, 1), (4, 10, 1), (5, 10, 1)],
        "ztfi": [(100, 1000, 1), (101, 1, 1)],
    }
    assert light_curve_features(points["ztfg"], 3) is None
    assert light_curve_features(points["ztfr"], 3) is None
    assert multiband_light_curve_features(points, 3) == pytest.approx((0, np.log(5), 0))


def test_multiband_features_count_simultaneous_detections_once_for_eligibility():
    points = {
        "ztfg": [(1, 100, 1), (1, 60, 1), (2, 100, 1), (3, 100, 1)],
        "ztfr": [(3, 10, 1), (4, 10, 1)],
        "ztfi": [(5, 1000, 1)],
    }
    assert multiband_light_curve_features(points, 3) is None


def test_multiband_features_reduce_to_the_existing_single_band_features():
    points = [(t, 10 * t, 1) for t in range(1, 6)]
    assert multiband_light_curve_features({"ztfr": points}, 3) == light_curve_features(
        points, 3
    )


def test_group_feedback_reranks_pending_sources():
    features = {
        "typical": (0.1, 1.0, 0),
        "typical_too": (0.15, 1.0, 0),
        "routine_example": (1, 1.0, -1),
        "routine_neighbor": (1.05, 1.0, -1),
        "interesting_example": (0.2, 1.0, 0.15),
        "interesting_neighbor": (0.2, 1.0, 0.15),
        "skipped": (0.1, 1.0, 0),
    }
    baseline = rank_anomalies(features, {})
    assert baseline["routine_neighbor"] > baseline["interesting_neighbor"]

    updated = rank_anomalies(
        features,
        {
            "interesting_example": "interesting",
            "routine_example": "routine",
            "skipped": "skip",
        },
    )
    assert updated["interesting_neighbor"] > updated["routine_neighbor"]
    assert set(updated) == {
        "typical",
        "typical_too",
        "routine_neighbor",
        "interesting_neighbor",
    }


def test_empty_and_fully_reviewed_queues():
    assert rank_anomalies({}, {}) == {}
    assert rank_anomalies({"source": (0, 0, 0)}, {"source": "skip"}) == {}


def test_flagged_sources_come_first_unless_reviewed():
    scores = add_flags({"high": 1.4, "low": -0.4}, ["low", "sparse", "done"], {"done"})
    assert sorted(scores, key=scores.get) == ["high", "low", "sparse"]


def test_look_alikes_rise_but_stay_below_flagged_sources():
    look_alikes = {
        "example": ["low", "sparse", "done", "once"],
        "other": ["low", "sparse", "done"],
    }
    matches = matched_examples(look_alikes)
    assert matches["low"] == ["example", "other"]
    assert "once" not in matches
    scores = add_look_alikes({"low": 0.4, "plain": 0.6}, matches, {"done"})
    add_flags(scores, ["flagged"], {"done"})
    assert sorted(scores, key=scores.get) == ["sparse", "plain", "low", "flagged"]
