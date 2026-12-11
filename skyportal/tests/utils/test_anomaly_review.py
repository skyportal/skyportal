import numpy as np
import pytest

from skyportal.utils.anomaly_review import light_curve_features, rank_anomalies


def test_light_curve_features_use_distinct_clear_detections():
    points = [(60000 + day, 100, 2) for day in range(5)]
    points.extend([(60000, 50, 10), (60050, np.nan, 1), (60055, 100, -1)])
    assert light_curve_features(points, 5) == pytest.approx((0, np.log(5), 0))
    assert light_curve_features(points[1:], 6) is None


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
