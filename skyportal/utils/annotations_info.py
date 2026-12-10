import numpy as np
import sqlalchemy as sa

from baselayer.app.env import load_env

from ..models import Annotation, GroupAnnotation
from .cache import Cache, cache_folder, dict_to_bytes

_, cfg = load_env()

cache_key = "annotations_info"
cache = Cache(
    cache_dir=f"{cache_folder}/annotations_info",
    max_age=cfg.get("misc.minutes_to_keep_annotations_info_query_cache", 360) * 60,
)


async def get_annotations_info(session, refresh=False):
    """Return {origin: [(((key, value_type), ...), group_ids), ...]} over all annotations."""
    cached = None if refresh else cache[cache_key]
    if cached is not None:
        return np.load(cached, allow_pickle=True).item()

    entries = sa.func.jsonb_each(Annotation.data).table_valued("key", "value")
    rows = await session.execute(
        sa.select(
            Annotation.origin,
            GroupAnnotation.group_id,
            entries.c.key,
            sa.func.jsonb_typeof(entries.c.value),
        )
        .join(GroupAnnotation, GroupAnnotation.annotation_id == Annotation.id)
        .join(entries, sa.true())
        .distinct()
    )
    keys = {}
    for origin, group_id, key, value_type in rows:
        keys.setdefault(origin, {}).setdefault(group_id, []).append((key, value_type))

    # annotations are often shared with hundreds of groups holding the same keys
    info = {}
    for origin, keys_by_group in keys.items():
        groups_by_keys = {}
        for group_id, group_keys in keys_by_group.items():
            groups_by_keys.setdefault(tuple(sorted(group_keys)), set()).add(group_id)
        info[origin] = list(groups_by_keys.items())

    cache[cache_key] = dict_to_bytes(info)
    return info
