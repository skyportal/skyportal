import asyncio
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import aiohttp

from baselayer.app.env import load_env

_, cfg = load_env()

ACROSS_API_URL = (
    cfg.get("across.api_url") or "https://science.data.nasa.gov/across/api/v1"
).rstrip("/")
ACROSS_HI_RES = bool(cfg.get("across.hi_res", False))
ACROSS_TIMEOUT = float(cfg.get("across.request_timeout", 20.0))
DEFAULT_MIN_VIS = 300


async def get_across(http, path, params=None):
    async with http.get(
        f"{ACROSS_API_URL}/{path}",
        params=params,
        headers={"accept": "application/json"},
    ) as response:
        response.raise_for_status()
        return await response.json()


def utc_iso(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="seconds")


def across_datetime(value):
    if isinstance(value, dict):
        value = value["datetime"]
    parsed = datetime.fromisoformat(value)
    return (
        parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    )


async def visibility_windows(http, instrument_id, ra, dec, begin, end):
    payload = await get_across(
        http,
        f"tools/visibility-calculator/windows/{quote(instrument_id, safe='')}",
        {
            "ra": ra,
            "dec": dec,
            "date_range_begin": utc_iso(begin),
            "date_range_end": utc_iso(end),
            "hi_res": str(ACROSS_HI_RES).lower(),
            "min_visibility_duration": DEFAULT_MIN_VIS,
        },
    )
    return parse_visibility_windows(payload)


def parse_visibility_windows(payload):
    """Normalize an ACROSS visibility payload to a list of window dicts."""
    windows = []
    for w in payload["visibility_windows"]:
        begin = across_datetime(w["window"]["begin"]).isoformat()
        end = across_datetime(w["window"]["end"]).isoformat()
        duration_s = w.get("max_visibility_duration")
        if duration_s is None:
            duration_s = (
                datetime.fromisoformat(end) - datetime.fromisoformat(begin)
            ).total_seconds()
        reason = w.get("constraint_reason") or {}
        windows.append(
            {
                "begin": begin,
                "end": end,
                "duration_hr": float(duration_s) / 3600.0,
                "start_reason": reason.get("start_reason"),
                "end_reason": reason.get("end_reason"),
            }
        )
    return windows


def earliest_open_window(visibility, scheduled, begin, end, duration):
    busy = sorted(scheduled)
    for start, stop in sorted(visibility):
        start, stop = max(start, begin), min(stop, end)
        for busy_start, busy_end in busy:
            if busy_end <= start or busy_start >= stop:
                continue
            if busy_start - start >= duration:
                return start, busy_start
            start = max(start, busy_end)
        if stop - start >= duration:
            return start, stop
    return None


async def published_schedule(http, telescope_id, begin, end):
    page = 1
    busy = []
    seen = 0
    while True:
        payload = await get_across(
            http,
            "observation",
            {
                "telescope_ids": telescope_id,
                "status": "scheduled",
                "date_range_begin": utc_iso(begin),
                "date_range_end": utc_iso(end),
                "page": page,
                "page_limit": 100,
            },
        )
        items = payload["items"]
        for item in items:
            period = item["date_range"]
            busy.append(
                (across_datetime(period["begin"]), across_datetime(period["end"]))
            )
        seen += len(items)
        if seen >= payload["total_number"]:
            return busy
        if not items:
            raise ValueError("Incomplete ACROSS schedule response")
        page += 1


async def campaign_window(instrument_id, ra, dec, start, end, duration_seconds):
    async with (
        asyncio.timeout(ACROSS_TIMEOUT),
        aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=ACROSS_TIMEOUT)
        ) as http,
    ):
        instrument, visibility = await asyncio.gather(
            get_across(http, f"instrument/{quote(instrument_id, safe='')}"),
            visibility_windows(http, instrument_id, ra, dec, start, end),
        )
        if not visibility:
            return None
        scheduled = await published_schedule(
            http, instrument["telescope"]["id"], start, end
        )
        return earliest_open_window(
            [
                (across_datetime(w["begin"]), across_datetime(w["end"]))
                for w in visibility
            ],
            scheduled,
            across_datetime(start.isoformat()),
            across_datetime(end.isoformat()),
            timedelta(seconds=max(DEFAULT_MIN_VIS, duration_seconds)),
        )
