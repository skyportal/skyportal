import asyncio
import fcntl
import hashlib
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from baselayer.app.env import load_env

from ..cache import Cache, cache_folder, dict_to_bytes
from ..data_access import accessible_group_ids_async
from .query import build_source_explorer_dataset

_, cfg = load_env()

# Datasets older than this are rebuilt; the Refresh button rebuilds sooner.
MAX_AGE = timedelta(minutes=cfg.get("misc.minutes_to_keep_source_explorer_cache", 5))

# On disk so that every app process shares one copy; unread entries expire.
cache = Cache(
    cache_dir=f"{cache_folder}/source_explorer",
    max_items=32,
    max_age=MAX_AGE.total_seconds(),
)
LOCK_DIR = Path(f"{cache_folder}/source_explorer_locks")
LOCK_STRIPES = 64

# Builds hold a database connection and a few seconds of CPU each.
EXPLORER_SLOTS = asyncio.Semaphore(2)


async def cache_key(session, user_or_token, group_ids):
    """One entry per user or token, requested groups and group access."""
    access = await accessible_group_ids_async(user_or_token, session)
    fingerprint = hashlib.md5(
        json.dumps([sorted(access), sorted(group_ids)]).encode()
    ).hexdigest()
    kind = type(user_or_token).__name__.lower()
    return f"source_explorer:{kind}:{user_or_token.id}:{fingerprint}"


def _load(key, not_before):
    cached = cache[key]
    if cached is None:
        return None
    try:
        dataset = np.load(cached, allow_pickle=True).item()
    except FileNotFoundError:
        return None
    if datetime.fromisoformat(dataset["cached_at"]) < not_before:
        return None
    return dataset


def _save(key, dataset):
    cache[key] = dict_to_bytes(dataset)


@asynccontextmanager
async def _build_lock(key):
    """Serialize builds of one dataset across coroutines and app processes."""
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    stripe = int(hashlib.md5(key.encode()).hexdigest(), 16) % LOCK_STRIPES
    with open(LOCK_DIR / str(stripe), "a+b") as lock_file:
        while True:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                await asyncio.sleep(0.25)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


async def get_source_explorer_dataset(session, user_or_token, group_ids, refresh=False):
    """The cached dataset if it is fresh enough, else a new build.

    With `refresh`, only a dataset built after this call started is reused.
    """
    key = await cache_key(session, user_or_token, group_ids)
    now = datetime.now(UTC)
    not_before = now if refresh else now - MAX_AGE
    dataset = await asyncio.to_thread(_load, key, not_before)
    if dataset is not None:
        return dataset

    async with _build_lock(key):
        # Another request may have built it while this one waited.
        dataset = await asyncio.to_thread(_load, key, not_before)
        if dataset is not None:
            return dataset
        # Stamped with the start time, so the data is at least this recent.
        cached_at = datetime.now(UTC).isoformat()
        async with EXPLORER_SLOTS:
            dataset = await build_source_explorer_dataset(
                session, user_or_token, group_ids
            )
        dataset["cached_at"] = cached_at
        await asyncio.to_thread(_save, key, dataset)
    return dataset
