import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from skyportal.utils import target_visibility


def test_fixed_site_uses_ground_windows_without_an_across_mapping(monkeypatch):
    telescope = SimpleNamespace(
        id=12,
        fixed_location=True,
        lat=32.0,
        lon=-110.0,
        elevation=2400,
    )
    instrument = SimpleNamespace(across_id=None, telescope=telescope)
    inputs = target_visibility.observability_inputs(instrument)
    begin = datetime(2027, 1, 1, 5)
    end = begin + timedelta(hours=2)

    def local_windows(telescopes, ra, dec, start, stop, max_airmass):
        assert telescopes == [{"id": 12, "lat": 32.0, "lon": -110.0, "elevation": 2400}]
        assert (ra, dec, start, stop, max_airmass) == (45.0, 12.0, begin, end, 1.6)
        return {
            12: {
                "error": None,
                "windows": [
                    {
                        "begin": begin.isoformat(),
                        "end": (begin + timedelta(minutes=10)).isoformat(),
                    },
                    {
                        "begin": (begin + timedelta(hours=1)).isoformat(),
                        "end": end.isoformat(),
                    },
                ],
            }
        }

    monkeypatch.setattr(target_visibility, "ground_visibility_windows", local_windows)
    assert asyncio.run(
        target_visibility.observability_window(
            inputs, 45.0, 12.0, begin, end, 1800, 1.6
        )
    ) == ((begin + timedelta(hours=1)).replace(tzinfo=UTC), end.replace(tzinfo=UTC))


def test_across_mapping_uses_across_visibility_and_schedule(monkeypatch):
    instrument = SimpleNamespace(across_id="across-instrument")
    inputs = target_visibility.observability_inputs(instrument)
    begin = datetime(2027, 1, 1, 5)
    end = begin + timedelta(hours=1)

    async def across_window(instrument_id, ra, dec, start, stop, seconds):
        assert (instrument_id, ra, dec, start, stop, seconds) == (
            "across-instrument",
            45.0,
            12.0,
            begin,
            end,
            600,
        )
        return None

    monkeypatch.setattr(target_visibility, "campaign_window", across_window)
    assert (
        asyncio.run(
            target_visibility.observability_window(inputs, 45.0, 12.0, begin, end, 600)
        )
        is None
    )
