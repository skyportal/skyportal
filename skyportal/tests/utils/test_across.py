from datetime import UTC, datetime, timedelta

from skyportal.handlers.api.internal.across import _joint_windows
from skyportal.utils.across import earliest_open_window, parse_visibility_windows


def test_visibility_is_clipped_around_published_observations():
    start = datetime(2027, 1, 1, tzinfo=UTC)
    hour = timedelta(hours=1)
    visibility = [(start, start + 4 * hour)]
    busy = [(start - hour, start + hour), (start + 2 * hour, start + 3 * hour)]
    assert earliest_open_window(visibility, busy, start, start + 4 * hour, hour) == (
        start + hour,
        start + 2 * hour,
    )
    assert (
        earliest_open_window(visibility, busy, start, start + 4 * hour, 2 * hour)
        is None
    )


def test_across_windows_can_intersect_naive_ground_windows():
    space = parse_visibility_windows(
        {
            "visibility_windows": [
                {
                    "window": {
                        "begin": {"datetime": "2027-01-01T01:00:00Z"},
                        "end": {"datetime": "2027-01-01T03:00:00Z"},
                    }
                }
            ]
        }
    )
    ground = [{"begin": "2027-01-01T00:00:00", "end": "2027-01-01T02:00:00"}]
    result = _joint_windows([{"windows": space}, {"windows": ground}])
    assert result[0]["duration_hr"] == 1
