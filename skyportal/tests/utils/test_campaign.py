import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from skyportal.utils import campaign as campaign_workflow
from skyportal.utils.campaign_rules import (
    CampaignPlanInput,
    GwTriggerCriteria,
    matches_trigger,
)
from skyportal.utils.gw_campaign_trigger import production_notice_properties


def step(key, start=60, end=120, **kwargs):
    return {
        "key": key,
        "phase": "search",
        "allocation_id": 1,
        "payload": {},
        "start_minute": start,
        "end_minute": end,
        **kwargs,
    }


def test_matches_trigger_requires_measured_values_and_confirmed_coincidence():
    criteria = GwTriggerCriteria(require_grb=True)
    assert matches_trigger(criteria, 250, 200, 0.9, True)
    assert not matches_trigger(criteria, 250, 200, 0.9, False)
    assert not matches_trigger(criteria, 250, None, 0.9, True)
    assert not matches_trigger(criteria, 250, 200, float("nan"), True)
    assert not matches_trigger(criteria, 301, 200, 0.9, True)
    assert matches_trigger(
        GwTriggerCriteria(max_distance_mpc=None), 250, None, 0.9, False
    )


@pytest.mark.parametrize(
    "superevent,significant,expected",
    [
        ("S270101a", True, {"HasNS": 0.9}),
        ("M270101a", True, None),
        ("S270101a", False, None),
    ],
)
def test_only_production_gw_notices(superevent, significant, expected):
    content = json.dumps(
        {
            "superevent_id": superevent,
            "event": {"significant": significant, "properties": {"HasNS": 0.9}},
        }
    )
    assert production_notice_properties("LVC_INITIAL", "json", content) == expected
    assert production_notice_properties("LVC_RETRACTION", "json", content) is None


def test_invalid_dependencies_and_windows_cannot_be_saved():
    with pytest.raises(ValidationError, match="earlier step"):
        CampaignPlanInput(group_id=1, steps=[step("a", start_after="b"), step("b")])
    with pytest.raises(ValidationError, match="windows"):
        CampaignPlanInput(group_id=1, steps=[step("a", start=0)])
    with pytest.raises(ValidationError, match="reserved"):
        CampaignPlanInput(group_id=1, steps=[{**step("a"), "payload": {"default": 8}}])


def test_campaign_plan_declares_supported_trigger_type():
    plan = CampaignPlanInput(group_id=1, trigger_type="gw", steps=[step("search")])
    assert plan.model_dump()["trigger_type"] == "gw"
    with pytest.raises(ValidationError, match="trigger_type"):
        CampaignPlanInput(
            group_id=1, trigger_type="unregistered", steps=[step("search")]
        )


def campaign(rows, definitions, *, state="active", retracted=False):
    return SimpleNamespace(
        state=state,
        id=1,
        localization_id=2,
        stopped_at=None,
        stop_reason=None,
        event=SimpleNamespace(dateobs=datetime(2027, 1, 1), retracted=retracted),
        plan=SimpleNamespace(definition={"group_id": 1, "steps": definitions}),
        steps=rows,
    )


def row(key, request=None, state="waiting"):
    return SimpleNamespace(
        id=1, key=key, state=state, request=request, evidence=None, context=None
    )


def queued_request():
    api = SimpleNamespace(implements=lambda: {"remove": True})
    instrument = SimpleNamespace(api_class_obsplan=api, api_classname_obsplan="someAPI")
    return SimpleNamespace(
        id=3, status="submitted to telescope queue", instrument=instrument
    )


def test_pending_campaign_never_creates_requests(monkeypatch):
    run = campaign([row("primary")], [step("primary")], state="pending")
    monkeypatch.setattr(campaign_workflow, "approved_operator", pytest.fail)
    assert (
        campaign_workflow.advance_campaign(
            None, run, run.event.dateobs + timedelta(minutes=90)
        )
        is None
    )
    assert run.steps[0].state == "waiting"


def test_queued_primary_cancels_backup_only_after_execution(monkeypatch):
    run = campaign(
        [
            row("primary", queued_request(), "queued"),
            row("backup", queued_request(), "queued"),
        ],
        [step("primary"), step("backup", cancel_if_observed="primary")],
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(campaign_workflow, "observation_evidence", lambda *_: [])
    now = run.event.dateobs + timedelta(minutes=90)
    assert campaign_workflow.advance_campaign(None, run, now) is None
    assert [item.state for item in run.steps] == ["queued", "queued"]

    evidence = [{"observation_id": 5, "field_id": 2}]
    monkeypatch.setattr(
        campaign_workflow,
        "observation_evidence",
        lambda _, request: evidence if request is run.steps[0].request else [],
    )
    assert campaign_workflow.advance_campaign(None, run, now) == ("cancel", 1, 3)
    assert [item.state for item in run.steps] == ["observed", "canceling"]
    assert run.steps[0].evidence["observations"] == evidence


def test_retraction_cancels_a_queued_step(monkeypatch):
    run = campaign(
        [row("primary", queued_request(), "queued")], [step("primary")], retracted=True
    )
    monkeypatch.setattr(campaign_workflow, "observation_evidence", lambda *_: [])
    assert campaign_workflow.advance_campaign(
        None, run, run.event.dateobs + timedelta(minutes=90)
    ) == ("cancel", 1, 3)
    assert run.stop_reason == "GCN retraction"


def test_fallback_releases_when_primary_window_closes(monkeypatch):
    run = campaign(
        [row("primary", queued_request(), "queued"), row("backup")],
        [step("primary"), step("backup", start=110, end=180, fallback_for="primary")],
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(campaign_workflow, "observation_evidence", lambda *_: [])
    monkeypatch.setattr(
        campaign_workflow,
        "create_step_request",
        lambda _, campaign, step_row, *args: setattr(step_row, "state", "planning"),
    )
    from contextlib import nullcontext

    session = SimpleNamespace(begin_nested=nullcontext)
    campaign_workflow.advance_campaign(
        session, run, run.event.dateobs + timedelta(minutes=119)
    )
    assert run.steps[1].state == "waiting"
    campaign_workflow.advance_campaign(
        session, run, run.event.dateobs + timedelta(minutes=120)
    )
    assert [item.state for item in run.steps] == ["expired", "planning"]


def test_broker_and_observability_require_explicit_target_configuration():
    target = step(
        "target",
        counterpart="confirmed",
        check_observability=True,
    )
    target["payload"] = {"schedule_strategy": "tiling"}
    with pytest.raises(ValidationError, match="broker_filter_ids"):
        CampaignPlanInput(group_id=1, steps=[target])
    plan = CampaignPlanInput(group_id=1, broker_filter_ids=[7], steps=[target])
    assert plan.steps[0].check_observability
    with pytest.raises(ValidationError, match="require a counterpart"):
        CampaignPlanInput(group_id=1, steps=[step("wide", check_observability=True)])


def test_counterpart_step_waits_for_broker_then_checks_visibility(monkeypatch):
    target = step("target", counterpart="confirmed", check_observability=True)
    target["payload"] = {"schedule_strategy": "tiling", "exposure_time": 180}
    run = campaign([row("target")], [target])
    run.group_id = 3
    run.plan.definition["broker_filter_ids"] = [7]
    allocation = SimpleNamespace(
        group_id=3,
        instrument_id=8,
        instrument=SimpleNamespace(across_id="across-inst"),
    )
    session = SimpleNamespace(get=lambda *_: allocation)
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(campaign_workflow, "broker_counterpart", lambda *_, **__: None)
    now = run.event.dateobs + timedelta(minutes=70)
    assert campaign_workflow.advance_campaign(session, run, now) is None
    assert run.steps[0].message == "Waiting for a broker counterpart match"

    counterpart = {"obj_id": "source", "ra": 40.0, "dec": 10.0, "healpix": 123}
    monkeypatch.setattr(
        campaign_workflow, "broker_counterpart", lambda *_, **__: counterpart
    )
    monkeypatch.setattr(
        campaign_workflow, "fields_covering_counterpart", lambda *_: [9]
    )
    action, row_id, params = campaign_workflow.advance_campaign(session, run, now)
    assert action == "visibility"
    assert row_id == run.steps[0].id
    assert params["ra"] == counterpart["ra"]
    assert run.steps[0].context["field_ids"] == [9]
    assert campaign_workflow.advance_campaign(session, run, now) is None

    session.get = lambda *_: run.steps[0]
    campaign_workflow.finish_visibility_check(session, row_id, params, None, True)
    assert run.steps[0].state == "waiting"
    campaign_workflow.finish_visibility_check(session, row_id, params, None, False)
    assert run.steps[0].state == "failed"


def test_previous_campaign_inputs_are_still_accepted():
    plan = CampaignPlanInput.model_validate(
        {
            "group_id": 1,
            "boom_filter_ids": [7],
            "criteria": {"require_boom_match": True},
            "steps": [
                step("target", counterpart="confirmed", across_visibility=True)
                | {"payload": {"schedule_strategy": "tiling"}}
            ],
        }
    )
    assert plan.broker_filter_ids == [7]
    assert plan.criteria.require_broker_match
    assert plan.steps[0].check_observability
