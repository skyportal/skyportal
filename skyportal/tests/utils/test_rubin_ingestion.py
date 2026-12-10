from unittest.mock import Mock

import pytest

from baselayer.app.models import DBSession
from skyportal.facility_apis import rubin
from skyportal.handlers.api import observation


def test_performed_query_recovers_from_saturated_exposure(monkeypatch):
    ambiguous_id = "2026120700159"
    bad_page = [
        {"obs_id": ambiguous_id, "t_min": 61382.1, "s_ra": ra, "s_dec": 5}
        for ra in (21, 22)
    ]
    confirmed = {"obs_id": "2026120700088", "t_min": 61382.2, "t_planning": 0}
    get = Mock(
        side_effect=[
            Mock(**{"json.return_value": page}) for page in (bad_page, [confirmed])
        ]
    )
    monkeypatch.setattr(rubin.requests, "get", get)
    monkeypatch.setattr(rubin, "_OBSLOCTAP_ROW_LIMIT", 2)

    assert rubin.fetch_obsloctap_performed("https://example.com", 61382.0, 61383.0) == [
        confirmed
    ]
    first, second = [call.kwargs["params"] for call in get.call_args_list]
    assert first == {
        "time": 0,
        "predicate": "execution_status = 'Performed' AND t_min >= 61382.0 AND t_min < 61383.0",
    }
    assert (
        second["predicate"] == first["predicate"] + f" AND obs_id != '{ambiguous_id}'"
    )


def test_performed_query_pages_busy_night_and_preserves_boundaries(monkeypatch):
    first_half = {"obs_id": "2026120700001", "t_min": 61382.25, "s_ra": 21, "s_dec": 5}
    second_half = {"obs_id": "2026120700002", "t_min": 61382.5, "s_ra": 22, "s_dec": 5}
    get = Mock(
        side_effect=[
            Mock(**{"json.return_value": page})
            for page in ([first_half, second_half], [first_half], [second_half])
        ]
    )
    monkeypatch.setattr(rubin.requests, "get", get)
    monkeypatch.setattr(rubin, "_OBSLOCTAP_ROW_LIMIT", 2)

    assert rubin.fetch_obsloctap_performed("https://example.com", 61382.0, 61383.0) == [
        first_half,
        second_half,
    ]
    assert "t_min < 61382.5" in get.call_args_list[1].kwargs["params"]["predicate"]
    assert "t_min >= 61382.5" in get.call_args_list[2].kwargs["params"]["predicate"]


def test_executed_import_deduplicates_before_writing(monkeypatch):
    performed = {
        "execution_status": "Performed",
        "obs_id": "2026120700088",
        "t_planning": 0,
        "t_min": 61382.25,
        "t_max": 61382.25 + 31 / 86400,
        "s_ra": 21,
        "s_dec": 5,
        "em_min": 691e-9,
        "em_max": 818e-9,
        "t_exptime": 31 / 86400,
    }
    ambiguous = {**performed, "obs_id": "2026120700159"}
    records = [
        performed,
        dict(performed),
        ambiguous,
        {**ambiguous, "s_ra": 22},
        {**performed, "obs_id": "2026120700089", "t_min": 61383.0},
        {**performed, "obs_id": "2026120700090", "execution_status": "Scheduled"},
    ]
    monkeypatch.setattr(rubin, "fetch_obsloctap_performed", Mock(return_value=records))
    add = Mock()
    monkeypatch.setattr(observation, "add_observations", add)
    # The real remove() would close the session the test fixtures share.
    monkeypatch.setattr(DBSession, "remove", Mock())

    rubin.fetch_rubin_executed(1125, "https://example.com", 61382.0, 61383.0)

    add.assert_called_once()
    instrument, data = add.call_args.args
    assert instrument == 1125
    assert add.call_args.kwargs == {"atomic": True}
    assert list(data["observation_id"]) == [2026120700088]
    assert list(data["legacy_observation_id"]) == [
        rubin._visit_id(61382.25, 21, 5, "lssti")
    ]
    assert data.iloc[0]["exposure_time"] == pytest.approx(31, abs=1e-5)
