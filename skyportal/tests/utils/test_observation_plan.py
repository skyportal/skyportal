from datetime import datetime
from types import SimpleNamespace

import numpy as np

from skyportal.handlers.api import observation_plan
from skyportal.utils.observation_plan import combine_healpix_tuples


class _StopAfterSurveyPlan(Exception):
    pass


def _run_simsurvey_until_plan(monkeypatch, observations):
    localization = SimpleNamespace(id=1, dateobs=datetime(2025, 1, 1, 0, 0, 0))
    instrument = SimpleNamespace(
        id=2,
        sensitivity_data={
            "desr": {
                "exposure_time": 30,
                "limiting_magnitude": 25.5,
                "zeropoint": 29.06,
            },
            "sdssu": {
                "exposure_time": 30,
                "limiting_magnitude": 21.6,
                "zeropoint": 26.87,
            },
        },
    )
    analysis = SimpleNamespace(id=3)
    records = iter([localization, instrument, analysis])
    closed = False

    def close():
        nonlocal closed
        closed = True

    session = SimpleNamespace(
        scalars=lambda _stmt: SimpleNamespace(first=lambda: next(records)),
        close=close,
        rollback=lambda: None,
        commit=lambda: None,
    )
    captured = {}
    errors = []

    def fake_survey_plan(**kwargs):
        captured.update(kwargs)
        raise _StopAfterSurveyPlan

    monkeypatch.setattr(observation_plan, "new_session", lambda: session)
    monkeypatch.setattr(observation_plan.simsurvey, "SurveyPlan", fake_survey_plan)
    monkeypatch.setattr(observation_plan, "log", errors.append)

    observation_plan.observation_simsurvey(
        observations,
        localization.id,
        instrument.id,
        analysis.id,
        "SurveyEfficiencyForObservations",
        width=2.0,
        height=2.0,
    )
    assert closed
    assert captured, errors
    return captured


def test_non_overlapping_tiles_unchanged():
    assert set(combine_healpix_tuples([(0, 10), (20, 30)])) == {(0, 10), (20, 30)}


def test_overlapping_tiles_merge_to_union():
    assert set(combine_healpix_tuples([(0, 10), (5, 15)])) == {(0, 15)}


def test_chained_overlaps_merge_into_one():
    assert set(combine_healpix_tuples([(0, 10), (5, 15), (14, 20)])) == {(0, 20)}


def test_touching_boundaries_are_not_merged():
    # (0, 10) and (10, 20) only touch at 10; 10 < 10 is False -> not overlapping
    assert set(combine_healpix_tuples([(0, 10), (10, 20)])) == {(0, 10), (10, 20)}


def test_duplicates_removed():
    assert set(combine_healpix_tuples([(0, 10), (0, 10)])) == {(0, 10)}


def test_single_and_empty_inputs():
    assert set(combine_healpix_tuples([(0, 10)])) == {(0, 10)}
    assert combine_healpix_tuples([]) == []


def test_observation_simsurvey_preserves_per_observation_zp(monkeypatch):
    observations = [
        {
            "filt": "desr",
            "exposure_time": 30,
            "obstime": datetime(2025, 1, 1, 1, 0, 0),
            "field": {"ra": 10.0, "dec": 20.0, "field_id": 1},
        },
        {
            "filt": "sdssu",
            "exposure_time": 30,
            "obstime": datetime(2025, 1, 1, 2, 0, 0),
            "field": {"ra": 11.0, "dec": 21.0, "field_id": 2},
        },
        {
            "filt": "desr",
            "exposure_time": 300,
            "obstime": datetime(2025, 1, 1, 3, 0, 0),
            "field": {"ra": 12.0, "dec": 22.0, "field_id": 3},
        },
    ]

    captured = _run_simsurvey_until_plan(monkeypatch, observations)

    nmag_300 = -2.5 * np.log10(np.sqrt(30 / 300))
    expected_zp = np.array([29.06, 26.87, 29.06 + nmag_300])
    expected_limmag = np.array([25.5, 21.6, 25.5 + nmag_300])
    expected_skynoise = 10 ** (-0.4 * (expected_limmag - expected_zp)) / 5.0

    assert len(captured["zp"]) == 3
    assert np.allclose(captured["zp"], expected_zp)
    assert np.allclose(captured["skynoise"], expected_skynoise)


def test_observation_simsurvey_falls_back_when_limmag_is_missing(monkeypatch):
    observations = [
        {
            "filt": "desr",
            "exposure_time": 30,
            "limmag": 24.0,
            "obstime": datetime(2025, 1, 1, 1, 0, 0),
            "field": {"ra": 10.0, "dec": 20.0, "field_id": 1},
        },
        {
            "filt": "desr",
            "exposure_time": 30,
            "limmag": None,
            "obstime": datetime(2025, 1, 1, 2, 0, 0),
            "field": {"ra": 11.0, "dec": 21.0, "field_id": 2},
        },
        {
            "filt": "desr",
            "exposure_time": 30,
            "limmag": float("nan"),
            "obstime": datetime(2025, 1, 1, 3, 0, 0),
            "field": {"ra": 12.0, "dec": 22.0, "field_id": 3},
        },
        {
            "filt": "desr",
            "exposure_time": 30,
            "obstime": datetime(2025, 1, 1, 4, 0, 0),
            "field": {"ra": 13.0, "dec": 23.0, "field_id": 4},
        },
    ]

    captured = _run_simsurvey_until_plan(monkeypatch, observations)

    expected_limmag = np.array([24.0, 25.5, 25.5, 25.5])
    expected_zp = np.full(4, 29.06)
    expected_skynoise = 10 ** (-0.4 * (expected_limmag - expected_zp)) / 5.0

    assert len(captured["zp"]) == 4
    assert np.allclose(captured["zp"], expected_zp)
    assert np.allclose(captured["skynoise"], expected_skynoise)
