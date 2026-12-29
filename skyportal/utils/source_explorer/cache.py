import asyncio
import fcntl
import hashlib
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from baselayer.app.env import load_env
from baselayer.app.models import AsyncVerifiedSession
from baselayer.log import make_log

from ..cache import Cache, cache_folder, dict_to_bytes
from ..data_access import accessible_group_ids_async
from .query import build_source_explorer_dataset

_, cfg = load_env()
log = make_log("source_explorer")

# Older datasets are still served, and rebuilt in the background.
REBUILD_AFTER = timedelta(minutes=5)

# On disk so that every app process shares one copy; unread entries expire.
cache = Cache(
    cache_dir=f"{cache_folder}/source_explorer",
    max_items=32,
    max_age=cfg.get("misc.minutes_to_keep_source_explorer_cache", 1440) * 60,
)
LOCK_DIR = Path(f"{cache_folder}/source_explorer_locks")
LOCK_STRIPES = 64

# Builds hold a database connection and a few seconds of CPU each.
EXPLORER_SLOTS = asyncio.Semaphore(2)

# Holds each background rebuild until it finishes, one per key in this process.
_rebuilds = {}


async def cache_key(session, user_or_token, group_ids):
    """One entry per user or token, requested groups and group access."""
    access = await accessible_group_ids_async(user_or_token, session)
    fingerprint = hashlib.sha256(
        json.dumps(
            [
                type(user_or_token).__name__.lower(),
                str(user_or_token.id),
                sorted(access),
                sorted(group_ids),
            ]
        ).encode()
    ).hexdigest()
    return f"source_explorer:{fingerprint}"


def _built_at(dataset):
    return datetime.fromisoformat(dataset["cached_at"])


def _load(key):
    cached = cache[key]
    if cached is None:
        return None
    try:
        return np.load(cached, allow_pickle=True).item()
    except FileNotFoundError:
        return None


def _save(key, dataset):
    cache[key] = dict_to_bytes(dataset)


@asynccontextmanager
async def _build_lock(key, wait=True):
    """Serialize builds of one dataset across coroutines and app processes.

    Yields whether the lock is held; without `wait`, a busy lock yields False.
    """
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    stripe = int(hashlib.md5(key.encode()).hexdigest(), 16) % LOCK_STRIPES
    with open(LOCK_DIR / str(stripe), "a+b") as lock_file:
        while True:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not wait:
                    yield False
                    return
                await asyncio.sleep(0.25)
        try:
            yield True
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


async def _build(session, user_or_token, group_ids, key):
    # Stamped with the start time, so the data is at least this recent.
    cached_at = datetime.now(UTC).isoformat()
    async with EXPLORER_SLOTS:
        dataset = await build_source_explorer_dataset(session, user_or_token, group_ids)
    dataset["cached_at"] = cached_at
    await asyncio.to_thread(_save, key, dataset)
    return dataset


async def _rebuild(key, user_or_token, group_ids):
    try:
        async with _build_lock(key, wait=False) as locked:
            if not locked:
                return
            dataset = await asyncio.to_thread(_load, key)
            if dataset and _built_at(dataset) > datetime.now(UTC) - REBUILD_AFTER:
                return
            async with AsyncVerifiedSession(user_or_token) as session:
                session.user_or_token = await session.merge(user_or_token, load=False)
                await _build(session, session.user_or_token, group_ids, key)
    except Exception as error:
        log(f"Background rebuild of {key} failed: {error}")


def _rebuild_in_background(key, user_or_token, group_ids):
    if key in _rebuilds:
        return
    task = asyncio.create_task(_rebuild(key, user_or_token, group_ids))
    _rebuilds[key] = task
    task.add_done_callback(lambda _: _rebuilds.pop(key, None))


async def get_source_explorer_dataset(session, user_or_token, group_ids, refresh=False):
    """The cached dataset, rebuilt in the background once it is REBUILD_AFTER old.

    Waits for a build only when nothing is cached, or with `refresh`, which
    reuses only a dataset built after this call started.
    """
    key = await cache_key(session, user_or_token, group_ids)
    started = datetime.now(UTC)
    if not refresh:
        dataset = await asyncio.to_thread(_load, key)
        if dataset is not None:
            if _built_at(dataset) < started - REBUILD_AFTER:
                _rebuild_in_background(key, user_or_token, group_ids)
            return dataset

    async with _build_lock(key):
        # Another request may have built it while this one waited.
        dataset = await asyncio.to_thread(_load, key)
        if dataset is not None and (not refresh or _built_at(dataset) >= started):
            return dataset
        return await _build(session, user_or_token, group_ids, key)
