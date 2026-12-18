import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from skyportal.utils import campaign as campaign_workflow
from skyportal.utils.campaign_rules import (
    CampaignDecision,
    CampaignPlanInput,
    GwTriggerCriteria,
    matches_trigger,
)
from skyportal.utils.gw_campaign_trigger import (
    gw_notice_properties,
    production_notice_properties,
)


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


def campaign(
    rows,
    definitions,
    *,
    state="active",
    retracted=False,
    mode="production",
    dry_run=None,
):
    if dry_run is None:
        dry_run = mode == "rehearsal"
    return SimpleNamespace(
        state=state,
        id=1,
        mode=mode,
        localization_id=2,
        stopped_at=None,
        stop_reason=None,
        event=SimpleNamespace(dateobs=datetime(2027, 1, 1), retracted=retracted),
        plan=SimpleNamespace(
            definition={
                "group_id": 1,
                "mode": mode,
                "dry_run": dry_run,
                "steps": definitions,
            }
        ),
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


def test_rehearsal_mode_and_dry_run_plan_validation():
    prod = CampaignPlanInput(group_id=1, steps=[step("search")])
    assert prod.mode == "production"
    assert prod.dry_run is False

    with pytest.raises(ValidationError, match="dry_run"):
        CampaignPlanInput(
            group_id=1, mode="production", dry_run=True, steps=[step("search")]
        )

    rehearsal = CampaignPlanInput(group_id=1, mode="rehearsal", steps=[step("search")])
    assert rehearsal.mode == "rehearsal"
    assert rehearsal.dry_run is True

    live_rehearsal = CampaignPlanInput(
        group_id=1, mode="rehearsal", dry_run=False, steps=[step("search")]
    )
    assert live_rehearsal.dry_run is False

    decision = CampaignDecision(
        action="simulate_execution", step="search", outcome="failed"
    )
    assert decision.outcome == "failed"


@pytest.mark.parametrize(
    "superevent,significant,mode,expected",
    [
        ("MS270101a", True, "rehearsal", {"HasNS": 0.9}),
        ("M270101a", True, "rehearsal", {"HasNS": 0.9}),
        ("S270101a", True, "rehearsal", None),
        ("MS270101a", False, "rehearsal", None),
        ("MS270101a", True, "production", None),
    ],
)
def test_rehearsal_json_notice_matching(superevent, significant, mode, expected):
    content = json.dumps(
        {
            "superevent_id": superevent,
            "event": {"significant": significant, "properties": {"HasNS": 0.9}},
        }
    )
    assert gw_notice_properties("LVC_INITIAL", "json", content, mode=mode) == expected


@pytest.mark.parametrize(
    "role,grace_id,significant,mode,expected",
    [
        ("test", "MS270101a", "1", "rehearsal", {"HasNS": 0.8}),
        ("test", "S270101a", "1", "rehearsal", {"HasNS": 0.8}),
        ("observation", "MS270101a", "1", "rehearsal", {"HasNS": 0.8}),
        ("observation", "S270101a", "1", "rehearsal", None),
        ("test", "MS270101a", "0", "rehearsal", None),
        ("test", "MS270101a", "1", "production", None),
        ("observation", "S270101a", "1", "production", {"HasNS": 0.8}),
    ],
)
def test_rehearsal_voevent_notice_matching(role, grace_id, significant, mode, expected):
    content = (
        f'<voe:VOEvent xmlns:voe="http://www.ivoa.net/xml/VOEvent/v2.0" role="{role}">'
        "<What>"
        f'<Param name="GraceID" value="{grace_id}"/>'
        f'<Param name="Significant" value="{significant}"/>'
        '<Param name="HasNS" value="0.8"/>'
        "</What></voe:VOEvent>"
    ).encode()
    assert (
        gw_notice_properties("LVC_INITIAL", "voevent", content, mode=mode) == expected
    )


def test_dry_run_rehearsal_simulates_send_and_cancel_without_facility_calls(
    monkeypatch,
):
    complete_req = SimpleNamespace(
        id=10,
        status="complete",
        observation_plans=[SimpleNamespace(planned_observations=[object()])],
    )
    run = campaign(
        [row("primary", complete_req, "planning")],
        [step("primary", auto_send=True)],
        mode="rehearsal",
        dry_run=True,
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    monkeypatch.setattr(campaign_workflow, "observation_evidence", lambda *_: [])
    now = run.event.dateobs + timedelta(minutes=90)

    # Auto-send in dry-run transitions directly to queued without external send.
    assert campaign_workflow.advance_campaign(None, run, now) is None
    assert run.steps[0].state == "queued"
    assert complete_req.status == campaign_workflow.DRY_RUN_SUBMITTED
    assert "simulated_send_at" in run.steps[0].context["rehearsal"]

    # Retraction in dry-run transitions directly to canceled without external remove.
    run.event.retracted = True
    assert campaign_workflow.advance_campaign(None, run, now) is None
    assert run.steps[0].state == "canceled"
    assert complete_req.status == campaign_workflow.DRY_RUN_REMOVED
    assert "simulated_cancel_at" in run.steps[0].context["rehearsal"]
    assert run.state == "stopped"


def test_live_rehearsal_still_dispatches_to_facility(monkeypatch):
    complete_req = SimpleNamespace(
        id=11,
        status="complete",
        observation_plans=[SimpleNamespace(planned_observations=[object()])],
    )
    run = campaign(
        [row("primary", complete_req, "planning")],
        [step("primary", auto_send=True)],
        mode="rehearsal",
        dry_run=False,
    )
    monkeypatch.setattr(campaign_workflow, "approved_operator", lambda *_: object())
    now = run.event.dateobs + timedelta(minutes=90)

    assert campaign_workflow.advance_campaign(None, run, now) == ("send", 1, 11)
    assert run.steps[0].state == "sending"
