"""The clauses the analysis_rerun sweep selects default analyses with."""

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as psql

from skyportal.models import DBSession, DefaultAnalysis, ObjAnalysis
from skyportal.models.analysis import (
    _default_analysis_gated,
    _default_analysis_rerun_blocked,
    _default_analysis_under_limit,
)


def compiled(clause):
    return str(clause.compile(dialect=psql.dialect()))


def test_the_gate_indexes_the_parameters_column():
    # JSONType carries no getitem comparator, so building this raised
    # NotImplementedError before the column's json type was named.
    sql = compiled(_default_analysis_gated())
    assert "default_analysis_parameters ->>" in sql
    assert "IS NOT NULL" in sql


def test_the_whole_sweep_query_builds():
    sql = compiled(
        sa.select(DefaultAnalysis).where(
            _default_analysis_gated(), _default_analysis_under_limit()
        )
    )
    assert "default_analysis_parameters ->>" in sql
    assert "stats ->>" in sql


def _rerun_blocked(analysis, parameters=None):
    clause = _default_analysis_rerun_blocked(
        analysis.analysis_service_id, analysis.obj_id, parameters
    )
    return DBSession().scalar(sa.select(clause))


def test_a_queued_run_blocks_a_rerun(public_obj_analysis):
    assert _rerun_blocked(public_obj_analysis)


def test_only_a_run_of_the_same_fit_blocks_a_rerun(public_obj_analysis):
    public_obj_analysis.analysis_parameters = {"sources": ["BazinModel"]}
    public_obj_analysis.status = "completed"
    DBSession().commit()

    assert _rerun_blocked(
        public_obj_analysis,
        {"sources": ["BazinModel"], "request_memory": 8192, "min_detections": 2},
    )
    assert not _rerun_blocked(
        public_obj_analysis, {"backend": "redback", "sources": ["arnett"]}
    )


def test_an_insufficient_run_blocks_until_a_new_detection(public_obj_analysis):
    public_obj_analysis.status = "completed"
    public_obj_analysis.status_message = "4 detections [insufficient_data]"
    DBSession().commit()
    assert _rerun_blocked(public_obj_analysis)

    public_obj_analysis.created_at = datetime(2000, 1, 1)
    DBSession().commit()
    assert not _rerun_blocked(public_obj_analysis)


def test_two_identical_insufficient_runs_block_a_rerun(public_obj_analysis):
    public_obj_analysis.status = "completed"
    public_obj_analysis.status_message = "2 detections [insufficient_data]"
    public_obj_analysis.created_at = datetime(2000, 1, 2)
    earlier = ObjAnalysis(
        obj_id=public_obj_analysis.obj_id,
        author_id=public_obj_analysis.author_id,
        analysis_service_id=public_obj_analysis.analysis_service_id,
        _unique_id=str(uuid.uuid4()),
        show_parameters=False,
        show_plots=False,
        show_corner=False,
        handled_by_url=public_obj_analysis.handled_by_url,
        status="completed",
        status_message=public_obj_analysis.status_message,
        token=str(uuid.uuid4()),
        created_at=datetime(2000, 1, 1),
    )
    DBSession().add(earlier)
    DBSession().commit()
    try:
        assert _rerun_blocked(public_obj_analysis)

        earlier.status_message = "1 detections [insufficient_data]"
        DBSession().commit()
        assert not _rerun_blocked(public_obj_analysis)
    finally:
        DBSession().delete(earlier)
        DBSession().commit()
