import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace

from skyportal.handlers.api.observation_log import _clean_observation, _normalize_log
from skyportal.utils.cache import Cache
from skyportal.utils.source_explorer import cache as explorer_cache
from skyportal.utils.source_explorer.common import (
    apply_filters,
    flatten_annotation_payload,
    infer_column_metadata,
)
from skyportal.utils.source_explorer.query import (
    _apply_default_microlensing_columns,
    default_filters,
    default_table_columns,
)
from skyportal.utils.source_explorer.serialize import (
    build_csv_bytes,
    build_table_payload,
)


def test_flatten_annotation_payload_namespaces_nested_keys():
    payload = {
        "fit": {"chi2": 3.2, "meta": {"solver": "fast"}},
        "flagged": False,
    }

    flattened = flatten_annotation_payload(payload, "BAGLE")

    assert flattened == {
        "BAGLE.fit.chi2": 3.2,
        "BAGLE.fit.meta.solver": "fast",
        "BAGLE.flagged": False,
    }


def test_apply_default_microlensing_columns_uses_priority_order():
    rows = [
        {
            "obj_id": "A",
            "OGLE.tE": 120.0,
            "MOA.tE": 150.0,
            "BAGLE.fit.tE": 99.0,
            "KMTNET.tE_err": 5.0,
            "OGLE.tE_err": 3.0,
        }
    ]
    annotation_columns = [
        "OGLE.tE",
        "MOA.tE",
        "BAGLE.fit.tE",
        "KMTNET.tE_err",
        "OGLE.tE_err",
    ]

    derived_columns = _apply_default_microlensing_columns(rows, annotation_columns)

    assert "default.tE" in derived_columns
    assert "default.tE_err" in derived_columns
    assert rows[0]["default.tE"] == 99.0
    assert rows[0]["default.tE_err"] == 3.0


def test_table_payload_sorts_numeric_columns_descending():
    dataset = {
        "default_table_columns": ["obj_id", "metric"],
        "rows": [
            {"obj_id": "A", "metric": 1.5},
            {"obj_id": "B", "metric": 3.0},
            {"obj_id": "C", "metric": None},
        ],
        "total_rows": 3,
        "cached_at": "2026-01-01T00:00:00+00:00",
    }

    payload = build_table_payload(
        dataset,
        columns="obj_id,metric",
        sort_by="metric",
        sort_order="desc",
        page_number=1,
        num_per_page=10,
    )

    assert payload["data"] == [["B", 3.0], ["A", 1.5], ["C", None]]


def test_table_payload_samples_plot_rows_but_reports_full_count():
    dataset = {
        "default_table_columns": ["obj_id"],
        "rows": [{"obj_id": str(index)} for index in range(101)],
    }

    payload = build_table_payload(dataset, include_all=True, sample_size=10)

    assert len(payload["data"]) == 10
    assert payload["totalRows"] == 101
    assert payload["data"][0] == ["0"]
    assert payload["data"][-1] == ["100"]


def test_column_metadata_handles_sparse_and_mixed_values():
    rows = [{"n": 1, "flag": False}, {"n": None, "flag": True}, {"n": "2"}]
    metadata, numeric = infer_column_metadata(rows, ["n", "flag", "missing"])

    assert numeric == []
    assert metadata == [
        {"name": "n", "type": "string", "numeric": False, "nullable": True},
        {"name": "flag", "type": "boolean", "numeric": False, "nullable": True},
        {"name": "missing", "type": "unknown", "numeric": False, "nullable": True},
    ]


def test_observation_log_payload_is_normalized_for_storage():
    observation = _clean_observation(
        {
            "observationDate": "2026-06-30",
            "observingRun": "KAPA Commissioning",
            "instrument": "OSIRIS-K1 / Keck I",
            "observer": "Lu",
            "exposureMinutes": "12.5",
            "seeing": "Good",
            "status": "Observed",
            "notes": "High clouds",
            "googleDocUrl": " https://example.com/doc ",
            "commentUrl": "",
            "details": {
                "target": "OB110022",
                "use": "yes",
                "nFrames": "12",
                "red2025": "legacy",
                "stf": "legacy",
                "mod": "legacy",
                "ignored": "not stored",
            },
            "nightMetadata": {
                "utDate": "2026-06-30",
                "program": "KAPA",
                "ignored": "not stored",
            },
            "ignored": "not stored",
        }
    )

    assert observation["id"]
    assert observation["exposureMinutes"] == 12.5
    assert observation["seeing"] == 1.0
    assert observation["googleDocUrl"] == "https://example.com/doc"
    assert observation["details"]["target"] == "OB110022"
    assert observation["details"]["usable"] == "yes"
    assert observation["details"]["nFrames"] == "12"
    assert observation["details"]["red2025"] == "legacy"
    assert observation["details"]["stf"] == "legacy"
    assert observation["details"]["mod"] == "legacy"
    assert observation["nightMetadata"]["utDate"] == "2026-06-30"
    assert observation["nightMetadata"]["program"] == "KAPA"
    assert "ignored" not in observation
    assert "ignored" not in observation["details"]
    assert "ignored" not in observation["nightMetadata"]


def test_observation_log_accepts_numeric_seeing():
    observation = _clean_observation({"seeing": "1.4"})

    assert observation["seeing"] == 1.4


def test_observation_log_drops_relative_urls():
    observation = _clean_observation(
        {
            "googleDocUrl": "https://example.com/doc",
            "commentUrl": "OB110022",
            "nightMetadata": {"nightLogUrl": "/source/OB110022"},
        }
    )

    assert observation["googleDocUrl"] == "https://example.com/doc"
    assert observation["commentUrl"] == ""
    assert observation["nightMetadata"]["nightLogUrl"] == ""


def test_observation_log_normalization_discards_invalid_container():
    assert _normalize_log(None) == {
        "version": 1,
        "targetDocumentUrl": "",
        "logStatus": "Inactive",
        "observations": [],
    }


def test_observation_log_normalization_preserves_target_document_url():
    normalized = _normalize_log(
        {
            "targetDocumentUrl": " https://example.com/target-doc ",
            "logStatus": "inactive",
            "observations": [],
        }
    )

    assert normalized["targetDocumentUrl"] == "https://example.com/target-doc"
    assert normalized["logStatus"] == "Inactive"


def test_apply_filters_handles_numeric_between_and_contains():
    rows = [
        {"obj_id": "A", "metric": 12.0, "label": "alpha beta"},
        {"obj_id": "B", "metric": 8.0, "label": "gamma"},
        {"obj_id": "C", "metric": None, "label": "alpha"},
    ]
    metadata = {
        "metric": {"type": "number"},
        "label": {"type": "string"},
    }

    filtered = apply_filters(
        rows,
        [
            {"column": "metric", "op": "between", "value": 10, "value2": 15},
            {"column": "label", "op": "contains", "value": "beta"},
        ],
        metadata,
    )

    assert [row["obj_id"] for row in filtered] == ["A"]


def test_build_csv_bytes_respects_filters_sort_and_visible_columns():
    dataset = {
        "default_table_columns": ["obj_id", "metric"],
        "column_metadata": [
            {"name": "obj_id", "type": "string"},
            {"name": "metric", "type": "number"},
            {"name": "label", "type": "string"},
        ],
        "rows": [
            {"obj_id": "A", "metric": 2.0, "label": "keep"},
            {"obj_id": "B", "metric": 5.0, "label": "keep"},
            {"obj_id": "C", "metric": 1.0, "label": "drop"},
        ],
    }

    csv_bytes = build_csv_bytes(
        dataset,
        columns="obj_id,metric",
        filters='[{"column":"label","op":"=","value":"keep"}]',
        sort_by="metric",
        sort_order="desc",
    )

    assert csv_bytes.decode("utf-8").splitlines() == [
        "obj_id,metric",
        "B,5.0",
        "A,2.0",
    ]


def test_roman_ogle_default_filters_require_both_conditions():
    rows = [
        {"obj_id": "included", "origin": "OGLE", "Roman.Roman_GBTDS": True},
        {"obj_id": "outside", "origin": "OGLE", "Roman.Roman_GBTDS": False},
        {"obj_id": "other", "origin": "MOA", "Roman.Roman_GBTDS": True},
        {"obj_id": "missing", "origin": "OGLE"},
    ]
    filters = [
        {"column": "Roman.Roman_GBTDS", "op": "=", "value": "True"},
        {"column": "origin", "op": "=", "value": "OGLE"},
    ]
    metadata = {
        "Roman.Roman_GBTDS": {"type": "boolean"},
        "origin": {"type": "string"},
    }

    assert [row["obj_id"] for row in apply_filters(rows, filters, metadata)] == [
        "included"
    ]


def test_observation_log_collaboration_is_scoped_to_the_same_active_group():
    # Exercise the ACL query with ordinary relational tables, without server fixtures.
    import sqlalchemy as sa

    from skyportal.models import Annotation, User

    with sa.create_engine("sqlite://").begin() as db:
        db.exec_driver_sql("CREATE TABLE users (id INTEGER)")
        db.exec_driver_sql("CREATE TABLE groups (id INTEGER)")
        db.exec_driver_sql(
            "CREATE TABLE group_users (group_id INTEGER, user_id INTEGER)"
        )
        db.exec_driver_sql(
            "CREATE TABLE sources (obj_id TEXT, group_id INTEGER, active BOOLEAN)"
        )
        db.exec_driver_sql(
            "CREATE TABLE annotations (id INTEGER, obj_id TEXT, origin TEXT, "
            "author_id INTEGER, created_at TEXT, modified TEXT, data TEXT)"
        )
        db.exec_driver_sql(
            "CREATE TABLE group_annotations (annotation_id INTEGER, group_id INTEGER)"
        )
        db.exec_driver_sql("INSERT INTO users VALUES (1), (2)")
        db.exec_driver_sql("INSERT INTO groups VALUES (10), (11), (12)")
        db.exec_driver_sql("INSERT INTO group_users VALUES (10, 1), (11, 1)")
        db.exec_driver_sql(
            "INSERT INTO sources VALUES ('A', 10, true), ('B', 10, false), "
            "('B', 11, true), ('C', 12, true)"
        )
        db.exec_driver_sql(
            "INSERT INTO annotations (id, obj_id, author_id, origin) VALUES "
            "(1, 'A', 2, 'MNTLEAF_OBSERVATION_LOG/10'), "
            "(2, 'B', 2, 'MNTLEAF_OBSERVATION_LOG/10'), "
            "(3, 'C', 2, 'MNTLEAF_OBSERVATION_LOG/12'), "
            "(4, 'A', 2, 'SCIENCE'), (5, 'A', 1, 'SCIENCE')"
        )
        db.exec_driver_sql(
            "INSERT INTO group_annotations VALUES (1, 10), (2, 10), (3, 12), "
            "(4, 10), (5, 10)"
        )
        user = User(id=1)
        result = db.scalars(
            Annotation.select(user, mode="update", columns=[Annotation.id])
        ).all()

    assert set(result) == {1, 5}


def test_default_table_columns_prefer_microlensing_parameters():
    core = ["obj_id", "ra", "dec", "l", "b"]
    microlensing = ["default.t0", "default.tE", "Roman.Roman_GBTDS"]
    fallback = ["default.b_sff1", "default.b_sff1_err1", "BAGLE.Isrc", "BAGLE.t0"]

    assert (
        default_table_columns(core + microlensing + fallback, fallback)
        == core + microlensing
    )
    assert default_table_columns(core + fallback, fallback) == core + fallback


def test_default_filters_open_on_gbtds_and_ogle_when_present():
    columns = ["obj_id", "origin", "Roman.Roman_GBTDS"]
    gbtds = {"column": "Roman.Roman_GBTDS", "op": "=", "value": "True"}
    ogle = {"column": "origin", "op": "=", "value": "OGLE"}

    assert default_filters([{"origin": "OGLE"}, {"origin": "MOA"}], columns) == [
        gbtds,
        ogle,
    ]
    assert default_filters([{"origin": "MOA"}], columns) == [gbtds]
    assert default_filters([{"origin": "OGLE"}], ["obj_id", "origin"]) == []


def _fake_explorer(monkeypatch, tmp_path):
    """Count builds against a temporary cache, with group access set by the test."""
    builds = []
    access = [1, 2]

    async def build(session, user, group_ids):
        builds.append((user.id, tuple(group_ids)))
        await asyncio.sleep(0.05)
        return {"rows": [], "total_rows": len(builds)}

    async def accessible_groups(user, session):
        return list(access)

    async def merge(user, load=True):
        return user

    @asynccontextmanager
    async def background_session(user):
        yield SimpleNamespace(merge=merge)

    monkeypatch.setattr(explorer_cache, "cache", Cache(tmp_path / "datasets"))
    monkeypatch.setattr(explorer_cache, "LOCK_DIR", tmp_path / "locks")
    monkeypatch.setattr(explorer_cache, "EXPLORER_SLOTS", asyncio.Semaphore(2))
    monkeypatch.setattr(explorer_cache, "build_source_explorer_dataset", build)
    monkeypatch.setattr(explorer_cache, "accessible_group_ids_async", accessible_groups)
    monkeypatch.setattr(explorer_cache, "AsyncVerifiedSession", background_session)
    monkeypatch.setattr(explorer_cache, "_rebuilds", {})
    return builds, access


def _get(user, group_ids=(2,), **kwargs):
    return explorer_cache.get_source_explorer_dataset(
        None, user, list(group_ids), **kwargs
    )


def test_explorer_cache_reuses_dataset_until_refresh(monkeypatch, tmp_path):
    builds, _ = _fake_explorer(monkeypatch, tmp_path)
    user = SimpleNamespace(id=3)

    first = asyncio.run(_get(user))
    assert asyncio.run(_get(user))["cached_at"] == first["cached_at"]
    assert len(builds) == 1

    refreshed = asyncio.run(_get(user, refresh=True))
    assert refreshed["cached_at"] > first["cached_at"]
    assert asyncio.run(_get(user))["cached_at"] == refreshed["cached_at"]
    assert len(builds) == 2


def test_explorer_cache_serves_stale_dataset_while_rebuilding(monkeypatch, tmp_path):
    builds, _ = _fake_explorer(monkeypatch, tmp_path)
    user = SimpleNamespace(id=3)
    first = asyncio.run(_get(user))
    monkeypatch.setattr(explorer_cache, "REBUILD_AFTER", timedelta(0))

    # Holds the background rebuild until both stale requests have returned.
    release = asyncio.Event()
    build = explorer_cache.build_source_explorer_dataset

    async def held_build(*args):
        await release.wait()
        return await build(*args)

    monkeypatch.setattr(explorer_cache, "build_source_explorer_dataset", held_build)

    async def stale_then_rebuilt():
        stale = [await _get(user), await _get(user)]
        assert len(explorer_cache._rebuilds) == 1
        release.set()
        await asyncio.gather(*explorer_cache._rebuilds.values())
        monkeypatch.setattr(explorer_cache, "REBUILD_AFTER", timedelta(minutes=5))
        return stale, await _get(user)

    stale, rebuilt = asyncio.run(stale_then_rebuilt())
    assert [dataset["cached_at"] for dataset in stale] == [first["cached_at"]] * 2
    assert rebuilt["cached_at"] > first["cached_at"]
    assert len(builds) == 2


def test_explorer_cache_skips_rebuild_while_another_process_builds(
    monkeypatch, tmp_path
):
    builds, _ = _fake_explorer(monkeypatch, tmp_path)
    user = SimpleNamespace(id=3)
    asyncio.run(_get(user))
    monkeypatch.setattr(explorer_cache, "REBUILD_AFTER", timedelta(0))

    async def stale_during_other_build():
        key = await explorer_cache.cache_key(None, user, [2])
        async with explorer_cache._build_lock(key):
            await _get(user)
            await asyncio.gather(*explorer_cache._rebuilds.values())

    asyncio.run(stale_during_other_build())
    assert len(builds) == 1


def test_explorer_cache_builds_once_for_concurrent_requests(monkeypatch, tmp_path):
    builds, _ = _fake_explorer(monkeypatch, tmp_path)
    user = SimpleNamespace(id=3)

    async def three_requests():
        return await asyncio.gather(*(_get(user) for _ in range(3)))

    datasets = asyncio.run(three_requests())
    assert len(builds) == 1
    assert {dataset["cached_at"] for dataset in datasets} == {datasets[0]["cached_at"]}


def test_explorer_cache_is_separate_per_user_groups_and_access(monkeypatch, tmp_path):
    builds, access = _fake_explorer(monkeypatch, tmp_path)

    def get(user_id, group_ids):
        asyncio.run(_get(SimpleNamespace(id=user_id), group_ids))

    get(3, [2])
    get(4, [2])
    get(3, [1, 2])
    get(3, [2, 1])
    access.append(5)
    get(3, [2])
    assert builds == [(3, (2,)), (4, (2,)), (3, (1, 2)), (3, (2,))]
